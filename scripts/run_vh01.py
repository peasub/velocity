#!/usr/bin/env python3
"""Run VH-01, trend permission (docs/studies/VH01_PREREG.md, VH_COMMON.md). Read-only on the bar store.

    .venv/bin/python scripts/run_vh01.py --db ~/velocity-data/broad.duckdb --period verdict --out docs/studies/VH01_RESULT.md

``--period design`` (2007-2018) is for checking the code; only ``verdict`` (2019 on) decides.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "resources"))

from velocity.studies.panel import add_features, forward, load_panel, week_ends  # noqa: E402
from velocity.studies.stats import verdict, week_bootstrap  # noqa: E402

VINTAGE = dt.datetime(2026, 10, 14, tzinfo=dt.timezone.utc)
PERIODS = {"design": ("2007-01-01", "2018-12-31"), "verdict": ("2019-01-01", "2026-12-31")}
H = 20
RULES = {"UP (close > SMA200), primary": "up", "SMA50 > SMA200": "golden", "12-1 momentum > 0": "mom"}


def signals(db: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    raw = load_panel(db, dt.date(2005, 1, 1), dt.date(2026, 10, 9), VINTAGE)
    f = add_features(raw)
    f["history"] = f.groupby("security_id").cumcount() + 1
    sessions = pd.Series(sorted(f["session"].unique()))
    ends = set(sessions[week_ends(sessions)])
    f["week_end"] = f["session"].isin(ends)
    base = forward(f, H)
    robust = forward(f, H, slippage_bps=20.0)
    base["net_2x"] = robust["net"]
    sig = base[base["eligible"] & base["week_end"] & (base["history"] >= 252) & base["net"].notna()].copy()
    sig["up"] = sig["close"] > sig["sma200"]
    sig["golden"] = sig["sma50"] > sig["sma200"]
    sig["mom"] = sig["mom_12_1"] > 0
    iso = sig["session"].dt.isocalendar()
    sig["week"] = iso["year"].astype(str) + "-W" + iso["week"].astype(str).str.zfill(2)
    return sig, f


def weekly_diff(sig: pd.DataFrame, flag: str, col: str = "net") -> list[float]:
    by = sig.groupby("week")
    allm = by[col].mean()
    flagged = sig[sig[flag]].groupby("week")[col].mean()
    both = pd.concat([flagged, allm], axis=1, keys=["flag", "all"]).dropna()
    return (both["flag"] - both["all"]).tolist()


def holm(ps: list[float]) -> list[float]:
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    adj, running = [0.0] * len(ps), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(ps) - rank) * ps[i]))
        adj[i] = running
    return adj


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--period", choices=sorted(PERIODS), required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    sig, panel = signals(args.db)
    lo, hi = PERIODS[args.period]
    sig = sig[(sig["session"] >= lo) & (sig["session"] <= hi)]
    pct = lambda x: "n/a" if x is None else f"{x * 100:.2f}%"  # noqa: E731
    lines = [f"# VH-01 trend permission: {args.period} period ({lo} to {hi})", "",
             f"Run {dt.date.today()} by `scripts/run_vh01.py`. Pre-registration: `docs/studies/VH01_PREREG.md`.",
             f"**Universe:** {sig['security_id'].nunique():,} stocks, {len(sig):,} eligible weekly signals in {sig['week'].nunique():,} weeks.",
             "**Caveats:** survivorship (current listings only; S05-P08) and price returns only (no dividends).", "",
             "| Rule | Signals in rule | Mean weekly difference vs all (net, H=20) | 95% interval | p | At 2× slippage |",
             "|---|---|---|---|---|---|"]
    tests = {}
    for name, flag in RULES.items():
        t = week_bootstrap(weekly_diff(sig, flag))
        r = week_bootstrap(weekly_diff(sig, flag, "net_2x"))
        tests[name] = (t, r)
        lines.append(f"| {name} | {int(sig[flag].sum()):,} | {pct(t.mean)} | {pct(t.lo)} to {pct(t.hi)} | "
                     f"{t.p_two_sided:.3f} | {pct(r.mean)} ({pct(r.lo)} to {pct(r.hi)}) |")
    primary = list(RULES)[0]
    t, r = tests[primary]
    secondary = list(RULES)[1:]
    adjusted = holm([tests[n][0].p_two_sided for n in secondary])
    lines += ["", f"**Primary verdict ({args.period} period): {verdict(t, r) if args.period == 'verdict' else 'design run: no verdict'}**", "",
              "Secondary (Holm-adjusted p): " + "; ".join(f"{n}: {p:.3f}" for n, p in zip(secondary, adjusted))]
    picks = list(csv.DictReader((ROOT / "docs/studies/VH05_RUNS.csv").open()))
    sym = panel.assign(symbol=panel["security_id"].str.split(":").str[1])
    up = 0
    known = 0
    for p in picks:
        cutoff = pd.Timestamp(p["known_at_local"][:10])
        rows = sym[(sym["symbol"] == p["ticker"]) & (sym["session"] <= cutoff)].tail(1)
        if len(rows) and pd.notna(rows["sma200"].iloc[0]):
            known += 1
            up += bool(rows["close"].iloc[0] > rows["sma200"].iloc[0])
    lines += ["", f"**SI2601 picks in an uptrend at pick time (descriptive):** {up} of {known} weekly picks with 200 sessions of history."]
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
