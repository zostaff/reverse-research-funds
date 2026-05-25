"""Tests for the real Slack / email / webhook channel implementations.

All HTTP traffic is mocked via httpx.MockTransport — no network calls.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from reverse_quant.alerts import EmailChannel, SlackChannel, WebhookChannel
from reverse_quant.alerts.base import AlertPayload, payload_from_enrichment
from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.pipelines.enrichment import EnrichedEvent
from reverse_quant.pipelines.triage import TriageResult
from reverse_quant.provenance import (
    ConfidenceBreakdown,
    EvidenceTrail,
    sha256_hex,
    utc_now,
)


def _enrichment() -> tuple[EnrichedEvent, MonitorEvent, AlertPayload]:
    h = sha256_hex("body")
    ev = MonitorEvent(
        event_id="e1",
        source="edgar",
        source_url="https://www.sec.gov/foo",
        source_document_hash=h,
        fetch_timestamp=utc_now(),
        raw_content="body",
        entity_ids=["0001067983"],
        event_type="13F-HR",
        metadata={},
    )
    enr = EnrichedEvent(
        event_id="e1",
        triage_result=TriageResult(
            event_id="e1", is_significant=True, significance_score=0.9,
            triage_model="t", triage_timestamp=utc_now(), reasoning="r",
            suggested_enrichment="full",
        ),
        document_map=None, hostile_review=None, triangulation_results=[],
        ensemble_runs=3, ensemble_agreement=0.7,
        evidence_trails=[
            EvidenceTrail(
                claim_id="hr.0", claim_text="t", source_quote="verbatim",
                source_document_hash=h, source_page=1,
                extraction_model="opus", extraction_timestamp=utc_now(),
                verification_status="verified", verification_method="string_match",
            )
        ],
        confidence=ConfidenceBreakdown(
            final_score=0.65, evidence_count=1, direct_evidence_count=1,
            inferred_evidence_count=0, ensemble_runs=3, ensemble_agreement=0.7,
            adversarial_counter_score=0.0, formula_used="default_v1",
        ),
        enrichment_model="opus", enrichment_timestamp=utc_now(),
        enrichment_cost_usd=0.42,
    )
    return enr, ev, payload_from_enrichment(enr, ev)


def _transport(routes: dict[str, tuple[int, str]]) -> httpx.MockTransport:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        for needle, (status, body) in routes.items():
            if needle in str(request.url):
                captured.setdefault("requests", []).append({
                    "url": str(request.url),
                    "headers": dict(request.headers),
                    "body": request.content.decode("utf-8") if request.content else "",
                })
                return httpx.Response(status, text=body)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    transport.captured = captured  # type: ignore[attr-defined]
    return transport


# ----- Slack ---------------------------------------------------------------


def test_slack_rejects_non_slack_url():
    with pytest.raises(ValueError, match=r"hooks\.slack\.com"):
        SlackChannel(webhook_url="https://attacker.example/webhook")


@pytest.mark.asyncio
async def test_slack_sends_block_kit_payload():
    enr, _, payload = _enrichment()
    transport = _transport({"hooks.slack.com": (200, "ok")})
    async with httpx.AsyncClient(transport=transport) as ac:
        chan = SlackChannel("https://hooks.slack.com/services/T/B/abc", channel="#ops", client=ac)
        assert await chan.send(payload, enr) is True
    req = transport.captured["requests"][0]  # type: ignore[attr-defined]
    body = json.loads(req["body"])
    assert "blocks" in body
    assert body["channel"] == "#ops"
    # ensure title and confidence are in the rendered blocks
    flat = json.dumps(body)
    assert payload.title[:20] in flat
    assert "Confidence" in flat


@pytest.mark.asyncio
async def test_slack_returns_false_on_http_error():
    enr, _, payload = _enrichment()
    transport = _transport({"hooks.slack.com": (500, "server error")})
    async with httpx.AsyncClient(transport=transport) as ac:
        chan = SlackChannel("https://hooks.slack.com/services/T/B/abc", client=ac)
        assert await chan.send(payload, enr) is False


# ----- Email ---------------------------------------------------------------


def test_email_rejects_no_recipients():
    with pytest.raises(ValueError, match="recipient"):
        EmailChannel(sender="a@b.c", recipients=[], provider="sendgrid", api_key="x")


def test_email_rejects_provider_without_api_key():
    with pytest.raises(ValueError, match="api_key"):
        EmailChannel(sender="a@b.c", recipients=["d@e.f"], provider="sendgrid")


@pytest.mark.asyncio
async def test_email_sendgrid_sends():
    enr, _, payload = _enrichment()
    transport = _transport({"api.sendgrid.com": (202, "")})
    async with httpx.AsyncClient(transport=transport) as ac:
        chan = EmailChannel(
            sender="alerts@example.com",
            recipients=["oncall@example.com"],
            provider="sendgrid",
            api_key="SG.test",
            client=ac,
        )
        assert await chan.send(payload, enr) is True
    req = transport.captured["requests"][0]  # type: ignore[attr-defined]
    body = json.loads(req["body"])
    assert body["from"]["email"] == "alerts@example.com"
    assert body["personalizations"][0]["to"][0]["email"] == "oncall@example.com"
    assert "<h2>" in body["content"][0]["value"]
    assert req["headers"]["authorization"] == "Bearer SG.test"


@pytest.mark.asyncio
async def test_email_postmark_sends():
    enr, _, payload = _enrichment()
    transport = _transport({"postmarkapp.com": (200, '{"Message":"OK"}')})
    async with httpx.AsyncClient(transport=transport) as ac:
        chan = EmailChannel(
            sender="alerts@example.com",
            recipients=["a@b.c", "d@e.f"],
            provider="postmark",
            api_key="PM-test",
            client=ac,
        )
        assert await chan.send(payload, enr) is True
    req = transport.captured["requests"][0]  # type: ignore[attr-defined]
    body = json.loads(req["body"])
    assert body["To"] == "a@b.c, d@e.f"
    assert req["headers"]["x-postmark-server-token"] == "PM-test"


@pytest.mark.asyncio
async def test_email_custom_sender():
    enr, _, payload = _enrichment()
    captured: dict[str, Any] = {}

    async def my_sender(subject: str, html: str, sender: str, recipients: list[str]) -> bool:
        captured.update({"subject": subject, "html": html, "sender": sender, "recipients": recipients})
        return True

    chan = EmailChannel(
        sender="a@b.c", recipients=["x@y.z"], provider="custom", send_fn=my_sender
    )
    assert await chan.send(payload, enr) is True
    assert captured["sender"] == "a@b.c"
    assert "<h2>" in captured["html"]


def test_email_escapes_html():
    enr, _, _ = _enrichment()
    chan = EmailChannel(
        sender="a@b.c", recipients=["x@y.z"], provider="custom",
        send_fn=lambda *a: None,  # type: ignore[arg-type,return-value]
    )
    # Manually construct a payload with HTML injection attempt
    bad = AlertPayload(
        title="<script>alert(1)</script>", summary="<b>bold</b>",
        confidence=0.5, evidence_summary="quote<>", full_event_url="javascript:alert(2)",
        suggested_actions=["<img>"],
    )
    html = chan._render_html(bad, enr)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "javascript:alert(2)" not in html or "&quot;" in html


# ----- Webhook -------------------------------------------------------------


def test_webhook_rejects_bad_url():
    with pytest.raises(ValueError, match="http"):
        WebhookChannel(url="ftp://example/")


@pytest.mark.asyncio
async def test_webhook_posts_json_body_with_bearer():
    enr, _, payload = _enrichment()
    transport = _transport({"example.com": (200, "ok")})
    async with httpx.AsyncClient(transport=transport) as ac:
        chan = WebhookChannel(
            url="https://example.com/hook",
            bearer_token="secret",
            extra_headers={"X-Tenant": "primary"},
            client=ac,
        )
        assert await chan.send(payload, enr) is True
    req = transport.captured["requests"][0]  # type: ignore[attr-defined]
    body = json.loads(req["body"])
    assert body["event_id"] == "e1"
    assert body["payload"]["title"] == payload.title
    assert req["headers"]["authorization"] == "Bearer secret"
    assert req["headers"]["x-tenant"] == "primary"


@pytest.mark.asyncio
async def test_webhook_returns_false_on_5xx():
    enr, _, payload = _enrichment()
    transport = _transport({"example.com": (502, "bad gateway")})
    async with httpx.AsyncClient(transport=transport) as ac:
        chan = WebhookChannel(url="https://example.com/hook", client=ac)
        assert await chan.send(payload, enr) is False
