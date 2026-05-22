"""NSE minute-bar loader.

This file is intentionally a thin loader over locally-cached CSV/Parquet. NSE does not provide
a free public minute-bar API; for production work you need:

  - Truedata (https://www.truedata.in/)
  - NSE Data Vendor program (https://www.nseindia.com/products-services/data-vendor-services)
  - Or an authorised broker's historical bars feed (e.g. Zerodha Kite Connect, Upstox API)

Local layout this loader expects:

    data/processed/minute_bars/{ticker}/{YYYY-MM-DD}.parquet

with columns: timestamp (datetime64), open, high, low, close, volume, ltp (optional)
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from reverse_quant.config import get_config


def _path_for(ticker: str, day: date) -> Path:
    cfg = get_config()
    return cfg.processed_dir / "minute_bars" / ticker / f"{day.isoformat()}.parquet"


def load_minute_bars(ticker: str, day: date) -> pd.DataFrame:
    """Load minute bars for a single (ticker, day) from local cache.

    Returns a DataFrame indexed by timestamp with columns:
    [open, high, low, close, volume, ltp].
    Raises FileNotFoundError if the cache is empty for this day.
    """
    path = _path_for(ticker, day)
    if not path.exists():
        raise FileNotFoundError(
            f"No minute bars at {path}. See module docstring for how to obtain NSE data."
        )
    df = pd.read_parquet(path)
    if "timestamp" in df.columns:
        df = df.set_index("timestamp")
    return df.sort_index()


def sample_synthetic_expiry(
    ticker: str = "BANKNIFTY-CONST-A",
    day: date | None = None,
    *,
    morning_buy_inflate: float = 3.0,
    afternoon_sell_inflate: float = 4.0,
    seed: int = 0,
) -> pd.DataFrame:
    """Return a synthetic minute-bar DataFrame for tests / notebook 03.

    Designed to mimic the SEBI-style pattern: heavy aggressive buying in the morning at prices
    above the running LTP, followed by larger afternoon selling. Useful for verifying the
    `analyse_expiry_day` metrics without paid data.
    """
    rng = np.random.default_rng(seed)
    day = day or date(2025, 1, 16)
    session_open = datetime.combine(day, time(9, 15))
    n_bars = 6 * 60 + 15  # 09:15 - 15:30 inclusive
    timestamps = [session_open + timedelta(minutes=i) for i in range(n_bars)]

    base_price = 1000.0
    prices = base_price + np.cumsum(rng.normal(0.0, 0.5, size=n_bars))
    morning_mask = np.array([t.hour < 12 for t in timestamps])
    volumes = rng.integers(50, 200, size=n_bars).astype(float)
    volumes[morning_mask] *= morning_buy_inflate
    volumes[~morning_mask] *= afternoon_sell_inflate

    # Side flag: 1 = aggressive buy, -1 = aggressive sell.
    side = np.where(morning_mask, 1, -1)
    # LTP: morning trades cross at price strictly >= LTP; afternoon trades at <= LTP.
    ltp = pd.Series(prices).shift(1).fillna(prices[0]).values
    trade_price = prices.copy()
    trade_price[morning_mask] = ltp[morning_mask] + rng.uniform(0.05, 0.3, morning_mask.sum())
    trade_price[~morning_mask] = ltp[~morning_mask] - rng.uniform(
        0.05, 0.3, (~morning_mask).sum()
    )

    df = pd.DataFrame(
        {
            "open": prices,
            "high": np.maximum(prices, trade_price),
            "low": np.minimum(prices, trade_price),
            "close": trade_price,
            "volume": volumes,
            "ltp": ltp,
            "side": side,  # +1 buy, -1 sell — synthetic only
        },
        index=pd.DatetimeIndex(timestamps, name="timestamp"),
    )
    df.attrs["ticker"] = ticker
    return df
