"""SQLAlchemy v2 declarative models for the monitoring pipeline.

Schema design rules:
  - Every row carries the columns required by the provenance contract
    (source_url, source_document_hash, fetch_timestamp).
  - Foreign keys cascade; deleting an Event removes its triage / enrichment /
    alerts. This matches the operational semantic: an event is the unit.
  - Pydantic models are not stored directly; the repository handles
    JSON-serialising the bits that don't decompose to columns cleanly
    (metadata, evidence_trails, confidence breakdown).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Event(Base):
    __tablename__ = "events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source: Mapped[str] = mapped_column(String(64), index=True)
    source_url: Mapped[str] = mapped_column(Text)
    source_document_hash: Mapped[str] = mapped_column(String(64), index=True)
    fetch_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_content: Mapped[str] = mapped_column(Text)
    entity_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")

    triage: Mapped[Triage | None] = relationship(
        back_populates="event", cascade="all, delete-orphan", uselist=False
    )
    enrichment: Mapped[Enrichment | None] = relationship(
        back_populates="event", cascade="all, delete-orphan", uselist=False
    )
    alerts: Mapped[list[Alert]] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )


class Triage(Base):
    __tablename__ = "triage_results"

    event_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    is_significant: Mapped[bool]
    significance_score: Mapped[float] = mapped_column(Float)
    triage_model: Mapped[str] = mapped_column(String(64))
    triage_prompt_version: Mapped[str] = mapped_column(String(16), default="v1")
    triage_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reasoning: Mapped[str] = mapped_column(Text)
    suggested_enrichment: Mapped[str] = mapped_column(String(16))

    event: Mapped[Event] = relationship(back_populates="triage")


class Enrichment(Base):
    __tablename__ = "enrichments"

    event_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("events.id", ondelete="CASCADE"), primary_key=True
    )
    enrichment_model: Mapped[str] = mapped_column(String(64))
    enrichment_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    enrichment_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    ensemble_runs: Mapped[int] = mapped_column(Integer)
    ensemble_agreement: Mapped[float] = mapped_column(Float)

    document_map_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    hostile_review_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    triangulation_results_json: Mapped[str] = mapped_column(Text, default="[]")
    evidence_trails_json: Mapped[str] = mapped_column(Text, default="[]")
    confidence_json: Mapped[str] = mapped_column(Text)

    event: Mapped[Event] = relationship(back_populates="enrichment")


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(32))
    sent_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    delivery_status: Mapped[str] = mapped_column(String(16))
    payload_json: Mapped[str] = mapped_column(Text)

    event: Mapped[Event] = relationship(back_populates="alerts")


class MonitorCursor(Base):
    """Per-monitor / per-entity / per-form high-watermark for incremental polling.

    Without this, every poll re-fetches the historical tail (last N filings per
    form per CIK) and relies on the Deduplicator to drop them. With it, each
    monitor's `_poll` filters Atom entries by `updated > last_seen_at` before
    even constructing a MonitorEvent.
    """

    __tablename__ = "monitor_cursors"

    # Composite primary key: (source, entity_id, event_type)
    source: Mapped[str] = mapped_column(String(64), primary_key=True)
    entity_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
