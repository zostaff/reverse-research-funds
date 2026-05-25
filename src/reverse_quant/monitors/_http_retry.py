"""Shared HTTP retry / backoff helper for monitor implementations.

Monitors call rate-limited external APIs (SEC, USPTO, GitHub, regulator RSS).
Each upstream throttles differently:
  - SEC: hard ban on >10 req/sec per IP; 403s come without Retry-After.
  - USPTO: 1 req/sec; returns 429 with Retry-After header.
  - GitHub: 5000/hr authenticated, 30/min anonymous; returns 403 with
    X-RateLimit-Reset (unix epoch seconds).
  - Regulator RSS: rarely throttled but Cloudfront can return 503 on bursts.

This helper applies exponential backoff + jitter, honors Retry-After when
present, and caps total retries. Returns the response on success or None on
exhaustion (caller decides whether to log/raise/continue).
"""

from __future__ import annotations

import asyncio
import random
from typing import Any

import httpx
import structlog

log = structlog.get_logger(__name__)


# Status codes that are worth retrying — others are likely client bugs.
RETRYABLE_STATUS = frozenset({429, 502, 503, 504})


async def get_with_backoff(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    max_attempts: int = 4,
    base_delay: float = 0.5,
    max_delay: float = 30.0,
    monitor: str = "unknown",
) -> httpx.Response | None:
    """GET `url` with exponential backoff on retryable statuses.

    Honors Retry-After (seconds or HTTP date) and X-RateLimit-Reset (epoch
    seconds) when present. Returns the final response on success / non-
    retryable failure, or None if every attempt failed retryably.
    """
    for attempt in range(1, max_attempts + 1):
        try:
            resp = await client.get(url, params=params, headers=headers)
        except httpx.HTTPError as exc:
            wait = _exponential_wait(attempt, base_delay, max_delay)
            log.warning(
                "http.transport_error",
                monitor=monitor,
                attempt=attempt,
                max_attempts=max_attempts,
                wait=wait,
                error=str(exc),
            )
            if attempt == max_attempts:
                return None
            await asyncio.sleep(wait)
            continue

        if resp.status_code not in RETRYABLE_STATUS:
            return resp

        wait = _wait_from_headers(resp.headers, attempt, base_delay, max_delay)
        log.warning(
            "http.retryable_status",
            monitor=monitor,
            status=resp.status_code,
            attempt=attempt,
            max_attempts=max_attempts,
            wait=wait,
        )
        if attempt == max_attempts:
            return resp
        await asyncio.sleep(wait)
    return None


def _exponential_wait(attempt: int, base: float, cap: float) -> float:
    """Exponential backoff with full jitter: random.uniform(0, base * 2^(attempt-1)) capped at `cap`."""
    upper = min(base * (2 ** (attempt - 1)), cap)
    return random.uniform(0.0, upper)


def _wait_from_headers(
    headers: httpx.Headers, attempt: int, base: float, cap: float
) -> float:
    """Use server-supplied Retry-After / X-RateLimit-Reset if present, else jittered exponential."""
    retry_after = headers.get("retry-after") or headers.get("Retry-After")
    if retry_after:
        try:
            return min(float(retry_after), cap)
        except ValueError:
            pass  # could be an HTTP-date — fall through to jitter
    reset = headers.get("x-ratelimit-reset")
    if reset:
        try:
            import time

            wait = float(reset) - time.time()
            if wait > 0:
                return min(wait, cap)
        except ValueError:
            pass
    return _exponential_wait(attempt, base, cap)
