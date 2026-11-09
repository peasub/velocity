"""Market regime features (S09-P04): hand-built cases for each label, missing data, the breadth minimum, leakage."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.view import MarketView
from velocity.features import regime
from velocity.features.regime import (MIN_BREADTH_NAMES, breadth_label, regime_features, trend_label, vol_label)

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
LOADED = dt.datetime(2026, 10, 12, tzinfo=UTC)
DAYS = CAL.sessions(dt.date(2025, 1, 2), dt.date(2026, 10, 9))
OWN = "NYSE:LHX"


def put(store: BarStore, sid: str, closes: list[float], days=DAYS) -> None:
    """Daily bars with the given closes on the LAST len(closes) sessions of ``days``."""
    rows = []
    for d, c in zip(days[-len(closes):], closes):
        p = str(round(c, 4))
        rows.append(make_bar(sid, sid.split(":")[1], d, p, p, p, p, 10**6, "t", LOADED))
    store.add(rows)


def ramp(start: float, stop: float, n: int) -> list[float]:
    return [start + (stop - start) * i / (n - 1) for i in range(n)]


def view_of(store: BarStore, day=DAYS[-1]) -> MarketView:
    clock = SimClock(CAL)
    clock.advance(Event(CAL.close_utc(day), Phase.CLOSE, day))
    return MarketView(store, clock, vintage=LOADED)


def base(spy: list[float] | None = None, vix: list[float] | None = None) -> BarStore:
    s = BarStore()
    put(s, OWN, ramp(50, 60, 260))
    if spy is not None:
        put(s, "ARCA:SPY", spy)
    if vix is not None:
        put(s, "CBOE:VIX", vix)
    return s


def names(store: BarStore, up: int, down: int, n_bars: int = 200) -> list[str]:
    ids = []
    for i in range(up):
        put(store, f"NYSE:U{i}", ramp(50, 100, n_bars)); ids.append(f"NYSE:U{i}")
    for i in range(down):
        put(store, f"NYSE:D{i}", ramp(100, 50, n_bars)); ids.append(f"NYSE:D{i}")
    return ids


def test_trend_up_down_mixed_from_bars() -> None:
    up = regime_features(view_of(base(spy=ramp(300, 500, 260))), OWN)
    assert up["trend_label"] == "UP" and up["spy_above_sma200"] and up["spy_sma50_above_sma200"]
    assert up["spy_above_sma50"] and up["spy_sma50_slope20"] > 0
    down = regime_features(view_of(base(spy=ramp(500, 300, 260))), OWN)
    assert down["trend_label"] == "DOWN" and not down["spy_above_sma200"] and not down["spy_sma50_above_sma200"]
    assert down["spy_sma50_slope20"] < 0
    # a long uptrend whose last close falls under its 200-day average: mixed, not down
    mixed = regime_features(view_of(base(spy=ramp(300, 500, 259) + [250.0])), OWN)
    assert mixed["trend_label"] == "MIXED" and mixed["spy_above_sma200"] is False
    assert mixed["spy_sma50_above_sma200"] is True


def test_sma50_slope20_hand_value_on_a_linear_ramp() -> None:
    # closes 100, 101, ..., 359 (260 bars). The 50-day SMA of a ramp is its mid-point: now 359 - 24.5 = 334.5, twenty
    # sessions earlier 314.5, so the slope is 334.5 / 314.5 - 1 = 20 / 314.5 = 40 / 629. A different SMA length or
    # slope lag gives another number.
    f = regime_features(view_of(base(spy=[100.0 + i for i in range(260)])), OWN)
    assert abs(f["spy_sma50_slope20"] - D(40) / D(629)) < D("1e-20")


def test_trend_label_rules() -> None:
    d = D
    assert trend_label(d(110), d(105), d(100), d("0.01")) == "UP"
    assert trend_label(d(110), d(105), d(100), d("0")) == "MIXED"  # flat slope is not rising
    assert trend_label(d(90), d(95), d(100), d("-0.01")) == "DOWN"
    assert trend_label(d(90), d(95), d(100), d("0.01")) == "MIXED"
    assert trend_label(None, d(95), d(100), d("0.01")) is None


def test_vol_label_boundaries() -> None:
    assert vol_label(D("14.99")) == "CALM"
    assert vol_label(D("15")) == "NORMAL"  # the lower bound belongs to NORMAL
    assert vol_label(D("24.99")) == "NORMAL"
    assert vol_label(D("25")) == "STRESS"  # the upper bound belongs to STRESS
    assert vol_label(None) is None


def test_vix_level_change_and_label_from_bars() -> None:
    f = regime_features(view_of(base(vix=[17.0, 18.0, 20.0, 22.0, 30.0, 31.0])), OWN)
    assert f["vix"] == D("31") and f["vol_label"] == "STRESS"
    # 5 sessions back from the last close is the first of six bars: 17 -> 31 (distinct values pin the window)
    assert abs(f["vix_change5"] - (D("31") / D("17") - 1)) < D("0.0000001")
    # a seventh, older bar is not used: still measured from the bar 5 sessions back (17), not 6 back (99)
    g = regime_features(view_of(base(vix=[99.0, 17.0, 18.0, 20.0, 22.0, 30.0, 31.0])), OWN)
    assert abs(g["vix_change5"] - (D("31") / D("17") - 1)) < D("0.0000001")
    calm = regime_features(view_of(base(vix=[12.0] * 6)), OWN)
    assert calm["vol_label"] == "CALM" and calm["vix_change5"] == 0


def test_breadth_labels_and_share() -> None:
    assert breadth_label(D("0.60")) == "STRONG" and breadth_label(D("0.40")) == "WEAK"
    assert breadth_label(D("0.50")) == "NEUTRAL" and breadth_label(None) is None
    for up, down, label in ((24, 6, "STRONG"), (12, 18, "WEAK"), (15, 15, "NEUTRAL")):
        s = base()
        f = regime_features(view_of(s), OWN, names(s, up, down))
        assert f["breadth_above_sma200"] == D(up) / D(up + down)
        assert f["breadth_label"] == label and f["breadth_names"] == 30


def test_breadth_minimum_and_uncounted_names() -> None:
    s = base()
    ids = names(s, 20, MIN_BREADTH_NAMES - 21)  # one name short of the minimum
    f = regime_features(view_of(s), OWN, ids)
    assert f["breadth_above_sma200"] is None and f["breadth_label"] is None
    assert f["breadth_names"] == MIN_BREADTH_NAMES - 1
    # short history (199 bars), an unknown name and a stale name never count; each name counts once
    short = names(s, 0, 0)
    put(s, "NYSE:SHORT", ramp(50, 100, 199))
    put(s, "NYSE:STALE", ramp(50, 100, 220), days=DAYS[:-1])
    put(s, "NYSE:ONE", ramp(50, 100, 200))
    g = regime_features(view_of(s), OWN, ids + short + ["NYSE:SHORT", "NYSE:STALE", "NYSE:NONE", "NYSE:ONE", "NYSE:ONE"])
    assert g["breadth_names"] == MIN_BREADTH_NAMES and g["breadth_above_sma200"] == D(21) / D(30)


def test_missing_data_is_none_never_a_default() -> None:
    f = regime_features(view_of(base()), OWN)  # no SPY, no VIX, no universe
    assert f["version"] == "regime.v1" and f["session"] == DAYS[-1]
    market = [k for k in f if k not in ("version", "session", "breadth_names")]
    assert all(f[k] is None for k in market) and f["breadth_names"] == 0
    short = regime_features(view_of(base(spy=ramp(300, 500, 150), vix=[20.0] * 3)), OWN)
    assert short["trend_label"] is None and short["spy_above_sma200"] is None
    assert short["spy_above_sma50"] is True  # 150 bars is enough for the 50-day average
    assert short["vix"] == D("20") and short["vix_change5"] is None  # a level, but too few bars for a change
    assert regime_features(view_of(base()), OWN, [])["breadth_above_sma200"] is None


def test_stale_market_series_is_none() -> None:
    s = BarStore()  # SPY and VIX end one session before the security's last session
    put(s, OWN, ramp(50, 60, 260))
    put(s, "ARCA:SPY", ramp(300, 500, 260), days=DAYS[:-1])
    put(s, "CBOE:VIX", [20.0] * 6, days=DAYS[:-1])
    f = regime_features(view_of(s), OWN)
    assert f["session"] == DAYS[-1] and f["trend_label"] is None and f["vix"] is None and f["vol_label"] is None


def test_a_stale_spy_in_the_fallback_gives_no_regime() -> None:
    # the security has no bars and SPY ends 10 sessions before the clock (Juno S09-P04 P3-1): no session, all None
    s = BarStore()
    put(s, "ARCA:SPY", ramp(300, 500, 260), days=DAYS[:-10])
    put(s, "CBOE:VIX", [20.0] * 6, days=DAYS[:-10])
    f = regime_features(view_of(s), "NYSE:NONE")
    assert f["session"] is None
    assert f["trend_label"] is None and f["spy_above_sma200"] is None and f["vix"] is None and f["vol_label"] is None
    assert regime_features(view_of(s, DAYS[-11]), "NYSE:NONE")["trend_label"] == "UP"  # the same bars are fresh at their own clock


def test_session_falls_back_to_spy_when_the_security_has_no_bars() -> None:
    s = BarStore()
    put(s, "ARCA:SPY", ramp(300, 500, 260))
    f = regime_features(view_of(s), "NYSE:NONE")
    assert f["session"] == DAYS[-1] and f["trend_label"] == "UP"


def test_at_the_open_todays_bars_are_not_used() -> None:
    s = base(spy=ramp(300, 500, 260), vix=[20.0] * 5 + [40.0])
    clock = SimClock(CAL)
    clock.advance(Event(CAL.open_utc(DAYS[-1]), Phase.OPEN, DAYS[-1]))
    f = regime_features(MarketView(s, clock, vintage=LOADED), OWN)
    assert f["session"] == DAYS[-2] and f["vix"] == D("20")


def test_future_bars_change_nothing() -> None:
    cut = len(DAYS) - 30
    results = []
    for future in (1, 2):
        s, ids = BarStore(), []
        series = {OWN: ramp(50, 60, 260), "ARCA:SPY": ramp(300, 500, 260), "CBOE:VIX": [18.0] * 260}
        for i in range(MIN_BREADTH_NAMES):
            sid = f"NYSE:N{i}"; ids.append(sid)
            series[sid] = ramp(50, 100, 260) if i % 2 else ramp(100, 50, 260)
        for sid, closes in series.items():
            tail = len(DAYS) - cut - 1  # bars after the cut: replaced by a different "future" in each store
            closes = closes[:-tail] + [c * (1 + 0.5 * future * (-1) ** i) for i, c in enumerate(closes[-tail:])]
            put(s, sid, closes)
        results.append(regime_features(view_of(s, DAYS[cut]), OWN, ids))
    assert results[0] == results[1]
    assert results[0]["session"] == DAYS[cut] and results[0]["trend_label"] == "UP"
    assert results[0]["breadth_above_sma200"] == D("0.5")


def test_thresholds_are_conventional_constants_only() -> None:
    assert (regime.VIX_CALM_BELOW, regime.VIX_STRESS_FROM) == (D(15), D(25))
    assert (regime.BREADTH_STRONG_FROM, regime.BREADTH_WEAK_TO) == (D("0.60"), D("0.40"))
