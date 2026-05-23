"""Prometheus metrics for the monitoring loop.

Importing this module registers the metric series; the orchestrator updates
them in `run_once()`. Expose them via `prometheus_client.start_http_server`
or an ASGI middleware (e.g. starlette + `make_asgi_app()`).

Migration to OpenTelemetry: replace the Counter/Histogram/Gauge instances
with their OTEL equivalents — the orchestrator only sees the abstraction
in `metrics.py`, so the swap is local.
"""

from reverse_quant.observability.metrics import (
    ALERTS_FAILED,
    ALERTS_SENT,
    BUDGET_EXHAUSTED_SKIPS,
    CYCLE_DURATION,
    DAILY_SPEND,
    ENRICHED_EVENTS,
    ENRICHMENT_COST,
    EVENTS_POLLED,
    MONITOR_ERRORS,
    NEW_EVENTS_AFTER_DEDUP,
    SIGNIFICANT_EVENTS,
    TRIAGED_EVENTS,
    metrics_handler,
)

__all__ = [
    "ALERTS_FAILED",
    "ALERTS_SENT",
    "BUDGET_EXHAUSTED_SKIPS",
    "CYCLE_DURATION",
    "DAILY_SPEND",
    "ENRICHED_EVENTS",
    "ENRICHMENT_COST",
    "EVENTS_POLLED",
    "MONITOR_ERRORS",
    "NEW_EVENTS_AFTER_DEDUP",
    "SIGNIFICANT_EVENTS",
    "TRIAGED_EVENTS",
    "metrics_handler",
]
