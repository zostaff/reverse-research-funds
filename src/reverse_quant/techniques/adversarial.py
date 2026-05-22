"""Technique IV.6 — Adversarial interrogation.

Role-play an adversary attacking the factual assertions in the document, with
specific quotes and the empirical rebuttal a defender would need to produce.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from reverse_quant.corpus import CachedCorpus

PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "adversarial.txt"


class FactualWeakness(BaseModel):
    assertion: str = Field(description="The factual assertion in the document being challenged.")
    page_ref: str
    cited_evidence: str = Field(description="Verbatim quote the document uses to support it.")
    factual_challenge: str = Field(description="Why an adversary would call this weak.")
    rebuttal_data_needed: str = Field(description="What evidence the defender would need to rebut.")


class _WeaknessList(BaseModel):
    weaknesses: list[FactualWeakness] = Field(default_factory=list)


def _read_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def adversarial_interrogation(
    corpus: CachedCorpus,
    document_role: str,
    adversary_role: str,
    n_weaknesses: int = 7,
) -> list[FactualWeakness]:
    """Surface factual weaknesses in the corpus from the adversary's perspective.

    document_role: who wrote the document (e.g. "regulator", "plaintiff").
    adversary_role: whose perspective to argue from (e.g. "defendant", "respondent").
    """
    prompt_template = _read_prompt()
    prompt = (
        prompt_template.replace("{{DOCUMENT_ROLE}}", document_role)
        .replace("{{ADVERSARY_ROLE}}", adversary_role)
        .replace("{{N}}", str(n_weaknesses))
    )
    out = corpus.query_json(prompt, _WeaknessList, max_tokens=4096)
    return out.weaknesses
