"""USPTO patent-assignment monitor.

Polls the USPTO Assignment Search public dataset for new recordations naming
any tracked assignee. The endpoint returns JSON; we hash the per-record
payload for source_document_hash.

Endpoint:
    https://assignment-api.uspto.gov/patent/lookup
    (see https://developer.uspto.gov/api-catalog/patent-assignment-search)

USPTO does not require an API key; rate limit is 1 req/sec per the published
policy. The monitor sleeps `assignee_query_interval_seconds` between assignees
to stay well under that ceiling.

Returned MonitorEvents have event_type='patent_assignment' and metadata:
  {assignee, reel, frame, conveyance_text, execution_date, patents: [...]}
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import TYPE_CHECKING, Any

import httpx
import structlog

from reverse_quant.monitors._cursors import filter_by_cursor, parse_iso
from reverse_quant.monitors._http_retry import get_with_backoff
from reverse_quant.monitors.base import MonitorEvent, make_event_id
from reverse_quant.provenance import sha256_hex, utc_now

if TYPE_CHECKING:
    from reverse_quant.storage.repository import EventRepository

log = structlog.get_logger(__name__)

USPTO_ASSIGNMENT_URL = "https://assignment-api.uspto.gov/patent/lookup"


class UsptoMonitor:
    source_name: str = "uspto"
    poll_interval_seconds: int = 86400  # daily

    def __init__(
        self,
        tracked_assignee_names: list[str],
        *,
        rows_per_query: int = 25,
        request_interval_seconds: float = 1.1,
        client: httpx.AsyncClient | None = None,
        repository: EventRepository | None = None,
    ) -> None:
        if not tracked_assignee_names:
            raise ValueError("tracked_assignee_names is required")
        self.tracked_assignee_names = list(tracked_assignee_names)
        self.rows_per_query = rows_per_query
        self.request_interval_seconds = request_interval_seconds
        self._client = client
        self._owns_client = client is None
        self.repository = repository

    async def poll(self) -> list[MonitorEvent]:
        events: list[MonitorEvent] = []
        client = self._client or httpx.AsyncClient(
            timeout=httpx.Timeout(30.0),
            headers={"Accept": "application/json"},
        )
        try:
            for assignee in self.tracked_assignee_names:
                try:
                    events.extend(await self._poll_assignee(client, assignee))
                except Exception as exc:
                    log.warning("uspto.poll.error", assignee=assignee, error=str(exc))
                await asyncio.sleep(self.request_interval_seconds)
        finally:
            if self._owns_client:
                await client.aclose()
        return events

    async def fetch_full_content(self, event_id: str) -> str:
        raise NotImplementedError(
            "UsptoMonitor.poll() embeds the full assignment record in raw_content."
        )

    async def _poll_assignee(
        self, client: httpx.AsyncClient, assignee: str
    ) -> list[MonitorEvent]:
        params: dict[str, str | int] = {
            "query": assignee,
            "searchType": "assignee",
            "rows": self.rows_per_query,
            "sort": "execution_date desc",
        }
        resp = await get_with_backoff(client, USPTO_ASSIGNMENT_URL, params=params, monitor="uspto")
        if resp is None:
            log.warning("uspto.exhausted_retries", assignee=assignee)
            return []
        if resp.status_code != 200:
            log.warning(
                "uspto.fetch_failed",
                assignee=assignee,
                status=resp.status_code,
                body=resp.text[:200],
            )
            return []
        try:
            data = resp.json()
        except ValueError as exc:
            log.warning("uspto.parse_error", assignee=assignee, error=str(exc))
            return []
        events = _records_to_events(
            data.get("results", []) or data.get("response", {}).get("docs", []),
            assignee=assignee,
        )
        cursor = (
            self.repository.get_cursor(
                source="uspto", entity_id=assignee, event_type="patent_assignment"
            )
            if self.repository is not None
            else None
        )
        filtered, new_max = filter_by_cursor(
            events, date_of=_uspto_event_date, cursor=cursor
        )
        if filtered and self.repository is not None and new_max is not None:
            self.repository.upsert_cursor(
                source="uspto",
                entity_id=assignee,
                event_type="patent_assignment",
                last_seen_at=new_max,
            )
        return filtered


def _uspto_event_date(event: MonitorEvent) -> datetime | None:
    return parse_iso(event.metadata.get("execution_date"))


def _records_to_events(records: list[dict[str, Any]], *, assignee: str) -> list[MonitorEvent]:
    events: list[MonitorEvent] = []
    for r in records:
        reel = str(r.get("reel-no") or r.get("reel") or "")
        frame = str(r.get("frame-no") or r.get("frame") or "")
        if not reel or not frame:
            continue
        url = (
            "https://assignment.uspto.gov/patent/index.html"
            f"#/patent/search/resultAssignment?id={reel}-{frame}"
        )
        raw = json.dumps(r, sort_keys=True, default=str)
        events.append(MonitorEvent(
            event_id=make_event_id("uspto", url, extra=f"{reel}-{frame}"),
            source="uspto",
            source_url=url,
            source_document_hash=sha256_hex(raw),
            fetch_timestamp=utc_now(),
            raw_content=raw,
            entity_ids=[assignee],
            event_type="patent_assignment",
            metadata={
                "assignee": assignee,
                "reel": reel,
                "frame": frame,
                "conveyance_text": r.get("conveyance-text") or r.get("conveyance") or "",
                "execution_date": r.get("execution-date") or r.get("executionDate") or "",
                "patents": r.get("patent-numbers") or r.get("patentNumbers") or [],
            },
        ))
    return events
