"""Cost-calculator tests. Numbers below come straight from Anthropic's published pricing
(see Config defaults: $5/Mtok input, $25/Mtok output, $10/Mtok cache-write 1h, $0.50/Mtok cache-read).
"""

from __future__ import annotations

import pytest

from reverse_quant.config import get_config
from reverse_quant.cost_calculator import estimate_corpus_cost, estimate_pdf_tokens
from tests.conftest import MINIMAL_PDF_BYTES


def test_estimate_pdf_tokens_returns_positive(tmp_path):
    p = tmp_path / "x.pdf"
    p.write_bytes(MINIMAL_PDF_BYTES)
    assert estimate_pdf_tokens(p) >= 1


def test_no_cache_baseline_math(tmp_path):
    """N queries with no cache = N * prefix * input_price + output_cost."""
    p = tmp_path / "x.pdf"
    p.write_bytes(MINIMAL_PDF_BYTES)
    estimate = estimate_corpus_cost([p], expected_queries=10, avg_output_tokens=1000)
    cfg = get_config()
    prefix = estimate["prefix_tokens"]
    expected_no_cache_inputs = 10 * prefix * cfg.price_input_per_mtok / 1_000_000
    expected_no_cache_outputs = 10 * 1000 * cfg.price_output_per_mtok / 1_000_000
    expected_question_inputs = 10 * 200 * cfg.price_input_per_mtok / 1_000_000
    expected_total = expected_no_cache_inputs + expected_no_cache_outputs + expected_question_inputs
    assert estimate["no_cache_baseline_usd"] == pytest.approx(expected_total, rel=1e-9)


def test_cached_total_lower_than_baseline(tmp_path):
    p = tmp_path / "x.pdf"
    p.write_bytes(MINIMAL_PDF_BYTES * 100)  # bigger so prefix dominates
    e = estimate_corpus_cost([p], expected_queries=20)
    assert e["total_cost_usd"] < e["no_cache_baseline_usd"]
    assert 0 < e["savings_percentage"] <= 100


def test_single_query_writes_cache_but_no_reads(tmp_path):
    p = tmp_path / "x.pdf"
    p.write_bytes(MINIMAL_PDF_BYTES)
    e = estimate_corpus_cost([p], expected_queries=1)
    assert e["cache_read_cost_usd"] == 0


def test_pricing_within_1pct_of_published(tmp_path):
    """Spot check: 1M cache-write 1h tokens cost ~$10.00 exactly."""
    cfg = get_config()
    assert cfg.price_cache_write_1h_per_mtok == pytest.approx(10.0, rel=0.01)
    assert cfg.price_cache_read_per_mtok == pytest.approx(0.50, rel=0.01)
    assert cfg.price_input_per_mtok == pytest.approx(5.0, rel=0.01)
    assert cfg.price_output_per_mtok == pytest.approx(25.0, rel=0.01)
