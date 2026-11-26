"""Run VH-07, the loss-streak pause against random removal (S08-P12; docs/studies/VH07_PREREG.md and its dated
Changes). Read-only on every store. No IBKR, no network, no orders.

    .venv/bin/python scripts/run_vh07.py null --out-dir <scratch> [--workers 4]   # the null guard alone, no data
    .venv/bin/python scripts/run_vh07.py run --period design --vintage 2026-12-01T00:00Z --out-dir <scratch>
    .venv/bin/python scripts/run_vh07.py run --period verdict --vintage <the rebuild's> --out-dir docs/studies

``run`` needs the Mac's broad store (S08-P08, S08-P06's rebuild) and refuses without it: the cloud has none, and no
number is ever invented. The design period (2007-2018) only checks the code. The verdict period (signal closes from
2019-01-01 to 2026-09-30) is read once, from a clean, full clone, with the reviewed pre-registration and rules as code,
and only after the null guard (Changes, first entry, item 2, as the second entry amends it) has fixed L, B and any cap
on synthetic books, before any data is read. ``null`` runs that guard alone and writes its report, for Juno's check of
the null code before the verdict run (VH07_PREREG :164; Juno's round 3, R3-P3-1). Reports are new dated files, never
an overwrite: ``VH07_RESULT_<PERIOD>_<date>.md`` and ``VH07_NULL_GUARD_<date>.md``.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import math
import platform
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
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

from velocity.data.bars import as_utc  # noqa: E402
from velocity.data.calendar import MarketCalendar  # noqa: E402
from velocity.studies import overfit as study_overfit  # noqa: E402
from velocity.studies import panel as study_panel  # noqa: E402
from velocity.studies import stats as study_tests  # noqa: E402
from velocity.studies import vh07  # noqa: E402
from velocity.studies.panel import add_features, costs_round_trip, forward, load_panel, split_series  # noqa: E402
from velocity.studies.vh import _ids  # noqa: E402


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


common = _script("run_vh_studies")  # VH_COMMON's caveats and labels
rv5 = _script("run_vh05")  # VH-05's git guard, presence rule and refusal check, reused unchanged
overfit_checks = _script("run_overfit_checks")  # the registered trials' effective Sharpe ratios (the empirical V)

STUDIES = ROOT / "docs" / "studies"
PREREG = STUDIES / "VH07_PREREG.md"
# The pre-registration as amended by its second Changes entry, checked by Juno's round 3 (PASS;
# docs/reviews/S08-P12_REVIEW_ROUND3_2026-11-18.md) and recorded in the newest S08-P12 note. The registered text was
# 2f82c0f752302ca491648ac60b883f6f9d5adb527408ab831f221adb4a3df035, the first entry's
# 793be1d4a8ded6f92b95447fdccba1b68f96a61b79f677adb7d93c423282251e. A run under any other text stops.
PREREG_SHA256 = "9daef03e854638ec2eb8b035c54b2547533d6079693e1b435f694f8187adc71c"
# The rules as code, pinned when this runner was built (S08-P12, 2026-11-26) and to be re-pinned only after Juno's
# runner check (:164): a change to any of them stops a verdict run (VH-05's F6 guard).
RULES_SHA256: dict[str, str] = {
    # the books, the pause, the centring, the guard, the bars
    "velocity.studies.vh07": "e1c81ba539c2232b4ee38861d3f46bb9536daaffe6b2da11850077529b523997",
    "velocity.studies.stats": "bdb3a429f1d77be3fbcd674caa9ac2c6a9e3d05d61a5494f6bb1342ac1bcc35f",  # the EWC test
    "velocity.studies.overfit": "a28c8170ad493679712115c002db491536cb04445c56e4d7a2a44dc265e1eb37",  # DSR and PBO
    "velocity.studies.panel": "f4448d4b77962851ec57c342d7fee320cea65c3667f95a66b3c28bce91a4e6dd",  # features, loading
    "velocity_resources.stats.study_stats": "9742d2484fe264d45f386602d401d6a30344ff768c64a0e18816de82c6dc9ea5",  # holm
}
RULE_MODULES: dict[str, ModuleType] = {"velocity.studies.vh07": vh07, "velocity.studies.stats": study_tests,
                                       "velocity.studies.overfit": study_overfit, "velocity.studies.panel": study_panel,
                                       "velocity_resources.stats.study_stats": study_stats}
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
RESULT, VERDICT, NULL_REPORT = "VH07_RESULT_", "VH07_RESULT_VERDICT_", "VH07_NULL_GUARD_"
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


def verdict_guard(out_dir: Path, git: Git, studies: Path = STUDIES) -> None:
    """One VH-07 verdict run, ever: written under docs/studies, from a full clone with a clean tree (untracked files
    included), and never when a VH-07 verdict report exists on disk or anywhere in the repo's history."""
    if not rv5.under(out_dir, studies):
        raise SystemExit(f"a verdict run writes under {studies}, not {out_dir}")
    rv5.check_full_history(git)
    done = [str(p) for p in sorted(studies.rglob(f"{VERDICT}*.md"))]
    done += [line for line in git(*rv5.HISTORY_ARGV).splitlines() if Path(line).name.startswith(VERDICT)]
    if done:
        raise SystemExit(f"a VH-07 verdict run already exists ({done[0]}): it is never repeated")
    if git(*rv5.STATUS_ARGV).strip():
        raise SystemExit("a verdict run needs a clean tree (commit or remove every change, untracked files included)")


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
            cells = " | ".join(f"{c.size[b]:.2%}, {c.rule[b]:.2%}" for b in g.steps)
            lines.append(f"| {c.round_} | {m} | {c.lift:.6f} | {c.mean_t:+.3f} ({c.mc_se:.3f}) | "
                         f"{'pass' if c.check1 else 'FAIL'}{' (lean against the pause)' if c.against else ''} | "
                         f"{c.raw_t:+.3f} | {c.lean:+.6f} | {c.sd_t:.3f} | {c.removed:.1%} | {cells} |")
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


