"""VH-05, the measurement: does SI2601 pick better stocks? (S08-P06; docs/studies/VH05_PREREG.md, VH_COMMON.md Changes).

Pure functions over a features panel (``panel.add_features`` output with the returns of ``attach_returns``, built
from ``panel.forward``) and the picks in ``docs/studies/VH05_RUNS.csv``. Nothing here reads a database, the network
or a clock; the price store lives on the operator's Mac, so a caller loads the panel there.

The chain, one step per function:

1. ``load_runs``: the picks, each with the instant its run became known (23:59 Vancouver on the run date).
2. ``signal_session``: the last session whose close was known by then. The trade buys at the next session's open
   and sells ``H`` sessions later (``panel.forward``).
3. ``matched_controls``: for each pick, 5 stocks drawn with a fixed seed from the eligible stocks of the pick's cell,
   from bars known at the signal close.
4. ``run_differences``: per weekly run, d = mean net return of the picks minus that of their controls, at H = 20
   (primary) and H = 5 and 60 (secondary), at 10 bps and at 2x (20 bps) slippage a side.
5. ``summarize``: the interval, the anytime-valid monitor, the decision rule and the Holm adjustment.

Caveats every result carries (VH_COMMON.md): current listings only (survivorship; picks and controls alike), price
returns only (no dividends), prices split-adjusted as of the pull (ADR-001), and IBKR's volume behind the $5M floor.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import random
import re
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, NamedTuple, Sequence
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from velocity_resources.stats.study_stats import holm, sequential_ship_monitor

from velocity.data.bars import as_utc
from velocity.data.calendar import MarketCalendar
from velocity.studies.panel import add_features, forward, split_series
from velocity.studies.stats import WeekTest, week_bootstrap

VANCOUVER = ZoneInfo("America/Vancouver")
H_PRIMARY = 20
HORIZONS = (H_PRIMARY, 5, 60)  # the primary first, then the two secondaries that can be measured (PREREG)
SLIPPAGE_BPS = 10.0  # a side; the registered cost
SLIPPAGE_2X_BPS = 20.0  # the 2x check every pass must also hold at
K_CONTROLS = 5
DV_BINS, MOM_BINS, VOL_BINS = 10, 5, 3  # dollar-volume decile x 60-session return quintile x volatility tercile
V23_START = dt.date(2026, 9, 6)  # SI2601 v2.3 and later: the primary analysis (PREREG, "Engine versions")
FAMILY_PRIMARY, FAMILY_OLD = "v2.3+", "v2.1"
MIN_RUNS = 26  # no verdict before this many matured v2.3+ runs, unless the monitor crosses
LOOKS = (26, 52)  # the runs at which the interval rules are read ("continues to 52 runs")
BLOCK = 4  # runs per resampled block (VH_COMMON Changes, 2026-10-14)
N_BOOT, BOOT_SEED = 2000, 0
MONITOR_LO, MONITOR_HI, MONITOR_ALPHA = -0.30, 0.30, 0.05  # d clipped to [-0.30, +0.30]; baseline 0 (PREREG)
PASS, FAIL, INCONCLUSIVE, NO_VERDICT = "PASS", "FAIL", "INCONCLUSIVE", "NO VERDICT"
INDUSTRY = "industry-matched (once industry data is loaded)"  # PREREG secondary 3: not measurable yet

_VERSION = re.compile(r"\bv(\d+)(?:\.(\d+))?")
_REQUIRED_COLUMNS = ("security_id", "session", "adv20", "ret60", "vol20", "eligible")


# ---------------------------------------------------------------- 1. the picks

def engine_family(engine: str, run: dt.date) -> str:
    """``v2.3+`` for runs from 2026-09-06 (SI2601 v2.3 and later), else ``v2.1``. The date is the registered rule;
    the engine label must agree with it, or the run is refused (a mislabelled run would move the primary sample)."""
    by_date = FAMILY_PRIMARY if run >= V23_START else FAMILY_OLD
    text = engine.lower()
    match = _VERSION.search(text)
    if match:
        by_label = FAMILY_PRIMARY if (int(match[1]), int(match[2] or 0)) >= (2, 3) else FAMILY_OLD
    elif "first build" in text:
        by_label = FAMILY_OLD
    else:
        raise ValueError(f"cannot read an SI2601 version from engine {engine!r} (run {run})")
    if by_label != by_date:
        raise ValueError(f"engine {engine!r} contradicts the run date {run} (v2.3 starts {V23_START})")
    return by_date


def _known_at(text: str, run: dt.date) -> dt.datetime:
    """The run's known time in UTC: the CSV's own timestamp, or 23:59 Vancouver on the run date when it is blank
    (PREREG: version history is not readable, so the end of the run date is the conservative choice)."""
    text = text.strip()
    if not text:
        return dt.datetime.combine(run, dt.time(23, 59), tzinfo=VANCOUVER).astimezone(dt.timezone.utc)
    return as_utc(dt.datetime.fromisoformat(text), "known_at_local")  # a naive time is refused (ADR-008)


def load_runs(path: Path | str) -> pd.DataFrame:
    """The picks of ``VH05_RUNS.csv`` (columns run, engine, known_at_local, ticker), one row per pick: ``run`` (a
    date), ``engine``, ``family`` (``v2.3+`` or ``v2.1``), ``known_at`` (UTC) and ``ticker``. Refuses a naive time, a
    ticker twice in one run, and a run with two engines or two known times: each would silently move the sample."""
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = {"run", "engine", "known_at_local", "ticker"} - set(raw.columns)
    if missing:
        raise ValueError(f"{path}: missing columns {sorted(missing)}")
    rows = []
    for rec in raw.to_dict("records"):
        run = dt.date.fromisoformat(rec["run"].strip())
        ticker = rec["ticker"].strip().upper()
        if not ticker:
            raise ValueError(f"{path}: run {run} has a pick with no ticker")
        engine = rec["engine"].strip()
        rows.append({"run": pd.Timestamp(run), "engine": engine, "family": engine_family(engine, run),
                     "known_at": pd.Timestamp(_known_at(rec["known_at_local"], run)), "ticker": ticker})
    if not rows:
        raise ValueError(f"{path}: no picks")
    out = pd.DataFrame(rows).sort_values("run", kind="stable").reset_index(drop=True)
    twice = out[out.duplicated(["run", "ticker"], keep=False)]
    if not twice.empty:
        raise ValueError(f"{path}: a ticker twice in one run: {sorted(set(twice['ticker']))}")
    for col in ("engine", "known_at"):
        if (out.groupby("run")[col].nunique() > 1).any():
            raise ValueError(f"{path}: a run with more than one {col}")
    return out


def signal_session(known_at: dt.datetime, sessions: pd.DatetimeIndex,
                   calendar: MarketCalendar | None = None) -> pd.Timestamp | None:
    """The signal session: the last exchange session whose close was known at ``known_at`` (an aware time), if
    ``sessions`` has it. The trade buys at the next session's open, so nothing after ``known_at`` is used.

    A close is known at the exchange's own closing time (13:00 PT, or earlier on an early close), so a run known at
    23:59 PT on a session date signals on that date's close, though the UTC date is already the next one. A Sunday
    run, or one on a holiday, signals on the session before. If the panel lacks that session (a stale panel, or a
    hole in the data) the answer is ``None``, never an older close: that would shift the entry and every exit."""
    cal = calendar or MarketCalendar()
    signal = pd.Timestamp(cal.last_closed_session(as_utc(known_at, "known_at")))
    return signal if signal in sessions else None


# ---------------------------------------------------------------- 2. the matched controls

def ticker_key(security_id: str) -> str:
    """``NYSE:PODD`` and the later series ``NYSE:PODD#2`` both read ``PODD``."""
    return str(security_id).rpartition(":")[2].split("#")[0].upper()


