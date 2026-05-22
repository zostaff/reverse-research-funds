"""Stub: email alert channel.

When implementing:
  - For transactional volume, use SES / Sendgrid / Postmark — do NOT use SMTP
    directly. Their SDKs handle bounces, suppression, and reputation.
  - Subject = AlertPayload.title; body = formatted summary + evidence + url.
  - Bcc all alerts to an internal archive address so the on-call team can audit
    delivery independent of the database.

Adapter pattern: the only thing the orchestrator knows is `await chan.send(...)`.
The SDK client + sender address live in the EmailChannel constructor.
"""

from __future__ import annotations

from reverse_quant.alerts.base import AlertPayload
from reverse_quant.pipelines.enrichment import EnrichedEvent


class EmailChannel:
    channel_name: str = "email"

    def __init__(
        self,
        *,
        sender: str,
        recipients: list[str],
        provider: str = "ses",
    ) -> None:
        self.sender = sender
        self.recipients = recipients
        self.provider = provider

    async def send(self, payload: AlertPayload, enrichment: EnrichedEvent) -> bool:
        raise NotImplementedError(
            "EmailChannel is a stub. See module docstring for the recommended "
            "provider integration pattern."
        )
