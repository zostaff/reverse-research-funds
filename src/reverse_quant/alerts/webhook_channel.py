"""Generic outbound-HTTP alert channel.

POSTs the AlertPayload (as JSON) to an arbitrary URL. Useful for:
  - downstream consumers that already speak HTTP (PagerDuty, OpsGenie, Discord)
  - bespoke internal routers / queue ingestors
  - testing without standing up Slack / SES

The caller controls the URL, optional bearer token, and optional extra headers
(for HMAC signing, tenant IDs, etc.). Body shape:

    {
      "payload": <AlertPayload.model_dump(mode='json')>,
      "event_id": "...",
      "ensemble_runs": N,
      "ensemble_agreement": 0.83,
      "enrichment_cost_usd": 0.42
    }
"""

from __future__ import annotations

from typing import Any

import httpx
import structlog

from reverse_quant.alerts.base import AlertPayload
from reverse_quant.pipelines.enrichment import EnrichedEvent

log = structlog.get_logger(__name__)


class WebhookChannel:
    channel_name: str = "webhook"

    def __init__(
        self,
        url: str,
        *,
        bearer_token: str | None = None,
        extra_headers: dict[str, str] | None = None,
        timeout_seconds: float = 10.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not url.startswith(("http://", "https://")):
            raise ValueError("url must be an http(s) URL")
        self.url = url
        self.bearer_token = bearer_token
        self.extra_headers = dict(extra_headers or {})
        self.timeout_seconds = timeout_seconds
        self._client = client
        self._owns_client = client is None

    async def send(self, payload: AlertPayload, enrichment: EnrichedEvent) -> bool:
        body: dict[str, Any] = {
            "payload": payload.model_dump(mode="json"),
            "event_id": enrichment.event_id,
            "ensemble_runs": enrichment.ensemble_runs,
            "ensemble_agreement": enrichment.ensemble_agreement,
            "enrichment_cost_usd": enrichment.enrichment_cost_usd,
        }
        headers: dict[str, str] = {"Content-Type": "application/json", **self.extra_headers}
        if self.bearer_token:
            headers["Authorization"] = f"Bearer {self.bearer_token}"

        client = self._client or httpx.AsyncClient(timeout=self.timeout_seconds)
        try:
            resp = await client.post(self.url, json=body, headers=headers)
            ok = 200 <= resp.status_code < 300
            if not ok:
                log.warning(
                    "webhook.send_failed",
                    url=self.url,
                    status=resp.status_code,
                    body=resp.text[:200],
                )
            return ok
        except httpx.HTTPError as exc:
            log.warning("webhook.send_error", url=self.url, error=str(exc))
            return False
        finally:
            if self._owns_client:
                await client.aclose()