def load_signals(db: Path, vintage: dt.datetime, start: dt.date, end: dt.date, ends: set[pd.Timestamp], to: dt.date,
                 *, batch: int = BATCH, log: Callable[[str], None] = print) -> Loaded:
    """Every VH_COMMON signal from ``start`` to ``end``, stock by stock (one id per IBKR contract, ``vh._ids``),
    from bars known at ``vintage``."""
    ids = _ids(db, vintage)
    rows: list[dict] = []
    have: set[str] = set()
    pulled: dict[str, pd.Timestamp] = {}
    for k in range(0, len(ids), batch):
        raw = load_panel(db, start - dt.timedelta(days=LEAD_DAYS), to, vintage, ids[k:k + batch])
        if raw.empty:
            continue
        have.update(raw["security_id"].unique())
        pulled.update(raw.groupby("security_id")["known_at"].max().to_dict())
        f = add_features(split_series(raw))
        for _, g in f.groupby("security_id", sort=False):
            rows += vh07.stock_signals(g, pd.Timestamp(start), pd.Timestamp(end), ends)
        log(f"{min(k + batch, len(ids)):,} of {len(ids):,} stocks; {len(rows):,} signals")
    cols = ["security_id", "session", "close", "atr", "entry_open", "entry_session", "exit_open", "exit_session"]
    sig = pd.DataFrame(rows, columns=cols)
    return Loaded(sig, have, pd.Series(pulled, dtype="datetime64[ns, UTC]"))


def holiday(days: pd.Series) -> np.ndarray:
    """True inside FINRA's TAF holiday (no TAF on a sale)."""
    d = pd.to_datetime(days)
    return ((d >= study_panel.TAF_HOLIDAY[0]) & (d <= study_panel.TAF_HOLIDAY[1])).to_numpy()


def price(sig: pd.DataFrame) -> pd.DataFrame:
    """Each signal's D18 shares at 10 bps (0: not tradable) and its net USD at each reading, for the signals with an
    exit: the primary (10 bps, $1 minimum always), 2x (20 bps, the same q), the 1%-cap rule (10 bps), and VH_COMMON's
    $10,000 trade (at least one share; its 1%-cap costs, ``panel.costs_round_trip``)."""
    out = sig[sig["exit_session"].notna()].copy().reset_index(drop=True)
    entry, exit_ = out["entry_open"].to_numpy(float), out["exit_open"].to_numpy(float)
    taf_exit = ~holiday(out["exit_session"])
    out["q"] = vh07.d18_shares(out["close"].to_numpy(float), out["atr"].to_numpy(float),
                               taf=~holiday(out["session"]))
    q = out["q"].to_numpy(float)
    out["position"] = q * entry
    out["net10"] = vh07.trade_net(q, entry, exit_, vh07.SLIPPAGE, taf=taf_exit)
    out["net20"] = vh07.trade_net(q, entry, exit_, vh07.SLIPPAGE_2X, taf=taf_exit)
    out["net_cap"] = vh07.trade_net(q, entry, exit_, vh07.SLIPPAGE, minimum_always=False, taf=taf_exit)
    q10k = np.maximum(np.floor(vh07.NOTIONAL_10K / entry), 1.0)
    out["net_10k"] = vh07.trade_net(q10k, entry, exit_, vh07.SLIPPAGE, minimum_always=False, taf=taf_exit)
    out["ret_10k"] = costs_round_trip(entry, exit_, out["exit_session"])[1]
    return out


