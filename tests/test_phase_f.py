"""Phase F: FastAPI ops surface + APScheduler wrapper."""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.observability import create_app
from reverse_quant.provenance import sha256_hex, utc_now
from reverse_quant.storage.repository import EventRepository, engine_from_url


@pytest.fixture
def repo_with_event():
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    ev = MonitorEvent(
        event_id="api-1",
        source="edgar",
        source_url="https://www.sec.gov/foo",
        source_document_hash=sha256_hex("body"),
        fetch_timestamp=utc_now(),
        raw_content="body",
        entity_ids=["0001067983"],
        event_type="13F-HR",
        metadata={},
    )
    repo.save_event(ev)
    return repo


def test_health_returns_ok(repo_with_event):
    client = TestClient(create_app(repo_with_event))
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "version": "0.1.0"}


def test_metrics_returns_prometheus_format(repo_with_event):
    client = TestClient(create_app(repo_with_event))
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers["content-type"]
    body = resp.text
    # at least one of the registered series should appear
    assert "reverse_quant_" in body


def test_events_endpoint_lists_persisted_events(repo_with_event):
    client = TestClient(create_app(repo_with_event))
    resp = client.get("/events?limit=10")
    assert resp.status_code == 200
    j = resp.json()
    assert j["count"] == 1
    assert j["events"][0]["id"] == "api-1"
    # raw_content should NOT be in the response
    assert "raw_content" not in j["events"][0]


def test_alert_trace_404_when_missing(repo_with_event):
    client = TestClient(create_app(repo_with_event))
    resp = client.get("/alerts/does-not-exist")
    assert resp.status_code == 404


def test_alert_trace_returns_full_chain(repo_with_event):
    # add a triage + enrichment + alert row referencing the existing event

    from reverse_quant.pipelines.enrichment import EnrichedEvent
    from reverse_quant.pipelines.triage import TriageResult
    from reverse_quant.provenance import ConfidenceBreakdown, EvidenceTrail

    t = TriageResult(
        event_id="api-1", is_significant=True, significance_score=0.9,
        triage_model="t", triage_timestamp=utc_now(),
        reasoning="r", suggested_enrichment="full",
    )
    repo_with_event.save_triage(t)

    enr = EnrichedEvent(
        event_id="api-1", triage_result=t, document_map=None, hostile_review=None,
        triangulation_results=[], ensemble_runs=3, ensemble_agreement=0.8,
        evidence_trails=[
            EvidenceTrail(
                claim_id="x", claim_text="t", source_quote="q",
                source_document_hash=sha256_hex("body"), source_page=1,
                extraction_model="opus", extraction_timestamp=utc_now(),
                verification_status="verified", verification_method="string_match",
            )
        ],
        confidence=ConfidenceBreakdown(
            final_score=0.7, evidence_count=1, direct_evidence_count=1,
            inferred_evidence_count=0, ensemble_runs=3, ensemble_agreement=0.8,
            adversarial_counter_score=0.1, formula_used="default_v1",
        ),
        enrichment_model="opus", enrichment_timestamp=utc_now(),
        enrichment_cost_usd=0.21,
    )
    repo_with_event.save_enrichment(enr)
    repo_with_event.save_alert(
        alert_id="alert-x", event_id="api-1", channel="stdout",
        sent_timestamp=utc_now(), delivery_status="sent",
        payload_json=json.dumps({"title": "t"}),
    )

    client = TestClient(create_app(repo_with_event))
    resp = client.get("/alerts/alert-x")
    assert resp.status_code == 200
    j = resp.json()
    assert j["alert"]["id"] == "alert-x"
    assert j["event"]["id"] == "api-1"
    assert j["enrichment"]["evidence_trails"][0]["verification_status"] == "verified"


def test_budget_endpoint(repo_with_event):
    client = TestClient(create_app(repo_with_event))
    resp = client.get("/budget")
    assert resp.status_code == 200
    assert "daily_spend_usd" in resp.json()


# ----- scheduler -----------------------------------------------------------


def test_scheduler_rejects_tiny_interval():
    from reverse_quant.pipelines.scheduler import MonitoringScheduler

    with pytest.raises(ValueError, match="interval_seconds"):
        MonitoringScheduler(orchestrator=None, interval_seconds=10)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_scheduler_fires_cycle(monkeypatch):
    """The scheduler should invoke run_once on its interval. We use a very
    short interval and assert run_once gets called within the wait window."""
    from reverse_quant.pipelines.scheduler import MonitoringScheduler

    call_count = 0

    class _StubOrch:
        async def run_once(self):
            nonlocal call_count
            call_count += 1
            return {"polled": 0}

    # Bypass the >=30 validation for the test
    sched = MonitoringScheduler.__new__(MonitoringScheduler)
    sched.orchestrator = _StubOrch()  # type: ignore[assignment]
    sched.interval_seconds = 1
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    sched._scheduler = AsyncIOScheduler()
    sched._max_instances = 1
    sched._coalesce = True
    sched._running = False

    sched.start()
    await asyncio.sleep(1.5)
    sched.shutdown()
    assert call_count >= 1