def pick_seed(run: dt.date | pd.Timestamp | str, ticker: str) -> int:
    """The seed behind a pick's control draw: a SHA-256 of (run, ticker). Python's ``hash()`` changes with every
    process (PYTHONHASHSEED), so it would draw different controls on each run."""
    key = f"{pd.Timestamp(run).date().isoformat()}|{ticker.strip().upper()}"
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big")


def neighbour_order(quintile: int, n: int = MOM_BINS) -> list[int]:
    """The order in which neighbouring momentum quintiles join a thin cell: by distance, the lower quintile first
    (PREREG: "added in a fixed order"). Quintile 2 gives 1, 3, 0, 4; quintile 0 gives 1, 2, 3, 4."""
    return [q for dist in range(1, n) for q in (quintile - dist, quintile + dist) if 0 <= q < n]


def _bins(values: np.ndarray, pool: np.ndarray, n: int) -> np.ndarray:
    """Bin 0..n-1 of each value against the pool's n-quantile edges (linear interpolation; a value on an edge falls
    in the upper bin); -1 where the value is undefined. A value outside the pool's range takes the end bin."""
    edges = np.quantile(pool, np.arange(1, n) / n)
    return np.where(np.isfinite(values), np.searchsorted(edges, values, side="right"), -1)


def _cells(day: pd.DataFrame) -> pd.DataFrame:
    """Each stock's dollar-volume decile (``dv``), 60-session return quintile (``mom``) and 20-session volatility
    tercile (``vol``), cut at the eligible stocks of the day, whether it can be a control (``pool``: eligible
    with all three features defined) and its ticker (``key``)."""
    feats = {c: day[c].to_numpy(float) for c in ("adv20", "ret60", "vol20")}
    pool = day["eligible"].to_numpy(bool) & np.all([np.isfinite(v) for v in feats.values()], axis=0)
    out = pd.DataFrame({"pool": pool, "key": day["security_id"].map(ticker_key).to_numpy()}, index=day.index)
    for col, name, n in (("adv20", "dv", DV_BINS), ("ret60", "mom", MOM_BINS), ("vol20", "vol", VOL_BINS)):
        out[name] = _bins(feats[col], feats[col][pool], n) if pool.any() else -1
    return out


