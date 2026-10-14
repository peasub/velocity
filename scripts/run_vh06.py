"""Run VH-06, the earnings blackout study (S08-P09; docs/studies/VH06_PREREG.md). Read-only on every store.

    .venv/bin/python scripts/run_vh06.py --period design --out-dir <a scratch folder>
    .venv/bin/python scripts/run_vh06.py --period verdict --out-dir docs/studies   # once, from a clean tree

The estimator, the release-time correction and the filer classes are checked against the pre-registration's pins
before any data is read; a mismatch stops the run.
"""

from __future__ import annotations

import argparse
import ast
import csv
import datetime as dt
import hashlib
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from velocity.data import earnings as er  # noqa: E402
from velocity.data.calendar import MarketCalendar  # noqa: E402
from velocity.data.fundamentals import FundamentalsStore  # noqa: E402
from velocity.studies import vh06  # noqa: E402
from velocity.studies.panel import BROAD_VINTAGE, add_features, forward, load_panel, split_series, week_ends  # noqa: E402
from velocity.studies.vh import _ids  # noqa: E402

_spec = importlib.util.spec_from_file_location("run_vh_studies", ROOT / "scripts" / "run_vh_studies.py")
common = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(common)  # type: ignore[union-attr]  # VH_COMMON's periods, caveats and statistics

DATA = Path.home() / "velocity-data"
PREREG = "VH06_PREREG.md"
PINNED = ("velocity/data/earnings.py", "velocity/data/sources/sec.py", "velocity/data/fundamentals.py")
ACCEPT = DATA / "sec" / "accept_check.csv"
# The stock-to-CIK tables the SEC loads printed (SEC's ticker list then): the broad load's log first, then the SI2601
# load's table for the stocks the broad load skipped as already loaded (Juno's S08-P09 review, F1).
CIK_SOURCES = (DATA / "logs" / "sec_events.log", ROOT / "docs" / "research" / "SEC_COVERAGE_2026-10-12.md")
UNIVERSE = ROOT / "docs" / "research" / "BROAD_UNIVERSE_2026-10-12.csv"  # con_ids, to follow renames
VH06_CAVEAT = ("**VH-06 caveat:** the backtest sees estimated release dates only (no earnings calendar exists before "
               "2026-10-12), while live trading also uses the calendar (ADR-019): for the cut in earnings-hits this is the "
               "conservative case, but live trading may also block stocks the backtest could not date, so its cost "
               "may differ (Juno's S08-P09 round 2, R2-1); "
               "8-K item 2.02 dates the release filing, so a company that announces by press release with a later 8-K "
               "is dated late (the estimate-error line shows how far); a company with no 8-K item 2.02 history "
               "(foreign filers, for example) is \"date unknown\" and is never counted as earnings-hit.")


def load_ciks(sources: tuple[Path, ...] = CIK_SOURCES, universe: Path = UNIVERSE) -> dict[str, int]:
    """security_id -> CIK. An earlier source wins over a later one; a stock still missing takes the CIK of another id
    on the same IBKR contract (a rename such as AXNX listed under MIMI)."""
    ciks: dict[str, int] = {}
    for source in reversed(sources):
        ciks.update(vh06.cik_map(source.read_text(encoding="utf-8").splitlines()))
    by_con: dict[str, list[str]] = {}
    for row in csv.DictReader(universe.open(encoding="utf-8")):
        by_con.setdefault(row["con_id"], []).append(row["security_id"])
    for ids in by_con.values():
        known = [ciks[i] for i in ids if i in ciks]
        for i in ids:
            if i not in ciks and known:
                ciks[i] = known[0]
    return ciks


