"""CLI for running the monitoring loop.

Usage:
    python scripts/run_monitor.py --config config.yaml --once
    python scripts/run_monitor.py --config config.yaml --forever

Config YAML structure:

    db_url: sqlite:///reverse_quant.db
    user_agent: "Your Name your@email.com"   # required for EDGAR
    ensemble_size: 3
    monitors:
      - type: edgar
        # tracked_entities: pulled from the registry; or override with explicit CIKs:
        ciks: ["0001067983"]
        form_types: ["13F-HR", "13D", "13G"]
    alerts:
      - type: stdout
      - type: file
        path: data/alerts.jsonl
    # Slack and email channels are stubs in this commit; do not configure.

Production cron / k8s migration:
    - Wrap `run_once()` in a k8s CronJob (every poll_interval_seconds).
    - For a long-running daemon, use APScheduler in-process or systemd.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Any

import yaml
from rich.console import Console

from reverse_quant.alerts import (
    EmailChannel,
    FileChannel,
    SlackChannel,
    StdoutChannel,
    WebhookChannel,
)
from reverse_quant.client import AnthropicClient
from reverse_quant.monitors import EdgarMonitor
from reverse_quant.pipelines.orchestrator import MonitoringOrchestrator
from reverse_quant.storage.repository import EventRepository, engine_from_url
from reverse_quant.tracked_entities import load_registry

console = Console()


def _build_monitors(
    config: dict[str, Any], user_agent: str
) -> list:
    monitors: list = []
    for entry in config.get("monitors", []) or []:
        kind = entry["type"]
        if kind == "edgar":
            ciks = entry.get("ciks")
            if not ciks:
                ciks = [c for e in load_registry() for c in e.all_ciks()]
            monitors.append(
                EdgarMonitor(
                    tracked_ciks=ciks,
                    user_agent=user_agent,
                    form_types=tuple(entry.get("form_types", ("13F-HR", "13D", "13G", "ADV"))),
                )
            )
        else:
            console.print(
                f"[yellow]WARN[/yellow] monitor type {kind!r} is a stub; skipping"
            )
    return monitors


def _build_alert_channels(config: dict[str, Any]) -> list:
    channels: list = []
    for entry in config.get("alerts", []) or []:
        kind = entry["type"]
        if kind == "stdout":
            channels.append(StdoutChannel())
        elif kind == "file":
            channels.append(FileChannel(entry["path"]))
        elif kind == "slack":
            channels.append(SlackChannel(
                webhook_url=os.path.expandvars(entry["webhook_url"]),
                channel=entry.get("channel"),
            ))
        elif kind == "email":
            channels.append(EmailChannel(
                sender=entry["sender"],
                recipients=list(entry["recipients"]),
                provider=entry.get("provider", "sendgrid"),
                api_key=os.path.expandvars(entry["api_key"]) if "api_key" in entry else None,
            ))
        elif kind == "webhook":
            channels.append(WebhookChannel(
                url=os.path.expandvars(entry["url"]),
                bearer_token=os.path.expandvars(entry["bearer_token"]) if "bearer_token" in entry else None,
                extra_headers=entry.get("headers"),
            ))
        else:
            console.print(
                f"[yellow]WARN[/yellow] alert type {kind!r} is unknown; skipping"
            )
    return channels


async def _run(
    config_path: Path,
    *,
    once: bool,
    forever: bool,
    scheduler: bool,
    serve: bool,
    serve_host: str,
    serve_port: int,
) -> int:
    if not config_path.exists():
        console.print(f"[red]config not found: {config_path}[/red]")
        return 1
    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}

    user_agent = config.get("user_agent") or os.environ.get("EDGAR_USER_AGENT", "")
    if not user_agent:
        console.print(
            "[red]user_agent missing — set in config or via EDGAR_USER_AGENT env var[/red]"
        )
        return 1

    engine = engine_from_url(config.get("db_url", "sqlite:///reverse_quant.db"))
    repo = EventRepository(engine)
    monitors = _build_monitors(config, user_agent=user_agent)
    channels = _build_alert_channels(config)
    if not monitors:
        console.print("[red]no live monitors configured[/red]")
        return 1
    if not channels:
        console.print("[yellow]no alert channels configured — alerts will not be emitted[/yellow]")

    client = AnthropicClient()
    orch = MonitoringOrchestrator(
        monitors=monitors,
        triage_client=client,
        enrichment_client=client,
        repository=repo,
        alert_channels=channels,
        ensemble_size=int(config.get("ensemble_size", 3)),
    )

    # --serve runs the FastAPI ops app alongside whichever loop mode is chosen.
    serve_task: asyncio.Task[None] | None = None
    if serve:
        from reverse_quant.observability import create_app
        try:
            import uvicorn
        except ImportError:
            console.print("[red]--serve requires `uvicorn` (already in deps; reinstall .[dev])[/red]")
            return 1
        app = create_app(repo)
        cfg = uvicorn.Config(app, host=serve_host, port=serve_port, log_level="info")
        server = uvicorn.Server(cfg)
        serve_task = asyncio.create_task(server.serve())
        console.print(
            f"[green]/health, /metrics, /events, /alerts/{{id}} → "
            f"http://{serve_host}:{serve_port}[/green]"
        )

    try:
        if once:
            stats = await orch.run_once()
            console.print(stats)
            return 0
        if scheduler:
            from reverse_quant.pipelines.scheduler import MonitoringScheduler
            interval = int(config.get("interval_seconds", 600))
            sched = MonitoringScheduler(orch, interval_seconds=interval)
            await sched.serve_forever()
            return 0
        # default forever path
        await orch.run_forever()
        return 0
    finally:
        if serve_task is not None:
            serve_task.cancel()
            with __import__("contextlib").suppress(asyncio.CancelledError):
                await serve_task


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Run the reverse-quant monitoring loop")
    p.add_argument("--config", type=Path, required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--once", action="store_true", help="run a single poll cycle and exit")
    g.add_argument("--forever", action="store_true", help="plain asyncio loop")
    g.add_argument("--scheduler", action="store_true", help="APScheduler interval loop (recommended for daemon mode)")
    p.add_argument("--serve", action="store_true", help="also mount FastAPI ops app (/health, /metrics, /events)")
    p.add_argument("--serve-host", default="127.0.0.1")
    p.add_argument("--serve-port", type=int, default=8080)
    args = p.parse_args(argv)
    return asyncio.run(_run(
        args.config,
        once=args.once,
        forever=args.forever,
        scheduler=args.scheduler,
        serve=args.serve,
        serve_host=args.serve_host,
        serve_port=args.serve_port,
    ))


if __name__ == "__main__":
    sys.exit(main())
