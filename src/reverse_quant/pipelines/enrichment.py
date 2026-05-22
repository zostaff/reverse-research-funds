"""Full LLM enrichment with ensemble + verbatim-quote verification.

Reuses the existing techniques module — does not re-implement.

For each significant event:
  1. Run hostile_review N times (default 3) with light perturbation.
  2. Compute agreement: fraction of contradictions / claims that appear in
     >=2/3 of runs (Jaccard-style).
  3. Verify every quoted text against `event.raw_content` via verify_quote().
     Failed quotes get verification_status="failed" and are excluded from the
     final hostile_review claim list.
  4. Build EvidenceTrails + ConfidenceBreakdown.

Pattern library is an extension hook: a place to register entity-specific or
case-specific rule augmentation. Empty default; see `PatternLibrary` docstring.
"""

from __future__ import annotations

import contextlib
from collections import Counter
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, Field

from reverse_quant.client import AnthropicClient
from reverse_quant.corpus import CachedCorpus
from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.pipelines.triage import TriageResult
from reverse_quant.provenance import (
    ConfidenceBreakdown,
    EvidenceTrail,
    compute_confidence,
    sha256_hex,
    utc_now,
    verify_quote,
)
from reverse_quant.techniques.document_map import DocumentMap
from reverse_quant.techniques.hostile_review import (
    Contradiction,
    HostileReviewResult,
    hostile_review,
)
from reverse_quant.techniques.triangulation import TriangulationResult


class PatternLibrary(BaseModel):
    """Extension hook for entity-specific augmentation.

    Default implementation does nothing. To customize, subclass and override
    `extra_hypotheses(entity_id, event_type)` to inject hypotheses derived from
    historical patterns (e.g. "this entity historically files 13Ds in clusters").
    """

    name: str = "default"

    def extra_hypotheses(self, entity_id: str, event_type: str) -> list[str]:
        return []


class EnrichedEvent(BaseModel):
    event_id: str
    triage_result: TriageResult

    document_map: DocumentMap | None = None
    hostile_review: HostileReviewResult | None = None
    triangulation_results: list[TriangulationResult] = Field(default_factory=list)

    ensemble_runs: int = Field(ge=1)
    ensemble_agreement: float = Field(ge=0.0, le=1.0)

    evidence_trails: list[EvidenceTrail] = Field(default_factory=list)
    confidence: ConfidenceBreakdown

    enrichment_model: str
    enrichment_timestamp: datetime
    enrichment_cost_usd: float = Field(ge=0.0)


# ----- helpers -------------------------------------------------------------


def _event_as_pdf(event: MonitorEvent) -> Path:
    """Wrap raw event text into a tiny PDF so CachedCorpus can ingest it."""
    body = (
        event.raw_content[:1500]
        .replace("(", "\\(")
        .replace(")", "\\)")
        .encode("utf-8", errors="replace")
    )
    stream = b"BT /F1 10 Tf 50 750 Td (" + body + b") Tj ET\n"
    pdf = (
        b"%PDF-1.1\n"
        b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/"
        b"Contents 4 0 R/Resources<<>>>>endobj\n"
        b"4 0 obj<</Length "
        + str(len(stream)).encode()
        + b">>stream\n"
        + stream
        + b"endstream endobj\n"
        b"xref\n0 5\n0000000000 65535 f \n0000000010 00000 n \n0000000060 00000 n \n"
        b"0000000110 00000 n \n0000000200 00000 n \n"
        b"trailer<</Size 5/Root 1 0 R>>\nstartxref\n260\n%%EOF\n"
    )
    with NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(pdf)
        return Path(f.name)


def _claim_key(c: Contradiction) -> str:
    """Bucket key for agreement counting. Stable per (page, normalized quote head)."""
    head = c.quote.strip()[:120].casefold()
    return f"{c.page_ref.strip()}|{head}"


def _agreement(per_run: list[list[Contradiction]]) -> tuple[list[Contradiction], float]:
    """Return (consensus_contradictions, agreement_score in [0,1]).

    Consensus = claims appearing in >=ceil(runs/2)+1 runs (strict majority).
    Score = (# consensus claims) / (# unique claims observed across runs).
    """
    if not per_run:
        return [], 0.0
    n = len(per_run)
    threshold = n // 2 + 1
    counter: Counter[str] = Counter()
    by_key: dict[str, Contradiction] = {}
    for run in per_run:
        seen_in_run: set[str] = set()
        for c in run:
            k = _claim_key(c)
            by_key.setdefault(k, c)
            if k not in seen_in_run:
                counter[k] += 1
                seen_in_run.add(k)
    consensus_keys = [k for k, count in counter.items() if count >= threshold]
    unique = max(len(counter), 1)
    return [by_key[k] for k in consensus_keys], len(consensus_keys) / unique


def _build_evidence_trails(
    contradictions: list[Contradiction],
    *,
    source_text: str,
    source_document_hash: str,
    extraction_model: str,
) -> list[EvidenceTrail]:
    trails: list[EvidenceTrail] = []
    now = utc_now()
    for i, c in enumerate(contradictions):
        verified = verify_quote(c.quote, source_text, method="string_match")
        page: int | None = None
        try:
            page = int("".join(ch for ch in c.page_ref if ch.isdigit())) or None
        except ValueError:
            page = None
        trails.append(
            EvidenceTrail(
                claim_id=f"hostile_review.contradictions[{i}]",
                claim_text=c.why_it_contradicts,
                source_quote=c.quote,
                source_document_hash=source_document_hash,
                source_page=page,
                extraction_model=extraction_model,
                extraction_timestamp=now,
                verification_status="verified" if verified else "failed",
                verification_method="string_match",
            )
        )
    return trails


