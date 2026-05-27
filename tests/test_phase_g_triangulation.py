"""Phase G — triangulation wiring against historical events."""

from __future__ import annotations

import json

import pytest

from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.pipelines.enrichment import enrich_event
from reverse_quant.pipelines.triage import TriageResult
from reverse_quant.provenance import sha256_hex, utc_now
from reverse_quant.storage.repository import EventRepository, engine_from_url
from tests.conftest import make_response

SOURCE = (
    "ITEM 8. Methods of Analysis. The Adviser employs quantitative methods, "
    "machine-learning models trained on transactional flow data, and rigorous "
    "risk controls calibrated to firm-wide objectives."
)

REAL_QUOTE = "machine-learning models trained on transactional flow data"


def _event(eid: str, *, content: str = SOURCE) -> MonitorEvent:
    return MonitorEvent(
        event_id=eid,
        source="edgar",
        source_url=f"https://www.sec.gov/{eid}",
        source_document_hash=sha256_hex(content),
        fetch_timestamp=utc_now(),
        raw_content=content,
        entity_ids=["0001423053"],
        event_type="ADV",
        metadata={},
    )


def _hr(quote: str) -> str:
    return json.dumps({
        "contradictions": [{"quote": quote, "page_ref": "p.1", "why_it_contradicts": "why"}],
        "killshot": None,
        "alternative_hypothesis": "alt",
        "defense_requirements": [],
    })


def _triangulation_response() -> str:
    return json.dumps({
        "claim": "test claim",
        "source_a_quote": "verbatim from A",
        "source_b_status": "supports",
        "source_b_quote": "verbatim from B",
        "source_c_status": "silent",
        "source_c_quote": None,
        "confidence": "medium",
        "reasoning": "Two-of-three support.",
    })


@pytest.fixture
def repo_with_history():
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    # Two historical events for the same entity
    repo.save_event(_event("hist-1", content=SOURCE + " Historical context A."))
    repo.save_event(_event("hist-2", content=SOURCE + " Historical context B."))
    return repo


def test_related_events_returns_recent_history(repo_with_history):
    out = repo_with_history.related_events(
        entity_id="0001423053",
        exclude_event_id="not-in-db",
        within_days=180,
        limit=10,
    )
    assert len(out) == 2
    ids = {e.id for e in out}
    assert ids == {"hist-1", "hist-2"}


def test_related_events_excludes_self(repo_with_history):
    out = repo_with_history.related_events(
        entity_id="0001423053",
        exclude_event_id="hist-1",
        limit=10,
    )
    assert {e.id for e in out} == {"hist-2"}


def test_enrichment_invokes_triangulation_when_history_available(
    fake_client_factory, repo_with_history
):
    """With ≥2 related events in repo, enrich_event runs triangulate_claim."""
    # 3 hostile_review runs + 1 triangulation
    rsp_hr = make_response(_hr(REAL_QUOTE))
    rsp_tri = make_response(_triangulation_response())
    client, sdk = fake_client_factory([rsp_hr, rsp_hr, rsp_hr, rsp_tri])

    new_event = _event("new-1")
    triage = TriageResult(
        event_id="new-1", is_significant=True, significance_score=0.9,
        triage_model="t", triage_timestamp=utc_now(),
        reasoning="r", suggested_enrichment="full",
    )
    enriched = enrich_event(
        new_event, triage, client,
        ensemble_size=3,
        repository=repo_with_history,
    )
    assert len(enriched.triangulation_results) == 1
    assert enriched.triangulation_results[0].confidence == "medium"
    assert len(sdk.calls) == 4  # 3 hr + 1 triangulation


