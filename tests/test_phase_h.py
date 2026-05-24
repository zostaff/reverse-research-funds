"""Phase H — triage prompt versioning + regression suite.

The regression suite is a small set of labeled events in
`tests/triage_fixtures.json`. For each fixture we run `triage_event` with a
deterministic mocked LLM that returns the LABELED expected output. The point
isn't to grade the model — it's to make sure:

  1. The TriageResult shape stays stable (a schema change is loud here).
  2. Every result carries a `triage_prompt_version` string.
  3. Storage round-trip preserves the prompt version.
  4. The prompt builder embeds the type-specific rules for every fixture's
     event_type — so we know we are at least asking the right question.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.pipelines.triage import (
    TRIAGE_PROMPT_VERSION,
    TriageResult,
    _build_triage_prompt,
    triage_event,
)
from reverse_quant.provenance import sha256_hex, utc_now
from reverse_quant.storage.repository import EventRepository, engine_from_url
from tests.conftest import make_response

FIXTURES_PATH = Path(__file__).parent / "triage_fixtures.json"


def _load_fixtures() -> list[dict]:
    return json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))


def _event(fixture: dict) -> MonitorEvent:
    return MonitorEvent(
        event_id=fixture["name"].replace(" ", "_"),
        source="edgar",
        source_url="https://www.sec.gov/test",
        source_document_hash=sha256_hex(fixture["raw_content"]),
        fetch_timestamp=utc_now(),
        raw_content=fixture["raw_content"],
        entity_ids=["0001000000"],
        event_type=fixture["event_type"],
        metadata={},
    )


@pytest.mark.parametrize("fixture", _load_fixtures(), ids=lambda f: f["name"])
def test_prompt_includes_type_specific_rules(fixture: dict):
    """Every fixture's event_type must be reflected in the prompt body."""
    prompt = _build_triage_prompt(_event(fixture))
    assert fixture["event_type"] in prompt
    assert "SIGNIFICANT" in prompt
    assert "Bias toward NOT significant" in prompt


@pytest.mark.parametrize("fixture", _load_fixtures(), ids=lambda f: f["name"])
def test_triage_result_carries_prompt_version(fixture: dict, fake_client_factory):
    """The mocked LLM returns the labeled answer; we assert the result shape
    + prompt version stamping."""
    payload = {
        "is_significant": fixture["expected_significant"],
        "significance_score": 0.9 if fixture["expected_significant"] else 0.1,
        "reasoning": "regression-suite stub",
        "suggested_enrichment": fixture["expected_enrichment"],
    }
    client, _ = fake_client_factory([make_response(json.dumps(payload))])
    result = triage_event(_event(fixture), client)
    assert isinstance(result, TriageResult)
    assert result.is_significant == fixture["expected_significant"]
    assert result.suggested_enrichment == fixture["expected_enrichment"]
    assert result.triage_prompt_version == TRIAGE_PROMPT_VERSION


def test_prompt_version_is_a_nonempty_string():
    assert isinstance(TRIAGE_PROMPT_VERSION, str)
    assert TRIAGE_PROMPT_VERSION


def test_storage_persists_prompt_version():
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    ev = MonitorEvent(
        event_id="t1", source="edgar", source_url="https://www.sec.gov/x",
        source_document_hash=sha256_hex("x"), fetch_timestamp=utc_now(),
        raw_content="x", entity_ids=["e"], event_type="13F-HR",
        metadata={},
    )
    repo.save_event(ev)
    triage = TriageResult(
        event_id="t1", is_significant=True, significance_score=0.9,
        triage_model="haiku-test",
        triage_prompt_version="v9.99-test",
        triage_timestamp=utc_now(),
        reasoning="r", suggested_enrichment="full",
    )
    repo.save_triage(triage)
    row = repo.get_triage("t1")
    assert row is not None
    assert row.triage_prompt_version == "v9.99-test"
