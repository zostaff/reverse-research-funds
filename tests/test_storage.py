"""Storage layer tests using in-memory SQLite."""

from __future__ import annotations

import json
from datetime import datetime

import pytest

from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.pipelines.enrichment import EnrichedEvent
from reverse_quant.pipelines.triage import TriageResult
from reverse_quant.provenance import ConfidenceBreakdown, EvidenceTrail, sha256_hex, utc_now
from reverse_quant.storage.repository import EventRepository, engine_from_url


@pytest.fixture
def repo():
    eng = engine_from_url("sqlite:///:memory:")
    return EventRepository(eng)


def _event(eid: str = "evt-1") -> MonitorEvent:
    return MonitorEvent(
        event_id=eid,
        source="edgar",
        source_url="https://www.sec.gov/foo",
        source_document_hash=sha256_hex(eid),
        fetch_timestamp=utc_now(),
        raw_content="raw content body",
        entity_ids=["0001067983"],
        event_type="13F-HR",
        metadata={"title": "Sample"},
    )


def _triage(event_id: str) -> TriageResult:
    return TriageResult(
        event_id=event_id,
        is_significant=True,
        significance_score=0.8,
        triage_model="claude-haiku-4-5-20251001",
        triage_timestamp=utc_now(),
        reasoning="New large position disclosed.",
        suggested_enrichment="full",
    )


def _enrichment(event_id: str, *, hash_: str) -> EnrichedEvent:
    confidence = ConfidenceBreakdown(
        final_score=0.7,
        evidence_count=2,
        direct_evidence_count=2,
        inferred_evidence_count=0,
        ensemble_runs=3,
        ensemble_agreement=0.8,
        adversarial_counter_score=0.1,
        formula_used="default_v1",
    )
    trail = EvidenceTrail(
        claim_id="hr.c0",
        claim_text="claim text",
        source_quote="quote",
        source_document_hash=hash_,
        source_page=1,
        extraction_model="claude-opus-4-7",
        extraction_timestamp=utc_now(),
        verification_status="verified",
        verification_method="string_match",
    )
    return EnrichedEvent(
        event_id=event_id,
        triage_result=_triage(event_id),
        document_map=None,
        hostile_review=None,
        triangulation_results=[],
        ensemble_runs=3,
        ensemble_agreement=0.8,
        evidence_trails=[trail],
        confidence=confidence,
        enrichment_model="claude-opus-4-7",
        enrichment_timestamp=utc_now(),
        enrichment_cost_usd=0.21,
    )


def test_save_and_get_event(repo: EventRepository):
    ev = _event()
    assert not repo.event_exists(ev.event_id)
    repo.save_event(ev)
    assert repo.event_exists(ev.event_id)
    fetched = repo.get_event(ev.event_id)
    assert fetched is not None
    assert fetched.source == "edgar"
    assert json.loads(fetched.entity_ids_json) == ["0001067983"]


def test_save_triage_and_enrichment(repo: EventRepository):
    ev = _event()
    repo.save_event(ev)
    repo.save_triage(_triage(ev.event_id))
    repo.save_enrichment(_enrichment(ev.event_id, hash_=ev.source_document_hash))
    assert repo.get_triage(ev.event_id) is not None
    enr = repo.get_enrichment(ev.event_id)
    assert enr is not None
    assert enr.ensemble_runs == 3


def test_trace_alert_returns_full_chain(repo: EventRepository):
    ev = _event()
    repo.save_event(ev)
    repo.save_triage(_triage(ev.event_id))
    repo.save_enrichment(_enrichment(ev.event_id, hash_=ev.source_document_hash))
    repo.save_alert(
        alert_id="alert-1",
        event_id=ev.event_id,
        channel="stdout",
        sent_timestamp=utc_now(),
        delivery_status="sent",
        payload_json='{"title":"t"}',
    )
    trace = repo.trace_alert("alert-1")
    assert trace["alert"]["id"] == "alert-1"
    assert trace["event"]["id"] == ev.event_id
    assert trace["event"]["source_document_hash"] == ev.source_document_hash
    assert trace["enrichment"]["evidence_trails"][0]["source_quote"] == "quote"


def test_event_exists_false_for_unknown(repo: EventRepository):
    assert not repo.event_exists("nonexistent")


def test_fetch_timestamp_persists_as_datetime(repo: EventRepository):
    ev = _event()
    repo.save_event(ev)
    fetched = repo.get_event(ev.event_id)
    assert isinstance(fetched.fetch_timestamp, datetime)
