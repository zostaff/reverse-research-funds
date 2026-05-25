"""Slack alert channel — incoming-webhook POST.

Use this with a Slack-app incoming webhook URL. Block Kit payload formatting
keeps the message readable without overflowing the channel.

For interactivity (buttons that re-route an alert through to a different
on-call) you need to host an HTTP endpoint for Slack to call back to — that is
out of scope for this commit. See Slack docs: https://api.slack.com/messaging/webhooks
"""

from __future__ import annotations

import httpx
import structlog

from reverse_quant.alerts.base import AlertPayload
from reverse_quant.pipelines.enrichment import EnrichedEvent

log = structlog.get_logger(__name__)


class SlackChannel:
    channel_name: str = "slack"

    def __init__(
        self,
        webhook_url: str,
        *,
        channel: str | None = None,
        timeout_seconds: float = 10.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not webhook_url or not webhook_url.startswith("https://hooks.slack.com/"):
            raise ValueError(
                "webhook_url must be a Slack incoming-webhook URL "
                "starting with https://hooks.slack.com/"
            )
        self.webhook_url = webhook_url
        self.channel = channel
        self.timeout_seconds = timeout_seconds
        self._client = client
        self._owns_client = client is None

    async def send(self, payload: AlertPayload, enrichment: EnrichedEvent) -> bool:
        body = self._build_block_kit(payload, enrichment)
        client = self._client or httpx.AsyncClient(timeout=self.timeout_seconds)
        try:
            resp = await client.post(self.webhook_url, json=body)
            ok = 200 <= resp.status_code < 300
            if not ok:
                log.warning(
                    "slack.send_failed",
                    status=resp.status_code,
                    body=resp.text[:200],
                )
            return ok
        except httpx.HTTPError as exc:
            log.warning("slack.send_error", error=str(exc))
            return False
        finally:
            if self._owns_client:
                await client.aclose()

    def _build_block_kit(
        self, payload: AlertPayload, enrichment: EnrichedEvent
    ) -> dict[str, object]:
        actions = "\n".join(f"• {a}" for a in payload.suggested_actions) or "_none_"
        blocks: list[dict[str, object]] = [
            {"type": "header", "text": {"type": "plain_text", "text": payload.title[:150]}},
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Confidence:* {payload.confidence:.2f}"},
                    {
                        "type": "mrkdwn",
                        "text": f"*Ensemble:* {enrichment.ensemble_runs} runs / "
                                f"{enrichment.ensemble_agreement:.2f} agreement",
                    },
                ],
            },
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*Summary:* {payload.summary}"}},
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Verified evidence:* {payload.evidence_summary[:1000]}",
                },
            },
            {"type": "section", "text": {"type": "mrkdwn", "text": f"*Suggested actions:*\n{actions}"}},
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": f"<{payload.full_event_url}|source>"},
                    {"type": "mrkdwn", "text": f"cost: ${enrichment.enrichment_cost_usd:.4f}"},
                ],
            },
        ]
        body: dict[str, object] = {"blocks": blocks, "text": payload.title}
        if self.channel:
            body["channel"] = self.channel
        return body
