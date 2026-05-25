"""Data-access layer. The only module that touches SQLAlchemy ORM session calls.

The repository takes the Pydantic models from the monitoring layer and persists
them with provenance-preserving JSON columns. To migrate to Postgres later,
replace `engine_from_url` and reuse this entire module unchanged.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from reverse_quant.redaction import redact
from reverse_quant.storage.models import (
    Alert,
    Base,
    Enrichment,
    Event,
    MonitorCursor,
    Triage,
)

log = structlog.get_logger(__name__)

# Allowlist of source-URL hosts the repository will persist events from.
# Refusal is a hard error — protects against a misbehaving / compromised monitor
# poisoning the DB with attacker-controlled URLs.
DEFAULT_ALLOWED_HOSTS: frozenset[str] = frozenset({
    "www.sec.gov",
    "efts.sec.gov",
    "data.sec.gov",
    "www.sebi.gov.in",
    "www.fca.org.uk",
    "www.esma.europa.eu",
    "www.bafin.de",
    "www.uspto.gov",
    "developer.uspto.gov",
    "assignment.uspto.gov",
    "assignment-api.uspto.gov",
    "patentsview.org",
    "www.courtlistener.com",
    "api.github.com",
    "github.com",
})


class DisallowedSourceURLError(ValueError):
    """Raised when an event's source_url host is not on the allowlist."""


def engine_from_url(url: str = "sqlite:///reverse_quant.db", *, echo: bool = False) -> Engine:
    """Build an SQLAlchemy engine. SQLite by default; Postgres in production.

    For SQLite `:memory:` we use a StaticPool so the single underlying
    connection (and therefore the schema) is shared across threads — without
    this, the FastAPI TestClient (which runs the app in a worker thread) sees
    an empty DB.
    """
    kwargs: dict[str, Any] = {"echo": echo, "future": True}
    if url == "sqlite:///:memory:" or url == "sqlite://":
        from sqlalchemy.pool import StaticPool

        kwargs["poolclass"] = StaticPool
        kwargs["connect_args"] = {"check_same_thread": False}
    engine = create_engine(url, **kwargs)
    Base.metadata.create_all(engine)
    return engine


