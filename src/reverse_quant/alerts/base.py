"""AlertChannel protocol + the canonical AlertPayload + helper to build it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from reverse_quant.monitors.base import MonitorEvent
    from reverse_quant.pipelines.enrichment import EnrichedEvent


class AlertPayload(BaseModel):
    title: str
    summary: str = Field(description="2-3 sentences max")
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_summary: str = Field(description="1-2 most important verbatim quotes")
    full_event_url: str
    suggested_actions: list[str] = Field(default_factory=list, max_length=3)


@runtime_checkable
class AlertChannel(Protocol):
    channel_name: str

    async def send(self, payload: AlertPayload, enrichment: EnrichedEvent) -> bool:
        ...


# ----- helpers -------------------------------------------------------------

_ACTIONS_BY_TYPE: dict[str, list[str]] = {
    "13F": [
        "Diff against previous quarter's holdings",
        "Pull entity's most recent ADV brochure for context",
        "Check 13D filings for any of the new positions",
    ],
    "13D": [
        "Pull target company's recent 8-Ks",
        "Check related 13G filings from co-investors",
        "Triangulate against entity's previous activist letters",
    ],
    "ADV": [
        "Run temporal_diff against prior version",
        "Re-run hostile_review with current investment-process hypothesis",
        "Cross-reference with employee email-domain commits",
    ],
}


def _suggested_actions(event_type: str) -> list[str]:
    for key, actions in _ACTIONS_BY_TYPE.items():
        if event_type.startswith(key):
            return actions
    return []


def payload_from_enrichment(
    enrichment: EnrichedEvent, event: MonitorEvent
) -> AlertPayload:
    """Build an AlertPayload from an EnrichedEvent. Uses only verified evidence."""
    verified_trails = [t for t in enrichment.evidence_trails if t.verification_status == "verified"]
    quotes = " | ".join(t.source_quote[:200] for t in verified_trails[:2]) or "(no verified quotes)"

    hr = enrichment.hostile_review
    if hr and hr.killshot:
        summary = f"{hr.killshot} (alt hypothesis: {hr.alternative_hypothesis[:200]})"
    elif hr and hr.alternative_hypothesis:
        summary = (
            f"{len(hr.contradictions)} verified contradictions. "
            f"Alternative hypothesis: {hr.alternative_hypothesis[:200]}"
        )
    else:
        summary = enrichment.triage_result.reasoning

    title = f"[{event.source.upper()}] {event.event_type}: {','.join(event.entity_ids)}"
    return AlertPayload(
        title=title,
        summary=summary[:600],
        confidence=enrichment.confidence.final_score,
        evidence_summary=quotes,
        full_event_url=event.source_url,
        suggested_actions=_suggested_actions(event.event_type),
    )
