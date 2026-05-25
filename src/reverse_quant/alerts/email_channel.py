"""Email alert channel — provider-API based (NOT SMTP).

Supported providers:
  - "sendgrid"  → POST https://api.sendgrid.com/v3/mail/send  (Authorization: Bearer)
  - "postmark"  → POST https://api.postmarkapp.com/email      (X-Postmark-Server-Token)

SES is intentionally left as an additional path the caller can supply via the
generic `provider="custom"` + `send_fn=...` hook (avoids an aws-sdk dep here).
Do NOT use raw SMTP — bounces, suppression and reputation handling are too
much surface for one channel module.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Literal

import httpx
import structlog

from reverse_quant.alerts.base import AlertPayload
from reverse_quant.pipelines.enrichment import EnrichedEvent

log = structlog.get_logger(__name__)

Provider = Literal["sendgrid", "postmark", "custom"]

# Caller can plug their own sender (e.g. SES via aioboto3). Receives the
# rendered (subject, html_body) plus the (sender, recipients) list and returns
# True iff delivered.
CustomSender = Callable[
    [str, str, str, list[str]], Awaitable[bool]
]  # (subject, html_body, sender, recipients) -> bool


class EmailChannel:
    channel_name: str = "email"

    def __init__(
        self,
        *,
        sender: str,
        recipients: list[str],
        provider: Provider = "sendgrid",
        api_key: str | None = None,
        send_fn: CustomSender | None = None,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        if not sender or "@" not in sender:
            raise ValueError("sender must be an email address")
        if not recipients:
            raise ValueError("at least one recipient required")
        if provider in ("sendgrid", "postmark") and not api_key:
            raise ValueError(f"provider={provider!r} requires api_key")
        if provider == "custom" and send_fn is None:
            raise ValueError("provider='custom' requires a send_fn")
        self.sender = sender
        self.recipients = list(recipients)
        self.provider = provider
        self.api_key = api_key
        self._send_fn = send_fn
        self._client = client
        self._owns_client = client is None
        self.timeout_seconds = timeout_seconds

    async def send(self, payload: AlertPayload, enrichment: EnrichedEvent) -> bool:
        subject = payload.title[:200]
        html_body = self._render_html(payload, enrichment)
        try:
            if self.provider == "custom":
                assert self._send_fn is not None
                return await self._send_fn(subject, html_body, self.sender, self.recipients)
            client = self._client or httpx.AsyncClient(timeout=self.timeout_seconds)
            try:
                if self.provider == "sendgrid":
                    return await self._send_sendgrid(client, subject, html_body)
                if self.provider == "postmark":
                    return await self._send_postmark(client, subject, html_body)
            finally:
                if self._owns_client:
                    await client.aclose()
            return False
        except httpx.HTTPError as exc:
            log.warning("email.send_error", provider=self.provider, error=str(exc))
            return False

    async def _send_sendgrid(
        self, client: httpx.AsyncClient, subject: str, html: str
    ) -> bool:
        body = {
            "personalizations": [{"to": [{"email": r} for r in self.recipients]}],
            "from": {"email": self.sender},
            "subject": subject,
            "content": [{"type": "text/html", "value": html}],
        }
        resp = await client.post(
            "https://api.sendgrid.com/v3/mail/send",
            json=body,
            headers={"Authorization": f"Bearer {self.api_key}"},
        )
        ok = 200 <= resp.status_code < 300
        if not ok:
            log.warning("sendgrid.send_failed", status=resp.status_code, body=resp.text[:200])
        return ok

    async def _send_postmark(
        self, client: httpx.AsyncClient, subject: str, html: str
    ) -> bool:
        body = {
            "From": self.sender,
            "To": ", ".join(self.recipients),
            "Subject": subject,
            "HtmlBody": html,
            "MessageStream": "outbound",
        }
        resp = await client.post(
            "https://api.postmarkapp.com/email",
            json=body,
            headers={"X-Postmark-Server-Token": str(self.api_key)},
        )
        ok = 200 <= resp.status_code < 300
        if not ok:
            log.warning("postmark.send_failed", status=resp.status_code, body=resp.text[:200])
        return ok

    def _render_html(self, payload: AlertPayload, enrichment: EnrichedEvent) -> str:
        actions_html = "".join(f"<li>{_escape(a)}</li>" for a in payload.suggested_actions) or "<li><em>none</em></li>"
        # Only render the source link if the URL is safe (http/https) — refuses
        # javascript:, data:, file: and anything else that could XSS a client.
        safe_url = payload.full_event_url if _is_safe_http_url(payload.full_event_url) else ""
        link_html = (
            f'<a href="{_escape(safe_url)}">source</a> &middot; ' if safe_url else "source unavailable &middot; "
        )
        return (
            f"<h2>{_escape(payload.title)}</h2>"
            f"<p><b>Confidence:</b> {payload.confidence:.2f} &middot; "
            f"<b>Ensemble:</b> {enrichment.ensemble_runs} runs / "
            f"{enrichment.ensemble_agreement:.2f} agreement</p>"
            f"<p><b>Summary:</b> {_escape(payload.summary)}</p>"
            f"<p><b>Verified evidence:</b> {_escape(payload.evidence_summary)}</p>"
            f"<p><b>Suggested actions:</b><ul>{actions_html}</ul></p>"
            f"<p>{link_html}cost ${enrichment.enrichment_cost_usd:.4f}</p>"
        )


def _is_safe_http_url(url: str) -> bool:
    """Refuse javascript:, data:, file:, and anything that isn't http(s)."""
    lower = url.strip().lower()
    return lower.startswith(("http://", "https://"))


def _escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
