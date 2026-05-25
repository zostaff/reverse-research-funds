"""Tests for the Prometheus metrics layer."""

from __future__ import annotations

import json

import pytest

from reverse_quant.alerts import StdoutChannel
from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.observability import metrics as m
from reverse_quant.observability import metrics_handler
from reverse_quant.pipelines.orchestrator import MonitoringOrchestrator
from reverse_quant.provenance import sha256_hex, utc_now
from reverse_quant.storage.repository import EventRepository, engine_from_url
from tests.conftest import make_response


def test_metrics_handler_returns_prometheus_text():
    body = metrics_handler()
    assert isinstance(body, bytes)
    text = body.decode("utf-8")
    # Standard Prometheus format always includes HELP / TYPE comments
    assert "# HELP reverse_quant_events_polled_total" in text
    assert "# TYPE reverse_quant_cycle_duration_seconds histogram" in text


def _event(eid: str = "ev-metrics") -> MonitorEvent:
    return MonitorEvent(
        event_id=eid,
        source="edgar",
        source_url="https://www.sec.gov/foo",
        source_document_hash=sha256_hex(eid),
        fetch_timestamp=utc_now(),
        raw_content="machine-learning models trained on transactional flow data",
        entity_ids=["0001067983"],
        event_type="13F-HR",
        metadata={},
    )


class _StubMonitor:
    source_name = "edgar"
    poll_interval_seconds = 60

    def __init__(self, events):
        self._events = events

    async def poll(self):
        return list(self._events)

    async def fetch_full_content(self, event_id: str) -> str:
        return ""


@pytest.mark.asyncio
async def test_orchestrator_increments_metrics(fake_client_factory):
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    triage_payload = {
        "is_significant": True,
        "significance_score": 0.9,
        "reasoning": "r",
        "suggested_enrichment": "full",
    }
    triage_client, _ = fake_client_factory([make_response(json.dumps(triage_payload))])
    hr_payload = json.dumps({
        "contradictions": [{
            "quote": "machine-learning models trained on transactional flow data",
            "page_ref": "p.1", "why_it_contradicts": "x"
        }],
        "killshot": None,
        "alternative_hypothesis": "alt",
        "defense_requirements": [],
    })
    enrich_client, _ = fake_client_factory([make_response(hr_payload)] * 3)

    before_polled = m.EVENTS_POLLED.labels(source="edgar")._value.get()
    before_significant = m.SIGNIFICANT_EVENTS.labels(source="edgar")._value.get()
    before_enriched = m.ENRICHED_EVENTS.labels(source="edgar", path="full")._value.get()

    orch = MonitoringOrchestrator(
        monitors=[_StubMonitor([_event("metrics-1")])],
        triage_client=triage_client,
        enrichment_client=enrich_client,
        repository=repo,
        alert_channels=[StdoutChannel()],
        ensemble_size=3,
        daily_cost_cap_usd=0,
    )
    await orch.run_once()

    assert m.EVENTS_POLLED.labels(source="edgar")._value.get() == before_polled + 1
    assert m.SIGNIFICANT_EVENTS.labels(source="edgar")._value.get() == before_significant + 1
    assert m.ENRICHED_EVENTS.labels(source="edgar", path="full")._value.get() == before_enriched + 1
    # Histogram updated at least once
    text = metrics_handler().decode("utf-8")
    assert "reverse_quant_cycle_duration_seconds_count" in text