def _one_day(day: pd.DataFrame) -> None:
    """Refuse a frame that is not one session's cross-section: with later sessions in it, the controls could be
    chosen from bars after the signal close."""
    missing = [c for c in _REQUIRED_COLUMNS if c not in day]
    if missing:
        raise ValueError(f"the signal-day frame lacks {missing}")
    if day["session"].nunique() > 1:
        raise ValueError("matched_controls takes the signal session's rows only: later bars must not reach it")
    if day["security_id"].duplicated().any():
        raise ValueError("a stock twice on the signal session")


def _controls(day: pd.DataFrame, cells: pd.DataFrame, ticker: str, run: dt.date | pd.Timestamp | str, k: int,
              run_picks: Iterable[str]) -> tuple[str | None, list[str], int, str]:
    """(the pick's security id, its controls, quintiles added, why there are none). See ``matched_controls``."""
    keys = cells["key"].to_numpy()
    hits = np.flatnonzero(keys == ticker)
    if len(hits) != 1:
        return None, [], 0, "no bars at the signal close" if len(hits) == 0 else "ticker matches several stocks"
    i = int(hits[0])
    ids = day["security_id"].to_numpy()
    dv, mom, vol = (int(cells[c].iat[i]) for c in ("dv", "mom", "vol"))
    if min(dv, mom, vol) < 0:
        return str(ids[i]), [], 0, "features undefined at the signal close (too little history)"
    banned = {ticker_key(t) for t in run_picks} | {ticker}
    free = (cells["pool"].to_numpy() & ~np.isin(keys, list(banned)) & (cells["dv"].to_numpy() == dv)
            & (cells["vol"].to_numpy() == vol))
    mom_all = cells["mom"].to_numpy()
    order = [mom, *neighbour_order(mom)]  # the pick's own quintile, then the neighbours as they would be added
    for widened in range(len(order)):
        found = sorted(ids[free & np.isin(mom_all, order[:widened + 1])].tolist())
        if len(found) >= k:
            break
    if len(found) > k:
        found = sorted(random.Random(pick_seed(run, ticker)).sample(found, k))
    return str(ids[i]), found, widened, "" if found else "no eligible control in the cell"


def matched_controls(day: pd.DataFrame, pick: str, run: dt.date | pd.Timestamp | str, k: int = K_CONTROLS, *,
                     run_picks: Iterable[str] = ()) -> list[str]:
    """The security ids of ``pick``'s matched controls (sorted), drawn on the signal session.

    ``day`` is the signal session's rows only (security_id, session, adv20, ret60, vol20, eligible), so no bar after
    the signal close can reach the draw. A control is:
    - eligible (price >= $5 and 20-session average dollar volume >= $5M, the ``eligible`` column);
    - not picked in this run: neither ``pick`` nor anything in ``run_picks`` (all the run's tickers);
    - in the pick's cell of dollar-volume decile x 60-session return quintile x volatility tercile, cut at the
      eligible stocks of the day (a pick outside their range takes the end bin).

    A cell with fewer than ``k`` stocks takes the pick's neighbouring momentum quintiles, one at a time in
    ``neighbour_order``, until it has ``k``; then ``k`` are drawn from the widened cell with
    ``random.Random(pick_seed(run, pick))``. If even the widest cell (all quintiles, same decile and tercile) holds
    fewer than ``k``, all of them are returned. Empty when the pick has no usable row that day."""
    _one_day(day)
    ticker = pick.strip().upper()
    return _controls(day, _cells(day), ticker, run, k, run_picks)[1]


