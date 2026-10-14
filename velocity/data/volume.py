"""Share volume from IBKR's stored volume (S08-P10; DATA_CONTRACTS §1; docs/research/VOLUME_UNITS_2026-10-14.md).

The store holds IBKR's daily round-lot count times 100, the size every round lot had before November 2025. Since the
first business day of November 2025 the SEC sets a stock's round lot by price (Reg NMS Rule 600(b)(93)): 100 shares up
to $250, 40 up to $1,000, 10 up to $10,000 and 1 above. The lot is reset on the first business day of May (from March's
average close) and of November (from September's) (Juno's S08-P10 review, round 2, G1; INFERRED from the rule and from
DUOL's steps on 2025-11-03 and 2026-05-01).

IBKR appears to count a stock's whole history in the lot in force when the bars are pulled (INFERRED; with that one lot
per stock, the 48-stock sample of 2026-09-14 to 2026-10-12 fell 1.04 to 2.69 times below the consolidated tape). So
each (stock, pull) gets one factor, ``lot / 100``, from the stock's whole stored history, never from a loaded window or
a split series (round 3, H1). ``lot_factors`` is the one implementation: the study panel and the coverage report both
use it.

Limits to state beside any result that uses volume:
- IBKR's count leaves out odd lots, so it runs below the consolidated tape;
- the lot is taken from split-adjusted closes, which equal the traded price only when no split came later;
- the sample covers one month (2026-09-14 to 2026-10-12).
"""

from __future__ import annotations

import datetime as dt
from typing import Any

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


def _first_business_day(year: int, month: int) -> dt.date:
    day = dt.date(year, month, 1)
    while day.weekday() >= 5:  # neither May 1 nor the first weekday of November is a US market holiday
        day += dt.timedelta(days=1)
    return day


def evaluation_month(day: dt.date) -> str | None:
    """The month whose average close sets the round lot in force on ``day`` (``YYYY-MM``), or None before the tiers.
    A period starts on the first business day of May (March's average) or of November (September's)."""
    if day < TIER_START:
        return None
    may, nov = _first_business_day(day.year, 5), _first_business_day(day.year, 11)
    if may <= day < nov:
        return f"{day.year}-03"
    return f"{day.year if day >= nov else day.year - 1}-09"


def lot_factor(monthly_average: dict[str, float], pulled: dt.date) -> float:
    """``lot / 100`` for a pull on ``pulled`` (a UTC date), from the stock's average close by month (``YYYY-MM``) over
    its whole stored history: the evaluation month, else the latest month before it, else the latest month before the
    pull. 1.0 for a pull before the tiers or a stock with no history."""
    wanted = evaluation_month(pulled)
    if wanted is None or not monthly_average:
        return 1.0
    months = sorted(monthly_average)
    before = [m for m in months if m <= wanted] or [m for m in months if m <= f"{pulled:%Y-%m}"] or months[:1]
    return round_lot(monthly_average[before[-1]]) / STORED_LOT


def lot_factors(con: Any, security_ids: list[str] | None = None, vintage: dt.datetime | None = None) -> pd.DataFrame:
    """(security_id, pulled, factor) for every pull in ``daily_bar``. Each pull's lot comes from the stock's whole
    history as it stood at that pull: for every session, the newest OK version known by the end of the pull's UTC day
    (a re-pull after a split restates history, so its lot is its own; Juno's S08-P10 review, round 4, I1). ``con`` is
    a DuckDB connection; pull dates are taken in UTC."""
    con.execute("SET TimeZone = 'UTC'")
    where, params = [], []
    if vintage is not None:
        where.append("known_at <= ?")
        params.append(vintage)
    if security_ids:
        where.append("security_id IN (SELECT * FROM UNNEST(?))")
        params.append(security_ids)
    cond = " AND ".join(where) or "TRUE"
    monthly = con.execute(f"""
        WITH b AS (SELECT security_id, session, CAST(close AS DOUBLE) AS close, quality, known_at,
                          CAST(timezone('UTC', known_at) AS DATE) AS day FROM daily_bar WHERE {cond}),
             pulls AS (SELECT DISTINCT security_id, day AS pulled FROM b),
             seen AS (SELECT p.security_id, p.pulled, b.session, b.close, b.quality
                      FROM pulls p JOIN b ON b.security_id = p.security_id AND b.day <= p.pulled
                      QUALIFY row_number() OVER (PARTITION BY p.security_id, p.pulled, b.session
                                                 ORDER BY b.known_at DESC) = 1)
        SELECT security_id, pulled, strftime(session, '%Y-%m') AS ym, avg(close)
        FROM seen WHERE quality = 'OK' GROUP BY 1, 2, 3""", params).fetchall()
    averages: dict[tuple[str, dt.date], dict[str, float]] = {}
    for sid, pulled, ym, avg in monthly:
        averages.setdefault((sid, pulled), {})[ym] = float(avg)
    rows = [(sid, pulled, lot_factor(months, pulled)) for (sid, pulled), months in averages.items()]
    return pd.DataFrame(rows, columns=["security_id", "pulled", "factor"])


def shares(df: pd.DataFrame) -> pd.Series:
    """Estimated shares traded per row of a frame that carries ``lot_factor`` (``panel.load_panel`` attaches it)."""
    return df["volume"] * df["lot_factor"]
