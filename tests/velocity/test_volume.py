"""S08-P10: share volume from IBKR's stored volume, with the SEC's price-tiered round lots from November 2025."""

from __future__ import annotations

import pandas as pd

from velocity.data.volume import round_lot, shares


def test_the_round_lot_follows_the_price_tiers() -> None:
    assert [round_lot(p) for p in (5, 250, 250.01, 1_000, 1_000.01, 10_000, 10_000.01)] == [100, 100, 40, 40, 10, 10, 1]


def test_sessions_from_november_2025_take_the_tier_of_the_prior_month() -> None:
    """A $2,900 stock (AZO): 10-share lots from 2025-11-03, so the stored lots x 100 shrink tenfold; October stays."""
    days = list(pd.bdate_range("2025-10-27", "2025-11-07"))
    df = pd.DataFrame({"security_id": "NYSE:AZO", "session": days, "close": 2_900.0, "volume": 10_000.0})
    df = pd.concat([df, df.assign(security_id="NYSE:LHX", close=238.0)])
    out = shares(df)
    azo = out[df["security_id"] == "NYSE:AZO"].to_numpy()
    lhx = out[df["security_id"] == "NYSE:LHX"].to_numpy()
    assert list(azo[:5]) == [10_000.0] * 5 and list(azo[5:]) == [1_000.0] * 5  # Oct as stored, Nov at 10/100
    assert list(lhx) == [10_000.0] * 10  # under $250: 100-share lots throughout
