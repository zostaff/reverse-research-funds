"""Prometheus metrics + FastAPI ops surface for the monitoring loop.

Importing this module registers the metric series; the orchestrator updates
them in `run_once()`. `create_app(repository)` builds the FastAPI app
exposing `/health`, `/metrics`, `/events`, and `/alerts/{id}`.

Migration to OpenTelemetry: replace the Counter/Histogram/Gauge instances
with their OTEL equivalents — the orchestrator only sees the abstraction
in `metrics.py`, so the swap is local.
"""

from reverse_quant.observability.app import create_app
from reverse_quant.observability.metrics import (
    ALERTS_FAILED,
    ALERTS_SENT,
    BUDGET_EXHAUSTED_SKIPS,
    CYCLE_DURATION,
    DAILY_SPEND,
    ENRICHED_EVENTS,
    ENRICHMENT_COST,
    EVENTS_POLLED,
    METRICS_CONTENT_TYPE,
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
    "METRICS_CONTENT_TYPE",
    "MONITOR_ERRORS",
    "NEW_EVENTS_AFTER_DEDUP",
    "SIGNIFICANT_EVENTS",
    "TRIAGED_EVENTS",
    "create_app",
    "metrics_handler",
]
