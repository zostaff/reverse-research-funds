"""Phase E tests: 429 backoff + alert rate-limit + secret redaction."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from reverse_quant.alerts.rate_limiter import AlertRateLimiter
from reverse_quant.monitors._http_retry import get_with_backoff
from reverse_quant.monitors.base import MonitorEvent
from reverse_quant.provenance import sha256_hex, utc_now
from reverse_quant.redaction import REDACTED, redact
from reverse_quant.storage.repository import EventRepository, engine_from_url

# ----- HTTP retry / backoff -----------------------------------------------


@pytest.mark.asyncio
async def test_backoff_succeeds_after_transient_429(monkeypatch):
    """First call returns 429, second returns 200 → backoff retries and wins."""
    async def _no_sleep(_):
        return
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    seq = iter([
        httpx.Response(429, text="slow down", headers={"Retry-After": "0"}),
        httpx.Response(200, text="OK"),
    ])

    def handler(_request: httpx.Request) -> httpx.Response:
        return next(seq)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as ac:
        resp = await get_with_backoff(ac, "https://example.com/", max_attempts=3, base_delay=0.0)
    assert resp is not None
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_backoff_passes_non_retryable_status_through(monkeypatch):
    """400/404 isn't retried — caller decides."""
    async def _no_sleep(_):
        return
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="not found")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as ac:
        resp = await get_with_backoff(ac, "https://example.com/", max_attempts=3, base_delay=0.0)
    assert resp is not None
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_backoff_exhausts_returns_final_response(monkeypatch):
    """Every attempt 429 → returns the final 429, caller logs and continues."""
    async def _no_sleep(_):
        return
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="overloaded")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as ac:
        resp = await get_with_backoff(ac, "https://example.com/", max_attempts=2, base_delay=0.0)
    assert resp is not None
    assert resp.status_code == 503


@pytest.mark.asyncio
async def test_backoff_returns_none_on_transport_error(monkeypatch):
    """Transport raises every attempt → None back."""
    async def _no_sleep(_):
        return
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("DNS down", request=_request)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as ac:
        resp = await get_with_backoff(ac, "https://example.com/", max_attempts=2, base_delay=0.0)
    assert resp is None


# ----- alert rate-limiter --------------------------------------------------


def test_rate_limiter_allows_up_to_max_then_blocks():
    rl = AlertRateLimiter(max_per_window=3, window_seconds=3600)
    assert rl.allow("citadel", "13F-HR") is True
    assert rl.allow("citadel", "13F-HR") is True
    assert rl.allow("citadel", "13F-HR") is True
    assert rl.allow("citadel", "13F-HR") is False
    # Different key → independent counter
    assert rl.allow("citadel", "13D") is True
    assert rl.allow("two_sigma", "13F-HR") is True


def test_rate_limiter_window_slides():
    """After the window expires, the bucket frees up."""
    rl = AlertRateLimiter(max_per_window=2, window_seconds=10)
    assert rl.allow("e", "t", now=100.0) is True
    assert rl.allow("e", "t", now=101.0) is True
    assert rl.allow("e", "t", now=102.0) is False
    # 100 falls out at now=110.000001, so we have headroom again at 111
    assert rl.allow("e", "t", now=111.0) is True


def test_rate_limiter_remaining_count():
    rl = AlertRateLimiter(max_per_window=3, window_seconds=60)
    assert rl.remaining("e", "t") == 3
    rl.allow("e", "t")
    assert rl.remaining("e", "t") == 2


def test_rate_limiter_rejects_bad_args():
    with pytest.raises(ValueError):
        AlertRateLimiter(max_per_window=0, window_seconds=60)
    with pytest.raises(ValueError):
        AlertRateLimiter(max_per_window=1, window_seconds=0)


# ----- secret redaction ---------------------------------------------------


@pytest.mark.parametrize(
    "secret",
    [
        "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz1234567890",
        "ghp_aaaaaaaaaaaaaaaaaaaa1234567890",
        "xoxb-1234567890-abcdefghij",
        "AKIAIOSFODNN7EXAMPLE",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSig123",  # JWT-shaped
    ],
)
def test_redact_catches_known_secret_shapes(secret: str):
    text = f"Some prelude. The secret is: {secret}. Tail follows."
    redacted, matched = redact(text)
    assert secret not in redacted
    assert REDACTED in redacted
    assert matched, f"no pattern matched {secret!r}"


def test_redact_preserves_innocent_text():
    text = "The fund reported $12.3M in Q1 with VaR limit at 1.5% of NAV."
    redacted, matched = redact(text)
    assert redacted == text
    assert matched == []


def test_redact_aws_secret_only_when_prefixed_by_key_name():
    """40-char base64-ish strings appear naturally; we only redact when a
    nearby identifier marks it as a secret."""
    standalone = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmn"  # 40 chars, no prefix
    redacted, matched = redact(standalone)
    assert redacted == standalone
    assert matched == []
    with_prefix = f"aws_secret_access_key={standalone}"
    redacted, matched = redact(with_prefix)
    assert standalone not in redacted
    assert "aws_secret_access_key" in matched


def test_redact_bearer_token_in_header():
    text = "Got 401 with Authorization: Bearer abc.def.ghi.someActualToken12345"
    redacted, matched = redact(text)
    assert "abc.def.ghi.someActualToken12345" not in redacted
    assert "bearer_token" in matched or "jwt" in matched


def test_redact_pem_private_key_block():
    pem = (
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "MIIEpQIBAAKCAQEAxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx\n"
        "-----END RSA PRIVATE KEY-----"
    )
    text = f"prelude\n{pem}\npostlude"
    redacted, matched = redact(text)
    assert "PRIVATE KEY" not in redacted
    assert "private_key_block" in matched


# ----- end-to-end: repository redacts on save -----------------------------


def test_repository_redacts_raw_content_on_save():
    repo = EventRepository(engine_from_url("sqlite:///:memory:"))
    leaked = "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz1234567890"
    ev = MonitorEvent(
        event_id="leak-1",
        source="edgar",
        source_url="https://www.sec.gov/foo",
        source_document_hash=sha256_hex("x"),
        fetch_timestamp=utc_now(),
        raw_content=f"Routine 13F-HR. Note: log line contained {leaked} accidentally.",
        entity_ids=["0001067983"],
        event_type="13F-HR",
        metadata={},
    )
    repo.save_event(ev)
    fetched = repo.get_event("leak-1")
    assert fetched is not None
    assert leaked not in fetched.raw_content
    assert REDACTED in fetched.raw_content
