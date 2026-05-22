"""Technique IV.3 — Temporal diff.

Diff two text versions of the same disclosure. The interesting changes are
usually REMOVALS — pretend the diff is a redacted document and the question is
"what did they stop saying?".
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from reverse_quant.client import AnthropicClient

PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "temporal_diff.txt"


Category = Literal[
    "investment_process",
    "ai_ml_usage",
    "risk_management",
    "data_sources",
    "conflicts_of_interest",
    "other",
]
Severity = Literal["cosmetic", "meaningful", "strategically_significant"]


class LanguageChange(BaseModel):
    category: Category
    old_wording: str = Field(description="Verbatim old text, or 'ABSENT' if new.")
    new_wording: str = Field(description="Verbatim new text, or 'REMOVED' if dropped.")
    hypothesis: str = Field(description="What business reality plausibly drove this change.")
    severity: Severity


class _LanguageChangeList(BaseModel):
    changes: list[LanguageChange] = Field(default_factory=list)


def _read_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def temporal_diff(
    old_document: str,
    new_document: str,
    fund_name: str,
    client: AnthropicClient,
) -> list[LanguageChange]:
    """Diff two versions of a disclosure. Special focus on REMOVALS."""
    system = _read_prompt()
    user_text = (
        f"Fund: {fund_name}\n\n"
        f"=== OLD VERSION ===\n{old_document}\n\n"
        f"=== NEW VERSION ===\n{new_document}\n\n"
        "List every meaningful change (especially removals) as a JSON object with key "
        "'changes' (a list of LanguageChange objects matching the schema in the system prompt). "
        "Return ONLY the JSON object. No prose, no code fences."
    )
    result = client.call(
        messages=[{"role": "user", "content": user_text}],
        system=system,
        max_tokens=4096,
        json_mode=True,
    )
    return _LanguageChangeList.model_validate_json(result.text).changes


class EvolutionTimeline(BaseModel):
    by_year: dict[int, str] = Field(default_factory=dict)
    by_category: dict[str, str] = Field(default_factory=dict)
    narrative: str


def multi_version_evolution(
    versions: dict[int, str],
    fund_name: str,
    client: AnthropicClient,
) -> EvolutionTimeline:
    """Walk N versions in chronological order and synthesise an evolution timeline."""
    years = sorted(versions.keys())
    if len(years) < 2:
        raise ValueError("multi_version_evolution requires at least 2 versions")

    bundle = "\n\n".join(
        f"=== VERSION {y} ===\n{versions[y]}" for y in years
    )

    prompt = (
        f"You will read {len(years)} consecutive versions of {fund_name}'s public disclosure.\n"
        "Build an evolution timeline:\n"
        "  - by_year: one short summary per year of what was added/removed/reworded\n"
        "  - by_category: one short narrative per category (investment_process, ai_ml_usage,\n"
        "    risk_management, data_sources, conflicts_of_interest, other) of how language\n"
        "    evolved over time\n"
        "  - narrative: 2-3 paragraph synthesis of what business reality this evolution suggests\n\n"
        "Return ONLY a JSON object matching the EvolutionTimeline schema.\n\n"
        f"{bundle}"
    )

    result = client.call(
        messages=[{"role": "user", "content": prompt}],
        max_tokens=4096,
        json_mode=True,
    )
    return EvolutionTimeline.model_validate_json(result.text)
