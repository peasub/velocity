import datetime as dt
from decimal import Decimal

import pytest

from velocity.data.bars import make_bar, to_decimal
from velocity.data.quality import check_bars, mark

D = dt.date
UTC = dt.timezone.utc
AFTER = dt.datetime(2026, 10, 10, tzinfo=UTC)


def bar(day: dt.date, o="10", h="11", l="9", c="10.5", volume=1000, known_at=AFTER, sid="NYSE:LHX"):
    return make_bar(sid, sid.split(":")[1], day, o, h, l, c, volume, "test", known_at)


class FakeCalendar:
    def __init__(self, days: list[dt.date]) -> None:
        self.days = days

    def sessions(self, start: dt.date, end: dt.date) -> list[dt.date]:
        return [d for d in self.days if start <= d <= end]

    def close_utc(self, session: dt.date) -> dt.datetime:
        return dt.datetime.combine(session, dt.time(20, 0), tzinfo=UTC)


def test_money_is_decimal_and_floats_are_refused() -> None:
    assert to_decimal("236.60") == Decimal("236.60")
    with pytest.raises(TypeError):
        to_decimal(236.6)
    with pytest.raises(ValueError):
        to_decimal("NaN")
    with pytest.raises(ValueError):
        make_bar("NYSE:LHX", "LHX", D(2026, 10, 9), "1", "1", "1", "1", 1, "test", dt.datetime(2026, 10, 9))  # naive time


def test_clean_bars_pass_every_gate() -> None:
    days = [D(2026, 10, 7), D(2026, 10, 8), D(2026, 10, 9)]
    assert check_bars([bar(d) for d in days], FakeCalendar(days), expected_last=D(2026, 10, 9)) == []


def test_each_gate_fires() -> None:
    days = [D(2026, 10, 6), D(2026, 10, 7), D(2026, 10, 8), D(2026, 10, 9)]
    bars = [bar(D(2026, 10, 6), h="9", l="11"),                      # high below low
            bar(D(2026, 10, 7), c="0"),                               # zero price
            bar(D(2026, 10, 7), volume=-5),                           # duplicate session, negative volume
            bar(D(2026, 10, 8), known_at=dt.datetime(2026, 10, 8, 15, tzinfo=UTC))]  # known before the close
    gates = {(i.gate, i.session) for i in check_bars(bars, FakeCalendar(days), expected_last=D(2026, 10, 9))}
    assert ("IMPOSSIBLE", D(2026, 10, 6)) in gates and ("IMPOSSIBLE", D(2026, 10, 7)) in gates
    assert ("NEGATIVE_VOLUME", D(2026, 10, 7)) in gates and ("DUPLICATE", D(2026, 10, 7)) in gates
    assert ("LOOK_AHEAD", D(2026, 10, 8)) in gates
    assert ("MISSING", D(2026, 10, 9)) not in gates  # the 9th is after the newest bar: that is STALE, not MISSING
    assert ("STALE", D(2026, 10, 8)) in gates


def test_a_gap_inside_the_range_is_missing_and_marking_keeps_the_data() -> None:
    days = [D(2026, 10, 7), D(2026, 10, 8), D(2026, 10, 9)]
    bars = [bar(D(2026, 10, 7)), bar(D(2026, 10, 9), h="9", l="11")]
    issues = check_bars(bars, FakeCalendar(days))
    assert [(i.gate, i.session) for i in issues if i.gate == "MISSING"] == [("MISSING", D(2026, 10, 8))]
    marked = mark(bars, issues)
    assert [b.quality for b in marked] == ["OK", "SUSPECT"] and marked[1].high == Decimal("9")


def test_a_price_too_large_to_store_is_flagged_and_left_out() -> None:
    """S08-P08, 2026-10-12: IBKR's split-adjusted history of a serial reverse-splitter reached $62 trillion, which
    DECIMAL(18,6) cannot hold, and one such bar stopped the whole broad-universe load."""
    from velocity.data.quality import storable
    huge = bar(D(2026, 10, 8), "62000000000000", "62000000000000", "62000000000000", "62000000000000")
    fine = bar(D(2026, 10, 9))
    issues = check_bars([huge, fine])
    assert [(i.gate, i.session) for i in issues] == [("OUT_OF_RANGE", D(2026, 10, 8))]
    assert storable(mark([huge, fine], issues), issues) == [fine]
    edge = bar(D(2026, 10, 9), "999999999999.999999", "999999999999.999999", "999999999999.999999", "999999999999.999999")
    assert check_bars([edge]) == []  # the largest storable price passes