def check_pins(prereg: Path = ROOT / "docs" / "studies" / PREREG) -> str:
    """Stop unless the estimator, the correction and the filer classes are the ones VH06_PREREG.md pins."""
    text = prereg.read_text(encoding="utf-8")
    pins = dict(re.findall(r"- `(\w+)`: `([0-9a-f]{64})`", text))
    found = {}
    for path in PINNED:
        source = (ROOT / path).read_text(encoding="utf-8")
        found |= {n.name: hashlib.sha256(ast.get_source_segment(source, n).encode()).hexdigest()
                  for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef) and n.name in pins}
    if len(pins) != 9 or found != pins:
        raise SystemExit(f"the code differs from VH06_PREREG.md's pins: {sorted(k for k in pins if found.get(k) != pins[k])}")
    if (er.YEAR.days, er.QUARTER.days, er.SAME_QUARTER.days, er.EARLY.days, er.EARNINGS_OVERDUE_CAP_SESSIONS) != \
            (364, 91, 45, 7, 20):
        raise SystemExit("the estimator's constants differ from VH06_PREREG.md")
    if (vh06.HOLD, vh06.WINDOW, vh06.INTERIM_WINDOW, vh06.HIT, vh06.HIT_5, vh06.SEED) != \
            (20, 21, 10, -0.10, -0.05, 20261013):
        raise SystemExit("the study's constants differ from VH06_PREREG.md")
    for source in CIK_SOURCES:  # the stock-to-CIK tables (F1)
        pin = re.search(re.escape(source.name) + r"`, SHA-256 `([0-9a-f]{64})`", text)
        if pin is None or hashlib.sha256(source.read_bytes()).hexdigest() != pin.group(1):
            raise SystemExit(f"the CIK table {source.name} differs from VH06_PREREG.md's pin")
    m = re.search(r"accept_check\.csv`, SHA-256 `([0-9a-f]{64})`", text)
    got = hashlib.sha256(ACCEPT.read_bytes()).hexdigest() if ACCEPT.exists() else "missing"
    if m is None or got != m.group(1):
        raise SystemExit(f"the filer classes ({ACCEPT.name}) differ from VH06_PREREG.md's pin")
    return got


def verdict_guard(out_dir: Path) -> None:
    """One VH-06 verdict run, ever: from a clean tree, written under docs/studies, and never when a VH-06 verdict file
    exists on disk or anywhere in the repo's history (as for VH-01 to VH-04)."""
    studies = (ROOT / "docs" / "studies").resolve()
    if studies not in [out_dir.resolve(), *out_dir.resolve().parents]:
        raise SystemExit(f"a verdict run writes under {studies}, not {out_dir}")
    done = sorted(ROOT.joinpath("docs").rglob("VH06_RESULT_VERDICT_*.md"))
    if done:
        raise SystemExit(f"a VH-06 verdict run already exists ({done[0].relative_to(ROOT)}): it is never repeated")
    if git("status", "--porcelain").strip():
        raise SystemExit("a verdict run needs a clean tree (commit or remove every change, untracked files included)")
    seen = [line for line in git("log", "--all", "--name-only", "--format=", "--", "docs").splitlines()
            if Path(line).name.startswith("VH06_RESULT_VERDICT_")]
    if seen:
        raise SystemExit(f"a VH-06 verdict run already exists ({seen[0]}): it is never repeated")


def git(*args: str) -> str:
    """A git answer for ROOT; a failed call stops the run, because no answer is not a clean answer (F3)."""
    try:
        return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"the verdict guard needs git's answer ({' '.join(args[:2])}): {exc}") from exc


