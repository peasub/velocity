#!/usr/bin/env python3
"""S08-P01: measure the controls every rule must beat, from the local bar store. Read-only apart from the report.

    .venv/bin/python scripts/run_baselines.py --out docs/studies/S08-P01_BASELINES_<today>.md
    .venv/bin/python scripts/run_baselines.py --bot-data-only --out docs/studies/S08-P01_BASELINES_SECTION4_RERUN_<today>.md

``--out`` is always a new dated file: an existing report is never overwritten (``S08-P01_BASELINES_2026-10-12.md``
and its re-runs stay as they were; PROTOCOL.md). ``--bot-data-only`` writes section 4 alone, as a re-run.

Universe: the US-tradable SI2601 names (docs/research/UNIVERSE_CHECK_2026-10-12.csv), with SPY as the
benchmark, SPY and sector ETFs for buy-and-hold, and the BOT DATA runs. Section 4 reads the archived runs the one
point-in-time way (``FileResearchProvider`` with ``history.published`` from the Drive listing): each run feeds the
first close at or after the later of its Drive time and its own generated time (``history.first_decision``), and
only a run the provider serves at that close counts (Juno's S06-P04 review, must-fix 2 and O1).
Bars are IBKR TRADES: split-adjusted, not dividend-adjusted, so every return here is a price return.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import math
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from velocity.data.calendar import MarketCalendar  # noqa: E402
from velocity.data.store import BarStore  # noqa: E402
from velocity.research import drive_match as dm  # noqa: E402
from velocity.research import history as hist  # noqa: E402
from velocity.research.provider import FileResearchProvider, securities_from_universe  # noqa: E402
from velocity.studies.baselines import SPLIT_BASIS_CAVEAT, Outcome, control, every_day, summarise  # noqa: E402

HORIZONS = (5, 10, 20, 60)
BOT_HORIZONS = (5, 10)  # section 4, as in the 2026-10-12 report
ETFS = ["ARCA:SPY", "NASDAQ:QQQ", "ARCA:IWM", "ARCA:XLB", "ARCA:XLC", "ARCA:XLE", "ARCA:XLF", "ARCA:XLI",
        "ARCA:XLK", "ARCA:XLP", "ARCA:XLRE", "ARCA:XLU", "ARCA:XLV", "ARCA:XLY"]
VINTAGE = dt.datetime(2026, 10, 13, tzinfo=dt.timezone.utc)  # the data as loaded on 2026-10-12
START, END = dt.date(2006, 1, 1), dt.date(2026, 10, 9)
UNIVERSE = ROOT / "docs/research/UNIVERSE_CHECK_2026-10-12.csv"
MANIFEST = ROOT / "docs/research/botdata/DRIVE_MANIFEST_2026-11-12.json"  # adds modified_time (S06-P09)
ARCHIVE = Path.home() / "velocity-data" / "botdata" / "archive"


def pct(x: float | None, digits: int = 2) -> str:
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:.{digits}f}%"


def buy_and_hold(bars) -> tuple[float, float, float]:
    """Price CAGR, annualised volatility of daily closes, and the worst peak-to-trough drop."""
    closes = [float(b.close) for b in bars]
    years = (bars[-1].session - bars[0].session).days / 365.25
    cagr = (closes[-1] / closes[0]) ** (1 / years) - 1
    rets = [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))]
    vol = statistics.pstdev(rets) * math.sqrt(252)
    peak, worst = closes[0], 0.0
    for c in closes:
        peak = max(peak, c)
        worst = min(worst, c / peak - 1)
    return cagr, vol, worst


# --------------------------------------------------------------------------- section 4: the BOT DATA runs


@dataclass(frozen=True)
class RunSignal:
    """One listed run and the close it can feed (Juno's S06-P04 review, must-fix 2 and O1)."""

    row: hist.HistoryRow
    decision: dt.date  # history.first_decision(known_at, calendar, generated_at): the first close the run can feed
    served: bool  # FileResearchProvider.candidates gives it at that close
    security_id: str | None  # the US listing the provider maps a served run to (ADR-009); None: no US listing
    why: str  # "served", or the reason it is not traded


@dataclass(frozen=True)
class BotDataRuns:
    signals: list[RunSignal]
    excluded: list[hist.Excluded]  # listed entries that give no run (history), with the reason
    matches: list[dm.Match]  # each listed entry tied to an archived file (listed = matched + unmatched)
    problems: list[str]  # anything that kept a file from its Drive time or its listing


def bot_data_signals(files: Sequence[Mapping[str, Any]], archive: Path, calendar: MarketCalendar,
                     universe: Iterable[Mapping[str, str]]) -> BotDataRuns:
    """Every listed run with the first close it can feed and whether the provider serves it there.

    The point-in-time path only (README "Rules for using it"): Drive times from ``history.published`` (the later of
    ``createdTime`` and a listed ``modified_time``, for the listed bytes only), the files read by
    ``FileResearchProvider`` with them, the run's own generated time from its content, ``history.first_decision`` for
    the close, and ``candidates`` at that close for what a decision could use: a run that is rejected, a clock error,
    a superseded same-day rerun or stale is not served and gets no trade. Never the close before the upload."""
    archive = Path(archive)
    if not archive.is_dir():  # never a section that silently read nothing
        raise FileNotFoundError(f"no BOT DATA archive at {archive}")
    universe = list(universe)
    unusable: list[hist.Excluded] = []
    published = hist.published(files, unusable)
    reports = FileResearchProvider(archive, published=published).scan()
    provider = FileResearchProvider(archive, published=published,  # a run with no US listing: its row says why
                                    securities=securities_from_universe(universe, reports))
    by_name = {r.file_name: r for r in reports}
    undated = [str(e["name"]) for e in files if str(e["name"]) not in by_name
               and ((archive / str(e["name"])).exists() or (archive / str(e["name"])).is_symlink())]
    excluded: list[hist.Excluded] = []
    rows = hist.history(files, by_name, excluded, undated)
    status = {r.get("symbol"): r.get("status") for r in universe}
    signals = []
    for row in rows:
        day = hist.first_decision(row.known_at, calendar, row.generated_at)
        served = {c.file_name: c for c in provider.candidates(calendar.close_utc(day))}
        found = served.get(row.file_name)
        if found is not None and found.security_id is not None:
            signals.append(RunSignal(row, day, True, found.security_id, "served"))
        elif found is not None:
            why = ("not US-tradable (D1)" if status.get(row.ticker) not in (None, "US")
                   else "no US listing matched by company name (ADR-009)")
            signals.append(RunSignal(row, day, True, None, why))
        else:
            signals.append(RunSignal(row, day, False, None, _not_served(row, provider, served)))
    matches, match_problems = dm.match_archive(files, archive, calendar)
    problems = [f"{u.file_name}: {u.detail}" for u in unusable] + match_problems + provider.problems
    return BotDataRuns(signals, excluded, matches, problems)


def _not_served(row: hist.HistoryRow, provider: FileResearchProvider, served: Mapping[str, Any]) -> str:
    """Why the provider does not serve ``row`` at its first decision (it asked ``candidates`` there last)."""
    if row.ok is None:
        return "not read: not in the archive"
    if not row.ok:
        return f"rejected by the contract ({' '.join(row.errors) or 'error'})"
    aside = next((r for r in provider.set_aside if r.file_name == row.file_name), None)
    if aside is not None:
        active = [c for c in served.values() if c.ticker == row.ticker and c.framework == row.framework]
        later = f": {active[0].ticker} generated {active[0].generated_at:%H:%MZ} is active" if active else ""
        codes = " ".join(sorted({i.code for i in aside.issues if i.code in ("SUPERSEDED", "DUPLICATE", "TIE")}))
        return f"set aside at that close ({codes or 'not active'}{later})"
    return "not served at that close (stale or not active)"


def bot_data_section(runs: BotDataRuns, stocks: Mapping[str, Sequence], spy: Sequence, calendar: MarketCalendar,
                     bars_end: dt.date) -> list[str]:
    """Section 4: the control on the served runs, one row per listed run and one value per stock."""
    sig = runs.signals
    matched = sum(1 for m in runs.matches if m.matched)
    by_status: dict[str, int] = {}
    for m in runs.matches:
        by_status[m.status] = by_status.get(m.status, 0) + 1
    from_counts: dict[str, int] = {}
    for s in sig:
        from_counts[s.row.known_from] = from_counts.get(s.row.known_from, 0) + 1
    traded = [s for s in sig if s.served and s.security_id is not None]
    outcomes: dict[tuple[str, int], Outcome | None] = {}
    for s in traded:
        for h in BOT_HORIZONS:
            if s.security_id in stocks:
                found = control(stocks[s.security_id], [s.decision], h, benchmark=spy)
                outcomes[(s.row.file_name, h)] = found[0] if found else None
            else:
                outcomes[(s.row.file_name, h)] = None
    not_us = [s for s in sig if s.served and s.security_id is None]
    aside = [s for s in sig if not s.served]
    lines = ["## 4. The control on the BOT DATA runs (descriptive only)", "",
             "- **Signal:** the first close at or after the later of the run's Drive time and its own generated time "
             "(`history.first_decision(known_at, calendar, generated_at)`): the engine decides at each close, so a run "
             "that reached Drive during a session feeds that day's close, and one that came after the close, overnight "
             "or at a weekend feeds the next session's close. Never the close before the run existed.",
             "- **Drive time:** the later of Drive's `createdTime` and the listed `modified_time` "
             "(`history.published`), applied only to a file of the listed size. Generated time: the run's content "
             "(`generated_at_utc`), not its file name.",
             "- **Which runs:** only a run that `FileResearchProvider.candidates` serves at that close: contract ok, "
             "no clock error, fresh, and the active run of its company (a superseded same-day rerun is set aside).",
             "- **Trade:** buy at the next session's open, sell at the open H sessions later, net of costs. Excess: "
             "minus SPY over the same opens.",
             f"- **Counts:** listed {len(runs.matches)} = matched {matched} + unmatched {len(runs.matches) - matched} "
             f"to the archive ({', '.join(f'{k} {v}' for k, v in sorted(by_status.items()))}) = {len(sig)} runs + "
             f"{len(runs.excluded)} excluded. Drive time from: "
             f"{', '.join(f'{k} {v}' for k, v in sorted(from_counts.items()))}. "
             f"Read {sum(1 for s in sig if s.row.ok is not None)}, rejected {sum(1 for s in sig if s.row.ok is False)}, "
             f"clock errors {sum(1 for s in sig if 'CLOCK_ERROR' in s.row.flags)}.",
             f"- **Served at the first decision:** {sum(1 for s in sig if s.served)} of {len(sig)} runs; not served "
             f"{len(aside)}. Served without a US listing: {len(not_us)} runs of "
             f"{len({s.row.ticker for s in not_us})} stocks. **Traded: {len(traded)} runs of "
             f"{len({s.security_id for s in traded})} US stocks** (the independent unit is the stock, not the file).",
             f"- **Bars end {bars_end}**, so a signal needs H + 1 later sessions in the store; the others are "
             "\"not yet\".", ""]
    for item in runs.excluded:
        lines.append(f"- Excluded: {item.file_name}: {item.reason} ({item.detail})")
    for problem in runs.problems:
        lines.append(f"- Problem: {problem}")
    if runs.excluded or runs.problems:
        lines.append("")
    lines += ["| Run (generated, UTC) | Known (New York) | Drive time | Signal close | Entry open | Status | "
              "H=5 net | H=5 excess vs SPY | H=10 net | H=10 excess vs SPY |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for s in sig:
        r = s.row
        known_ny = r.known_at.astimezone(hist.NEW_YORK)
        cells = [f"{r.ticker} {r.generated_at:%Y-%m-%d %H:%M:%S}Z", f"{known_ny:%Y-%m-%d %H:%M:%S}",
                 r.known_from.replace("drive_", ""), str(s.decision),
                 str(calendar.next_session(s.decision)) if s.served and s.security_id else "", s.why]
        if s.served and s.security_id is not None:
            for h in BOT_HORIZONS:
                o = outcomes[(r.file_name, h)]
                cells += [pct(o.net), pct(o.excess)] if o else ["not yet", ""]
        else:
            cells += ["", "", "", ""]
        lines.append("| " + " | ".join(cells) + " |")

    lines += ["", "### Per stock (the independent unit)", "",
              "One value per stock: the mean over its served runs that have an outcome (runs of one stock overlap in "
              "time, so they are not independent).", "",
              "| Stock | Served runs | Signal closes | H=5 net | H=5 excess vs SPY | H=10 net | H=10 excess vs SPY |",
              "|---|---|---|---|---|---|---|"]
    per_stock: dict[int, list[tuple[float, float | None]]] = {h: [] for h in BOT_HORIZONS}
    weeks: dict[int, set[str]] = {h: set() for h in BOT_HORIZONS}
    for sid in sorted({s.security_id for s in traded}):
        mine = [s for s in traded if s.security_id == sid]
        cells = [sid, str(len(mine)), ", ".join(str(s.decision) for s in mine)]
        for h in BOT_HORIZONS:
            got = [o for s in mine if (o := outcomes[(s.row.file_name, h)]) is not None]
            if got:
                net = statistics.fmean(o.net for o in got)
                ex = [o.excess for o in got if o.excess is not None]
                excess = statistics.fmean(ex) if ex else None
                per_stock[h].append((net, excess))
                weeks[h] |= {o.week for o in got}
                runs_note = "" if len(got) == len(mine) else f" ({len(got)} of {len(mine)} runs)"
                cells += [pct(net) + runs_note, pct(excess)]
            else:
                cells += ["not yet", ""]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    n_stocks = len({s.security_id for s in traded})
    for h in BOT_HORIZONS:
        vals = per_stock[h]
        if not vals:
            lines.append(f"- **H={h}:** 0 of {n_stocks} stocks have an outcome yet.")
            continue
        nets = [v[0] for v in vals]
        excess = [v[1] for v in vals if v[1] is not None]
        lines.append(
            f"- **H={h}:** {len(vals)} of {n_stocks} stocks have an outcome, entered in {len(weeks[h])} week(s) "
            f"({', '.join(sorted(weeks[h]))}). Mean of the stock values: net {pct(statistics.fmean(nets))}, excess "
            f"{pct(statistics.fmean(excess) if excess else None)}; median excess "
            f"{pct(statistics.median(excess) if excess else None)}; excess above 0 for {sum(1 for x in excess if x > 0)} "
            f"of {len(excess)}. No interval: every stock shares the market move of those few weeks, so neither "
            "resampling stocks nor weeks gives an honest one.")
    return lines


# --------------------------------------------------------------------------- provenance


def shown(path: Path) -> str:
    """A path as the report shows it: from the repo or the home folder, never with a user name."""
    path = Path(path).expanduser().absolute()
    if path.is_relative_to(ROOT):
        return str(path.relative_to(ROOT))
    return f"~/{path.relative_to(Path.home())}" if path.is_relative_to(Path.home()) else str(path)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def code_version() -> str:
    """The commit, and whether the code that makes the report differs from it (read-only git calls)."""
    def git(*args: str) -> str:
        try:
            return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True,
                                  timeout=30).stdout
        except (OSError, subprocess.SubprocessError):
            return ""
    head = git("rev-parse", "--short", "HEAD").strip() or "unknown"
    dirty = git("status", "--porcelain", "--", "scripts/run_baselines.py", "velocity")
    changed = sorted({line[3:] for line in dirty.splitlines() if len(line) > 3})  # "XY path": keep the leading space
    return f"{head}" + (f", with uncommitted changes to {', '.join(changed)}" if changed else " (clean)")


def read_store(db: Path, security_ids: Iterable[str]) -> tuple[str, dict[str, list]]:
    """The store's SHA-256 and each security's bars as known at ``VINTAGE``. The store is only read: DuckDB opens a
    file read-write, so the bars come from a copy in a temporary folder, checked against the store's SHA-256."""
    digest = sha256_of(db)
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "bars.duckdb"
        shutil.copyfile(db, copy)
        if sha256_of(copy) != digest:
            raise RuntimeError(f"the copy of {db} differs from it: was the store being written?")
        store = BarStore(str(copy))
        try:
            return digest, {sid: store.bars(sid, START, END, VINTAGE) for sid in security_ids}
        finally:
            store.close()


# --------------------------------------------------------------------------- the report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", type=Path, default=Path.home() / "velocity-data" / "bars.duckdb")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--bot-data-only", action="store_true", help="write section 4 alone, as a dated re-run")
    ap.add_argument("--manifest", type=Path, default=MANIFEST, help="the Drive listing of the BOT DATA runs")
    ap.add_argument("--archive", type=Path, default=ARCHIVE, help="the BOT DATA archive the mirror keeps")
    args = ap.parse_args(argv)
    if args.out.exists() or args.out.is_symlink():  # results are never overwritten (PROTOCOL.md)
        print(f"--out: {args.out} exists; write to a new dated file", file=sys.stderr)
        return 2
    if not args.archive.is_dir():
        print(f"--archive: no folder at {args.archive}", file=sys.stderr)
        return 2
    if not args.db.is_file():
        print(f"--db: no bar store at {args.db}", file=sys.stderr)
        return 2
    command = shlex.join([".venv/bin/python", "scripts/run_baselines.py",
                          *(sys.argv[1:] if argv is None else argv)])
    universe = list(csv.DictReader(UNIVERSE.open(encoding="utf-8")))
    names = [r["security_id"] for r in universe if r["status"] == "US"]
    db_sha, bars = read_store(args.db, ["ARCA:SPY", *names, *([] if args.bot_data_only else ETFS)])
    spy, stocks = bars["ARCA:SPY"], {sid: bars[sid] for sid in names}
    cal = MarketCalendar("XNYS")
    files = hist.load_manifest(args.manifest)
    runs = bot_data_signals(files, args.archive, cal, universe)
    bars_end = max((series[-1].session for series in stocks.values() if series), default=END)

    data = ["**Data:**",
            "- IBKR daily TRADES bars: split-adjusted, **not dividend-adjusted**, so these are price returns.",
            f"- Price basis: {SPLIT_BASIS_CAVEAT}",
            "- Costs: IBKR Fixed plus 10 bps slippage a side (`velocity/engine/costs.py`), on USD 10,000 a trade.",
            "- Benchmark: SPY over the same opens, before costs."]
    if args.bot_data_only:
        lines = ["# S08-P01 section 4, re-run: the control on the BOT DATA runs from each run's first decision", "",
                 "**Authors:** 📊 Quinn (quant), Dream Team. Generated by `scripts/run_baselines.py --bot-data-only`.",
                 "",
                 "**A re-run, not an edit:** section 4 of `docs/studies/S08-P01_BASELINES_2026-10-12.md` stays as it "
                 "was (PROTOCOL.md: results are never overwritten). That section took the last close before each "
                 "upload, which bought before 4 of the 16 runs existed (Juno's S06-P04 review, must-fix 2 and O1).",
                 "",
                 "**Provenance:**",
                 f"- Command: `{command}`",
                 f"- Code: commit {code_version()}",
                 f"- Generated: {dt.datetime.now(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ}",
                 f"- Bars: `{shown(args.db)}` (SHA-256 `{db_sha}`), as known at {VINTAGE:%Y-%m-%dT%H:%MZ}, sessions "
                 f"{START} to {END}; the last bar is {bars_end}",
                 f"- Drive listing: `{shown(args.manifest)}` (SHA-256 `{sha256_of(args.manifest)}`)",
                 f"- Runs: the BOT DATA archive (`{shown(args.archive)}`), read through `FileResearchProvider`; "
                 "universe `docs/research/UNIVERSE_CHECK_2026-10-12.csv`.", ""] + data + [""]
        lines += ["**Read this first: a tiny, hand-picked sample (selection and survivorship bias).**",
                  "- Every run was asked for by the operator (RI-5), on stocks picked in 2026 that still trade: not a "
                  "random or rules-based sample, and free data has no delisted stocks.",
                  "- A few weeks of signals for a handful of stocks: far too few to judge anything. Descriptive only; "
                  "no hypothesis is tested here.", ""]
    else:
        lines = ["# S08-P01 baselines: the controls every rule must beat", "",
                 "**Authors:** 📊 Quinn (quant) with 🔧 Kai, Dream Team. Generated by `scripts/run_baselines.py` from the local bar store.",
                 ""] + data + ["- Intervals: 95%, resampling whole entry weeks (`resources/stats`).", ""]
        lines += ["**Read this first: the 23-name universe is biased (survivorship and hindsight).**",
                  "- These are stocks the operator picked in 2026, and every one still trades.",
                  "- Their 20-year history therefore looks better than a fair universe would.",
                  "- These numbers are a **baseline to compare rules against within the same universe**. They are not evidence of an edge.",
                  "- An edge test needs a broad, rules-based universe (S08-P08) and the survivorship measure (S05-P08).", ""]

        lines += ["## 1. The unconditional control on the 23 names",
                  "",
                  "A signal on every session: buy at the next open, sell at the open H sessions later. Any rule's entries must beat this.",
                  "",
                  "| H (sessions) | Trades | Week clusters | Mean net | Median net | Hit rate | Mean excess vs SPY | 95% interval |",
                  "|---|---|---|---|---|---|---|---|"]
        pooled: dict[int, list[Outcome]] = {}
        for h in HORIZONS:
            out: list[Outcome] = []
            for series in stocks.values():
                out += control(series, every_day(series), h, benchmark=spy)
            pooled[h] = out
            s = summarise(out, n_boot=300)
            lines.append(f"| {h} | {s.n:,} | {s.clusters:,} | {pct(s.mean_net)} | {pct(s.median_net)} | {pct(s.hit_rate, 1)} | "
                         f"{pct(s.mean_excess)} | {pct(s.ci_excess[0])} to {pct(s.ci_excess[1])} |")

        lines += ["", "## 2. Per stock, H = 20 sessions", "", "| Stock | From | Trades | Mean net | Hit rate | Mean excess vs SPY |",
                  "|---|---|---|---|---|---|"]
        for sid, series in sorted(stocks.items()):
            out = [o for o in pooled[20] if o.security_id == sid]
            s = summarise(out, n_boot=1) if out else None
            if s:
                lines.append(f"| {sid} | {series[0].session} | {s.n:,} | {pct(s.mean_net)} | {pct(s.hit_rate, 1)} | {pct(s.mean_excess)} |")

        lines += ["", "## 3. Buy and hold: SPY and the sector ETFs (price only)", "",
                  "| ETF | From | CAGR | Volatility | Worst drop |", "|---|---|---|---|---|"]
        for sid in ETFS:
            if len(bars[sid]) > 250:
                cagr, vol, dd = buy_and_hold(bars[sid])
                lines.append(f"| {sid} | {bars[sid][0].session} | {pct(cagr)} | {pct(vol, 1)} | {pct(dd, 1)} |")
        lines.append("")

    lines += bot_data_section(runs, stocks, spy, cal, bars_end)
    if not args.bot_data_only:
        lines += ["", "## What this means (INFERRED)", "",
                  "- **The bar to clear:** a rule only helps if its entries beat section 1's row at the same horizon, net of costs, in the same universe.",
                  "- **Costs:** on USD 10,000 they take about 0.2–0.3% a round trip, which already rules out very short holds with small edges.",
                  "- **Bias:** the positive drift in section 1 is mostly the universe's hindsight, not skill (see the warning above).",
                  "- **Next:**",
                  "  - pre-register VH-01 to VH-04 against these controls (docs/studies/PROTOCOL.md);",
                  "  - build the broad universe (S08-P08)."]
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
