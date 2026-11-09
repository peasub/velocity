"""The generic leakage test (S09-P06): for every registered feature group, changing the future changes nothing."""

from __future__ import annotations

import datetime as dt
import functools
import random

import pytest

from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.view import MarketView
from velocity.features.registry import REGISTRY

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
LOADED = dt.datetime(2026, 10, 12, tzinfo=UTC)
DAYS = CAL.sessions(dt.date(2025, 1, 2), dt.date(2026, 10, 9))
INDEX = {d: i for i, d in enumerate(DAYS)}
CUT = len(DAYS) - 30  # the feature is computed at this session's close; the 29 after it are "the future"


OWN = "NYSE:LHX"
# The market inputs the groups read (the vacuous-test fix, Juno S09-P04 P2-1): SPY, the VIX series, LHX's sector ETF
# and a 30-name breadth universe, so a leak in any of those paths changes a value this test compares.
MARKET_IDS = ("ARCA:SPY", "CBOE:VIX", "ARCA:XLI")
BREADTH = tuple(f"NYSE:B{i}" for i in range(30))
# per group, values that must be present (not None) so the comparison cannot pass on empty input
MUST_HAVE = {"strength": ("rs_market_21", "rs_sector_21"),
             "regime": ("spy_above_sma200", "spy_sma50_slope20", "vix", "vix_change5", "breadth_above_sma200")}


@functools.lru_cache(maxsize=None)  # read-only in every test; building 34 series is the slow part
def store(seed: int, future_seed: int) -> BarStore:
    price0, rows = 100.0, []
    for sid in (OWN, *MARKET_IDS, *BREADTH):
        days = DAYS if sid in (OWN, *MARKET_IDS) else DAYS[-260:]  # breadth names need 200 bars only
        rng, frng = random.Random(f"{seed}:{sid}"), random.Random(f"{future_seed}:{sid}")
        price, ticker = price0, sid.split(":")[1]
        for d in days:
            i = INDEX[d]
            r = rng if i <= CUT else frng  # only bars after the cut differ between the two stores
            price = max(5.0, price * (1 + r.gauss(0, 0.02)))
            o, c = round(price * (1 + r.gauss(0, 0.005)), 2), round(price, 2)
            rows.append(make_bar(sid, ticker, d, str(o), str(round(max(o, c) * 1.01, 2)),
                                 str(round(min(o, c) * 0.99, 2)), str(c), r.randint(10**5, 10**7), "t", LOADED))
    s = BarStore()
    s.add(rows)
    return s


def compute(group, view: MarketView) -> dict[str, object]:
    return group.compute(view, OWN, BREADTH) if group.takes_universe else group.compute(view, OWN)


@pytest.mark.parametrize("group", REGISTRY, ids=lambda g: g.name)
def test_changing_the_future_changes_no_feature(group) -> None:
    results = []
    for future in (1, 2):
        clock = SimClock(CAL)
        clock.advance(Event(CAL.close_utc(DAYS[CUT]), Phase.CLOSE, DAYS[CUT]))
        results.append(compute(group, MarketView(store(7, future), clock, vintage=LOADED)))
    assert results[0] == results[1]
    assert results[0]["session"] == DAYS[CUT] and results[0]["version"] == group.version
    present = [k for k in MUST_HAVE.get(group.name, ()) if results[0].get(k) is not None]
    assert present == list(MUST_HAVE.get(group.name, ())), "an input is missing: the comparison would be vacuous"
    assert any(v is not None for k, v in results[0].items() if k not in ("version", "session", "sector_etf", "breadth_names"))


@pytest.mark.parametrize("group", REGISTRY, ids=lambda g: g.name)
def test_at_the_open_todays_bar_is_not_used(group) -> None:
    clock = SimClock(CAL)
    clock.advance(Event(CAL.open_utc(DAYS[CUT]), Phase.OPEN, DAYS[CUT]))
    a = compute(group, MarketView(store(7, 1), clock, vintage=LOADED))
    assert a["session"] == DAYS[CUT - 1]


def test_every_group_is_versioned_and_described() -> None:
    names = [g.name for g in REGISTRY]
    assert len(names) == len(set(names))
    assert all(g.version and g.inputs and g.known_at for g in REGISTRY)