def build(db: Path, sec_db: Path, start: str, end: str, batch: int = 200):  # type: ignore[no-untyped-def]
    """Every signal with VH-06's columns, the opens and dates the placebo needs, and the coverage counts."""
    cal = vh06.FastSessions(dt.date(1995, 1, 1), MarketCalendar().last_session)
    ciks = load_ciks()
    store = FundamentalsStore(str(sec_db), read_only=True)
    checked = store.time_shift_ciks()
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    ids = _ids(db, BROAD_VINTAGE)
    rel_cache: dict[int, vh06.Releases | None] = {}
    frames, opens, dates, n = [], [], [], 0
    for k in range(0, len(ids), batch):
        raw = load_panel(db, (s - pd.Timedelta(days=420)).date(), dt.date(2026, 12, 31), BROAD_VINTAGE, ids[k:k + batch])
        if raw.empty:
            continue
        f = add_features(split_series(raw))
        sess = pd.Series(sorted(f["session"].unique()))
        ends = set(sess[week_ends(sess)])
        rows: list[dict] = []
        for sid, g in f.groupby("security_id", sort=False):
            cik = ciks.get(sid.split("#")[0])
            if cik is not None and cik not in rel_cache:
                known = store.events(cik, "EARNINGS", vh06.FAR)
                rel_cache[cik] = (vh06.Releases.build(known, store.release_times(cik, "EARNINGS", vh06.FAR), cal)
                                  if known else None)
            r, o, d = vh06.stock_signals(g, s, e, ends, rel_cache.get(cik) if cik is not None else None, cal)
            for row in r:
                row["cik"] = cik
            rows += r
            opens += o
            dates += d
        frames.append(pd.DataFrame(rows))
        n += len(rows)
        print(f"{min(k + batch, len(ids))} of {len(ids)} stocks; {n:,} signals", flush=True)
    store.close()
    sig = vh06.add_returns(pd.concat(frames, ignore_index=True))
    used = {c for c in sig["cik"].dropna().astype(int) if rel_cache.get(c) is not None}
    base = sig["security_id"].str.split("#").str[0]
    never = sig["cik"].notna() & sig["cik"].map(lambda c: c is None or c != c or rel_cache.get(int(c)) is None)
    cover = {"stocks": base.nunique(), "no_cik": sorted(base[sig["cik"].isna()].unique()),
             "never": base[never].nunique(), "filers": len(used), "unchecked": sorted(used - checked)}
    return sig, np.vstack(opens), np.vstack(dates), cover


def week_diff(sig: pd.DataFrame, mask: pd.Series, col: str, control: str) -> list[float]:
    """Per signal week: the arm's mean over the signals it keeps minus the control's mean over every signal."""
    a = sig.groupby("week")[control].mean()
    b = sig[mask].groupby("week")[col].mean()
    j = pd.concat([b.rename("x"), a.rename("a")], axis=1, join="inner").dropna()
    return (j["x"] - j["a"]).tolist()


def judge(reduction: float, d10: float, d20: float) -> str:
    """VH06_PREREG.md's bars: PASS when the earnings-hit rate falls by 50% or more and the mean net return is at most
    10 bps lower, at 1× and 2× slippage; FAIL when it falls by less than 25% or the return is more than 30 bps lower."""
    if reduction < 0.25 or d10 < -0.0030:
        return "FAIL"
    if reduction >= 0.50 and d10 >= -0.0010:
        return "PASS" if d20 >= -0.0010 else "INCONCLUSIVE (fails at 2× slippage)"
    return "INCONCLUSIVE"


def bp(x: float) -> str:
    return "n/a" if x is None or np.isnan(x) else f"{x * 10_000:+.1f} bp"


def arms(sig: pd.DataFrame) -> dict[str, dict]:
    """Each arm's trades, rates and return difference against A."""
    every = pd.Series(True, index=sig.index)
    spec = {"A (control): every signal": (every, "hit", "hit5", "any", "net", "net_2x"),
            "B (blackout, 21 sessions)": (~sig["b"], "hit", "hit5", "any", "net", "net_2x"),
            "C (exit before)": (every, "c_hit", "c_hit5", "c_any", "c_net", "c_net_2x"),
            "B* (ceiling: actual dates, not tradable)": (~sig["actual_in"], "hit", "hit5", "any", "net", "net_2x"),
            "B10 (blackout, 10 sessions; secondary)": (~sig["b10"], "hit", "hit5", "any", "net", "net_2x"),
            "B, date unknown dropped (descriptive)": (~sig["b"] & ~sig["unknown"], "hit", "hit5", "any", "net", "net_2x")}
    base = sig["hit"].mean()
    base5 = sig["hit5"].mean()
    out = {}
    for name, (mask, hit, hit5, anyg, net, net2) in spec.items():
        kept = sig[mask]
        t = common.week_bootstrap(week_diff(sig, mask, net, "net"))
        r = common.week_bootstrap(week_diff(sig, mask, net2, "net_2x"))
        h5 = common.week_bootstrap(week_diff(sig.assign(h=sig[hit5].astype(float), a=sig["hit5"].astype(float)),
                                             mask, "h", "a"))
        out[name] = {"n": len(kept), "rate": kept[hit].mean(), "rate5": kept[hit5].mean(), "any": kept[anyg].mean(),
                     "mean": kept[net].mean(), "t": t, "r": r, "h5": h5,
                     "red": 1 - kept[hit].mean() / base if base else np.nan,
                     "red5": 1 - kept[hit5].mean() / base5 if base5 else np.nan}
    return out