# ---------------------------------------------------------------- 3. the weekly differences

def attach_returns(panel: pd.DataFrame, horizons: Sequence[int] = HORIZONS) -> pd.DataFrame:
    """Add each stock's net return from a signal at that close, buying at the next open and selling ``h`` sessions
    later (``panel.forward``): ``net<h>`` at 10 bps slippage a side and ``net<h>_2x`` at 20 bps. Load the panel from
    about 100 sessions before the first run (``ret60`` needs 61 bars) to as late as there are bars: the exits of
    the latest runs need them."""
    out = panel.sort_values(["security_id", "session"]).reset_index(drop=True)
    slim = out[["security_id", "session", "open"]]
    for h in horizons:
        for bps, suffix in ((SLIPPAGE_BPS, ""), (SLIPPAGE_2X_BPS, "_2x")):
            out[f"net{h}{suffix}"] = forward(slim, h, slippage_bps=bps)["net"].to_numpy()
    return out


def _require(panel: pd.DataFrame) -> None:
    nets = [f"net{h}{s}" for h in HORIZONS for s in ("", "_2x")]
    missing = [c for c in (*_REQUIRED_COLUMNS, *nets) if c not in panel]
    if missing:
        raise ValueError(f"the panel lacks {missing}: build it with panel.add_features, then attach_returns")
    if getattr(panel["session"].dt, "tz", None) is not None:
        raise ValueError("panel sessions are exchange dates and must be timezone-naive")


def _mean_diff(by_id: pd.DataFrame, selected: list[tuple[str, str, list[str]]],
               col: str) -> tuple[float, float, float, int]:
    """(d, picks' mean, controls' mean, picks counted) of ``col``: for each pick, its net minus the mean net of its
    controls that have one; picks whose own net, or all of whose controls' nets, are missing are left out."""
    net = by_id[col]
    picks, ctrls = [], []
    for _, pid, controls in selected:
        own, theirs = net.get(pid, np.nan), net.reindex(controls).dropna()
        if np.isfinite(own) and len(theirs):
            picks.append(float(own))
            ctrls.append(float(theirs.mean()))
    if not picks:
        return np.nan, np.nan, np.nan, 0
    return (statistics.fmean(p - c for p, c in zip(picks, ctrls)), statistics.fmean(picks), statistics.fmean(ctrls),
            len(picks))


def _one_run(panel: pd.DataFrame, sessions: pd.DatetimeIndex, cal: MarketCalendar, run: pd.Timestamp,
             group: pd.DataFrame, k: int) -> dict:
    tickers = group["ticker"].tolist()
    known_at = group["known_at"].iloc[0]
    signal = signal_session(known_at.to_pydatetime(), sessions, cal)
    row: dict = {"run": run, "engine": group["engine"].iloc[0], "family": group["family"].iloc[0], "known_at": known_at,
                 "signal": signal if signal is not None else pd.NaT, "entry": pd.NaT, "n_picks": len(tickers),
                 "n_used": 0, "n_ineligible": 0, "n_widened": 0, "unmatched": (), "controls": {},
                 "pick_mean": np.nan, "control_mean": np.nan}
    for h in HORIZONS:
        row.update({f"matured{h}": False, f"d{h}": np.nan, f"d{h}_2x": np.nan})
    if signal is None:
        row["unmatched"] = tuple(f"{t}: the panel has no bars on the signal session" for t in tickers)
        return row
    pos = int(sessions.get_loc(signal))
    row["entry"] = sessions[pos + 1] if pos + 1 < len(sessions) else pd.NaT
    day = panel.loc[panel["session"] == signal]
    _one_day(day)
    cells = _cells(day)
    selected, unmatched = [], []
    for t in tickers:
        pid, controls, widened, why = _controls(day, cells, t, run, k, tickers)
        if why:
            unmatched.append(f"{t}: {why}")
        else:
            selected.append((t, str(pid), controls))
            row["controls"][t] = tuple(controls)
            row["n_widened"] += int(widened > 0)
    row["unmatched"] = tuple(unmatched)
    by_id = day.set_index("security_id")
    row["n_ineligible"] = sum(not bool(by_id.at[pid, "eligible"]) for _, pid, _ in selected)
    for h in HORIZONS:
        row[f"matured{h}"] = pos + 1 + h < len(sessions)  # the exit session exists in the calendar
        if not row[f"matured{h}"]:
            continue
        for suffix in ("", "_2x"):
            d, picks_mean, ctrl_mean, n = _mean_diff(by_id, selected, f"net{h}{suffix}")
            row[f"d{h}{suffix}"] = d
            if h == H_PRIMARY and not suffix:
                row.update({"pick_mean": picks_mean, "control_mean": ctrl_mean, "n_used": n})
    return row


