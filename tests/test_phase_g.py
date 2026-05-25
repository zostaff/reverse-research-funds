"""Phase G: cursor support for non-EDGAR monitors + parse_iso helper."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from reverse_quant.monitors._cursors import filter_by_cursor, parse_iso
from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.monitors.github_monitor import GithubMonitor
from reverse_quant.monitors.regulator_press_monitor import RegulatorPressMonitor
from reverse_quant.monitors.uspto_monitor import UsptoMonitor
from reverse_quant.provenance import sha256_hex, utc_now
from reverse_quant.storage.repository import EventRepository, engine_from_url

# ----- parse_iso ----------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected_year",
    [
        ("2025-05-15", 2025),
        ("2025-05-15T16:00:00Z", 2025),
        ("2025-05-15T16:00:00-04:00", 2025),
        ("Mon, 15 May 2025 16:00:00 GMT", 2025),
        ("", None),
        ("not a date", None),
        (None, None),
    ],
)
def test_parse_iso(raw, expected_year):
    out = parse_iso(raw)
    if expected_year is None:
        assert out is None
    else:
        assert out is not None
        assert out.year == expected_year


def test_filter_by_cursor_drops_old_events():
    e1 = MonitorEvent(
        event_id="a", source="x", source_url="https://www.sec.gov/a",
        source_document_hash=sha256_hex("a"), fetch_timestamp=utc_now(),
        raw_content="a", entity_ids=["e"], event_type="t",
        metadata={"d": "2024-01-01"},
    )
    e2 = MonitorEvent(
        event_id="b", source="x", source_url="https://www.sec.gov/b",
        source_document_hash=sha256_hex("b"), fetch_timestamp=utc_now(),
        raw_content="b", entity_ids=["e"], event_type="t",
        metadata={"d": "2025-06-01"},
    )
    cursor = datetime(2025, 1, 1, tzinfo=UTC)
    filtered, new_max = filter_by_cursor(
        [e1, e2],
        date_of=lambda ev: parse_iso(ev.metadata.get("d")),
        cursor=cursor,
    )
    assert [e.event_id for e in filtered] == ["b"]
    assert new_max == datetime(2025, 6, 1, tzinfo=UTC)


def test_filter_by_cursor_keeps_undatable_events():
    """Events with no parseable date are kept; dedup catches duplicates."""
    e = MonitorEvent(
        event_id="x", source="x", source_url="https://www.sec.gov/x",
        source_document_hash=sha256_hex("x"), fetch_timestamp=utc_now(),
        raw_content="x", entity_ids=["e"], event_type="t",
        metadata={},
    )
    filtered, new_max = filter_by_cursor(
        [e],
        date_of=lambda _: None,
        cursor=datetime(2025, 1, 1, tzinfo=UTC),
    )
    assert filtered == [e]
    assert new_max is None


# ----- USPTO cursor wiring ------------------------------------------------


USPTO_RESPONSE = {
    "results": [
        {
            "reel-no": "12345",
            "frame-no": "0001",
            "conveyance-text": "ASSIGNMENT",
            "execution-date": "2025-06-01",
            "patent-numbers": ["11000000"],
        },
        {
            "reel-no": "12300",
            "frame-no": "0099",
            "conveyance-text": "ASSIGNMENT",
            "execution-date": "2024-01-01",
            "patent-numbers": ["10000000"],
        },
    ]
}


def _uspto_transport(payload: dict) -> httpx.MockTransport:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=json.dumps(payload))
    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_uspto_cursor_filters_old_records():
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    repo.upsert_cursor(
        source="uspto", entity_id="Acme Capital", event_type="patent_assignment",
        last_seen_at=datetime(2025, 1, 1, tzinfo=UTC),
    )
    async with httpx.AsyncClient(transport=_uspto_transport(USPTO_RESPONSE)) as ac:
        mon = UsptoMonitor(
            tracked_assignee_names=["Acme Capital"],
            client=ac,
            repository=repo,
            request_interval_seconds=0,
        )
        events = await mon.poll()
    # Only the 2025-06-01 record should survive
    assert len(events) == 1
    assert events[0].metadata["execution_date"] == "2025-06-01"
    new_cursor = repo.get_cursor(
        source="uspto", entity_id="Acme Capital", event_type="patent_assignment"
    )
    assert new_cursor is not None
    assert new_cursor.year == 2025


@pytest.mark.asyncio
async def test_uspto_without_repo_returns_everything():
    async with httpx.AsyncClient(transport=_uspto_transport(USPTO_RESPONSE)) as ac:
        mon = UsptoMonitor(
            tracked_assignee_names=["Acme Capital"],
            client=ac,
            request_interval_seconds=0,
        )
        events = await mon.poll()
    assert len(events) == 2


# ----- GitHub cursor wiring -----------------------------------------------


GITHUB_RESPONSE = {
    "items": [
        {
            "sha": "abc123",
            "html_url": "https://github.com/o/r/commit/abc123",
            "repository": {"full_name": "o/r"},
            "commit": {
                "message": "fix typo",
                "author": {"email": "alice@citadel.com", "date": "2025-06-01T12:00:00Z"},
            },
        },
        {
            "sha": "def456",
            "html_url": "https://github.com/o/r/commit/def456",
            "repository": {"full_name": "o/r"},
            "commit": {
                "message": "old change",
                "author": {"email": "bob@citadel.com", "date": "2024-01-01T12:00:00Z"},
            },
        },
    ]
}


@pytest.mark.asyncio
async def test_github_cursor_filters_old_commits():
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    repo.upsert_cursor(
        source="github", entity_id="citadel.com", event_type="commit",
        last_seen_at=datetime(2025, 1, 1, tzinfo=UTC),
    )

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=json.dumps(GITHUB_RESPONSE))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as ac:
        mon = GithubMonitor(
            tracked_email_domains=["citadel.com"],
            client=ac,
            repository=repo,
            request_interval_seconds=0,
        )
        events = await mon.poll()
    assert len(events) == 1
    assert "abc123" in events[0].source_url


# ----- Regulator press cursor wiring --------------------------------------


PRESS_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>SEC Press Releases</title>
  <item>
    <title>SEC Charges Acme Capital with violations</title>
    <link>https://www.sec.gov/news/press-release/2025-100</link>
    <description>Acme Capital was charged today.</description>
    <pubDate>Mon, 15 May 2025 16:00:00 GMT</pubDate>
  </item>
  <item>
    <title>Old SEC release naming Acme Capital</title>
    <link>https://www.sec.gov/news/press-release/2024-001</link>
    <description>Acme Capital prior activity.</description>
    <pubDate>Mon, 15 May 2024 16:00:00 GMT</pubDate>
  </item>
</channel></rss>
"""


@pytest.mark.asyncio
async def test_press_cursor_filters_old_releases():
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    repo.upsert_cursor(
        source="regulator_press",
        entity_id="sec",
        event_type="press_release_sec",
        last_seen_at=datetime(2025, 1, 1, tzinfo=UTC),
    )

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=PRESS_RSS, headers={"content-type": "application/rss+xml"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as ac:
        mon = RegulatorPressMonitor(
            tracked_entity_aliases=["acme capital"],
            feeds={"sec": "https://www.sec.gov/news/pressreleases.rss"},
            client=ac,
            repository=repo,
            request_interval_seconds=0,
        )
        events = await mon.poll()
    # Only the 2025 release survives the cursor filter
    assert len(events) == 1
    assert "2025" in events[0].source_url
