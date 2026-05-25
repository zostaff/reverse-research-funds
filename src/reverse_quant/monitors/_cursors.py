"""Shared cursor-advance helper for non-EDGAR monitors.

`EdgarMonitor` has its own bespoke cursor logic (Atom's `updated` field).
USPTO / GitHub / regulator-press monitors all follow the same pattern:

  1. Parse upstream response into MonitorEvents.
  2. If a cursor exists, drop events with `date <= cursor`.
  3. If any events remain, upsert the cursor to the max date seen.

`filter_by_cursor` collapses (2) and (3) into a single call; date extraction
is monitor-specific (USPTO: execution_date; GitHub: author_date; press:
published) so the caller passes a small lambda.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import TypeVar

from reverse_quant.monitors.base import MonitorEvent

T = TypeVar("T", bound=MonitorEvent)


def parse_iso(value: object) -> datetime | None:
    """Robust-ish ISO-8601 / RSS-date parser. Returns UTC-aware datetime or None."""
    if value is None or value == "":
        return None
    s = str(value).strip()
    # Common ISO variants: "2025-05-15", "2025-05-15T16:00:00Z",
    # "2025-05-15T16:00:00-04:00", and the RFC-2822-ish RSS form.
    try:
        # ISO with possible Z suffix
        if s.endswith("Z"):
            return datetime.fromisoformat(s[:-1] + "+00:00")
        dt = datetime.fromisoformat(s)
        # Treat naive date/datetime strings as UTC so callers can compare
        # against tz-aware cursors without surprises.
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    except ValueError:
        pass
    # RFC 2822 (RSS pubDate): "Mon, 15 May 2025 16:00:00 GMT"
    try:
        from email.utils import parsedate_to_datetime

        dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    except (TypeError, ValueError):
        return None


def filter_by_cursor(
    events: Iterable[T],
    *,
    date_of: Callable[[T], datetime | None],
    cursor: datetime | None,
) -> tuple[list[T], datetime | None]:
    """Return (events_strictly_after_cursor, max_date_of_those).

    Events without a parseable date are kept (we can't compare; better to
    over-deliver than silently drop) — the deduplicator will catch true
    duplicates on the next pass.
    """
    if cursor is None:
        filtered = list(events)
    else:
        filtered = []
        for e in events:
            d = date_of(e)
            if d is None or d > cursor:
                filtered.append(e)
    dates = [d for d in (date_of(e) for e in filtered) if d is not None]
    return filtered, max(dates) if dates else None
