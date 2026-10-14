"""Share volume from IBKR's stored volume (S08-P10; DATA_CONTRACTS §1; docs/research/VOLUME_UNITS_2026-10-14.md).

The store holds IBKR's daily round-lot count times 100, the size every round lot had before November 2025. Since the
first business day of November 2025 the SEC sets a stock's round lot by its average close in the prior month (Reg NMS
Rule 600(b)(93)): 100 shares up to $250, 40 up to $1,000, 10 up to $10,000 and 1 above. ``shares`` rescales a session
from that date by its tier.

Two limits stay (state them beside any result that uses volume):
- IBKR's count leaves out odd lots, so it runs below the consolidated tape (about 1.1 to 2.7 times below for stocks
  under $250 on a 48-stock sample);
- the tier reads split-adjusted closes, which equal the traded price only when no split came later.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

TIER_START = dt.date(2025, 11, 3)  # the first business day of November 2025: price-tiered round lots begin
STORED_LOT = 100  # the lot behind the stored number (ibkr_history.VOLUME_LOT)
TIERS = ((250.0, 100), (1_000.0, 40), (10_000.0, 10))  # (highest average close, round lot); above: 1 share


def round_lot(average_close: float) -> int:
    """The round lot for a stock whose prior-month average close is ``average_close``."""
    for top, lot in TIERS:
        if average_close <= top:
            return lot
    return 1


def shares(df: pd.DataFrame) -> pd.Series:
    """Estimated shares traded per row of a long frame (security_id, session, close, volume as stored). Before
    ``TIER_START`` the stored number stands; from then each session is rescaled by the round lot of its month, set by
    the stock's average close in the calendar month before (the first month falls back to the same month)."""
    session = pd.to_datetime(df["session"])
    month = session.dt.to_period("M")
    avg = df.groupby([df["security_id"], month])["close"].mean()
    prior = avg.groupby(level=0).shift(1).fillna(avg)  # the month before; the first month uses its own average
    lot = prior.map(round_lot)
    key = pd.MultiIndex.from_arrays([df["security_id"], month])
    factor = np.where(session.dt.date >= TIER_START, lot.reindex(key).to_numpy() / STORED_LOT, 1.0)
    return df["volume"] * factor
