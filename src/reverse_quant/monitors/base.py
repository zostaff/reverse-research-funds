"""Monitor protocol + the canonical `MonitorEvent`.

Every monitor returns `MonitorEvent`s with the full provenance contract
already populated — there is no "minimal event" that gets enriched later.
A monitor that cannot supply `source_url`, `source_document_hash`, and
`fetch_timestamp` MUST raise instead of returning a partial event.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field, field_validator

from reverse_quant.provenance import sha256_hex


class MonitorEvent(BaseModel):
    event_id: str = Field(description="Deterministic hash for deduplication.")
    source: str
    source_url: str
    source_document_hash: str = Field(description="SHA-256 of fetched content (hex).")
    fetch_timestamp: datetime
    raw_content: str
    entity_ids: list[str] = Field(default_factory=list)
    event_type: str
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("source_document_hash")
    @classmethod
    def _hex_hash(cls, v: str) -> str:
        if len(v) != 64 or not all(c in "0123456789abcdef" for c in v.lower()):
            raise ValueError("source_document_hash must be 64-char hex SHA-256")
        return v.lower()


def make_event_id(source: str, source_url: str, *, extra: str = "") -> str:
    """Stable event ID. `source + source_url [+ extra]` → SHA-256, truncated."""
    payload = f"{source}|{source_url}|{extra}"
    return sha256_hex(payload)[:32]


@runtime_checkable
class Monitor(Protocol):
    """Structural protocol every monitor implements.

    Monitors are stateless wrt event history; the pipeline-layer deduplicator
    keeps the "what have I seen" memory in SQLite.
    """

    source_name: str
    poll_interval_seconds: int

    async def poll(self) -> list[MonitorEvent]:
        """One polling cycle. Returns 0..N events for the watched entities."""
        ...

    async def fetch_full_content(self, event_id: str) -> str:
        """Re-fetch the full document for an event by ID. Used by enrichment
        when raw_content was truncated at poll time."""
        ...
