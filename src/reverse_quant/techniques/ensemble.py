"""Technique IV.2 — Ensemble framing.

Ask the same question through multiple framings ("manipulation",
"legitimate market-making", "third explanation") and look for convergence /
divergence across the answers.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from reverse_quant.corpus import CachedCorpus

DEFAULT_FRAMES = ["manipulation", "legitimate_market_making", "third_explanation"]


class EnsembleHypothesis(BaseModel):
    frame: str
    conclusion: str
    supporting_evidence: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)


class _EnsembleMeta(BaseModel):
    convergence_points: list[str] = Field(default_factory=list)
    divergence_points: list[str] = Field(default_factory=list)
    meta_analysis: str


_FRAME_PROMPT = """You are a skeptical analyst. Read the cached corpus.

Argue the strongest possible case that the conduct described should be interpreted as **{frame}**.
Cite verbatim quotes (with page references) for every supporting_evidence item. If the corpus does
not support this framing, set confidence low and say so honestly — do NOT fabricate.

Return ONLY a JSON object matching this schema:
{{
  "frame": "{frame}",
  "conclusion": "<one-paragraph statement of the case under this framing>",
  "supporting_evidence": ["<verbatim quote 1 (p.X)>", "<verbatim quote 2 (p.Y)>"],
  "confidence": <float 0-1, your honest confidence that this framing fits the evidence>
}}
"""

_META_PROMPT = """You have just been shown {n} independent analyses of the same corpus,
each arguing a different framing. Identify:

  - convergence_points: facts that ALL framings agree on (regardless of interpretation)
  - divergence_points: facts that the corpus is silent on / where framings rely on assumption
  - meta_analysis: a 2-3 sentence synthesis of what the corpus actually supports vs. interprets

Here are the framings and their conclusions:

{summaries}

Return ONLY a JSON object with keys: convergence_points (list[str]), divergence_points (list[str]),
meta_analysis (str)."""


def run_ensemble(
    corpus: CachedCorpus,
    frames: list[str] | None = None,
) -> dict[str, object]:
    """Run multiple framings against the same corpus. Return per-frame results
    plus a meta-analysis of convergence/divergence."""
    frames = frames or list(DEFAULT_FRAMES)
    frame_results: list[EnsembleHypothesis] = []
    for frame in frames:
        prompt = _FRAME_PROMPT.format(frame=frame)
        frame_results.append(corpus.query_json(prompt, EnsembleHypothesis, max_tokens=2048))

    summaries = "\n\n".join(
        f"[{r.frame}] confidence={r.confidence:.2f}\n{r.conclusion}" for r in frame_results
    )
    meta_prompt = _META_PROMPT.format(n=len(frame_results), summaries=summaries)
    meta = corpus.query_json(meta_prompt, _EnsembleMeta, max_tokens=2048)

    return {
        "frame_results": frame_results,
        "convergence_points": meta.convergence_points,
        "divergence_points": meta.divergence_points,
        "meta_analysis": meta.meta_analysis,
    }
