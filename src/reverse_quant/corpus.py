"""CachedCorpus: load PDFs once, cache the prefix, run many queries cheaply.

Uses Anthropic's `cache_control={"type": "ephemeral", "ttl": "1h"}` on the
LAST document content block — this caches the entire prefix preceding it.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from reverse_quant.client import AnthropicClient
from reverse_quant.cost_calculator import estimate_pdf_tokens

T = TypeVar("T", bound=BaseModel)


class CachedCorpus:
    """A reusable cached prefix containing one or more PDF documents.

    The first query writes the cache; later queries within the 1h TTL read it.
    """

    def __init__(
        self,
        pdf_paths: list[Path] | None = None,
        client: AnthropicClient | None = None,
        *,
        document_labels: list[str] | None = None,
        text_blocks: list[str] | None = None,
    ) -> None:
        """Build a cached corpus from PDFs and/or text blocks.

        Either `pdf_paths` or `text_blocks` (or both) must be non-empty. Text
        blocks are useful for ingesting non-PDF content (RSS entries, Atom
        feeds, captured HTML) without the synthetic-PDF wrapper hack.
        """
        if client is None:
            raise ValueError("client is required")
        self.pdf_paths = [Path(p) for p in (pdf_paths or [])]
        self.text_blocks = list(text_blocks or [])
        if not self.pdf_paths and not self.text_blocks:
            raise ValueError(
                "CachedCorpus requires at least one of pdf_paths or text_blocks"
            )
        default_labels = [p.name for p in self.pdf_paths] + [
            f"text-block-{i}" for i in range(len(self.text_blocks))
        ]
        self.labels = document_labels or default_labels
        if len(self.labels) != len(self.pdf_paths) + len(self.text_blocks):
            raise ValueError(
                "document_labels length must match pdf_paths + text_blocks length"
            )
        self.client = client
        self._document_blocks = self._build_document_blocks()
        self._queries_executed = 0
        self._first_query_done = False

    # ----- public API ---------------------------------------------------------

    def query(self, question: str, *, max_tokens: int = 2048) -> str:
        messages = [
            {
                "role": "user",
                "content": [
                    *self._document_blocks,
                    {"type": "text", "text": question},
                ],
            }
        ]
        result = self.client.call(messages=messages, max_tokens=max_tokens)
        self._queries_executed += 1
        self._first_query_done = True
        return result.text

    def query_json(
        self,
        question: str,
        schema: type[T],
        *,
        max_tokens: int = 4096,
    ) -> T:
        instruction = (
            f"\n\nReturn ONLY a JSON object matching this schema "
            f"(no prose, no code fences):\n{json.dumps(schema.model_json_schema(), indent=2)}"
        )
        messages = [
            {
                "role": "user",
                "content": [
                    *self._document_blocks,
                    {"type": "text", "text": question + instruction},
                ],
            }
        ]
        result = self.client.call(messages=messages, max_tokens=max_tokens, json_mode=True)
        self._queries_executed += 1
        self._first_query_done = True
        try:
            return schema.model_validate_json(result.text)
        except ValidationError as exc:
            raise ValueError(
                f"Model output did not satisfy schema {schema.__name__}: {exc}"
            ) from exc

    @property
    def total_tokens_loaded(self) -> int:
        pdf_tokens = sum(estimate_pdf_tokens(p) for p in self.pdf_paths)
        # crude: ~4 bytes per token for text
        text_tokens = sum(max(len(t.encode("utf-8")) // 4, 1) for t in self.text_blocks)
        return pdf_tokens + text_tokens

    @property
    def queries_executed(self) -> int:
        return self._queries_executed

    def cost_report(self) -> dict[str, float | int]:
        u = self.client.usage
        cfg = self.client.config
        cache_write_cost = (
            u.cache_creation_input_tokens * cfg.price_cache_write_1h_per_mtok / 1_000_000
        )
        cache_read_cost = u.cache_read_input_tokens * cfg.price_cache_read_per_mtok / 1_000_000
        std_input_cost = u.input_tokens * cfg.price_input_per_mtok / 1_000_000
        output_cost = u.output_tokens * cfg.price_output_per_mtok / 1_000_000
        total_cost = cache_write_cost + cache_read_cost + std_input_cost + output_cost

        prefix_tokens = self.total_tokens_loaded
        no_cache_baseline = (
            self._queries_executed * prefix_tokens * cfg.price_input_per_mtok / 1_000_000
            + output_cost
        )
        savings_pct = (
            100.0 * (no_cache_baseline - total_cost) / no_cache_baseline
            if no_cache_baseline > 0
            else 0.0
        )
        return {
            "cache_write_cost_usd": cache_write_cost,
            "cache_read_cost_usd": cache_read_cost,
            "standard_input_cost_usd": std_input_cost,
            "output_cost_usd": output_cost,
            "total_cost_usd": total_cost,
            "queries_executed": self._queries_executed,
            "cost_per_query_usd": total_cost / max(self._queries_executed, 1),
            "no_cache_baseline_usd": no_cache_baseline,
            "savings_vs_no_cache_usd": no_cache_baseline - total_cost,
            "savings_percentage": savings_pct,
        }

    # ----- internals ----------------------------------------------------------

    def _build_document_blocks(self) -> list[dict[str, Any]]:
        blocks: list[dict[str, Any]] = []
        n_total = len(self.pdf_paths) + len(self.text_blocks)
        last_idx = n_total - 1

        for idx, path in enumerate(self.pdf_paths):
            data = base64.standard_b64encode(path.read_bytes()).decode("ascii")
            block: dict[str, Any] = {
                "type": "document",
                "source": {
                    "type": "base64",
                    "media_type": "application/pdf",
                    "data": data,
                },
                "title": self.labels[idx],
            }
            if idx == last_idx:
                block["cache_control"] = {"type": "ephemeral", "ttl": "1h"}
            blocks.append(block)

        offset = len(self.pdf_paths)
        for j, text in enumerate(self.text_blocks):
            idx = offset + j
            block = {
                "type": "document",
                "source": {
                    "type": "text",
                    "media_type": "text/plain",
                    "data": text,
                },
                "title": self.labels[idx],
            }
            if idx == last_idx:
                block["cache_control"] = {"type": "ephemeral", "ttl": "1h"}
            blocks.append(block)

        return blocks
