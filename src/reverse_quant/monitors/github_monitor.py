"""GitHub commit-search monitor for tracked email domains.

Surfaces commits whose author email matches a tracked corporate domain. Uses
GitHub REST commit search (cloak preview header required as of 2026).

API: https://docs.github.com/en/rest/search/search#search-commits
Rate limit: 30 req/min unauthenticated, 5000/hr with a PAT. We strongly
recommend a PAT in production — pass via `github_pat=...` or the GITHUB_TOKEN
env var.

The monitor only inspects PUBLIC repositories. We never request scopes that
expose private repo data.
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

GITHUB_COMMIT_SEARCH = "https://api.github.com/search/commits"


class GithubMonitor:
    source_name: str = "github"
    poll_interval_seconds: int = 3600

    def __init__(
        self,
        tracked_email_domains: list[str],
        *,
        github_pat: str | None = None,
        per_page: int = 30,
        request_interval_seconds: float = 1.0,
        client: httpx.AsyncClient | None = None,
        repository: EventRepository | None = None,
    ) -> None:
        if not tracked_email_domains:
            raise ValueError("tracked_email_domains is required")
        self.tracked_email_domains = [d.lstrip("@") for d in tracked_email_domains]
        self.github_pat = github_pat
        self.per_page = per_page
        self.request_interval_seconds = request_interval_seconds
        self._client = client
        self._owns_client = client is None
        self.repository = repository

    async def poll(self) -> list[MonitorEvent]:
        events: list[MonitorEvent] = []
        # Headers passed per-request so user-supplied clients (e.g. test
        # transports) don't need to bake them in at construction time.
        headers = {
            "Accept": "application/vnd.github.cloak-preview+json",
            "User-Agent": "reverse-quant github-monitor",
        }
        if self.github_pat:
            headers["Authorization"] = f"Bearer {self.github_pat}"
        client = self._client or httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        try:
            for domain in self.tracked_email_domains:
                try:
                    events.extend(await self._poll_domain(client, domain, headers))
                except Exception as exc:
                    log.warning("github.poll.error", domain=domain, error=str(exc))
                await asyncio.sleep(self.request_interval_seconds)
        finally:
            if self._owns_client:
                await client.aclose()
        return events

    async def fetch_full_content(self, event_id: str) -> str:
        raise NotImplementedError(
            "GithubMonitor.poll() captures commit metadata; fetch the full diff "
            "via the GitHub REST API using metadata['html_url'] if needed."
        )

    async def _poll_domain(
        self,
        client: httpx.AsyncClient,
        domain: str,
        headers: dict[str, str],
    ) -> list[MonitorEvent]:
        q = f"author-email:@{domain}"
        resp = await get_with_backoff(
            client,
            GITHUB_COMMIT_SEARCH,
            params={"q": q, "sort": "author-date", "order": "desc", "per_page": self.per_page},
            headers=headers,
            monitor="github",
        )
        if resp is None:
            log.warning("github.exhausted_retries", domain=domain)
            return []
        if resp.status_code == 403:
            log.warning(
                "github.rate_limited",
                domain=domain,
                remaining=resp.headers.get("X-RateLimit-Remaining"),
                reset=resp.headers.get("X-RateLimit-Reset"),
            )
            return []
        if resp.status_code != 200:
            log.warning(
                "github.fetch_failed",
                domain=domain,
                status=resp.status_code,
                body=resp.text[:200],
            )
            return []
        try:
            data = resp.json()
        except ValueError:
            return []
        events = _commits_to_events(data.get("items", []), domain=domain)
        cursor = (
            self.repository.get_cursor(source="github", entity_id=domain, event_type="commit")
            if self.repository is not None
            else None
        )
        filtered, new_max = filter_by_cursor(events, date_of=_github_event_date, cursor=cursor)
        if filtered and self.repository is not None and new_max is not None:
            self.repository.upsert_cursor(
                source="github",
                entity_id=domain,
                event_type="commit",
                last_seen_at=new_max,
            )
        return filtered


def _github_event_date(event: MonitorEvent) -> datetime | None:
    return parse_iso(event.metadata.get("author_date"))


def _commits_to_events(commits: list[dict[str, Any]], *, domain: str) -> list[MonitorEvent]:
    events: list[MonitorEvent] = []
    for c in commits:
        sha = c.get("sha", "")
        url = c.get("html_url") or f"https://github.com/_/commits/{sha}"
        commit = c.get("commit", {})
        message = commit.get("message", "")
        author = commit.get("author", {})
        raw = json.dumps(
            {
                "sha": sha,
                "url": url,
                "author": author,
                "message": message,
                "repository": c.get("repository", {}).get("full_name", ""),
            },
            sort_keys=True,
            default=str,
        )
        events.append(MonitorEvent(
            event_id=make_event_id("github", url, extra=sha[:12]),
            source="github",
            source_url=url,
            source_document_hash=sha256_hex(raw),
            fetch_timestamp=utc_now(),
            raw_content=raw,
            entity_ids=[domain],
            event_type="commit",
            metadata={
                "sha": sha,
                "html_url": url,
                "repository": c.get("repository", {}).get("full_name", ""),
                "author_email": author.get("email", ""),
                "author_date": author.get("date", ""),
                "message_first_line": message.split("\n", 1)[0],
            },
        ))
    return events
