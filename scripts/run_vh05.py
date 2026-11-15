"""Run VH-05, does SI2601 pick better stocks? (S08-P06; docs/studies/VH05_PREREG.md and its dated Changes).

Read-only on the price store. No IBKR, no network, no orders.

    .venv/bin/python scripts/run_vh05.py append --run 2026-10-11 --engine "v2.3 + Validation Gate v1.1" \\
        --known-at 2026-10-11T23:59-07:00 --tickers LHX HII RTX LNG VG SRE ETN PWR VRT
    .venv/bin/python scripts/run_vh05.py report                      # the record: docs/studies, from a clean tree
    .venv/bin/python scripts/run_vh05.py report --out-dir <scratch>  # a dry run; it can never record a verdict

``report`` measures every run in VH05_RUNS.csv on the broad store (``vh05.measure``) and writes a new dated report,
never over an old one: ``VH05_RESULT_PROGRESS_<date>.md`` while the study is open, ``VH05_RESULT_VERDICT_<date>.md``
once a verdict is reached (PASS, FAIL, or INCONCLUSIVE at the 52-run look). A verdict is frozen: once a verdict report
exists on disk or in the repo's history, ``report`` refuses to run (Juno's S08-P06 review, R2-5; VH05_PREREG Changes,
2026-11-04 #2, "Reports"). A later vintage never re-decides it. The panel is cut at the latest session that 99% of
the universe file reaches, so a run whose exit lies beyond it stays pending instead of being measured on the stocks
that happened to load late (Juno's runner review, F1).

``append`` adds one weekly run (its 9 GEM picks, each in the broad universe file unless ``--allow-outside-universe``)
with its known time stated with a UTC offset (Changes, F8). Commit the file before the next ``report`` run: the record
is made from a clean tree.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import math
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Iterable, NamedTuple, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from velocity.data.bars import as_utc  # noqa: E402
from velocity.studies import vh05  # noqa: E402
from velocity.studies.panel import load_panel  # noqa: E402
from velocity.studies.vh import _ids  # noqa: E402

STUDIES = ROOT / "docs" / "studies"
RUNS_CSV = STUDIES / "VH05_RUNS.csv"
PREREG = STUDIES / "VH05_PREREG.md"
UNIVERSE = ROOT / "docs" / "research" / "BROAD_UNIVERSE_2026-10-12.csv"  # the broad store's universe (S08-P08)
DB = Path.home() / "velocity-data" / "broad.duckdb"
# The reviewed pre-registration with its second Changes entry (backlog S08-P06 note; Juno's round 2, R2-1). A run
# under any other text stops: a new dated entry needs a new review and a new pin here.
PREREG_SHA256 = "9a8ae1829f83d3a89a9646782a34e7acb9ca4cb0c6b3eda2a8cba201d53748c4"
HEADER = ("run", "engine", "known_at_local", "ticker")
PICKS_PER_RUN = 9  # the GEM blocks of a weekly tab (PREREG, "Picks")
LEAD_DAYS = 200  # calendar days loaded before the first run: ret60 needs 61 sessions, adv20 and vol20 need 20
BATCH = 500  # stocks per store read
# Share of the universe file the panel must hold: at its last session (the panel is cut at the latest session this
# share reaches) and on each run's signal session (among the stocks trading then). The 2026-10-14 store held 5,476 of
# 5,495 (99.7%, BROAD_COVERAGE_2026-10-14.md). The rebuild loads stocks one by one, each up to its own fetch day, and a
# verdict is frozen, so it must never come from a half-loaded or unevenly fresh store (Juno's runner review, F1).
# Owner Quinn; rollback: delete the checks.
MIN_COVERAGE = 0.99
PROGRESS, VERDICT = "VH05_RESULT_PROGRESS_", "VH05_RESULT_VERDICT_"
DECIDED_LINE, OPEN_LINE = "Study status: DECIDED", "Study status: OPEN"
# A run's known time is stated in Vancouver time (-07:00 or -08:00, whichever Vancouver uses that day; the law is
# UNVERIFIED, Juno's round 2 note) or in UTC. Anything else, +07:00 above all (a sign slip dating the run 14 hours
# early, so it could buy before the run existed), is refused.
KNOWN_OFFSETS = (dt.timedelta(hours=-7), dt.timedelta(hours=-8), dt.timedelta(0))
_STATED = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})")
_TICKER = re.compile(r"[A-Z][A-Z0-9.\-]{0,9}")
Git = Callable[..., str]


def git(*args: str) -> str:
    """git's answer for ROOT. A failed call stops the run, because no answer is not a clean answer."""
    try:
        return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"the runner needs git's answer ({' '.join(args[:2])}): {exc}") from exc


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stated_time(text: str, what: str, offsets: Sequence[dt.timedelta] | None = None) -> dt.datetime:
    """An ISO time that states its UTC offset, such as ``2026-10-11T23:59-07:00`` or ``2026-10-12T06:59Z``. A naive
    time (read in the machine's zone), a date alone, a zone name or an abbreviation is refused, and so is an offset
    outside ``offsets`` when given."""
    raw = text.strip()
    if not _STATED.fullmatch(raw):
        raise ValueError(f"{what} {text!r} must state its UTC offset, as 2026-10-11T23:59-07:00 or 2026-10-12T06:59Z")
    when = dt.datetime.fromisoformat(raw)
    if offsets is not None and when.utcoffset() not in offsets:
        raise ValueError(f"{what} {raw!r}: a run's known time is stated in Vancouver time (-07:00 or -08:00, the "
                         f"offset Vancouver uses that day) or in UTC (Z or +00:00); any other offset is refused as "
                         f"ambiguous")
    return when


