"""Smoke tests for the MCP server: prompts and tools resolve and return non-empty text.

We don't spin up a real MCP transport here — the FastMCP decorators are transparent,
so calling the wrapped functions directly is enough to catch breakage in prompt
templates, missing files, or argument-substitution bugs.
"""

from __future__ import annotations

import pytest

from reverse_quant.mcp_server import (
    adversarial_interrogation,
    corpus_index,
    document_map,
    ensemble,
    get_technique_instructions,
    hostile_review,
    list_corpus_documents,
    temporal_diff,
    triangulation,
)


def _text(prompt_result: object) -> str:
    """FastMCP's prompt decorator may wrap return values. Pull the text out."""
    if isinstance(prompt_result, str):
        return prompt_result
    # FastMCP may return PromptMessage / list[PromptMessage]
    text = getattr(prompt_result, "content", None)
    if text is not None:
        return getattr(text, "text", str(text))
    return str(prompt_result)


def test_document_map_prompt_loads():
    out = _text(document_map())
    assert "document analyst" in out.lower()


def test_hostile_review_substitutes_hypothesis():
    h = "respondent ran a leveraged short straddle on weekly BANKNIFTY options"
    out = _text(hostile_review(h))
    assert h in out
    assert "{{HYPOTHESIS}}" not in out
    # critical anti-hallucination clause must be present verbatim
    assert "NEVER fabricate contradictions" in out


def test_adversarial_substitutes_all_placeholders():
    out = _text(
        adversarial_interrogation(
            document_role="regulator",
            adversary_role="defendant counsel",
            n_weaknesses=5,
        )
    )
    assert "regulator" in out
    assert "defendant counsel" in out
    assert "{{N}}" not in out
    assert "{{DOCUMENT_ROLE}}" not in out
    assert "{{ADVERSARY_ROLE}}" not in out


def test_triangulation_includes_claim():
    out = _text(triangulation("Fund used ML to detect order-flow signals."))
    assert "Fund used ML" in out
    assert "SOURCE A" in out  # the wrapper text


def test_temporal_diff_includes_fund_name():
    out = _text(temporal_diff("Example Capital Management"))
    assert "Example Capital Management" in out


def test_ensemble_lists_frames():
    out = _text(ensemble("frame_one,frame_two,frame_three"))
    assert "frame_one" in out and "frame_two" in out and "frame_three" in out
    assert "convergence_points" in out


def test_list_corpus_documents_returns_list():
    docs = list_corpus_documents()
    assert isinstance(docs, list)
    # If the SEBI PDF is downloaded it should appear; otherwise list is empty.
    for d in docs:
        assert {"name", "absolute_path", "size_bytes"} <= set(d.keys())


def test_corpus_index_resource_text():
    out = corpus_index()
    assert isinstance(out, str)
    assert len(out) > 0


def test_get_technique_instructions_rejects_unknown():
    with pytest.raises(ValueError):
        get_technique_instructions("not_a_technique")


def test_get_technique_instructions_returns_prompt_body():
    for t in ("document_map", "hostile_review", "adversarial", "triangulation", "temporal_diff"):
        body = get_technique_instructions(t)
        assert isinstance(body, str)
        assert len(body) > 100
