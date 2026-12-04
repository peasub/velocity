"""Run VH-07, the loss-streak pause against random removal (S08-P12; docs/studies/VH07_PREREG.md and its dated
Changes). Read-only on every store. No IBKR, no network, no orders.

    .venv/bin/python scripts/run_vh07.py null --out-dir <scratch> [--workers 4]   # the null guard alone, no data
    .venv/bin/python scripts/run_vh07.py run --period design --vintage 2026-12-01T00:00Z --out-dir docs/studies
    .venv/bin/python scripts/run_vh07.py run --period verdict --vintage <the rebuild's> --out-dir docs/studies

``run`` needs the Mac's broad store (S08-P08, S08-P06's rebuild) and refuses without it: the cloud has none, and no
number is ever invented. The design period (2007-2018) runs first and only checks the code. The verdict period (signal
closes from 2019-01-01 to 2026-09-30) is read once, from a clean, full clone, with the reviewed pre-registration and
rules as code, after a committed design report from the same rules and a clean tree (Juno's runner review, P3-3), and
only after the null guard (Changes, first entry, item 2, as the second entry amends it) has fixed L, B and any cap on
synthetic books and reproduced the reviewed guard (P3-2), before any data is read. ``null`` runs that guard alone and
writes its report, for Juno's check of the null code (VH07_PREREG :164; Juno's round 3, R3-P3-1). Reports are new
dated files, never an overwrite: ``VH07_RESULT_<PERIOD>_<date>.md`` and ``VH07_NULL_GUARD_<date>.md``.

The rules, the verdict's wiring included, live in ``velocity/studies/vh07.py`` and the other pinned modules; this
runner reads, checks and writes (Juno's runner review, P2-1).
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import importlib.util
import math
import os
import platform
import re
import signal
import sys
import threading
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "resources"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from velocity_resources.stats import study_stats  # noqa: E402

from velocity.data import volume as data_volume  # noqa: E402
from velocity.data.bars import as_utc  # noqa: E402
from velocity.data.calendar import MarketCalendar  # noqa: E402
from velocity.studies import overfit as study_overfit  # noqa: E402
from velocity.studies import panel as study_panel  # noqa: E402
from velocity.studies import stats as study_tests  # noqa: E402
from velocity.studies import vh as study_vh  # noqa: E402
from velocity.studies import vh07  # noqa: E402
from velocity.studies.panel import add_features, costs_round_trip, forward, load_panel, split_series  # noqa: E402


def _script(name: str) -> ModuleType:
    """Another runner's module, loaded once under ``vh07_<name>`` (a dataclass needs its module in sys.modules)."""
    key = f"vh07_{name}"
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[key] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


common = _script("run_vh_studies")  # VH_COMMON's caveats
rv5 = _script("run_vh05")  # VH-05's git guard, presence rule, refusal check and thin-signal rule, reused unchanged
overfit_checks = _script("run_overfit_checks")  # the registered trials: their effective Sharpe ratios and their count

STUDIES = ROOT / "docs" / "studies"
PREREG = STUDIES / "VH07_PREREG.md"
# The pre-registration as amended by its third Changes entry (2026-12-04: VH-07 adopts VH05_PREREG Changes #8's two
# caps and its stop on the answers known at run time; ``refusal_stop``), pinned by Quinn with the entry and recorded
# in the newest S08-P12 note; Juno's review of it is due before VH-07's design run, and the entry's commit is merged
# into main only after it. The second entry's text, checked by Juno's round 3 (PASS;
# docs/reviews/S08-P12_REVIEW_ROUND3_2026-11-18.md), was
# 9daef03e854638ec2eb8b035c54b2547533d6079693e1b435f694f8187adc71c; the first entry's
# 793be1d4a8ded6f92b95447fdccba1b68f96a61b79f677adb7d93c423282251e; the registered text
# 2f82c0f752302ca491648ac60b883f6f9d5adb527408ab831f221adb4a3df035. A run under any other text stops.
PREREG_SHA256 = "cfb2a6c8f270eb388e92f94141ce3fbcaa8bf2a3e2ab36e5e1d8fba2c07501cf"
# The rules as code: a change to any of them stops a verdict run (VH-05's F6 guard), and a design report from other
# files cannot serve the verdict. First pinned at the build (2026-11-26); re-pinned on 2026-11-27 with the fixes for
# Juno's runner review (docs/reviews/S08-P12_REVIEW_RUNNER_2026-11-26.md: P2-1, P3-1 to P3-7), for her diff-only
# round 2. Since P2-1 the verdict's wiring is in vh07, and the modules the runner reads rules from are pinned too.
RULES_SHA256: dict[str, str] = {
    # the books, the pause, the centring, the guard, the bars and the verdict's wiring
    "velocity.studies.vh07": "91bc1b6e425d319706bcec80b643704c16f9fa4f22681806f86956bd40958b5d",
    "velocity.studies.stats": "bdb3a429f1d77be3fbcd674caa9ac2c6a9e3d05d61a5494f6bb1342ac1bcc35f",  # the EWC test
    "velocity.studies.overfit": "a28c8170ad493679712115c002db491536cb04445c56e4d7a2a44dc265e1eb37",  # DSR and PBO
    "velocity.studies.panel": "f4448d4b77962851ec57c342d7fee320cea65c3667f95a66b3c28bce91a4e6dd",  # features, loading
    # one id per IBKR contract (``_ids``)
    "velocity.studies.vh": "ac157606bdb2e56d3a19f32de7ae1371a01e699e9d00f23e070f530d188d2ef3",
    # the round lot behind the floor's dollar volume
    "velocity.data.volume": "de094eb3379a519f8d477edd7a492954540dbe3b455b02e2648fb67b2279ab52",
    "velocity_resources.stats.study_stats": "9742d2484fe264d45f386602d401d6a30344ff768c64a0e18816de82c6dc9ea5",  # holm
    # VH-05's presence, refusal and thin-signal rules and its git guards. Re-pinned 2026-12-03 by Quinn (S08-P06,
    # VH05_PREREG Changes #8): VH-05 reads its refusal cap in two parts, by bars, when ``check_refusals`` is given the
    # stocks with bars, and also on the answers known at run time. Since VH07_PREREG Changes, third entry (2026-12-04),
    # this runner gives them and reads the run time's answers too (``refusal_stop``), with this file unchanged. A design
    # report made under another pin cannot serve a verdict under this one. A change here that alters a rule VH-07 reads
    # needs a VH07_PREREG dated entry first; a re-pin that alters none needs Juno's check. Was
    # 290f4af9806a84fa19a2afd369fe5de369dfe03f32254518bbb70fcd0d013a87 (Changes #7, pin only), and before it
    # a20477136af4a81c78ba90309e9a73f28d96ae47e0894bd9f2797c6851b3a542.
    "scripts/run_vh05.py": "c84f405c4f551531b227008fea7a9af2b35ade56daf441824149417bc3d5b478",
}
RULE_MODULES: dict[str, ModuleType] = {
    "velocity.studies.vh07": vh07, "velocity.studies.stats": study_tests, "velocity.studies.overfit": study_overfit,
    "velocity.studies.panel": study_panel, "velocity.studies.vh": study_vh, "velocity.data.volume": data_volume,
    "velocity_resources.stats.study_stats": study_stats, "scripts/run_vh05.py": rv5}
# The null guard as Juno's runner review ran it at the pins (1,000 paths per model, 1,000 books, M = 200, W = 404;
# "My independent recomputation", item 3) and checked for a bug (:223; R3-P3-1): none. Kai reproduced it on
# 2026-11-27 from a clean clone (Python 3.12.3, numpy 2.5.4). The verdict run recomputes the guard and stops unless it
# gives this outcome, flags included, to 3 decimals (P3-2): a changed guard is reviewed and pinned again first.
REVIEWED_GUARD: dict[str, object] = {
    "rounds": 1, "L": 0.0, "B": 22, "capped": False, "lost power": ("G",), "lean against the pause": (),
    "G": {"mean t": 0.007, "size": {22: 0.027, 16: 0.030, 11: 0.033, 8: 0.029},
          "rule": {22: 0.010, 16: 0.011, 11: 0.011, 8: 0.010}},
    "I": {"mean t": 0.012, "size": {22: 0.041, 16: 0.041, 11: 0.039, 8: 0.036},
          "rule": {22: 0.014, 16: 0.018, 11: 0.020, 8: 0.016}},
}
REGISTERED_FLOOR = (Decimal("5"), Decimal("5000000"))  # VH_COMMON's universe: price >= $5, dollar volume >= $5M
UNIVERSE = ROOT / "docs" / "research" / "BROAD_UNIVERSE_2026-10-12.csv"
DATA = Path.home() / "velocity-data"
DB = DATA / "broad.duckdb"
SPY_DB = DATA / "bars.duckdb"
SPY = "ARCA:SPY"
# Signal closes. The verdict's end is fixed by the registration (the window of S05-P08), not by the run's date.
PERIODS = {"design": (dt.date(2007, 1, 1), dt.date(2018, 12, 31)),
           "verdict": (dt.date(2019, 1, 1), dt.date(2026, 9, 30))}