def weeks_of(sig: pd.DataFrame, days: list[dt.date], index: Callable[[pd.Series], np.ndarray]
             ) -> tuple[list[vh07.Week], np.ndarray, np.ndarray, np.ndarray]:
    """The period's signal weeks (every week end, with or without tradable signals) and, per signal row, its entry
    and exit session indexes and its security id's rank (the order of exits on one session)."""
    entry, exit_ = index(sig["entry_session"]), index(sig["exit_session"])
    ranks = {s: i for i, s in enumerate(sorted(sig["security_id"].unique()))}
    tie = sig["security_id"].map(ranks).to_numpy(np.int64) if len(sig) else np.zeros(0, np.int64)
    tradable = sig[sig["q"] > 0]
    by_day = {d: g.sort_values("security_id", kind="stable") for d, g in tradable.groupby(tradable["session"].dt.date)}
    closes = index(pd.Series(pd.to_datetime(days)))
    weeks = []
    for day, close in zip(days, closes):
        g = by_day.get(day)
        ids = tuple(g["security_id"]) if g is not None else ()
        weeks.append(vh07.Week(int(close), day.isoformat(), ids, tuple(g.index) if g is not None else ()))
    return weeks, entry, exit_, tie


def session_index(cal: MarketCalendar, start: dt.date, end: dt.date) -> Callable[[pd.Series], np.ndarray]:
    """Dates to market-session indexes (the first session on or after each date)."""
    days = np.array(cal.sessions(start, end), dtype="datetime64[D]")

    def index(values: pd.Series) -> np.ndarray:
        return np.searchsorted(days, pd.to_datetime(values).to_numpy().astype("datetime64[D]")).astype(np.int64)

    return index


# ------------------------------------------------------------------------------------------------ the analysis

@dataclass(frozen=True)
class Tested:
    """One weekly series read at B, with L subtracted where it applies."""
    values: np.ndarray
    test: study_tests.HarTest

    @property
    def bar(self) -> tuple[float, float]:
        return self.test.mean, self.test.lo if self.test.lo is not None else float("nan")


def tested(values: np.ndarray, b: int, lift: float = 0.0) -> Tested:
    v = np.asarray(values, float) - lift
    return Tested(v, study_tests.ewc_test(v.tolist(), df=b))


@dataclass
class Analysis:
    weeks: list[vh07.Week]
    books: vh07.Books
    readings: dict[tuple[str, str], vh07.Reading]  # (variant name, reading) -> Reading
    tests: dict[tuple[str, str], tuple[Tested, Tested]]  # -> (d^c with L, e)
    words: dict[str, str]
    holm: list[float]
    b: int
    lift: float
    capped: bool
    results: dict[str, np.ndarray]  # reading -> each entry's net USD (books, entries)


READINGS = {"10 bps": "net10", "20 bps": "net20"}
LOOKS = {"1%-cap rule, 10 bps": "net_cap", "$10,000 a trade, 10 bps": "net_10k"}


