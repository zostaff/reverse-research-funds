"""Reference AlertChannel: pretty-print to stdout via rich."""

from __future__ import annotations

from rich.console import Console
from rich.panel import Panel

from reverse_quant.alerts.base import AlertPayload
from reverse_quant.pipelines.enrichment import EnrichedEvent


class StdoutChannel:
    channel_name: str = "stdout"

    def __init__(self, console: Console | None = None) -> None:
        self.console = console or Console()

    async def send(self, payload: AlertPayload, enrichment: EnrichedEvent) -> bool:
        body_lines = [
            f"[bold]confidence:[/bold] {payload.confidence:.2f}",
            "",
            f"[bold]summary:[/bold] {payload.summary}",
            "",
            f"[bold]evidence:[/bold] {payload.evidence_summary}",
        ]
        if payload.suggested_actions:
            body_lines.append("")
            body_lines.append("[bold]suggested actions:[/bold]")
            body_lines.extend(f"  - {a}" for a in payload.suggested_actions)
        body_lines.append("")
        body_lines.append(f"[dim]event_url: {payload.full_event_url}[/dim]")
        body_lines.append(
            f"[dim]provenance: ensemble_runs={enrichment.ensemble_runs} "
            f"agreement={enrichment.ensemble_agreement:.2f} "
            f"cost=${enrichment.enrichment_cost_usd:.4f}[/dim]"
        )
        self.console.print(Panel.fit("\n".join(body_lines), title=payload.title, border_style="cyan"))
        return True
