"""Initial structure extraction: produce a navigable map of a regulatory document."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from reverse_quant.client import AnthropicClient

PROMPT_PATH = Path(__file__).resolve().parents[3] / "prompts" / "document_map.txt"


class AllegedAction(BaseModel):
    actor: str
    action: str
    when: str
    page_ref: str


class MonetaryFigure(BaseModel):
    amount: str
    currency: str
    context: str
    page_ref: str


class DocumentMap(BaseModel):
    title: str
    document_type: str = Field(description="e.g. 'SEBI interim order', 'SEC complaint', 'Form ADV Part 2'")
    entities: list[str] = Field(default_factory=list)
    instruments: list[str] = Field(default_factory=list)
    timeframes: list[str] = Field(default_factory=list)
    alleged_actions: list[AllegedAction] = Field(default_factory=list)
    monetary_figures: list[MonetaryFigure] = Field(default_factory=list)
    regulatory_articles: list[str] = Field(default_factory=list)
    key_tables: list[str] = Field(default_factory=list)


def _read_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def extract_document_map(pdf_path: Path, client: AnthropicClient) -> DocumentMap:
    """Extract the structural map of a single regulatory PDF."""
    pdf_path = Path(pdf_path)
    data = base64.standard_b64encode(pdf_path.read_bytes()).decode("ascii")

    system = _read_prompt()
    user_block: list[dict[str, Any]] = [
        {
            "type": "document",
            "source": {"type": "base64", "media_type": "application/pdf", "data": data},
            "title": pdf_path.name,
            "cache_control": {"type": "ephemeral", "ttl": "1h"},
        },
        {
            "type": "text",
            "text": (
                "Produce the document map as a single JSON object matching the schema "
                "described in the system prompt. No prose, no code fences."
            ),
        },
    ]
    result = client.call(
        messages=[{"role": "user", "content": user_block}],
        system=system,
        max_tokens=4096,
        json_mode=True,
    )
    return DocumentMap.model_validate_json(result.text)
