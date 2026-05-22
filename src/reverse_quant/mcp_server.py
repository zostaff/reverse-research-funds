"""MCP server exposing the six reverse-quant techniques as Claude Desktop prompts.

Unlike the Python API in `techniques/*`, this server **does not call the Anthropic
API**. Instead it exposes:

  - Prompts: pre-filled instruction templates for each technique. The user invokes
    them from the `/` menu in Claude Desktop. Claude (running on the user's
    subscription) reads the attached PDF(s) and executes the analysis.

  - Tools: small read-only helpers (list available corpus PDFs, read a prompt
    template) so the chat can discover what's available.

  - Resources: every PDF under `data/raw/` is exposed as a `reverse-quant://corpus/`
    resource, so the user can attach it to the conversation without finding the
    file in Finder.

This is the "no API key required" path. To use it from Claude Desktop:

  1. Install the package in a venv:           pip install -e .
  2. Add to claude_desktop_config.json:
       {
         "mcpServers": {
           "reverse-quant": {
             "command": "/abs/path/to/.venv/bin/reverse-quant-mcp"
           }
         }
       }
  3. Restart Claude Desktop. The prompts appear under the `/` menu.
"""

from __future__ import annotations

from pathlib import Path

from mcp.server.fastmcp import FastMCP

from reverse_quant.cases import list_cases as _list_cases
from reverse_quant.cases import load_case as _load_case
from reverse_quant.config import get_config

mcp = FastMCP("reverse-quant")

_PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"


def _load_prompt(name: str) -> str:
    return (_PROMPTS_DIR / f"{name}.txt").read_text(encoding="utf-8")


def _resolved_raw_dir() -> Path:
    """Anchor data/raw at the package root, not the cwd."""
    cfg = get_config()
    if cfg.raw_dir.is_absolute():
        return cfg.raw_dir
    return Path(__file__).resolve().parents[2] / cfg.raw_dir


# ---------- prompts (the techniques) ---------------------------------------


@mcp.prompt()
def document_map() -> str:
    """Extract a navigable structural map of the attached regulatory document.

    Attach a PDF to the conversation, then invoke this prompt.
    """
    return _load_prompt("document_map")


@mcp.prompt()
def hostile_review(hypothesis: str) -> str:
    """Attack a one-sentence hypothesis with verbatim contradictions from the
    attached corpus.

    Args:
        hypothesis: The single-sentence hypothesis to attack.
    """
    return _load_prompt("hostile_review").replace("{{HYPOTHESIS}}", hypothesis.strip())


@mcp.prompt()
def adversarial_interrogation(
    document_role: str = "regulator",
    adversary_role: str = "respondent defense team",
    n_weaknesses: int = 7,
) -> str:
    """Role-play an adversary attacking the weakest factual assertions in the
    attached document.

    Args:
        document_role: Who wrote the document (e.g. "regulator", "plaintiff").
        adversary_role: Whose perspective to argue from (e.g. "defendant").
        n_weaknesses: How many weaknesses to surface (default 7).
    """
    return (
        _load_prompt("adversarial")
        .replace("{{DOCUMENT_ROLE}}", document_role)
        .replace("{{ADVERSARY_ROLE}}", adversary_role)
        .replace("{{N}}", str(n_weaknesses))
    )


@mcp.prompt()
def triangulation(claim: str) -> str:
    """Triangulate a single claim across three attached sources.

    Attach three documents to the conversation in order (A, B, C). Claude will
    decide for each whether it supports / contradicts / is silent on the claim.

    Args:
        claim: The single-sentence claim to triangulate.
    """
    intro = (
        f"CLAIM: {claim.strip()}\n\n"
        "Three sources are attached to this conversation in order of attachment "
        "(SOURCE A, SOURCE B, SOURCE C). Apply the triangulation procedure described "
        "below.\n\n"
    )
    return intro + _load_prompt("triangulation")


@mcp.prompt()
def temporal_diff(fund_name: str) -> str:
    """Diff two attached versions of a fund's disclosure document.

    Attach the OLD version first, then the NEW version.

    Args:
        fund_name: Name of the fund whose disclosure you are diffing.
    """
    intro = (
        f"Fund: {fund_name.strip()}\n\n"
        "Two attachments are present: OLD version first, NEW version second.\n"
        "Apply the temporal-diff procedure described below.\n\n"
    )
    return intro + _load_prompt("temporal_diff")


