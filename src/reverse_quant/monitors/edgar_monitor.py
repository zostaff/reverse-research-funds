"""Working reference Monitor implementation: SEC EDGAR.

Polls EDGAR's per-CIK Atom feed for new filings. Respects:
  - SEC rate limit (max 10 req/sec, enforced upstream by `EdgarClient`)
  - SEC User-Agent requirement (Name + Email)

Production hardening checklist (not implemented here):
  - Persistent "high-watermark" per CIK so we don't repeatedly fetch the
    historical tail (current implementation relies on the pipeline's
    deduplicator to short-circuit already-seen events)
  - Backoff on 429s beyond the simple per-request limiter
  - Parallel fetch across CIKs (currently sequential)
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import TYPE_CHECKING, Any
from xml.etree import ElementTree as ET

import httpx
import structlog

from reverse_quant.edgar.fetch import EDGAR_BASE, EdgarClient
from reverse_quant.monitors.base import MonitorEvent, make_event_id
from reverse_quant.provenance import sha256_hex, utc_now

if TYPE_CHECKING:
    from reverse_quant.storage.repository import EventRepository

log = structlog.get_logger(__name__)

ATOM_NS = "{http://www.w3.org/2005/Atom}"


class EdgarMonitor:
    """Polls SEC EDGAR per-CIK Atom feeds for new filings."""

    source_name: str = "edgar"
    poll_interval_seconds: int = 600  # 10 min — well under EDGAR refresh cadence

    def __init__(
        self,
        tracked_ciks: list[str],
        user_agent: str,
        *,
        form_types: tuple[str, ...] = ("13F-HR", "13D", "13G", "ADV"),
        max_per_cik: int = 20,
        client: httpx.AsyncClient | None = None,
        repository: EventRepository | None = None,
    ) -> None:
        if not user_agent or "@" not in user_agent:
            raise ValueError(
                "SEC requires a User-Agent containing contact info — "
                "e.g. 'Your Name your@email.com'"
            )
        if "noreply" in user_agent.lower() or "users.noreply.github" in user_agent.lower():
            raise ValueError(
                "SEC blocks noreply / users.noreply.github email domains in "
                "User-Agent. Use a real contact address."
            )
        self.tracked_ciks = [c.lstrip("0").zfill(10) for c in tracked_ciks]
        self.user_agent = user_agent
        self.form_types = form_types
        self.max_per_cik = max_per_cik
        self._client = client
        self._owns_client = client is None
        # When set, the monitor uses per-CIK high-watermark cursors to skip
        # already-seen entries before constructing events. Without it, every
        # poll re-fetches the historical tail and the Deduplicator drops them.
        self.repository = repository

    # ----- Monitor protocol ----------------------------------------------

    async def poll(self) -> list[MonitorEvent]:
        events: list[MonitorEvent] = []
        async with self._http() as edg:
            for cik in self.tracked_ciks:
                try:
                    events.extend(await self._poll_cik(edg, cik))
                except Exception as exc:  # surface, but keep polling other CIKs
                    log.warning("edgar.poll.error", cik=cik, error=str(exc))
        return events

    async def fetch_full_content(self, event_id: str) -> str:
        raise NotImplementedError(
            "EdgarMonitor.poll() already populates raw_content with the Atom entry. "
            "For full filing bodies, call EdgarClient directly using the URL from "
            "the event's metadata['primary_document_url']."
        )

    # ----- internals ------------------------------------------------------

    async def _poll_cik(self, edg: EdgarClient, cik: str) -> list[MonitorEvent]:
        events: list[MonitorEvent] = []
        for form in self.form_types:
            url = (
                f"{EDGAR_BASE}/cgi-bin/browse-edgar"
                f"?action=getcompany&CIK={cik}&type={form}"
                f"&dateb=&owner=include&count={self.max_per_cik}&output=atom"
            )
            try:
                # _get_text wraps the SEC-rate-limiter we want to share.
                xml = await edg._get_text(url)
            except httpx.HTTPError as exc:
                log.warning("edgar.fetch_failed", cik=cik, form=form, error=str(exc))
                continue
            cursor = self._cursor_for(cik, form)
            new_events = self._parse_atom(
                xml, cik=cik, form=form, source_url=url, since=cursor
            )
            events.extend(new_events)
            if new_events and self.repository is not None:
                updated_stamps = [
                    ts for ts in (_event_updated(e) for e in new_events) if ts is not None
                ]
                if updated_stamps:
                    self.repository.upsert_cursor(
                        source=self.source_name,
                        entity_id=cik,
                        event_type=form,
                        last_seen_at=max(updated_stamps),
                    )
            await asyncio.sleep(0)  # let the limiter breathe between forms
        return events

    def _cursor_for(self, cik: str, form: str) -> datetime | None:
        if self.repository is None:
            return None
        return self.repository.get_cursor(
            source=self.source_name, entity_id=cik, event_type=form
        )

    def _parse_atom(
        self,
        xml: str,
        *,
        cik: str,
        form: str,
        source_url: str,
        since: datetime | None = None,
    ) -> list[MonitorEvent]:
        try:
            root = ET.fromstring(xml)
        except ET.ParseError as exc:
            log.warning("edgar.parse_error", cik=cik, form=form, error=str(exc))
            return []
        out: list[MonitorEvent] = []
        for entry in root.iter(f"{ATOM_NS}entry"):
            ev = _entry_to_event(entry, cik=cik, form=form, fallback_url=source_url)
            if ev is None:
                continue
            if since is not None:
                ev_updated = _event_updated(ev)
                if ev_updated is not None and ev_updated <= since:
                    continue
            out.append(ev)
        return out

    def _http(self) -> EdgarClient:
        if self._client is not None:
            return EdgarClient(user_agent=self.user_agent, client=self._client)
        return EdgarClient(user_agent=self.user_agent)


def _event_updated(event: MonitorEvent) -> datetime | None:
    """Parse the Atom `updated` field stored in metadata."""
    raw = event.metadata.get("updated")
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _entry_to_event(
    entry: Any, *, cik: str, form: str, fallback_url: str
) -> MonitorEvent | None:
    def _text(tag: str) -> str:
        el = entry.find(f"{ATOM_NS}{tag}")
        return (el.text or "").strip() if el is not None else ""

    title = _text("title")
    updated = _text("updated")
    summary = _text("summary")
    accession = _text("id")  # tag:sec.gov,2008:accession-number=...

    link_el = entry.find(f"{ATOM_NS}link")
    link = link_el.get("href") if link_el is not None else fallback_url

    if not title or not accession:
        return None

    raw = f"title: {title}\nupdated: {updated}\nsummary: {summary}\nlink: {link}\n"
    return MonitorEvent(
        event_id=make_event_id("edgar", link or fallback_url, extra=accession),
        source="edgar",
        source_url=link or fallback_url,
        source_document_hash=sha256_hex(raw),
        fetch_timestamp=utc_now(),
        raw_content=raw,
        entity_ids=[cik],
        event_type=form,
        metadata={
            "accession_marker": accession,
            "title": title,
            "updated": updated,
            "atom_summary": summary,
            "primary_document_url": link,
        },
    )
