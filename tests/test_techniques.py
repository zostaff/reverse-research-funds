"""Technique-level tests against the mocked Anthropic SDK."""

from __future__ import annotations

import json
from pathlib import Path

from reverse_quant.corpus import CachedCorpus
from reverse_quant.techniques import (
    Contradiction,
    DocumentMap,
    FactualWeakness,
    HostileReviewResult,
    LanguageChange,
    adversarial_interrogation,
    extract_document_map,
    hostile_review,
    multi_version_evolution,
    run_ensemble,
    temporal_diff,
    triangulate_claim,
)
from tests.conftest import make_response


def test_hostile_review_returns_pydantic(tiny_pdf: Path, fake_client_factory):
    payload = {
        "contradictions": [
            {
                "quote": "We do not hold positions in NIFTY.",
                "page_ref": "p.14",
                "why_it_contradicts": "Hypothesis says we do.",
            }
        ],
        "killshot": "Table 3 lists NIFTY positions.",
        "alternative_hypothesis": "Delta-neutral hedge book.",
        "defense_requirements": ["Delta decomposition"],
    }
    client, _ = fake_client_factory([make_response(json.dumps(payload))])
    corpus = CachedCorpus(pdf_paths=[tiny_pdf], client=client)
    result = hostile_review(corpus, "fund manipulated index")
    assert isinstance(result, HostileReviewResult)
    assert isinstance(result.contradictions[0], Contradiction)
    assert result.killshot is not None


def test_hostile_review_empty_contradictions_ok(tiny_pdf: Path, fake_client_factory):
    """The prompt promises empty list when no contradictions; the technique must accept it."""
    payload = {
        "contradictions": [],
        "killshot": None,
        "alternative_hypothesis": "Standard market making.",
        "defense_requirements": [],
    }
    client, _ = fake_client_factory([make_response(json.dumps(payload))])
    corpus = CachedCorpus(pdf_paths=[tiny_pdf], client=client)
    result = hostile_review(corpus, "trivial hypothesis")
    assert result.contradictions == []


def test_document_map_extraction(tiny_pdf: Path, fake_client_factory):
    payload = {
        "title": "Sample Order",
        "document_type": "SEBI order",
        "entities": ["Acme Capital"],
        "instruments": ["NIFTY weekly options"],
        "timeframes": ["2024-01-01 to 2024-12-31"],
        "alleged_actions": [
            {"actor": "Acme", "action": "bought", "when": "2024-06-01", "page_ref": "p.7"}
        ],
        "monetary_figures": [
            {"amount": "1.2B", "currency": "INR", "context": "alleged profit", "page_ref": "p.9"}
        ],
        "regulatory_articles": ["PFUTP 4(2)(e)"],
        "key_tables": ["Table 3 — top participants"],
    }
    client, _ = fake_client_factory([make_response(json.dumps(payload))])
    result = extract_document_map(tiny_pdf, client=client)
    assert isinstance(result, DocumentMap)
    assert result.entities == ["Acme Capital"]


def test_temporal_diff_returns_changes(fake_client_factory):
    payload = {
        "changes": [
            {
                "category": "ai_ml_usage",
                "old_wording": "We employ ML.",
                "new_wording": "REMOVED",
                "hypothesis": "Stopped advertising ML.",
                "severity": "strategically_significant",
            }
        ]
    }
    client, _ = fake_client_factory([make_response(json.dumps(payload))])
    changes = temporal_diff("old text", "new text", "FundX", client=client)
    assert len(changes) == 1
    assert isinstance(changes[0], LanguageChange)
    assert changes[0].new_wording == "REMOVED"


def test_multi_version_evolution(fake_client_factory):
    payload = {
        "by_year": {"2019": "added X", "2022": "removed Y"},
        "by_category": {"ai_ml_usage": "ramp then quiet"},
        "narrative": "Fund expanded ML disclosures then pulled back.",
    }
    client, _ = fake_client_factory([make_response(json.dumps(payload))])
    e = multi_version_evolution({2019: "a", 2022: "b"}, "FundX", client=client)
    assert 2019 in e.by_year
    assert "ai_ml_usage" in e.by_category


def test_triangulate_claim(fake_client_factory):
    payload = {
        "claim": "Fund used ML.",
        "source_a_quote": "We employ supervised learning models.",
        "source_b_status": "supports",
        "source_b_quote": "ML engineer posting.",
        "source_c_status": "silent",
        "source_c_quote": None,
        "confidence": "medium",
        "reasoning": "Two independent supports, third silent.",
    }
    client, _ = fake_client_factory([make_response(json.dumps(payload))])
    result = triangulate_claim("Fund used ML.", "A", "B", "C", client=client)
    assert result.confidence == "medium"
    assert result.source_c_quote is None


def test_run_ensemble(tiny_pdf: Path, fake_client_factory):
    # 3 frame responses + 1 meta
    def frame(f: str, conf: float) -> dict:
        return {
            "frame": f,
            "conclusion": f"under {f} framing this looks like X",
            "supporting_evidence": ["q1", "q2"],
            "confidence": conf,
        }

    meta = {
        "convergence_points": ["both sides agree morning volume was elevated"],
        "divergence_points": ["intent"],
        "meta_analysis": "Facts agree, interpretations differ.",
    }
    responses = [
        make_response(json.dumps(frame("manipulation", 0.6))),
        make_response(json.dumps(frame("legitimate_market_making", 0.5))),
        make_response(json.dumps(frame("third_explanation", 0.2))),
        make_response(json.dumps(meta)),
    ]
    client, _ = fake_client_factory(responses)
    corpus = CachedCorpus(pdf_paths=[tiny_pdf], client=client)
    out = run_ensemble(corpus)
    assert len(out["frame_results"]) == 3
    assert "convergence_points" in out
    assert isinstance(out["meta_analysis"], str)


def test_adversarial_interrogation(tiny_pdf: Path, fake_client_factory):
    payload = {
        "weaknesses": [
            {
                "assertion": "respondent had largest position",
                "page_ref": "p.31",
                "cited_evidence": "Table 5",
                "factual_challenge": "Hedges inflated apparent exposure.",
                "rebuttal_data_needed": "Delta-decomposed daily exposure.",
            }
        ]
    }
    client, _ = fake_client_factory([make_response(json.dumps(payload))])
    corpus = CachedCorpus(pdf_paths=[tiny_pdf], client=client)
    out = adversarial_interrogation(
        corpus, document_role="regulator", adversary_role="defense", n_weaknesses=5
    )
    assert len(out) == 1
    assert isinstance(out[0], FactualWeakness)
