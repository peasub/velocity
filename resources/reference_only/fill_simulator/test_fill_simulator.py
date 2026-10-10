#!/usr/bin/env python3
"""Focused C5 fill-probability checks.

Run directly:
    python3 tests/test_fill_simulator.py
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fill_simulator import FillProbabilityEstimator, estimate_trade_rate_from_candles


def test_at_inside_fill_probability_is_bounded_and_tokenized() -> None:
    fp, token = FillProbabilityEstimator.estimate_fill_prob(
        our_price=Decimal("2350.00"),
        our_qty=Decimal("0.10"),
        bid=Decimal("2350.00"),
        ask=Decimal("2350.01"),
        book_depth_at_price=Decimal("5.0"),
        avg_trade_rate=Decimal("1.25"),
        horizon_seconds=60,
        side="buy",
    )
    assert Decimal("0") <= fp <= Decimal("1")
    assert fp > Decimal("0.70")
    assert token.startswith("at_inside")
    assert "fp=" in token


def test_behind_inside_probability_is_lower_than_at_inside() -> None:
    at_inside, _ = FillProbabilityEstimator.estimate_fill_prob(
        our_price=Decimal("2350.00"),
        our_qty=Decimal("0.10"),
        bid=Decimal("2350.00"),
        ask=Decimal("2350.01"),
        spread=Decimal("0.01"),
        book_depth_at_price=Decimal("5.0"),
        avg_trade_rate=Decimal("1.25"),
        horizon_seconds=60,
        side="buy",
    )
    behind, token = FillProbabilityEstimator.estimate_fill_prob(
        our_price=Decimal("2349.95"),
        our_qty=Decimal("0.10"),
        bid=Decimal("2350.00"),
        ask=Decimal("2350.01"),
        spread=Decimal("0.01"),
        book_depth_at_price=Decimal("5.0"),
        avg_trade_rate=Decimal("1.25"),
        horizon_seconds=60,
        side="buy",
    )
    assert Decimal("0") <= behind <= Decimal("1")
    assert behind < at_inside
    assert token.startswith("behind")


def test_unknown_inputs_never_raise_and_return_zero() -> None:
    fp, token = FillProbabilityEstimator.estimate_fill_prob(
        our_price=None,
        our_qty=Decimal("0.10"),
        bid=Decimal("2350.00"),
        ask=Decimal("2350.01"),
        avg_trade_rate=Decimal("1.25"),
    )
    assert fp == Decimal("0")
    assert token == "bad_inputs"


def test_cross_spread_advisory_is_bounded_by_cost_and_urgency() -> None:
    cross, token = FillProbabilityEstimator.should_cross_spread(
        Decimal("0.05"),
        Decimal("2.0"),
        urgency=0,
    )
    assert cross is True
    assert token.startswith("low_fp")

    cross, token = FillProbabilityEstimator.should_cross_spread(
        Decimal("0.05"),
        Decimal("12.0"),
        urgency=0,
    )
    assert cross is False
    assert token.startswith("stay_maker")

    cross, token = FillProbabilityEstimator.should_cross_spread(
        Decimal("0.95"),
        Decimal("30.0"),
        urgency=3,
    )
    assert cross is True
    assert token.startswith("urgency_high")


def test_trade_rate_from_candles_uses_recent_window() -> None:
    lam = estimate_trade_rate_from_candles(
        [Decimal("60"), Decimal("120"), Decimal("180")],
        [Decimal("2350"), Decimal("2351"), Decimal("2352")],
        window_bars=2,
    )
    assert lam == Decimal("2.5000")


def main() -> int:
    tests = [
        test_at_inside_fill_probability_is_bounded_and_tokenized,
        test_behind_inside_probability_is_lower_than_at_inside,
        test_unknown_inputs_never_raise_and_return_zero,
        test_cross_spread_advisory_is_bounded_by_cost_and_urgency,
        test_trade_rate_from_candles_uses_recent_window,
    ]
    failed = 0
    for test in tests:
        try:
            test()
            print("PASS", test.__name__)
        except Exception as ex:
            failed += 1
            print("FAIL", test.__name__, type(ex).__name__, ex)
    if failed:
        print(f"{failed}/{len(tests)} tests failed")
        return 1
    print(f"{len(tests)}/{len(tests)} tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
