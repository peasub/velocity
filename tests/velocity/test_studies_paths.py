"""Trade paths for VH-02/VH-03 follow the engine's fill rules (fills.py): checked by hand."""

from __future__ import annotations

import numpy as np
import pytest

from velocity.studies.paths import bracket, hold, limit_entry, trailing


def arr(*xs: float) -> np.ndarray:
    return np.array(xs, dtype=float)


#            i=0    e=1    2      3      4      5      6
O = arr(100, 100, 104, 108, 106, 100, 99)
H = arr(101, 103, 109, 110, 107, 101, 100)
L = arr(99, 99, 103, 105, 101, 97, 98)
C = arr(100, 102, 108, 107, 102, 98, 99)
ATR = arr(2, 2, 2, 2, 2, 2, 2)


def test_hold_exits_at_the_open_h_sessions_after_entry() -> None:
    assert hold(O, 0, 3) == (4, 106.0)
    assert hold(O, 0, 6) is None


def test_the_trailing_stop_ratchets_on_closes_and_fills_at_its_level() -> None:
    # Entry close 102, trail 2 x 2 = 4: level 98. Day 2 close 108 -> level 104; day 3 close 107 keeps 104.
    # Day 4: open 106 > 104, low 101 <= 104 -> stop at 104.
    assert trailing(O, H, L, C, ATR, 0, mult=2, limit=5) == (4, 104.0)


def test_a_gap_through_the_trailing_stop_fills_at_the_open() -> None:
    o = arr(100, 100, 90, 90)
    assert trailing(o, arr(100, 101, 91, 91), arr(100, 99, 89, 89), arr(100, 100, 90, 90), arr(1, 1, 1, 1), 0,
                    mult=2, limit=2) == (2, 90.0)


def test_the_time_limit_exits_at_the_open() -> None:
    flat = arr(100, 100, 100, 100, 100)
    assert trailing(flat, flat + 1, flat - 1, flat, arr(5, 5, 5, 5, 5), 0, mult=3, limit=3) == (4, 100.0)


def test_bracket_target_stop_and_stop_first() -> None:
    # Entry 100 at index 1: target 110, stop 95.
    o, h, low = arr(100, 100, 101, 102), arr(100, 101, 111, 103), arr(100, 99, 100, 101)
    assert bracket(o, h, low, 0, 0.10, 0.05, limit=2) == (2, pytest.approx(110.0))
    both = (arr(100, 100, 101, 102), arr(100, 101, 111, 103), arr(100, 99, 94, 101))
    assert bracket(*both, 0, 0.10, 0.05, limit=2) == (2, pytest.approx(95.0))  # one bar hits both: the stop first
    touch = (arr(100, 100, 101, 102), arr(100, 101, 110, 103), arr(100, 99, 100, 101))
    assert bracket(*touch, 0, 0.10, 0.05, limit=2) == (3, 102.0)  # a touch of 110 is not a fill: time exit


def test_limit_entry_needs_a_trade_through_or_a_gap() -> None:
    o, low = arr(100, 101, 99.5, 100), arr(99, 100.5, 99.0, 98)
    assert limit_entry(o, low, 0, level=100.0, days=3) == (2, 99.5)   # opens below: fills at the open
    assert limit_entry(arr(100, 101, 101, 101), arr(100, 100.5, 99.9, 100), 0, level=100.0, days=3) == (2, 100.0)
    assert limit_entry(arr(100, 101, 101), arr(100, 100, 100), 0, level=100.0, days=2) is None  # touches only
