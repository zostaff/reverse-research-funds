"""Centralised configuration. Reads from environment / .env.

Pricing is captured here so the cost calculator stays a single source of truth
and never drifts away from `client.total_cost_so_far()`.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    anthropic_api_key: str = ""
    edgar_user_agent: str = "reverse-quant research contact@example.com"

    # Default to the most capable Claude model available at the time of writing.
    model_main: str = "claude-opus-4-7"
    # Cheaper model used for cost estimation / lightweight parsing.
    model_cheap: str = "claude-haiku-4-5-20251001"

    # Anthropic's 1h cache TTL (the API uses 5m by default; we explicitly opt in to 1h).
    cache_ttl_seconds: int = 3600

    data_dir: Path = Path("data")
    raw_dir: Path = Path("data/raw")
    processed_dir: Path = Path("data/processed")

    # Pricing per 1M tokens (USD). Update if Anthropic publishes new prices.
    # Numbers below correspond to Opus 4.7 published pricing.
    price_input_per_mtok: float = 5.00
    price_output_per_mtok: float = 25.00
    # 1h cache write = 2x input rate; cache read = 0.1x input rate.
    price_cache_write_1h_per_mtok: float = 10.00
    price_cache_read_per_mtok: float = 0.50

    # If True, client logs full request/response without making a real API call.
    dry_run: bool = False

    # Cost-overrun circuit breaker for the monitoring loop. When the
    # orchestrator's tracked daily enrichment spend exceeds this cap (USD),
    # subsequent significant events are stored + triaged but NOT enriched
    # until the next UTC day. Set to 0 to disable the breaker.
    daily_cost_cap_usd: float = 0.0


@lru_cache(maxsize=1)
def get_config() -> Config:
    return Config()
