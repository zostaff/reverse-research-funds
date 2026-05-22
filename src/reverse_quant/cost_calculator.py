"""Cost estimator: how much will N queries against this corpus cost?"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from reverse_quant.config import Config, get_config

# Heuristic: average PDF page is ~750 tokens when passed through Anthropic's
# native PDF understanding (varies with density). Reasonable default for budgeting.
TOKENS_PER_PDF_PAGE = 750
# Fallback when we cannot count pages: characters per token in raw bytes.
BYTES_PER_TOKEN_FALLBACK = 4


def _count_pdf_pages(path: Path) -> int:
    """Count pages without a heavy dependency. Looks for /Type /Page markers.

    Not perfect — encrypted or compressed PDFs may under-count. Fine for budgeting.
    """
    try:
        raw = path.read_bytes()
    except OSError:
        return 0
    # Conservative: matches "/Type /Page" not "/Pages"
    count = raw.count(b"/Type /Page") - raw.count(b"/Type /Pages")
    return max(count, 1)


def estimate_pdf_tokens(path: Path) -> int:
    """Estimate token count for a single PDF."""
    pages = _count_pdf_pages(path)
    if pages > 0:
        return pages * TOKENS_PER_PDF_PAGE
    size = path.stat().st_size if path.exists() else 0
    return max(size // BYTES_PER_TOKEN_FALLBACK, 1)


def estimate_corpus_cost(
    pdf_paths: list[Path],
    expected_queries: int,
    *,
    model: str | None = None,
    avg_output_tokens: int = 1000,
    config: Config | None = None,
) -> dict[str, Any]:
    """Estimate full-run cost of N queries against a cached corpus."""
    cfg = config or get_config()
    model = model or cfg.model_main

    prefix_tokens = sum(estimate_pdf_tokens(Path(p)) for p in pdf_paths)

    # 1h cache: write once at 2x input, then read N-1 times at 0.1x input.
    cache_write_cost = prefix_tokens * cfg.price_cache_write_1h_per_mtok / 1_000_000
    cache_reads = max(expected_queries - 1, 0)
    cache_read_cost = cache_reads * prefix_tokens * cfg.price_cache_read_per_mtok / 1_000_000

    # Each query also has a small non-cached suffix (the question itself). Approximate.
    question_tokens = 200  # plausible average
    standard_input_cost = (
        expected_queries * question_tokens * cfg.price_input_per_mtok / 1_000_000
    )
    output_cost = (
        expected_queries * avg_output_tokens * cfg.price_output_per_mtok / 1_000_000
    )
    total = cache_write_cost + cache_read_cost + standard_input_cost + output_cost

    no_cache_baseline = (
        expected_queries * prefix_tokens * cfg.price_input_per_mtok / 1_000_000
        + standard_input_cost
        + output_cost
    )
    savings_pct = (
        100.0 * (no_cache_baseline - total) / no_cache_baseline
        if no_cache_baseline > 0
        else 0.0
    )

    return {
        "model": model,
        "n_documents": len(pdf_paths),
        "prefix_tokens": prefix_tokens,
        "expected_queries": expected_queries,
        "total_input_tokens": prefix_tokens + expected_queries * question_tokens,
        "cache_write_cost_usd": cache_write_cost,
        "cache_read_cost_usd": cache_read_cost,
        "standard_input_cost_usd": standard_input_cost,
        "estimated_output_cost_usd": output_cost,
        "total_cost_usd": total,
        "cost_per_query_after_cache_usd": (cache_read_cost + standard_input_cost + output_cost)
        / max(cache_reads, 1)
        if cache_reads > 0
        else total,
        "no_cache_baseline_usd": no_cache_baseline,
        "savings_vs_no_cache_usd": no_cache_baseline - total,
        "savings_percentage": savings_pct,
    }
