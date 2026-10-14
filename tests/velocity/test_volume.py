"""S08-P10: share volume from IBKR's stored volume: the SEC's price-tiered round lots, reset twice a year, and IBKR
counting a pull's whole history in the lot in force at the pull (Juno's S08-P10 review, round 2, G1)."""

from __future__ import annotations

import datetime as dt

import pandas as pd

from velocity.data.volume import evaluation_month, round_lot, shares


def test_the_round_lot_follows_the_price_tiers() -> None:
    assert [round_lot(p) for p in (5, 250, 250.01, 1_000, 1_000.01, 10_000, 10_000.01)] == [100, 100, 40, 40, 10, 10, 1]


def test_march_sets_may_to_october_and_september_sets_november_to_april() -> None:
    assert evaluation_month(dt.date(2025, 10, 31)) is None  # before the tiers: every lot is 100 shares
    assert evaluation_month(dt.date(2025, 11, 3)) == "2025-09"
    assert evaluation_month(dt.date(2026, 4, 30)) == "2025-09"
    assert evaluation_month(dt.date(2026, 5, 1)) == "2026-03"
    assert evaluation_month(dt.date(2026, 10, 13)) == "2026-03"
    assert evaluation_month(dt.date(2026, 11, 2)) == "2026-09"


def frame(security_id: str, closes: dict[str, float], pulled: dt.datetime) -> pd.DataFrame:
    """One bar on the 15th of each month given, all from one pull."""
    rows = [{"security_id": security_id, "session": pd.Timestamp(f"{m}-15"), "close": c, "volume": 10_000.0,
             "known_at": pulled} for m, c in closes.items()]
    return pd.DataFrame(rows)


PULL = dt.datetime(2026, 10, 13, 22, tzinfo=dt.timezone.utc)


def test_a_pull_is_counted_in_the_lot_in_force_when_it_was_pulled() -> None:
    """AZO (about $2,900 in March 2026), pulled in October 2026: its whole history is in 10-share lots, 2024 included."""
    azo = frame("NYSE:AZO", {"2024-06": 2_500.0, "2026-03": 2_900.0, "2026-10": 2_950.0}, PULL)
    assert list(shares(azo)) == [1_000.0] * 3
    old = frame("NYSE:AZO", {"2024-06": 2_500.0, "2025-09": 2_800.0}, dt.datetime(2025, 10, 1, tzinfo=dt.timezone.utc))
    assert list(shares(old)) == [10_000.0] * 2  # pulled before the tiers: 100-share lots, as stored


def test_a_stock_that_crossed_a_tier_after_march_keeps_march_s_lot() -> None:
    """Round 2, G4: $240 in March and $300 by October keeps 100-share lots until November; LLY above $1,000 now but
    $980 in March stays on 40-share lots."""
    climber = frame("NYSE:VLO", {"2026-03": 240.0, "2026-10": 300.0}, PULL)
    lly = frame("NYSE:LLY", {"2026-03": 980.0, "2026-10": 1_180.0}, PULL)
    assert list(shares(climber)) == [10_000.0] * 2
    assert list(shares(lly)) == [4_000.0] * 2


def test_without_the_evaluation_month_the_latest_month_before_it_is_used() -> None:
    late_listing = frame("NASDAQ:NEW", {"2026-06": 1_200.0, "2026-10": 1_300.0}, PULL)  # listed after March 2026
    assert list(shares(late_listing)) == [1_000.0] * 2  # the latest month before the pull: 10-share lots
