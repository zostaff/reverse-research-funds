"""Reference AlertChannel: append JSON-lines to a file."""

from __future__ import annotations

import json
from pathlib import Path

from reverse_quant.alerts.base import AlertPayload
from reverse_quant.pipelines.enrichment import EnrichedEvent
from reverse_quant.provenance import utc_now


class FileChannel:
    channel_name: str = "file"

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    async def send(self, payload: AlertPayload, enrichment: EnrichedEvent) -> bool:
        line = {
            "sent_at": utc_now().isoformat(),
            "payload": payload.model_dump(mode="json"),
            "event_id": enrichment.event_id,
            "ensemble_agreement": enrichment.ensemble_agreement,
        }
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
        return True
