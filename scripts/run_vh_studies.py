#!/usr/bin/env python3
"""Run the pre-registered studies VH-01 to VH-04 (docs/studies/VH0*_PREREG.md, VH_COMMON.md). Read-only on stores.

    .venv/bin/python scripts/run_vh_studies.py --db ~/velocity-data/broad.duckdb --spy-db ~/velocity-data/bars.duckdb \
        --period verdict --out-dir docs/studies

``--period design`` (2007-2018) only checks the code; only ``verdict`` (2019 on) decides (PROTOCOL.md).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import math
import random
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "resources"))

from velocity.engine.costs import Schedule, cost  # noqa: E402
from velocity.engine.fills import Side  # noqa: E402
from velocity.studies.baselines import SPLIT_BASIS_CAVEAT  # noqa: E402
from velocity.studies.panel import BROAD_VINTAGE, add_features, forward, load_panel  # noqa: E402
from velocity.studies.stats import verdict  # noqa: E402
from velocity.studies.stats import week_bootstrap as _week_bootstrap  # noqa: E402
from velocity.studies.vh import build_signals  # noqa: E402

PERIODS = {"design": ("2007-01-01", "2018-12-31"), "verdict": ("2019-01-01", "2026-12-31")}
VINTAGE = BROAD_VINTAGE  # after the broad load ended (Juno's S08-P08 review, F1)
BLOCK = 4  # weeks per resampled block: a 20-session hold spans about four signal weeks (VH_COMMON Changes, 2026-10-14)
VIX_DIR = Path.home() / "velocity-data" / "vix"  # CBOE's free VIX history (VH-04's secondary)
CAVEAT = ("**Caveats:** survivorship (current listings only; S05-P08: adding delisted stocks raised the hold-20 "
          "control's mean by 0.05 pp per 20-session trade, sign not established (resampled interval about -0.01 to "
          "+0.09); a rule's excess over its control was not measured: "
          "docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md); volume: IBKR's round-lot count read with the lot in "
          "force at each pull (velocity/data/volume.py), 1.04 to 2.69 times below the consolidated tape on a 48-stock "
          "sample of one month (2026-09-14 to 2026-10-12), not verified for other periods; there the $5M floor was "
          "roughly $10M of consolidated volume; "
          "price returns only (no dividends); "
          f"{SPLIT_BASIS_CAVEAT}")


def week_bootstrap(values: list[float]):  # type: ignore[no-untyped-def]
    """The registered week-clustered bootstrap, with moving blocks of ``BLOCK`` weeks (VH_COMMON Changes, 2026-10-14)."""
    return _week_bootstrap(values, block=BLOCK)


def sha(name: str) -> str:
    """SHA-256 (hex) of ``docs/studies/<name>``: the hash a pre-registration is recorded under (PROTOCOL.md)."""
    return hashlib.sha256((ROOT / "docs" / "studies" / name).read_bytes()).hexdigest()


def provenance(db: Path, spy_db: Path, vix_file: Path | None) -> str:
    """The code and data a report came from (Juno's VH readiness review, parts 3 and round 2)."""
    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True,
                            text=True).stdout.strip() or "unknown"
    dirty = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"], capture_output=True, text=True).stdout.strip()
    vix = (f"; VIX `{vix_file.name}` (SHA-256 {hashlib.sha256(vix_file.read_bytes()).hexdigest()[:16]}…)"
           if vix_file else "; no VIX file")
    return (f"Code: commit `{commit}`{' (with uncommitted changes)' if dirty else ''}; stores: `{db.name}` and "
            f"`{spy_db.name}` (SPY) read at vintage {VINTAGE.isoformat()}{vix}; intervals: moving blocks of {BLOCK} weeks.")