LEAD_DAYS = 420  # calendar days of bars before the first signal: 252 sessions of history (VH_COMMON, Changes)
BATCH = 200  # stocks per store read
RESULT, NULL_REPORT = "VH07_RESULT_", "VH07_NULL_GUARD_"
VERDICT, DESIGN = f"{RESULT}VERDICT_", f"{RESULT}DESIGN_"
STOPPED = "VH-07 stopped after the verdict was computed"  # what the operator is told then (``record_stop``)
Git = Callable[..., str]

VH07_CAVEAT = (
    "**VH-07 caveats** (VH07_PREREG, \"Caveats on every result\"): survivorship cuts both ways here, and delisted "
    "losers cluster in bad markets, where streaks start, so the data likely shows fewer streaks there than a live book "
    "would have met (INFERRED); P's removed entries and R's draws come from the same survivors. Split basis: D18's "
    "$150 cap, the $5 planned loss and the per-share commission read split-adjusted prices, so share counts are off by "
    "the later split ratio. Not the live book: the picks are random, from the broad universe, not SI2601's or the "
    "Orchestrator's (ADR-013); no arm sells at a stop, while D18 rests one on every position, so stops would close "
    "losers sooner and streaks would come sooner (INFERRED); D18's halts are off. Costs and slippage: IBKR Fixed with "
    "the $1 minimum always charged and flat 10 bps a side (no tick floor, docs/PARITY.md); q is sized at 10 bps for "
    "both readings, so the 2x reading re-prices the same trades (Changes, first entry, item 8, a stated departure "
    "from S08-P07 §5.4).")


# ------------------------------------------------------------------------------------------------ the guards

def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_prereg(path: Path = PREREG, pin: str = PREREG_SHA256) -> str:
    """Stop unless the pre-registration is the reviewed text."""
    got = sha256(path)
    if got != pin:
        raise SystemExit(f"{path.name} hashes to {got}, not the reviewed {pin}: a run follows the reviewed text only")
    return got


def check_rules(pins: Mapping[str, str] = RULES_SHA256) -> dict[str, str]:
    """Stop unless every module of the rules as code is the reviewed file and VH_COMMON's floor is the registered one;
    return each module's SHA-256 for the report."""
    if set(pins) != set(RULE_MODULES):
        raise SystemExit(f"the rule pins name {sorted(pins)}, not the modules the runner checks {sorted(RULE_MODULES)}")
    got = rule_hashes()
    changed = [name for name in sorted(pins) if got[name] != pins[name]]
    if changed:
        raise SystemExit(f"the rules as code changed since review ({', '.join(changed)}): a verdict run uses the "
                         f"reviewed code only; review the change, then pin the new SHA-256 in scripts/run_vh07.py")
    check_floor()
    return got


def rule_hashes() -> dict[str, str]:
    return {name: sha256(Path(str(module.__file__))) for name, module in sorted(RULE_MODULES.items())}


def check_floor() -> None:
    floor = (study_panel.MIN_PRICE, study_panel.MIN_DOLLAR_VOLUME_20D)
    if floor != REGISTERED_FLOOR:
        raise SystemExit(f"the universe floor is price >= {floor[0]} and dollar volume >= {floor[1]}, not VH_COMMON's "
                         f"registered {REGISTERED_FLOOR[0]} and {REGISTERED_FLOOR[1]}")


@dataclass(frozen=True)
class Design:
    """A design report as the verdict guard reads it (``read_design``)."""
    path: Path
    problems: tuple[str, ...]  # why it cannot serve the verdict; empty when it can
    series: str | None  # its saved weekly series' file name, beside the stores
    series_sha: str | None
    store: str | None  # the store it read, and at which vintage
    vintage: str | None
    newer: tuple[str, ...] = ()  # the newer design reports that cannot serve, with why (``verdict_guard``)


CODE_RE = re.compile(r"^- \*\*Code:\*\* commit `[^`]*` \((clean tree|with uncommitted changes)\); "
                     r"the rules as code \(SHA-256\): (.*?)\. Python ")
RULE_RE = re.compile(r"`([^`]+)` `([0-9a-f]{64})`")
PREREG_RE = re.compile(r"Pre-registration `docs/studies/VH07_PREREG\.md`, SHA-256 `([0-9a-f]{64})`")
DATA_RE = re.compile(r"^- \*\*Data:\*\* `([^`]+)` read-only at vintage (\S+) \(last closed session ")
SERIES_RE = re.compile(r"^Weekly series saved beside the stores \(never committed\): `([^`]+)`, "
                       r"SHA-256 `([0-9a-f]{64})`\.$")
DESIGN_NAME = re.compile(rf"^{DESIGN}(\d{{4}}-\d{{2}}-\d{{2}})(?:_(\d+))?\.md$")


def read_design(path: Path, rules: Mapping[str, str] = RULES_SHA256, pin: str = PREREG_SHA256) -> Design:
    """Whether a design report can serve the verdict (Juno's runner review, P3-3): the registered design period and
    counts, the reviewed pre-registration, the pinned rules as code, a clean tree, and a saved weekly series."""
    lines = path.read_text(encoding="utf-8").splitlines()
    problems = []
    if not lines or lines[0] != title_line("design", *PERIODS["design"]):
        problems.append("not the registered design period")
    if books_line(vh07.BOOKS, vh07.SHUFFLES, vh07.DRAWS) not in lines:
        problems.append("not the registered books, permutations and draws")
    if {m.group(1) for m in map(PREREG_RE.search, lines) if m} != {pin}:
        problems.append("not the reviewed pre-registration")

    def one(regex: re.Pattern[str], missing: str) -> re.Match[str] | None:
        found = [m for m in map(regex.match, lines) if m]
        if len(found) != 1:
            problems.append(missing)
        return found[0] if len(found) == 1 else None

    code = one(CODE_RE, "no code line")
    if code is not None and code.group(1) != "clean tree":
        problems.append("run with uncommitted changes")
    if code is not None and dict(RULE_RE.findall(code.group(2))) != dict(rules):
        problems.append("not the pinned rules as code")
    saved, data = one(SERIES_RE, "no saved weekly series"), one(DATA_RE, "no data line")
    return Design(path, tuple(problems), *(saved.groups() if saved else (None, None)),
                  *(data.groups() if data else (None, None)))


def _design_order(path: Path) -> tuple[str, int, str]:
    m = DESIGN_NAME.match(path.name)
    return (m.group(1), int(m.group(2) or 1), str(path)) if m else ("", 0, str(path))


def verdict_guard(out_dir: Path, git: Git, studies: Path = STUDIES, *, series: Path | None = None,
                  rules: Mapping[str, str] = RULES_SHA256, pin: str = PREREG_SHA256) -> Design:
    """One VH-07 verdict run, ever: written under docs/studies, from a full clone with a clean tree (untracked files
    included), never when a VH-07 verdict report exists on disk or anywhere in the repo's history, or a verdict's
    weekly series in the ``series`` folder (a stopped run whose report could not be written leaves only its series;
    Juno's round 3, R3-P3-1), and only after a design run that can serve it (``read_design``). The tree is clean, so a
    design report on disk is committed: the newest that can serve is returned, with the newer ones that cannot
    (reported beside the design condition)."""
    if not rv5.under(out_dir, studies):
        raise SystemExit(f"a verdict run writes under {studies}, not {out_dir}")
    rv5.check_full_history(git)
    done = [str(p) for p in sorted(studies.rglob(f"{VERDICT}*.md"))]
    done += [line for line in git(*rv5.HISTORY_ARGV).splitlines() if Path(line).name.startswith(VERDICT)]
    done += [str(p) for p in sorted(series.glob(f"{weekly_stem('verdict')}*.csv"))] if series is not None else []
    if done:
        raise SystemExit(f"a VH-07 verdict run already exists ({done[0]}): it is never repeated")
    if git(*rv5.STATUS_ARGV).strip():
        raise SystemExit("a verdict run needs a clean tree (commit or remove every change, untracked files included)")
    designs = [read_design(p, rules, pin) for p in sorted(studies.rglob(f"{DESIGN}*.md"), key=_design_order)]
    good = [i for i, d in enumerate(designs) if not d.problems]
    if not good:
        seen = "; ".join(f"{d.path.name}: {', '.join(d.problems)}" for d in designs) or f"none under {studies}"
        raise SystemExit(f"a verdict run needs a committed design report from the registered design period and counts, "
                         f"the reviewed pre-registration, the pinned rules as code and a clean tree, with its saved "
                         f"weekly series (VH07_PREREG :85, the design \"runs first\"; Juno's runner review, P3-3): "
                         f"{seen}")
    newer = designs[good[-1] + 1:]  # sorted oldest first, so every later report has problems
    return replace(designs[good[-1]], newer=tuple(f"{d.path.name} ({', '.join(d.problems)})" for d in newer))


def design_condition(design: Design, folder: Path | None) -> tuple[float, float]:
    """The design period's mean d^c (no L: the design run has no guard) and mean e of the primary at 10 bps, from its
    saved weekly series, which must be the file its report recorded (P3-3)."""
    path = folder / str(design.series) if folder is not None else None
    if path is None or not path.is_file():
        raise SystemExit(f"the design run's weekly series {design.series} ({design.path.name}) is not in {folder}: the "
                         f"verdict restates the design condition from it")
    if sha256(path) != design.series_sha:
        raise SystemExit(f"{path} hashes to {sha256(path)}, not the {design.series_sha} {design.path.name} recorded")
    frame = pd.read_csv(path)
    tag = series_tag(vh07.PRIMARY.name, "10 bps")
    return float(frame[f"dc|{tag}"].mean()), float(frame[f"e|{tag}"].mean())


