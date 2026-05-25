"""SQLite storage for monitoring events / triage / enrichment / alerts.

Production migration path:
  - Replace `engine_from_url("sqlite:///...")` with Postgres connection string.
  - Run `alembic init` and convert `migrations/0001_initial.sql` into Alembic ops.
  - Add connection pooling settings.
  - The repository layer (`EventRepository`) is the only place that talks to the
    DB, so all of the above are local changes.
"""

from reverse_quant.storage.models import Alert, Base, Enrichment, Event, MonitorCursor, Triage
from reverse_quant.storage.repository import EventRepository, engine_from_url

__all__ = [
    "Alert",
    "Base",
    "Enrichment",
    "Event",
    "EventRepository",
    "MonitorCursor",
    "Triage",
    "engine_from_url",
]
