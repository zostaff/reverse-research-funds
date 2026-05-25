"""Main loop: poll → dedupe → triage → enrich → alert.

Each stage is independently testable and resumable. Crashes don't lose progress
because the repository is the source of truth — a re-run picks up where we left
off via `Deduplicator`.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import date

import structlog

from reverse_quant.alerts.base import AlertChannel, payload_from_enrichment
from reverse_quant.alerts.rate_limiter import AlertRateLimiter
from reverse_quant.client import AnthropicClient
from reverse_quant.monitors.base import Monitor
from reverse_quant.observability import metrics as _m
from reverse_quant.pipelines.deduplication import Deduplicator
from reverse_quant.pipelines.enrichment import enrich_event
from reverse_quant.pipelines.triage import triage_event
from reverse_quant.provenance import sha256_hex, utc_now
from reverse_quant.storage.repository import EventRepository

log = structlog.get_logger(__name__)


class MonitoringOrchestrator:
    def __init__(
        self,
        monitors: list[Monitor],
        triage_client: AnthropicClient,
        enrichment_client: AnthropicClient,
        repository: EventRepository,
        alert_channels: list[AlertChannel],
        *,
        ensemble_size: int = 3,
        daily_cost_cap_usd: float | None = None,
        alert_rate_limiter: AlertRateLimiter | None = None,
    ) -> None:
        self.monitors = monitors
        self.triage_client = triage_client
        self.enrichment_client = enrichment_client
        self.repository = repository
        self.alert_channels = alert_channels
        self.ensemble_size = ensemble_size
        self.dedup = Deduplicator(repository)
        # Cost-overrun circuit breaker. Falls back to the client config's cap;
        # 0 means "no breaker". Tracked per UTC day.
        self.daily_cost_cap_usd = (
            daily_cost_cap_usd
            if daily_cost_cap_usd is not None
            else enrichment_client.config.daily_cost_cap_usd
        )
        self._spend_day: date | None = None
        self._spend_today_usd: float = 0.0
        # Default: 5 alerts per (entity, event_type) per hour. Pass an explicit
        # limiter to override, or None to disable rate-limiting entirely.
        self.alert_rate_limiter = alert_rate_limiter

    def _check_budget_resets(self) -> None:
        """Reset the daily spend counter at UTC midnight."""
        today = utc_now().date()
        if self._spend_day != today:
            self._spend_day = today
            self._spend_today_usd = 0.0

    def _budget_exhausted(self) -> bool:
        if self.daily_cost_cap_usd <= 0:
            return False
        self._check_budget_resets()
        return self._spend_today_usd >= self.daily_cost_cap_usd

    async def run_once(self) -> dict[str, int]:
        """Single sweep across all monitors. Returns counts per stage."""
        stats = {
            "polled": 0,
            "new_after_dedup": 0,
            "triaged": 0,
            "significant": 0,
            "enriched": 0,
            "enrichment_skipped_over_budget": 0,
            "alerts_sent": 0,
            "alerts_failed": 0,
            "monitor_errors": 0,
        }

        cycle_start = time.monotonic()
        all_events = []
        for mon in self.monitors:
            try:
                events = await mon.poll()
                all_events.extend(events)
                _m.EVENTS_POLLED.labels(source=mon.source_name).inc(len(events))
            except Exception as exc:
                stats["monitor_errors"] += 1
                _m.MONITOR_ERRORS.labels(source=mon.source_name).inc()
                log.warning("monitor.poll_failed", source=mon.source_name, error=str(exc))
        stats["polled"] = len(all_events)

        new_events = self.dedup.filter_new(all_events)
        stats["new_after_dedup"] = len(new_events)
        for ev in new_events:
            self.repository.save_event(ev)
            _m.NEW_EVENTS_AFTER_DEDUP.labels(source=ev.source).inc()

        for ev in new_events:
            triage = triage_event(ev, self.triage_client)
            self.repository.save_triage(triage)
            stats["triaged"] += 1
            _m.TRIAGED_EVENTS.labels(source=ev.source).inc()
            if not triage.is_significant or triage.suggested_enrichment == "skip":
                continue
            stats["significant"] += 1
            _m.SIGNIFICANT_EVENTS.labels(source=ev.source).inc()

            if self._budget_exhausted():
                stats["enrichment_skipped_over_budget"] += 1
                _m.BUDGET_EXHAUSTED_SKIPS.labels(source=ev.source).inc()
                log.info(
                    "orchestrator.budget_exhausted",
                    spent_today_usd=self._spend_today_usd,
                    cap_usd=self.daily_cost_cap_usd,
                )
                continue

            enriched = enrich_event(
                ev,
                triage,
                self.enrichment_client,
                ensemble_size=self.ensemble_size,
                repository=self.repository,
            )
            self._check_budget_resets()
            self._spend_today_usd += float(enriched.enrichment_cost_usd)
            _m.DAILY_SPEND.set(self._spend_today_usd)
            _m.ENRICHMENT_COST.labels(source=ev.source).inc(float(enriched.enrichment_cost_usd))
            path = "light" if triage.suggested_enrichment == "light" else "full"
            _m.ENRICHED_EVENTS.labels(source=ev.source, path=path).inc()
            self.repository.save_enrichment(enriched)
            stats["enriched"] += 1

            # Rate-limit check: silently drop alerts beyond the cap.
            if self.alert_rate_limiter is not None:
                entity = ev.entity_ids[0] if ev.entity_ids else "_"
                if not self.alert_rate_limiter.allow(entity, ev.event_type):
                    stats.setdefault("alerts_rate_limited", 0)
                    stats["alerts_rate_limited"] += 1
                    log.info(
                        "orchestrator.alert_rate_limited",
                        entity_id=entity,
                        event_type=ev.event_type,
                    )
                    continue

            payload = payload_from_enrichment(enriched, ev)
            for chan in self.alert_channels:
                alert_id = sha256_hex(f"{ev.event_id}|{chan.channel_name}")[:32]
                try:
                    delivered = await chan.send(payload, enriched)
                except Exception as exc:
                    log.warning("alert.send_failed", channel=chan.channel_name, error=str(exc))
                    delivered = False
                self.repository.save_alert(
                    alert_id=alert_id,
                    event_id=ev.event_id,
                    channel=chan.channel_name,
                    sent_timestamp=utc_now(),
                    delivery_status="sent" if delivered else "failed",
                    payload_json=json.dumps(payload.model_dump(mode="json")),
                )
                if delivered:
                    stats["alerts_sent"] += 1
                    _m.ALERTS_SENT.labels(channel=chan.channel_name).inc()
                else:
                    stats["alerts_failed"] += 1
                    _m.ALERTS_FAILED.labels(channel=chan.channel_name).inc()

        _m.CYCLE_DURATION.observe(time.monotonic() - cycle_start)
        return stats

    async def run_forever(self, *, base_sleep: float = 60.0, max_sleep: float = 900.0) -> None:
        """Continuous loop with exponential backoff on consecutive failures."""
        sleep = base_sleep
        while True:
            try:
                stats = await self.run_once()
                log.info("orchestrator.cycle", **stats)
                sleep = base_sleep
            except Exception as exc:
                log.warning("orchestrator.cycle_failed", error=str(exc), backoff=sleep)
                sleep = min(sleep * 2, max_sleep)
            await asyncio.sleep(sleep)