def require_store(db: Path, what: str = "the broad price store") -> None:
    """Stop when a store is absent: VH-07 runs only on the Mac's stores; the cloud has none, and no number is ever
    invented or read from elsewhere."""
    if not db.exists():
        raise SystemExit(f"no price store at {db} ({what}): VH-07 runs only on the Mac's broad store (S08-P08, "
                         f"S08-P06's rebuild); nothing was read and nothing was written")


@dataclass(frozen=True)
class Provenance:
    """Recorded before any data is read."""
    commit: str
    dirty: bool
    prereg_sha: str
    rules: dict[str, str]
    python: str
    numpy: str


def provenance(git: Git, prereg: Path, pin: str) -> Provenance:
    return Provenance(git(*rv5.HEAD_ARGV).strip(), bool(git(*rv5.STATUS_ARGV).strip()), check_prereg(prereg, pin),
                      rule_hashes(), platform.python_version(), np.__version__)


# ------------------------------------------------------------------------------------------------ calendar

def week_ends(cal: MarketCalendar, start: dt.date, end: dt.date) -> list[dt.date]:
    """The last session of each ISO week, for the sessions from ``start`` to ``end``: the signal closes."""
    days = pd.Series(pd.to_datetime(cal.sessions(start - dt.timedelta(days=7), end + dt.timedelta(days=7))))
    last = days[study_panel.week_ends(days)]
    return [d.date() for d in last if start <= d.date() <= end]


def last_closed(cal: MarketCalendar, vintage: dt.datetime) -> dt.date:
    """The last session whose close is at or before the vintage: no bar after it can be known."""
    return cal.last_closed_session(vintage)


def exit_of_last_entry(cal: MarketCalendar, signal: dt.date) -> dt.date:
    """The exit session of an entry made at ``signal``'s close: 1 + 20 sessions later."""
    days = cal.sessions(signal, signal + dt.timedelta(days=60))
    return days[1 + vh07.HOLD]


def verdict_weeks(cal: MarketCalendar) -> int:
    """W for the null models: the verdict period's signal weeks."""
    return len(week_ends(cal, *PERIODS["verdict"]))


# ------------------------------------------------------------------------------------------------ the null guard

def run_guard(weeks: int, *, paths: int = vh07.NULL_PATHS, books: int = vh07.BOOKS, shuffles: int = vh07.SHUFFLES,
              workers: int = 1, log: Callable[[str], None] = print) -> vh07.Guard:
    """The null guard on synthetic books with the real run's mechanics. Reads no data."""
    nb = vh07.null_books(weeks, books)
    perms = vh07.shuffle_perms(nb, shuffles)
    cache: dict[tuple[str, str], vh07.NullSeries] = {}

    def series(round_: str, model: str) -> vh07.NullSeries:
        if (round_, model) not in cache:
            log(f"null guard: round {round_}, model {model}, {paths} paths ...")
            cache[(round_, model)] = vh07.null_series(model, round_, nb, perms, weeks, paths=paths, workers=workers)
        return cache[(round_, model)]

    return vh07.guard(series, weeks)


def guard_outcome(g: vh07.Guard) -> dict[str, object]:
    """The guard's outcome in ``REVIEWED_GUARD``'s shape: its rounds, L, B, cap and flags, and each model's mean t of
    d^c, size and whole-rule share at each B of the final round, to 3 decimals."""
    out: dict[str, object] = {"rounds": len(g.rounds), "L": round(g.lift, 6), "B": g.b, "capped": g.capped,
                              "lost power": tuple(g.lost_power), "lean against the pause": tuple(g.code_check)}
    for m, c in g.final.items():
        out[m] = {"mean t": round(c.mean_t, 3), "size": {b: round(x, 3) for b, x in c.size.items()},
                  "rule": {b: round(x, 3) for b, x in c.rule.items()}}
    return out


def guard_differences(g: vh07.Guard, reviewed: Mapping[str, object] = REVIEWED_GUARD) -> list[str]:
    got = guard_outcome(g)
    return [f"{k}: {got.get(k)!r}, reviewed {reviewed.get(k)!r}" for k in sorted({*got, *reviewed}, key=str)
            if got.get(k) != reviewed.get(k)]


def check_guard(g: vh07.Guard, reviewed: Mapping[str, object] = REVIEWED_GUARD) -> None:
    """Stop unless the recomputed null guard is the reviewed one (Juno's runner review, P3-2; R3-P3-1, :223)."""
    differ = guard_differences(g, reviewed)
    if differ:
        raise SystemExit("the null guard differs from the reviewed one (" + "; ".join(differ) + "): no data was read; "
                         "Juno checks the null code (:223; R3-P3-1), then its outcome is pinned again in "
                         "scripts/run_vh07.py, before a verdict run")


def guard_lines(g: vh07.Guard, weeks: int) -> list[str]:
    """The guard's numbers (Changes, first entry, item 2 "Reported"; second entry, item 3)."""
    paths = next(iter(g.final.values())).paths
    lo, hi = vh07.size_band(paths)
    lines = [f"Synthetic books with the real run's mechanics ({weeks} signal weeks of 5 sessions, the books' hashed "
             f"phases, 2 slots, 20-session holds, no refill, M block permutations), {paths:,} paths per model and "
             f"round, seeded from SHA-256(\"VH07|<round>|<model>|<path>\"). Check 1, at B = {g.steps[0]}: the mean "
             f"EWC t of d^c at most +2 Monte Carlo SE (one-sided). Check 2: the two-sided size at most {hi:.2%} "
             f"(below {lo:.2%} is lost power, reported). Check 3: the whole PASS rule at most "
             f"{vh07.rule_cap(paths):.2%}. B steps: {', '.join(map(str, g.steps))}.", "",
             "| Round | Model | L subtracted (USD/book/week) | Mean t of d^c (MC SE) | Check 1 | Raw d's mean t | "
             "Lean (USD/book/week) | sd of t | Entries removed | " +
             " | ".join(f"Size, rule at B = {b}" for b in g.steps) + " |",
             "|---" * (9 + len(g.steps)) + "|"]
    for r in g.rounds:
        for m, c in r.items():
            cells_ = " | ".join(f"{c.size[b]:.2%}, {c.rule[b]:.2%}" for b in g.steps)
            lines.append(f"| {c.round_} | {m} | {c.lift:.6f} | {c.mean_t:+.3f} ({c.mc_se:.3f}) | "
                         f"{'pass' if c.check1 else 'FAIL'}{' (lean against the pause)' if c.against else ''} | "
                         f"{c.raw_t:+.3f} | {c.lean:+.6f} | {c.sd_t:.3f} | {c.removed:.1%} | {cells_} |")
    lines.append("")
    lines.append(f"- **B in use:** {g.b}. **L:** {g.lift:.6f} USD per book per week" +
                 ("".join(f"; {g.lift / c.mean_se:+.3f} in t on model {m}" for m, c in g.final.items() if c.mean_se > 0)
                  if g.lift else " (no fallback ran)") + ".")
    lines.append(f"- **Cap:** {'VH-07 can at most be INCONCLUSIVE: ' + g.why if g.capped else 'none'}.")
    if g.lost_power:
        lines.append(f"- **Lost power:** the size at B = {g.b} is below {lo:.2%} on {', '.join(g.lost_power)}; nothing "
                     "is loosened (Changes, first entry, item 2).")
    if g.code_check:
        lines.append(f"- **Residual lean against the pause** on {', '.join(g.code_check)} (mean t below -2 Monte Carlo "
                     "SE): lost power, not a failure; the null code gets Juno's check for a centring bug before the "
                     "verdict run (Juno's round 3, R3-P3-1).")
    return lines


# ------------------------------------------------------------------------------------------------ the data

@dataclass
class Loaded:
    """The signals and what the read saw."""
    sig: pd.DataFrame
    have: set[str]  # stocks with an OK bar read
    pulled: pd.Series  # each stock's newest pull with bars
    coverage: dict[pd.Timestamp, tuple[int, int]]  # each signal close: (``listed`` stocks with a bar, those trading)


def load_signals(db: Path, vintage: dt.datetime, start: dt.date, end: dt.date, ends: set[pd.Timestamp], to: dt.date,
                 *, listed: set[str] | None = None, batch: int = BATCH,
                 log: Callable[[str], None] = print) -> Loaded:
    """Every VH_COMMON signal from ``start`` to ``end``, stock by stock (one id per IBKR contract, ``vh._ids``),
    from bars known at ``vintage``; and, for each signal close in ``ends``, VH-05's coverage of the ``listed`` stocks
    (``run_vh05.signal_coverage``: those with a bar on it, those trading then), counted batch by batch."""
    ids = study_vh._ids(db, vintage)
    rows: list[dict] = []
    have: set[str] = set()
    pulled: dict[str, pd.Timestamp] = {}
    closes = sorted(ends)
    coverage = {s: (0, 0) for s in closes}
    for k in range(0, len(ids), batch):
        raw = load_panel(db, start - dt.timedelta(days=LEAD_DAYS), to, vintage, ids[k:k + batch])
        if raw.empty:
            continue
        have.update(raw["security_id"].unique())
        pulled.update(raw.groupby("security_id")["known_at"].max().to_dict())
        batch_cover = rv5.signal_coverage(raw, set(raw["security_id"]) if listed is None else listed, closes)
        coverage = {s: (n + batch_cover[s][0], t + batch_cover[s][1]) for s, (n, t) in coverage.items()}
        f = add_features(split_series(raw))
        for _, g in f.groupby("security_id", sort=False):
            rows += vh07.stock_signals(g, pd.Timestamp(start), pd.Timestamp(end), ends)
        log(f"{min(k + batch, len(ids)):,} of {len(ids):,} stocks; {len(rows):,} signals")
    cols = ["security_id", "session", "close", "atr", "entry_open", "entry_session", "exit_open", "exit_session",
            "series_end"]
    sig = pd.DataFrame(rows, columns=cols)
    return Loaded(sig, have, pd.Series(pulled, dtype="datetime64[ns, UTC]"), coverage)


