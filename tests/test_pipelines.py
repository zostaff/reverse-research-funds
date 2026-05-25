"""Pipeline tests: triage + enrichment + dedup + orchestrator end-to-end.

All LLM calls mocked via FakeSDK from conftest. No HTTP, no real Anthropic.
"""

from __future__ import annotations

import json

import pytest

from reverse_quant.alerts import StdoutChannel
from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.pipelines.deduplication import Deduplicator
from reverse_quant.pipelines.enrichment import EnrichedEvent, enrich_event
from reverse_quant.pipelines.orchestrator import MonitoringOrchestrator
from reverse_quant.pipelines.triage import triage_event
from reverse_quant.provenance import sha256_hex, utc_now
from reverse_quant.storage.repository import EventRepository, engine_from_url
from tests.conftest import make_response

# ----- fixtures ----------------------------------------------------------

SOURCE_TEXT = (
    "ITEM 8. Methods of Analysis. The Adviser employs quantitative methods, "
    "machine-learning models trained on transactional flow data, and rigorous "
    "risk controls calibrated to firm-wide objectives. Positions sized to limit "
    "daily VaR to 1.5 percent of NAV."
)


def _event(eid: str = "e1") -> MonitorEvent:
    return MonitorEvent(
        event_id=eid,
        source="edgar",
        source_url="https://www.sec.gov/foo",
        source_document_hash=sha256_hex(SOURCE_TEXT),
        fetch_timestamp=utc_now(),
        raw_content=SOURCE_TEXT,
        entity_ids=["0001067983"],
        event_type="13F-HR",
        metadata={},
    )


@pytest.fixture
def repo():
    return EventRepository(engine_from_url("sqlite:///:memory:"))


# ----- triage ------------------------------------------------------------


def test_triage_significant(fake_client_factory):
    payload = {
        "is_significant": True,
        "significance_score": 0.92,
        "reasoning": "New 5% holding disclosed.",
        "suggested_enrichment": "full",
    }
    client, _ = fake_client_factory([make_response(json.dumps(payload))])
    result = triage_event(_event(), client)
    assert result.is_significant
    assert result.suggested_enrichment == "full"
    assert result.triage_model == client.config.model_cheap


def test_triage_noise_skipped(fake_client_factory):
    payload = {
        "is_significant": False,
        "significance_score": 0.05,
        "reasoning": "Routine quarterly metadata refresh.",
        "suggested_enrichment": "skip",
    }
    client, _ = fake_client_factory([make_response(json.dumps(payload))])
    result = triage_event(_event(), client)
    assert not result.is_significant
    assert result.suggested_enrichment == "skip"


# ----- enrichment (ensemble + verification) -----------------------------


def _hr_payload(quotes_pages: list[tuple[str, str]], killshot: str | None = "k") -> str:
    return json.dumps(
        {
            "contradictions": [
                {"quote": q, "page_ref": p, "why_it_contradicts": "why"}
                for q, p in quotes_pages
            ],
            "killshot": killshot,
            "alternative_hypothesis": "alt",
            "defense_requirements": ["d1"],
        }
    )


def test_enrichment_all_runs_agree_high_confidence(fake_client_factory):
    """3 runs all returning the SAME contradiction (verifiable in source) → high agreement."""
    quote = "machine-learning models trained on transactional flow data"
    page = "p.1"
    rsp = make_response(_hr_payload([(quote, page)]))
    client, _ = fake_client_factory([rsp, rsp, rsp])

    ev = _event()
    from reverse_quant.pipelines.triage import TriageResult

    triage = TriageResult(
        event_id=ev.event_id,
        is_significant=True,
        significance_score=0.9,
        triage_model="t",
        triage_timestamp=utc_now(),
        reasoning="r",
        suggested_enrichment="full",
    )
    enriched = enrich_event(ev, triage, client, ensemble_size=3)

    assert isinstance(enriched, EnrichedEvent)
    assert enriched.ensemble_agreement == pytest.approx(1.0)
    assert enriched.evidence_trails[0].verification_status == "verified"
    assert enriched.confidence.final_score > 0.7


