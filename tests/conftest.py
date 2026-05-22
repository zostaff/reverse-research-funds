"""Shared pytest fixtures: mock Anthropic SDK + a tiny on-disk PDF for corpus tests."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from reverse_quant.client import AnthropicClient
from reverse_quant.config import Config

MINIMAL_PDF_BYTES = (
    b"%PDF-1.1\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<<>>>>endobj\n"
    b"4 0 obj<</Length 44>>stream\nBT /F1 12 Tf 50 750 Td (synthetic test pdf) Tj ET\nendstream endobj\n"
    b"xref\n0 5\n0000000000 65535 f \n0000000010 00000 n \n0000000060 00000 n \n"
    b"0000000110 00000 n \n0000000200 00000 n \ntrailer<</Size 5/Root 1 0 R>>\nstartxref\n260\n%%EOF\n"
)


@pytest.fixture
def tiny_pdf(tmp_path: Path) -> Path:
    p = tmp_path / "tiny.pdf"
    p.write_bytes(MINIMAL_PDF_BYTES)
    return p


@pytest.fixture
def test_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    # Reset the lru_cache so a fresh Config is read.
    from reverse_quant import config as cfg_mod

    cfg_mod.get_config.cache_clear()
    cfg = cfg_mod.get_config()
    return cfg


class FakeSDK:
    """Minimal stand-in for anthropic.Anthropic with a programmable response queue."""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

        sdk_self = self

        class _Messages:
            def create(self, **kwargs: Any) -> Any:
                sdk_self.calls.append(kwargs)
                if not sdk_self._responses:
                    raise AssertionError("FakeSDK ran out of queued responses")
                return sdk_self._responses.pop(0)

        self.messages = _Messages()


def make_response(
    text: str,
    *,
    input_tokens: int = 100,
    output_tokens: int = 50,
    cache_creation: int = 0,
    cache_read: int = 0,
) -> SimpleNamespace:
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_creation_input_tokens=cache_creation,
            cache_read_input_tokens=cache_read,
        ),
    )


@pytest.fixture
def fake_client_factory(test_config: Config) -> Iterator[Any]:
    """Yields a function that builds an AnthropicClient backed by a FakeSDK."""

    def _factory(responses: list[Any]) -> tuple[AnthropicClient, FakeSDK]:
        sdk = FakeSDK(responses)
        client = AnthropicClient(config=test_config, sdk=sdk)
        return client, sdk

    yield _factory


@pytest.fixture
def json_response_factory() -> Any:
    """Helper to build a response whose text is a JSON dump of the given payload."""

    def _build(payload: dict[str, Any], **usage: Any) -> SimpleNamespace:
        return make_response(json.dumps(payload), **usage)

    return _build
