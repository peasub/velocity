"""Vectorised study panels (S08) agree with the engine's Decimal arithmetic and never look ahead."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import numpy as np
import pandas as pd
import pytest

from velocity.data.bars import make_bar
from velocity.engine.costs import Schedule
from velocity.studies.baselines import round_trip
from velocity.studies.panel import add_features, costs_round_trip, forward, split_series, week_ends

UTC = dt.timezone.utc


@pytest.mark.parametrize("entry, exit_, day", [
    ("100", "103", "2026-09-02"), ("12.34", "11.10", "2026-09-02"), ("1.40", "1.75", "2026-11-02"),
    ("376.07", "401.50", "2025-03-03"), ("5.01", "5.00", "2026-10-15"),
])
def test_vectorised_costs_match_the_engine(entry: str, exit_: str, day: str) -> None:
    session = dt.date.fromisoformat(day)
    a = make_bar("X:A", "A", session - dt.timedelta(days=7), entry, entry, entry, entry, 10**6, "t", dt.datetime(2026, 10, 12, tzinfo=UTC))
    b = make_bar("X:A", "A", session, exit_, exit_, exit_, exit_, 10**6, "t", dt.datetime(2026, 10, 12, tzinfo=UTC))
    # The panel keeps the studies' pre-registered flat 10 bps (VH_COMMON, VH05_PREREG): it matches the engine with
    # the S12-P03 half-tick floor off. With the floor on, they differ only under $5.00 (the $1.40 case; docs/PARITY.md).
    flat_bps = Schedule(min_slippage_ticks=D("0"))
    gross_d, net_d = round_trip(a, b, flat_bps)
    gross_v, net_v = costs_round_trip(np.array([float(entry)]), np.array([float(exit_)]), pd.Series([pd.Timestamp(day)]))
    assert gross_v[0] == pytest.approx(gross_d, abs=1e-12)
    assert net_v[0] == pytest.approx(net_d, abs=2e-6)  # cent rounding may differ by one cent at most
    floored = round_trip(a, b, Schedule())[1]
    assert (floored == net_d) is (min(D(entry), D(exit_)) >= 5)


def frame(closes: list[float], volume: float = 1_000_000.0) -> pd.DataFrame:
    days = pd.bdate_range("2026-01-05", periods=len(closes))
    return pd.DataFrame({"security_id": "X:A", "session": days, "open": closes, "high": [c + 1 for c in closes],
                         "low": [c - 1 for c in closes], "close": closes, "volume": volume})


def test_features_use_only_the_past() -> None:
    closes = [float(10 + i) for i in range(260)]
    f = add_features(frame(closes))
    assert np.isnan(f["sma200"].iloc[198]) and f["sma200"].iloc[199] == pytest.approx(np.mean(closes[:200]))
    changed = closes[:]
    changed[-1] = 999.0  # a change on the last day must not move any earlier feature
    g = add_features(frame(changed))
    cols = ["sma50", "sma200", "adv20", "atr14", "vol20", "mom_12_1", "ret60", "eligible"]
    pd.testing.assert_frame_equal(f[cols].iloc[:-1], g[cols].iloc[:-1])


def test_forward_trades_start_at_the_next_open() -> None:
    df = frame([10.0, 11.0, 12.0, 13.0, 14.0])
    out = forward(df, horizon=2)
    assert out["entry_open"].iloc[0] == 11.0 and out["exit_open"].iloc[0] == 13.0
    assert out["gross"].iloc[0] == pytest.approx(13 / 11 - 1)
    assert out["net"].iloc[3:].isna().all()  # too close to the end to finish: never filled in


def test_week_ends_mark_the_last_session_of_each_week() -> None:
    days = pd.Series(pd.to_datetime(["2026-10-05", "2026-10-06", "2026-10-09", "2026-10-12", "2026-10-14"]))
    assert week_ends(days).tolist() == [False, False, True, False, True]


def test_the_floor_admits_exactly_five_dollars() -> None:
    """S08-P08 review, F7: a close of exactly $5 with $5M a day passes; a cent less does not."""
    at_five = add_features(frame([5.0] * 30, volume=1_000_000))
    below = add_features(frame([4.99] * 30, volume=1_100_000))
    assert at_five["eligible"].iloc[-1] and not below["eligible"].iloc[-1]


def test_a_long_break_starts_a_new_series() -> None:
    """S08-P08 review, F4: no feature or trade spans a break of more than a month (TEVA: none from 2012 to 2026)."""
    df = frame([10.0] * 40)
    df.loc[df.index[20:], "session"] = df["session"].iloc[20:] + pd.Timedelta(days=400)
    parts = split_series(df)
    assert sorted(parts["security_id"].unique()) == ["X:A", "X:A#2"]
    assert parts.groupby("security_id").size().tolist() == [20, 20]



def test_an_entry_above_the_notional_buys_one_share_and_stays() -> None:
    """A split-adjusted $12,000 entry (a later reverse split) is priced as one share, not dropped."""
    gross, net = costs_round_trip(np.array([12_000.0]), np.array([10_800.0]), pd.Series([pd.Timestamp("2015-03-02")]))
    assert gross[0] == pytest.approx(-0.10) and -0.11 < net[0] < -0.10
