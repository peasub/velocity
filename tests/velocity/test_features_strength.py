"""Relative strength (S09-P03): sector mapping and the stock-minus-benchmark arithmetic."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.view import MarketView
from velocity.features.strength import sector_etf, strength_features

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
LOADED = dt.datetime(2026, 10, 12, tzinfo=UTC)
DAYS = CAL.sessions(dt.date(2026, 1, 2), dt.date(2026, 10, 9))


def test_sector_mapping() -> None:
    assert sector_etf("Industrial", "Aerospace/Defense") == "ARCA:XLI"
    assert sector_etf("Consumer, Non-cyclical", "Biotechnology") == "ARCA:XLV"
    assert sector_etf("Consumer, Non-cyclical", "Food") == "ARCA:XLP"
    assert sector_etf("Financial", "REITS") == "ARCA:XLRE"
    assert sector_etf("Diversified", "Holding Companies-Divers") is None
    assert sector_etf("Consumer, Non-cyclical", "Commercial Services") == "ARCA:XLI"  # e.g. Quanta Services


def test_strength_is_the_return_gap_over_the_same_sessions() -> None:
    store = BarStore()
    for sid, growth in (("NYSE:LHX", D("1.002")), ("ARCA:SPY", D("1.001")), ("ARCA:XLI", D("1.000"))):
        price, rows = D("100"), []
        for d in DAYS:
            price = (price * growth).quantize(D("0.000001"))
            rows.append(make_bar(sid, sid.split(":")[1], d, str(price), str(price), str(price), str(price), 10**6, "t", LOADED))
        store.add(rows)
    clock = SimClock(CAL)
    clock.advance(Event(CAL.close_utc(DAYS[-1]), Phase.CLOSE, DAYS[-1]))
    f = strength_features(MarketView(store, clock, vintage=LOADED), "NYSE:LHX", sector="ARCA:XLI")
    stock21 = D("1.002") ** 21 - 1
    assert abs(f["rs_market_21"] - (stock21 - (D("1.001") ** 21 - 1))) < D("0.00001")
    assert abs(f["rs_sector_21"] - stock21) < D("0.00001")
    assert f["session"] == DAYS[-1] and f["version"] == "strength.v1"
    missing = strength_features(MarketView(store, clock, vintage=LOADED), "NYSE:NONE", sector="ARCA:XLI")
    assert missing["rs_market_21"] is None
