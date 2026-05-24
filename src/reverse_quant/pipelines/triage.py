"""Cheap LLM filter: significant vs noise.

Runs on Haiku-class models. Cost target: <$0.005 per event.

The triage prompt is deliberately conservative — default-to-NOT-significant.
False negatives (we missed a 13D) are cheaper than false positives (we paid
for full enrichment on every routine 13F-HR/A amendment).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from reverse_quant.client import AnthropicClient
from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.provenance import utc_now

Enrichment = Literal["full", "light", "skip"]

# Bump this whenever _build_triage_prompt's wording changes. Persisted with
# every TriageResult so we can A/B compare, replay against history, and roll
# back if a prompt revision regresses precision/recall on the labeled fixtures
# in tests/triage_fixtures.json.
TRIAGE_PROMPT_VERSION: str = "v1"


class TriageResult(BaseModel):
    event_id: str
    is_significant: bool
    significance_score: float = Field(ge=0.0, le=1.0)
    triage_model: str
    triage_prompt_version: str = Field(
        default=TRIAGE_PROMPT_VERSION,
        description="Version tag of the triage prompt that produced this result.",
    )
    triage_timestamp: datetime
    reasoning: str = Field(description="1-2 sentences. No speculation.")
    suggested_enrichment: Enrichment


_TRIAGE_RULES_BY_TYPE: dict[str, str] = {
    "13F-HR": (
        "SIGNIFICANT for a 13F-HR: large NEW positions (>1% of portfolio), "
        "dramatic concentration changes (top 10 turnover >30%), full exit of "
        "previously-large positions. NOT significant: routine quarterly filings, "
        "small adjustments, amendments correcting metadata."
    ),
    "13D": (
        "SIGNIFICANT for 13D: any 13D — by definition this means an entity "
        "crossed 5% with intent to influence. Always significant unless it is "
        "merely a 13D/A correcting an immaterial detail."
    ),
    "13G": (
        "SIGNIFICANT for 13G: crossing 5% by a passive holder. Less urgent than "
        "13D but worth a light enrichment pass."
    ),
    "ADV": (
        "SIGNIFICANT for ADV: brochure amendments where the description of "
        "investment process, AI/ML usage, risk management, or conflicts of "
        "interest changed. NOT significant: AUM updates, address changes, "
        "ownership-table refreshes."
    ),
}

_GENERIC_RULES = (
    "If you do not have enough information to be confident the event is "
    "significant, mark is_significant=false. Bias toward NOT significant."
)


def _build_triage_prompt(event: MonitorEvent) -> str:
    type_rules = _TRIAGE_RULES_BY_TYPE.get(
        event.event_type,
        "No event-type-specific rules. Apply general significance: anything "
        "that would surprise a sophisticated reader of this entity's regular filings.",
    )
    return (
        "You are a triage filter for hedge-fund regulatory events.\n\n"
        f"EVENT TYPE: {event.event_type}\n"
        f"SOURCE: {event.source} ({event.source_url})\n"
        f"ENTITY IDs: {event.entity_ids}\n\n"
        f"RAW EVENT CONTENT:\n{event.raw_content[:4000]}\n\n"
        f"SIGNIFICANCE RULES:\n{type_rules}\n\n"
        f"{_GENERIC_RULES}\n\n"
        "Return ONLY a JSON object with keys:\n"
        '  is_significant (bool),\n'
        '  significance_score (float 0..1),\n'
        '  reasoning (string, 1-2 sentences, no speculation),\n'
        '  suggested_enrichment ("full" | "light" | "skip").\n'
        "No prose, no code fences."
    )


class _TriageLLMOut(BaseModel):
    is_significant: bool
    significance_score: float = Field(ge=0.0, le=1.0)
    reasoning: str
    suggested_enrichment: Enrichment


def triage_event(event: MonitorEvent, client: AnthropicClient) -> TriageResult:
    """Single-event triage. Uses the cheap model from config (Haiku-class)."""
    prompt = _build_triage_prompt(event)
    model = client.config.model_cheap
    result = client.call(
        messages=[{"role": "user", "content": prompt}],
        model=model,
        max_tokens=512,
        json_mode=True,
    )
    parsed = _TriageLLMOut.model_validate_json(result.text)
    return TriageResult(
        event_id=event.event_id,
        is_significant=parsed.is_significant,
        significance_score=parsed.significance_score,
        triage_model=model,
        triage_prompt_version=TRIAGE_PROMPT_VERSION,
        triage_timestamp=utc_now(),
        reasoning=parsed.reasoning,
        suggested_enrichment=parsed.suggested_enrichment,
    )