class EventRepository:
    """All DB writes/reads for the monitoring pipeline."""

    def __init__(
        self,
        engine: Engine,
        *,
        allowed_source_hosts: frozenset[str] | None = None,
    ) -> None:
        self.engine = engine
        self._sessionmaker = sessionmaker(bind=engine, expire_on_commit=False)
        self.allowed_source_hosts = (
            allowed_source_hosts if allowed_source_hosts is not None else DEFAULT_ALLOWED_HOSTS
        )

    def _session(self) -> Session:
        return self._sessionmaker()

    # ----- URL safety -----------------------------------------------------

    def _check_source_url(self, source_url: str) -> None:
        from urllib.parse import urlparse

        host = (urlparse(source_url).hostname or "").lower()
        if host and host not in self.allowed_source_hosts:
            raise DisallowedSourceURLError(
                f"source_url host {host!r} is not in the allowlist. "
                f"Allowed: {sorted(self.allowed_source_hosts)}. "
                "Extend the allowlist by passing `allowed_source_hosts=` to EventRepository."
            )

    # ----- events ----------------------------------------------------------

    def event_exists(self, event_id: str) -> bool:
        with self._session() as s:
            return s.get(Event, event_id) is not None

    def save_event(self, event: Any) -> None:
        """Persist a MonitorEvent (duck-typed to avoid an import cycle).

        Rejects events whose `source_url` host is not on the allowlist.
        Redacts secrets from raw_content before persistence (see
        `reverse_quant.redaction`).
        """
        self._check_source_url(event.source_url)
        redacted_content, matched = redact(event.raw_content)
        if matched:
            log.warning(
                "event.secrets_redacted",
                event_id=event.event_id,
                source=event.source,
                patterns=matched,
            )
        row = Event(
            id=event.event_id,
            source=event.source,
            source_url=event.source_url,
            source_document_hash=event.source_document_hash,
            fetch_timestamp=event.fetch_timestamp,
            raw_content=redacted_content,
            entity_ids_json=json.dumps(list(event.entity_ids)),
            event_type=event.event_type,
            metadata_json=json.dumps(dict(event.metadata)),
        )
        with self._session() as s:
            s.merge(row)
            s.commit()

    def get_event(self, event_id: str) -> Event | None:
        with self._session() as s:
            return s.get(Event, event_id)

    def list_events(self, *, limit: int = 100) -> list[Event]:
        with self._session() as s:
            return list(s.scalars(select(Event).order_by(Event.fetch_timestamp.desc()).limit(limit)))

    def related_events(
        self,
        *,
        entity_id: str,
        exclude_event_id: str | None = None,
        within_days: int = 90,
        limit: int = 5,
    ) -> list[Event]:
        """Find historically-related events for an entity.

        Returns up to `limit` events from the last `within_days` whose
        `entity_ids_json` references `entity_id`. The match is a JSON-substring
        on the encoded list — adequate for SQLite, good enough for our scale.
        For Postgres you'd switch to a proper `jsonb` query.

        Used by enrichment to wire up the `triangulate_claim` technique against
        a single entity's recent disclosure history.
        """
        from datetime import datetime as _dt
        from datetime import timedelta

        cutoff = _dt.now(UTC) - timedelta(days=within_days)
        needle = f'"{entity_id}"'  # JSON-encoded list element
        with self._session() as s:
            stmt = (
                select(Event)
                .where(Event.entity_ids_json.contains(needle))
                .where(Event.fetch_timestamp >= cutoff)
                .order_by(Event.fetch_timestamp.desc())
                .limit(limit + (1 if exclude_event_id else 0))
            )
            rows = list(s.scalars(stmt))
            if exclude_event_id:
                rows = [r for r in rows if r.id != exclude_event_id]
            return rows[:limit]

    # ----- triage ----------------------------------------------------------

    def save_triage(self, triage: Any) -> None:
        row = Triage(
            event_id=triage.event_id,
            is_significant=triage.is_significant,
            significance_score=triage.significance_score,
            triage_model=triage.triage_model,
            triage_prompt_version=getattr(triage, "triage_prompt_version", "v1"),
            triage_timestamp=triage.triage_timestamp,
            reasoning=triage.reasoning,
            suggested_enrichment=triage.suggested_enrichment,
        )
        with self._session() as s:
            s.merge(row)
            s.commit()

    def get_triage(self, event_id: str) -> Triage | None:
        with self._session() as s:
            return s.get(Triage, event_id)

    # ----- enrichment ------------------------------------------------------

    def save_enrichment(self, enrichment: Any) -> None:
        def _dump(obj: Any) -> str | None:
            if obj is None:
                return None
            if hasattr(obj, "model_dump_json"):
                return str(obj.model_dump_json())
            return json.dumps(obj)

        row = Enrichment(
            event_id=enrichment.event_id,
            enrichment_model=enrichment.enrichment_model,
            enrichment_timestamp=enrichment.enrichment_timestamp,
            enrichment_cost_usd=enrichment.enrichment_cost_usd,
            ensemble_runs=enrichment.ensemble_runs,
            ensemble_agreement=enrichment.ensemble_agreement,
            document_map_json=_dump(enrichment.document_map),
            hostile_review_json=_dump(enrichment.hostile_review),
            triangulation_results_json=json.dumps(
                [t.model_dump(mode="json") for t in enrichment.triangulation_results]
            ),
            evidence_trails_json=json.dumps(
                [e.model_dump(mode="json") for e in enrichment.evidence_trails]
            ),
            confidence_json=enrichment.confidence.model_dump_json(),
        )
        with self._session() as s:
            s.merge(row)
            s.commit()

    def get_enrichment(self, event_id: str) -> Enrichment | None:
        with self._session() as s:
            return s.get(Enrichment, event_id)

    # ----- alerts ----------------------------------------------------------

    def save_alert(
        self,
        *,
        alert_id: str,
        event_id: str,
        channel: str,
        sent_timestamp: datetime,
        delivery_status: str,
        payload_json: str,
    ) -> None:
        row = Alert(
            id=alert_id,
            event_id=event_id,
            channel=channel,
            sent_timestamp=sent_timestamp,
            delivery_status=delivery_status,
            payload_json=payload_json,
        )
        with self._session() as s:
            s.merge(row)
            s.commit()

    def get_alert(self, alert_id: str) -> Alert | None:
        with self._session() as s:
            return s.get(Alert, alert_id)

    def alerts_for_event(self, event_id: str) -> list[Alert]:
        with self._session() as s:
            return list(
                s.scalars(select(Alert).where(Alert.event_id == event_id))
            )

    # ----- monitor cursors ------------------------------------------------

    def get_cursor(
        self, *, source: str, entity_id: str, event_type: str
    ) -> datetime | None:

        with self._session() as s:
            row = s.get(
                MonitorCursor,
                {"source": source, "entity_id": entity_id, "event_type": event_type},
            )
            if row is None:
                return None
            # SQLite strips tzinfo on round-trip. Coerce naive → UTC so callers
            # can compare against tz-aware datetimes without surprises.
            ts = row.last_seen_at
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=UTC)
            return ts

    def upsert_cursor(
        self,
        *,
        source: str,
        entity_id: str,
        event_type: str,
        last_seen_at: datetime,
    ) -> None:
        from datetime import datetime as _dt

        row = MonitorCursor(
            source=source,
            entity_id=entity_id,
            event_type=event_type,
            last_seen_at=last_seen_at,
            updated_at=_dt.now(last_seen_at.tzinfo),
        )
        with self._session() as s:
            s.merge(row)
            s.commit()

    # ----- full provenance lookup -----------------------------------------

    def trace_alert(self, alert_id: str) -> dict[str, Any]:
        """Walk Alert → Enrichment → Triage → Event. Returns a dict that contains
        the full provenance chain for a single alert. Used by the notebook to
        demonstrate "given an alert, retrieve the original document hash and
        verbatim quote".
        """
        with self._session() as s:
            alert = s.get(Alert, alert_id)
            if alert is None:
                raise KeyError(f"alert {alert_id!r} not found")
            event = s.get(Event, alert.event_id)
            triage = s.get(Triage, alert.event_id)
            enrichment = s.get(Enrichment, alert.event_id)
            return {
                "alert": {
                    "id": alert.id,
                    "channel": alert.channel,
                    "sent_timestamp": alert.sent_timestamp.isoformat(),
                    "delivery_status": alert.delivery_status,
                    "payload": json.loads(alert.payload_json),
                },
                "event": _event_to_dict(event) if event else None,
                "triage": _triage_to_dict(triage) if triage else None,
                "enrichment": _enrichment_to_dict(enrichment) if enrichment else None,
            }