def report(sig: pd.DataFrame, opens: np.ndarray, dates: np.ndarray, cover: dict, period: str, prov: str,
           spy_fwd: pd.Series) -> list[str]:
    start, end = common.PERIODS[period]
    res = arms(sig)
    lines = [f"# VH-06 earnings blackout: {period} period ({start} to {end})", "",
             f"Run {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} UTC by `scripts/run_vh06.py`. Pre-registration: "
             f"`docs/studies/{PREREG}` (SHA-256 {common.sha(PREREG)}); shared design `VH_COMMON.md` (SHA-256 "
             f"{common.sha('VH_COMMON.md')}). {prov}",
             f"{cover['stocks']:,} stocks ({sig['security_id'].nunique():,} series); {len(sig):,} eligible weekly "
             f"signals in {sig['week'].nunique():,} "
             f"weeks. Date unknown (no 8-K item 2.02 release public at the signal close): {sig['unknown'].mean():.1%} of "
             f"signals; stocks with no SEC CIK {len(cover['no_cik']):,} ({', '.join(cover['no_cik']) or 'none'}), "
             f"whose company never filed an 8-K item 2.02 release {cover['never']:,}; "
             f"filers with releases {cover['filers']:,}, of them without a time-shift check {len(cover['unchecked'])}.",
             common.CAVEAT, VH06_CAVEAT, "",
             "Earnings-hit: a 10%+ down opening gap at an actual reaction session in the hold (the 20 sessions after the "
             "entry, the last one the exit). Differences are per signal week (the arm's kept signals minus every "
             "signal), with 95% intervals from moving blocks of 4 weeks.", "",
             "| Arm | Trades | Earnings-hit rate | Reduction vs A | Any 10% gap | Mean net per trade | Difference vs A, "
             "95% interval | At 2× slippage |", "|---|---|---|---|---|---|---|---|"]
    for name, a in res.items():
        lines.append(f"| {name} | {a['n']:,} | {a['rate']:.2%} | {a['red']:.1%} | {a['any']:.2%} | "
                     f"{common.pct(a['mean'])} | {bp(a['t'].mean)} ({bp(a['t'].lo)} to {bp(a['t'].hi)}) | "
                     f"{bp(a['r'].mean)} |")
    pl = vh06.placebo(sig, opens, dates)
    pd_t = common.week_bootstrap(pl.assign(d=pl["p_net"] - pl["net"]).groupby("week")["d"].mean().tolist())
    cut = float((sig["c_off"] < vh06.HOLD).mean())
    c = res["C (exit before)"]
    lines += ["", f"C′ (placebo for C): {len(pl):,} signals with no actual or expected release in the hold, each sold "
                  f"at the open of a session drawn from C's early exits (seed {vh06.SEED}); C′ minus A per trade "
                  f"{bp(pd_t.mean)} ({bp(pd_t.lo)} to {bp(pd_t.hi)}). C shortens {cut:.1%} of trades, so holding fewer "
                  f"sessions alone accounts for about {bp(cut * pd_t.mean)}; C net of C′: {bp(c['t'].mean - cut * pd_t.mean)}."]
    for arm in ("B (blackout, 21 sessions)", "C (exit before)"):
        a = res[arm]
        v = judge(a["red"], a["t"].mean, a["r"].mean)
        lines += ["", f"{arm}: earnings-hit rate down {a['red']:.1%} (B* ceiling "
                      f"{res['B* (ceiling: actual dates, not tradable)']['red']:.1%}); mean net {bp(a['t'].mean)} "
                      f"against A ({bp(a['r'].mean)} at 2× slippage).",
                  common.label(v, period).replace("Primary verdict", f"Primary verdict, {arm.split(' ')[0]}")]
    b10, b = res["B10 (blackout, 10 sessions; secondary)"], res["B (blackout, 21 sessions)"]
    adj = common.holm([b10["t"].p_two_sided, b["h5"].p_two_sided])
    lines += ["", "Secondary analyses (Holm over the two tests; trial budget 3, spent: B, C and B10):",
              f"- B10, ADR-019's interim 10 sessions: earnings-hit rate down {b10['red']:.1%}, mean net {bp(b10['t'].mean)} "
              f"({bp(b10['t'].lo)} to {bp(b10['t'].hi)}), Holm p {adj[0]:.3f};",
              f"- the hit rate at a 5% gap: A {res['A (control): every signal']['rate5']:.2%}, B {b['rate5']:.2%} (down "
              f"{b['red5']:.1%}), C {c['rate5']:.2%} (down {c['red5']:.1%}); B minus A per week {b['h5'].mean:+.2%}, "
              f"Holm p {adj[1]:.3f};",
              f"- the share of date-unknown signals: {sig['unknown'].mean():.1%} (descriptive).",
              "", estimate_error(sig), "", common.control_line(sig, spy_fwd)]
    return lines


