"""The generic leakage test (S09-P06): for every registered feature group, changing the future changes nothing."""

from __future__ import annotations

import datetime as dt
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
CUT = len(DAYS) - 30  # the feature is computed at this session's close; the 29 after it are "the future"


def store(seed: int, future_seed: int) -> BarStore:
    rng, frng = random.Random(seed), random.Random(future_seed)
    price, rows = 100.0, []
    for i, d in enumerate(DAYS):
        r = rng if i <= CUT else frng  # only bars after the cut differ between the two stores
        price = max(5.0, price * (1 + r.gauss(0, 0.02)))
        o, c = round(price * (1 + r.gauss(0, 0.005)), 2), round(price, 2)
        rows.append(make_bar("NYSE:LHX", "LHX", d, str(o), str(round(max(o, c) * 1.01, 2)),
                             str(round(min(o, c) * 0.99, 2)), str(c), r.randint(10**5, 10**7), "t", LOADED))
    s = BarStore()
    s.add(rows)
    return s


@pytest.mark.parametrize("group", REGISTRY, ids=lambda g: g.name)
def test_changing_the_future_changes_no_feature(group) -> None:
    results = []
    for future in (1, 2):
        clock = SimClock(CAL)
        clock.advance(Event(CAL.close_utc(DAYS[CUT]), Phase.CLOSE, DAYS[CUT]))
        results.append(group.compute(MarketView(store(7, future), clock, vintage=LOADED), "NYSE:LHX"))
    assert results[0] == results[1]
    assert results[0]["session"] == DAYS[CUT] and results[0]["version"] == group.version


@pytest.mark.parametrize("group", REGISTRY, ids=lambda g: g.name)
def test_at_the_open_todays_bar_is_not_used(group) -> None:
    clock = SimClock(CAL)
    clock.advance(Event(CAL.open_utc(DAYS[CUT]), Phase.OPEN, DAYS[CUT]))
    a = group.compute(MarketView(store(7, 1), clock, vintage=LOADED), "NYSE:LHX")
    assert a["session"] == DAYS[CUT - 1]


def test_every_group_is_versioned_and_described() -> None:
    names = [g.name for g in REGISTRY]
    assert len(names) == len(set(names))
    assert all(g.version and g.inputs and g.known_at for g in REGISTRY)