def refusal_stop(db: Path, vintage: dt.datetime, now: dt.datetime, pulled: pd.Series, order: list[str],
                 parts: Mapping[str, Mapping[str, list[str]]], have: set[str]) -> tuple[Any, Any, Any]:
    """VH-05's refusal stop as VH-07 adopts it (VH07_PREREG Changes, third entry, 2026-12-04, taking VH05_PREREG
    Changes, 2026-12-03 #8, as ``run_vh05.run_report`` reads it). The answers known at the vintage are read against
    ``pulled``, each stock's newest pull with bars read at the vintage, and checked with ``have``, the universe stocks
    with an OK bar read: the stocks with no bar keep the registered cap, those with bars have their own. Then the same
    stop on every answer known at ``now``, on its UTC date, against the same ``pulled`` (a pull with bars after the
    vintage supersedes nothing here; Juno's R8-1). The second reading only stops: presence reads the vintage's answers.
    Returns the vintage's ``run_vh05.Answers`` and both ``run_vh05.RefusalCheck``s."""
    listed = set(order)
    told = rv5.read_answers(rv5.load_answers(db, vintage), pulled, listed)
    check = rv5.check_refusals(told.credit, order, vintage, parts, have)
    told_now = told if vintage == now else rv5.read_answers(rv5.load_answers(db, now), pulled, listed)
    try:
        check_now = rv5.check_refusals(told_now.credit, order, now, parts, have)
    except SystemExit as exc:
        raise SystemExit(f"on IBKR's answers known now ({now.isoformat()}), not only those known at the vintage "
                         f"({vintage.isoformat()}; VH07_PREREG Changes, third entry, taking VH05_PREREG Changes, "
                         f"2026-12-03 #8, Juno's R8-1): {exc}") from exc
    return told, check, check_now


def holiday(days: pd.Series) -> np.ndarray:
    """True inside FINRA's TAF holiday (no TAF on a sale)."""
    d = pd.to_datetime(days)
    return ((d >= study_panel.TAF_HOLIDAY[0]) & (d <= study_panel.TAF_HOLIDAY[1])).to_numpy()


def price(sig: pd.DataFrame) -> pd.DataFrame:
    """The signals with an exit, numbered from 0, priced by ``vh07.price_signals`` (q at 10 bps for every reading),
    with VH_COMMON's $10,000 control return beside them (``ret_10k``; ``panel.costs_round_trip``, descriptive)."""
    out = sig[sig["exit_session"].notna()].copy().reset_index(drop=True)
    entry, exit_ = out["entry_open"].to_numpy(float), out["exit_open"].to_numpy(float)
    out = out.assign(**vh07.price_signals(out["close"].to_numpy(float), out["atr"].to_numpy(float), entry, exit_,
                                          taf_signal=~holiday(out["session"]), taf_exit=~holiday(out["exit_session"])))
    out["ret_10k"] = costs_round_trip(entry, exit_, out["exit_session"])[1]
    return out


def session_index(cal: MarketCalendar, start: dt.date, end: dt.date) -> Callable[[pd.Series], np.ndarray]:
    """Dates to market-session indexes (the first session on or after each date)."""
    days = np.array(cal.sessions(start, end), dtype="datetime64[D]")

    def index(values: pd.Series) -> np.ndarray:
        return np.searchsorted(days, pd.to_datetime(values).to_numpy().astype("datetime64[D]")).astype(np.int64)

    return index


def spy_forward(spy_db: Path, start: dt.date, last: dt.date, vintage: dt.datetime) -> pd.Series:
    """SPY's open-to-open return over each signal's hold, by signal session (gross, price only; PROTOCOL)."""
    spy = add_features(load_panel(spy_db, start - dt.timedelta(days=LEAD_DAYS), last, vintage, [SPY]))
    if spy.empty:
        return pd.Series(dtype=float)
    fwd = forward(spy, vh07.HOLD)
    return pd.Series((fwd["exit_open"] / fwd["entry_open"] - 1).to_numpy(), index=fwd["session"])


def trial_budget() -> tuple[int, str]:
    """N for the deflated Sharpe ratio and where it comes from (Juno's runner review, P3-5)."""
    n = vh07.trial_count(overfit_checks.N_TRIALS)
    return n, (f"`scripts/run_overfit_checks.py`'s N_TRIALS, {overfit_checks.N_TRIALS} registered return comparisons, "
               f"plus VH-07's {vh07.TRIALS_OWN}")


# ------------------------------------------------------------------------------------------------ the report

def usd(x: float | None, places: int = 2) -> str:
    return "n/a" if x is None or not math.isfinite(float(x)) else f"{float(x):+,.{places}f}"


def pct(x: float | None) -> str:
    return "n/a" if x is None or not math.isfinite(float(x)) else f"{float(x) * 100:+.2f}%"


def mmr(values: np.ndarray, fmt: str = "{:,.0f}") -> str:
    med, lo, hi = vh07.summary(values)
    return "n/a" if not math.isfinite(med) else f"{fmt.format(med)} ({fmt.format(lo)} to {fmt.format(hi)})"


def cells(t: vh07.Tested, weeks: int) -> str:
    x = t.test
    return (f"{usd(x.mean, 4)} | {usd(x.lo, 4)} to {usd(x.hi, 4)} | "
            f"{'n/a' if x.p_two_sided is None else f'{x.p_two_sided:.3f}'} | {usd(x.mean * weeks)}")


def title_line(period: str, start: dt.date, end: dt.date) -> str:
    return f"# VH-07 loss-streak pause: {period} period (signal closes {start} to {end})"


def code_line(prov: Provenance) -> str:
    return (f"- **Code:** commit `{prov.commit}`{' (with uncommitted changes)' if prov.dirty else ' (clean tree)'}; "
            f"the rules as code (SHA-256): " + "; ".join(f"`{m}` `{s}`" for m, s in prov.rules.items()) +
            f". Python {prov.python} (R's draws use its `random.sample`), numpy {prov.numpy}. Recorded before any "
            f"data was read.")


def data_line(db: Path, vintage: dt.datetime, last: dt.date, spy_db: Path) -> str:
    return (f"- **Data:** `{db.name}` read-only at vintage {vintage.isoformat()} (last closed session {last}); SPY "
            f"from `{spy_db.name}`.")


def books_line(books: int, shuffles: int, draws: int) -> str:
    return (f"- **Books:** {books:,} books of 2 slots, hashed phases and picks; M = {shuffles} block permutations per "
            f"book; {draws:,} seeded random removals per book for the S190-style percentile; D18's halts off in every "
            f"arm.")


def series_line(name: str, digest: str) -> str:
    return f"Weekly series saved beside the stores (never committed): `{name}`, SHA-256 `{digest}`."


def label(word: str, period: str) -> str:
    """The primary's verdict line with its evidence label (PROTOCOL.md §3), in VH-07's own words: its verdict weeks
    are not untouched (VH07_PREREG :18-22; Juno's runner review, P3-6), so it never says "out of sample"."""
    if period != "verdict":
        return "**Primary verdict (N = 3, K = 20): design run, no verdict**"
    return (f"**Primary verdict (N = 3, K = 20): {word}** (evidence: PROVEN on this universe from "
            f"{PERIODS['verdict'][0]}, where \"the verdict weeks are not untouched. This is a further hypothesis on "
            "them\" (VH07_PREREG, \"What existed when this was written\"): VH-01 to VH-06 were read on them first; "
            "INFERRED beyond it, under the caveats above)")


