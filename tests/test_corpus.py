"""Tests for CachedCorpus with a mocked Anthropic SDK."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from reverse_quant.corpus import CachedCorpus
from tests.conftest import make_response


def test_corpus_requires_pdfs(fake_client_factory):
    client, _ = fake_client_factory([])
    with pytest.raises(ValueError):
        CachedCorpus(pdf_paths=[], client=client)


def test_first_query_writes_cache(tiny_pdf: Path, fake_client_factory):
    client, sdk = fake_client_factory(
        [make_response("hello", input_tokens=10, cache_creation=500)]
    )
    corpus = CachedCorpus(pdf_paths=[tiny_pdf], client=client)
    out = corpus.query("hi")
    assert out == "hello"
    assert corpus.queries_executed == 1
    sent = sdk.calls[0]
    blocks = sent["messages"][0]["content"]
    doc_blocks = [b for b in blocks if b.get("type") == "document"]
    assert len(doc_blocks) == 1
    assert doc_blocks[-1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}


def test_cost_report_shape(tiny_pdf: Path, fake_client_factory):
    client, _ = fake_client_factory(
        [
            make_response("r1", input_tokens=10, cache_creation=1000, output_tokens=100),
            make_response("r2", input_tokens=10, cache_read=1000, output_tokens=100),
        ]
    )
    corpus = CachedCorpus(pdf_paths=[tiny_pdf], client=client)
    corpus.query("q1")
    corpus.query("q2")
    report = corpus.cost_report()
    expected_keys = {
        "cache_write_cost_usd",
        "cache_read_cost_usd",
        "standard_input_cost_usd",
        "output_cost_usd",
        "total_cost_usd",
        "queries_executed",
        "cost_per_query_usd",
        "no_cache_baseline_usd",
        "savings_vs_no_cache_usd",
        "savings_percentage",
    }
    assert expected_keys.issubset(report.keys())
    assert report["queries_executed"] == 2
    assert report["total_cost_usd"] > 0
    # 1h cache write = $10/Mtok, 1k tokens => $0.01
    assert report["cache_write_cost_usd"] == pytest.approx(0.01)
    # cache read = $0.50/Mtok, 1k tokens => $0.0005
    assert report["cache_read_cost_usd"] == pytest.approx(0.0005)


def test_query_json_validates_schema(tiny_pdf: Path, fake_client_factory):
    from pydantic import BaseModel

    class Schema(BaseModel):
        a: int
        b: str

    client, _ = fake_client_factory(
        [make_response(json.dumps({"a": 1, "b": "ok"}))]
    )
    corpus = CachedCorpus(pdf_paths=[tiny_pdf], client=client)
    result = corpus.query_json("anything", Schema)
    assert isinstance(result, Schema)
    assert result.a == 1
    assert result.b == "ok"
