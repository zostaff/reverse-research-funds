"""Alert-channel tests."""

from __future__ import annotations

import json

import pytest

from reverse_quant.alerts import (
    AlertPayload,
    EmailChannel,
    FileChannel,
    SlackChannel,
    StdoutChannel,
    payload_from_enrichment,
)
from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.pipelines.enrichment import EnrichedEvent
from reverse_quant.pipelines.triage import TriageResult
from reverse_quant.provenance import (
    ConfidenceBreakdown,
    EvidenceTrail,
    sha256_hex,
    utc_now,
)


def _event() -> MonitorEvent:
    return MonitorEvent(
        event_id="e1",
        source="edgar",
        source_url="https://www.sec.gov/foo",
        source_document_hash=sha256_hex("body"),
        fetch_timestamp=utc_now(),
        raw_content="body",
        entity_ids=["0001067983"],
        event_type="13F-HR",
        metadata={},
    )


def _enrichment(*, hash_: str) -> EnrichedEvent:
    return EnrichedEvent(
        event_id="e1",
        triage_result=TriageResult(
            event_id="e1",
            is_significant=True,
            significance_score=0.9,
            triage_model="haiku",
            triage_timestamp=utc_now(),
            reasoning="r",
            suggested_enrichment="full",
        ),
        document_map=None,
        hostile_review=None,
        triangulation_results=[],
        ensemble_runs=3,
        ensemble_agreement=0.7,
        evidence_trails=[
            EvidenceTrail(
                claim_id="hr.0",
                claim_text="t",
                source_quote="exact quote from doc",
                source_document_hash=hash_,
                source_page=1,
                extraction_model="opus",
                extraction_timestamp=utc_now(),
                verification_status="verified",
                verification_method="string_match",
            )
        ],
        confidence=ConfidenceBreakdown(
            final_score=0.65,
            evidence_count=1,
            direct_evidence_count=1,
            inferred_evidence_count=0,
            ensemble_runs=3,
            ensemble_agreement=0.7,
            adversarial_counter_score=0.0,
            formula_used="default_v1",
        ),
        enrichment_model="opus",
        enrichment_timestamp=utc_now(),
        enrichment_cost_usd=0.42,
    )


@pytest.mark.asyncio
async def test_stdout_channel_sends():
    ev = _event()
    enr = _enrichment(hash_=ev.source_document_hash)
    payload = payload_from_enrichment(enr, ev)
    chan = StdoutChannel()
    assert await chan.send(payload, enr) is True


@pytest.mark.asyncio
async def test_file_channel_writes_jsonl(tmp_path):
    ev = _event()
    enr = _enrichment(hash_=ev.source_document_hash)
    payload = payload_from_enrichment(enr, ev)
    target = tmp_path / "alerts.jsonl"
    chan = FileChannel(target)
    assert await chan.send(payload, enr) is True
    lines = target.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["event_id"] == "e1"


def test_payload_includes_only_verified_quotes():
    ev = _event()
    enr = _enrichment(hash_=ev.source_document_hash)
    # add a failed trail — payload should NOT include it
    enr.evidence_trails.append(
        EvidenceTrail(
            claim_id="hr.bad",
            claim_text="t",
            source_quote="fabricated quote that does not exist",
            source_document_hash=ev.source_document_hash,
            source_page=None,
            extraction_model="opus",
            extraction_timestamp=utc_now(),
            verification_status="failed",
            verification_method="string_match",
        )
    )
    payload = payload_from_enrichment(enr, ev)
    assert "fabricated quote" not in payload.evidence_summary


def test_payload_action_suggestions_for_known_types():
    ev = _event()
    enr = _enrichment(hash_=ev.source_document_hash)
    payload = payload_from_enrichment(enr, ev)
    # 13F → has at least one suggested action
    assert payload.suggested_actions
    assert len(payload.suggested_actions) <= 3


@pytest.mark.asyncio
async def test_slack_and_email_stubs_raise():
    ev = _event()
    enr = _enrichment(hash_=ev.source_document_hash)
    payload = payload_from_enrichment(enr, ev)
    with pytest.raises(NotImplementedError):
        await SlackChannel().send(payload, enr)
    with pytest.raises(NotImplementedError):
        await EmailChannel(sender="x@y.z", recipients=["a@b.c"]).send(payload, enr)


def test_alert_payload_validation():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        AlertPayload(
            title="t", summary="s", confidence=1.5,
            evidence_summary="e", full_event_url="u", suggested_actions=[],
        )
