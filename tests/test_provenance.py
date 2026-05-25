"""Tests for the provenance primitives."""

from __future__ import annotations

import pytest

from reverse_quant.provenance import (
    ConfidenceBreakdown,
    EvidenceTrail,
    compute_confidence,
    sha256_hex,
    utc_now,
    verify_quote,
)


def test_sha256_hex_deterministic():
    h1 = sha256_hex("hello world")
    h2 = sha256_hex("hello world")
    assert h1 == h2
    assert len(h1) == 64


def test_verify_quote_substring_match():
    src = "The Company hereby denies any and all positions in NIFTY constituents."
    assert verify_quote("denies any and all positions in NIFTY", src)
    # Whitespace and casing variations still match
    assert verify_quote("DENIES   ANY\nAND   ALL  POSITIONS", src)
    # A fabricated quote does NOT match
    assert not verify_quote("Berkshire Hathaway bought NIFTY", src)


def test_verify_quote_rejects_empty():
    assert not verify_quote("", "anything")
    assert not verify_quote("text", "")


def test_evidence_trail_rejects_bad_hash():
    with pytest.raises(ValueError):
        EvidenceTrail(
            claim_id="c1",
            claim_text="t",
            source_quote="q",
            source_document_hash="not-a-hash",
            source_page=1,
            extraction_model="claude-opus-4-7",
            extraction_timestamp=utc_now(),
            verification_status="verified",
            verification_method="string_match",
        )


def test_evidence_trail_accepts_valid_hash():
    h = sha256_hex("payload")
    trail = EvidenceTrail(
        claim_id="c1",
        claim_text="t",
        source_quote="q",
        source_document_hash=h,
        source_page=1,
        extraction_model="claude-opus-4-7",
        extraction_timestamp=utc_now(),
        verification_status="verified",
        verification_method="string_match",
    )
    assert trail.source_document_hash == h


def test_confidence_direct_le_total():
    with pytest.raises(ValueError):
        ConfidenceBreakdown(
            final_score=0.5,
            evidence_count=2,
            direct_evidence_count=5,
            inferred_evidence_count=0,
            ensemble_runs=1,
            ensemble_agreement=0.5,
            adversarial_counter_score=0.0,
            formula_used="default_v1",
        )


def test_compute_confidence_default_formula():
    c = compute_confidence(
        evidence_count=4,
        direct_evidence_count=4,
        ensemble_runs=3,
        ensemble_agreement=1.0,
        adversarial_counter_score=0.0,
    )
    # All direct + full ensemble agreement + no adversarial → near 1.0
    assert c.final_score == pytest.approx(1.0, abs=1e-9)
    assert c.formula_used == "default_v1"


def test_compute_confidence_low_score_when_unverified():
    c = compute_confidence(
        evidence_count=4,
        direct_evidence_count=0,   # nothing verified verbatim
        ensemble_runs=3,
        ensemble_agreement=0.0,
        adversarial_counter_score=1.0,
    )
    assert c.final_score == pytest.approx(0.0, abs=1e-9)