def run_differences(panel: pd.DataFrame, picks: pd.DataFrame, *, k: int = K_CONTROLS,
                    calendar: MarketCalendar | None = None) -> pd.DataFrame:
    """One row per weekly run. ``panel`` is ``add_features`` output with ``attach_returns``; ``picks`` is
    ``load_runs`` output. Columns:

    - ``run``, ``engine``, ``family``, ``known_at``, ``signal`` (session), ``entry`` (the next session, the buy);
    - ``matured<h>``: the exit session ``h`` sessions after the entry exists in the panel's calendar (False until
      then, and the run's d is left empty: an unmatured run never counts);
    - ``d<h>`` and ``d<h>_2x``, h in 20, 5, 60: mean over the run's picks of (the pick's net return minus the mean
      net return of its controls), at 10 bps and at 20 bps slippage a side. Each pick is weighed once however many
      of its controls have a result; a pick without a result of its own, or with none for any control, is left out;
    - ``n_picks``, ``n_used`` (picks measured at H = 20), ``n_ineligible`` (picks that fail the $5 / $5M floor;
      the floor binds the controls, not the picks), ``n_widened`` (picks whose cell needed neighbouring quintiles),
      ``unmatched`` (pick: reason), ``controls`` (pick -> its control ids, for audit), ``pick_mean`` and
      ``control_mean`` (H = 20, 10 bps).

    Controls are chosen from the signal session's bars alone and are the same for every horizon and slippage; only
    their later returns are read at the horizons. Each return is ``panel.forward``'s: a stock's own next row is its
    entry and its row ``h`` later its exit, so a stock with missing bars exits later, and one with no bar to exit
    on has no result there."""
    _require(panel)
    if picks.empty:
        raise ValueError("no picks: a measurement of nothing would read as NO VERDICT")
    cal = calendar or MarketCalendar()
    sessions = pd.DatetimeIndex(np.sort(panel["session"].unique()))
    rows = [_one_run(panel, sessions, cal, run, group, k) for run, group in picks.groupby("run", sort=True)]
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 4. the summary and the decision

@dataclass(frozen=True)
class Secondary:
    """A secondary analysis: never a basis for PASS alone, Holm-adjusted over the three registered."""
    name: str
    test: WeekTest
    holm_p: float
    note: str = ""


@dataclass(frozen=True)
class Summary:
    """What the matured runs say. ``primary`` and ``robust`` (2x slippage) read the runs behind the decision: the
    first ``decided_at`` runs when it fell there, else those up to the last look, else all runs so far. The
    secondaries read every run matured at their horizon, whatever the decision."""
    decision: str
    reason: str
    evidence: str
    n_runs: int  # all matured v2.3+ runs with a measurable d at H = 20 (``primary.weeks`` is the sample behind the verdict)
    n_pending: int  # v2.3+ runs whose exit session has not come yet
    n_unmeasured: int  # v2.3+ runs that matured with no pick and control result to measure: a shortfall, shown
    n_required: int
    decided_at: int | None
    primary: WeekTest
    robust: WeekTest
    monitor: dict[str, object]
    monitor_2x: dict[str, object]
    secondaries: tuple[Secondary, ...]
    v21: WeekTest  # reported separately, descriptive only (PREREG, "Engine versions")

    def verdict_line(self) -> str:
        """The verdict line of a report, with its evidence label (PROTOCOL.md section 3; VH_COMMON.md)."""
        return f"**Primary verdict: {self.decision}** ({self.reason}) (evidence: {self.evidence})"


