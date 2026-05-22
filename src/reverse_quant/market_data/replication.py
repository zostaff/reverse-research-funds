"""SEBI-style expiry-day replication.

The SEBI Jane Street order describes (broadly) a pattern of aggressive morning buying that
moves the index basket up, followed by larger afternoon selling. This module implements a
minute-bar-level approximation of the metrics SEBI used. It is a CONCEPT VERIFICATION, not a
production HFT pipeline — tick data would give better LTP-impact precision.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd


@dataclass
class ExpiryDayAnalysis:
    date: date
    ticker: str
    morning_buy_volume: float
    afternoon_sell_volume: float
    ltp_impact_score: float  # 0-1: fraction of morning trades transacted above the running LTP
    flow_asymmetry_ratio: float  # afternoon_sell / morning_buy
    implied_leverage: float | None
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "ticker": self.ticker,
            "morning_buy_volume": self.morning_buy_volume,
            "afternoon_sell_volume": self.afternoon_sell_volume,
            "ltp_impact_score": self.ltp_impact_score,
            "flow_asymmetry_ratio": self.flow_asymmetry_ratio,
            "implied_leverage": self.implied_leverage,
            "notes": list(self.notes),
        }


DataLoader = Callable[[str, date], pd.DataFrame]


def _detect_side(df: pd.DataFrame) -> pd.Series:
    """Return a +1/-1 series for aggressive buys vs sells.

    Prefers an explicit 'side' column (from synthetic data or a quote-side-tagged feed).
    Otherwise applies the Lee-Ready uptick rule on close vs prior close.
    """
    if "side" in df.columns:
        return df["side"].astype(int)
    diff = df["close"].diff()
    return diff.where(diff != 0).ffill().pipe(lambda s: (s > 0).astype(int) * 2 - 1).fillna(0).astype(int)


def _ltp_impact_score(df: pd.DataFrame, morning_mask: pd.Series) -> float:
    """Fraction of morning aggressive-buy trades where close > prior LTP."""
    ltp = df["ltp"] if "ltp" in df.columns else df["close"].shift(1)
    side = _detect_side(df)
    is_buy = side > 0
    relevant = morning_mask & is_buy
    if relevant.sum() == 0:
        return 0.0
    above = (df.loc[relevant, "close"] > ltp.loc[relevant]).mean()
    return float(above)


def analyse_expiry_day(
    day: date,
    constituents: list[str],
    data_loader: DataLoader,
    *,
    ticker: str = "BANKNIFTY",
    morning_until_hour: int = 12,
) -> ExpiryDayAnalysis:
    """Compute SEBI-style expiry-day metrics across a list of constituents.

    Aggregates per-constituent minute bars from `data_loader`, splits the session into
    morning (before `morning_until_hour:00`) and afternoon, and returns:

      - morning_buy_volume:   sum of aggressive-buy volume in morning across constituents
      - afternoon_sell_volume: sum of aggressive-sell volume in afternoon across constituents
      - ltp_impact_score:     fraction of morning aggressive buys that printed > prior LTP
      - flow_asymmetry_ratio: afternoon_sell_volume / morning_buy_volume
      - implied_leverage:     None at this layer (requires derivatives book); callers can fill

    Notes are appended for any constituent the loader could not provide.
    """
    notes: list[str] = []
    morning_buy = 0.0
    afternoon_sell = 0.0
    ltp_scores: list[float] = []

    for sym in constituents:
        try:
            df = data_loader(sym, day)
        except FileNotFoundError as exc:
            notes.append(f"missing data for {sym}: {exc}")
            continue
        if df.empty:
            notes.append(f"empty bars for {sym}")
            continue

        hours = df.index.hour if hasattr(df.index, "hour") else pd.to_datetime(df.index).hour
        morning_mask = pd.Series(hours < morning_until_hour, index=df.index)
        side = _detect_side(df)

        morning_buy += float(
            df.loc[morning_mask & (side > 0), "volume"].sum()
        )
        afternoon_sell += float(
            df.loc[(~morning_mask) & (side < 0), "volume"].sum()
        )
        ltp_scores.append(_ltp_impact_score(df, morning_mask))

    ltp_impact = sum(ltp_scores) / len(ltp_scores) if ltp_scores else 0.0
    flow_ratio = afternoon_sell / morning_buy if morning_buy > 0 else 0.0

    return ExpiryDayAnalysis(
        date=day,
        ticker=ticker,
        morning_buy_volume=morning_buy,
        afternoon_sell_volume=afternoon_sell,
        ltp_impact_score=ltp_impact,
        flow_asymmetry_ratio=flow_ratio,
        implied_leverage=None,
        notes=notes,
    )
