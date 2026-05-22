"""Phase-A hardening tests: cursors, text-mode corpus, URL allowlist."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock

import httpx
import pytest

from reverse_quant.corpus import CachedCorpus
from reverse_quant.monitors import EdgarMonitor
from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.provenance import sha256_hex, utc_now
from reverse_quant.storage.repository import (
    DisallowedSourceURLError,
    EventRepository,
    engine_from_url,
)

# ----- URL allowlist ------------------------------------------------------


def test_repository_rejects_disallowed_host():
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    ev = MonitorEvent(
        event_id="bad-1",
        source="evil",
        source_url="https://attacker.example/poison",
        source_document_hash=sha256_hex("x"),
        fetch_timestamp=utc_now(),
        raw_content="x",
        entity_ids=["e1"],
        event_type="13F-HR",
        metadata={},
    )
    with pytest.raises(DisallowedSourceURLError):
        repo.save_event(ev)


def test_repository_accepts_allowed_host():
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    ev = MonitorEvent(
        event_id="ok-1",
        source="edgar",
        source_url="https://www.sec.gov/Archives/edgar/data/1067983/foo.htm",
        source_document_hash=sha256_hex("x"),
        fetch_timestamp=utc_now(),
        raw_content="x",
        entity_ids=["0001067983"],
        event_type="13F-HR",
        metadata={},
    )
    repo.save_event(ev)
    assert repo.event_exists("ok-1")


def test_repository_custom_allowlist():
    repo = EventRepository(
        engine_from_url("sqlite:///:memory:"),
        allowed_source_hosts=frozenset({"custom.example"}),
    )
    ev = MonitorEvent(
        event_id="c-1",
        source="custom",
        source_url="https://custom.example/foo",
        source_document_hash=sha256_hex("x"),
        fetch_timestamp=utc_now(),
        raw_content="x",
        entity_ids=["e"],
        event_type="X",
        metadata={},
    )
    repo.save_event(ev)
    assert repo.event_exists("c-1")


# ----- per-CIK cursor -----------------------------------------------------


def test_cursor_upsert_and_get():
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    t = utc_now()
    repo.upsert_cursor(source="edgar", entity_id="0001067983", event_type="13F-HR", last_seen_at=t)
    out = repo.get_cursor(source="edgar", entity_id="0001067983", event_type="13F-HR")
    assert out is not None
    assert out == t


def test_cursor_missing_returns_none():
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    assert repo.get_cursor(source="edgar", entity_id="0", event_type="X") is None


ATOM_TWO_ENTRIES = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>NEW 13F-HR</title>
    <link rel="alternate" href="https://www.sec.gov/Archives/edgar/data/1067983/000095012325002701/0000950170-25-002701-index.htm"/>
    <id>urn:tag:sec.gov,2008:accession-number=0000950170-25-002701</id>
    <updated>2025-05-15T16:00:00-04:00</updated>
    <summary>new</summary>
  </entry>
  <entry>
    <title>OLD 13F-HR</title>
    <link rel="alternate" href="https://www.sec.gov/Archives/edgar/data/1067983/000095012324008740/0000950123-24-008740-index.htm"/>
    <id>urn:tag:sec.gov,2008:accession-number=0000950123-24-008740</id>
    <updated>2024-05-15T16:00:00-04:00</updated>
    <summary>old</summary>
  </entry>
</feed>
"""


def _mock_transport():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=ATOM_TWO_ENTRIES,
                              headers={"content-type": "application/atom+xml"})
    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_edgar_monitor_skips_entries_before_cursor():
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    # cursor between the two entries: NEW (2025-05) is newer; OLD (2024-05) is older
    repo.upsert_cursor(
        source="edgar", entity_id="0001067983", event_type="13F-HR",
        last_seen_at=datetime(2024, 12, 31, tzinfo=UTC),
    )
    async with httpx.AsyncClient(transport=_mock_transport()) as ac:
        mon = EdgarMonitor(
            tracked_ciks=["0001067983"],
            user_agent="Test test@example.com",
            form_types=("13F-HR",),
            client=ac,
            repository=repo,
        )
        events = await mon.poll()
    assert len(events) == 1
    assert events[0].metadata["title"] == "NEW 13F-HR"
    # Cursor moves forward to NEW's updated timestamp
    new_cursor = repo.get_cursor(source="edgar", entity_id="0001067983", event_type="13F-HR")
    assert new_cursor is not None
    assert new_cursor > datetime(2024, 12, 31, tzinfo=UTC)


@pytest.mark.asyncio
async def test_edgar_monitor_without_repository_returns_all_entries():
    async with httpx.AsyncClient(transport=_mock_transport()) as ac:
        mon = EdgarMonitor(
            tracked_ciks=["0001067983"],
            user_agent="Test test@example.com",
            form_types=("13F-HR",),
            client=ac,
        )
        events = await mon.poll()
    # No cursor → both entries returned
    assert len(events) == 2


def test_edgar_monitor_rejects_github_noreply():
    with pytest.raises(ValueError, match="noreply"):
        EdgarMonitor(
            tracked_ciks=["0001067983"],
            user_agent="x x@users.noreply.github.com",
        )


# ----- text-mode CachedCorpus --------------------------------------------


def test_corpus_text_mode_builds_text_blocks():
    sdk = MagicMock()
    sdk.messages.create.return_value = MagicMock(
        content=[MagicMock(type="text", text="hello")],
        usage=MagicMock(input_tokens=10, output_tokens=5,
                        cache_creation_input_tokens=0, cache_read_input_tokens=0),
    )
    from reverse_quant.client import AnthropicClient
    client = AnthropicClient(sdk=sdk)
    corpus = CachedCorpus(client=client, text_blocks=["raw event text body"])
    assert corpus.total_tokens_loaded >= 1
    out = corpus.query("hi")
    assert out == "hello"
    # Inspect the request — last document block must carry cache_control
    sent = sdk.messages.create.call_args.kwargs
    blocks = sent["messages"][0]["content"]
    doc_blocks = [b for b in blocks if b.get("type") == "document"]
    assert len(doc_blocks) == 1
    assert doc_blocks[-1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert doc_blocks[-1]["source"]["type"] == "text"


def test_corpus_requires_pdfs_or_text():
    from reverse_quant.client import AnthropicClient
    from tests.conftest import FakeSDK
    client = AnthropicClient(sdk=FakeSDK([]))
    with pytest.raises(ValueError):
        CachedCorpus(client=client)


def test_corpus_mixed_pdf_and_text(tiny_pdf, fake_client_factory):
    client, sdk = fake_client_factory(
        [
            type("R", (), {
                "content": [type("B", (), {"type": "text", "text": "ok"})()],
                "usage": type("U", (), {
                    "input_tokens": 10, "output_tokens": 5,
                    "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0,
                })(),
            })()
        ]
    )
    corpus = CachedCorpus(
        pdf_paths=[tiny_pdf],
        client=client,
        text_blocks=["supplemental notes"],
    )
    corpus.query("q")
    sent = sdk.calls[0]
    blocks = sent["messages"][0]["content"]
    doc_blocks = [b for b in blocks if b.get("type") == "document"]
    assert len(doc_blocks) == 2
    # cache_control on the LAST block (the text one, since it comes after the PDF)
    assert doc_blocks[-1]["source"]["type"] == "text"
    assert doc_blocks[-1]["cache_control"]["type"] == "ephemeral"