def verdict_guard(out_dir: Path) -> None:
    """One verdict run, ever (PROTOCOL.md; Juno's VH readiness review, round 2): from a clean tree, written under
    docs/studies, and never when a verdict file exists on disk or anywhere in the repo's history."""
    studies = (ROOT / "docs" / "studies").resolve()
    if studies not in [out_dir.resolve(), *out_dir.resolve().parents]:
        raise SystemExit(f"a verdict run writes under {studies}, not {out_dir}")
    done = sorted(ROOT.joinpath("docs").rglob("VH0?_RESULT_VERDICT_*.md"))
    if done:
        raise SystemExit(f"a verdict run already exists ({done[0].relative_to(ROOT)}): it is never repeated")

    def git(*args: str) -> str:  # a failed git call stops the run: no answer is not a clean answer (round 3, R3-5)
        try:
            return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout
        except subprocess.CalledProcessError as exc:
            raise SystemExit(f"the verdict guard needs git's answer ({' '.join(args[:2])}): {exc.stderr.strip()}") from exc

    if git("status", "--porcelain").strip():
        raise SystemExit("a verdict run needs a clean tree (commit or remove every change, untracked files included)")
    seen = [line for line in git("log", "--all", "--name-only", "--format=", "--", "docs").splitlines()
            if "_RESULT_VERDICT_" in line and Path(line).name.startswith("VH0")]
    if seen:
        raise SystemExit(f"a verdict run already exists ({seen[0]}): it is never repeated")


def header(title: str, prereg: str, period: str, sig: pd.DataFrame, prov: str) -> list[str]:
    """A report's opening lines, with the hashes of the pre-registration and shared design it ran under."""
    start, end = PERIODS[period]
    up = sig[sig["up"]]
    return [f"# {title}: {period} period ({start} to {end})", "",
            f"Run {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} UTC by `scripts/run_vh_studies.py`. "
            f"Pre-registration: `docs/studies/{prereg}` (SHA-256 {sha(prereg)}); shared design `VH_COMMON.md` "
            f"(SHA-256 {sha('VH_COMMON.md')}). {prov}",
            f"{sig['security_id'].nunique():,} stocks; {len(sig):,} eligible weekly signals ({len(up):,} in an uptrend) "
            f"in {sig['week'].nunique():,} weeks.",
            CAVEAT, ""]


def label(v: str, period: str) -> str:
    """The verdict line with its evidence label (PROTOCOL.md §3)."""
    if period != "verdict":
        return "**Primary verdict: design run, no verdict**"
    start, end = PERIODS[period]
    return (f"**Primary verdict: {v}** (evidence: PROVEN on this universe from {start}, out of sample; INFERRED beyond "
            "it, under the caveats above)")


def control_line(sig: pd.DataFrame, spy_fwd: pd.Series) -> str:
    """PROTOCOL.md: the control's mean beside SPY's return over the same sessions (next open to the open 20 later)."""
    spy = sig["session"].map(spy_fwd)
    return (f"Control (buy at the next open, sell 20 sessions later): mean net {pct(sig['net'].mean())} per trade; SPY "
            f"over the same sessions {pct(spy.mean())} (gross, price only).")


def pct(x: float | None) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:.2f}%"


def weekly(sig: pd.DataFrame, treat: pd.Series, control: pd.Series) -> list[float]:
    frame = pd.DataFrame({"week": sig["week"], "d": treat - control}).dropna()
    return frame.groupby("week")["d"].mean().tolist()


def holm(ps: list[float]) -> list[float]:
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    adj, running = [0.0] * len(ps), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(ps) - rank) * ps[i]))
        adj[i] = running
    return adj


def row(name: str, t, r) -> str:
    return f"| {name} | {t.weeks:,} | {pct(t.mean)} | {pct(t.lo)} to {pct(t.hi)} | {t.p_two_sided:.3f} | {pct(r.mean)} ({pct(r.lo)} to {pct(r.hi)}) |"


HEAD = ["| Comparison | Weeks | Mean weekly difference (net) | 95% interval | p | At 2× slippage |", "|---|---|---|---|---|---|"]