def test_enrichment_skips_triangulation_when_no_history(fake_client_factory):
    """No related events in repo → triangulation_results stays empty, no extra call."""
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    rsp_hr = make_response(_hr(REAL_QUOTE))
    client, sdk = fake_client_factory([rsp_hr, rsp_hr, rsp_hr])

    triage = TriageResult(
        event_id="lonely", is_significant=True, significance_score=0.9,
        triage_model="t", triage_timestamp=utc_now(),
        reasoning="r", suggested_enrichment="full",
    )
    enriched = enrich_event(
        _event("lonely"), triage, client,
        ensemble_size=3, repository=repo,
    )
    assert enriched.triangulation_results == []
    assert len(sdk.calls) == 3  # only hr runs, no triangulation


def test_enrichment_skips_triangulation_on_light_path(
    fake_client_factory, repo_with_history
):
    """Light path doesn't trigger triangulation even when history exists."""
    rsp_hr = make_response(_hr(REAL_QUOTE))
    client, sdk = fake_client_factory([rsp_hr])

    triage = TriageResult(
        event_id="light-1", is_significant=True, significance_score=0.6,
        triage_model="t", triage_timestamp=utc_now(),
        reasoning="r", suggested_enrichment="light",
    )
    enriched = enrich_event(
        _event("light-1"), triage, client,
        ensemble_size=3,
        repository=repo_with_history,
    )
    assert enriched.triangulation_results == []
    assert len(sdk.calls) == 1


# ----- _extract_triangulation_claim -------------------------------------


def test_extract_triangulation_claim_prefers_killshot():
    from reverse_quant.pipelines.enrichment import _extract_triangulation_claim
    from reverse_quant.techniques.hostile_review import HostileReviewResult

    review = HostileReviewResult(
        contradictions=[],
        killshot="Table 3 lists positions the prose denies on p.14.",
        alternative_hypothesis="alt",
        defense_requirements=[],
    )
    claim = _extract_triangulation_claim(review, _event("ev"))
    assert claim is not None
    assert "Table 3" in claim
    assert "ADV" in claim  # event_type embedded


def test_extract_triangulation_claim_falls_back_to_first_contradiction():
    from reverse_quant.pipelines.enrichment import _extract_triangulation_claim
    from reverse_quant.techniques.hostile_review import Contradiction, HostileReviewResult

    review = HostileReviewResult(
        contradictions=[
            Contradiction(
                quote="we do not trade index constituents",
                page_ref="p.14",
                why_it_contradicts="Table 3 lists 12 such trades.",
            )
        ],
        killshot=None,
        alternative_hypothesis="alt",
        defense_requirements=[],
    )
    claim = _extract_triangulation_claim(review, _event("ev"))
    assert claim is not None
    assert "p.14" in claim
    assert "Table 3 lists" in claim


def test_extract_triangulation_claim_returns_none_when_nothing_verified():
    """If verified_review has no killshot and no surviving contradictions,
    we skip triangulation rather than waste a call on a placeholder claim."""
    from reverse_quant.pipelines.enrichment import _extract_triangulation_claim
    from reverse_quant.techniques.hostile_review import HostileReviewResult

    review = HostileReviewResult(
        contradictions=[],
        killshot=None,
        alternative_hypothesis="alt",
        defense_requirements=[],
    )
    assert _extract_triangulation_claim(review, _event("ev")) is None


def test_enrichment_skips_triangulation_when_no_verified_claim(
    fake_client_factory, repo_with_history
):
    """If hostile_review produces only a fabricated quote (rejected by
    verification), there's no real claim → triangulation skipped + we save
    an LLM call."""
    fake_quote = "this exact text is nowhere in the source document body"
    client, sdk = fake_client_factory([make_response(_hr(fake_quote))] * 3)

    triage = TriageResult(
        event_id="fake", is_significant=True, significance_score=0.9,
        triage_model="t", triage_timestamp=utc_now(),
        reasoning="r", suggested_enrichment="full",
    )
    enriched = enrich_event(
        _event("fake"), triage, client,
        ensemble_size=3, repository=repo_with_history,
    )
    # 3 hr calls, but no triangulation — fake quote got dropped at verification.
    assert enriched.triangulation_results == []
    assert len(sdk.calls) == 3
    assert enriched.hostile_review is not None
    assert enriched.hostile_review.contradictions == []