def estimate_error(sig: pd.DataFrame) -> str:
    """How far the estimated reaction session fell from the actual one (actual minus estimated, in sessions)."""
    k = sig[~sig["unknown"] & sig["err"].notna()]
    if k.empty:
        return "Estimate error: no signal with both an estimate and a later release."
    parts = [f"{src} {len(g):,}: median {g['err'].abs().median():.0f}, 90th percentile {g['err'].abs().quantile(0.9):.0f}"
             for src, g in k.groupby("source")]
    return (f"Estimate error, |actual − estimated| reaction session in sessions: all {len(k):,}: median "
            f"{k['err'].abs().median():.0f}, 90th percentile {k['err'].abs().quantile(0.9):.0f}; within one session "
            f"{(k['err'].abs() <= 1).mean():.1%}; by source: " + "; ".join(parts) + ".")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", type=Path, default=DATA / "broad.duckdb")
    ap.add_argument("--spy-db", type=Path, default=DATA / "bars.duckdb")
    ap.add_argument("--sec-db", type=Path, default=DATA / "fundamentals.duckdb")
    ap.add_argument("--period", choices=sorted(common.PERIODS), required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.period == "verdict":
        verdict_guard(args.out_dir)
    accept = check_pins()
    commit = git("rev-parse", "--short", "HEAD").strip()  # recorded before any data is read (F5)
    dirty = git("status", "--porcelain").strip()
    start, end = common.PERIODS[args.period]
    sig, opens, dates, cover = build(args.db, args.sec_db, start, end)
    if args.period == "verdict" and cover["unchecked"]:
        raise SystemExit(f"{len(cover['unchecked'])} filers have no time-shift check: run scripts/sec_accept_check.py")
    spy = add_features(load_panel(args.spy_db, dt.date(2005, 1, 1), dt.date(2026, 12, 31), BROAD_VINTAGE, ["ARCA:SPY"]))
    fwd = forward(spy, 20)
    spy_fwd = pd.Series((fwd["exit_open"] / fwd["entry_open"] - 1).to_numpy(), index=fwd["session"])
    cik_src = ", ".join(f"`{p.name}` (SHA-256 {hashlib.sha256(p.read_bytes()).hexdigest()[:16]}…)" for p in CIK_SOURCES)
    prov = (f"Code: commit `{commit}`{' (with uncommitted changes)' if dirty else ''}; stores: `{args.db.name}` and "
            f"`{args.spy_db.name}` (SPY) read at vintage {BROAD_VINTAGE.isoformat()}, `{args.sec_db.name}` with each "
            f"release public from its stored time; filer classes `{ACCEPT.name}` (SHA-256 {accept[:16]}…); CIKs from "
            f"{cik_src}; intervals: moving blocks of {common.BLOCK} weeks.")
    lines = report(sig, opens, dates, cover, args.period, prov, spy_fwd)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    path = args.out_dir / f"VH06_RESULT_{args.period.upper()}_{dt.datetime.now(dt.timezone.utc):%Y-%m-%d}.md"
    if path.exists():
        raise SystemExit(f"{path} exists: results are never overwritten; a re-run waits for a new day or a new name")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
