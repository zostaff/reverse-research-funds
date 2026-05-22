"""Cost estimator: how much will N queries against this corpus cost?

Also covers monitoring-pipeline cost projections
(see `estimate_monitoring_cost`).
"""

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


# ---------- monitoring-pipeline projections -------------------------------

# Triage uses Haiku-class; rough averages tuned to current model pricing.
_TRIAGE_INPUT_TOKENS = 1500
_TRIAGE_OUTPUT_TOKENS = 200
_ENRICHMENT_INPUT_TOKENS = 4000          # per ensemble run
_ENRICHMENT_OUTPUT_TOKENS = 800          # per ensemble run


def estimate_monitoring_cost(
    *,
    events_per_day: int,
    enrichment_fraction: float = 0.05,
    ensemble_size: int = 3,
    config: Config | None = None,
) -> dict[str, Any]:
    """Project daily / monthly monitoring spend.

    events_per_day: number of MonitorEvents the layer is expected to produce.
    enrichment_fraction: fraction of events that survive triage (0..1).
    ensemble_size: how many independent enrichment runs per significant event.
    """
    cfg = config or get_config()
    if not 0.0 <= enrichment_fraction <= 1.0:
        raise ValueError("enrichment_fraction must be in [0, 1]")

    # Triage cost: every event, cheap model.
    triage_in = events_per_day * _TRIAGE_INPUT_TOKENS
    triage_out = events_per_day * _TRIAGE_OUTPUT_TOKENS
    # Approximate Haiku pricing as ~20% of Opus for input, ~20% for output.
    haiku_in_rate = cfg.price_input_per_mtok * 0.2
    haiku_out_rate = cfg.price_output_per_mtok * 0.2
    triage_cost = (
        triage_in * haiku_in_rate / 1_000_000
        + triage_out * haiku_out_rate / 1_000_000
    )

    # Enrichment cost: only on the enriched subset, ensemble_size runs each.
    enriched_events = events_per_day * enrichment_fraction
    enrichment_in = enriched_events * ensemble_size * _ENRICHMENT_INPUT_TOKENS
    enrichment_out = enriched_events * ensemble_size * _ENRICHMENT_OUTPUT_TOKENS
    enrichment_cost = (
        enrichment_in * cfg.price_input_per_mtok / 1_000_000
        + enrichment_out * cfg.price_output_per_mtok / 1_000_000
    )

    daily = triage_cost + enrichment_cost
    return {
        "events_per_day": events_per_day,
        "enrichment_fraction": enrichment_fraction,
        "ensemble_size": ensemble_size,
        "triage_cost_per_day_usd": triage_cost,
        "triage_cost_per_event_usd": triage_cost / max(events_per_day, 1),
        "enrichment_cost_per_day_usd": enrichment_cost,
        "enrichment_cost_per_event_usd": enrichment_cost / max(enriched_events, 1)
        if enriched_events > 0
        else 0.0,
        "total_cost_per_day_usd": daily,
        "total_cost_per_month_usd": daily * 30,
    }
