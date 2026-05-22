"""Monitor tests — mocked HTTP for EdgarMonitor; stubs raise NotImplementedError."""

from __future__ import annotations

import httpx
import pytest

from reverse_quant.monitors import (
    EdgarMonitor,
    GithubMonitor,
    PacerMonitor,
    RegulatorPressMonitor,
    UsptoMonitor,
)
from reverse_quant.monitors.base import MonitorEvent, make_event_id

ATOM_FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>13F-HR — Berkshire Hathaway Inc</title>
    <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/1067983/000095017024000001/0000950170-24-000001-index.htm"/>
    <id>urn:tag:sec.gov,2008:accession-number=0000950170-24-000001</id>
    <updated>2024-05-15T16:00:00-04:00</updated>
    <summary>Sample 13F-HR summary.</summary>
  </entry>
</feed>
"""


def _mock_transport(atom_xml: str = ATOM_FIXTURE) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if "browse-edgar" in str(request.url) and "output=atom" in str(request.url):
            return httpx.Response(200, text=atom_xml, headers={"content-type": "application/atom+xml"})
        return httpx.Response(404, text="no mock")
    return httpx.MockTransport(handler)


def test_edgar_monitor_requires_user_agent_with_email():
    with pytest.raises(ValueError):
        EdgarMonitor(tracked_ciks=["0001067983"], user_agent="no email here")


@pytest.mark.asyncio
async def test_edgar_monitor_parses_atom_into_event():
    transport = _mock_transport()
    async with httpx.AsyncClient(transport=transport, headers={"User-Agent": "x x@y.z"}) as ac:
        mon = EdgarMonitor(
            tracked_ciks=["0001067983"],
            user_agent="test test@example.com",
            form_types=("13F-HR",),
            client=ac,
        )
        events = await mon.poll()
    assert len(events) == 1
    ev = events[0]
    assert isinstance(ev, MonitorEvent)
    assert ev.source == "edgar"
    assert ev.event_type == "13F-HR"
    assert "Berkshire" in ev.metadata["title"]
    assert ev.entity_ids == ["0001067983"]
    assert len(ev.source_document_hash) == 64


@pytest.mark.asyncio
async def test_edgar_monitor_swallows_per_cik_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="server error")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as ac:
        mon = EdgarMonitor(
            tracked_ciks=["0001067983", "0001423053"],
            user_agent="test test@example.com",
            form_types=("13F-HR",),
            client=ac,
        )
        events = await mon.poll()
    assert events == []


def test_make_event_id_is_deterministic():
    a = make_event_id("edgar", "https://example.com/foo", extra="acc-1")
    b = make_event_id("edgar", "https://example.com/foo", extra="acc-1")
    assert a == b
    assert len(a) == 32


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "monitor",
    [
        UsptoMonitor(tracked_assignee_names=["X"]),
        PacerMonitor(tracked_party_names=["X"]),
        RegulatorPressMonitor(tracked_entity_aliases=["X"]),
        GithubMonitor(tracked_email_domains=["x.com"]),
    ],
)
async def test_stubs_raise_not_implemented(monitor):
    with pytest.raises(NotImplementedError):
        await monitor.poll()
    with pytest.raises(NotImplementedError):
        await monitor.fetch_full_content("any")