def test_enrichment_partial_agreement_medium_confidence(fake_client_factory):
    """2/3 runs return the same claim → consensus survives; 1 different claim drops."""
    q1 = "machine-learning models trained on transactional flow data"
    q2 = "rigorous risk controls calibrated to firm-wide objectives"
    q3 = "this exact text does not appear in the source document anywhere"
    client, _ = fake_client_factory(
        [
            make_response(_hr_payload([(q1, "p.1"), (q2, "p.1")])),
            make_response(_hr_payload([(q1, "p.1"), (q2, "p.1")])),
            make_response(_hr_payload([(q1, "p.1"), (q3, "p.1")])),
        ]
    )
    ev = _event()
    from reverse_quant.pipelines.triage import TriageResult

    triage = TriageResult(
        event_id=ev.event_id, is_significant=True, significance_score=0.9,
        triage_model="t", triage_timestamp=utc_now(), reasoning="r",
        suggested_enrichment="full",
    )
    enriched = enrich_event(ev, triage, client, ensemble_size=3)
    # Both consensus quotes should survive; q3 never makes consensus
    quotes = {t.source_quote for t in enriched.evidence_trails}
    assert q1 in quotes
    assert q2 in quotes
    assert q3 not in quotes
    assert 0.0 < enriched.ensemble_agreement <= 1.0


def test_enrichment_unverifiable_quote_marked_failed(fake_client_factory):
    """A fabricated quote not in source → trail.verification_status='failed' and excluded."""
    fake_quote = "Berkshire never traded a single share of anything ever"
    client, _ = fake_client_factory(
        [make_response(_hr_payload([(fake_quote, "p.99")]))] * 3
    )
    ev = _event()
    from reverse_quant.pipelines.triage import TriageResult

    triage = TriageResult(
        event_id=ev.event_id, is_significant=True, significance_score=0.9,
        triage_model="t", triage_timestamp=utc_now(), reasoning="r",
        suggested_enrichment="full",
    )
    enriched = enrich_event(ev, triage, client, ensemble_size=3)
    assert enriched.evidence_trails[0].verification_status == "failed"
    # And the hostile_review must NOT include the fabricated contradiction
    assert enriched.hostile_review is not None
    assert all(c.quote != fake_quote for c in enriched.hostile_review.contradictions)


def test_enrichment_skipped_when_triage_skip(fake_client_factory):
    client, _ = fake_client_factory([])
    ev = _event()
    from reverse_quant.pipelines.triage import TriageResult

    triage = TriageResult(
        event_id=ev.event_id, is_significant=False, significance_score=0.0,
        triage_model="t", triage_timestamp=utc_now(), reasoning="noise",
        suggested_enrichment="skip",
    )
    enriched = enrich_event(ev, triage, client, ensemble_size=3)
    assert enriched.enrichment_cost_usd == 0.0
    assert enriched.hostile_review is None


# ----- dedup -------------------------------------------------------------


def test_deduplicator_filters_already_persisted(repo: EventRepository):
    dedup = Deduplicator(repo)
    e1 = _event("a")
    e2 = _event("b")
    # mark e1 as seen
    repo.save_event(e1)
    out = dedup.filter_new([e1, e2, e2])  # also dedups within batch
    assert [e.event_id for e in out] == ["b"]


# ----- orchestrator -----------------------------------------------------


class _StubMonitor:
    source_name = "stub"
    poll_interval_seconds = 60

    def __init__(self, events):
        self._events = events

    async def poll(self):
        return list(self._events)

    async def fetch_full_content(self, event_id: str) -> str:
        return ""


@pytest.mark.asyncio
async def test_orchestrator_run_once_end_to_end(fake_client_factory, repo):
    quote = "machine-learning models trained on transactional flow data"
    triage_payload = {
        "is_significant": True,
        "significance_score": 0.9,
        "reasoning": "new disclosure",
        "suggested_enrichment": "full",
    }
    hr = _hr_payload([(quote, "p.1")])
    # 1 triage call + 3 enrichment ensemble calls
    triage_client, _ = fake_client_factory([make_response(json.dumps(triage_payload))])
    enrich_client, _ = fake_client_factory([make_response(hr)] * 3)

    orch = MonitoringOrchestrator(
        monitors=[_StubMonitor([_event("orch-1")])],
        triage_client=triage_client,
        enrichment_client=enrich_client,
        repository=repo,
        alert_channels=[StdoutChannel()],
        ensemble_size=3,
    )
    stats = await orch.run_once()
    assert stats["polled"] == 1
    assert stats["new_after_dedup"] == 1
    assert stats["triaged"] == 1
    assert stats["significant"] == 1
    assert stats["enriched"] == 1
    assert stats["alerts_sent"] == 1

    # Provenance trace should reach the verified quote
    alerts = repo.alerts_for_event("orch-1")
    assert len(alerts) == 1
    trace = repo.trace_alert(alerts[0].id)
    assert trace["enrichment"]["evidence_trails"][0]["source_quote"] == quote
    assert trace["enrichment"]["evidence_trails"][0]["verification_status"] == "verified"
