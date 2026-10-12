"""Volatility features (S09-P02; OR-3 volatility stops, RK-1 sizing). Version ``vol.v1``.

All inputs come from ``MarketView``, so a feature can only use bars of sessions that have closed. ATR reuses
the tested ``resources`` indicators. The VH studies used the simple ATR (mean of 14 true ranges), which is
``atr(..., method="sma")`` here.
"""

from __future__ import annotations

import math
import statistics
from decimal import Decimal
from typing import Sequence

from velocity.data.bars import Bar
from velocity.engine.view import MarketView

VERSION = "vol.v1"


def _resources():
    from velocity_resources.indicators import decimal_indicators as di  # tested V1 code (resources/README.md)
    return di


def atr(bars: Sequence[Bar], length: int = 14, method: str = "wilder") -> Decimal | None:
    """ATR over ``bars`` (oldest first): Wilder's smoothing, or the simple mean of the last ``length`` true ranges."""
    di = _resources()
    h, low, c = [b.high for b in bars], [b.low for b in bars], [b.close for b in bars]
    if method == "wilder":
        return di.atr_wilder(h, low, c, length)
    if method == "sma":
        return di.atr_sma(h, low, c, length)
    raise ValueError(f"unknown ATR method {method!r}")


def realised_vol(bars: Sequence[Bar], window: int) -> float | None:
    """Annualised standard deviation of the last ``window`` daily close-to-close returns (252 sessions a year)."""
    closes = [float(b.close) for b in bars]
    if len(closes) < window + 1:
        return None
    rets = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - window, len(closes))]
    return statistics.stdev(rets) * math.sqrt(252)


def gap(bars: Sequence[Bar]) -> Decimal | None:
    """The last session's open against the previous close (a fraction; negative for a gap down)."""
    if len(bars) < 2 or bars[-2].close == 0:
        return None
    return bars[-1].open / bars[-2].close - 1


def volatility_features(view: MarketView, security_id: str) -> dict[str, object]:
    """Every vol.v1 feature for one stock at the view's time. Missing history gives None, never a zero."""
    bars = view.history(security_id, 70)
    a = atr(bars) if len(bars) >= 15 else None
    last = bars[-1].close if bars else None
    return {
        "version": VERSION,
        "session": bars[-1].session if bars else None,
        "atr14": a,
        "atr14_sma": atr(bars, method="sma") if len(bars) >= 15 else None,
        "atr14_pct": (a / last) if a is not None and last else None,
        "vol20": realised_vol(bars, 20),
        "vol60": realised_vol(bars, 60),
        "gap": gap(bars),
    }
