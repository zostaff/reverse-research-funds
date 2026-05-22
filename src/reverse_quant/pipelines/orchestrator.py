"""Main loop: poll → dedupe → triage → enrich → alert.

Each stage is independently testable and resumable. Crashes don't lose progress
because the repository is the source of truth — a re-run picks up where we left
off via `Deduplicator`.
"""

from __future__ import annotations

import asyncio
import json

import structlog

from reverse_quant.alerts.base import AlertChannel, payload_from_enrichment
from reverse_quant.client import AnthropicClient
from reverse_quant.monitors.base import Monitor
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
    ) -> None:
        self.monitors = monitors
        self.triage_client = triage_client
        self.enrichment_client = enrichment_client
        self.repository = repository
        self.alert_channels = alert_channels
        self.ensemble_size = ensemble_size
        self.dedup = Deduplicator(repository)

    async def run_once(self) -> dict[str, int]:
        """Single sweep across all monitors. Returns counts per stage."""
        stats = {
            "polled": 0,
            "new_after_dedup": 0,
            "triaged": 0,
            "significant": 0,
            "enriched": 0,
            "alerts_sent": 0,
            "alerts_failed": 0,
            "monitor_errors": 0,
        }

        all_events = []
        for mon in self.monitors:
            try:
                events = await mon.poll()
                all_events.extend(events)
            except Exception as exc:
                stats["monitor_errors"] += 1
                log.warning("monitor.poll_failed", source=mon.source_name, error=str(exc))
        stats["polled"] = len(all_events)

        new_events = self.dedup.filter_new(all_events)
        stats["new_after_dedup"] = len(new_events)
        for ev in new_events:
            self.repository.save_event(ev)

        for ev in new_events:
            triage = triage_event(ev, self.triage_client)
            self.repository.save_triage(triage)
            stats["triaged"] += 1
            if not triage.is_significant or triage.suggested_enrichment == "skip":
                continue
            stats["significant"] += 1

            enriched = enrich_event(
                ev,
                triage,
                self.enrichment_client,
                ensemble_size=self.ensemble_size,
            )
            self.repository.save_enrichment(enriched)
            stats["enriched"] += 1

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
                else:
                    stats["alerts_failed"] += 1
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
