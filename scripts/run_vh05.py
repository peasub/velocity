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
sample-timing rules of VH05_PREREG Changes, 2026-11-16. A stock IBKR refused on two pulls at least a day apart, after
its newest pull with bars (the store's ``pull_log``), counts as such a pull: it ended at its last bar, so it never
holds a run back for good, and with no bar at all it leaves the presence count (Changes, 2026-11-16 #4, Juno's R4-1
and R3-3). An empty answer is never counted so, and a later answer from a contract IBKR qualified (bars, or an empty
answer) supersedes earlier refusals. Confirmed refusals that look like a fault, not like delistings, stop the report:
more than 1% of the universe file for each 30 days since 2026-10-12, or 10 stocks in a row of the file (Changes,
2026-11-16 #5, Juno's R5-1 and R5-3), or of one exchange's or one type's stocks read in the file's order (Changes #6,
Juno's R6-1: after NASDAQ the file mixes the exchanges by symbol). Since Changes #8 (2026-12-03, Juno's round 8) the
cap is read in two parts: the stocks with no bar read keep the registered cap, and the stocks with bars, refused after
their newest pull with bars, have their own (4% of the file for each 30 days since 2026-11-13, the rebuild's start);
and the stop reads the answers known at run time as well as those known at the vintage, so a vintage inside a loader
pass cannot hide the refusals the pass confirmed later (R8-1). The rules registered before them are unchanged: a
pick or control with no exit bar is left out as the registered sample rules say (Changes #2, F5), and vh05 decides
"pending" against the panel it is given (Changes #2, F6). From the second recorded report on, every measured run's
numbers are frozen at the first recorded report that showed them (Changes, 2026-11-16, F2); the runner does not carry
them forward yet, so it refuses a second recorded report.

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
from fractions import Fraction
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
from velocity.data.store import EMPTY, UNKNOWN_CONTRACT  # noqa: E402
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
# The pre-registration with its eighth Changes entry (2026-12-03 #8: how confirmed refusals from later loader passes
# are bounded, two caps by what a refused stock can touch; the stop also reads the answers known at run time, Juno's
# R8-1; backlog S08-P06 note). Pinned by Quinn with the entry; Juno's review of it is due before any real report, and
# the entry's commit is merged into main only after it. The seventh entry's text (Quinn's choice on the 116 confirmed
# refusals: wait for the cap), reviewed in Juno's round 8 (docs/reviews/S08-P06_REVIEW_ROUND8_2026-12-03.md: PASS WITH
# FIXES, the fixes in the eighth entry), was e38bb75b42e951f1f8fcfbd209c4cebcca8c66d324d3876c9cc892953b270ce5; the
# sixth's (the 10-in-a-row stop inside each exchange's and each type's stocks, round 7: append-only, PASS)
# a760e7c37add2d9429ac32d2f86e3f05f2eecd1cd5de6eae30f010c41fdfeacc; the fifth's (round 6)
# a5173429df3be38631a7375e8d46bd5ce417d3eb4f15b668799f7df6a2c3048e; the fourth's (round 5)
# 443eadb12651b99dbd03366030dfa03cb62bea09e412d6ab79cf063b7ccdce65; the third's (round 4)
# 3fb388dcfa67e64610e5d92bbf5530e8fa8c381992a06aea1185babc89e19eb0; the second's (round 2, R2-1)
# 9a8ae1829f83d3a89a9646782a34e7acb9ca4cb0c6b3eda2a8cba201d53748c4.
# A run under any other text stops: a new dated entry needs a new review and a new pin here, and, since
# scripts/run_vh07.py pins this file, a new pin there too.
PREREG_SHA256 = "5dfcb2cdd361eac8265e3634d89649286dac1595cd96655ede8d4aca81e00880"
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
# A full rebuild loads no bars for a stock IBKR no longer knows (delisted since the universe file), so presence fell
# with each month between 2026-10-12 and the rebuild (R2-1, R3-3). The loader now records each refusal in the store
# (``pull_log``), and a stock with no bar that IBKR refused on two pulls ``CONFIRM`` apart leaves the denominator
# (VH05_PREREG Changes, 2026-11-16 #4).
MIN_COVERAGE = 0.99
# A refusal is confirmed by a second one at least this much later, both after the stock's newest pull with bars. One
# is not enough: ib_async ends a request with an empty answer on any request error, so a single refusal need not mean
# that IBKR no longer knows the contract (INFERRED from ib_async's error handling; IBKR's answer for a dead conId is
# UNVERIFIED, Juno's R4-1). Owner Quinn; evidence INFERRED (a request error belongs to one pass; a fault lasting
# through two passes a day apart is what the stop below catches, Juno's R5-1); rollback: a later dated Changes entry
# (it is a sample rule, PROTOCOL §1).
CONFIRM = pd.Timedelta(days=1)
# A fault that refuses live contracts on two passes a day apart is credited like delistings, and turns off the
# half-loaded-store guard (F1) and the stale guard (R3-1) for the stocks it hits (Juno's round 5, R5-1). So the report
# stops when the universe stocks' confirmed refusals look like a fault, not like delistings (VH05_PREREG Changes,
# 2026-11-16 #5):
# - more of them than REFUSAL_RATE of the universe file for each REFUSAL_DAYS since REFUSAL_FROM, the file's date (IBKR
#   qualified every stock in it then). Evidence, INFERRED: S05-P08's population, 2,204 US common stocks delisted from
#   2019-01-01 to 2026-09-30 (SURVIVORSHIP_PREREG), is about 24 a month, 0.43% of 5,495; a lower bound, as it holds
#   only stocks Tiingo prices. The cap is 2.3 times that, and a stock that moved to OTC may still be qualified;
# - or REFUSAL_RUN stocks in a row of the universe file, the order the loader pulls it, or of one exchange's or one
#   type's stocks read in that order (PARTS; Changes, 2026-11-16 #6, Juno's R6-1). The file holds NASDAQ first, 3,410
#   of its 3,412 in one stretch, then NYSE, AMEX and BATS mixed by symbol: the longest stretch of one exchange is 43
#   for NYSE and 4 for AMEX, of one type 4 for ADRs and 3 for REITs. So a fault confined to AMEX, to ADRs or to REITs
#   comes in a run only of that exchange's or type's stocks; one hitting NASDAQ, NYSE or every stock pulled over a span
#   of time comes in a run of the file. Delistings are scattered: at the cap's 12% a year, 10 in a row by chance is
#   about 5,495 x 0.12^10 = 3e-6 for each of the three partitions (the file, its exchanges, its types), 1e-5 in all.
# Too low a cap stops the study visibly, never measures it on the wrong stocks. Owner Quinn; rollback: a later dated
# Changes entry (a sample rule, PROTOCOL §1).
REFUSAL_FROM = dt.date(2026, 10, 12)
REFUSAL_RATE = Fraction(1, 100)
REFUSAL_DAYS = 30
REFUSAL_RUN = 10
# Changes, 2026-12-03 #8 (the rule for later loader passes, fixed before the first pass over every stock since the
# rebuild): the cap above bounds the confirmed refusals of the universe stocks with no bar read (presence's
# denominator only; the 116 of 2026-12-03 are all such stocks, so they pass from 2026-12-15 and not before), and the
# confirmed refusals of the stocks with bars, refused after their newest pull with bars (credited as ended at their
# last bar: they touch the runs' stocks, reach and cuts), have their own cap: REFUSAL_BARS_RATE of the universe file for
# each REFUSAL_DAYS since REFUSAL_BARS_FROM, the rebuild's first day (every stock with bars in the store was pulled with
# bars on or after it). Evidence, INFERRED: the rebuild found 110 of 5,495 contracts ended in 32 to 35 days, 1.7 to
# 1.9% for each 30 days (BROAD_REBUILD_COVERAGE_2026-11-18.md); 4% keeps the fifth entry's margin over its base rate
# (1% against 0.43%, 2.3 times): 2.1 to 2.4 times. Owner Quinn; rollback: a later dated Changes entry.
REFUSAL_BARS_FROM = dt.date(2026, 11, 13)
REFUSAL_BARS_RATE = Fraction(4, 100)
PARTS = ("exchange", "type")  # a stock's exchange is its security_id before the colon; its type, the file's column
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


def universe_order(universe: Path = UNIVERSE) -> list[str]:
    """The universe file's stocks in the file's order, the order ``scripts/load_history.py`` pulls them."""
    with universe.open(encoding="utf-8") as f:
        return [row["security_id"] for row in csv.DictReader(f)]


def universe_ids(universe: Path = UNIVERSE) -> set[str]:
    return set(universe_order(universe))


def exchange_of(security_id: str) -> str:
    """A stock's exchange: its ``security_id`` before the colon (``AMEX:ABC`` is AMEX's)."""
    return security_id.split(":", 1)[0]


def universe_parts(universe: Path = UNIVERSE) -> dict[str, dict[str, list[str]]]:
    """The universe file's stocks by exchange and by type (its ``type`` column), each group in the file's order: the
    parts (``PARTS``) whose own runs of refusals the refusal check reads besides the file's (VH05_PREREG Changes,
    2026-11-16 #6, Juno's R6-1). A file without the column, or a stock without a type, stops the report."""
    parts: dict[str, dict[str, list[str]]] = {name: {} for name in PARTS}
    with universe.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if "type" not in (reader.fieldnames or ()):
            raise SystemExit(f"{universe.name} has no type column: the refusal check reads each type's stocks in the "
                             f"file's order (VH05_PREREG Changes, 2026-11-16 #6)")
        for row in reader:
            sid, kind = row["security_id"], (row["type"] or "").strip()
            if not kind:
                raise SystemExit(f"{universe.name}: {sid} has no type; the refusal check reads each type's stocks "
                                 f"(VH05_PREREG Changes, 2026-11-16 #6)")
            parts["exchange"].setdefault(exchange_of(sid), []).append(sid)
            parts["type"].setdefault(kind, []).append(sid)
    return parts


def need(n: int) -> int:
    """How many of ``n`` stocks make ``MIN_COVERAGE``."""
    return math.ceil(MIN_COVERAGE * n - 1e-9)


def presence(bars: pd.DataFrame, listed: set[str], gone: Iterable[str] = ()) -> int:
    """How many ``listed`` stocks have an OK bar read. Refused below ``MIN_COVERAGE`` of the universe file less
    ``gone`` (stocks with no bar that IBKR refused, confirmed: no pull can add them; Changes, 2026-11-16 #4), a
    denominator no later run can shrink otherwise: a half-loaded store (the rebuild loads stocks one by one)."""
    have_ids = set(bars.loc[bars["security_id"].isin(listed), "security_id"].unique())
    base = len(listed - (set(gone) - have_ids))
    have = len(have_ids)
    if not base or have < need(base):
        raise SystemExit(f"the store holds bars for {have:,} of {base:,} universe stocks, below {MIN_COVERAGE:.0%}: a "
                         f"report never comes from a half-loaded store")
    return have


def load_answers(db: Path, vintage: dt.datetime) -> pd.DataFrame:
    """The store's answers without bars known at ``vintage`` (``pull_log``: the loader's refused and empty answers,
    Juno's R4-1): ``security_id``, ``answer``, ``known_at``. None in a store made before the log."""
    import duckdb

    con = duckdb.connect(str(db), read_only=True)
    try:
        con.execute("SET TimeZone = 'UTC'")
        if not con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'pull_log'").fetchone()[0]:
            return pd.DataFrame({"security_id": pd.Series(dtype=object), "answer": pd.Series(dtype=object),
                                 "known_at": pd.Series(dtype="datetime64[ns, UTC]")})
        df = con.execute("""SELECT security_id, answer, epoch_us(known_at) AS known_us FROM pull_log WHERE known_at <= ?
                            ORDER BY security_id, known_at""", [as_utc(vintage, "vintage")]).df()
    finally:
        con.close()
    df["known_at"] = pd.to_datetime(df.pop("known_us"), unit="us", utc=True)
    return df


class Answers(NamedTuple):
    """What the store's answers without bars say, per universe stock, after its newest pull with bars (every answer,
    for a stock with no bar). ``credit``: the newest refusal of each stock refused on two pulls ``CONFIRM`` apart, both
    after its newest empty answer too (R5-3), which counts as a pull that returned no later bar (Changes, 2026-11-16 #4
    and #5). ``once``: stocks refused so, not yet confirmed (stale until a later pull confirms). ``empty``: stocks with
    an empty answer, never counted as ended."""
    credit: pd.Series
    once: frozenset[str]
    empty: frozenset[str]


def read_answers(answers: pd.DataFrame, pulled: pd.Series, listed: set[str]) -> Answers:
    """``answers`` (``load_answers``) of the ``listed`` stocks, read against ``pulled``, each stock's newest pull with
    bars (a stock missing from it has no bar). A refusal counts only after the stock's newest answer from a contract
    IBKR qualified, a pull with bars or an empty answer: either supersedes the refusals before it (Juno's R5-3;
    Changes, 2026-11-16 #5)."""
    mine = answers[answers["security_id"].isin(listed)]
    # No universe stock with a bar: every answer counts, and presence then says why the report stops (Juno's R6-3 c;
    # pandas cannot map onto an empty Series of times).
    since = (mine["security_id"].map(pulled) if len(pulled) else
             pd.Series(pd.NaT, index=mine.index, dtype="datetime64[ns, UTC]"))
    mine = mine[since.isna() | (mine["known_at"] > since)]
    empty, refusals = mine[mine["answer"] == EMPTY], mine[mine["answer"] == UNKNOWN_CONTRACT]
    qualified: dict[str, pd.Timestamp] = {}  # each stock's newest empty answer
    for sid, at in zip(empty["security_id"], empty["known_at"]):
        qualified[sid] = max(at, qualified.get(sid, at))
    after = [sid not in qualified or at > qualified[sid]
             for sid, at in zip(refusals["security_id"], refusals["known_at"])]
    refusals = refusals.loc[pd.Series(after, index=refusals.index, dtype=bool)]
    refused = refusals.groupby("security_id")["known_at"].agg(["min", "max"])
    sure = refused["max"] - refused["min"] >= CONFIRM
    return Answers(credit=refused.loc[sure, "max"], once=frozenset(refused.index[~sure]),
                   empty=frozenset(empty["security_id"]))


def refusal_cap(n: int, at: dt.datetime, *, rate: Fraction = REFUSAL_RATE, since: dt.date = REFUSAL_FROM) -> int:
    """How many of the universe file's ``n`` stocks may carry a confirmed refusal known at ``at``: ``rate`` of them
    (``REFUSAL_RATE``) for each ``REFUSAL_DAYS`` since ``since`` (``REFUSAL_FROM``; whole days to ``at``'s UTC date),
    rounded down."""
    days = max((as_utc(at, "vintage").date() - since).days, 0)
    return math.floor(n * rate * Fraction(days, REFUSAL_DAYS))


def bars_cap(n: int, at: dt.datetime) -> int:
    """How many of the universe file's ``n`` stocks may carry a confirmed refusal known at ``at`` while they have bars
    (VH05_PREREG Changes, 2026-12-03 #8): ``REFUSAL_BARS_RATE`` of them for each ``REFUSAL_DAYS`` since
    ``REFUSAL_BARS_FROM``, the rebuild's first day, in whole days to ``at``'s UTC date, rounded down."""
    return refusal_cap(n, at, rate=REFUSAL_BARS_RATE, since=REFUSAL_BARS_FROM)


def refused_in_a_row(order: Sequence[str], refused: Iterable[str]) -> list[str]:
    """The longest stretch of consecutive stocks in ``order`` (the universe file) that all carry a confirmed refusal;
    the first such stretch when several are as long."""
    marked, length, start, n = set(refused), 0, 0, 0
    for i, sid in enumerate(order):
        n = n + 1 if sid in marked else 0
        if n > length:
            length, start = n, i - n + 1
    return list(order[start:start + length])


class RefusalCheck(NamedTuple):
    """What the refusal check read, for the report. ``cap``: ``refusal_cap``. ``longest``: for the file (``"file"``)
    and for each of ``PARTS``, the group with the longest stretch of confirmed refusals in a row, read in the file's
    order, and that stretch (the first group, by name, when several are as long; ``""`` for the file).
    ``counts``: for each of ``PARTS``, each group's (confirmed refusals, stocks). Read with the stocks that have bars
    (VH05_PREREG Changes, 2026-12-03 #8): ``cap`` is then the cap of the stocks with no bar read, ``cap_bars`` that of
    the stocks with bars (``bars_cap``), and ``split`` their two counts (without a bar, with bars); both are None when
    one cap reads every confirmed refusal (``check_refusals`` without ``have``, as VH-07 calls it)."""
    cap: int
    longest: dict[str, tuple[str, list[str]]]
    counts: dict[str, dict[str, tuple[int, int]]]
    cap_bars: int | None = None
    split: tuple[int, int] | None = None


def check_refusals(credit: pd.Series, order: Sequence[str], at: dt.datetime,
                   parts: Mapping[str, Mapping[str, Sequence[str]]],
                   have: Iterable[str] | None = None) -> RefusalCheck:
    """Stop when the confirmed refusals of the universe file's stocks (``Answers.credit``) look like a fault refusing
    live contracts, not like delistings: more than ``refusal_cap`` of them, or ``REFUSAL_RUN`` or more in a row of the
    file (Juno's round 5, R5-1; VH05_PREREG Changes, 2026-11-16 #5), or of one group of ``parts``
    (``universe_parts``: one exchange's or one type's stocks, each in the file's order; Juno's round 6, R6-1; Changes
    #6). Counted, they would turn off the half-loaded-store guard (F1) and the stale guard (R3-1) for the stocks they
    hit. With ``have``, the universe stocks with an OK bar read (VH05_PREREG Changes, 2026-12-03 #8), the cap is read
    in two parts: ``refusal_cap`` bounds the refused stocks with no bar read, and ``bars_cap`` those with bars; the
    stretches in a row read them all together. Return what was read, for the report."""
    n = len(set(order))
    cap = refusal_cap(n, at)
    fix = ("re-pull them (a later pull with bars, or an empty answer, supersedes a refusal), then report; if they are "
           "real delistings, the cap changes only by a dated Changes entry")
    cap_bars: int | None = None
    split: tuple[int, int] | None = None
    if have is None:
        if len(credit) > cap:
            raise SystemExit(f"IBKR refused {len(credit):,} of the universe file's {n:,} stocks on two pulls "
                             f"{apart()}, more than the cap of {cap:,} ({float(REFUSAL_RATE):.0%} of them for each "
                             f"{REFUSAL_DAYS} days since {REFUSAL_FROM}): that looks like a fault, not like delistings; "
                             f"{fix}")
    else:
        with_bars = credit.index.isin(list(set(have)))
        split = (int((~with_bars).sum()), int(with_bars.sum()))
        if split[0] > cap:
            raise SystemExit(f"IBKR refused {split[0]:,} of the universe file's {n:,} stocks on two pulls {apart()}, "
                             f"more than the cap of {cap:,} ({float(REFUSAL_RATE):.0%} of them for each {REFUSAL_DAYS} "
                             f"days since {REFUSAL_FROM}): that looks like a fault, not like delistings; {fix} (these "
                             f"{split[0]:,} have no bar read; the stocks with bars have their own cap, VH05_PREREG "
                             f"Changes, 2026-12-03 #8)")
        cap_bars = bars_cap(n, at)
        if split[1] > cap_bars:
            raise SystemExit(f"IBKR refused {split[1]:,} of the universe file's stocks with bars on two pulls "
                             f"{apart()}, after their newest pull with bars, more than their cap of {cap_bars:,} "
                             f"({float(REFUSAL_BARS_RATE):.0%} of the file's {n:,} stocks for each {REFUSAL_DAYS} days "
                             f"since {REFUSAL_BARS_FROM}, VH05_PREREG Changes, 2026-12-03 #8): that looks like a fault, "
                             f"not like contracts ending; {fix}")
    marked = set(credit.index)
    longest: dict[str, tuple[str, list[str]]] = {}
    for name, groups in (("file", {"": order}), *((p, parts[p]) for p in PARTS)):
        group, row = "", []
        for g in sorted(groups):  # the first group by name, when several stretches are as long
            stretch = refused_in_a_row(groups[g], marked)
            if len(stretch) > len(row):
                group, row = g, stretch
        longest[name] = (group, row)
        if len(row) >= REFUSAL_RUN:
            where = ("the universe file" if name == "file" else
                     f"the universe file's {group} stocks (one {name}'s, read in the file's order)")
            raise SystemExit(f"IBKR refused {len(row):,} stocks in a row of {where} ({row[0]} to {row[-1]}) on two "
                             f"pulls {apart()}: delistings are scattered, a fault (an exchange, a type of stock, a "
                             f"lost connection) is not; {fix}")
    counts = {p: {g: (len(marked.intersection(ids)), len(set(ids))) for g, ids in sorted(parts[p].items())}
              for p in PARTS}
    return RefusalCheck(cap, longest, counts, cap_bars, split)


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


def stock_reach(bars: pd.DataFrame, calendar: MarketCalendar, refused: pd.Series | None = None) -> pd.DataFrame:
    """Per stock (the index): ``first`` and ``last``, its first and last bar read; ``pulled``, its newest pull read
    (the newest ``known_at``: each pull stores every bar again, velocity/data/store.py); ``reach_pull``, the later of
    its last bar and the last panel session that closed before its newest pull; and ``reach``, the latest panel
    session it reaches: ``reach_pull``, or the last session that closed before its confirmed refusal (``refused``:
    ``Answers.credit``) if later, because a confirmed refusal counts as a pull that returned no later bar (Changes,
    2026-11-16 #4). A stock pulled (or refused) after a session closed, with no bar on or after it, stopped trading
    before it; a stock with neither has not been pulled since (stale): it is unknown there, not ended, and it holds
    the cut back."""
    sessions = sorted(pd.Timestamp(s) for s in bars["session"].unique())
    closes = [calendar.close_utc(s.date()) for s in sessions]

    # The last panel session closed before each time, strictly: a pull or refusal stamped at a close does not count
    # that session (round 4's rule; Juno's R5-2 tests it, Changes, 2026-11-16 #5).
    def closed_before(times: Iterable[object]) -> list[pd.Timestamp]:
        ks = [bisect.bisect_left(closes, pd.Timestamp(t).to_pydatetime()) if pd.notna(t) else 0 for t in times]
        return [sessions[k - 1] if k else pd.NaT for k in ks]

    g = bars.groupby("security_id")
    out = pd.DataFrame({"first": g["session"].min(), "last": g["session"].max(), "pulled": g["known_at"].max()})
    credit = refused if refused is not None else pd.Series(dtype="datetime64[ns, UTC]")
    out["refused"] = credit.reindex(out.index)
    out["reach_pull"] = [max(last, p) if pd.notna(p) else last
                         for last, p in zip(out["last"], closed_before(out["pulled"]))]
    out["reach"] = [max(r, c) if pd.notna(c) else r for r, c in zip(out["reach_pull"], closed_before(out["refused"]))]
    return out


class RunCut(NamedTuple):
    """A run's cut: the latest session that ``MIN_COVERAGE`` of its stocks reach. ``members``: its stocks, the
    universe stocks with a bar on or before its signal session, less those that a pull after the signal's close shows
    had stopped trading before it (last bar before the signal, reach on or after it). ``ended``: the stocks counted as
    reaching the cut only by a pull after its close (they stopped trading). ``stale``: the stocks last pulled before
    the signal session closed, unknown since; over ``1 - MIN_COVERAGE`` of them put the cut before the signal, so the
    run waits (Juno's round 3, R3-1). ``refused``: the ``ended`` stocks that reach the cut only by a confirmed refusal
    (Changes, 2026-11-16 #4). ``taken_out``: the stocks with a bar on or before the signal that are not ``members``
    only by a confirmed refusal: by their pulls alone they would be stale (Juno's R5-1; Changes, 2026-11-16 #5).
    ``cut`` is None only when the run has no stocks."""
    cut: pd.Timestamp | None
    members: int
    reached: int
    ended: int
    stale: int
    refused: int = 0
    taken_out: int = 0


def run_cut(reach: pd.DataFrame, listed: set[str], signal: pd.Timestamp) -> RunCut:
    """The cut of the run whose signal session is ``signal``, from ``stock_reach`` of the universe stocks."""
    before = reach[reach.index.isin(listed) & (reach["first"] <= signal)]
    stopped = (before["last"] < signal) & (before["reach"] >= signal)  # stopped before the signal: not its stocks
    taken_out = int((stopped & (before["reach_pull"] < signal)).sum())  # so only by a confirmed refusal
    mine = before[~stopped]
    if mine.empty:
        return RunCut(None, 0, 0, 0, 0, 0, taken_out)
    cut = pd.Timestamp(mine["reach"].sort_values(ascending=False).iloc[need(len(mine)) - 1])
    ok = mine["reach"] >= cut
    return RunCut(cut, len(mine), int(ok.sum()), int((ok & (mine["last"] < cut)).sum()),
                  int((mine["reach"] < signal).sum()), int((ok & (mine["reach_pull"] < cut)).sum()), taken_out)


def hold_after_pending(runs: pd.DataFrame) -> pd.DataFrame:
    """The decision reads the v2.3+ runs in order, up to the first one still pending (VH05_PREREG Changes,
    2026-11-16): a later run measured at H = 20 on its own cut is held (``held``; pending, its H = 20 numbers set
    aside) until every run before it is measured or unmeasured for good. Each run has its own cut, so without this a
    run measured late would enter the decision's sequence ahead of runs already read; with one panel end that could not
    happen. The other horizons, descriptive, are left as measured. A held run's H = 20 exit and picks used are set
    aside with its d, so its H = 20 numbers are frozen together, at the first recorded report that shows it measured
    (Juno's R4-2; Changes, 2026-11-16 #4)."""
    h = vh05.H_PRIMARY
    out = runs.copy()
    ours = out["family"] == vh05.FAMILY_PRIMARY
    waiting = out.loc[ours & out["pending"], "run"]
    after = out["run"] > waiting.min() if len(waiting) else pd.Series(False, index=out.index)
    held = ours & ~out["pending"] & out[f"matured{h}"] & out[f"d{h}"].notna() & after
    out["held"] = held
    out.loc[held, [f"d{h}", f"d{h}_2x"]] = np.nan
    out[f"exit{h}"] = out[f"exit{h}"].mask(held)
    out["n_used"] = out["n_used"].astype("Int64").mask(held)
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
    gone: int = 0  # universe stocks with no bar that IBKR refused, confirmed: out of the presence count
    refused: int = 0  # universe stocks with bars and a confirmed refusal since their newest pull with bars
    once: int = 0  # refused since, not yet confirmed
    empty: int = 0  # with an empty answer since
    refusal: RefusalCheck | None = None  # the refusal check: the cap, the longest stretches, the counts by group
    # The same check on the answers known at run time (VH05_PREREG Changes, 2026-12-03 #8, Juno's R8-1), and that time
    refusal_now: RefusalCheck | None = None
    answers_at: dt.datetime | None = None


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
            f"{f', {c.refused:,} of them refused' if c.refused else ''}{f', {c.stale:,} stale' if c.stale else ''}"
            f"{f', {c.taken_out:,} taken out by refusal' if c.taken_out else ''})")


def apart() -> str:
    """The confirmation gap in words, as reports print it."""
    return f"at least {CONFIRM.days} day{'' if CONFIRM.days == 1 else 's'} apart"


def refusal_text(check: RefusalCheck | None) -> str:
    """The report's words on the refusal check (VH05_PREREG Changes, 2026-11-16 #5 and #6): the cap, the confirmed
    refusals by exchange and by type, and the longest stretch of them in a row of the file and of one group's stocks."""
    if check is None:
        return ""

    def stretch(name: str, of: str) -> str:
        group, row = check.longest.get(name, ("", []))
        ends = "" if not row else row[0] if len(row) == 1 else f"{row[0]} to {row[-1]}"
        return f"{len(row):,} of {of}" + (f" ({f'{group}: ' if group else ''}{ends})" if row else "")

    by = "; ".join(f"by {p}: " + ", ".join(f"{g} {k:,} of {n:,}" for g, (k, n) in check.counts.get(p, {}).items())
                   for p in PARTS)
    rows = "; ".join(stretch(name, of) for name, of in (("file", "the file"), ("exchange", "one exchange's stocks"),
                                                         ("type", "one type's stocks")))
    registered = (f"the cap of {check.cap:,} ({float(REFUSAL_RATE):.0%} of the universe file for each {REFUSAL_DAYS} "
                  f"days since {REFUSAL_FROM})")
    if check.cap_bars is None or check.split is None:
        return (f"within {registered}; {by}. The longest stretch of them in a row, read in the file's order: {rows}. "
                f"More than the cap, or {REFUSAL_RUN} in a row of the file or of one exchange's or one type's stocks, "
                f"stops the report, as a fault (VH05_PREREG Changes, 2026-11-16 #5 and #6).")
    return (f"{check.split[0]:,} of them without a bar read, within {registered}, and {check.split[1]:,} with bars, "
            f"within the cap of {check.cap_bars:,} ({float(REFUSAL_BARS_RATE):.0%} of the universe file for each "
            f"{REFUSAL_DAYS} days since {REFUSAL_BARS_FROM}); {by}. The longest stretch of them in a row, read in the "
            f"file's order: {rows}. More than either cap, or {REFUSAL_RUN} in a row of the file or of one exchange's or "
            f"one type's stocks, stops the report, as a fault (VH05_PREREG Changes, 2026-11-16 #5 and #6, and "
            f"2026-12-03 #8).")


def answers_now_text(check: RefusalCheck | None, at: dt.datetime | None, vintage: dt.datetime) -> str:
    """The report's words on the refusal check read on the answers known at run time (VH05_PREREG Changes, 2026-12-03
    #8, Juno's R8-1)."""
    if check is None or at is None or check.split is None or check.cap_bars is None:
        return ""
    lead = (f"- **IBKR's answers known at run time** ({at.isoformat()}; VH05_PREREG Changes, 2026-12-03 #8, Juno's "
            f"R8-1): the refusal stop also reads every answer known when the report is made, on the run's UTC date, so "
            f"a vintage inside a loader pass cannot hide the refusals the pass confirmed later. It gives no reach, cut "
            f"or presence: those read the answers known at the vintage.")
    if at == vintage:
        return f"{lead} The vintage is the run time, so these are the answers above."
    return (f"{lead} Confirmed refusals then: {check.split[0] + check.split[1]:,}, {check.split[0]:,} without a bar "
            f"read (cap {check.cap:,}) and {check.split[1]:,} with bars (cap {check.cap_bars:,}), counted against each "
            f"stock's newest pull with bars read at the vintage.")


def used_cell(row: pd.Series) -> str:
    return "n/a" if pd.isna(row["n_used"]) else f"{int(row['n_used'])} of {row['n_picks']}"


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
        f"the vintage" + (f"; {prov.gone:,} more have none and IBKR refused them on two pulls {apart()}, so they "
                          f"leave the count" if prov.gone else "") +
        f" ({prov.present / (prov.universe - prov.gone):.1%}"
        f"{f' of {prov.universe - prov.gone:,}' if prov.gone else ''}; at least {MIN_COVERAGE:.0%} needed, else the "
        f"store is half-loaded and no report is written). Sessions {day(prov.first)} to {day(prov.store_last)}; "
        f"{prov.stocks:,} stocks, {prov.bars:,} bars.",
        f"- **IBKR's answers without bars** (the store's `pull_log`, known at the vintage; VH05_PREREG Changes, "
        f"2026-11-16 #4), counted for each universe stock since its newest pull with bars: {prov.refused:,} stocks "
        f"with bars refused on two pulls {apart()}, counted as having ended at their last bar; {prov.once:,} refused "
        f"but not yet confirmed (stale, or missing from presence, until a later refusal confirms); {prov.empty:,} "
        f"with an empty answer, never counted as ended. A refusal counts only after the stock's newest pull with bars "
        f"and its newest empty answer. Confirmed refusals in all: {prov.gone + prov.refused:,}, "
        f"{refusal_text(prov.refusal)}",
        *[line for line in (answers_now_text(prov.refusal_now, prov.answers_at, prov.vintage),) if line],
        f"- **Each run's cut** (VH05_PREREG Changes, 2026-11-16): a run is measured on the panel up to its cut, the "
        f"latest session that at least {MIN_COVERAGE:.0%} of its stocks reach. Its stocks are the universe stocks "
        f"with a bar on or before its signal session, less those that a pull (or a confirmed refusal: \"taken out by "
        f"refusal\") after the signal's close shows had stopped trading before it. A stock reaches its last bar, or "
        f"the last session closed before its newest pull or its confirmed refusal if later (\"ended\": a stock that reaches the cut only so, having stopped trading; "
        f"\"refused\", those of them that reach it only by a refusal); one last pulled before "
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
                     f"{used_cell(r)} | {pct(r[f'd{h}'])} | {pct(r[f'd{h}_2x'])} | {pct(r['d5'])} | "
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
                               day(c.cut if c else None), "" if pd.isna(r["n_used"]) else str(int(r["n_used"])),
                               exact(r[f"d{h}"]), exact(r[f"d{h}_2x"]),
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
    measured runs is not built yet). Then the data guards: no confirmed refusals that look like a fault, among the
    answers known at the vintage or among those known now (VH05_PREREG Changes, 2026-12-03 #8), no half-loaded store and
    no hole at a signal session. A verdict reached by a dry run elsewhere is not written."""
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
    order = universe_order(universe)
    parts = universe_parts(universe)
    listed = set(order)
    read = load_bars(db, start, at.date(), at)
    bars = read[read["security_id"].isin(listed)]  # the broad universe only (PREREG, "Matched controls")
    pulled = bars.groupby("security_id")["known_at"].max()
    have = set(bars["security_id"])
    told = read_answers(load_answers(db, at), pulled, listed)
    # Before any guard that reads them (R5-1, R6-1); the stocks with bars have their own cap (Changes, 2026-12-03 #8)
    refusal = check_refusals(told.credit, order, at, parts, have)
    # Juno's R8-1 (Changes #8): the same stop on every answer known now, on today's UTC date, against the pulls with
    # bars read at the vintage (a pull with bars after it supersedes nothing here: the stricter reading). A vintage
    # inside a loader pass sees only the refusals confirmed by then; the answers known now show the whole pass. This
    # reading only stops: reach, the cuts and presence keep the answers known at the vintage.
    told_now = told if at == now else read_answers(load_answers(db, now), pulled, listed)
    try:
        refusal_now = check_refusals(told_now.credit, order, now, parts, have)
    except SystemExit as exc:
        raise SystemExit(f"on IBKR's answers known now ({now.isoformat()}), not only those known at the vintage "
                         f"({at.isoformat()}; VH05_PREREG Changes, 2026-12-03 #8, Juno's R8-1): {exc}") from exc
    gone = set(told.credit.index) - have
    present = presence(bars, listed, gone)
    cal = MarketCalendar()
    first, store_last = bars["session"].min(), bars["session"].max()
    signal_of = {run: vh05.calendar_signal(known.to_pydatetime(), cal)
                 for run, known in picks.groupby("run")["known_at"].first().items()}
    signals = signal_coverage(bars, listed, sorted({s for s in signal_of.values() if first <= s <= store_last}))
    thin = thin_signals(signals)
    if thin:
        raise SystemExit(f"signal sessions missing bars for over {1 - MIN_COVERAGE:.0%} of the stocks trading then: "
                         f"{', '.join(thin)}; a hole there thins the control pool: re-pull, then report")
    reach = stock_reach(bars, cal, told.credit)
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
                      stocks=bars["security_id"].nunique(), bars=len(bars), gone=len(gone),
                      refused=len(told.credit) - len(gone), once=len(told.once), empty=len(told.empty),
                      refusal=refusal, refusal_now=refusal_now, answers_at=now)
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