def vh01(sig: pd.DataFrame, period: str, spy_fwd: pd.Series, picks: pd.DataFrame) -> list[str]:
    rules = {"UP (close > SMA200), primary": "up", "SMA50 > SMA200": "golden", "12-1 momentum > 0": "mom"}
    out, tests = HEAD[:], {}
    for name, flag in rules.items():
        # The rule's signals against all signals in the same week: (mean of flagged) − (mean of all).
        flagged = sig[sig[flag]].groupby("week")[["net", "net_2x"]].mean()
        allm = sig.groupby("week")[["net", "net_2x"]].mean()
        j = flagged.join(allm, lsuffix="_f", rsuffix="_a", how="inner")
        t, r = week_bootstrap((j["net_f"] - j["net_a"]).tolist()), week_bootstrap((j["net_2x_f"] - j["net_2x_a"]).tolist())
        tests[name] = (t, r)
        out.append(row(f"{name} vs all", t, r))
    t, r = tests[list(rules)[0]]
    sec = list(rules)[1:]
    adj = holm([tests[n][0].p_two_sided for n in sec])
    return out + ["", label(verdict(t, r), period), "",
                  "Secondary analyses, Holm-adjusted p: " + "; ".join(f"{n} {p:.3f}" for n, p in zip(sec, adj)), "",
                  control_line(sig, spy_fwd), si2601_up_share(sig, picks)]


def si2601_up_share(sig: pd.DataFrame, picks: pd.DataFrame) -> str:
    """VH-01's descriptive line: the share of SI2601's weekly picks (VH05_RUNS.csv) that were UP on their signal
    session, among picks that were eligible signals in the same week."""
    if picks.empty:
        return "SI2601 picks that were UP: no picks in this period."
    ticker = sig["security_id"].str.split(":").str[-1]
    found = []
    for _, pk in picks.iterrows():
        day = pd.Timestamp(pk["run"])
        rows = sig[(ticker == pk["ticker"]) & (sig["session"] <= day) & (sig["session"] > day - pd.Timedelta(days=7))]
        if len(rows):
            found.append(bool(rows.iloc[-1]["up"]))
    if not found:
        return f"SI2601 picks that were UP: none of the {len(picks)} picks was an eligible signal in its week."
    return (f"SI2601 picks that were UP on their signal session: {sum(found)} of {len(found)} eligible picks "
            f"({sum(found) / len(found):.0%}); {len(picks) - len(found)} picks were not eligible signals that week.")


def vh02(up: pd.DataFrame, period: str, spy_fwd: pd.Series) -> list[str]:
    out = HEAD[:]
    t, r = week_bootstrap(weekly(up, up["A_net"], up["net"])), week_bootstrap(weekly(up, up["A_net_2x"], up["net_2x"]))
    out.append(row("A: 3×ATR trail + 40 sessions vs hold 20 (primary)", t, r))
    sec = {}
    for name, arm in (("B: +10% / −5% bracket vs hold", "B"), ("A with 2×ATR vs hold", "A2")):
        ts, rs = week_bootstrap(weekly(up, up[f"{arm}_net"], up["net"])), week_bootstrap(weekly(up, up[f"{arm}_net_2x"], up["net_2x"]))
        sec[name] = ts
        out.append(row(name, ts, rs))
    paired = up[up["A_net"].notna()]  # the same entries in every arm: the last weeks have a control but no arm (R3-2)
    tail_ok = np.percentile(paired["A_net"], 5) >= np.percentile(paired["net"], 5)
    v = verdict(t, r) if period == "verdict" else "design run, no verdict"
    if v == "PASS" and not tail_ok:
        v = "INCONCLUSIVE (its worst 5% of trades is worse than the control's)"
    adj = holm([s.p_two_sided for s in sec.values()])
    per = {k: up[f"{k}_net"].mean() / up[f"{k}_days"].mean() for k in ("A", "B", "A2")}  # each over its own trades
    if period != "verdict":
        v = "design run, no verdict"
    return out + ["", f"Worst 5% of trades, on the {len(paired):,} entries that have both: A "
                      f"{pct(np.percentile(paired['A_net'], 5))}, hold {pct(np.percentile(paired['net'], 5))}.",
                  f"Average sessions held: A {up['A_days'].mean():.1f}, B {up['B_days'].mean():.1f}, A2 {up['A2_days'].mean():.1f}, hold 20.",
                  f"Return per session held (mean net / mean sessions, each arm over its own trades): A "
                  f"{per['A'] * 1e4:.1f} bp, B {per['B'] * 1e4:.1f} bp, A2 {per['A2'] * 1e4:.1f} bp, hold "
                  f"{paired['net'].mean() / 20 * 1e4:.1f} bp (A's entries).",
                  control_line(up, spy_fwd), "", label(v, period), "",
                  "Secondary analyses, Holm-adjusted p: " + "; ".join(f"{n} {p:.3f}" for n, p in zip(sec, adj))]