def _test(values: Sequence[float]) -> WeekTest:
    """The 95% interval and p resampling blocks of ``BLOCK`` consecutive runs. Runs are weekly, so a 20-session hold
    spans about four of them and the runs' d overlap (VH_COMMON Changes, 2026-10-14); the prereg's whole-run
    resampling (``cluster_bootstrap_ci``) is the ``block = 1`` case and gives a narrower interval."""
    return week_bootstrap(list(values), n_boot=N_BOOT, seed=BOOT_SEED, block=BLOCK)


def monitor_state(values: Sequence[float]) -> dict[str, object]:
    """``sequential_ship_monitor`` on d in run order: baseline 0, alpha 0.05 split over the two sides, d clipped to
    [-0.30, +0.30]. ``verdict`` is BENEFIT_EVIDENCED, HARM_EVIDENCED or COLLECTING (BENEFIT first if both sides
    ever crossed). The resource's ``mean`` is rounded to one decimal (V1's basis points); it is replaced by the
    exact mean."""
    state = sequential_ship_monitor(list(values), 0.0, lo=MONITOR_LO, hi=MONITOR_HI, alpha=MONITOR_ALPHA)
    state["mean"] = statistics.fmean(values) if len(values) else None
    return state


def _passes(monitor: dict[str, object], test: WeekTest | None) -> bool:
    """PASS's condition on one series: the monitor crossed for benefit, or (at a look) mean > 0 with the lower
    bound of the interval above 0."""
    if monitor["verdict"] == "BENEFIT_EVIDENCED":
        return True
    return test is not None and test.lo is not None and test.mean > 0 and test.lo > 0


class _Decision(NamedTuple):
    decision: str
    reason: str
    decided_at: int | None  # the run a PASS or FAIL was reached at
    look: int | None  # the last look that was inconclusive


def _decide(d: Sequence[float], d2: Sequence[float]) -> _Decision:
    """Walk the matured runs in time order and stop at the first run where a registered rule fires, so a verdict
    reached stands however many runs follow.

    - Always: the monitor crossing for harm is FAIL; crossing for benefit is PASS if it also holds at 2x slippage
      (the 2x series crosses too).
    - Only at the looks (26 and 52 runs; the first N runs, never a later sample): PASS needs mean d > 0 with the
      lower bound > 0, at 10 bps and at 2x slippage; FAIL is mean d <= 0; anything else is INCONCLUSIVE and the study
      goes on. After the last look only the monitor can still decide.
    - Before 26 runs nothing else can give a verdict."""
    inconclusive: tuple[int, str] | None = None
    for t in range(1, len(d) + 1):
        m, m2 = monitor_state(d[:t]), monitor_state(d2[:t])
        if m["verdict"] == "HARM_EVIDENCED":
            return _Decision(FAIL, f"the sequential monitor crossed for harm at run {t}", t, None)
        look = t in LOOKS
        test, robust = (_test(d[:t]), _test(d2[:t])) if look else (None, None)
        if _passes(m, test) and _passes(m2, robust):
            how = ("the sequential monitor crossed for benefit" if m["verdict"] == "BENEFIT_EVIDENCED" else
                   "mean d > 0 and the lower bound of the 95% interval > 0")
            return _Decision(PASS, f"{how}, and it holds at 2x slippage; {t} runs", t, None)
        if test is None:
            continue
        if test.mean <= 0:
            return _Decision(FAIL, f"mean d <= 0 at {t} runs", t, None)
        why = ("passes at 10 bps but not at 2x slippage" if _passes(m, test) else
               "mean d > 0 but the lower bound of the 95% interval is not above 0")
        tail = (f"the study continues to {LOOKS[-1]} runs" if t < LOOKS[-1] else
                "the interval rules are spent and only the monitor can still decide")
        inconclusive = (t, f"{why}, at {t} runs; {tail}")
    if inconclusive:
        return _Decision(INCONCLUSIVE, inconclusive[1], None, inconclusive[0])
    return _Decision(NO_VERDICT, f"{len(d)} of {MIN_RUNS} matured v2.3+ runs; no verdict before {MIN_RUNS} unless "
                     "the monitor crosses", None, None)


