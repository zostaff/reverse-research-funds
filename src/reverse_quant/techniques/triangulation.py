"""Technique IV.4 — Triangulation.

For a given claim, ask whether it is supported, contradicted, or unaddressed
by each of three independent sources.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from reverse_quant.client import AnthropicClient

PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "triangulation.txt"


Status = Literal["supports", "contradicts", "silent"]
Confidence = Literal["high", "medium", "low"]


class TriangulationResult(BaseModel):
    claim: str
    source_a_quote: str
    source_b_status: Status
    source_b_quote: str | None = None
    source_c_status: Status
    source_c_quote: str | None = None
    confidence: Confidence
    reasoning: str = Field(description="Brief why the confidence is what it is.")


def _read_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def triangulate_claim(
    claim: str,
    source_a: str,
    source_b: str,
    source_c: str,
    client: AnthropicClient,
) -> TriangulationResult:
    system = _read_prompt()
    user_text = (
        f"CLAIM: {claim}\n\n"
        f"=== SOURCE A ===\n{source_a}\n\n"
        f"=== SOURCE B ===\n{source_b}\n\n"
        f"=== SOURCE C ===\n{source_c}\n\n"
        "Return ONLY a TriangulationResult JSON object."
    )
    result = client.call(
        messages=[{"role": "user", "content": user_text}],
        system=system,
        max_tokens=2048,
        json_mode=True,
    )
    return TriangulationResult.model_validate_json(result.text)


def triangulate_all_claims(
    claims: list[str],
    sources: dict[str, str],
    client: AnthropicClient,
) -> list[TriangulationResult]:
    """Triangulate each claim across the labelled sources.

    Expects exactly three labelled sources. Order is preserved.
    """
    if len(sources) != 3:
        raise ValueError(
            f"triangulate_all_claims requires exactly 3 sources, got {len(sources)}"
        )
    a_label, b_label, c_label = list(sources.keys())
    results: list[TriangulationResult] = []
    for claim in claims:
        results.append(
            triangulate_claim(
                claim,
                source_a=f"[{a_label}]\n{sources[a_label]}",
                source_b=f"[{b_label}]\n{sources[b_label]}",
                source_c=f"[{c_label}]\n{sources[c_label]}",
                client=client,
            )
        )
    return results
