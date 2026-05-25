"""FastAPI app exposing `/health`, `/metrics`, and read-only event lookups.

This is the operator-facing HTTP surface for the monitoring loop. Mount it
behind `uvicorn` (or any ASGI server) when running `run_monitor.py --serve`.

Endpoints:
  - GET /health           → liveness + readiness
  - GET /metrics          → Prometheus exposition (text/plain v0.0.4)
  - GET /events?limit=N   → last N event rows (no raw_content for size)
  - GET /alerts/{id}      → full provenance trace for an alert (read-only)

Security: there is intentionally NO authentication on these endpoints. They
are read-only and contain no secrets (raw_content is redacted on write).
DO NOT expose them publicly without an ingress that adds auth. See
docs/PRODUCTION_TODO.md.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Response

from reverse_quant.observability.metrics import (
    DAILY_SPEND,
    METRICS_CONTENT_TYPE,
    metrics_handler,
)
from reverse_quant.storage.repository import EventRepository


def create_app(repo: EventRepository, *, version: str = "0.1.0") -> FastAPI:
    """Build the FastAPI app bound to the given repository.

    Importantly, this takes a repository INSTANCE (not a URL). The caller owns
    the SQLAlchemy engine — the same one the orchestrator writes to. That way
    /metrics and /events reflect the live pipeline state.
    """
    app = FastAPI(
        title="reverse-quant monitoring",
        version=version,
        docs_url=None,  # no public API surface; OpenAPI off
        redoc_url=None,
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        """Liveness probe. Returns 200 unless the DB is unreachable."""
        try:
            with repo.engine.connect() as conn:
                conn.exec_driver_sql("SELECT 1")
        except Exception as exc:
            raise HTTPException(503, f"db_unhealthy: {exc}") from exc
        return {"status": "ok", "version": version}

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=metrics_handler(), media_type=METRICS_CONTENT_TYPE)

    @app.get("/events")
    async def list_events(limit: int = 50) -> dict[str, Any]:
        """Recent events (last N). Strips raw_content for response size."""
        limit = max(1, min(limit, 500))
        rows = repo.list_events(limit=limit)
        return {
            "count": len(rows),
            "events": [
                {
                    "id": e.id,
                    "source": e.source,
                    "source_url": e.source_url,
                    "source_document_hash": e.source_document_hash,
                    "event_type": e.event_type,
                    "fetch_timestamp": e.fetch_timestamp.isoformat(),
                }
                for e in rows
            ],
        }

    @app.get("/alerts/{alert_id}")
    async def trace(alert_id: str) -> dict[str, Any]:
        try:
            return repo.trace_alert(alert_id)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/budget")
    async def budget() -> dict[str, float]:
        """Current daily spend, exposed for dashboards."""
        try:
            value = float(DAILY_SPEND._value.get())
        except Exception:
            value = 0.0
        return {"daily_spend_usd": value}

    return app
