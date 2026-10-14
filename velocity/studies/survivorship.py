"""How much survivors-only data flatters a backtest (S05-P08; docs/studies/SURVIVORSHIP_PREREG.md).

Signals are the shared VH design (VH_COMMON.md): at each week's last session, every stock that passes the liquidity
floor with at least 252 sessions of history; buy at the next open, sell 20 sessions later at the open, net of IBKR
costs and slippage. A delisted stock whose prices end inside a hold exits at its last available close (primary), or at
that close x 0.70 when it is below $1 (sensitivity). The bias is, per signal week, the survivors' mean net return minus
the mean of survivors and the weighted delisted sample together.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from velocity.studies.panel import add_features, costs_round_trip, forward, split_series, week_ends

HORIZON = 20
HISTORY = 252
DELISTED = "DELISTED:"
HAIRCUT_BELOW = 1.0
HAIRCUT = 0.70


def delisted_frame(path: Path, volume_divisor: float) -> pd.DataFrame:
    """One Tiingo file of the sample as a long frame on the survivors' terms: adjusted prices, and consolidated
    volume divided by ``volume_divisor`` to stand on IBKR's scale (the prereg's Changes, 2026-10-14)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    symbol = data["sample"]["symbol"] if isinstance(data.get("sample"), dict) else path.stem
    prices = pd.DataFrame(data["prices"])
    if prices.empty:
        return prices
    return pd.DataFrame({
        "security_id": DELISTED + symbol,
        "session": pd.to_datetime(prices["date"]).dt.tz_localize(None).dt.normalize(),
        "open": prices["adjOpen"].astype(float), "high": prices["adjHigh"].astype(float),
        "low": prices["adjLow"].astype(float), "close": prices["adjClose"].astype(float),
        "volume": prices["adjVolume"].astype(float) / volume_divisor})


def signals(df: pd.DataFrame, start: str, end: str, *, slippage_bps: float = 10.0) -> pd.DataFrame:
    """Every eligible weekly signal from ``start`` to ``end`` with its net return. Delisted stocks that end inside a
    hold get ``net_last`` (exit at the last close) and ``net_haircut`` (x 0.70 below $1); survivors with no exit (the
    store's end) are dropped as censored."""
    f = add_features(split_series(df))
    f["n"] = f.groupby("security_id", sort=False).cumcount()
    fw = forward(f, HORIZON, slippage_bps=slippage_bps)
    last = f.groupby("security_id", sort=False).agg(last_close=("close", "last"), last_session=("session", "last"))
    fw = fw.join(last, on="security_id")
    sessions = pd.Series(sorted(f["session"].unique()))
    is_week_end = set(sessions[week_ends(sessions)])
    keep = fw["eligible"] & (fw["n"] >= HISTORY - 1) & fw["session"].isin(is_week_end) \
        & (fw["session"] >= pd.Timestamp(start)) & (fw["session"] <= pd.Timestamp(end)) & fw["entry_open"].notna()
    out = fw[keep].copy()
    delisted = out["security_id"].str.startswith(DELISTED) & out["net"].isna()
    out["net_last"] = out["net"]
    out["net_haircut"] = out["net"]
    if delisted.any():
        d = out[delisted]
        exit_last = d["last_close"].to_numpy()
        exit_cut = np.where(exit_last < HAIRCUT_BELOW, exit_last * HAIRCUT, exit_last)
        _, net_last = costs_round_trip(d["entry_open"].to_numpy(), exit_last, d["last_session"], slippage_bps=slippage_bps)
        _, net_cut = costs_round_trip(d["entry_open"].to_numpy(), exit_cut, d["last_session"], slippage_bps=slippage_bps)
        out.loc[delisted, "net_last"] = net_last
        out.loc[delisted, "net_haircut"] = net_cut
    out = out[out["net_last"].notna()]
    return out[["security_id", "session", "net_last", "net_haircut"]]


def weekly_bias(sig: pd.DataFrame, weight: float, column: str) -> pd.DataFrame:
    """Per signal week: the survivors' mean, the weighted mean with the delisted sample, and their difference."""
    s = sig.assign(delisted=sig["security_id"].str.startswith(DELISTED))
    s["w"] = np.where(s["delisted"], weight, 1.0)
    s["wx"] = s["w"] * s[column]
    g = s.groupby("session")
    surv = s[~s["delisted"]].groupby("session")[column].mean()
    both = g["wx"].sum() / g["w"].sum()
    out = pd.DataFrame({"survivors": surv, "with_delisted": both, "any_delisted": g["delisted"].any()}).dropna()
    out["bias"] = out["survivors"] - out["with_delisted"]
    return out