@mcp.prompt()
def ensemble(
    frames: str = "manipulation,legitimate_market_making,third_explanation",
) -> str:
    """Argue the attached corpus from multiple incompatible framings, then
    synthesise convergence / divergence.

    Args:
        frames: Comma-separated list of framings (default three standard frames).
    """
    frame_list = [f.strip() for f in frames.split(",") if f.strip()]
    bullets = "\n".join(f"  - {f}" for f in frame_list)
    return (
        "You will argue the attached corpus from multiple incompatible framings.\n\n"
        "For each frame, produce a JSON object:\n"
        '  - frame: <name of framing>\n'
        "  - conclusion: one-paragraph statement of the case under this framing\n"
        "  - supporting_evidence: list of verbatim quotes with page references\n"
        "  - confidence: 0-1, your honest confidence that the framing fits the evidence\n\n"
        "After all frames, produce a META object:\n"
        "  - convergence_points: facts ALL framings agree on\n"
        "  - divergence_points: facts the corpus is silent on or where framings rely on assumption\n"
        "  - meta_analysis: 2-3 sentence synthesis of what the corpus actually supports vs interprets\n\n"
        f"Frames to argue, in order:\n{bullets}\n\n"
        "Return ONE JSON document with two top-level keys: 'frames' (list of frame objects) "
        "and 'meta' (the meta object). No prose, no code fences."
    )


# ---------- tools (helpers) ------------------------------------------------


@mcp.tool()
def list_corpus_documents() -> list[dict[str, str | int]]:
    """List every PDF under `data/raw/`. Use this to discover documents you can
    attach to a conversation.
    """
    root = _resolved_raw_dir()
    if not root.exists():
        return []
    out: list[dict[str, str | int]] = []
    for p in sorted(root.glob("**/*.pdf")):
        out.append(
            {
                "name": p.name,
                "absolute_path": str(p),
                "size_bytes": p.stat().st_size,
            }
        )
    return out


@mcp.tool()
def get_technique_instructions(technique: str) -> str:
    """Return the raw instruction text for a given technique. Useful when you
    want to inspect or adapt the prompt before running it.

    Valid techniques: document_map, hostile_review, adversarial,
    triangulation, temporal_diff
    """
    allowed = {"document_map", "hostile_review", "adversarial", "triangulation", "temporal_diff"}
    if technique not in allowed:
        raise ValueError(f"Unknown technique {technique!r}. Valid: {sorted(allowed)}")
    return _load_prompt(technique)


# ---------- case-aware tools ----------------------------------------------


@mcp.tool()
def list_cases() -> list[dict[str, str | int]]:
    """List every case under cases/. Each case bundles documents + hypothesis +
    which techniques to run. Use `get_case(slug)` to fetch the full record.
    """
    out: list[dict[str, str | int]] = []
    for slug in _list_cases():
        try:
            c = _load_case(slug)
        except Exception as exc:
            out.append({"slug": slug, "title": f"<load error: {exc}>", "documents": 0})
            continue
        out.append(
            {
                "slug": slug,
                "title": c.title,
                "subject": c.subject,
                "documents": len(c.documents),
                "missing_documents": len(c.missing_documents()),
            }
        )
    return out


@mcp.tool()
def get_case(slug: str) -> dict[str, object]:
    """Return the full record for one case: documents, hypothesis, techniques.

    Use this in chat to discover what to ask. Pass the returned `hypothesis`
    to `/hostile_review` to attack it; pass it to `/adversarial_interrogation`
    to argue from the defense side.
    """
    c = _load_case(slug)
    return {
        "slug": c.slug,
        "title": c.title,
        "subject": c.subject,
        "regulator": c.regulator,
        "date": c.date.isoformat() if c.date else None,
        "hypothesis": c.hypothesis,
        "techniques": c.techniques,
        "adversarial_args": c.adversarial_args,
        "documents": [
            {
                "role": d.role,
                "path": str(d.path),
                "absolute_path": str(d.absolute_path()),
                "exists": d.exists,
                "url": d.url,
                "description": d.description,
            }
            for d in c.documents
        ],
        "notes": c.notes,
    }


# ---------- resources (the PDF library) ------------------------------------


@mcp.resource("reverse-quant://corpus")
def corpus_index() -> str:
    """List of available corpus documents. Each PDF is also addressable
    individually at reverse-quant://corpus/{filename}.
    """
    docs = list_corpus_documents()
    if not docs:
        return "No PDFs found under data/raw/. See data/README.md for download instructions."
    lines = ["Available corpus documents:\n"]
    for d in docs:
        size_bytes = d["size_bytes"]
        assert isinstance(size_bytes, int)
        size_mb = size_bytes / (1024 * 1024)
        lines.append(f"  - {d['name']}  ({size_mb:.2f} MB)  →  {d['absolute_path']}")
    return "\n".join(lines)


def main() -> None:
    """stdio entry point — invoked as the `reverse-quant-mcp` console script."""
    mcp.run()


if __name__ == "__main__":
    main()