# ---------------------------------------------------------------- append a weekly run

def universe_tickers(universe: Path = UNIVERSE) -> set[str]:
    """The tickers of the universe file, read as ``vh05`` matches a pick to the store (``ticker_key``)."""
    with universe.open(encoding="utf-8") as f:
        return {vh05.ticker_key(row["security_id"]) for row in csv.DictReader(f)}


def append_run(csv_path: Path, run: dt.date, engine: str, known_at: str, tickers: Iterable[str],
               now: dt.datetime, *, universe: Path = UNIVERSE, allow_outside: bool = False) -> list[list[str]]:
    """Append one weekly run to ``csv_path`` and return the rows written. Nothing is written when anything is wrong:
    a known time without a stated offset or with another offset, one before the run date or after ``now``, an engine
    label that contradicts the run date, a run not after the file's last run (runs are appended in order, once),
    picks that are not ``PICKS_PER_RUN`` distinct tickers, or a ticker outside the universe file (a typo would be a
    pick with no bars) unless ``allow_outside``: a real pick outside the universe is recorded and then listed as
    left out. The whole new file must pass ``vh05.load_runs`` before it replaces the old one."""
    known = stated_time(known_at, "--known-at", KNOWN_OFFSETS)
    if known.date() < run:
        raise ValueError(f"the known time {known.isoformat()} is before the run date {run}")
    if known > as_utc(now, "now"):
        raise ValueError(f"the known time {known.isoformat()} is in the future: a run is appended once it has arrived")
    label = engine.strip()  # one that contradicts the run date is refused by the whole-file check below
    picks = [t.strip().upper() for t in tickers if t.strip()]
    bad = [t for t in picks if not _TICKER.fullmatch(t)]
    if bad:
        raise ValueError(f"not a ticker: {bad}")
    if len(picks) != PICKS_PER_RUN or len(set(picks)) != len(picks):
        raise ValueError(f"a weekly run has {PICKS_PER_RUN} distinct picks (its GEM blocks); got {picks}")
    outside = sorted(set(picks) - universe_tickers(universe))
    if outside and not allow_outside:
        raise ValueError(f"not in the broad universe file {universe.name}: {outside} (a typo? a real pick outside it "
                         f"needs --allow-outside-universe, and is then listed as left out)")
    text = csv_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or tuple(lines[0].split(",")) != HEADER:
        raise ValueError(f"{csv_path}: the header is not {','.join(HEADER)}")
    if len(lines) > 1:
        last = vh05.load_runs(csv_path)["run"].max().date()
        if run <= last:
            raise ValueError(f"run {run} is not after the file's last run ({last}): runs are appended in order, once")
    rows = [[run.isoformat(), label, known_at.strip(), t] for t in picks]
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    new = (text if text.endswith("\n") else text + "\n") + out.getvalue()
    fd, tmp = tempfile.mkstemp(dir=csv_path.parent, prefix=".vh05_runs_", suffix=".csv")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(new)
            f.flush()
            os.fsync(f.fileno())
        vh05.load_runs(tmp)
        os.replace(tmp, csv_path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return rows


# ---------------------------------------------------------------- the guards

def check_prereg(path: Path = PREREG, pin: str = PREREG_SHA256) -> str:
    """Stop unless the pre-registration is the reviewed text."""
    got = sha256(path)
    if got != pin:
        raise SystemExit(f"{path.name} hashes to {got}, not the reviewed {pin}: a run follows the reviewed text only")
    return got


def decided_reports(studies: Path, history: Iterable[str]) -> list[str]:
    """Every VH-05 verdict report: by name on disk under ``studies`` or in ``history`` (the paths git has seen), or on
    disk by its status line (a renamed verdict report)."""
    found = [str(p) for p in sorted(studies.rglob(f"{VERDICT}*.md"))]
    found += [str(p) for p in sorted(studies.rglob("VH05_RESULT_*.md"))
              if str(p) not in found and DECIDED_LINE in p.read_text(encoding="utf-8")]
    return found + [line for line in history if Path(line).name.startswith(VERDICT)]


def is_decided(summary: vh05.Summary) -> bool:
    """PASS or FAIL, or any decision once the study has reached its last look (52 runs): INCONCLUSIVE there is final.
    INCONCLUSIVE at 26 runs is not: the study continues."""
    return summary.decision in (vh05.PASS, vh05.FAIL) or summary.n_runs >= vh05.LOOKS[-1]


def under(path: Path, root: Path) -> bool:
    resolved = path.resolve()
    return root.resolve() in (resolved, *resolved.parents)


def universe_ids(universe: Path = UNIVERSE) -> set[str]:
    with universe.open(encoding="utf-8") as f:
        return {row["security_id"] for row in csv.DictReader(f)}


def panel_cut(bars: pd.DataFrame, listed: set[str]) -> tuple[pd.Timestamp, int]:
    """(the latest session that at least ``MIN_COVERAGE`` of the ``listed`` stocks reach, how many reach it). A stock
    reaches a session when its last bar read is on or after it. Bars after the cut are dropped, so a run whose exit
    lies beyond it stays pending (Juno's runner review, F1). Refused when too few stocks have a bar at all: a
    half-loaded store."""
    last = bars.loc[bars["security_id"].isin(listed)].groupby("security_id")["session"].max()
    need = math.ceil(MIN_COVERAGE * len(listed) - 1e-9)
    if not listed or len(last) < need:
        raise SystemExit(f"the store holds bars for {len(last):,} of {len(listed):,} universe stocks, below "
                         f"{MIN_COVERAGE:.0%}: a report never comes from a half-loaded store")
    cut = pd.Timestamp(last.sort_values(ascending=False).iloc[need - 1])
    return cut, int((last >= cut).sum())


def signal_coverage(bars: pd.DataFrame, listed: set[str], signals: Iterable[pd.Timestamp]) -> dict[pd.Timestamp,
                                                                                                    tuple[int, int]]:
    """For each signal session: (``listed`` stocks with a bar on it, ``listed`` stocks trading then, that is with a
    bar on or before it and one on or after it). A hole there thins the control pool (F1)."""
    own = bars.loc[bars["security_id"].isin(listed), ["security_id", "session"]]
    span = own.groupby("security_id")["session"].agg(["min", "max"])
    on = own["session"].value_counts()
    return {s: (int(on.get(s, 0)), int(((span["min"] <= s) & (span["max"] >= s)).sum())) for s in signals}


def load_bars(db: Path, start: dt.date, end: dt.date, vintage: dt.datetime, batch: int = BATCH) -> pd.DataFrame:
    """The broad store's daily bars from ``start`` to ``end``, the newest version known at ``vintage``, one id per
    IBKR contract (``vh._ids``, which refuses a vintage that hides a stock loaded after it)."""
    ids = _ids(db, vintage)
    frames = [load_panel(db, start, end, vintage, ids[k:k + batch]) for k in range(0, len(ids), batch)]
    frames = [f for f in frames if not f.empty]
    if not frames:
        raise SystemExit(f"{db.name} has no bars from {start} to {end} known at {vintage.isoformat()}")
    return pd.concat(frames, ignore_index=True)


# ---------------------------------------------------------------- the report

class Provenance(NamedTuple):
    """Where a report came from: the code and the texts (fixed before any data is read), then the data read."""
    commit: str
    dirty: bool
    prereg_sha: str
    runs_name: str
    runs_sha: str
    db_name: str
    vintage: dt.datetime
    newest: pd.Timestamp
    store_last: pd.Timestamp
    first: pd.Timestamp
    cut: pd.Timestamp
    reached: int
    universe: int
    stocks: int
    bars: int


def pct(x: float | None) -> str:
    return "n/a" if x is None or not math.isfinite(float(x)) else f"{float(x) * 100:+.2f}%"


def pval(p: float | None) -> str:
    return "n/a" if p is None or not math.isfinite(float(p)) else f"{float(p):.4f}"


def day(ts: object) -> str:
    return "" if ts is None or pd.isna(ts) else f"{pd.Timestamp(ts):%Y-%m-%d}"


def run_status(row: pd.Series) -> str:
    if row[f"matured{vh05.H_PRIMARY}"] and pd.notna(row[f"d{vh05.H_PRIMARY}"]):
        return "measured"
    return "pending" if row["pending"] else "unmeasured"


def status_line(s: vh05.Summary) -> str:
    if not is_decided(s):
        return f"**{OPEN_LINE}** ({s.decision}): a later report may decide it under the registered rules."
    at = f"at run {s.decided_at}" if s.decided_at else f"at the {vh05.LOOKS[-1]}-run look, final"
    return f"**{DECIDED_LINE}** ({s.decision} {at}): frozen; the runner never recomputes it."


def render(runs: pd.DataFrame, s: vh05.Summary, prov: Provenance, now: dt.datetime,
           signals: dict[pd.Timestamp, tuple[int, int]]) -> list[str]:
    """The report's lines. Every number is read from ``vh05.measure``'s output, never recomputed here."""
    kind = "Verdict" if is_decided(s) else "Progress"
    families = runs["family"].value_counts()
    h = vh05.H_PRIMARY
    lines = [
        f"# VH-05, does SI2601 pick better stocks? {kind} report, {now:%Y-%m-%d}", "",
        f"Run {now:%Y-%m-%d %H:%M} UTC by `scripts/run_vh05.py` (`velocity/studies/vh05.py`). Pre-registration "
        f"`docs/studies/VH05_PREREG.md`, SHA-256 `{prov.prereg_sha}`; picks `{prov.runs_name}`, SHA-256 "
        f"`{prov.runs_sha}`. Research, not investment advice.", "",
        f"- **Code:** commit `{prov.commit}`{' (with uncommitted changes)' if prov.dirty else ''}.",
        f"- **Data vintage:** `{prov.db_name}` read-only, bar versions known by {prov.vintage.isoformat()}; the newest "
        f"bar read was known at {prov.newest.isoformat()}; the store's last session {day(prov.store_last)}.",
        f"- **Panel cut at {day(prov.cut)}:** the latest session that {prov.reached:,} of the universe file's "
        f"{prov.universe:,} stocks reach ({prov.reached / prov.universe:.1%}; at least {MIN_COVERAGE:.0%} needed); a "
        f"run whose exit lies after it stays pending. Sessions {day(prov.first)} to {day(prov.cut)}; {prov.stocks:,} "
        f"stocks, {prov.bars:,} bars.",
        f"- **Weekly runs:** {len(runs)} in the picks file ({families.get(vh05.FAMILY_PRIMARY, 0)} v2.3+, "
        f"{families.get(vh05.FAMILY_OLD, 0)} v2.1). v2.3+ measured at H = {h}: {s.n_runs} (the first look needs "
        f"{s.n_required}; the study ends at {vh05.LOOKS[-1]}); pending: {s.n_pending}; unmeasured for good: "
        f"{s.n_unmeasured}.", "",
        status_line(s), "",
        s.verdict_line(), "",
        f"## Primary: H = {h}, v2.3+ runs ({s.primary.weeks} behind the decision)", "",
        "| Series | Runs | Mean d | 95% EWC interval (descriptive) | One-sided p of mean d <= 0 |",
        "|---|---|---|---|---|"]
    for name, t in (("d: picks minus their matched controls, 10 bps a side", s.primary),
                    ("d at 2x: picks at 20 bps a side, controls at 10 bps", s.robust)):
        lines.append(f"| {name} | {t.weeks} | {pct(t.mean)} | {pct(t.lo)} to {pct(t.hi)} | {pval(t.p_greater)} |")
    looks = " and ".join(f"{vh05.LOOK_ALPHA[n]} at {n} runs" for n in vh05.LOOKS)
    lines += ["", f"A look passes when both one-sided p are below its level ({looks}); it fails when mean d <= 0. "
                  "Between looks only the monitor can decide, so reading this report does not inflate errors "
                  "(VH05_PREREG Changes, 2026-11-04 #2).", "",
              f"## Sequential monitor (anytime-valid; alpha {vh05.MONITOR_ALPHA} split over the two sides; d clipped "
              f"to [{vh05.MONITOR_LO:+.2f}, {vh05.MONITOR_HI:+.2f}])", "",
              "| Side | Runs read | Peak e-value | Bound | Crossed |", "|---|---|---|---|---|"]
    for name, m, e, flag in (("Harm, every run", s.monitor, "e_harm", "harm"),
                             ("Benefit, non-overlapping holds", s.monitor_benefit, "e_benefit", "benefit"),
                             ("Benefit at 2x, the same runs", s.monitor_benefit_2x, "e_benefit", "benefit")):
        lines.append(f"| {name} | {m['n']} | {m[e]} | {m['threshold']} | {'yes' if m[flag] else 'no'} |")
    lines += ["", "## Secondary analyses (Holm over the three registered; never a basis for PASS)", "",
              "| Analysis | Runs | Mean d | Two-sided p | Holm p | Note |", "|---|---|---|---|---|---|"]
    for sec in s.secondaries:
        lines.append(f"| {sec.name} | {sec.test.weeks} | {pct(sec.test.mean)} | {pval(sec.test.p_two_sided)} | "
                     f"{pval(sec.holm_p)} | {sec.note} |")
    lines += ["", "## v2.1 runs (descriptive, no verdict)", "",
              f"{s.v21.weeks} runs, mean d {pct(s.v21.mean)} at H = {h}, 95% EWC interval {pct(s.v21.lo)} to "
              f"{pct(s.v21.hi)}.", "", "## Each run", "",
              f"| Run | Engine | Known (UTC) | Signal | Entry | Exit, H = {h} | Status | Picks used | d{h} | "
              f"d{h} at 2x | d5 | d60 | Widened | Ineligible picks | Stocks on the signal session |", "|---" * 15 + "|"]
    for _, r in runs.sort_values("run").iterrows():
        on, trading = signals.get(r["signal"], (None, None))
        lines.append(f"| {day(r['run'])} | {r['engine']} | {pd.Timestamp(r['known_at']):%Y-%m-%d %H:%M} | "
                     f"{day(r['signal'])} | {day(r['entry'])} | {day(r[f'exit{h}'])} | {run_status(r)} | "
                     f"{r['n_used']} of {r['n_picks']} | {pct(r[f'd{h}'])} | {pct(r[f'd{h}_2x'])} | {pct(r['d5'])} | "
                     f"{pct(r['d60'])} | {r['n_widened']} | {r['n_ineligible']} | "
                     f"{'' if on is None else f'{on:,} of {trading:,}'} |")
    left = [f"- {day(r['run'])}: " + "; ".join([*r["unmatched"], *r["no_result"]])
            for _, r in runs.sort_values("run").iterrows() if len(r["unmatched"]) or len(r["no_result"])]
    lines += ["", "## Picks left out", "", *(left or ["None."]), "", "## Matched controls (audit)", ""]
    for _, r in runs.sort_values("run").iterrows():
        if r["controls"]:
            pairs = (f"{t}: {', '.join(ids)}" for t, ids in r["controls"].items())
            lines.append(f"- {day(r['run'])}: " + "; ".join(pairs))
    lines += ["", "## Caveats", "", f"Every number here carries these caveats: {vh05.CAVEATS}."]
    return lines


def write_report(out_dir: Path, lines: list[str], decided: bool, today: dt.date) -> Path:
    """A new file, never an old one overwritten: ``<prefix><date>.md``, else ``_2``, ``_3`` and so on."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{VERDICT if decided else PROGRESS}{today.isoformat()}"
    for n in range(1, 1000):
        path = out_dir / (f"{stem}.md" if n == 1 else f"{stem}_{n}.md")
        try:
            with path.open("x", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except FileExistsError:
            continue
        return path
    raise SystemExit(f"{out_dir}: too many {stem} reports")


def run_report(*, db: Path, runs_csv: Path, out_dir: Path, vintage: dt.datetime | None, now: dt.datetime,
               git: Git = git, studies: Path = STUDIES, universe: Path = UNIVERSE, prereg: Path = PREREG) -> Path:
    """Measure VH-05 and write a new dated report. The guards run before any data is read: the reviewed
    pre-registration; no verdict report on disk or in the repo's history; for the record (under ``studies``) a clean
    tree and the registered picks file. A verdict reached by a dry run elsewhere is not written."""
    now = as_utc(now, "now")
    prereg_sha = check_prereg(prereg)
    done = decided_reports(studies, git("log", "--all", "--name-only", "--format=", "--", "docs").splitlines())
    if done:
        raise SystemExit(f"VH-05 is decided ({done[0]}): a decided study is never recomputed (R2-5)")
    record = under(out_dir, studies)
    dirty = bool(git("status", "--porcelain").strip())
    if record and dirty:
        raise SystemExit("a report under docs/studies needs a clean tree (commit or remove every change, untracked "
                         "files included)")
    if record and runs_csv.resolve() != (studies / RUNS_CSV.name).resolve():
        raise SystemExit(f"a report under docs/studies reads the registered {RUNS_CSV.name}, not {runs_csv}")
    commit = git("rev-parse", "HEAD").strip()  # recorded before any data is read
    at = as_utc(vintage, "vintage") if vintage is not None else now
    if at > now:
        raise SystemExit(f"the vintage {at.isoformat()} is after now: bars not yet known cannot be read")
    if not db.exists():
        raise SystemExit(f"no price store at {db}")
    picks = vh05.load_runs(runs_csv)
    start = (picks["run"].min() - pd.Timedelta(days=LEAD_DAYS)).date()
    read = load_bars(db, start, at.date(), at)
    listed = universe_ids(universe)
    cut, reached = panel_cut(read, listed)
    bars = read[read["session"] <= cut]
    runs, summary = vh05.measure(bars, runs_csv)
    sessions = pd.DatetimeIndex(bars["session"].unique())
    signals = signal_coverage(bars, listed, sorted({s for s in runs["signal"] if s in sessions}))
    thin = [f"{day(s)} ({on:,} of {trading:,})" for s, (on, trading) in signals.items()
            if trading and on < math.ceil(MIN_COVERAGE * trading - 1e-9)]
    if thin:
        raise SystemExit(f"signal sessions missing bars for over {1 - MIN_COVERAGE:.0%} of the stocks trading then: "
                         f"{', '.join(thin)}; a hole there thins the control pool: re-pull, then report")
    decided = is_decided(summary)
    if decided and not record:
        raise SystemExit("this run reaches a VH-05 verdict: only a report under docs/studies, from a clean tree, "
                         "records one; nothing was written")
    prov = Provenance(commit=commit, dirty=dirty, prereg_sha=prereg_sha, runs_name=runs_csv.name,
                      runs_sha=sha256(runs_csv), db_name=db.name, vintage=at, newest=read["known_at"].max(),
                      store_last=read["session"].max(), first=bars["session"].min(), cut=cut, reached=reached,
                      universe=len(listed), stocks=bars["security_id"].nunique(), bars=len(bars))
    return write_report(out_dir, render(runs, summary, prov, now, signals), decided, now.date())


def main(argv: list[str] | None = None, now: dt.datetime | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    rep = sub.add_parser("report", help="measure VH-05 and write a new dated report")
    rep.add_argument("--db", type=Path, default=DB, help="the broad price store, read-only")
    rep.add_argument("--runs", type=Path, default=RUNS_CSV)
    rep.add_argument("--vintage", help="read bar versions known by this time, with its UTC offset (default: now)")
    rep.add_argument("--out-dir", type=Path, default=STUDIES)
    add = sub.add_parser("append", help="append one weekly run to the picks file")
    add.add_argument("--runs", type=Path, default=RUNS_CSV)
    add.add_argument("--run", required=True, type=dt.date.fromisoformat, help="the run date, YYYY-MM-DD")
    add.add_argument("--engine", required=True, help="the SI2601 engine label, e.g. 'v2.3 + Validation Gate v1.1'")
    add.add_argument("--known-at", required=True, help="when the run became known, with its UTC offset")
    add.add_argument("--tickers", required=True, nargs="+", help="the run's 9 picks (spaces or commas)")
    add.add_argument("--allow-outside-universe", action="store_true",
                     help="record a real pick that is not in the broad universe file (it is listed as left out)")
    args = ap.parse_args(argv)
    clock = now or dt.datetime.now(dt.timezone.utc)
    try:
        if args.command == "append":
            rows = append_run(args.runs, args.run, args.engine, args.known_at,
                              [t for arg in args.tickers for t in arg.split(",")], clock,
                              allow_outside=args.allow_outside_universe)
            print(f"appended run {args.run} ({len(rows)} picks) to {args.runs}")
        else:
            vintage = stated_time(args.vintage, "--vintage") if args.vintage else None
            path = run_report(db=args.db, runs_csv=args.runs, out_dir=args.out_dir, vintage=vintage, now=clock)
            print(f"wrote {path}")
    except ValueError as exc:
        raise SystemExit(f"refused: {exc}") from exc
    return 0


if __name__ == "__main__":
    sys.exit(main())
