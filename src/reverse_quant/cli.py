"""CLI: discover, scaffold, and inspect cases.

Entry point registered as the `reverse-quant` console script:

    reverse-quant list-cases
    reverse-quant show-case jane_street_sebi_2025
    reverse-quant new-case my_investigation
    reverse-quant doctor jane_street_sebi_2025   # check missing documents
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table

from reverse_quant.cases import create_case, list_cases, load_case

console = Console()


def cmd_list_cases(args: argparse.Namespace) -> int:
    slugs = list_cases()
    if not slugs:
        console.print("[yellow]No cases found.[/yellow] Run `reverse-quant new-case <slug>`.")
        return 0
    table = Table(title="Cases", show_lines=False)
    table.add_column("slug", style="cyan")
    table.add_column("title")
    table.add_column("documents")
    table.add_column("missing", style="red")
    for slug in slugs:
        c = load_case(slug)
        missing = c.missing_documents()
        table.add_row(
            slug,
            c.title,
            str(len(c.documents)),
            str(len(missing)) if missing else "0",
        )
    console.print(table)
    return 0


def cmd_show_case(args: argparse.Namespace) -> int:
    c = load_case(args.slug)
    console.rule(f"[bold cyan]{c.slug}[/bold cyan]")
    console.print(f"[bold]title:[/bold]      {c.title}")
    console.print(f"[bold]subject:[/bold]    {c.subject}")
    console.print(f"[bold]regulator:[/bold]  {c.regulator}")
    console.print(f"[bold]date:[/bold]       {c.date}")
    console.print(f"[bold]techniques:[/bold] {', '.join(c.techniques)}")
    console.print("\n[bold]hypothesis:[/bold]")
    console.print(f"  {c.hypothesis.strip()}\n")
    console.print("[bold]documents:[/bold]")
    for d in c.documents:
        marker = "[green]✓[/green]" if d.exists else "[red]✗[/red]"
        console.print(f"  {marker} [{d.role}] {d.path}")
        if d.url:
            console.print(f"      url: {d.url}")
        if d.description:
            console.print(f"      desc: {d.description}")
    if c.notes.strip():
        console.print("\n[bold]notes:[/bold]")
        console.print(f"  {c.notes.strip()}")
    return 0


def cmd_new_case(args: argparse.Namespace) -> int:
    try:
        path = create_case(args.slug)
    except (FileExistsError, FileNotFoundError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        return 1
    console.print(f"[green]Created[/green] {path}")
    console.print(f"Edit {path / 'case.yaml'} to fill in documents + hypothesis.")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    """Check that every document a case references is on disk."""
    c = load_case(args.slug)
    missing = c.missing_documents()
    if not missing:
        console.print(f"[green]OK[/green] all {len(c.documents)} documents present for {c.slug!r}")
        return 0
    console.print(f"[red]Missing[/red] {len(missing)} document(s) for {c.slug!r}:")
    for d in missing:
        console.print(f"  - {d.path}")
        if d.url:
            console.print(f"      download: curl -L -o {d.path} {d.url}")
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="reverse-quant", description="reverse-quant case CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-cases", help="list all defined cases").set_defaults(func=cmd_list_cases)

    show = sub.add_parser("show-case", help="show details of one case")
    show.add_argument("slug")
    show.set_defaults(func=cmd_show_case)

    new = sub.add_parser("new-case", help="scaffold a new case from the template")
    new.add_argument("slug")
    new.set_defaults(func=cmd_new_case)

    doc = sub.add_parser("doctor", help="check that all documents for a case are on disk")
    doc.add_argument("slug")
    doc.set_defaults(func=cmd_doctor)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        rc: int = args.func(args)
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        return 1
    return rc


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["Path", "build_parser", "main"]