def result_lines(a: vh07.Analysis, period: str, g: vh07.Guard | None = None) -> list[str]:
    w, d = len(a.weeks), a.decision
    head = ("| Variant | Reading | Mean d^c (USD/book/week) | 95% EWC interval | p | Per book over the period | "
            "Mean e | 95% EWC interval | p | Per book over the period |")
    lines = [f"Weekly values in USD per book (means over the {len(a.books.n):,} books), one per signal week ({w}). "
             f"95% two-sided EWC intervals, B = {d.b}" + (f"; L = {d.lift:.6f} subtracted from every d^c" if d.lift
                                                          else "") + ".", "", head, "|---" * 10 + "|"]
    for v in vh07.VARIANTS:
        for r in vh07.READINGS:
            dc, e = d.tests[(v.name, r)]
            lines.append(f"| {v.name} | {r} | {cells(dc, w)} | {cells(e, w)} |")
    lines += ["", label(d.words[vh07.PRIMARY.name], period)]
    if d.capped:
        lines.append("The null guard caps VH-07 at INCONCLUSIVE (see the null guard).")
    if g is not None:  # Changes, second entry, item 3: beside the verdict, whatever check 1 gave
        se = d.tests[(vh07.PRIMARY.name, "10 bps")][0].test.se
        moved = (f"; L = {g.lift:.6f} USD per book per week moved the primary's real d^c at 10 bps by "
                 f"{-g.lift / se:+.3f} in t (its own EWC se; on the null models, see the null guard)"
                 if g.lift and se else "")
        lines.append("Beside it, the null paths' mean t of d^c (final round, at B = "
                     f"{g.steps[0]}; a negative one is a residual lean against the pause, lost power): " +
                     "; ".join(f"{m} {c.mean_t:+.3f} (Monte Carlo SE {c.mc_se:.3f})" for m, c in g.final.items()) +
                     moved + ".")
    lines += ["", "Secondaries (Holm over the two, on the two-sided EWC p of d^c at 10 bps; never a basis for PASS "
                  "alone; a secondary's PASS also needs its Holm p below 0.05):"]
    for v, p in zip(vh07.SECONDARIES, d.holm):
        word = d.words[v.name] if period == "verdict" else "design run, no verdict"
        lines.append(f"- {v.name}: Holm p {p:.3f}; {word}.")
    return lines


def beside_lines(a: vh07.Analysis) -> list[str]:
    """The raw d as registered, c_bar, and the mean k' against k (Changes, first entry, item 1, "Reported beside")."""
    lines = ["| Variant | Reading | Raw d per book over the period | c_bar (USD per book) | d^c per book | Mean k | "
             "Mean k' | Triggers per book, median (range) |", "|---" * 8 + "|"]
    for (name, r), x in a.readings.items():
        dc = a.decision.tests[(name, r)][0].values  # as tested: L only where it applies
        lines.append(f"| {name} | {r} | {usd(x.d.sum())} | {usd(x.c_bar)} | {usd(dc.sum())} | "
                     f"{x.k.mean():.2f} | {x.k_prime.mean():.2f} | {mmr(x.triggers)} |")
    return lines


def book_lines(a: vh07.Analysis, sig: pd.DataFrame) -> list[str]:
    bk = a.books
    p = a.readings[(vh07.PRIMARY.name, "10 bps")]
    valid = bk.valid
    pos = bk.take(sig["position"].to_numpy(float))
    removed_pos = float(pos[p.removed].mean()) if p.removed.any() else float("nan")
    loss10, loss20 = ((a.results[r][valid] < 0).mean() for r in vh07.READINGS)
    share = np.divide(p.k, p.n, out=np.full(len(p.k), np.nan), where=p.n > 0)
    k_mean = float(p.k.mean())
    d_total, dc_total = float(p.d.sum()), float(a.decision.tests[(vh07.PRIMARY.name, "10 bps")][0].values.sum())
    per = [f"{label_} {usd(t / k_mean)} USD ({(t / k_mean) / removed_pos * 100:+.2f} points of the position)"
           if k_mean > 0 and math.isfinite(removed_pos) else f"{label_} n/a" for label_, t in (("d", d_total),
                                                                                             ("d^c", dc_total))]
    return [f"- **Entries:** {int(bk.n.sum()):,} in all, per book {mmr(bk.n)}. The books' own check for entries whose "
            f"exit falls after the vintage's last closed session found {bk.dropped:,}: it finds none by construction, "
            f"because a signal with no bar 20 sessions after its entry is not a VH_COMMON signal and never enters a "
            f"week's pick list (they are counted, by cause, under Signals). That reads bars after the signal close: "
            f"a survivorship cut inside the hold.",
            f"- **The control's loss rate** (net below 0): {loss10:.1%} at 10 bps, {loss20:.1%} at 20 bps.",
            f"- **The primary at 10 bps:** triggers per book {mmr(p.triggers)}; entries removed (k_b) {mmr(p.k)}; the "
            f"share removed {mmr(share, '{:.1%}')}.",
            f"- **Per removed entry** (the period's gain per book over the mean k_b; points of the mean position of "
            f"the removed entries, {usd(removed_pos)} USD): " + "; ".join(per) + "."]


def control_lines(a: vh07.Analysis, sig: pd.DataFrame, spy_fwd: pd.Series) -> list[str]:
    bk = a.books
    valid = bk.valid
    net = a.results["10 bps"][valid]
    pos = bk.take(sig["position"].to_numpy(float))[valid]
    rows = bk.signal[valid]
    spy = sig["session"].iloc[rows].map(spy_fwd)
    return [f"Control (C: buy at the next open, sell 20 sessions later, D18's shares): mean net "
            f"{usd(float(net.mean()))} USD per trade, {pct(float((net / pos).mean()))} of the position, at 10 bps; SPY "
            f"over the same sessions {pct(float(spy.mean()))} (gross, price only; {int(spy.notna().sum()):,} of "
            f"{len(spy):,} trades with a SPY bar)."]


def look_lines(a: vh07.Analysis, sig: pd.DataFrame, *, asbuilt: vh07.Books | None, percentile: np.ndarray | None,
               draws: int) -> list[str]:
    w, tests = len(a.weeks), a.decision.tests
    lines = ["Descriptive; none is a trial and none decides anything (VH07_PREREG, \"Other looks, not trials\"). The "
             "deflated Sharpe ratio is also shown at N = 30 (above).", ""]
    for r in vh07.LOOKS:
        dc, e = tests[(vh07.PRIMARY.name, r)]
        note = "" if r in vh07.LIFTED else "; L not applied: it is in D18 dollars"
        lines.append(f"- **The primary at the {r}** (the same picks, re-priced{note}): d^c {usd(dc.test.mean, 4)} "
                     f"USD/book/week ({usd(dc.test.lo, 4)} to {usd(dc.test.hi, 4)}), per book "
                     f"{usd(dc.test.mean * w)}; e {usd(e.test.mean, 4)} ({usd(e.test.lo, 4)} to {usd(e.test.hi, 4)}), "
                     f"per book {usd(e.test.mean * w)}.")
    if asbuilt is not None:
        c_book = a.results["10 bps"].sum(axis=1)
        ab_book = asbuilt.take(sig["net10"].to_numpy(float)).sum(axis=1)
        lines.append(f"- **As built** (the slot refilled at the first signal close after the pause, 10 bps): entries "
                     f"per book {mmr(asbuilt.n)}; net per book against C {usd(float((ab_book - c_book).mean()))} USD "
                     f"(C's {usd(float(c_book.mean()))}).")
    if percentile is not None:
        ok = percentile[np.isfinite(percentile)]
        lines.append(f"- **The S190-style percentile** (P's gain over C among {draws:,} seeded random removals "
                     f"of the same count, per book, 10 bps; the books share weeks, so these are not independent "
                     f"tests): median {np.median(ok):.1f}; books at or above the 95th {(ok >= 95).mean():.1%}."
                     if ok.size else "- **The S190-style percentile:** no book with entries.")
    for name, t in zip(("d^c", "e"), tests[(vh07.PRIMARY.name, "10 bps")]):
        bt = study_tests.week_bootstrap(t.values.tolist(), block=8)
        lines.append(f"- **The 8-week moving-block bootstrap** of the primary's {name} at 10 bps (no verdict weight): "
                     f"{usd(bt.lo, 4)} to {usd(bt.hi, 4)} USD/book/week.")
    return lines


