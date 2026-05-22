"""Pipeline-layer deduplicator. Backed by EventRepository; monitors stay stateless."""

from __future__ import annotations

from collections.abc import Iterable

from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.storage.repository import EventRepository


class Deduplicator:
    """Filter out events whose `event_id` has already been persisted."""

    def __init__(self, repository: EventRepository) -> None:
        self.repository = repository

    def filter_new(self, events: Iterable[MonitorEvent]) -> list[MonitorEvent]:
        new: list[MonitorEvent] = []
        seen_in_batch: set[str] = set()
        for ev in events:
            if ev.event_id in seen_in_batch:
                continue
            seen_in_batch.add(ev.event_id)
            if not self.repository.event_exists(ev.event_id):
                new.append(ev)
        return new
