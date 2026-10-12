"""Fill rules on daily bars (S07-P02): known answers worked out by hand."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from velocity.data.bars import make_bar
from velocity.engine.fills import Kind, Side, SimOrder, TimeInForce, match, match_bracket, trail_after_close

UTC = dt.timezone.utc
DAY = dt.date(2026, 10, 9)


def bar(o: str, h: str, low: str, c: str, volume: int = 1_000_000):
    return make_bar("NYSE:LHX", "LHX", DAY, o, h, low, c, volume, "test", dt.datetime(2026, 10, 9, 21, tzinfo=UTC))


def order(side: Side, kind: Kind, qty: int = 100, **kw) -> SimOrder:
    return SimOrder("o1", "NYSE:LHX", side, kind, qty, **kw)


def test_market_on_open_fills_at_the_open() -> None:
    fill, left = match(order(Side.BUY, Kind.MARKET_ON_OPEN), bar("300.00", "305", "298", "303"))
    assert (fill.price, fill.quantity, fill.reason, left) == (D("300.00"), 100, "open", None)


@pytest.mark.parametrize("o, h, low, expect", [
    ("101", "102", "99.50", (D("100"), "limit")),   # trades through 100: fills at the limit
    ("99", "101", "98", (D("99"), "gap")),           # opens below the limit: fills at the better open
    ("101", "102", "100", None),                     # only touches 100: no fill (no queue priority assumed)
    ("101", "103", "100.50", None),                  # never reaches 100
])
def test_buy_limit(o: str, h: str, low: str, expect) -> None:
    fill, _ = match(order(Side.BUY, Kind.LIMIT, limit=D("100")), bar(o, h, low, "101"))
    assert (None if fill is None else (fill.price, fill.reason)) == expect


def test_touch_fills_only_when_asked() -> None:
    fill, _ = match(order(Side.BUY, Kind.LIMIT, limit=D("100")), bar("101", "102", "100", "101"), fill_on_touch=True)
    assert fill.price == D("100")


def test_sell_limit_mirrors_buy_limit() -> None:
    assert match(order(Side.SELL, Kind.LIMIT, limit=D("110")), bar("105", "110.50", "104", "109"))[0].price == D("110")
    assert match(order(Side.SELL, Kind.LIMIT, limit=D("110")), bar("112", "113", "111", "112"))[0].price == D("112")


def test_a_stop_cannot_cap_a_gap() -> None:
    gap, _ = match(order(Side.SELL, Kind.STOP, stop=D("95")), bar("90", "92", "88", "91"))
    assert (gap.price, gap.reason) == (D("90"), "gap")  # the open, 5 below the stop
    hit, _ = match(order(Side.SELL, Kind.STOP, stop=D("95")), bar("98", "99", "94", "96"))
    assert (hit.price, hit.reason) == (D("95"), "stop")
    assert match(order(Side.SELL, Kind.STOP, stop=D("95")), bar("98", "99", "95.01", "96"))[0] is None


def test_the_trailing_stop_ratchets_at_the_close_and_applies_the_next_day() -> None:
    trail = order(Side.SELL, Kind.TRAILING_STOP, trail=D("5"), high_water=D("100"))
    assert trail.stop_level == D("95")
    # Day 1 rallies to 110 intrabar: the stop stays at 95 that day, then the 108 close lifts it to 103.
    fill, trail = match(trail, bar("101", "110", "96", "108"))
    assert fill is None
    trail = trail_after_close(trail, bar("101", "110", "96", "108"))
    assert trail.stop_level == D("103")
    trail = trail_after_close(trail, bar("104", "106", "103.5", "104"))  # a lower close never lowers it
    assert trail.stop_level == D("103")
    fill, left = match(trail, bar("104", "105", "102", "102.5"))
    assert (fill.price, fill.reason, left) == (D("103"), "stop", None)


def test_when_one_bar_hits_stop_and_target_the_stop_fills_first() -> None:
    stop = order(Side.SELL, Kind.STOP, stop=D("95"))
    target = order(Side.SELL, Kind.LIMIT, limit=D("110"))
    fill, which = match_bracket(stop, target, bar("100", "111", "94", "105"))
    assert (which, fill.price) == ("stop", D("95"))
    fill, which = match_bracket(stop, target, bar("100", "111", "96", "105"))
    assert (which, fill.price) == ("target", D("110"))


def test_partial_fills_respect_volume_and_time_in_force() -> None:
    thin = bar("10", "10.5", "9.5", "10", volume=2_000)  # 10% of 2,000 = 200 shares a day
    gtc = order(Side.BUY, Kind.LIMIT, qty=500, limit=D("10.20"))
    fill, left = match(gtc, thin)
    assert fill.quantity == 200 and left.quantity == 300
    day = order(Side.BUY, Kind.LIMIT, qty=500, limit=D("10.20"), tif=TimeInForce.DAY)
    fill, left = match(day, thin)
    assert fill.quantity == 200 and left is None
    fill, left = match(order(Side.BUY, Kind.MARKET_ON_OPEN, qty=500), thin)
    assert fill.quantity == 200 and left is None


def test_unfilled_orders_expire_or_keep_working() -> None:
    far = bar("101", "103", "100.5", "102")
    assert match(order(Side.BUY, Kind.LIMIT, limit=D("100")), far)[1] is not None  # GTC keeps working
    assert match(order(Side.BUY, Kind.LIMIT, limit=D("100"), tif=TimeInForce.DAY), far)[1] is None


def test_bad_orders_are_refused() -> None:
    with pytest.raises(ValueError):
        order(Side.BUY, Kind.LIMIT)
    with pytest.raises(ValueError):
        order(Side.BUY, Kind.TRAILING_STOP, trail=D("5"), high_water=D("100"))
    with pytest.raises(ValueError):
        order(Side.BUY, Kind.MARKET_ON_OPEN, qty=0)