def _event_to_dict(e: Event) -> dict[str, Any]:
    return {
        "id": e.id,
        "source": e.source,
        "source_url": e.source_url,
        "source_document_hash": e.source_document_hash,
        "fetch_timestamp": e.fetch_timestamp.isoformat(),
        "event_type": e.event_type,
        "entity_ids": json.loads(e.entity_ids_json),
        "metadata": json.loads(e.metadata_json),
    }


def _triage_to_dict(t: Triage) -> dict[str, Any]:
    return {
        "is_significant": t.is_significant,
        "significance_score": t.significance_score,
        "triage_model": t.triage_model,
        "triage_timestamp": t.triage_timestamp.isoformat(),
        "reasoning": t.reasoning,
        "suggested_enrichment": t.suggested_enrichment,
    }


def _enrichment_to_dict(e: Enrichment) -> dict[str, Any]:
    return {
        "enrichment_model": e.enrichment_model,
        "enrichment_timestamp": e.enrichment_timestamp.isoformat(),
        "enrichment_cost_usd": e.enrichment_cost_usd,
        "ensemble_runs": e.ensemble_runs,
        "ensemble_agreement": e.ensemble_agreement,
        "evidence_trails": json.loads(e.evidence_trails_json),
        "confidence": json.loads(e.confidence_json),
        "document_map": json.loads(e.document_map_json) if e.document_map_json else None,
        "hostile_review": json.loads(e.hostile_review_json) if e.hostile_review_json else None,
    }


def upsert_many(repo: EventRepository, events: Iterable[Any]) -> int:
    n = 0
    for ev in events:
        if not repo.event_exists(ev.event_id):
            repo.save_event(ev)
            n += 1
    return n
