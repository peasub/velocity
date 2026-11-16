"""Run VH-05, does SI2601 pick better stocks? (S08-P06; docs/studies/VH05_PREREG.md and its dated Changes).

Read-only on the price store. No IBKR, no network, no orders.

    .venv/bin/python scripts/run_vh05.py append --run 2026-10-11 --engine "v2.3 + Validation Gate v1.1" \\
        --known-at 2026-10-11T23:59-07:00 --tickers LHX HII RTX LNG VG SRE ETN PWR VRT
    .venv/bin/python scripts/run_vh05.py report                      # the record: docs/studies, from a clean tree
    .venv/bin/python scripts/run_vh05.py report --out-dir <scratch>  # a dry run; it can never record a verdict

``report`` measures every run in VH05_RUNS.csv on the broad store (``vh05``'s functions, unchanged) and writes a new
dated report, never over an old one: ``VH05_RESULT_PROGRESS_<date>.md`` while the study is open,
``VH05_RESULT_VERDICT_<date>.md`` once a verdict is reached (PASS, FAIL, or INCONCLUSIVE at the 52-run look). A verdict
is frozen: once a verdict report exists on disk or in the repo's history, ``report`` refuses to run (Juno's S08-P06
review, R2-5; VH05_PREREG Changes, 2026-11-04 #2, "Reports"). A later vintage never re-decides it.

Each run is measured on the panel up to its own cut: the latest session that 99% of its stocks reach. Its stocks are
the universe stocks with a bar on or before its signal session, less those that a pull made after the signal's close
shows had stopped trading before it (a takeover or a delisting). A stock reaches the later of its last bar and the
last session that closed before its newest pull. One last pulled before its run's signal session closed is stale: it
reaches no session at or after the signal, so with over 1% of a run's stocks stale the cut falls before the signal
and the run waits, and each report prints the stale count. So a run is never measured on the few stocks re-pulled
after its signal (Juno's round 3, R3-1) or on those that happened to load late (F1), and a stock that stopped trading
never holds a run back (R2-1). The decision reads the v2.3+ runs in order up to the first one still pending: a later
run measured on its own cut is held until every run before it is measured or unmeasured for good. These are the
sample-timing rules of VH05_PREREG Changes, 2026-11-16. The rules registered before them are unchanged: a pick or
control with no exit bar is left out as the registered sample rules say (Changes #2, F5), and vh05 decides "pending"
against the panel it is given (Changes #2, F6). From the second recorded report on, every measured run's numbers are
frozen at the first recorded report that showed them (Changes, 2026-11-16, F2); the runner does not carry them
forward yet, so it refuses a second recorded report.

``append`` adds one weekly run (its 9 GEM picks, each in the broad universe file unless ``--allow-outside-universe``)
with its known time stated with a UTC offset (Changes, F8). Commit the file before the next ``report`` run: the record
is made from a clean tree.
"""

from __future__ import annotations

import argparse
import bisect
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
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Callable, Iterable, Mapping, NamedTuple, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from velocity_resources.stats import study_stats  # noqa: E402

from velocity.data.bars import as_utc  # noqa: E402
from velocity.data.calendar import MarketCalendar  # noqa: E402
from velocity.studies import panel as study_panel  # noqa: E402
from velocity.studies import stats as study_tests  # noqa: E402
from velocity.studies import vh05  # noqa: E402
from velocity.studies.panel import load_panel  # noqa: E402
from velocity.studies.vh import _ids  # noqa: E402

