"""Volatility features (S09-P02): hand values, agreement with resources, and no look-ahead."""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal as D

import pytest

from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.view import MarketView
from velocity.features.volatility import atr, gap, realised_vol, volatility_features

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
LOADED = dt.datetime(2026, 10, 12, tzinfo=UTC)


def bars(rows: list[tuple[str, str, str, str]], start: dt.date = dt.date(2026, 6, 1)) -> list:
    days = CAL.sessions(start, start + dt.timedelta(days=200))[:len(rows)]
    return [make_bar("NYSE:LHX", "LHX", d, o, h, low, c, 10**6, "t", LOADED) for d, (o, h, low, c) in zip(days, rows)]


def test_atr_by_hand() -> None:
    # True ranges after the first bar: max(H-L, |H-prevC|, |L-prevC|) = 3, 4, 2
    b = bars([("10", "11", "9", "10"), ("10", "12", "9", "11"), ("11", "15", "11", "14"), ("14", "14", "12", "13")])
    assert atr(b, length=3, method="sma") == D("3")
    assert atr(b, length=2, method="wilder") == D("2.75")  # seed (3+4)/2 = 3.5, then (3.5*1 + 2)/2 = 2.75
    assert atr(b, length=2, method="wilder") != atr(b, length=2, method="sma")


def test_realised_vol_and_gap() -> None:
    b = bars([("100", "101", "99", "100"), ("100", "103", "99", "102"), ("101", "102", "98", "99.96"),
              ("98", "100", "97", "99.96")])
    rets = [0.02, 99.96 / 102 - 1, 0.0]
    assert realised_vol(b, 3) == pytest.approx(__import__("statistics").stdev(rets) * math.sqrt(252))
    assert gap(b) == D("98") / D("99.96") - 1
    assert realised_vol(b, 10) is None


def test_features_come_from_closed_sessions_only() -> None:
    rows = [(str(100 + i), str(102 + i), str(99 + i), str(101 + i)) for i in range(80)]
    series = bars(rows)
    store = BarStore()
    store.add(series)
    clock = SimClock(CAL)
    view = MarketView(store, clock, vintage=LOADED)
    last = series[-1].session
    clock.advance(Event(CAL.open_utc(last), Phase.OPEN, last))
    at_open = volatility_features(view, "NYSE:LHX")
    assert at_open["session"] == series[-2].session  # today's bar is not visible at the open
    clock.advance(Event(CAL.close_utc(last), Phase.CLOSE, last))
    at_close = volatility_features(view, "NYSE:LHX")
    assert at_close["session"] == last and at_close["version"] == "vol.v1"
    assert at_close["atr14"] is not None and at_close["vol60"] is not None
    assert volatility_features(view, "NYSE:NONE")["atr14"] is None  # no history: None, never zero