def _evidence(decision: str, sample: pd.DataFrame) -> str:
    n = len(sample)
    if decision in (PASS, FAIL):
        return (f"PROVEN for SI2601 v2.3+ picks over {n} weekly runs ({sample['run'].min():%Y-%m-%d} to "
                f"{sample['run'].max():%Y-%m-%d}) against matched survivor stocks; INFERRED beyond them, under the "
                "caveats: current listings only, price returns only, split-adjusted prices")
    if decision == INCONCLUSIVE:
        return f"UNVERIFIED: {n} runs cannot separate SI2601's picks from matched stocks"
    return f"UNVERIFIED: {n} of {MIN_RUNS} matured v2.3+ runs, a progress read and not a result"


def _measured(runs: pd.DataFrame, family: str, h: int) -> pd.DataFrame:
    """The runs of ``family``, in time order, that matured at ``h`` with a d to show for it."""
    keep = runs[(runs["family"] == family) & runs[f"matured{h}"] & runs[f"d{h}"].notna()]
    return keep.sort_values("run")


def summarize(runs: pd.DataFrame) -> Summary:
    """Read ``run_differences`` output against the decision rules of VH05_PREREG.md.

    Primary: H = 20 on the matured v2.3+ runs (2026-09-06 onwards), mean d with a 95% interval from a bootstrap of
    moving blocks of 4 runs (``BLOCK``; see ``_test``), plus the anytime-valid monitor on the same d.
    - NO VERDICT before 26 matured runs, unless the monitor crosses (``_decide`` has the exact rules).
    - PASS also needs the 2x-slippage series to pass the same way.
    - Runs are never added after a verdict: it stands (the walk in ``_decide`` stops there).

    Secondary, descriptive and never a basis for PASS: H = 5 and H = 60 on all v2.3+ runs matured at them, with the
    bootstrap p-values Holm-adjusted over the three registered (the industry-matched one cannot be measured yet and
    enters Holm with p = 1, as its family slot). v2.1 runs are reported apart, with no verdict."""
    primary = _measured(runs, FAMILY_PRIMARY, H_PRIMARY)
    primary = primary[primary[f"d{H_PRIMARY}_2x"].notna()]
    d, d2 = primary[f"d{H_PRIMARY}"].tolist(), primary[f"d{H_PRIMARY}_2x"].tolist()
    decision, reason, decided_at, look = _decide(d, d2)
    shown = decided_at or look or len(d)  # the runs behind the decision, else the last look, else all so far
    sample = primary.iloc[:shown]
    tests = {h: _test(_measured(runs, FAMILY_PRIMARY, h)[f"d{h}"].tolist()) for h in HORIZONS[1:]}
    adjusted = holm([t.p_two_sided if t.p_two_sided is not None else 1.0 for t in tests.values()] + [1.0])
    secondaries = tuple(Secondary(f"H={h}", t, p) for (h, t), p in zip(tests.items(), adjusted)) + (
        Secondary(INDUSTRY, WeekTest(0, float("nan"), None, None, None), adjusted[-1], "not run: no industry data yet"),)
    v21 = _test(_measured(runs, FAMILY_OLD, H_PRIMARY)[f"d{H_PRIMARY}"].tolist())
    ours = runs[runs["family"] == FAMILY_PRIMARY]
    n_pending = int((~ours[f"matured{H_PRIMARY}"]).sum())
    return Summary(decision=decision, reason=reason, evidence=_evidence(decision, sample), n_runs=len(d),
                   n_pending=n_pending, n_unmeasured=len(ours) - n_pending - len(d), n_required=MIN_RUNS, decided_at=decided_at,
                   primary=_test(d[:shown]), robust=_test(d2[:shown]), monitor=monitor_state(d[:shown]),
                   monitor_2x=monitor_state(d2[:shown]), secondaries=secondaries, v21=v21)


def measure(bars: pd.DataFrame, runs_csv: Path | str, *, k: int = K_CONTROLS,
            calendar: MarketCalendar | None = None) -> tuple[pd.DataFrame, Summary]:
    """The whole measurement. ``bars`` is ``panel.load_panel`` output (loaded from about 100 sessions before the
    first run to the latest bar; ``ret60`` needs 61 bars and the exits need the bars after the runs);
    ``runs_csv`` is ``docs/studies/VH05_RUNS.csv``. Returns ``run_differences`` and its ``Summary``."""
    features = attach_returns(add_features(split_series(bars)))
    runs = run_differences(features, load_runs(runs_csv), k=k, calendar=calendar)
    return runs, summarize(runs)
