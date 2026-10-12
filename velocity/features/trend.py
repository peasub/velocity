"""Trend and price-structure features (S09-P01; OR-2, VH-01). Version ``trend.v1``.

Known at the close: every value uses only bars from ``MarketView``. Moving averages are simple; the EMA reuses
the tested ``resources`` code. A feature without enough history is None, never a guess.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Sequence

from velocity.data.bars import Bar
from velocity.engine.view import MarketView

VERSION = "trend.v1"
YEAR = 252


def sma(bars: Sequence[Bar], n: int) -> Decimal | None:
    return sum((b.close for b in bars[-n:]), Decimal(0)) / n if len(bars) >= n else None


def ema(bars: Sequence[Bar], n: int) -> Decimal | None:
    from velocity_resources.indicators.decimal_indicators import ema as _ema
    return _ema([b.close for b in bars], n) if len(bars) >= n else None


def slope(bars: Sequence[Bar], n: int, lag: int = 20) -> Decimal | None:
    """Change of the n-session SMA over ``lag`` sessions, as a fraction of its earlier value."""
    now, before = sma(bars, n), sma(bars[:-lag], n) if len(bars) > lag else None
    return (now / before - 1) if now is not None and before else None


def breakout(bars: Sequence[Bar], n: int) -> bool | None:
    """True when the last close is above the highest high of the n sessions before it."""
    if len(bars) < n + 1:
        return None
    return bars[-1].close > max(b.high for b in bars[-n - 1:-1])


def trend_features(view: MarketView, security_id: str) -> dict[str, object]:
    bars = view.history(security_id, YEAR + 21)
    last = bars[-1].close if bars else None
    year = bars[-YEAR:]
    s50, s200 = sma(bars, 50), sma(bars, 200)
    hi, lo = (max(b.high for b in year), min(b.low for b in year)) if len(year) >= YEAR else (None, None)
    return {
        "version": VERSION,
        "session": bars[-1].session if bars else None,
        "sma20": sma(bars, 20), "sma50": s50, "sma200": s200, "ema20": ema(bars, 20),
        "above_sma200": (last > s200) if s200 is not None else None,
        "sma50_above_sma200": (s50 > s200) if s50 is not None and s200 is not None else None,
        "sma50_slope20": slope(bars, 50),
        "from_52w_high": (last / hi - 1) if hi else None,
        "from_52w_low": (last / lo - 1) if lo else None,
        "breakout20": breakout(bars, 20), "breakout55": breakout(bars, 55),
        "mom_12_1": (bars[-22].close / bars[-YEAR - 1].close - 1) if len(bars) >= YEAR + 1 else None,
    }