def analyse(sig: pd.DataFrame, weeks: list[vh07.Week], entry: np.ndarray, exit_: np.ndarray, tie: np.ndarray, *,
            last: int, b: int, lift: float, capped: bool, books: int, shuffles: int,
            log: Callable[[str], None] = print) -> Analysis:
    """C, P and R on the books, for every variant at both readings and the descriptive looks."""
    log("building the books ...")
    bk = vh07.build_books(weeks, entry, exit_, tie, n_books=books, last_closed=last)
    ev = vh07.events(bk)
    log("block permutations ...")
    perms = vh07.shuffle_perms(bk, shuffles)
    results = {r: bk.take(sig[col].to_numpy(float)) for r, col in {**READINGS, **LOOKS}.items()}
    w = len(weeks)
    readings, tests = {}, {}
    for v in vh07.VARIANTS:
        for r in READINGS:
            log(f"{v.name}, {r} ...")
            readings[(v.name, r)] = x = vh07.read(bk, ev, results[r], perms, v, w)
            tests[(v.name, r)] = (tested(x.dc, b, lift), tested(x.e, b))
    for r in LOOKS:  # descriptive: the primary re-priced; L only on the D18-sized look (it is in D18 dollars)
        x = vh07.read(bk, ev, results[r], perms, vh07.PRIMARY, w)
        readings[(vh07.PRIMARY.name, r)] = x
        tests[(vh07.PRIMARY.name, r)] = (tested(x.dc, b, lift if "1%" in r else 0.0), tested(x.e, b))

    def bars(v: vh07.Variant) -> vh07.Bars:
        (d10, e10), (d20, e20) = tests[(v.name, "10 bps")], tests[(v.name, "20 bps")]
        return vh07.Bars(d10.bar, e10.bar, d20.bar, e20.bar)

    ps = [tests[(v.name, "10 bps")][0].test.p_two_sided for v in vh07.SECONDARIES]
    adj = study_stats.holm([1.0 if p is None else p for p in ps])
    words = {vh07.PRIMARY.name: vh07.judge(bars(vh07.PRIMARY), capped=capped)}
    for v, p in zip(vh07.SECONDARIES, adj):
        words[v.name] = vh07.judge(bars(v), capped=capped, holm_p=p)
    return Analysis(weeks, bk, readings, tests, words, adj, b, lift, capped, results)


# ------------------------------------------------------------------------------------------------ the report

def usd(x: float | None, places: int = 2) -> str:
    return "n/a" if x is None or not math.isfinite(float(x)) else f"{float(x):+,.{places}f}"


def pct(x: float | None) -> str:
    return "n/a" if x is None or not math.isfinite(float(x)) else f"{float(x) * 100:+.2f}%"


def mmr(values: np.ndarray, fmt: str = "{:,.0f}") -> str:
    med, lo, hi = vh07.summary(values)
    return "n/a" if not math.isfinite(med) else f"{fmt.format(med)} ({fmt.format(lo)} to {fmt.format(hi)})"


def cells(t: Tested, weeks: int) -> str:
    x = t.test
    return (f"{usd(x.mean, 4)} | {usd(x.lo, 4)} to {usd(x.hi, 4)} | "
            f"{'n/a' if x.p_two_sided is None else f'{x.p_two_sided:.3f}'} | {usd(x.mean * weeks)}")


def result_lines(a: Analysis, period: str, g: vh07.Guard | None = None) -> list[str]:
    w = len(a.weeks)
    head = ("| Variant | Reading | Mean d^c (USD/book/week) | 95% EWC interval | p | Per book over the period | "
            "Mean e | 95% EWC interval | p | Per book over the period |")
    lines = [f"Weekly values in USD per book (means over the {len(a.books.n):,} books), one per signal week ({w}). "
             f"95% two-sided EWC intervals, B = {a.b}" + (f"; L = {a.lift:.6f} subtracted from every d^c" if a.lift
                                                          else "") + ".", "", head, "|---" * 10 + "|"]
    for v in vh07.VARIANTS:
        for r in READINGS:
            dc, e = a.tests[(v.name, r)]
            lines.append(f"| {v.name} | {r} | {cells(dc, w)} | {cells(e, w)} |")
    lines += ["", common.label(a.words[vh07.PRIMARY.name], period).replace("Primary verdict", "Primary verdict (N = 3, "
                                                                                                "K = 20)")]
    if a.capped:
        lines.append("The null guard caps VH-07 at INCONCLUSIVE (see the null guard).")
    if g is not None:  # Changes, second entry, item 3: beside the verdict, whatever check 1 gave
        se = a.tests[(vh07.PRIMARY.name, "10 bps")][0].test.se
        moved = (f"; L = {g.lift:.6f} USD per book per week moved the primary's real d^c at 10 bps by "
                 f"{-g.lift / se:+.3f} in t (its own EWC se; on the null models, see the null guard)"
                 if g.lift and se else "")
        lines.append("Beside it, the null paths' mean t of d^c (final round, at B = "
                     f"{g.steps[0]}; a negative one is a residual lean against the pause, lost power): " +
                     "; ".join(f"{m} {c.mean_t:+.3f} (Monte Carlo SE {c.mc_se:.3f})" for m, c in g.final.items()) +
                     moved + ".")
    lines += ["", "Secondaries (Holm over the two, on the two-sided EWC p of d^c at 10 bps; never a basis for PASS "
                  "alone; a secondary's PASS also needs its Holm p below 0.05):"]
    for v, p in zip(vh07.SECONDARIES, a.holm):
        word = a.words[v.name] if period == "verdict" else "design run, no verdict"
        lines.append(f"- {v.name}: Holm p {p:.3f}; {word}.")
    return lines


