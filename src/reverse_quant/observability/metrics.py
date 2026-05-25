"""Prometheus metric series for the monitoring pipeline.

Counters track event throughput per stage; histograms track latency; gauges
expose the rolling daily spend so the cost-overrun breaker is visible from
outside the process.

Conventions:
  - Counter names end in `_total` (Prometheus best practice)
  - Histogram buckets cover the realistic poll-cycle duration range (1ms-1h)
  - All series share `source` (monitor name) where applicable
"""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

# Prometheus text-format content-type. Re-exported so the FastAPI app
# doesn't need its own prometheus_client import.
METRICS_CONTENT_TYPE: str = CONTENT_TYPE_LATEST


def _make_registry() -> CollectorRegistry:
    """Use the default global registry by default; tests can swap."""
    return REGISTRY


_R = _make_registry()


EVENTS_POLLED = Counter(
    "reverse_quant_events_polled_total",
    "Total events returned by monitor.poll() across all sources.",
    labelnames=("source",),
    registry=_R,
)

NEW_EVENTS_AFTER_DEDUP = Counter(
    "reverse_quant_new_events_after_dedup_total",
    "Events surviving the deduplicator (new to the repository).",
    labelnames=("source",),
    registry=_R,
)

TRIAGED_EVENTS = Counter(
    "reverse_quant_triaged_events_total",
    "Events processed by the triage stage.",
    labelnames=("source",),
    registry=_R,
)

SIGNIFICANT_EVENTS = Counter(
    "reverse_quant_significant_events_total",
    "Events triage flagged as significant.",
    labelnames=("source",),
    registry=_R,
)

ENRICHED_EVENTS = Counter(
    "reverse_quant_enriched_events_total",
    "Events that went through the full / light enrichment pipeline.",
    labelnames=("source", "path"),  # path: full | light
    registry=_R,
)

BUDGET_EXHAUSTED_SKIPS = Counter(
    "reverse_quant_budget_exhausted_skips_total",
    "Enrichment passes skipped because the daily cost cap was hit.",
    labelnames=("source",),
    registry=_R,
)

ALERTS_SENT = Counter(
    "reverse_quant_alerts_sent_total",
    "Alerts successfully delivered to a channel.",
    labelnames=("channel",),
    registry=_R,
)

ALERTS_FAILED = Counter(
    "reverse_quant_alerts_failed_total",
    "Alerts that failed delivery (channel raised or returned False).",
    labelnames=("channel",),
    registry=_R,
)

MONITOR_ERRORS = Counter(
    "reverse_quant_monitor_errors_total",
    "Per-source error count from monitor.poll() raising.",
    labelnames=("source",),
    registry=_R,
)

ENRICHMENT_COST = Counter(
    "reverse_quant_enrichment_cost_usd_total",
    "Cumulative enrichment spend in USD (Counter so rate() works).",
    labelnames=("source",),
    registry=_R,
)

DAILY_SPEND = Gauge(
    "reverse_quant_daily_spend_usd",
    "Running total of enrichment cost for the current UTC day. Resets at midnight.",
    registry=_R,
)

CYCLE_DURATION = Histogram(
    "reverse_quant_cycle_duration_seconds",
    "Wall-clock duration of MonitoringOrchestrator.run_once().",
    buckets=(0.05, 0.5, 1.0, 5.0, 30.0, 60.0, 300.0, 900.0, 3600.0),
    registry=_R,
)


def metrics_handler() -> bytes:
    """Return the current metric snapshot in Prometheus text format. Plug
    into your HTTP framework (FastAPI/Starlette/Flask) at `/metrics`.

    Example (Starlette):
        from starlette.responses import Response
        from reverse_quant.observability import metrics_handler

        async def metrics(request):
            return Response(metrics_handler(), media_type="text/plain")
    """
    return generate_latest(_R)
