"""APScheduler wrapper around `MonitoringOrchestrator.run_once`.

The orchestrator's `run_forever` is a simple asyncio loop adequate for dev
and demos. For production-style "fire `run_once` every N seconds with
guarantees about overlap, cron-like calendar scheduling, and graceful
shutdown" semantics, use this wrapper. It is intentionally thin — APScheduler
already does the hard part.

Production-grade alternative: a Kubernetes CronJob calling `run_monitor.py
--once` per cron tick (see deploy/k8s-cronjob.yaml). That avoids running a
long-lived daemon at all.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import structlog
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

if TYPE_CHECKING:
    from reverse_quant.pipelines.orchestrator import MonitoringOrchestrator

log = structlog.get_logger(__name__)


class MonitoringScheduler:
    """Schedules `run_once` on a fixed interval. Prevents overlapping runs."""

    def __init__(
        self,
        orchestrator: MonitoringOrchestrator,
        *,
        interval_seconds: int = 600,
        max_instances: int = 1,
        coalesce: bool = True,
    ) -> None:
        if interval_seconds < 30:
            raise ValueError("interval_seconds must be >= 30 (avoid hammering sources)")
        self.orchestrator = orchestrator
        self.interval_seconds = interval_seconds
        self._scheduler = AsyncIOScheduler()
        self._max_instances = max_instances
        self._coalesce = coalesce
        self._running = False

    async def _run_cycle(self) -> None:
        try:
            stats = await self.orchestrator.run_once()
            log.info("scheduler.cycle_complete", **stats)
        except Exception as exc:
            log.exception("scheduler.cycle_failed", error=str(exc))

    def start(self) -> None:
        if self._running:
            return
        self._scheduler.add_job(
            self._run_cycle,
            trigger=IntervalTrigger(seconds=self.interval_seconds),
            id="monitoring_cycle",
            max_instances=self._max_instances,
            coalesce=self._coalesce,
            misfire_grace_time=self.interval_seconds,
            replace_existing=True,
        )
        self._scheduler.start()
        self._running = True
        log.info("scheduler.started", interval_seconds=self.interval_seconds)

    def shutdown(self, *, wait: bool = True) -> None:
        if not self._running:
            return
        self._scheduler.shutdown(wait=wait)
        self._running = False
        log.info("scheduler.shutdown")

    async def serve_forever(self) -> None:
        """Start the scheduler and block until cancelled."""
        self.start()
        try:
            stop = asyncio.Event()
            await stop.wait()
        finally:
            self.shutdown()