def beside_lines(a: Analysis) -> list[str]:
    """The raw d as registered, c_bar, and the mean k' against k (Changes, first entry, item 1, "Reported beside")."""
    lines = ["| Variant | Reading | Raw d per book over the period | c_bar (USD per book) | d^c per book | Mean k | "
             "Mean k' | Triggers per book, median (range) |", "|---" * 8 + "|"]
    for (name, r), x in a.readings.items():
        dc = a.tests[(name, r)][0].values  # as tested: L only where it applies
        lines.append(f"| {name} | {r} | {usd(x.d.sum())} | {usd(x.c_bar)} | {usd(dc.sum())} | "
                     f"{x.k.mean():.2f} | {x.k_prime.mean():.2f} | {mmr(x.triggers)} |")
    return lines


def book_lines(a: Analysis, sig: pd.DataFrame) -> list[str]:
    bk = a.books
    p = a.readings[(vh07.PRIMARY.name, "10 bps")]
    valid = bk.valid
    pos = bk.take(sig["position"].to_numpy(float))
    removed_pos = float(pos[p.removed].mean()) if p.removed.any() else float("nan")
    loss10, loss20 = ((a.results[r][valid] < 0).mean() for r in READINGS)
    share = np.divide(p.k, p.n, out=np.full(len(p.k), np.nan), where=p.n > 0)
    k_mean = float(p.k.mean())
    d_total, dc_total = float(p.d.sum()), float(a.tests[(vh07.PRIMARY.name, "10 bps")][0].values.sum())
    per = [f"{label} {usd(t / k_mean)} USD ({(t / k_mean) / removed_pos * 100:+.2f} points of the position)"
           if k_mean > 0 and math.isfinite(removed_pos) else f"{label} n/a" for label, t in (("d", d_total),
                                                                                           ("d^c", dc_total))]
    return [f"- **Entries:** {int(bk.n.sum()):,} in all, per book {mmr(bk.n)}; entries not made because the exit "
            f"falls after the vintage's last closed session: {bk.dropped:,}. A signal with no bar 20 sessions after "
            f"its entry is not a VH_COMMON signal, so it never enters a week's pick list (counted under Signals): "
            f"that reads bars after the signal close, a survivorship cut inside the hold.",
            f"- **The control's loss rate** (net below 0): {loss10:.1%} at 10 bps, {loss20:.1%} at 20 bps.",
            f"- **The primary at 10 bps:** triggers per book {mmr(p.triggers)}; entries removed (k_b) {mmr(p.k)}; the "
            f"share removed {mmr(share, '{:.1%}')}.",
            f"- **Per removed entry** (the period's gain per book over the mean k_b; points of the mean position of "
            f"the removed entries, {usd(removed_pos)} USD): " + "; ".join(per) + "."]


def control_lines(a: Analysis, sig: pd.DataFrame, spy_fwd: pd.Series) -> list[str]:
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


def look_lines(a: Analysis, sig: pd.DataFrame, *, asbuilt: vh07.Books | None, percentile: np.ndarray | None,
               draws: int) -> list[str]:
    w = len(a.weeks)
    lines = ["Descriptive; none is a trial and none decides anything (VH07_PREREG, \"Other looks, not trials\"). The "
             "deflated Sharpe ratio is also shown at N = 30 (above).", ""]
    for r in LOOKS:
        dc, e = a.tests[(vh07.PRIMARY.name, r)]
        note = "" if "1%" in r else "; L not applied: it is in D18 dollars"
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
    for name, t in zip(("d^c", "e"), a.tests[(vh07.PRIMARY.name, "10 bps")]):
        bt = study_tests.week_bootstrap(t.values.tolist(), block=8)
        lines.append(f"- **The 8-week moving-block bootstrap** of the primary's {name} at 10 bps (no verdict weight): "
                     f"{usd(bt.lo, 4)} to {usd(bt.hi, 4)} USD/book/week.")
    return lines