STUDIES = ROOT / "docs" / "studies"
RUNS_CSV = STUDIES / "VH05_RUNS.csv"
PREREG = STUDIES / "VH05_PREREG.md"
UNIVERSE = ROOT / "docs" / "research" / "BROAD_UNIVERSE_2026-10-12.csv"  # the broad store's universe (S08-P08)
DB = Path.home() / "velocity-data" / "broad.duckdb"
# The pre-registration with its third Changes entry (2026-11-16, the sample-timing rules and the freeze; backlog
# S08-P06 note). Pinned by Quinn with the entry; Juno's diff-check of it is due before any real report. The second
# entry's text, reviewed in Juno's round 2 (R2-1), was 9a8ae1829f83d3a89a9646782a34e7acb9ca4cb0c6b3eda2a8cba201d53748c4.
# A run under any other text stops: a new dated entry needs a new review and a new pin here.
PREREG_SHA256 = "3fb388dcfa67e64610e5d92bbf5530e8fa8c381992a06aea1185babc89e19eb0"
# The rules as code: the files in place when Juno reviewed VH-05's code (rounds 1 to 3, 2026-11-04 to 2026-11-07); no
# commit has touched any of them since (git log on a full clone, 2026-11-15). The SHA-256 of each module's file as
# imported, so a copy elsewhere on the path is checked too. A change to any of them stops the runner until it is
# reviewed and pinned here (Juno's runner review, F6).
RULES_SHA256: dict[str, str] = {
    "velocity.studies.vh05": "2ccd6d8eebd092387d31003cfd0ced897c988caf44fa5e5f2534b34eb9a107c1",  # the decision rules
    "velocity.studies.stats": "bdb3a429f1d77be3fbcd674caa9ac2c6a9e3d05d61a5494f6bb1342ac1bcc35f",  # the EWC test
    "velocity.studies.panel": "f4448d4b77962851ec57c342d7fee320cea65c3667f95a66b3c28bce91a4e6dd",  # features, costs
    "velocity_resources.stats.study_stats": "9742d2484fe264d45f386602d401d6a30344ff768c64a0e18816de82c6dc9ea5",  # monitor
}
RULE_MODULES: dict[str, ModuleType] = {"velocity.studies.vh05": vh05, "velocity.studies.stats": study_tests,
                                       "velocity.studies.panel": study_panel,
                                       "velocity_resources.stats.study_stats": study_stats}
# The registered floor a control must pass (VH05_PREREG, "Matched controls"; ADR-009). panel.py reads it from
# velocity/data/universe.py, a live knob outside the pins above, so its values are checked here.
REGISTERED_FLOOR = (Decimal("5"), Decimal("5000000"))
HEADER = ("run", "engine", "known_at_local", "ticker")
PICKS_PER_RUN = 9  # the GEM blocks of a weekly tab (PREREG, "Picks")
LEAD_DAYS = 200  # calendar days loaded before the first run: ret60 needs 61 sessions, adv20 and vol20 need 20
BATCH = 500  # stocks per store read
# The share of stocks each check needs: of the universe file, with an OK bar (else the store is half-loaded); of a
# run's stocks on its signal session, reaching its cut; and of the stocks trading on a signal session, with a bar on
# it. The 2026-10-14 store held 5,476 of 5,495 (99.7%, BROAD_COVERAGE_2026-10-14.md). The rebuild loads stocks one by
# one, each up to its own fetch day, and a verdict is frozen, so it must never come from a half-loaded or unevenly
# fresh store (Juno's runner review, F1). Owner Quinn; rollback: delete the checks.
# Known limit (R2-1, INFERRED): a full rebuild loads no bars for a stock IBKR no longer knows (delisted since the
# universe file), so presence falls with each month between 2026-10-12 and the rebuild. The floor then refuses every
# report (fail closed) until the loader records the contracts IBKR no longer knows, so the denominator can leave them
# out (PROPOSED). A store that is kept and reloaded never loses a stock's bars, so it is not affected.
MIN_COVERAGE = 0.99
PROGRESS, VERDICT = "VH05_RESULT_PROGRESS_", "VH05_RESULT_VERDICT_"
DECIDED_LINE, OPEN_LINE = "Study status: DECIDED", "Study status: OPEN"
BLOCK = "vh05-runs v1"  # the machine-readable block of each report: every run's numbers at full precision
# A run's known time is stated in Vancouver time (-07:00 or -08:00, whichever Vancouver uses that day; the law is
# UNVERIFIED, Juno's round 2 note) or in UTC. Anything else, +07:00 above all (a sign slip dating the run 14 hours
# early, so it could buy before the run existed), is refused.
KNOWN_OFFSETS = (dt.timedelta(hours=-7), dt.timedelta(hours=-8), dt.timedelta(0))
_STATED = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})")
_TICKER = re.compile(r"[A-Z][A-Z0-9.\-]{0,9}")
Git = Callable[..., str]

