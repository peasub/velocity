"""One pass over the broad universe that builds every signal row VH-01 to VH-04 need (VH_COMMON.md).

Stocks are processed in batches, so twenty years of thousands of stocks never sit in memory at once. Each
signal row is an eligible weekly signal, with at least 252 sessions of history (VH_COMMON.md, Changes). It
carries:
- its trend flags (VH-01);
- the control's net return (buy at the next open, hold 20 sessions);
- the exit arms (VH-02);
- the limit-entry arms (VH-03);
- the entry, exit and daily closes the portfolio needs (VH-04).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

from velocity.studies.panel import add_features, costs_round_trip, load_panel, week_ends
from velocity.studies.paths import bracket, hold, limit_entry, trailing

H = 20
LIMIT = 40


def _ids(db: Path | str) -> list[str]:
    import duckdb

    con = duckdb.connect(str(db), read_only=True)
    ids = [r[0] for r in con.execute("SELECT DISTINCT security_id FROM daily_bar ORDER BY 1").fetchall()]
    con.close()
    return ids


def _net(entry: list[float], exit_: list[float], days: list[pd.Timestamp], bps: float) -> np.ndarray:
    if not entry:
        return np.array([])
    _, net = costs_round_trip(np.array(entry, float), np.array(exit_, float), pd.Series(days), slippage_bps=bps)
    return net


def _stock_rows(g: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, ends: set) -> list[dict]:
    g = g.reset_index(drop=True)
    o, h, low, c, atr = (g[k].to_numpy(float) for k in ("open", "high", "low", "close", "atr14"))
    sessions = g["session"].tolist()
    rows = []
    for i in np.flatnonzero(g["eligible"].to_numpy() & (np.arange(len(g)) >= 251)):
        day = sessions[i]
        if day < start or day > end or day not in ends:
            continue
        ctrl = hold(o, i, H)
        if ctrl is None or not np.isfinite(atr[i]):
            continue
        e = i + 1
        row = {"security_id": g["security_id"].iat[0], "session": day, "close": c[i], "sma50": g["sma50"].iat[i],
               "sma200": g["sma200"].iat[i], "mom_12_1": g["mom_12_1"].iat[i], "entry_open": o[e],
               "exit_open": o[ctrl[0]], "exit_session": sessions[ctrl[0]],
               "closes": c[e:ctrl[0]].tolist(), "close_sessions": sessions[e:ctrl[0]]}
        arms = {"A": trailing(o, h, low, c, atr, i, 3.0, LIMIT), "A2": trailing(o, h, low, c, atr, i, 2.0, LIMIT),
                "B": bracket(o, h, low, i, 0.10, 0.05, LIMIT)}
        for name, res in arms.items():
            row[f"{name}_exit"] = (res[1], sessions[res[0]], res[0] - e) if res else None
        for name, k in (("L1", 1.0), ("L05", 0.5)):
            fill = limit_entry(o, low, i, c[i] - k * atr[i], 5)
            row[f"{name}_fill"] = fill[1] if fill and fill[0] < ctrl[0] else None
        rows.append(row)
    return rows


def build_signals(db: Path | str, start: str, end: str, *, batch: int = 200,
                  vintage: dt.datetime = dt.datetime(2026, 10, 14, tzinfo=dt.timezone.utc)) -> pd.DataFrame:
    """Every eligible weekly signal from ``start`` to ``end`` (signal session dates), with all study arms."""
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    load_from = (s - pd.Timedelta(days=420)).date()  # 252 sessions of history before the first signal
    ids = _ids(db)
    rows: list[dict] = []
    for k in range(0, len(ids), batch):
        raw = load_panel(db, load_from, dt.date(2026, 12, 31), vintage, ids[k:k + batch])
        if raw.empty:
            continue
        f = add_features(raw)
        sess = pd.Series(sorted(f["session"].unique()))
        ends = set(sess[week_ends(sess)])
        for _, g in f.groupby("security_id", sort=False):
            rows += _stock_rows(g, s, e, ends)
    sig = pd.DataFrame(rows)
    if sig.empty:
        return sig
    for bps, suffix in ((10.0, ""), (20.0, "_2x")):
        sig[f"net{suffix}"] = _net(sig["entry_open"].tolist(), sig["exit_open"].tolist(), sig["exit_session"].tolist(), bps)
        for arm in ("A", "A2", "B"):
            ok = sig[f"{arm}_exit"].notna()
            vals = np.full(len(sig), np.nan)
            sub = sig[ok]
            vals[ok.to_numpy()] = _net(sub["entry_open"].tolist(), [x[0] for x in sub[f"{arm}_exit"]],
                                       [x[1] for x in sub[f"{arm}_exit"]], bps)
            sig[f"{arm}_net{suffix}"] = vals
        for arm in ("L1", "L05"):
            filled = sig[f"{arm}_fill"].notna()
            vals = np.zeros(len(sig))  # intention to treat: an unfilled signal earns 0
            sub = sig[filled]
            vals[filled.to_numpy()] = _net(sub[f"{arm}_fill"].tolist(), sub["exit_open"].tolist(),
                                           sub["exit_session"].tolist(), bps)
            sig[f"{arm}_net{suffix}"] = vals
    for arm in ("A", "A2", "B"):
        sig[f"{arm}_days"] = [x[2] if x else np.nan for x in sig[f"{arm}_exit"]]
    sig["up"] = sig["close"] > sig["sma200"]
    sig["golden"] = sig["sma50"] > sig["sma200"]
    sig["mom"] = sig["mom_12_1"] > 0
    iso = sig["session"].dt.isocalendar()
    sig["week"] = iso["year"].astype(str) + "-W" + iso["week"].astype(str).str.zfill(2)
    return sig