def build_bar_lines(a: Analysis, period: str) -> list[str]:
    """PROTOCOL §1's bars for building (VH07_PREREG "What the verdict decides"; Changes, first entry, item 4)."""
    w = len(a.weeks)
    series = {v.name: a.tests[(v.name, "10 bps")][0].values for v in vh07.VARIANTS}
    srs = {k: vh07.weekly_sharpe(v, a.b) for k, v in series.items()}
    others = [x[0] for x in (overfit_checks.implied(t) for t in overfit_checks.TRIALS) if x]
    v_emp = vh07.empirical_variance([*others, *srs.values()])
    v_null = study_overfit.null_sharpe_variance(w)
    lines = [f"Reported whatever the verdict; they matter only after a PASS. Weekly Sharpe ratio of d^c at 10 bps = "
             f"mean / (EWC se x sqrt(W)) at B = {a.b}; null V = 1/(W - 1) = {v_null:.6f}; empirical V = {v_emp:.6f} "
             f"(the {len(others)} registered trials of `scripts/run_overfit_checks.py` and VH-07's three).", "",
             "| Variant | Weekly SR | DSR, N = 16, null V | DSR, N = 16, empirical V | DSR, N = 30, null V | "
             "DSR, N = 30, empirical V |", "|---|---|---|---|---|---|"]

    def cell(x: float | None) -> str:
        return "n/a" if x is None or not math.isfinite(x) else f"{x:.3f}"

    for name, s in series.items():
        vals = [vh07.dsr(s, a.b, n, var) for n in (vh07.TRIALS, vh07.TRIALS_SENSITIVITY) for var in (v_null, v_emp)]
        lines.append(f"| {name} | {cell(srs[name])} | " + " | ".join(cell(x) for x in vals) + " |")
    try:
        pbo = study_overfit.pbo_cscv(np.column_stack(list(series.values())).tolist())
        lines += ["", f"PBO by CSCV over the three variants' weekly d^c at 10 bps: {pbo.pbo:.3f} ({pbo.n_splits} "
                      f"splits of {pbo.n_blocks} blocks; {pbo.rows_dropped} earliest weeks dropped; with 3 columns PBO "
                      f"is coarse). Bars: DSR >= {vh07.DSR_BAR} under both V at N = 16, PBO <= {vh07.PBO_BAR}."]
    except ValueError as exc:
        lines += ["", f"PBO: not computed ({exc})."]
    p = a.tests[(vh07.PRIMARY.name, "10 bps")]
    if period == "design":
        lines.append(f"Design-period condition for building (point estimates at 10 bps): mean d^c "
                     f"{usd(p[0].test.mean, 4)} {'> 0' if p[0].test.mean > 0 else '<= 0'}, mean e "
                     f"{usd(p[1].test.mean, 4)} {'> 0' if p[1].test.mean > 0 else '<= 0'}.")
    else:
        lines.append("The design-period condition (mean d^c > 0 and mean e > 0 at 10 bps) is read from the design "
                     "report, `VH07_RESULT_DESIGN_*.md`.")
    return lines