def vh03(up: pd.DataFrame, period: str, spy_fwd: pd.Series) -> list[str]:
    out = HEAD[:]
    t, r = week_bootstrap(weekly(up, up["L1_net"], up["net"])), week_bootstrap(weekly(up, up["L1_net_2x"], up["net_2x"]))
    out.append(row("Limit at close − 1×ATR (5 sessions) vs next open, intention to treat (primary)", t, r))
    ts, rs = week_bootstrap(weekly(up, up["L05_net"], up["net"])), week_bootstrap(weekly(up, up["L05_net_2x"], up["net_2x"]))
    out.append(row("Limit at close − 0.5×ATR vs next open", ts, rs))
    missed = up[up["L1_fill"].isna()]
    return out + ["", f"Fill rate: 1×ATR {up['L1_fill'].notna().mean() * 100:.1f}%, 0.5×ATR {up['L05_fill'].notna().mean() * 100:.1f}%.",
                  f"Signals the 1×ATR level never filled earned {pct(missed['net'].mean())} on average at the next open (what the level missed).",
                  control_line(up, spy_fwd), "", label(verdict(t, r), period), "",
                  f"Secondary analysis, 0.5×ATR: p = {ts.p_two_sided:.3f} (Holm with one secondary: unchanged).",
                  "SI2601-zone limit (descriptive): not run; BOT DATA's 16 runs begin in 2026-08, too few holds have "
                  "finished (VH_COMMON Changes, 2026-10-14)."]


def portfolio(up: pd.DataFrame, allow: dict, calendar: list[pd.Timestamp], slots: int = 20, slip: Decimal = Decimal("10"),
              skipped: list[tuple[str, float]] | None = None) -> pd.Series:
    """Equal-weight portfolio: at most ``slots`` positions, each held 20 sessions, entries in a seeded order. A
    position is sold on its exit day, or on the first calendar day after it when SPY has no bar that day. Entries that
    cannot be bought add (reason, net return) to ``skipped``: "price" when a split-adjusted price is above one slot,
    "cash" when the order and its fees are above the cash left (Juno's VH readiness review, rounds 2 and 3)."""
    schedule = Schedule(slippage_bps=slip, min_slippage_ticks=Decimal("0"))  # as registered: flat bps (S12-P03)
    by_entry: dict = {}
    for _, s in up.iterrows():
        if allow.get(s["session"], True):
            by_entry.setdefault(s["close_sessions"][0], []).append(s)
    cash, positions, equity, curve = Decimal("100000"), [], Decimal("100000"), {}
    for day in calendar:
        for p in [p for p in positions if p["exit_session"] <= day]:
            c = cost(Side.SELL, p["qty"], Decimal(repr(p["exit_open"])), day.date(), schedule)
            cash += c.price * p["qty"] - c.fees
            positions.remove(p)
        todays = by_entry.get(day, [])
        random.Random(day.toordinal()).shuffle(todays)
        for s in todays[: max(0, slots - len(positions))]:
            px = Decimal(repr(s["entry_open"]))
            alloc = min(cash, equity / slots)
            qty = int(alloc / (px * (1 + schedule.slippage_bps / 10000))) if px > 0 else 0
            c = cost(Side.BUY, qty, px, day.date(), schedule) if qty > 0 else None
            if c is None or c.price * qty + c.fees > cash:
                if skipped is not None:
                    skipped.append(("price" if qty == 0 else "cash", float(s["net"])))
                continue
            cash -= c.price * qty + c.fees
            positions.append({"qty": qty, "exit_session": s["exit_session"], "exit_open": s["exit_open"],
                              "path": dict(zip(s["close_sessions"], s["closes"])), "last": float(px)})
        value = Decimal(0)
        for p in positions:
            p["last"] = p["path"].get(day, p["last"])
            value += Decimal(repr(p["last"])) * p["qty"]
        equity = cash + value
        curve[day] = float(equity)
    return pd.Series(curve)


