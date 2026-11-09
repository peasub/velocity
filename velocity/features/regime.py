"""Market regime features (S09-P04; OR-2, OR-5). Version ``regime.v1``.

Market-level context for the Orchestrator and risk: the index trend (SPY), the volatility level (VIX) and breadth
(the share of a supplied universe above its own 200-session average). Every input is a closed bar read through
``MarketView``. A series with too little history, no bars, or a last session different from the reference session
gives None, never a default and never a guess.

The labels (trend UP/DOWN/MIXED, vol CALM/NORMAL/STRESS, breadth STRONG/WEAK/NEUTRAL) are FEATURES ONLY. No rule,
gate or sizing reads them (S09-P04 task 2); a rule that wants one needs its own pre-registered study (VH-0n).

The reference session is the last closed session of the security asked (like the other groups), or, when that
security has no bars, SPY's last session, but only if it is the clock's last closed session (a stale SPY gives no
session and every market value None). A market series must share the reference session; a stale series is None.
``vix_change5`` is a fraction (0.5 = +50%), not VIX points.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Sequence

from velocity.data.bars import Bar
from velocity.engine.view import MarketView
from velocity.features.trend import sma, slope

VERSION = "regime.v1"
MARKET = "ARCA:SPY"
VIX = "CBOE:VIX"  # the CBOE index series; absent from the view means None, not an assumed level
LONG, MID, SLOPE_LAG, VIX_LAG = 200, 50, 20, 5
HISTORY = LONG + SLOPE_LAG + 1  # SPY bars: SMA200 now, and SMA50 twenty sessions ago

# Label thresholds. CONVENTIONAL round numbers from common practice, NOT tuned on any data, and NOT used by any
# rule or sizing. Changing one is a version bump of this group, not a settings change.
VIX_CALM_BELOW = Decimal("15")    # VIX under 15: calm
VIX_STRESS_FROM = Decimal("25")   # VIX at or above 25: stress
BREADTH_STRONG_FROM = Decimal("0.60")  # at least 60% of names above their 200-day average
BREADTH_WEAK_TO = Decimal("0.40")      # at most 40%
MIN_BREADTH_NAMES = 30  # fewer names with 200 closed bars on the reference session: breadth is None


def trend_label(close: Decimal | None, s50: Decimal | None, s200: Decimal | None,
                slope20: Decimal | None) -> str | None:
    """UP: close and SMA50 above SMA200 and SMA50 rising. DOWN: the mirror image. Anything else MIXED."""
    if None in (close, s50, s200, slope20):
        return None
    if close > s200 and s50 > s200 and slope20 > 0:
        return "UP"
    if close < s200 and s50 < s200 and slope20 < 0:
        return "DOWN"
    return "MIXED"


def vol_label(vix: Decimal | None) -> str | None:
    if vix is None:
        return None
    return "CALM" if vix < VIX_CALM_BELOW else "STRESS" if vix >= VIX_STRESS_FROM else "NORMAL"


def breadth_label(pct: Decimal | None) -> str | None:
    if pct is None:
        return None
    return "STRONG" if pct >= BREADTH_STRONG_FROM else "WEAK" if pct <= BREADTH_WEAK_TO else "NEUTRAL"


def _bars(view: MarketView, security_id: str, n: int, session: object) -> list[Bar]:
    """The last n closed bars, or [] when the series is empty or its last session is not the reference session."""
    bars = view.history(security_id, n)
    return bars if bars and bars[-1].session == session else []


def breadth(view: MarketView, universe: Sequence[str], session: object) -> tuple[Decimal | None, int]:
    """(share above own SMA200, names counted). A name counts only with 200 closed bars ending on ``session``."""
    above = counted = 0
    for sid in dict.fromkeys(universe):  # each name once, order kept
        bars = _bars(view, sid, LONG, session)
        s200 = sma(bars, LONG)
        if s200 is None:
            continue
        counted += 1
        above += bars[-1].close > s200
    if counted < MIN_BREADTH_NAMES:
        return None, counted
    return Decimal(above) / Decimal(counted), counted


def regime_features(view: MarketView, security_id: str,
                    universe: Sequence[str] | None = None) -> dict[str, object]:
    """Market regime at the last closed session. ``universe`` is the breadth universe (None: breadth is None)."""
    own = view.history(security_id, 1)
    spy_all = view.history(MARKET, HISTORY)
    if own:
        session = own[-1].session
    else:  # fallback: SPY's session counts only when it is the clock's last closed one (P3-1: no stale regime)
        session = spy_all[-1].session if spy_all and spy_all[-1].session == view.last_closed_session() else None
    spy = spy_all if spy_all and spy_all[-1].session == session else []
    last = spy[-1].close if spy else None
    s50, s200, slope20 = sma(spy, MID), sma(spy, LONG), slope(spy, MID, SLOPE_LAG)
    vix_bars = _bars(view, VIX, VIX_LAG + 1, session)
    vix = vix_bars[-1].close if vix_bars else None
    vix_chg = (vix / vix_bars[0].close - 1) if vix is not None and len(vix_bars) == VIX_LAG + 1 \
        and vix_bars[0].close != 0 else None
    pct, names = breadth(view, universe, session) if universe and session is not None else (None, 0)
    return {
        "version": VERSION,
        "session": session,
        "spy_above_sma50": (last > s50) if last is not None and s50 is not None else None,
        "spy_above_sma200": (last > s200) if last is not None and s200 is not None else None,
        "spy_sma50_above_sma200": (s50 > s200) if s50 is not None and s200 is not None else None,
        "spy_sma50_slope20": slope20,
        "vix": vix,
        "vix_change5": vix_chg,
        "breadth_above_sma200": pct,
        "breadth_names": names,
        "trend_label": trend_label(last, s50, s200, slope20),
        "vol_label": vol_label(vix),
        "breadth_label": breadth_label(pct),
    }
