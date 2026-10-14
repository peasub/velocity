"""S08-P10: share volume from IBKR's stored volume: the SEC's price-tiered round lots, reset on the first business day
of May and November, and IBKR counting a pull's whole history in the lot in force at the pull (Juno's S08-P10
review, rounds 2 and 3)."""

from __future__ import annotations

import datetime as dt

import pandas as pd

from velocity.data.volume import evaluation_month, lot_factor, round_lot, shares


def test_the_round_lot_follows_the_price_tiers() -> None:
    assert [round_lot(p) for p in (5, 250, 250.01, 1_000, 1_000.01, 10_000, 10_000.01)] == [100, 100, 40, 40, 10, 10, 1]


def test_march_sets_may_to_october_and_september_sets_november_to_april() -> None:
    assert evaluation_month(dt.date(2025, 10, 31)) is None  # before the tiers: every lot is 100 shares
    assert evaluation_month(dt.date(2025, 11, 3)) == "2025-09"
    assert evaluation_month(dt.date(2026, 4, 30)) == "2025-09"
    assert evaluation_month(dt.date(2026, 5, 1)) == "2026-03"
    assert evaluation_month(dt.date(2026, 10, 13)) == "2026-03"
    assert evaluation_month(dt.date(2026, 11, 1)) == "2026-03"  # a Sunday: the new lots start Monday (round 3, H2)
    assert evaluation_month(dt.date(2026, 11, 2)) == "2026-09"


def test_one_lot_per_pull_from_the_whole_history() -> None:
    """AZO, pulled in October 2026, at about $2,900 in March: 10-share lots for every session of that pull. A stock
    that crossed a tier after March keeps March's lot; one listed after March uses its latest month before the pull."""
    azo = {"2024-06": 2_500.0, "2026-03": 2_900.0, "2026-10": 2_950.0}
    assert lot_factor(azo, dt.date(2026, 10, 13)) == 0.1
    assert lot_factor(azo, dt.date(2025, 10, 1)) == 1.0  # pulled before the tiers
    assert lot_factor({"2026-03": 980.0, "2026-10": 1_180.0}, dt.date(2026, 10, 13)) == 0.4  # LLY: March's $980
    assert lot_factor({"2026-03": 240.0, "2026-10": 300.0}, dt.date(2026, 10, 13)) == 1.0  # $240 in March: 100
    assert lot_factor({"2026-06": 1_200.0, "2026-10": 1_300.0}, dt.date(2026, 10, 13)) == 0.1  # listed in June
    assert lot_factor({}, dt.date(2026, 10, 13)) == 1.0


def test_shares_apply_the_factor_the_panel_attached() -> None:
    df = pd.DataFrame({"volume": [10_000.0, 10_000.0], "lot_factor": [0.1, 1.0]})
    assert list(shares(df)) == [1_000.0, 10_000.0]