def stats(curve: pd.Series) -> tuple[float, float]:
    years = (curve.index[-1] - curve.index[0]).days / 365.25
    cagr = (curve.iloc[-1] / curve.iloc[0]) ** (1 / years) - 1
    dd = (curve / curve.cummax() - 1).min()
    return cagr, dd


def block_ci(a: pd.Series, b: pd.Series, block: int = 20, n: int = 1000, seed: int = 0) -> tuple[float, float]:
    d = (a.pct_change() - b.pct_change()).dropna().to_numpy()
    rng = np.random.default_rng(seed)
    k = max(1, len(d) // block)
    draws = []
    for _ in range(n):
        starts = rng.integers(0, len(d) - block, size=k)
        draws.append(np.concatenate([d[s:s + block] for s in starts]).mean() * 252)
    return float(np.percentile(draws, 2.5)), float(np.percentile(draws, 97.5))


def vix_closes(path: Path | None = None) -> pd.Series:
    """CBOE's free VIX daily closes (VH-04's secondary), from ``path`` or else the newest saved file in ``VIX_DIR``."""
    path = path or max(VIX_DIR.glob("VIX_History_*.csv"), default=None)
    if path is None:
        return pd.Series(dtype=float)
    v = pd.read_csv(path)
    return pd.Series(v["CLOSE"].to_numpy(dtype=float), index=pd.to_datetime(v["DATE"], format="%m/%d/%Y"))


def judge(r: tuple) -> tuple[str, float]:
    """VH-04's bars: PASS when the worst drawdown is cut by 25% or more at a CAGR cost of at most 1 point; FAIL below a
    10% cut or above a 3-point cost; else INCONCLUSIVE."""
    (bc, bd), (fc, fd), _ = r
    cut = 1 - fd / bd if bd < 0 else 0.0
    if cut >= 0.25 and (bc - fc) <= 0.01:
        return "PASS", cut
    if cut < 0.10 or (bc - fc) > 0.03:
        return "FAIL", cut
    return "INCONCLUSIVE", cut


def filtered(up: pd.DataFrame, allow: dict, cal: list[pd.Timestamp]) -> tuple[dict, str, float, dict]:
    """One filter's analysis at 10 and 20 bps: the results, the verdict, the drawdown cut and, per arm, the net
    returns of entries not bought at 10 bps."""
    res, skipped = {}, {"unfiltered": [], "filtered": []}
    for slip in (Decimal("10"), Decimal("20")):
        base = portfolio(up, {}, cal, slip=slip, skipped=skipped["unfiltered"] if slip == 10 else None)
        filt = portfolio(up, allow, cal, slip=slip, skipped=skipped["filtered"] if slip == 10 else None)
        res[slip] = (stats(base), stats(filt), block_ci(filt, base))
    v10, cut = judge(res[Decimal("10")])
    v20, _ = judge(res[Decimal("20")])
    return res, (v10 if v10 != "PASS" or v20 == "PASS" else "INCONCLUSIVE (fails at 2× slippage)"), cut, skipped


def not_bought(skipped: dict) -> str:
    """Entries the portfolio could not buy, per arm at 10 bps, by reason, with their mean net (round 3, R3-3)."""
    reasons = {"price": "split-adjusted price above one slot", "cash": "order and fees above the cash left"}
    arms = []
    for arm, entries in skipped.items():
        parts = []
        for key, text in reasons.items():
            nets = [net for why, net in entries if why == key]
            parts.append(f"{len(nets)} {text}" + (f" (mean net {pct(float(np.mean(nets)))})" if nets else ""))
        arms.append(f"{arm}: " + ", ".join(parts))
    return "Entries not bought, at 10 bps: " + "; ".join(arms) + "."


def vh04_calendar(up: pd.DataFrame, spy: pd.DataFrame) -> list[pd.Timestamp]:
    """The portfolio's days: SPY's sessions plus every entry and exit session, so a position is bought and sold on its
    own days even where SPY has no bar (2026-10-12, after SPY's last bar at the vintage; Juno's round 3, R3-1)."""
    lo, hi = up["session"].min(), up["exit_session"].max()
    days = {d for d in spy["session"] if lo <= d <= hi} | set(up["exit_session"]) | {s[0] for s in up["close_sessions"]}
    return sorted(days)


def vh04(up: pd.DataFrame, spy: pd.DataFrame, period: str, vix: pd.Series | None = None) -> list[str]:
    cal = vh04_calendar(up, spy)
    allow = dict(zip(spy["session"], spy["close"] > spy["sma200"]))
    res, v, cut, skipped = filtered(up, allow, cal)
    r = res[Decimal("10")]
    lo_ci, hi_ci = r[2]
    lines = ["| Arm | CAGR | Worst drawdown |", "|---|---|---|",
             f"| Unfiltered | {pct(r[0][0])} | {pct(r[0][1])} |", f"| Filtered (SPY > SMA200) | {pct(r[1][0])} | {pct(r[1][1])} |",
             "", f"Drawdown cut: {cut * 100:.1f}% (relative). Return difference (filtered − unfiltered), annualised, "
                 f"95% interval from 4-week blocks: {pct(lo_ci)} to {pct(hi_ci)}.",
             not_bought(skipped), "", label(v, period)]
    if vix is not None and len(vix):  # the registered secondary, as the primary's analysis (10 and 20 bps, blocks)
        vres, vv, vcut, vskipped = filtered(up, {d: bool(vix.get(d, float("nan")) < 25) for d in spy["session"]}, cal)
        vr = vres[Decimal("10")]
        lines += ["", f"Secondary, VIX < 25 at the signal close: CAGR {pct(vr[1][0])}, worst drawdown {pct(vr[1][1])}; "
                      f"drawdown cut {vcut * 100:.1f}%; 95% interval of the return difference {pct(vr[2][0])} to "
                      f"{pct(vr[2][1])}; secondary verdict: {vv if period == 'verdict' else 'design run, no verdict'}. "
                      "VH-04 has no p-values, so Holm leaves this unchanged. "
                      + not_bought({"filtered": vskipped["filtered"]})]
    else:
        lines += ["", "Secondary, VIX < 25: not run (no VIX history saved)."]
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--spy-db", type=Path, required=True)
    ap.add_argument("--period", choices=sorted(PERIODS), required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args(argv)
    start, end = PERIODS[args.period]
    vix_file = max(VIX_DIR.glob("VIX_History_*.csv"), default=None)
    if args.period == "verdict":
        verdict_guard(args.out_dir)
        if vix_file is None:
            raise SystemExit(f"VH-04's registered secondary needs CBOE's VIX history in {VIX_DIR}")
    sig = build_signals(args.db, start, end)
    up = sig[sig["up"]]
    spy = add_features(load_panel(args.spy_db, dt.date(2005, 1, 1), dt.date(2026, 12, 31), VINTAGE, ["ARCA:SPY"]))
    fwd = forward(spy, 20)
    spy_fwd = pd.Series((fwd["exit_open"] / fwd["entry_open"] - 1).to_numpy(), index=fwd["session"])
    runs = pd.read_csv(ROOT / "docs" / "studies" / "VH05_RUNS.csv")
    picks = runs[(pd.to_datetime(runs["run"]) >= pd.Timestamp(start)) & (pd.to_datetime(runs["run"]) <= pd.Timestamp(end))]
    prov = provenance(args.db, args.spy_db, vix_file)
    head = lambda title, prereg: header(title, prereg, args.period, sig, prov)  # noqa: E731
    reports = {"VH01": head("VH-01 trend permission", "VH01_PREREG.md") + vh01(sig, args.period, spy_fwd, picks),
               "VH02": head("VH-02 exit shape", "VH02_PREREG.md") + vh02(up, args.period, spy_fwd),
               "VH03": head("VH-03 entry level", "VH03_PREREG.md") + vh03(up, args.period, spy_fwd),
               "VH04": head("VH-04 market filter", "VH04_PREREG.md") + vh04(up, spy, args.period, vix_closes(vix_file))}
    args.out_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    paths = {k: args.out_dir / f"{k}_RESULT_{args.period.upper()}_{stamp}.md" for k in reports}
    for path in paths.values():  # dated: a re-run is a new report, never an overwrite (PROTOCOL.md); all checked first
        if path.exists():
            raise SystemExit(f"{path} exists: results are never overwritten; a re-run waits for a new day or a new name")
    for k, lines in reports.items():
        path = paths[k]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