# The questions the guards ask git. ``--untracked-files=all`` and the config below make the answer independent of
# the user's git setup: status.showUntrackedFiles=no, a global or XDG ignore file, an fsmonitor or a GIT_DIR in the
# environment would each hide a change (Juno's runner review, R2-3). Only the repo's own ignore rules apply.
SHALLOW_ARGV = ("rev-parse", "--is-shallow-repository")
HISTORY_ARGV = ("log", "--all", "--name-only", "--format=", "--", "docs")
STATUS_ARGV = ("status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none")
HEAD_ARGV = ("rev-parse", "HEAD")
_GIT_CONFIG = ("-c", f"core.excludesFile={os.devnull}", "-c", "core.fsmonitor=false")


def git(*args: str, root: Path = ROOT) -> str:
    """git's answer for ``root``, without the user's or the system's git config and without any ``GIT_*`` variable of
    the caller's environment. A failed call stops the run, because no answer is not a clean answer."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
    try:
        return subprocess.run(["git", "-C", str(root), *_GIT_CONFIG, *args], capture_output=True, text=True,
                              check=True, env=env).stdout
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


def check_rules(pins: Mapping[str, str] = RULES_SHA256) -> dict[str, str]:
    """Stop unless every module of the rules as code is the reviewed file and the floor is the registered one; return
    each module's SHA-256 for the report (Juno's runner review, F6)."""
    if set(pins) != set(RULE_MODULES):
        raise SystemExit(f"the rule pins name {sorted(pins)}, not the modules the runner checks {sorted(RULE_MODULES)}")
    got = {name: sha256(Path(RULE_MODULES[name].__file__)) for name in sorted(pins)}
    changed = [name for name in got if got[name] != pins[name]]
    if changed:
        raise SystemExit(f"the rules as code changed since review ({', '.join(changed)}): a run uses the reviewed "
                         f"code only; review the change, then pin the new SHA-256 in scripts/run_vh05.py")
    floor = (study_panel.MIN_PRICE, study_panel.MIN_DOLLAR_VOLUME_20D)
    if floor != REGISTERED_FLOOR:
        raise SystemExit(f"the control floor is price >= {floor[0]} and dollar volume >= {floor[1]}, not the "
                         f"registered {REGISTERED_FLOOR[0]} and {REGISTERED_FLOOR[1]} (VH05_PREREG, ADR-009)")
    return got


def check_full_history(git: Git) -> None:
    """Stop in a shallow clone: a verdict report committed and deleted before its boundary is invisible to the
    history guard (Juno's runner review, F4). Only a plain ``false`` passes."""
    answer = git(*SHALLOW_ARGV).strip()
    if answer != "false":
        raise SystemExit(f"git says the clone is shallow ({answer!r}): the history guard needs every commit; run "
                         f"`git fetch --unshallow` first")


def decided_reports(studies: Path, history: Iterable[str]) -> list[str]:
    """Every VH-05 verdict report: by name on disk under ``studies`` or in ``history`` (the paths git has seen), or on
    disk by its status line (a renamed verdict report)."""
    found = [str(p) for p in sorted(studies.rglob(f"{VERDICT}*.md"))]
    found += [str(p) for p in sorted(studies.rglob("VH05_RESULT_*.md"))
              if str(p) not in found and DECIDED_LINE in p.read_text(encoding="utf-8")]
    return found + [line for line in history if Path(line).name.startswith(VERDICT)]


def recorded_reports(studies: Path, history: Iterable[str]) -> list[str]:
    """Every VH-05 report recorded before, progress or verdict: on disk under ``studies`` or in ``history``."""
    found = [str(p) for p in sorted(studies.rglob("VH05_RESULT_*.md"))]
    return found + [line for line in history if Path(line).name.startswith("VH05_RESULT_")]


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


def need(n: int) -> int:
    """How many of ``n`` stocks make ``MIN_COVERAGE``."""
    return math.ceil(MIN_COVERAGE * n - 1e-9)


def presence(bars: pd.DataFrame, listed: set[str]) -> int:
    """How many ``listed`` stocks have an OK bar read. Refused below ``MIN_COVERAGE`` of the universe file, a
    denominator no later run can shrink: a half-loaded store (the rebuild loads stocks one by one)."""
    have = int(bars.loc[bars["security_id"].isin(listed), "security_id"].nunique())
    if not listed or have < need(len(listed)):
        raise SystemExit(f"the store holds bars for {have:,} of {len(listed):,} universe stocks, below "
                         f"{MIN_COVERAGE:.0%}: a report never comes from a half-loaded store")
    return have


def signal_coverage(bars: pd.DataFrame, listed: set[str], signals: Iterable[pd.Timestamp]) -> dict[pd.Timestamp,
                                                                                                    tuple[int, int]]:
    """For each signal session, in the panel or not: (``listed`` stocks with a bar on it, ``listed`` stocks trading
    then, that is with a bar on or before it and one on or after it). A hole there thins the control pool (F1); a
    session no stock has a bar on is the worst hole, 0 of those trading (R2-2)."""
    own = bars.loc[bars["security_id"].isin(listed), ["security_id", "session"]]
    span = own.groupby("security_id")["session"].agg(["min", "max"])
    on = own["session"].value_counts()
    return {s: (int(on.get(s, 0)), int(((span["min"] <= s) & (span["max"] >= s)).sum())) for s in signals}


def thin_signals(signals: Mapping[pd.Timestamp, tuple[int, int]]) -> list[str]:
    """The signal sessions with a bar for fewer than ``MIN_COVERAGE`` of the stocks trading then, or none trading."""
    return [f"{day(s)} ({on:,} of {trading:,})" for s, (on, trading) in sorted(signals.items())
            if not trading or on < need(trading)]


def stock_reach(bars: pd.DataFrame, calendar: MarketCalendar) -> pd.DataFrame:
    """Per stock (the index): ``first`` and ``last``, its first and last bar read; ``pulled``, its newest pull read
    (the newest ``known_at``: each pull stores every bar again, velocity/data/store.py); and ``reach``, the latest
    panel session it reaches, which is the later of its last bar and the last panel session that closed before its
    newest pull. A stock pulled after a session closed, with no bar on or after it, stopped trading before it; a stock
    with neither has not been pulled since (stale): it is unknown there, not ended, and it holds the cut back."""
    sessions = sorted(pd.Timestamp(s) for s in bars["session"].unique())
    closes = [calendar.close_utc(s.date()) for s in sessions]
    g = bars.groupby("security_id")
    out = pd.DataFrame({"first": g["session"].min(), "last": g["session"].max(), "pulled": g["known_at"].max()})
    closed = [bisect.bisect_left(closes, pd.Timestamp(p).to_pydatetime()) for p in out["pulled"]]  # closes < pull
    by_pull = [sessions[k - 1] if k else pd.NaT for k in closed]
    out["reach"] = [max(last, p) if pd.notna(p) else last for last, p in zip(out["last"], by_pull)]
    return out


class RunCut(NamedTuple):
    """A run's cut: the latest session that ``MIN_COVERAGE`` of its stocks reach. ``members``: its stocks, the
    universe stocks with a bar on or before its signal session, less those that a pull after the signal's close shows
    had stopped trading before it (last bar before the signal, reach on or after it). ``ended``: the stocks counted as
    reaching the cut only by a pull after its close (they stopped trading). ``stale``: the stocks last pulled before
    the signal session closed, unknown since; over ``1 - MIN_COVERAGE`` of them put the cut before the signal, so the
    run waits (Juno's round 3, R3-1). ``cut`` is None only when the run has no stocks."""
    cut: pd.Timestamp | None
    members: int
    reached: int
    ended: int
    stale: int


def run_cut(reach: pd.DataFrame, listed: set[str], signal: pd.Timestamp) -> RunCut:
    """The cut of the run whose signal session is ``signal``, from ``stock_reach`` of the universe stocks."""
    mine = reach[reach.index.isin(listed) & (reach["first"] <= signal)]
    mine = mine[~((mine["last"] < signal) & (mine["reach"] >= signal))]  # stopped before the signal: not its stocks
    if mine.empty:
        return RunCut(None, 0, 0, 0, 0)
    cut = pd.Timestamp(mine["reach"].sort_values(ascending=False).iloc[need(len(mine)) - 1])
    ok = mine["reach"] >= cut
    return RunCut(cut, len(mine), int(ok.sum()), int((ok & (mine["last"] < cut)).sum()),
                  int((mine["reach"] < signal).sum()))


def hold_after_pending(runs: pd.DataFrame) -> pd.DataFrame:
    """The decision reads the v2.3+ runs in order, up to the first one still pending (VH05_PREREG Changes,
    2026-11-16): a later run measured at H = 20 on its own cut is held (``held``; pending, its H = 20 numbers set
    aside) until every run before it is measured or unmeasured for good. Each run has its own cut, so without this a
    run measured late would enter the decision's sequence ahead of runs already read; with one panel end that could not
    happen. The other horizons, descriptive, are left as measured."""
    h = vh05.H_PRIMARY
    out = runs.copy()
    ours = out["family"] == vh05.FAMILY_PRIMARY
    waiting = out.loc[ours & out["pending"], "run"]
    after = out["run"] > waiting.min() if len(waiting) else pd.Series(False, index=out.index)
    held = ours & ~out["pending"] & out[f"matured{h}"] & out[f"d{h}"].notna() & after
    out["held"] = held
    out.loc[held, [f"d{h}", f"d{h}_2x"]] = np.nan
    out.loc[held, f"matured{h}"] = False
    out.loc[held, "pending"] = True
    return out


def first_pending(runs: pd.DataFrame) -> pd.Timestamp | None:
    """The first v2.3+ run still pending on its own cut (not held), the one the held runs wait behind."""
    waiting = runs.loc[(runs["family"] == vh05.FAMILY_PRIMARY) & runs["pending"] & ~runs["held"], "run"]
    return waiting.min() if len(waiting) else None


def measure_runs(bars: pd.DataFrame, picks: pd.DataFrame, cut_of: Mapping[pd.Timestamp, pd.Timestamp]) -> pd.DataFrame:
    """``vh05.run_differences`` for each run on the panel up to its cut (``cut_of``: run -> session), built as
    ``vh05.measure`` builds it. Runs that share a cut share one panel."""
    frames = []
    for cut in sorted(set(cut_of.values())):
        runs = [run for run, c in cut_of.items() if c == cut]
        features = vh05.attach_returns(vh05.add_features(vh05.split_series(bars[bars["session"] <= cut])))
        frames.append(vh05.run_differences(features, picks[picks["run"].isin(runs)]))
    return pd.concat(frames, ignore_index=True).sort_values("run", kind="stable").reset_index(drop=True)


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
    rules: dict[str, str]
    runs_name: str
    runs_sha: str
    db_name: str
    vintage: dt.datetime
    newest: pd.Timestamp
    store_last: pd.Timestamp
    first: pd.Timestamp
    present: int
    universe: int
    stocks: int
    bars: int


def pct(x: float | None) -> str:
    return "n/a" if x is None or not math.isfinite(float(x)) else f"{float(x) * 100:+.2f}%"


def pval(p: float | None) -> str:
    return "n/a" if p is None or not math.isfinite(float(p)) else f"{float(p):.4f}"


def day(ts: object) -> str:
    return "" if ts is None or pd.isna(ts) else f"{pd.Timestamp(ts):%Y-%m-%d}"


def exact(x: object) -> str:
    """A number at full precision (it reads back as the same float), or empty when there is none."""
    return "" if x is None or pd.isna(x) else format(float(x), ".17g")


def run_status(row: pd.Series) -> str:
    if row["held"]:
        return "held"
    if row[f"matured{vh05.H_PRIMARY}"] and pd.notna(row[f"d{vh05.H_PRIMARY}"]):
        return "measured"
    return "pending" if row["pending"] else "unmeasured"


def cut_cell(c: RunCut | None) -> str:
    if c is None or c.cut is None:
        return ""
    return (f"{day(c.cut)} ({c.reached:,} of {c.members:,}{f', {c.ended:,} ended' if c.ended else ''}"
            f"{f', {c.stale:,} stale' if c.stale else ''})")


def status_line(s: vh05.Summary) -> str:
    if not is_decided(s):
        return f"**{OPEN_LINE}** ({s.decision}): a later report may decide it under the registered rules."
    at = f"at run {s.decided_at}" if s.decided_at else f"at the {vh05.LOOKS[-1]}-run look, final"
    return f"**{DECIDED_LINE}** ({s.decision} {at}): frozen; the runner never recomputes it."


def render(runs: pd.DataFrame, s: vh05.Summary, prov: Provenance, now: dt.datetime,
           signals: dict[pd.Timestamp, tuple[int, int]], cuts: Mapping[pd.Timestamp, RunCut]) -> list[str]:
    """The report's lines. Every number is read from ``vh05``'s output, never recomputed here."""
    kind = "Verdict" if is_decided(s) else "Progress"
    families = runs["family"].value_counts()
    h = vh05.H_PRIMARY
    cut_runs = pd.Series([c.cut for c in cuts.values() if c.cut is not None], dtype="datetime64[ns]").value_counts()
    cut_list = ", ".join(f"{day(c)} ({n} run{'s' if n > 1 else ''})" for c, n in sorted(cut_runs.items())) or "none"
    n_held, behind = int(runs["held"].sum()), first_pending(runs)
    held_note = f" ({n_held} of them held behind run {day(behind)}, the first still pending)" if n_held else ""
    lines = [
        f"# VH-05, does SI2601 pick better stocks? {kind} report, {now:%Y-%m-%d}", "",
        f"Run {now:%Y-%m-%d %H:%M} UTC by `scripts/run_vh05.py` (`velocity/studies/vh05.py`). Pre-registration "
        f"`docs/studies/VH05_PREREG.md`, SHA-256 `{prov.prereg_sha}`; picks `{prov.runs_name}`, SHA-256 "
        f"`{prov.runs_sha}`. Research, not investment advice.", "",
        f"- **Code:** commit `{prov.commit}`{' (with uncommitted changes)' if prov.dirty else ''}. The rules as code "
        f"are the reviewed files (SHA-256): " + "; ".join(f"`{m}` `{sha}`" for m, sha in prov.rules.items()) + ".",
        f"- **Data vintage:** `{prov.db_name}` read-only, bar versions known by {prov.vintage.isoformat()}; the newest "
        f"bar read was known at {prov.newest.isoformat()}; the store's last session {day(prov.store_last)}.",
        f"- **Presence:** {prov.present:,} of the universe file's {prov.universe:,} stocks have an OK bar known at "
        f"the vintage ({prov.present / prov.universe:.1%}; at least {MIN_COVERAGE:.0%} needed, else the store is "
        f"half-loaded and no report is written). Sessions {day(prov.first)} to {day(prov.store_last)}; "
        f"{prov.stocks:,} stocks, {prov.bars:,} bars.",
        f"- **Each run's cut** (VH05_PREREG Changes, 2026-11-16): a run is measured on the panel up to its cut, the "
        f"latest session that at least {MIN_COVERAGE:.0%} of its stocks reach. Its stocks are the universe stocks "
        f"with a bar on or before its signal session, less those that a pull after the signal's close shows had "
        f"stopped trading before it. A stock reaches its last bar, or the last session closed before its newest pull "
        f"if later (\"ended\": a stock that reaches the cut only so, having stopped trading); one last pulled before "
        f"the signal session closed is \"stale\", unknown since, and reaches no session at or after the signal, so "
        f"over {1 - MIN_COVERAGE:.0%} stale puts the cut before the signal. A run whose signal or exit lies after its "
        f"cut stays pending; a later v2.3+ run measured on its own cut is held until every run before it is measured "
        f"or unmeasured for good. Cuts: {cut_list}.",
        f"- **Weekly runs:** {len(runs)} in the picks file ({families.get(vh05.FAMILY_PRIMARY, 0)} v2.3+, "
        f"{families.get(vh05.FAMILY_OLD, 0)} v2.1). v2.3+ measured at H = {h}: {s.n_runs} (the first look needs "
        f"{s.n_required}; the study ends at {vh05.LOOKS[-1]}); pending: {s.n_pending}{held_note}; unmeasured for "
        f"good: {s.n_unmeasured}.", "",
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
    ordered = runs.sort_values("run")
    lines += ["", "## v2.1 runs (descriptive, no verdict)", "",
              f"{s.v21.weeks} runs, mean d {pct(s.v21.mean)} at H = {h}, 95% EWC interval {pct(s.v21.lo)} to "
              f"{pct(s.v21.hi)}.", "", "## Each run", "",
              f"| Run | Engine | Known (UTC) | Signal | Entry | Exit, H = {h} | Status | Picks used | d{h} | "
              f"d{h} at 2x | d5 | d60 | Widened | Ineligible picks | Stocks on the signal session | "
              f"Cut (its stocks reaching it) |", "|---" * 16 + "|"]
    for _, r in ordered.iterrows():
        on, trading = signals.get(r["signal"], (None, None))
        lines.append(f"| {day(r['run'])} | {r['engine']} | {pd.Timestamp(r['known_at']):%Y-%m-%d %H:%M} | "
                     f"{day(r['signal'])} | {day(r['entry'])} | {day(r[f'exit{h}'])} | {run_status(r)} | "
                     f"{r['n_used']} of {r['n_picks']} | {pct(r[f'd{h}'])} | {pct(r[f'd{h}_2x'])} | {pct(r['d5'])} | "
                     f"{pct(r['d60'])} | {r['n_widened']} | {r['n_ineligible']} | "
                     f"{'' if on is None else f'{on:,} of {trading:,}'} | {cut_cell(cuts.get(r['run']))} |")
    left = [f"- {day(r['run'])}: " + "; ".join([*r["unmatched"], *r["no_result"]])
            for _, r in ordered.iterrows() if len(r["unmatched"]) or len(r["no_result"])]
    lines += ["", "## Picks left out", "", *(left or ["None."]), "", "## Matched controls (audit)", ""]
    for _, r in ordered.iterrows():
        if r["controls"]:
            pairs = (f"{t}: {', '.join(ids)}" for t, ids in r["controls"].items())
            lines.append(f"- {day(r['run'])}: " + "; ".join(pairs))
    lines += ["", "## Each run at full precision", "",
              "For comparing reports of different vintages (Juno's runner review, F2); the same numbers as above.", "",
              f"```csv {BLOCK}", f"run,status,signal,entry,exit{h},cut,n_used,d{h},d{h}_2x,d5,d60"]
    for _, r in ordered.iterrows():
        c = cuts.get(r["run"])
        lines.append(",".join([day(r["run"]), run_status(r), day(r["signal"]), day(r["entry"]), day(r[f"exit{h}"]),
                               day(c.cut if c else None), str(r["n_used"]), exact(r[f"d{h}"]), exact(r[f"d{h}_2x"]),
                               exact(r["d5"]), exact(r["d60"])]))
    lines += ["```", "", "## Caveats", "", f"Every number here carries these caveats: {vh05.CAVEATS}."]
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
               git: Git = git, studies: Path = STUDIES, universe: Path = UNIVERSE, prereg: Path = PREREG,
               rules: Mapping[str, str] = RULES_SHA256) -> Path:
    """Measure VH-05 and write a new dated report. The guards run before any data is read: the reviewed
    pre-registration and rules as code; a full clone; no verdict report on disk or in the repo's history; for the
    record (under ``studies``) a clean tree, the registered picks file and no report recorded before (the freeze of
    measured runs is not built yet). Then the data guards: no half-loaded store and no hole at a signal session. A
    verdict reached by a dry run elsewhere is not written."""
    now = as_utc(now, "now")
    prereg_sha = check_prereg(prereg)
    code = check_rules(rules)
    check_full_history(git)
    history = git(*HISTORY_ARGV).splitlines()
    done = decided_reports(studies, history)
    if done:
        raise SystemExit(f"VH-05 is decided ({done[0]}): a decided study is never recomputed (R2-5)")
    record = under(out_dir, studies)
    dirty = bool(git(*STATUS_ARGV).strip())
    if record and dirty:
        raise SystemExit("a report under docs/studies needs a clean tree (commit or remove every change, untracked "
                         "files included)")
    if record and runs_csv.resolve() != (studies / RUNS_CSV.name).resolve():
        raise SystemExit(f"a report under docs/studies reads the registered {RUNS_CSV.name}, not {runs_csv}")
    earlier = recorded_reports(studies, history) if record else []
    if earlier:
        raise SystemExit(f"a VH-05 report is already recorded ({earlier[0]}): from the second recorded report on, "
                         f"every measured run's numbers are frozen at the first recorded report that showed them "
                         f"(VH05_PREREG Changes, 2026-11-16, F2), and the runner does not carry them forward yet; a "
                         f"dry run elsewhere (--out-dir) records nothing and still runs")
    commit = git(*HEAD_ARGV).strip()  # recorded before any data is read
    at = as_utc(vintage, "vintage") if vintage is not None else now
    if at > now:
        raise SystemExit(f"the vintage {at.isoformat()} is after now: bars not yet known cannot be read")
    if not db.exists():
        raise SystemExit(f"no price store at {db}")
    picks = vh05.load_runs(runs_csv)
    start = (picks["run"].min() - pd.Timedelta(days=LEAD_DAYS)).date()
    listed = universe_ids(universe)
    read = load_bars(db, start, at.date(), at)
    bars = read[read["security_id"].isin(listed)]  # the broad universe only (PREREG, "Matched controls")
    present = presence(bars, listed)
    cal = MarketCalendar()
    first, store_last = bars["session"].min(), bars["session"].max()
    signal_of = {run: vh05.calendar_signal(known.to_pydatetime(), cal)
                 for run, known in picks.groupby("run")["known_at"].first().items()}
    signals = signal_coverage(bars, listed, sorted({s for s in signal_of.values() if first <= s <= store_last}))
    thin = thin_signals(signals)
    if thin:
        raise SystemExit(f"signal sessions missing bars for over {1 - MIN_COVERAGE:.0%} of the stocks trading then: "
                         f"{', '.join(thin)}; a hole there thins the control pool: re-pull, then report")
    reach = stock_reach(bars, cal)
    cuts = {run: run_cut(reach, listed, s) for run, s in signal_of.items()}
    runs = hold_after_pending(measure_runs(bars, picks, {run: c.cut if c.cut is not None else store_last
                                                         for run, c in cuts.items()}))
    summary = vh05.summarize(runs)
    decided = is_decided(summary)
    if decided and not record:
        raise SystemExit("this run reaches a VH-05 verdict: only a report under docs/studies, from a clean tree, "
                         "records one; nothing was written")
    prov = Provenance(commit=commit, dirty=dirty, prereg_sha=prereg_sha, rules=code, runs_name=runs_csv.name,
                      runs_sha=sha256(runs_csv), db_name=db.name, vintage=at, newest=bars["known_at"].max(),
                      store_last=store_last, first=first, present=present, universe=len(listed),
                      stocks=bars["security_id"].nunique(), bars=len(bars))
    return write_report(out_dir, render(runs, summary, prov, now, signals, cuts), decided, now.date())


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
            digest = sha256(path)
            print(f"wrote {path} (SHA-256 {digest})")
            if path.name.startswith(VERDICT):  # frozen only once committed: a git clean would erase it (F6)
                print(f"VERDICT: commit {path} now, before anything else (SHA-256 {digest}); until it is committed, "
                      f"deleting it erases the freeze")
    except ValueError as exc:
        raise SystemExit(f"refused: {exc}") from exc
    return 0


if __name__ == "__main__":
    sys.exit(main())