def build_bar_lines(a: vh07.Analysis, period: str, *, others: list[float], trials: tuple[int, str],
                    design: Design | None = None, design_means: tuple[float, float] | None = None) -> list[str]:
    """PROTOCOL §1's bars for building (VH07_PREREG "What the verdict decides"; Changes, first entry, item 4).
    ``others``: the registered trials' effective weekly Sharpe ratios; ``trials``: N and where it comes from;
    ``design``/``design_means``: the verdict's design report and its means (``design_condition``)."""
    w, d = len(a.weeks), a.decision
    n_trials, source = trials
    series = {v.name: d.tests[(v.name, "10 bps")][0].values for v in vh07.VARIANTS}
    srs = {k: vh07.weekly_sharpe(v, d.b) for k, v in series.items()}
    v_emp = vh07.empirical_variance([*others, *srs.values()])
    v_null = study_overfit.null_sharpe_variance(w)
    ns = (n_trials, vh07.TRIALS_SENSITIVITY)
    lines = [f"Reported whatever the verdict; they matter only after a PASS. Weekly Sharpe ratio of d^c at 10 bps = "
             f"mean / (EWC se x sqrt(W)) at B = {d.b}; null V = 1/(W - 1) = {v_null:.6f}; empirical V = {v_emp:.6f} "
             f"(the {len(others)} registered trials of `scripts/run_overfit_checks.py` with an interval, and VH-07's "
             f"three). N = {n_trials}, the trial count of the day (VH07_PREREG :104): {source}.", "",
             "| Variant | Weekly SR | " +
             " | ".join(f"DSR, N = {n}, {v} V" for n in ns for v in ("null", "empirical")) + " |",
             "|---|---|---|---|---|---|"]

    def cell(x: float | None) -> str:
        return "n/a" if x is None or not math.isfinite(x) else f"{x:.3f}"

    for name, s in series.items():
        vals = [vh07.dsr(s, d.b, n, var) for n in ns for var in (v_null, v_emp)]
        lines.append(f"| {name} | {cell(srs[name])} | " + " | ".join(cell(x) for x in vals) + " |")
    try:
        pbo = study_overfit.pbo_cscv(np.column_stack(list(series.values())).tolist())
        lines += ["", f"PBO by CSCV over the three variants' weekly d^c at 10 bps: {pbo.pbo:.3f} ({pbo.n_splits} "
                      f"splits of {pbo.n_blocks} blocks; {pbo.rows_dropped} earliest weeks dropped; with 3 columns PBO "
                      f"is coarse). Bars: DSR >= {vh07.DSR_BAR} under both V at N = {n_trials}, PBO <= "
                      f"{vh07.PBO_BAR}."]
    except ValueError as exc:
        lines += ["", f"PBO: not computed ({exc})."]
    if period == "design":
        p = d.tests[(vh07.PRIMARY.name, "10 bps")]
        lines.append(f"Design-period condition for building (point estimates at 10 bps; the design run has no null "
                     f"guard, so no L: the verdict report restates it with the verdict guard's L): mean d^c "
                     f"{usd(p[0].test.mean, 4)} {'> 0' if p[0].test.mean > 0 else '<= 0'}, mean e "
                     f"{usd(p[1].test.mean, 4)} {'> 0' if p[1].test.mean > 0 else '<= 0'}.")
    elif design is not None and design_means is not None:
        dc, e = design_means[0] - d.lift, design_means[1]
        met = dc > 0 and e > 0
        lines.append(f"Design-period condition for building, from `{design.path.name}` (`{design.store}` at "
                     f"vintage {design.vintage}) and its saved weekly series "
                     f"`{design.series}` (SHA-256 checked; point estimates at 10 bps; this run's L = {d.lift:.6f} "
                     f"subtracted from the design's d^c, :270): mean d^c - L {usd(dc, 4)} "
                     f"{'> 0' if dc > 0 else '<= 0'}, mean e {usd(e, 4)} {'> 0' if e > 0 else '<= 0'}: "
                     f"{'met' if met else 'not met'}." +
                     (f" Newer design reports that cannot serve the verdict: {'; '.join(design.newer)}."
                      if design.newer else ""))
    return lines


def signal_lines(raw: pd.DataFrame, sig: pd.DataFrame, weeks: list[vh07.Week], last: dt.date, cal: MarketCalendar,
                 thin: list[str]) -> list[str]:
    """The signals, by cause where they cannot be traded (Juno's runner review, P3-7), and the signal closes with
    holes (VH-05's rule, ``run_vh05.thin_signals``)."""
    no_exit = raw[raw["exit_session"].isna()]
    late = holes = 0
    if len(no_exit):  # the calendar's exit session, 1 + 20 sessions after each signal close, from one session list
        days = np.array(cal.sessions(no_exit["session"].min().date(), last + dt.timedelta(days=60)), "datetime64[D]")
        at = np.searchsorted(days, no_exit["session"].to_numpy().astype("datetime64[D]")) + 1 + vh07.HOLD
        due = days[np.minimum(at, len(days) - 1)]
        after = due > np.datetime64(last)
        reach = pd.to_datetime(no_exit["series_end"]).to_numpy().astype("datetime64[D]") >= due
        late, holes = int(after.sum()), int((~after & reach).sum())
    tradable = sig[sig["q"] > 0]
    zero = sig[sig["q"] == 0]
    per_week = pd.Series([len(wk.ids) for wk in weeks], dtype=float)
    zero_week = zero.groupby(zero["session"].dt.date).size().reindex([dt.date.fromisoformat(wk.day) for wk in weeks],
                                                                      fill_value=0)
    return [f"- **Signals:** {len(raw):,} eligible week-end signals (VH_COMMON's floor, 252 sessions of history, a "
            f"finite ATR(14)); {len(no_exit):,} have no bar 20 sessions after the entry and are not traded: {late:,} "
            f"because the exit falls after the vintage's last closed session ({last}); {holes:,} because sessions "
            f"missing from the stock's bars push its 21st bar past its last one, though its bars reach the calendar's "
            f"exit session; {len(no_exit) - late - holes:,} because the stock's bars end first (before the calendar's "
            f"exit session: a delisting, the data's end or a gap of over 31 days).",
            f"- **Signal closes with holes** (VH-05's rule: a bar for fewer than {rv5.MIN_COVERAGE:.0%} of the "
            f"universe stocks trading then, or none trading; a hole empties that week's pick list): " +
            (", ".join(thin) + " (reported for the design run; the verdict run stops on any)" if thin else "none") +
            ".",
            f"- **D18's shares:** {len(tradable):,} tradable signals (q >= 1), per week {mmr(per_week.to_numpy())}; "
            f"q = 0 {len(zero):,}, per week {mmr(zero_week.to_numpy(float))}. VH_COMMON's $10,000 control's mean net "
            f"per trade: {pct(float(zero['ret_10k'].mean()) if len(zero) else None)} on the q = 0 signals, "
            f"{pct(float(tradable['ret_10k'].mean()) if len(tradable) else None)} on the tradable ones."]


def presence_lines(present: int, listed: int, told: Any, gone: int, check: Any, enforced: bool) -> list[str]:
    """``told``: ``run_vh05.Answers``; ``check``: ``run_vh05.RefusalCheck``."""
    base = listed - gone
    return [f"- **Presence** (VH-05's rule, VH05_PREREG Changes, third and fourth entries): {present:,} of the "
            f"universe file's {listed:,} stocks have an OK bar read" +
            (f"; {gone:,} more have none and IBKR refused them on two pulls a day apart, so they leave the count"
             if gone else "") + f" ({present / base if base else float('nan'):.1%} of {base:,}; at least "
            f"{rv5.MIN_COVERAGE:.0%} needed"
            + (", enforced for the verdict run" if enforced else ", reported for the design run") + ").",
            f"- **IBKR's answers without bars** (`pull_log`, since each stock's newest pull with bars): "
            f"{len(told.credit):,} confirmed refusals (stocks IBKR no longer knows), {len(told.once):,} refused once, "
            f"{len(told.empty):,} with an empty answer" +
            (f"; {rv5.refusal_text(check)}" if check is not None else ".")]


def answers_now_line(check: Any, now: dt.datetime, vintage: dt.datetime) -> str:
    """The report's words on the refusal stop read on the answers known at run time (``refusal_stop``); ``check``:
    its ``run_vh05.RefusalCheck``, read with the stocks with bars."""
    lead = (f"- **IBKR's answers known at run time** ({now.isoformat()}; VH07_PREREG Changes, third entry, taking "
            f"VH05_PREREG Changes, 2026-12-03 #8, Juno's R8-1): the refusal stop also reads every answer known when "
            f"the run is made, on its UTC date, against each stock's newest pull with bars read at the vintage, so a "
            f"vintage inside a loader pass cannot hide the refusals the pass confirmed later. It only stops a run: "
            f"presence reads the answers known at the vintage.")
    if now == vintage:
        return f"{lead} The vintage is the run time, so these are the answers above."
    return (f"{lead} Confirmed refusals then: {check.split[0] + check.split[1]:,}, {check.split[0]:,} without a bar "
            f"read (cap {check.cap:,}) and {check.split[1]:,} with bars (cap {check.cap_bars:,}).")


def stopped_lines(a: vh07.Analysis, exc: BaseException) -> list[str]:
    """The words a verdict report ends with when a step after the verdict fails or is interrupted (Ctrl-C included),
    so the run is never repeated (Juno's runner review, P3-4). The report keeps the sections built before that step,
    the variants' table first, and ``keep_side``'s line for the weekly series (Juno's round 2, R2-P3-4); the
    sections after it are lost for good."""
    d = a.decision
    why = "was interrupted" if isinstance(exc, KeyboardInterrupt) else "failed"
    return ["", "## The run stopped after the verdict was computed", "", label(d.words[vh07.PRIMARY.name], "verdict"),
            *(f"- {v.name}: Holm p {p:.3f}; {d.words[v.name]}." for v, p in zip(vh07.SECONDARIES, d.holm)), "",
            f"A later step {why} ({type(exc).__name__}: {exc}), so any section after the last one above is missing. "
            f"The verdict stands as computed, and the run is never repeated."]


