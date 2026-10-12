"""Trend features (S09-P01): hand values and the same definitions the VH studies used."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pandas as pd
import pytest

from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.view import MarketView
from velocity.features.trend import breakout, sma, trend_features
from velocity.studies.panel import add_features

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
LOADED = dt.datetime(2026, 10, 12, tzinfo=UTC)


def series(closes: list[float]) -> list:
    days = CAL.sessions(dt.date(2025, 1, 2), dt.date(2026, 10, 9))[-len(closes):]
    return [make_bar("NYSE:LHX", "LHX", d, str(c), str(c + 1), str(c - 1), str(c), 10**6, "t", LOADED)
            for d, c in zip(days, closes)]


def test_sma_and_breakout_by_hand() -> None:
    b = series([10, 11, 12, 13, 20])
    assert sma(b, 4) == D("14")
    assert breakout(b, 4) is True       # 20 > max high of the 4 before (14)
    assert breakout(b[:-1], 3) is False  # 13 is not above 13 (the high of 12 + 1)
    assert sma(b, 6) is None


def test_features_match_the_study_definitions() -> None:
    closes = [100 + (i % 37) - (i % 11) + i * 0.1 for i in range(300)]
    bars = series(closes)
    store = BarStore()
    store.add(bars)
    clock = SimClock(CAL)
    clock.advance(Event(CAL.close_utc(bars[-1].session), Phase.CLOSE, bars[-1].session))
    f = trend_features(MarketView(store, clock, vintage=LOADED), "NYSE:LHX")
    panel = add_features(pd.DataFrame({"security_id": "NYSE:LHX", "session": [pd.Timestamp(b.session) for b in bars],
                                       "open": closes, "high": [c + 1 for c in closes], "low": [c - 1 for c in closes],
                                       "close": closes, "volume": 1e6})).iloc[-1]
    assert float(f["sma200"]) == pytest.approx(panel["sma200"])
    assert float(f["sma50"]) == pytest.approx(panel["sma50"])
    assert float(f["mom_12_1"]) == pytest.approx(panel["mom_12_1"])
    assert f["above_sma200"] == (closes[-1] > panel["sma200"])
    assert f["version"] == "trend.v1" and f["from_52w_high"] <= 0 <= f["from_52w_low"]
