"""Fast study panels for the broad universe (S08; VH_COMMON.md).

The engine (velocity/engine) works one order at a time in Decimal. Studies over thousands of stocks and
twenty years need millions of trades, so this module does the same arithmetic vectorised in floats (ADR-007
allows floats inside statistics). A test checks it against the engine's Decimal costs.

Every feature at a session uses only bars up to and including that session's close, and trades start at
the next open, so nothing is known before it existed.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

from velocity.data.bars import as_utc
from velocity.data.volume import lot_factors, shares

NOTIONAL = 10_000.0
# The broad store's vintage: after its load ended (2026-10-14 00:35:25 UTC). A vintage at midnight hid 484 stocks
# loaded after it (Juno's S08-P08 review, F1); build_signals refuses a vintage that hides any stock.
BROAD_VINTAGE = dt.datetime(2026, 10, 14, 1, 0, tzinfo=dt.timezone.utc)
SERIES_GAP_DAYS = 31  # a longer break in a stock's bars starts a new series (F4: e.g. TEVA, none 2012-2026)
from velocity.data.universe import MIN_DOLLAR_VOLUME_20D, MIN_PRICE  # noqa: E402  one definition per knob
from velocity.engine.costs import TAF_HOLIDAY as _TAF  # noqa: E402

TAF_HOLIDAY = (pd.Timestamp(_TAF[0]), pd.Timestamp(_TAF[1]))


def load_panel(db: Path | str, start: dt.date, end: dt.date, vintage: dt.datetime,
               security_ids: list[str] | None = None) -> pd.DataFrame:
    """Daily bars as one long frame (security_id, session, open, high, low, close, volume), newest version
    known at ``vintage`` for each session.

    ``vintage`` must be timezone-aware, and the connection's session zone is UTC: DuckDB would otherwise read a
    naive vintage in the machine's local zone and admit later bar versions (ADR-008; Juno's S05-P09 review, N1).

    Prices are as stored: IBKR bars are split-adjusted as of the pull, so the history is restated after every
    split (ADR-001, "Known limitation"; review N2). Only bars the quality gate passed (``quality = 'OK'``) are read:
    a SUSPECT bar never feeds a feature or the floor (Juno's S08-P08 review, F5)."""
    import duckdb

    cut = as_utc(vintage, "vintage")
    con = duckdb.connect(str(db), read_only=True)
    con.execute("SET TimeZone = 'UTC'")
    where = "AND security_id IN (SELECT * FROM UNNEST(?))" if security_ids else ""
    params: list[object] = [start, end, cut]
    if security_ids:
        params.append(security_ids)
    df = con.execute(f"""
        SELECT security_id, session, "open", "high", "low", "close", "volume", known_us FROM (
            SELECT security_id, session, quality, CAST(open AS DOUBLE) AS "open", CAST(high AS DOUBLE) AS "high",
                   CAST(low AS DOUBLE) AS "low", CAST(close AS DOUBLE) AS "close", CAST(volume AS DOUBLE) AS "volume",
                   epoch_us(known_at) AS known_us
            FROM daily_bar
            WHERE session BETWEEN ? AND ? AND known_at <= ? {where}
            QUALIFY row_number() OVER (PARTITION BY security_id, session ORDER BY known_at DESC) = 1)
        WHERE quality = 'OK'  -- after the newest version is picked: a SUSPECT re-pull never falls back to an older one
        ORDER BY security_id, session""", params).df()
    lots = lot_factors(con, security_ids, cut)  # one lot per stock and pull, from its whole history (S08-P10, H1)
    con.close()
    df["session"] = pd.to_datetime(df["session"])
    df["known_at"] = pd.to_datetime(df.pop("known_us"), unit="us", utc=True)
    df["pulled"] = df["known_at"].dt.date
    df = df.merge(lots.rename(columns={"factor": "lot_factor"}), on=["security_id", "pulled"], how="left")
    df["lot_factor"] = df["lot_factor"].fillna(1.0)
    return df.drop(columns="pulled")


def split_series(df: pd.DataFrame, gap_days: int = SERIES_GAP_DAYS) -> pd.DataFrame:
    """A stock whose bars break for more than ``gap_days`` calendar days continues as a new series, ``<id>#2`` and so
    on, so no feature, floor or forward return spans the break (Juno's S08-P08 review, F4)."""
    out = df.sort_values(["security_id", "session"]).copy()
    gap = out.groupby("security_id", sort=False)["session"].diff() > pd.Timedelta(days=gap_days)
    part = gap.groupby(out["security_id"], sort=False).cumsum()
    out["security_id"] = np.where(part > 0, out["security_id"] + "#" + (part + 1).astype(str), out["security_id"])
    return out


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    """Per-stock features known at each close: SMAs, 20-day dollar volume, ATR(14), 12-1 momentum, 20-day
    volatility, and the 60-session return."""
    out = df.sort_values(["security_id", "session"]).copy()
    g = out.groupby("security_id", sort=False)
    out["sma50"] = g["close"].transform(lambda s: s.rolling(50, min_periods=50).mean())
    out["sma200"] = g["close"].transform(lambda s: s.rolling(200, min_periods=200).mean())
    volume = shares(out) if "lot_factor" in out else out["volume"]  # the round lot at each pull (velocity/data/volume.py)
    out["dollar_vol"] = out["close"] * volume
    out["adv20"] = g["dollar_vol"].transform(lambda s: s.rolling(20, min_periods=20).mean())
    prev_close = g["close"].shift(1)
    true_range = pd.concat([out["high"] - out["low"], (out["high"] - prev_close).abs(),
                            (out["low"] - prev_close).abs()], axis=1).max(axis=1)
    out["atr14"] = true_range.groupby(out["security_id"], sort=False).transform(
        lambda s: s.rolling(14, min_periods=14).mean())
    out["ret1"] = g["close"].pct_change(fill_method=None)
    out["vol20"] = out.groupby("security_id", sort=False)["ret1"].transform(lambda s: s.rolling(20, min_periods=20).std())
    out["mom_12_1"] = g["close"].shift(21) / g["close"].shift(252) - 1
    out["ret60"] = g["close"].pct_change(60, fill_method=None)
    # The floor reads split-adjusted closes, not the price traded that day (SPLIT_BASIS_CAVEAT; review N2).
    out["eligible"] = (out["close"] >= float(MIN_PRICE)) & (out["adv20"] >= float(MIN_DOLLAR_VOLUME_20D))
    return out


def week_ends(sessions: pd.Series) -> pd.Series:
    """True on the last session of each ISO week present in ``sessions``."""
    iso = sessions.dt.isocalendar()
    key = iso["year"].astype(str) + "-" + iso["week"].astype(str).str.zfill(2)
    last = sessions.groupby(key).transform("max")
    return sessions == last


def costs_round_trip(entry: np.ndarray, exit_: np.ndarray, exit_day: pd.Series, *, notional: float = NOTIONAL,
                     slippage_bps: float = 10.0) -> tuple[np.ndarray, np.ndarray]:
    """Gross and net open-to-open returns with IBKR Fixed costs, as velocity/engine/costs.py computes them.
    On split-adjusted prices the share count, and so the per-share commission, is off by the later split ratio
    (SPLIT_BASIS_CAVEAT in velocity/studies/baselines.py; Juno's S05-P09 review, N2)."""
    slip = slippage_bps / 10_000
    # At least one share: a split-adjusted entry above the notional (a later reverse split) would buy none and drop
    # out, a loss-heavy group (Juno's S05-P08 review; VH_COMMON Changes, 2026-10-14).
    qty = np.maximum(np.floor(notional / entry), 1.0)
    buy_px, sell_px = entry * (1 + slip), exit_ * (1 - slip)

    def commission(q: np.ndarray, px: np.ndarray) -> np.ndarray:
        return np.round(np.minimum(np.maximum(1.0, 0.005 * q), 0.01 * q * px) + 1e-9, 2)

    holiday = ((exit_day >= TAF_HOLIDAY[0]) & (exit_day <= TAF_HOLIDAY[1])).to_numpy()
    taf = np.where(holiday, 0.0, np.minimum(0.000166 * qty, 8.30))
    buy_fees = commission(qty, buy_px) + np.round(0.000003 * qty + 1e-9, 2)
    sell_fees = commission(qty, sell_px) + np.round(0.0000206 * qty * sell_px + 0.000003 * qty + taf + 1e-9, 2)
    paid = buy_px * qty + buy_fees
    got = sell_px * qty - sell_fees
    with np.errstate(divide="ignore", invalid="ignore"):
        net = np.where(qty > 0, got / paid - 1, np.nan)
    return exit_ / entry - 1, net


def forward(df: pd.DataFrame, horizon: int, *, slippage_bps: float = 10.0) -> pd.DataFrame:
    """For each row (a signal at that close): buy at the next open, sell at the open ``horizon`` sessions later."""
    g = df.groupby("security_id", sort=False)
    out = df.copy()
    out["entry_open"] = g["open"].shift(-1)
    out["exit_open"] = g["open"].shift(-(1 + horizon))
    out["exit_session"] = g["session"].shift(-(1 + horizon))
    ok = out["entry_open"].notna() & out["exit_open"].notna() & (out["entry_open"] > 0)
    gross, net = costs_round_trip(out["entry_open"].to_numpy(), out["exit_open"].to_numpy(),
                                  out["exit_session"].fillna(pd.Timestamp("1970-01-01")), slippage_bps=slippage_bps)
    out["gross"] = np.where(ok, gross, np.nan)
    out["net"] = np.where(ok, net, np.nan)
    return out
