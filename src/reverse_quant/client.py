"""Anthropic client wrapper with retry, structured logging, usage tracking, dry-run."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import structlog
from anthropic import Anthropic, APIStatusError, RateLimitError
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from reverse_quant.config import Config, get_config

log = structlog.get_logger(__name__)


class JSONParseError(ValueError):
    """Raised when the model returns text that cannot be parsed as JSON."""


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    requests: int = 0
    json_retries: int = 0

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_creation_input_tokens += other.cache_creation_input_tokens
        self.cache_read_input_tokens += other.cache_read_input_tokens
        self.requests += other.requests
        self.json_retries += other.json_retries


@dataclass
class CallResult:
    text: str
    usage: Usage
    raw: Any = field(default=None, repr=False)


def _is_overloaded(exc: BaseException) -> bool:
    return isinstance(exc, APIStatusError) and getattr(exc, "status_code", None) == 529


class AnthropicClient:
    """Thin wrapper. Owns a single Anthropic SDK client + cumulative Usage."""

    def __init__(self, config: Config | None = None, *, sdk: Any = None) -> None:
        self.config = config or get_config()
        self._sdk: Any = sdk or Anthropic(api_key=self.config.anthropic_api_key or None)
        self.usage = Usage()

    # ----- public API ---------------------------------------------------------

    def call(
        self,
        messages: list[dict[str, Any]],
        *,
        system: str | list[dict[str, Any]] | None = None,
        model: str | None = None,
        max_tokens: int = 4096,
        json_mode: bool = False,
        temperature: float = 0.0,
    ) -> CallResult:
        model = model or self.config.model_main

        if self.config.dry_run:
            log.info(
                "dry_run.call",
                model=model,
                json_mode=json_mode,
                max_tokens=max_tokens,
                n_messages=len(messages),
            )
            return CallResult(text="{}" if json_mode else "", usage=Usage())

        text, usage, raw = self._call_with_retry(
            messages=messages,
            system=system,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
        )

        if json_mode:
            text, usage = self._parse_json_with_retry(
                first_text=text,
                first_usage=usage,
                messages=messages,
                system=system,
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
            )

        self.usage.add(usage)
        return CallResult(text=text, usage=usage, raw=raw)

    def total_cost_so_far(self) -> float:
        return self._cost(self.usage)

    def reset_usage(self) -> None:
        self.usage = Usage()

    # ----- internals ----------------------------------------------------------

    @retry(
        retry=retry_if_exception_type((RateLimitError,))
        | retry_if_exception_type(APIStatusError),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        stop=stop_after_attempt(5),
        reraise=True,
    )
    def _call_with_retry(
        self,
        *,
        messages: list[dict[str, Any]],
        system: str | list[dict[str, Any]] | None,
        model: str,
        max_tokens: int,
        temperature: float,
    ) -> tuple[str, Usage, Any]:
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": messages,
            "temperature": temperature,
        }
        if system is not None:
            kwargs["system"] = system

        try:
            response = self._sdk.messages.create(**kwargs)
        except APIStatusError as exc:
            if _is_overloaded(exc) or isinstance(exc, RateLimitError):
                log.warning("anthropic.retryable_error", code=getattr(exc, "status_code", None))
                raise
            raise

        text = _extract_text(response)
        usage = _extract_usage(response)
        return text, usage, response

    def _parse_json_with_retry(
        self,
        *,
        first_text: str,
        first_usage: Usage,
        messages: list[dict[str, Any]],
        system: str | list[dict[str, Any]] | None,
        model: str,
        max_tokens: int,
        temperature: float,
    ) -> tuple[str, Usage]:
        text = first_text
        usage = first_usage
        for attempt in range(3):  # initial + 2 retries
            try:
                json.loads(_strip_code_fences(text))
                return _strip_code_fences(text), usage
            except json.JSONDecodeError:
                usage.json_retries += 1
                if attempt == 2:
                    raise JSONParseError(
                        f"Model failed to return valid JSON after 3 attempts. Last output: {text[:500]}"
                    ) from None
                log.warning("json.malformed.retrying", attempt=attempt)
                repair_messages = [
                    *messages,
                    {"role": "assistant", "content": text},
                    {
                        "role": "user",
                        "content": (
                            "Your previous response was not valid JSON. "
                            "Return ONLY a single JSON object that matches the schema. "
                            "No prose, no code fences."
                        ),
                    },
                ]
                text, more_usage, _ = self._call_with_retry(
                    messages=repair_messages,
                    system=system,
                    model=model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
                usage.add(more_usage)
        raise JSONParseError("unreachable")

    def _cost(self, u: Usage) -> float:
        p = self.config
        return (
            u.input_tokens * p.price_input_per_mtok / 1_000_000
            + u.output_tokens * p.price_output_per_mtok / 1_000_000
            + u.cache_creation_input_tokens * p.price_cache_write_1h_per_mtok / 1_000_000
            + u.cache_read_input_tokens * p.price_cache_read_per_mtok / 1_000_000
        )


# ---------- helpers ---------------------------------------------------------


def _extract_text(response: Any) -> str:
    blocks = getattr(response, "content", None) or []
    parts: list[str] = []
    for block in blocks:
        # SDK returns objects with .type and .text
        if getattr(block, "type", None) == "text":
            parts.append(getattr(block, "text", "") or "")
        elif isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text", "") or "")
    return "".join(parts)


def _extract_usage(response: Any) -> Usage:
    raw = getattr(response, "usage", None)
    if raw is None:
        return Usage(requests=1)
    return Usage(
        input_tokens=getattr(raw, "input_tokens", 0) or 0,
        output_tokens=getattr(raw, "output_tokens", 0) or 0,
        cache_creation_input_tokens=getattr(raw, "cache_creation_input_tokens", 0) or 0,
        cache_read_input_tokens=getattr(raw, "cache_read_input_tokens", 0) or 0,
        requests=1,
    )


def _strip_code_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        # remove opening fence (optionally ```json)
        first_newline = t.find("\n")
        if first_newline != -1:
            t = t[first_newline + 1 :]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3].rstrip()
    return t
