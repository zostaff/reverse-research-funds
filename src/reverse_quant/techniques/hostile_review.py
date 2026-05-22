"""Technique IV.1 — Hostile Review.

Given a hypothesis, find verbatim contradictions in the corpus. Refuse to
fabricate contradictions when none exist.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from reverse_quant.corpus import CachedCorpus

PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "hostile_review.txt"


class Contradiction(BaseModel):
    quote: str = Field(description="Verbatim quote from the document — no paraphrasing.")
    page_ref: str
    why_it_contradicts: str


class HostileReviewResult(BaseModel):
    contradictions: list[Contradiction] = Field(default_factory=list)
    killshot: str | None = Field(
        default=None,
        description="Single fact that would invalidate the hypothesis if proven.",
    )
    alternative_hypothesis: str
    defense_requirements: list[str] = Field(default_factory=list)


def _read_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def hostile_review(corpus: CachedCorpus, hypothesis: str) -> HostileReviewResult:
    """Run hostile-reviewer prompt against the cached corpus."""
    prompt = _read_prompt().replace("{{HYPOTHESIS}}", hypothesis.strip())
    return corpus.query_json(prompt, HostileReviewResult, max_tokens=4096)
