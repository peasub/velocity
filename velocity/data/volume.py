"""Share volume from IBKR's stored volume (S08-P10; DATA_CONTRACTS §1; docs/research/VOLUME_UNITS_2026-10-14.md).

The store holds IBKR's daily round-lot count times 100, the size every round lot had before November 2025. Since the
first business day of November 2025 the SEC sets a stock's round lot by price (Reg NMS Rule 600(b)(93)): 100 shares up
to $250, 40 up to $1,000, 10 up to $10,000 and 1 above. The lot is reset twice a year: March's average close sets it
for May to October, and September's for November to April (Juno's S08-P10 review, round 2, G1; INFERRED from the rule
and from DUOL's steps on 2025-11-03 and 2026-05-01).

IBKR appears to count a stock's whole history in the lot in force when the bars are pulled (INFERRED; with that one
lot per stock, the 48-stock sample of 2026-09-14 to 2026-10-12 fell between 1.0 and 2.7 times below the consolidated
tape). So ``shares`` rescales every row by the lot in force at its own pull time (``known_at``), and a later pull with
another lot is rescaled by its own.

Limits to state beside any result that uses volume:
- IBKR's count leaves out odd lots, so it runs below the consolidated tape;
- the lot is taken from split-adjusted closes, which equal the traded price only when no split came later;
- the sample covers one month (2026-09-14 to 2026-10-12).
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

TIER_START = dt.date(2025, 11, 3)  # the first business day of November 2025: price-tiered round lots begin
STORED_LOT = 100  # the lot behind the stored number (ibkr_history.VOLUME_LOT)
TIERS = ((250.0, 100), (1_000.0, 40), (10_000.0, 10))  # (highest average close, round lot); above: 1 share


def round_lot(average_close: float) -> int:
    """The round lot for a stock whose evaluation-month average close is ``average_close``."""
    for top, lot in TIERS:
        if average_close <= top:
            return lot
    return 1


def evaluation_month(day: dt.date) -> str | None:
    """The month whose average close sets the round lot in force on ``day`` (``YYYY-MM``), or None before the tiers:
    March for May to October, September for November to April."""
    if day < TIER_START:
        return None
    if 5 <= day.month <= 10:
        return f"{day.year}-03"
    return f"{day.year if day.month >= 11 else day.year - 1}-09"


def shares(df: pd.DataFrame) -> pd.Series:
    """Estimated shares traded per row of a long frame with security_id, session, close, volume (as stored) and
    known_at (UTC, when the row was pulled). Each row is rescaled by the round lot in force at its pull; the lot comes
    from the stock's average close in the evaluation month, or, when the frame lacks that month, in the latest month
    it has before the pull."""
    pulled = pd.to_datetime(df["known_at"], utc=True).dt.date
    month = pd.to_datetime(df["session"]).dt.strftime("%Y-%m")
    averages = df.groupby([df["security_id"], month])["close"].mean()
    factors: dict[tuple[str, dt.date], float] = {}
    for sid, day in set(zip(df["security_id"], pulled)):
        wanted = evaluation_month(day)
        if wanted is None:
            factors[(sid, day)] = 1.0
            continue
        have = averages.loc[sid]
        before = have[have.index <= wanted] if (have.index <= wanted).any() else have[have.index <= f"{day:%Y-%m}"]
        average = before.iloc[-1] if len(before) else have.iloc[0]
        factors[(sid, day)] = round_lot(float(average)) / STORED_LOT
    return df["volume"] * [factors[(s, d)] for s, d in zip(df["security_id"], pulled)]
