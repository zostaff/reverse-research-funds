"""Initialize the SQLite DB and load the tracked-entities registry.

Usage:
    python scripts/seed_database.py
    python scripts/seed_database.py --db sqlite:///custom.db
    python scripts/seed_database.py --entities path/to/custom_entities.yaml
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table

from reverse_quant.storage.repository import engine_from_url
from reverse_quant.tracked_entities import load_registry, seed_path

console = Console()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Initialize the monitoring SQLite DB")
    p.add_argument("--db", default="sqlite:///reverse_quant.db", help="SQLAlchemy URL")
    p.add_argument(
        "--entities",
        type=Path,
        default=None,
        help="Path to seed_entities.yaml (defaults to packaged seed)",
    )
    args = p.parse_args(argv)

    engine = engine_from_url(args.db)
    console.print(f"[green]✓[/green] schema created at {args.db}")

    entities = load_registry(args.entities or seed_path())
    table = Table(title=f"Tracked entities ({len(entities)})")
    table.add_column("id", style="cyan")
    table.add_column("name")
    table.add_column("CIKs")
    table.add_column("email domains")
    for e in entities:
        table.add_row(
            e.id,
            e.name,
            ", ".join(e.all_ciks()) or "—",
            ", ".join(e.email_domains) or "—",
        )
    console.print(table)
    engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
