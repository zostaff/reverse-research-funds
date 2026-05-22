"""Stub: Slack alert channel.

When implementing:
  - Use Slack's incoming-webhook URL OR the chat.postMessage Web API.
  - Webhook URL is the simplest path: a single POST with {"text": "..."} or a
    Block Kit payload — see https://api.slack.com/messaging/webhooks
  - For interactivity (buttons → escalate / dismiss), use chat.postMessage with
    `blocks` and host a small `slack_events` HTTP endpoint to receive the
    callbacks. Adds operational surface; do not adopt unless interactivity is
    actually used.

Adapter pattern: the only thing the orchestrator knows is `await chan.send(...)`.
The webhook URL / OAuth token live in the SlackChannel constructor (read from
env at boot — never logged).
"""

from __future__ import annotations

from reverse_quant.alerts.base import AlertPayload
from reverse_quant.pipelines.enrichment import EnrichedEvent


class SlackChannel:
    channel_name: str = "slack"

    def __init__(self, webhook_url: str | None = None, *, channel: str | None = None) -> None:
        self.webhook_url = webhook_url
        self.channel = channel

    async def send(self, payload: AlertPayload, enrichment: EnrichedEvent) -> bool:
        raise NotImplementedError(
            "SlackChannel is a stub. See module docstring for the webhook / "
            "chat.postMessage integration pattern."
        )