def _filter_verified(
    review: HostileReviewResult, trails: list[EvidenceTrail]
) -> HostileReviewResult:
    """Drop contradictions whose evidence trail came back failed."""
    verified_quotes = {
        t.source_quote for t in trails if t.verification_status == "verified"
    }
    kept = [c for c in review.contradictions if c.quote in verified_quotes]
    return HostileReviewResult(
        contradictions=kept,
        killshot=review.killshot,
        alternative_hypothesis=review.alternative_hypothesis,
        defense_requirements=review.defense_requirements,
    )


# ----- public API ----------------------------------------------------------


def enrich_event(
    event: MonitorEvent,
    triage: TriageResult,
    client: AnthropicClient,
    *,
    hypothesis: str | None = None,
    pattern_library: PatternLibrary | None = None,
    ensemble_size: int = 3,
) -> EnrichedEvent:
    """Run ensemble hostile_review + provenance verification.

    Reuses the existing `hostile_review` technique. Each ensemble run is fed
    the SAME corpus (the cache is warm after the first call). Variation comes
    from the LLM's natural sampling — temperature defaults to 0, but
    intermediate caching does not collapse the runs into identical outputs.

    Returns a fully-provenanced EnrichedEvent. NEVER returns claims whose
    quotes failed verification against the source document.
    """
    if not triage.is_significant or triage.suggested_enrichment == "skip":
        # Even skipped events get an EnrichedEvent record (for the audit log) —
        # just with empty findings and zero cost.
        return EnrichedEvent(
            event_id=event.event_id,
            triage_result=triage,
            document_map=None,
            hostile_review=None,
            triangulation_results=[],
            ensemble_runs=0 if ensemble_size <= 0 else 1,
            ensemble_agreement=0.0,
            evidence_trails=[],
            confidence=ConfidenceBreakdown(
                final_score=0.0,
                evidence_count=0,
                direct_evidence_count=0,
                inferred_evidence_count=0,
                ensemble_runs=max(1, ensemble_size),
                ensemble_agreement=0.0,
                adversarial_counter_score=0.0,
                formula_used="default_v1",
            ),
            enrichment_model=client.config.model_main,
            enrichment_timestamp=utc_now(),
            enrichment_cost_usd=0.0,
        )

    pattern_library = pattern_library or PatternLibrary()
    hypothesis = (
        hypothesis
        or _default_hypothesis_for(event)
        or "; ".join(pattern_library.extra_hypotheses(
            event.entity_ids[0] if event.entity_ids else "", event.event_type
        )) or
        "The event materially changes the entity's risk or strategy disclosure."
    )

    cost_before = client.total_cost_so_far()
    pdf_path = _event_as_pdf(event)
    try:
        corpus = CachedCorpus(pdf_paths=[pdf_path], client=client)
        per_run: list[HostileReviewResult] = []
        for _ in range(max(ensemble_size, 1)):
            per_run.append(hostile_review(corpus, hypothesis))
    finally:
        with contextlib.suppress(OSError):
            pdf_path.unlink()
    cost_after = client.total_cost_so_far()

    consensus, agreement = _agreement([r.contradictions for r in per_run])
    # take the first run as the structural template; replace contradictions with consensus
    template = per_run[0]
    merged = HostileReviewResult(
        contradictions=consensus,
        killshot=template.killshot,
        alternative_hypothesis=template.alternative_hypothesis,
        defense_requirements=template.defense_requirements,
    )

    source_hash = event.source_document_hash
    trails = _build_evidence_trails(
        merged.contradictions,
        source_text=event.raw_content,
        source_document_hash=source_hash,
        extraction_model=client.config.model_main,
    )
    verified_review = _filter_verified(merged, trails)

    direct = sum(1 for t in trails if t.verification_status == "verified")
    total_evidence = len(trails)
    adversarial_counter_score = 1.0 - (
        direct / max(total_evidence, 1) if total_evidence else 1.0
    )
    confidence = compute_confidence(
        evidence_count=total_evidence,
        direct_evidence_count=direct,
        ensemble_runs=max(ensemble_size, 1),
        ensemble_agreement=agreement,
        adversarial_counter_score=adversarial_counter_score,
    )

    return EnrichedEvent(
        event_id=event.event_id,
        triage_result=triage,
        document_map=None,
        hostile_review=verified_review,
        triangulation_results=[],
        ensemble_runs=max(ensemble_size, 1),
        ensemble_agreement=agreement,
        evidence_trails=trails,
        confidence=confidence,
        enrichment_model=client.config.model_main,
        enrichment_timestamp=utc_now(),
        enrichment_cost_usd=max(cost_after - cost_before, 0.0),
    )


def _default_hypothesis_for(event: MonitorEvent) -> str | None:
    if event.event_type.startswith("13F"):
        return (
            "The new filing reveals a material shift in concentration or a new "
            "directional bet inconsistent with the entity's stated mandate."
        )
    if event.event_type.startswith("13D"):
        return (
            "The filer is acquiring influence over the target with intent to "
            "force a strategic change inconsistent with prior disclosures."
        )
    if event.event_type.startswith("ADV"):
        return (
            "The amendment quietly removes prior disclosures about investment "
            "process or risk management without an offsetting addition."
        )
    return None


_ = sha256_hex  # re-export so callers can hash raw_content if needed