def write(out_dir: Path, stem: str, lines: list[str], *, once: bool = False, suffix: str = ".md") -> Path:
    """A new file, never an old one overwritten: ``<stem><suffix>``, else ``_2``, ``_3``; ``once`` refuses a second."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in stems(stem)[:1 if once else None]:
        path = out_dir / f"{name}{suffix}"
        try:
            with path.open("x", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except FileExistsError:
            continue
        return path
    raise SystemExit(f"{out_dir / stem}{suffix} exists: results are never overwritten")


def stems(stem: str) -> list[str]:
    """The names ``write`` tries, in order: ``stem``, then ``stem_2`` to ``stem_999``."""
    return [stem, *(f"{stem}_{n}" for n in range(2, 1000))]


def free_stem(folder: Path, stem: str, suffix: str) -> str:
    """The stem ``write`` would use now."""
    return next(s for s in stems(stem) if not (folder / f"{s}{suffix}").exists())


def weekly_stem(period: str) -> str:
    """The start of a run's weekly series' file name, beside the stores: the name it saves, and the verdict guard's
    search (R3-P3-1)."""
    return f"VH07_{period.upper()}_weekly_"


def series_tag(name: str, reading: str) -> str:
    return f"{name.split(' (')[0]}|{reading}"


def series_text(a: vh07.Analysis) -> list[str]:
    """Every variant's and reading's weekly d, d^c (with L) and e as CSV lines, saved beside the stores (never
    committed) for PBO and the DSR moments later (S08-P07 §5.4's practice), and for the verdict's design condition."""
    frame = pd.DataFrame({"week": [wk.day for wk in a.weeks]})
    for (name, r), x in a.readings.items():
        tag = series_tag(name, r)
        frame[f"d|{tag}"] = x.d
        frame[f"dc|{tag}"] = a.decision.tests[(name, r)][0].values
        frame[f"e|{tag}"] = x.e
    return frame.to_csv(index=False, float_format="%.17g", lineterminator="\n").splitlines()


# ------------------------------------------------------------------------------------------------ the commands

def run_null(*, out_dir: Path, now: dt.datetime, git: Git = rv5.git, prereg: Path = PREREG,
             pin: str = PREREG_SHA256, paths: int = vh07.NULL_PATHS, books: int = vh07.BOOKS,
             shuffles: int = vh07.SHUFFLES, weeks: int | None = None, workers: int = 1,
             reviewed: Mapping[str, object] = REVIEWED_GUARD, log: Callable[[str], None] = print) -> Path:
    """The null guard alone, before any verdict-period number exists. Reads no data."""
    prov = provenance(git, prereg, pin)
    cal = MarketCalendar()
    w = weeks if weeks is not None else verdict_weeks(cal)
    pinned = (paths, books, shuffles, w) == (vh07.NULL_PATHS, vh07.BOOKS, vh07.SHUFFLES, verdict_weeks(cal))
    g = run_guard(w, paths=paths, books=books, shuffles=shuffles, workers=workers, log=log)
    lines = [f"# VH-07 null guard, {now:%Y-%m-%d}", "",
             f"Run {now:%Y-%m-%d %H:%M} UTC by `scripts/run_vh07.py null` (`velocity/studies/vh07.py`). "
             f"Pre-registration `docs/studies/VH07_PREREG.md`, SHA-256 `{prov.prereg_sha}`. Reads no market data. "
             f"Code: commit `{prov.commit}`{' (with uncommitted changes)' if prov.dirty else ''}; Python "
             f"{prov.python}, numpy {prov.numpy}. The rules as code (SHA-256): " +
             "; ".join(f"`{m}` `{s}`" for m, s in prov.rules.items()) + ".",
             "" if pinned else f"**Not the pinned guard** ({paths} paths, {books} books, M = {shuffles}, {w} weeks): "
                               "a check of the code only; the verdict run recomputes the pinned guard itself.", "",
             *guard_lines(g, w)]
    if pinned:
        differ = guard_differences(g, reviewed)
        against = ("reproduced" if not differ else "DIFFERS (" + "; ".join(differ) + "): a verdict run stops until "
                   "Juno checks the null code and its outcome is pinned again")
        lines.append(f"- **Against the reviewed guard** (`REVIEWED_GUARD`, Juno's runner review, P3-2): {against}.")
    return write(out_dir, f"{NULL_REPORT}{now:%Y-%m-%d}", lines)


def run_study(*, period: str, db: Path, spy_db: Path, out_dir: Path, vintage: dt.datetime, now: dt.datetime,
              git: Git = rv5.git, studies: Path = STUDIES, universe: Path = UNIVERSE, prereg: Path = PREREG,
              pin: str = PREREG_SHA256, rules: Mapping[str, str] = RULES_SHA256,
              reviewed: Mapping[str, object] = REVIEWED_GUARD, span: tuple[dt.date, dt.date] | None = None,
              books: int = vh07.BOOKS, shuffles: int = vh07.SHUFFLES, draws: int = vh07.DRAWS,
              null_paths: int = vh07.NULL_PATHS, workers: int = 1, series_dir: Path | None = DATA / "studies",
              log: Callable[[str], None] = print) -> Path:
    """One VH-07 run. Every guard runs before any data is read; for the verdict, so do the design report's check and
    the null guard, which must be the reviewed one. Every input is read before the first outcome (Juno's runner
    review, P3-4). The weekly series is saved before the report that names it, and a verdict report says whether it
    was; a verdict whose series was not saved stops after its report (Juno's round 3, R3-P3-2). A verdict run stopped
    after the verdict still writes its words, the sections built so far (the variants' table first) and its series
    (R2-P3-4), with Ctrl-C ignored meanwhile, and tells the operator where they are (R3-P3-1)."""
    now, vintage = as_utc(now, "now"), as_utc(vintage, "vintage")
    verdict = period == "verdict"
    design: Design | None = None
    if verdict:
        design = verdict_guard(out_dir, git, studies, series=series_dir, rules=rules, pin=pin)
        check_rules(rules)
        registered = (None, vh07.BOOKS, vh07.SHUFFLES, vh07.DRAWS, vh07.NULL_PATHS)
        if (span, books, shuffles, draws, null_paths) != registered:
            raise SystemExit("a verdict run uses the registered period, books, permutations, draws and null paths only")
    else:
        check_floor()
    prov = provenance(git, prereg, pin)  # the reviewed text, the commit and the tree, before any data is read
    if vintage > now:
        raise SystemExit(f"the vintage {vintage.isoformat()} is after now: bars not yet known cannot be read")
    require_store(db)
    require_store(spy_db, "the SPY store")
    cal = MarketCalendar()
    start, end = span or PERIODS[period]
    last = last_closed(cal, vintage)
    days = week_ends(cal, start, end)
    if not days:
        raise SystemExit(f"no signal week from {start} to {end}")
    final_exit = exit_of_last_entry(cal, days[-1])
    if verdict and final_exit > last:
        raise SystemExit(f"the vintage's last closed session ({last}) is before the exit of an entry made at the "
                         f"period's last signal close ({days[-1]} -> {final_exit}): the verdict needs a vintage at "
                         f"which the exit rule drops nothing (Changes, first entry, item 6)")
    if design is not None and design.store != db.name:
        raise SystemExit(f"{design.path.name} read `{design.store}`, not this run's `{db.name}`: the design condition "
                         f"comes from the store the verdict reads")
    design_means = design_condition(design, series_dir) if design is not None else None
    g: vh07.Guard | None = None
    if verdict:
        g = run_guard(len(days), paths=null_paths, books=books, shuffles=shuffles, workers=workers, log=log)
        check_guard(g, reviewed)

    # ---- data: every input is read here, before the first outcome
    listed_order = rv5.universe_order(universe)
    listed = set(listed_order)
    loaded = load_signals(db, vintage, start, end, {pd.Timestamp(d) for d in days}, last, listed=listed, log=log)
    have = loaded.have & listed
    told, check, check_now = refusal_stop(db, vintage, now, loaded.pulled, listed_order, rv5.universe_parts(universe),
                                          have)
    gone = len(set(told.credit.index) - have)
    if verdict:
        rv5.presence(pd.DataFrame({"security_id": sorted(have)}), listed, set(told.credit.index))
    thin = rv5.thin_signals(loaded.coverage)
    if verdict and thin:
        raise SystemExit(f"signal closes with bars for under {rv5.MIN_COVERAGE:.0%} of the universe stocks trading "
                         f"then: {', '.join(thin)}; a hole empties that week's pick list (Juno's runner review, P3-7): "
                         f"re-pull, then run; no outcome was computed")
    spy_fwd = spy_forward(spy_db, start, last, vintage)
    others = [x[0] for x in (overfit_checks.implied(t) for t in overfit_checks.TRIALS) if x]
    trials = trial_budget()
    sig = price(loaded.sig)
    if not (sig["q"] > 0).any():
        raise SystemExit(f"no tradable signal (D18's q >= 1 with an exit bar) from {start} to {end} in {db.name}: "
                         f"nothing to measure; no report was written")
    index = session_index(cal, start - dt.timedelta(days=LEAD_DAYS), last + dt.timedelta(days=7))
    weeks, entry, exit_, tie = vh07.weeks_of(sig, days, index)
    last_i = int(index(pd.Series([pd.Timestamp(last)]))[0])
    lines = [title_line(period, start, end), "",
             f"Run {now:%Y-%m-%d %H:%M} UTC by `scripts/run_vh07.py` (`velocity/studies/vh07.py`). Pre-registration "
             f"`docs/studies/VH07_PREREG.md`, SHA-256 `{prov.prereg_sha}` (with its dated Changes entries); "
             f"shared design `VH_COMMON.md`, SHA-256 `{sha256(STUDIES / 'VH_COMMON.md')}`. Research, not investment "
             f"advice.", "",
             code_line(prov),
             data_line(db, vintage, last, spy_db),
             *presence_lines(len(have), len(listed), told, gone, check, verdict),
             answers_now_line(check_now, now, vintage),
             *signal_lines(loaded.sig, sig, weeks, last, cal, thin),
             books_line(books, shuffles, draws), ""]
    if g is not None:
        lines += ["## The null guard (before any data was read)", "", *guard_lines(g, len(days)),
                  "- **Against the reviewed guard** (Juno's runner review, P3-2): reproduced.", ""]
    else:
        lines += ["No null guard on the design period: the guard is pinned to the verdict period's weeks (Changes, "
                  f"first entry, item 2); here B = ewc_df(W) = {study_tests.ewc_df(len(days))} and L = 0.", ""]

    # ---- outcomes: from here on, numbers exist
    a = vh07.analyse(sig, weeks, entry, exit_, tie, last=last_i, guard=g, books=books, shuffles=shuffles, log=log)
    stem = f"{RESULT}{period.upper()}_{now:%Y-%m-%d}"
    side: tuple[str, list[str], str] | None = None
    kept: list[str] | None = None  # the verdict report's line on its series, once ``keep_side`` has run (R3-P3-2)
    try:
        # The weekly series (pure) and the verdict's own table come first, and each section is its own statement, so a
        # descriptive step that fails takes only its own section and those after it (Juno's round 2, R2-P3-4).
        if series_dir is not None:
            text = series_text(a)
            name = free_stem(series_dir, f"{weekly_stem(period)}{now.date().isoformat()}", ".csv") + ".csv"
            side = (name, text, hashlib.sha256(("\n".join(text) + "\n").encode("utf-8")).hexdigest())
        lines += ["## The pause against random removal (d^c) and against no pause (e)", "",
                  *result_lines(a, period, g), "", "## Beside it", "", *beside_lines(a), ""]
        lines += ["## The books", "", *book_lines(a, sig), "", *control_lines(a, sig, spy_fwd), ""]
        lines += ["## The bars for building (PROTOCOL §1)", "",
                  *build_bar_lines(a, period, others=others, trials=trials, design=design, design_means=design_means),
                  ""]
        asbuilt = vh07.build_books(weeks, entry, exit_, tie, n_books=books, last_closed=last_i,
                                   pause=(vh07.PRIMARY, sig["net10"].to_numpy(float)))
        p10 = a.readings[(vh07.PRIMARY.name, "10 bps")]
        percentile = vh07.removal_percentile(a.books, a.results["10 bps"], p10.removed, draws=draws)
        lines += ["## Other looks", "", *look_lines(a, sig, asbuilt=asbuilt, percentile=percentile, draws=draws), ""]
        lines += ["## Caveats", "", common.CAVEAT, VH07_CAVEAT]
        # The series first, then the report that names it (Juno's round 3, R3-P3-2, reversing round 1's P3-4 order).
        if verdict:  # ``keep_side`` never raises, so the report always follows, saying whether the series was saved.
            # Ctrl-C is ignored meanwhile, so no interrupt splits the record (R3-P3-1): a saved series left unnamed, or
            # a whole report with a stopped one beside it.
            with no_interrupt():
                kept, lost = keep_side(series_dir, side)
                path = write(out_dir, stem, lines + kept, once=True)
        else:  # a design report names the series the verdict reads, so a failed save stops the run
            save_side(series_dir, side)
            path = write(out_dir, stem, lines + (["", series_line(side[0], side[2])] if side else []))
    except BaseException as exc:  # an interrupt too: once the words exist, the verdict is recorded (P3-4)
        if verdict:
            with no_interrupt():  # a second Ctrl-C cannot cut the record short (R3-P3-1)
                # ``keep_side`` once only: a second call would call this run's own series "not this run's series".
                tail = kept if kept is not None else keep_side(series_dir, side)[0]
                exc.add_note(record_stop(out_dir, stem, lines + stopped_lines(a, exc) + tail, log))
        raise
    if verdict and lost:
        raise SystemExit(f"wrote {path} (SHA-256 {sha256(path)}), but its weekly series was not saved (the report's "
                         f"last line says why): commit the report now, before anything else; the run is never repeated")
    return path


def save_side(folder: Path | None, side: tuple[str, list[str], str] | None) -> None:
    """Write the weekly series a report has named, as the file and SHA-256 it recorded."""
    if folder is None or side is None:
        return
    name, text, digest = side
    saved = write(folder, name.removesuffix(".csv"), text, once=True, suffix=".csv")
    if sha256(saved) != digest:
        raise SystemExit(f"{saved} hashes to {sha256(saved)}, not the {digest} its report recorded")


def keep_side(folder: Path | None, side: tuple[str, list[str], str] | None) -> tuple[list[str], bool]:
    """A verdict run's weekly series, saved before its report, stopped or not, is written, so the verdict's numbers can
    be recomputed from the record (Juno's round 2, R2-P3-4; round 3, R3-P3-2). Never raises, so the report is always
    written. Returns the report's line (the file and its SHA-256, or why there is none) and whether a series was due
    but not saved."""
    if folder is None:
        return [], False
    if side is None:
        return ["", "No weekly series was saved: the run stopped while making it."], True
    name, _, digest = side
    try:
        save_side(folder, side)
    except BaseException as exc:  # an interrupt too: the report is written next, whatever happens here
        held = "; a file of that name exists, but it is not this run's series" if os.path.exists(folder / name) else ""
        return ["", f"The weekly series `{name}` was not saved ({type(exc).__name__}: {exc}){held}."], True
    return ["", series_line(name, digest)], False


@contextlib.contextmanager
def no_interrupt() -> Iterator[None]:
    """Ctrl-C ignored inside, then the handler restored (Juno's round 3, R3-P3-1): a stopped verdict run records
    itself without a second Ctrl-C cutting its report short. Only the main thread can set a signal handler, and only a
    handler Python installed can be put back; otherwise nothing changes."""
    before = signal.getsignal(signal.SIGINT) if threading.current_thread() is threading.main_thread() else None
    if before is None:
        yield
        return
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


def record_stop(out_dir: Path, stem: str, lines: list[str], log: Callable[[str], None]) -> str:
    """Write a stopped verdict run's report (Juno's runner review, P3-4) and tell the operator (round 3, R3-P3-1).
    Never raises, so the error that stopped the run is the one raised: when this write fails too, the report's lines
    are logged in full instead. Returns what the operator was told, for the error's note and ``main``."""
    try:
        # Only the report's own write, cut short, can have left its file here: it is kept as it is, never
        # overwritten, and the stopped report goes beside it under the next free name.
        path = write(out_dir, stem, lines, once=not (out_dir / f"{stem}.md").exists())
    except BaseException as exc:  # an interrupt too, though Ctrl-C is ignored here (``no_interrupt``)
        told = (f"{STOPPED}, but its report could not be written ({type(exc).__name__}: {exc}); its lines are logged "
                f"in full: save them as the report and commit it; the run is never repeated.")
        tell(log, told)
        tell(log, "\n".join(lines))
        return told
    told = f"{STOPPED}: wrote {path}; commit it now; the run is never repeated."
    tell(log, told)
    return told


def tell(log: Callable[[str], None], text: str) -> None:
    """``log(text)``, else stderr, else nothing: never raises, for ``record_stop``."""
    try:
        log(text)
    except BaseException:  # a full disk or a closed pipe under stdout: the record and its error outrank the echo
        with contextlib.suppress(BaseException):
            print(text, file=sys.stderr, flush=True)


def main(argv: list[str] | None = None, now: dt.datetime | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="a design or verdict run on the broad store")
    run.add_argument("--period", choices=sorted(PERIODS), required=True)
    run.add_argument("--vintage", required=True, help="read bar versions known by this time, with its UTC offset")
    run.add_argument("--db", type=Path, default=DB, help="the broad price store, read-only")
    run.add_argument("--spy-db", type=Path, default=SPY_DB, help="the store holding SPY, read-only")
    run.add_argument("--out-dir", type=Path, required=True)
    run.add_argument("--workers", type=int, default=1, help="processes for the null guard's paths")
    null = sub.add_parser("null", help="the null guard alone, on synthetic books (no data)")
    null.add_argument("--out-dir", type=Path, required=True)
    null.add_argument("--workers", type=int, default=1)
    null.add_argument("--paths", type=int, default=vh07.NULL_PATHS, help="paths per model (pinned: 1,000)")
    args = ap.parse_args(argv)
    clock = as_utc(now or dt.datetime.now(dt.timezone.utc), "now")
    try:
        if args.command == "null":
            path = run_null(out_dir=args.out_dir, now=clock, paths=args.paths, workers=args.workers)
        else:
            vintage = rv5.stated_time(args.vintage, "--vintage")
            path = run_study(period=args.period, db=args.db, spy_db=args.spy_db, out_dir=args.out_dir,
                             vintage=vintage, now=clock, workers=args.workers)
    except (ValueError, SystemExit) as exc:  # after the verdict, ``run_study`` notes that on the error (R3-P3-1)
        after = [n for n in getattr(exc, "__notes__", ()) if n.startswith(STOPPED)]
        if after:  # "refused" reads as though nothing ran, and a SystemExit's own note is never shown
            raise SystemExit(f"{after[-1]} The step that stopped it: {type(exc).__name__}: {exc}") from exc
        if isinstance(exc, SystemExit):
            raise
        raise SystemExit(f"refused: {exc}") from exc
    print(f"wrote {path} (SHA-256 {sha256(path)})")
    if path.name.startswith(VERDICT):
        print(f"VERDICT: commit {path} now, before anything else")
    return 0


if __name__ == "__main__":
    sys.exit(main())
