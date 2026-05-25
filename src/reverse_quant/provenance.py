"""Provenance primitives shared across the monitoring layer.

Every claim that flows through triage → enrichment → alert MUST carry an
`EvidenceTrail`. Every confidence score MUST carry a `ConfidenceBreakdown`.
Pydantic validation rejects monitoring records that lack provenance — this is
the single most important rule of the monitoring layer.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

VerificationStatus = Literal["verified", "unverified", "failed"]
VerificationMethod = Literal["string_match", "regex", "manual", "skipped"]


def sha256_hex(content: str | bytes) -> str:
    """Deterministic SHA-256 over the byte representation of `content`."""
    if isinstance(content, str):
        content = content.encode("utf-8")
    return hashlib.sha256(content).hexdigest()


def utc_now() -> datetime:
    return datetime.now(UTC)


# ---------- normalization for quote verification ---------------------------

_WS_RE = re.compile(r"\s+")


def _normalize(text: str) -> str:
    """Collapse all whitespace, strip combining accents, casefold.

    PDFs reflow whitespace and hyphenation aggressively; strict equality fails
    in practice. Substring-match on the normalized form is the cheapest robust
    form of "did the model quote real text".
    """
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = _WS_RE.sub(" ", text).strip().casefold()
    return text


def verify_quote(
    quote: str,
    source_text: str,
    *,
    method: VerificationMethod = "string_match",
) -> bool:
    """Return True iff `quote` appears in `source_text` under the chosen method.

    Anti-hallucination foundation: every quoted text the model emits is run
    through this BEFORE being persisted.
    """
    if not quote.strip() or not source_text:
        return False
    if method == "string_match":
        return _normalize(quote) in _normalize(source_text)
    if method == "regex":
        try:
            return re.search(quote, source_text) is not None
        except re.error:
            return False
    # method == "manual" means caller has already verified out-of-band.
    return method == "manual"


# ---------- models ---------------------------------------------------------


class EvidenceTrail(BaseModel):
    claim_id: str
    claim_text: str
    source_quote: str = Field(description="Verbatim quote from the source — no paraphrasing.")
    source_document_hash: str
    source_page: int | None = None
    extraction_model: str
    extraction_timestamp: datetime
    verification_status: VerificationStatus
    verification_method: VerificationMethod

    @field_validator("source_document_hash")
    @classmethod
    def _hex_hash(cls, v: str) -> str:
        if len(v) != 64 or not all(c in "0123456789abcdef" for c in v.lower()):
            raise ValueError("source_document_hash must be a 64-char hex SHA-256")
        return v.lower()


class ConfidenceBreakdown(BaseModel):
    final_score: float = Field(ge=0.0, le=1.0)
    evidence_count: int = Field(ge=0)
    direct_evidence_count: int = Field(ge=0)
    inferred_evidence_count: int = Field(ge=0)
    ensemble_runs: int = Field(ge=1)
    ensemble_agreement: float = Field(ge=0.0, le=1.0)
    adversarial_counter_score: float = Field(ge=0.0, le=1.0)
    formula_used: str

    @field_validator("direct_evidence_count")
    @classmethod
    def _direct_le_total(cls, v: int, info) -> int:  # type: ignore[no-untyped-def]
        total = info.data.get("evidence_count")
        if total is not None and v > total:
            raise ValueError("direct_evidence_count cannot exceed evidence_count")
        return v


# ---------- default aggregation formula -----------------------------------


def compute_confidence(
    *,
    evidence_count: int,
    direct_evidence_count: int,
    ensemble_runs: int,
    ensemble_agreement: float,
    adversarial_counter_score: float,
) -> ConfidenceBreakdown:
    """Default confidence aggregator. Conservative on adversarial findings.

    final = direct_ratio * 0.4 + ensemble_agreement * 0.4
          + (1 - adversarial_counter_score) * 0.2
    Clipped to [0,1].
    """
    direct_ratio = direct_evidence_count / max(evidence_count, 1)
    raw = (
        0.4 * direct_ratio
        + 0.4 * ensemble_agreement
        + 0.2 * (1.0 - adversarial_counter_score)
    )
    final = max(0.0, min(1.0, raw))
    return ConfidenceBreakdown(
        final_score=final,
        evidence_count=evidence_count,
        direct_evidence_count=direct_evidence_count,
        inferred_evidence_count=max(evidence_count - direct_evidence_count, 0),
        ensemble_runs=ensemble_runs,
        ensemble_agreement=ensemble_agreement,
        adversarial_counter_score=adversarial_counter_score,
        formula_used="default_v1",
    )
