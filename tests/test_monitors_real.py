"""Tests for the real USPTO / GitHub / regulator-press monitor implementations.

All HTTP traffic mocked via httpx.MockTransport — no live API calls.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from reverse_quant.monitors import GithubMonitor, RegulatorPressMonitor, UsptoMonitor


def _mock_transport(routes: dict[str, tuple[int, str | bytes, str]]) -> httpx.MockTransport:
    captured: dict[str, list[Any]] = {"requests": []}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["requests"].append({
            "url": str(request.url),
            "headers": dict(request.headers),
        })
        for needle, (status, body, ctype) in routes.items():
            if needle in str(request.url):
                if isinstance(body, str):
                    return httpx.Response(status, text=body, headers={"content-type": ctype})
                return httpx.Response(status, content=body, headers={"content-type": ctype})
        return httpx.Response(404, text=f"no mock for {request.url}")

    transport = httpx.MockTransport(handler)
    transport.captured = captured  # type: ignore[attr-defined]
    return transport


# ----- USPTO ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_uspto_parses_assignment_records():
    records = {
        "results": [
            {
                "reel-no": "12345",
                "frame-no": "0678",
                "conveyance-text": "ASSIGNMENT OF ASSIGNORS INTEREST",
                "execution-date": "2026-04-15",
                "patent-numbers": ["US10123456B2", "US10234567B1"],
            }
        ]
    }
    transport = _mock_transport({"assignment-api.uspto.gov": (200, json.dumps(records), "application/json")})
    async with httpx.AsyncClient(transport=transport) as ac:
        mon = UsptoMonitor(
            tracked_assignee_names=["ACME CAPITAL LLC"],
            request_interval_seconds=0,  # fast tests
            client=ac,
        )
        events = await mon.poll()
    assert len(events) == 1
    ev = events[0]
    assert ev.source == "uspto"
    assert ev.event_type == "patent_assignment"
    assert ev.metadata["assignee"] == "ACME CAPITAL LLC"
    assert ev.metadata["reel"] == "12345"
    assert "US10123456B2" in ev.metadata["patents"]
    assert "12345-0678" in ev.source_url
    assert len(ev.source_document_hash) == 64


@pytest.mark.asyncio
async def test_uspto_swallows_per_assignee_errors():
    transport = _mock_transport({"assignment-api.uspto.gov": (500, "server error", "text/plain")})
    async with httpx.AsyncClient(transport=transport) as ac:
        mon = UsptoMonitor(
            tracked_assignee_names=["A", "B"],
            request_interval_seconds=0,
            client=ac,
        )
        events = await mon.poll()
    assert events == []


def test_uspto_requires_assignees():
    with pytest.raises(ValueError):
        UsptoMonitor(tracked_assignee_names=[])


# ----- Regulator press -----------------------------------------------------


SEC_RSS_WITH_MATCH = b"""<?xml version="1.0"?>
<rss version="2.0"><channel>
  <item>
    <title>SEC Charges ACME Capital with Fraud</title>
    <link>https://www.sec.gov/news/press-release/2026-001</link>
    <description>The Securities and Exchange Commission today charged ACME CAPITAL LLC with fraudulent practices.</description>
    <pubDate>Mon, 15 Apr 2026 12:00:00 EST</pubDate>
  </item>
  <item>
    <title>SEC Updates Form ADV Filing System</title>
    <link>https://www.sec.gov/news/press-release/2026-002</link>
    <description>Administrative update; no enforcement implications.</description>
    <pubDate>Mon, 15 Apr 2026 13:00:00 EST</pubDate>
  </item>
</channel></rss>"""


@pytest.mark.asyncio
async def test_press_monitor_filters_by_alias():
    transport = _mock_transport({
        "sec.gov/news/pressreleases.rss": (200, SEC_RSS_WITH_MATCH, "application/rss+xml"),
    })
    async with httpx.AsyncClient(transport=transport) as ac:
        mon = RegulatorPressMonitor(
            tracked_entity_aliases=["acme capital"],
            feeds={"sec": "https://www.sec.gov/news/pressreleases.rss"},
            request_interval_seconds=0,
            client=ac,
        )
        events = await mon.poll()
    assert len(events) == 1
    ev = events[0]
    assert ev.source == "regulator_press"
    assert ev.event_type == "press_release_sec"
    assert ev.entity_ids == ["acme capital"]
    assert "2026-001" in ev.source_url


@pytest.mark.asyncio
async def test_press_monitor_skips_unrelated_entries():
    transport = _mock_transport({
        "sec.gov/news/pressreleases.rss": (200, SEC_RSS_WITH_MATCH, "application/rss+xml"),
    })
    async with httpx.AsyncClient(transport=transport) as ac:
        mon = RegulatorPressMonitor(
            tracked_entity_aliases=["company never mentioned"],
            feeds={"sec": "https://www.sec.gov/news/pressreleases.rss"},
            request_interval_seconds=0,
            client=ac,
        )
        assert await mon.poll() == []


def test_press_monitor_requires_aliases():
    with pytest.raises(ValueError):
        RegulatorPressMonitor(tracked_entity_aliases=[])


# ----- GitHub --------------------------------------------------------------


GITHUB_COMMIT_PAYLOAD = {
    "items": [
        {
            "sha": "abc123def456",
            "html_url": "https://github.com/example/repo/commit/abc123def456",
            "commit": {
                "message": "Fix the thing\n\nDetails about the fix.",
                "author": {
                    "name": "Alice",
                    "email": "alice@citadel.com",
                    "date": "2026-04-15T10:30:00Z",
                },
            },
            "repository": {"full_name": "example/repo"},
        }
    ]
}


@pytest.mark.asyncio
async def test_github_monitor_parses_commit_search():
    transport = _mock_transport({
        "api.github.com/search/commits": (
            200, json.dumps(GITHUB_COMMIT_PAYLOAD), "application/json"
        ),
    })
    async with httpx.AsyncClient(transport=transport) as ac:
        mon = GithubMonitor(
            tracked_email_domains=["citadel.com"],
            github_pat="ghp_test",
            request_interval_seconds=0,
            client=ac,
        )
        events = await mon.poll()
    assert len(events) == 1
    ev = events[0]
    assert ev.source == "github"
    assert ev.event_type == "commit"
    assert ev.metadata["author_email"] == "alice@citadel.com"
    assert ev.metadata["repository"] == "example/repo"
    assert ev.metadata["message_first_line"] == "Fix the thing"

    # PAT must land in the Authorization header
    req = transport.captured["requests"][0]  # type: ignore[attr-defined]
    assert req["headers"]["authorization"] == "Bearer ghp_test"
    # @ is URL-encoded as %40
    assert "%40citadel.com" in req["url"] or "@citadel.com" in req["url"]


@pytest.mark.asyncio
async def test_github_monitor_handles_rate_limit():
    transport = _mock_transport({"api.github.com": (403, "rate limited", "text/plain")})
    async with httpx.AsyncClient(transport=transport) as ac:
        mon = GithubMonitor(
            tracked_email_domains=["citadel.com"],
            request_interval_seconds=0,
            client=ac,
        )
        assert await mon.poll() == []


def test_github_monitor_requires_domains():
    with pytest.raises(ValueError):
        GithubMonitor(tracked_email_domains=[])


def test_github_monitor_strips_leading_at_from_domains():
    mon = GithubMonitor(tracked_email_domains=["@citadel.com", "rentec.com"])
    assert mon.tracked_email_domains == ["citadel.com", "rentec.com"]
