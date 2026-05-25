"""Per-(entity_id, event_type) alert rate limiter.

A bug or a real-world cluster of filings can cause an entity to produce many
events in quick succession (an activist firing off five 13D/A amendments in an
hour, an ADV brochure being re-uploaded eight times for typo fixes). Without
rate limits, every alert channel sees the storm.

This limiter keeps a sliding-window count per (entity_id, event_type) and
returns False once the threshold is exceeded. State is in-memory by default;
swap to Redis or the SQLite `alerts` table for cross-process semantics.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque


class AlertRateLimiter:
    """Sliding-window rate limiter.

    Example:
        limiter = AlertRateLimiter(max_per_window=3, window_seconds=3600)
        if limiter.allow("citadel_advisors", "13F-HR"):
            await channel.send(...)
    """

    def __init__(self, *, max_per_window: int, window_seconds: float) -> None:
        if max_per_window < 1:
            raise ValueError("max_per_window must be >= 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        self.max_per_window = max_per_window
        self.window_seconds = window_seconds
        self._timestamps: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def allow(self, entity_id: str, event_type: str, *, now: float | None = None) -> bool:
        """Return True iff this (entity_id, event_type) is under the cap right now.

        Side effect: if True is returned, the call is recorded into the window.
        """
        ts = now if now is not None else time.monotonic()
        key = (entity_id, event_type)
        bucket = self._timestamps[key]
        cutoff = ts - self.window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_per_window:
            return False
        bucket.append(ts)
        return True

    def remaining(self, entity_id: str, event_type: str, *, now: float | None = None) -> int:
        ts = now if now is not None else time.monotonic()
        key = (entity_id, event_type)
        bucket = self._timestamps[key]
        cutoff = ts - self.window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        return max(self.max_per_window - len(bucket), 0)
