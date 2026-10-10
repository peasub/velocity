"""Tests for velocity_resources.money.quantize (V1 utils.q_down / q_up / to_str_q).

V1 had no direct tests; known answers below, plus V1-parity on non-negative inputs.
"""
from __future__ import annotations

import random
from decimal import ROUND_DOWN, Decimal as D

import pytest

from velocity_resources.money.quantize import as_decimal, q_down, q_up, to_str_q


def _v1_q_down(x, inc):
    """V1 utils.q_down verbatim."""
    if inc <= 0:
        return x
    return (x / inc).to_integral_value(rounding=ROUND_DOWN) * inc


def _v1_q_up(x, inc):
    q = _v1_q_down(x, inc)
    if inc > 0 and q < x:
        q = q + inc
    return q


@pytest.mark.parametrize("x, inc, down, up", [
    ("101.237", "0.01", "101.23", "101.24"),
    ("101.23", "0.01", "101.23", "101.23"),
    ("0.99995", "0.0001", "0.9999", "1.0000"),     # sub-dollar tick
    ("37", "5", "35", "40"),                       # round lots
    ("0", "0.01", "0", "0"),
])
def test_known_answers(x, inc, down, up):
    assert q_down(x, inc) == D(down)
    assert q_up(x, inc) == D(up)


def test_matches_v1_for_non_negative_inputs():
    rng = random.Random(1)
    for _ in range(500):
        x = D(str(round(rng.uniform(0, 5000), 6)))
        inc = rng.choice([D("0.01"), D("0.0001"), D("0.05"), D("1"), D("100")])
        assert q_down(x, inc) == _v1_q_down(x, inc)
        assert q_up(x, inc) == _v1_q_up(x, inc)


def test_negative_inputs_are_true_floor_and_ceiling():
    # Regression: V1 q_down(-1.5, 1) returned -1 (truncation toward zero), not the floor.
    assert _v1_q_down(D("-1.5"), D("1")) == D("-1")
    assert q_down("-1.5", "1") == D("-2")
    assert q_up("-1.5", "1") == D("-1")


@pytest.mark.parametrize("inc", ["0", "-0.01"])
def test_bad_increment_raises(inc):
    # Regression: V1 returned x unchanged for inc <= 0 (an unrounded order price).
    assert _v1_q_down(D("1.234"), D(inc)) == D("1.234")
    with pytest.raises(ValueError):
        q_down("1.234", inc)
    with pytest.raises(ValueError):
        q_up("1.234", inc)


def test_to_str_q_formats_cleanly():
    assert to_str_q("101.2399", "0.01") == "101.23"
    assert to_str_q("100", "0.01") == "100"
    assert to_str_q(D("1E+2"), "1") == "100"
    assert to_str_q("0.00001", "0.01") == "0"
    assert to_str_q("12.500", "0.001") == "12.5"


def test_money_inputs_must_be_decimal_like():
    with pytest.raises(TypeError):
        q_down(1.25, "0.01")  # floats are refused
    with pytest.raises(TypeError):
        as_decimal(True)
    for bad in ("NaN", "Infinity", "abc"):
        with pytest.raises(ValueError):
            q_down(bad, "0.01")
    assert q_down(7, 2) == D(6)
