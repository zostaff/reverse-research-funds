"""Regulator press-release RSS monitor (SEC / SEBI / FCA / ESMA / BaFin).

`feedparser` handles RSS dialect differences. We filter entries whose title or
description mentions any tracked-entity alias. Press releases typically link
to the actual order PDF — that link is captured in metadata['linked_url'] for
downstream enrichment to fetch.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import TYPE_CHECKING

import feedparser
import httpx
import structlog

from reverse_quant.monitors._cursors import filter_by_cursor, parse_iso
from reverse_quant.monitors._http_retry import get_with_backoff
from reverse_quant.monitors.base import MonitorEvent, make_event_id
from reverse_quant.provenance import sha256_hex, utc_now

if TYPE_CHECKING:
    from reverse_quant.storage.repository import EventRepository

log = structlog.get_logger(__name__)

DEFAULT_FEEDS: dict[str, str] = {
    "sec":   "https://www.sec.gov/news/pressreleases.rss",
    "sebi":  "https://www.sebi.gov.in/sebirss.xml",
    "fca":   "https://www.fca.org.uk/news/rss.xml",
    "esma":  "https://www.esma.europa.eu/news-events/news/rss.xml",
    "bafin": "https://www.bafin.de/SiteGlobals/Functions/RSSNewsfeed/EN/RSSNewsfeed.xml",
}


class RegulatorPressMonitor:
    source_name: str = "regulator_press"
    poll_interval_seconds: int = 3600

    def __init__(
        self,
        tracked_entity_aliases: list[str],
        *,
        feeds: dict[str, str] | None = None,
        request_interval_seconds: float = 1.0,
        client: httpx.AsyncClient | None = None,
        repository: EventRepository | None = None,
    ) -> None:
        if not tracked_entity_aliases:
            raise ValueError("tracked_entity_aliases is required")
        self.aliases = [a.lower() for a in tracked_entity_aliases]
        self.feeds = dict(feeds) if feeds is not None else dict(DEFAULT_FEEDS)
        self.request_interval_seconds = request_interval_seconds
        self._client = client
        self._owns_client = client is None
        self.repository = repository

    async def poll(self) -> list[MonitorEvent]:
        events: list[MonitorEvent] = []
        client = self._client or httpx.AsyncClient(
            timeout=httpx.Timeout(30.0),
            headers={"User-Agent": "reverse-quant press-monitor"},
        )
        try:
            for label, url in self.feeds.items():
                try:
                    events.extend(await self._poll_feed(client, label, url))
                except Exception as exc:
                    log.warning(
                        "press.poll.error", regulator=label, url=url, error=str(exc)
                    )
                await asyncio.sleep(self.request_interval_seconds)
        finally:
            if self._owns_client:
                await client.aclose()
        return events

    async def fetch_full_content(self, event_id: str) -> str:
        raise NotImplementedError(
            "RegulatorPressMonitor stores the press-release entry directly; "
            "follow metadata['linked_url'] to fetch the underlying PDF."
        )

    async def _poll_feed(
        self, client: httpx.AsyncClient, label: str, url: str
    ) -> list[MonitorEvent]:
        resp = await get_with_backoff(client, url, monitor=f"press.{label}")
        if resp is None:
            log.warning("press.exhausted_retries", regulator=label)
            return []
        if resp.status_code != 200:
            log.warning(
                "press.fetch_failed",
                regulator=label,
                status=resp.status_code,
            )
            return []
        feed = feedparser.parse(resp.content)
        events: list[MonitorEvent] = []
        for entry in feed.entries:
            title = (getattr(entry, "title", "") or "").lower()
            summary = (getattr(entry, "summary", "") or "").lower()
            haystack = title + "\n" + summary
            matched = [a for a in self.aliases if a in haystack]
            if not matched:
                continue
            link = getattr(entry, "link", url)
            raw = (
                f"title: {getattr(entry, 'title', '')}\n"
                f"published: {getattr(entry, 'published', '')}\n"
                f"summary: {getattr(entry, 'summary', '')}\n"
                f"link: {link}\n"
            )
            events.append(MonitorEvent(
                event_id=make_event_id("regulator_press", link, extra=label),
                source="regulator_press",
                source_url=link,
                source_document_hash=sha256_hex(raw),
                fetch_timestamp=utc_now(),
                raw_content=raw,
                entity_ids=matched,
                event_type=f"press_release_{label}",
                metadata={
                    "regulator": label,
                    "title": getattr(entry, "title", ""),
                    "published": getattr(entry, "published", ""),
                    "linked_url": link,
                },
            ))
        cursor = (
            self.repository.get_cursor(
                source="regulator_press",
                entity_id=label,
                event_type=f"press_release_{label}",
            )
            if self.repository is not None
            else None
        )
        filtered, new_max = filter_by_cursor(
            events, date_of=_press_event_date, cursor=cursor
        )
        if filtered and self.repository is not None and new_max is not None:
            self.repository.upsert_cursor(
                source="regulator_press",
                entity_id=label,
                event_type=f"press_release_{label}",
                last_seen_at=new_max,
            )
        return filtered


def _press_event_date(event: MonitorEvent) -> datetime | None:
    return parse_iso(event.metadata.get("published"))