def signal_lines(raw: pd.DataFrame, sig: pd.DataFrame, weeks: list[vh07.Week], last: dt.date,
                 cal: MarketCalendar) -> list[str]:
    no_exit = raw[raw["exit_session"].isna()]
    late = 0
    if len(no_exit):  # the exit session 1 + 20 sessions after each signal close, from one session list
        days = np.array(cal.sessions(no_exit["session"].min().date(), last + dt.timedelta(days=60)), "datetime64[D]")
        at = np.searchsorted(days, no_exit["session"].to_numpy().astype("datetime64[D]")) + 1 + vh07.HOLD
        late = int((days[np.minimum(at, len(days) - 1)] > np.datetime64(last)).sum())
    tradable = sig[sig["q"] > 0]
    zero = sig[sig["q"] == 0]
    per_week = pd.Series([len(wk.ids) for wk in weeks], dtype=float)
    zero_week = zero.groupby(zero["session"].dt.date).size().reindex([dt.date.fromisoformat(wk.day) for wk in weeks],
                                                                      fill_value=0)
    return [f"- **Signals:** {len(raw):,} eligible week-end signals (VH_COMMON's floor, 252 sessions of history, a "
            f"finite ATR(14)); {len(no_exit):,} have no bar 20 sessions after the entry and are not traded: {late:,} "
            f"because the exit falls after the vintage's last closed session ({last}), {len(no_exit) - late:,} "
            f"because the stock's bars end first.",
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


def write(out_dir: Path, stem: str, lines: list[str], *, once: bool = False, suffix: str = ".md") -> Path:
    """A new file, never an old one overwritten: ``<stem><suffix>``, else ``_2``, ``_3``; ``once`` refuses a second."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for n in range(1, 2 if once else 1000):
        path = out_dir / (f"{stem}{suffix}" if n == 1 else f"{stem}_{n}{suffix}")
        try:
            with path.open("x", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
        except FileExistsError:
            continue
        return path
    raise SystemExit(f"{out_dir / stem}{suffix} exists: results are never overwritten")


def save_series(folder: Path, period: str, a: Analysis, today: dt.date) -> tuple[Path, str]:
    """Every variant's and reading's weekly d, d^c (with L) and e, beside the stores (never committed), for PBO and
    the DSR moments later (S08-P07 §5.4's practice)."""
    frame = pd.DataFrame({"week": [wk.day for wk in a.weeks]})
    for (name, r), x in a.readings.items():
        tag = f"{name.split(' (')[0]}|{r}"
        frame[f"d|{tag}"] = x.d
        frame[f"dc|{tag}"] = a.tests[(name, r)][0].values
        frame[f"e|{tag}"] = x.e
    text = frame.to_csv(index=False, float_format="%.17g", lineterminator="\n").splitlines()
    path = write(folder, f"VH07_{period.upper()}_weekly_{today.isoformat()}", text, suffix=".csv")
    return path, sha256(path)


# ------------------------------------------------------------------------------------------------ the commands

def run_null(*, out_dir: Path, now: dt.datetime, git: Git = rv5.git, prereg: Path = PREREG,
             pin: str = PREREG_SHA256, paths: int = vh07.NULL_PATHS, books: int = vh07.BOOKS,
             shuffles: int = vh07.SHUFFLES, weeks: int | None = None, workers: int = 1,
             log: Callable[[str], None] = print) -> Path:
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
    return write(out_dir, f"{NULL_REPORT}{now:%Y-%m-%d}", lines)


def run_study(*, period: str, db: Path, spy_db: Path, out_dir: Path, vintage: dt.datetime, now: dt.datetime,
              git: Git = rv5.git, studies: Path = STUDIES, universe: Path = UNIVERSE, prereg: Path = PREREG,
              pin: str = PREREG_SHA256, rules: Mapping[str, str] = RULES_SHA256,
              span: tuple[dt.date, dt.date] | None = None,
              books: int = vh07.BOOKS, shuffles: int = vh07.SHUFFLES, draws: int = vh07.DRAWS,
              null_paths: int = vh07.NULL_PATHS, workers: int = 1, series_dir: Path | None = DATA / "studies",
              log: Callable[[str], None] = print) -> Path:
    """One VH-07 run. Every guard runs before any data is read; for the verdict, so does the null guard."""
    now, vintage = as_utc(now, "now"), as_utc(vintage, "vintage")
    verdict = period == "verdict"
    if verdict:
        verdict_guard(out_dir, git, studies)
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
    g: vh07.Guard | None = None
    if verdict:
        g = run_guard(len(days), paths=null_paths, books=books, shuffles=shuffles, workers=workers, log=log)
    b = g.b if g is not None else study_tests.ewc_df(len(days))
    lift = g.lift if g is not None else 0.0
    capped = g.capped if g is not None else False

    # ---- data: from here on, numbers exist
    listed_order = rv5.universe_order(universe)
    listed = set(listed_order)
    loaded = load_signals(db, vintage, start, end, {pd.Timestamp(d) for d in days}, last, log=log)
    told = rv5.read_answers(rv5.load_answers(db, vintage), loaded.pulled, listed)
    check = rv5.check_refusals(told.credit, listed_order, vintage, rv5.universe_parts(universe))
    have = loaded.have & listed
    gone = len(set(told.credit.index) - have)
    if verdict:
        rv5.presence(pd.DataFrame({"security_id": sorted(have)}), listed, set(told.credit.index))
    sig = price(loaded.sig)
    if not (sig["q"] > 0).any():
        raise SystemExit(f"no tradable signal (D18's q >= 1 with an exit bar) from {start} to {end} in {db.name}: "
                         f"nothing to measure; no report was written")
    index = session_index(cal, start - dt.timedelta(days=LEAD_DAYS), last + dt.timedelta(days=7))
    weeks, entry, exit_, tie = weeks_of(sig, days, index)
    last_i = int(index(pd.Series([pd.Timestamp(last)]))[0])
    a = analyse(sig, weeks, entry, exit_, tie, last=last_i, b=b, lift=lift, capped=capped, books=books,
                shuffles=shuffles, log=log)
    asbuilt = vh07.build_books(weeks, entry, exit_, tie, n_books=books, last_closed=last_i,
                               pause=(vh07.PRIMARY, sig["net10"].to_numpy(float)))
    p10 = a.readings[(vh07.PRIMARY.name, "10 bps")]
    percentile = vh07.removal_percentile(a.books, a.results["10 bps"], p10.removed, draws=draws)
    spy = add_features(load_panel(spy_db, start - dt.timedelta(days=LEAD_DAYS), last, vintage, [SPY]))
    if spy.empty:
        spy_fwd = pd.Series(dtype=float)
    else:
        fwd = forward(spy, vh07.HOLD)
        spy_fwd = pd.Series((fwd["exit_open"] / fwd["entry_open"] - 1).to_numpy(), index=fwd["session"])

    lines = [f"# VH-07 loss-streak pause: {period} period (signal closes {start} to {end})", "",
             f"Run {now:%Y-%m-%d %H:%M} UTC by `scripts/run_vh07.py` (`velocity/studies/vh07.py`). Pre-registration "
             f"`docs/studies/VH07_PREREG.md`, SHA-256 `{prov.prereg_sha}` (with its two dated Changes entries); "
             f"shared design `VH_COMMON.md`, SHA-256 `{sha256(STUDIES / 'VH_COMMON.md')}`. Research, not investment "
             f"advice.", "",
             f"- **Code:** commit `{prov.commit}`{' (with uncommitted changes)' if prov.dirty else ' (clean tree)'}; "
             f"the rules as code (SHA-256): " + "; ".join(f"`{m}` `{s}`" for m, s in prov.rules.items()) +
             f". Python {prov.python} (R's draws use its `random.sample`), numpy {prov.numpy}. Recorded before any "
             f"data was read.",
             f"- **Data:** `{db.name}` read-only at vintage {vintage.isoformat()} (last closed session {last}); SPY "
             f"from `{spy_db.name}`.",
             *presence_lines(len(have), len(listed), told, gone, check, verdict),
             *signal_lines(loaded.sig, sig, weeks, last, cal),
             f"- **Books:** {books:,} books of 2 slots, hashed phases and picks; M = {shuffles} block permutations per "
             f"book; D18's halts off in every arm.", ""]
    if g is not None:
        lines += ["## The null guard (before any data was read)", "", *guard_lines(g, len(days)), ""]
    else:
        lines += ["No null guard on the design period: the guard is pinned to the verdict period's weeks (Changes, "
                  f"first entry, item 2); here B = ewc_df(W) = {b} and L = 0.", ""]
    lines += ["## The pause against random removal (d^c) and against no pause (e)", "", *result_lines(a, period, g), "",
              "## Beside it", "", *beside_lines(a), "", "## The books", "", *book_lines(a, sig), "",
              *control_lines(a, sig, spy_fwd), "", "## The bars for building (PROTOCOL §1)", "",
              *build_bar_lines(a, period), "", "## Other looks", "",
              *look_lines(a, sig, asbuilt=asbuilt, percentile=percentile, draws=draws), "", "## Caveats", "",
              common.CAVEAT,
              VH07_CAVEAT]
    if series_dir is not None:
        path, digest = save_series(series_dir, period, a, now.date())
        lines += ["", f"Weekly series saved beside the stores (never committed): `{path.name}`, SHA-256 `{digest}`."]
    return write(out_dir, f"{RESULT}{period.upper()}_{now:%Y-%m-%d}", lines, once=verdict)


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
    except ValueError as exc:
        raise SystemExit(f"refused: {exc}") from exc
    print(f"wrote {path} (SHA-256 {sha256(path)})")
    if path.name.startswith(VERDICT):
        print(f"VERDICT: commit {path} now, before anything else")
    return 0


if __name__ == "__main__":
    sys.exit(main())
