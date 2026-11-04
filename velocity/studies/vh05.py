"""VH-05, the measurement: does SI2601 pick better stocks? (S08-P06; docs/studies/VH05_PREREG.md, VH_COMMON.md Changes).

Pure functions over a features panel (``panel.add_features`` output with the returns of ``attach_returns``, built
from ``panel.forward``) and the picks in ``docs/studies/VH05_RUNS.csv``. Nothing here reads a database, the network
or a clock; the price store lives on the operator's Mac, so a caller loads the panel there.

The chain, one step per function:

1. ``load_runs``: the picks, each with the instant its run became known, stated with its UTC offset in the CSV
   (23:59 Vancouver on the run date unless a real arrival time is known).
2. ``signal_session``: the first close at or after that instant (``history.first_decision``, PROTOCOL section 2):
   the close the engine could first act on. The trade buys at the next session's open and sells ``H`` sessions
   later (``panel.forward``), so it never buys before the run existed.
3. ``matched_controls``: for each pick, 5 stocks drawn with a fixed seed from the eligible stocks of the pick's cell,
   from bars known at the signal close.
4. ``run_differences``: per weekly run, d = mean net return of the picks minus that of their controls, at H = 20
   (primary) and H = 5 and 60 (secondary); ``d_2x`` charges the picks 20 bps a side and the controls 10 bps.
5. ``summarize``: the EWC intervals, the anytime-valid monitors, the decision rule (looks at 26 and 52 runs with the
   level split between them; the study ends at 52) and the Holm adjustment.

The design is VH05_PREREG.md with its dated Changes (2026-11-04, two entries). Caveats every result carries
(VH_COMMON.md): current listings only (survivorship; picks and controls alike), price returns only (no dividends),
prices split-adjusted as of the pull (ADR-001), and IBKR's volume behind the $5M floor.

A verdict, once reached, is frozen: the runner (a later step) writes a dated report with the panel's vintage and the
git commit and refuses to recompute a decided study (PROTOCOL section 3); this module only computes.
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

import numpy as np
import pandas as pd
from velocity_resources.stats.study_stats import betting_eprocess, holm, sequential_ship_monitor

from velocity.data.bars import as_utc
from velocity.data.calendar import MarketCalendar
from velocity.research.history import first_decision
from velocity.studies.panel import add_features, forward, split_series
from velocity.studies.stats import HarTest, ewc_test

H_PRIMARY = 20
HORIZONS = (H_PRIMARY, 5, 60)  # the primary first, then the two secondaries that can be measured (PREREG)
SLIPPAGE_BPS = 10.0  # a side; the registered cost
SLIPPAGE_2X_BPS = 20.0  # the 2x check: the picks pay this, their controls SLIPPAGE_BPS (Changes, 2026-11-04 #2)
K_CONTROLS = 5
DV_BINS, MOM_BINS, VOL_BINS = 10, 5, 3  # dollar-volume decile x 60-session return quintile x volatility tercile
V23_START = dt.date(2026, 9, 6)  # SI2601 v2.3 and later: the primary analysis (PREREG, "Engine versions")
FAMILY_PRIMARY, FAMILY_OLD = "v2.3+", "v2.1"
MIN_RUNS = 26  # no verdict before this many matured v2.3+ runs, unless the monitor crosses
LOOKS = (26, 52)  # the runs at which the interval rules are read; the study ends at the last
LOOK_ALPHA = {26: 0.002, 52: 0.020}  # one-sided level of each look (O'Brien-Fleming shape; Changes 2026-11-04 #2)
H60_OVERLAP = 12  # weekly runs a 60-session hold spans: too few independent holds for a p-value (review F4)
MONITOR_LO, MONITOR_HI, MONITOR_ALPHA = -0.30, 0.30, 0.05  # d clipped to [-0.30, +0.30]; baseline 0 (PREREG)
PASS, FAIL, INCONCLUSIVE, NO_VERDICT = "PASS", "FAIL", "INCONCLUSIVE", "NO VERDICT"
INDUSTRY = "industry-matched (once industry data is loaded)"  # PREREG secondary 3: not measurable yet
CAVEATS = ("current listings only (survivorship, picks and controls alike), price returns only (no dividends), "
           "split-adjusted prices, and the $5M floor reads IBKR's volume, not the consolidated tape (on a 48-stock "
           "sample of 2026-09-14 to 2026-10-12 the tape was 1.04 to 2.69 times it; other periods unverified)")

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
    """The run's known time in UTC, from the CSV's own timestamp with its UTC offset (PREREG: 23:59 Vancouver on the
    run date, the conservative choice, unless the real arrival time is known). A blank or naive time is refused:
    filling it from the machine's tz database would make the known time depend on the machine (review F8)."""
    text = text.strip()
    if not text:
        raise ValueError(f"run {run}: known_at_local is blank; state it with its UTC offset (23:59 Vancouver is "
                         f"{run.isoformat()}T23:59-07:00 in summer, -08:00 in winter)")
    return as_utc(dt.datetime.fromisoformat(text), "known_at_local")  # a naive time is refused (ADR-008)


def load_runs(path: Path | str) -> pd.DataFrame:
    """The picks of ``VH05_RUNS.csv`` (columns run, engine, known_at_local, ticker), one row per pick: ``run`` (a
    date), ``engine``, ``family`` (``v2.3+`` or ``v2.1``), ``known_at`` (UTC) and ``ticker``. Refuses a blank or naive
    time, a ticker twice in one run, and a run with two engines or two known times: each would silently move the
    sample."""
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


def calendar_signal(known_at: dt.datetime, calendar: MarketCalendar | None = None) -> pd.Timestamp:
    """The exchange session whose close a run known at ``known_at`` (an aware time) first feeds: the first close at
    or after ``known_at`` (``history.first_decision``; PROTOCOL section 2), never the close before it. The engine
    decides at closes, so this is the first decision that could use the run; the trade buys at the next open.

    A run known at 23:59 PT on Sunday feeds Monday's close and buys on Tuesday; one known at 12:59 PT during a
    session feeds that day's close (13:00 PT, or earlier on an early close) and buys the next morning."""
    return pd.Timestamp(first_decision(as_utc(known_at, "known_at"), calendar or MarketCalendar()))


def signal_session(known_at: dt.datetime, sessions: pd.DatetimeIndex,
                   calendar: MarketCalendar | None = None) -> pd.Timestamp | None:
    """``calendar_signal`` if ``sessions`` has it, else ``None``: a stale panel, or a hole in the data, never moves
    the signal to another close, which would shift the entry and every exit."""
    signal = calendar_signal(known_at, calendar)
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


class _Diff(NamedTuple):
    d: float
    pick_mean: float
    control_mean: float
    n: int
    no_result: tuple[str, ...]  # "ticker: why" for each pick left out


def _mean_diff(by_id: pd.DataFrame, selected: list[tuple[str, str, list[str]]], col: str,
               control_col: str | None = None) -> _Diff:
    """d of ``col``: the mean over picks of (the pick's net minus the mean net of its controls that have one, read
    from ``control_col``, by default ``col``). Each pick weighs the same however many of its controls have a result
    (one of five is enough). A pick whose own net is missing, or none of whose controls has one, is left out and
    listed."""
    net, theirs_net = by_id[col], by_id[control_col or col]
    diffs, picks, ctrls, missing = [], [], [], []
    for ticker, pid, controls in selected:
        own, theirs = net.get(pid, np.nan), theirs_net.reindex(controls).dropna()
        if not np.isfinite(own):
            missing.append(f"{ticker}: no return of its own")
        elif not len(theirs):
            missing.append(f"{ticker}: no control with a return")
        else:
            picks.append(float(own))
            ctrls.append(float(theirs.mean()))
            diffs.append(picks[-1] - ctrls[-1])
    if not picks:
        return _Diff(np.nan, np.nan, np.nan, 0, tuple(missing))
    return _Diff(statistics.fmean(diffs), statistics.fmean(picks), statistics.fmean(ctrls), len(picks), tuple(missing))


def _one_run(panel: pd.DataFrame, sessions: pd.DatetimeIndex, cal: MarketCalendar, run: pd.Timestamp,
             group: pd.DataFrame, k: int) -> dict:
    tickers = group["ticker"].tolist()
    known_at = group["known_at"].iloc[0]
    signal = calendar_signal(known_at.to_pydatetime(), cal)
    row: dict = {"run": run, "engine": group["engine"].iloc[0], "family": group["family"].iloc[0], "known_at": known_at,
                 "signal": signal, "entry": pd.NaT, f"exit{H_PRIMARY}": pd.NaT, "pending": False,
                 "n_picks": len(tickers), "n_used": 0, "n_ineligible": 0, "n_widened": 0, "unmatched": (),
                 "no_result": (), "controls": {}, "pick_mean": np.nan, "control_mean": np.nan}
    for h in HORIZONS:
        row.update({f"matured{h}": False, f"d{h}": np.nan, f"d{h}_2x": np.nan})
    if signal not in sessions:
        # beyond the panel's last session: not yet (pending); inside it or before it: a hole, never measured
        row["pending"] = bool(signal > sessions[-1])
        why = "the panel does not reach the signal session yet" if row["pending"] else \
            "the panel has no bars on the signal session"
        row["unmatched"] = tuple(f"{t}: {why}" for t in tickers)
        return row
    pos = int(sessions.get_loc(signal))
    row["entry"] = sessions[pos + 1] if pos + 1 < len(sessions) else pd.NaT
    if pd.notna(row["entry"]) and not cal.open_utc(row["entry"].date()) > known_at:
        raise ValueError(f"run {run:%Y-%m-%d}: the entry open {row['entry']:%Y-%m-%d} is not after the run's known "
                         f"time {known_at}: it would buy before the run existed")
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
        row[f"matured{h}"] = pos + 1 + h < len(sessions)  # the exit session exists in the panel
        if not row[f"matured{h}"]:
            continue
        base = _mean_diff(by_id, selected, f"net{h}")
        row[f"d{h}"] = base.d
        # 2x: the picks at 20 bps a side against their controls at 10 bps (both arms at 20 bps would cancel in d)
        row[f"d{h}_2x"] = _mean_diff(by_id, selected, f"net{h}_2x", f"net{h}").d
        if h == H_PRIMARY:
            row.update({"pick_mean": base.pick_mean, "control_mean": base.control_mean, "n_used": base.n,
                        "no_result": base.no_result, f"exit{h}": sessions[pos + 1 + h]})
    row["pending"] = not row[f"matured{H_PRIMARY}"]  # the exit session lies beyond the panel's last session
    return row


def run_differences(panel: pd.DataFrame, picks: pd.DataFrame, *, k: int = K_CONTROLS,
                    calendar: MarketCalendar | None = None) -> pd.DataFrame:
    """One row per weekly run. ``panel`` is ``add_features`` output with ``attach_returns``; ``picks`` is
    ``load_runs`` output. Columns:

    - ``run``, ``engine``, ``family``, ``known_at``, ``signal`` (the calendar session ``calendar_signal`` gives, in
      the panel or not), ``entry`` (the next panel session, the buy; its open is always after ``known_at``) and
      ``exit20`` (the panel session of the H = 20 sale, once matured);
    - ``matured<h>``: the exit session ``h`` sessions after the entry exists in the panel (False until then, and the
      run's d is left empty: an unmatured run never counts);
    - ``pending``: the signal or the H = 20 exit session lies beyond the panel's last session, so a later panel can
      still measure it. A signal session missing inside the panel (a hole), or before it, is not pending: such a run
      is unmeasured for good;
    - ``d<h>``, h in 20, 5, 60: mean over the run's picks of (the pick's net return minus the mean net return of its
      controls) at 10 bps a side. Each pick is weighed once however many of its controls have a result;
    - ``d<h>_2x``: the same with the picks at 20 bps a side and their controls at 10 bps: the edge must also pay
      one more round of slippage on the trades Velocity would place;
    - ``n_picks``, ``n_used`` (picks measured at H = 20), ``n_ineligible`` (picks that fail the $5 / $5M floor;
      the floor binds the controls, not the picks), ``n_widened`` (picks whose cell needed neighbouring quintiles),
      ``unmatched`` (pick: why it has no controls), ``no_result`` (pick: why it has controls but no d at H = 20),
      ``controls`` (pick -> its control ids, for audit), ``pick_mean`` and ``control_mean`` (H = 20, 10 bps). Once
      matured, ``n_picks == n_used + len(unmatched) + len(no_result)``.

    Controls are chosen from the signal session's bars alone and are the same for every horizon and slippage; only
    their later returns are read at the horizons. Each return is ``panel.forward``'s: a stock's own next row is its
    entry and its row ``h`` later its exit, so a stock with a missing bar enters later as well as exits later, and
    one with no bar to exit on has no result there."""
    _require(panel)
    if picks.empty:
        raise ValueError("no picks: a measurement of nothing would read as NO VERDICT")
    cal = calendar or MarketCalendar()
    sessions = pd.DatetimeIndex(np.sort(panel["session"].unique()))
    if sessions.empty:
        raise ValueError("the panel has no sessions")
    rows =[_one_run(panel, sessions, cal, run, group, k) for run, group in picks.groupby("run", sort=True)]
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 4. the summary and the decision

@dataclass(frozen=True)
class Secondary:
    """A secondary analysis: never a basis for PASS alone, Holm-adjusted over the three registered."""
    name: str
    test: HarTest
    holm_p: float
    note: str = ""


@dataclass(frozen=True)
class Summary:
    """What the matured runs say, within the study's window (the first ``LOOKS[-1]`` matured v2.3+ runs).

    ``primary`` and ``robust`` (the 2x series) read the runs behind the decision: the first ``decided_at`` runs when
    it fell there, else those of the last look reached, else all runs so far. ``monitor`` (the harm side, every run)
    and ``monitor_benefit`` / ``monitor_benefit_2x`` (the benefit side, non-overlapping holds only) show the state
    that decided, or, while collecting, the state that can still decide. The secondaries read every run matured at
    their horizon within the window, whatever the decision."""
    decision: str
    reason: str
    evidence: str
    n_runs: int  # all matured v2.3+ runs with a measurable d at H = 20 (``primary.weeks`` is the sample behind the verdict)
    n_pending: int  # v2.3+ runs whose signal or exit session lies beyond the panel's last session
    n_unmeasured: int  # v2.3+ runs that can never be measured (a hole at the signal, or no pick with a result): shown
    n_required: int
    decided_at: int | None
    primary: HarTest
    robust: HarTest
    monitor: dict[str, object]
    monitor_benefit: dict[str, object]
    monitor_benefit_2x: dict[str, object]
    secondaries: tuple[Secondary, ...]
    v21: HarTest  # reported separately, descriptive only (PREREG, "Engine versions")

    def verdict_line(self) -> str:
        """The verdict line of a report, with its evidence label (PROTOCOL.md section 3; VH_COMMON.md)."""
        return f"**Primary verdict: {self.decision}** ({self.reason}) (evidence: {self.evidence})"


def _test(values: Sequence[float]) -> HarTest:
    """The mean with its EWC interval and p (``stats.ewc_test``, B = round(0.4 n^(2/3)): 4 at 26 runs, 6 at 52).
    Weekly runs with 20-session holds overlap about four deep; the moving-block bootstrap of 26 runs this replaced
    passed 10% of null paths at a nominal 2.5% (Juno's S08-P06 review, F2)."""
    return ewc_test(list(values))


def monitor_state(values: Sequence[float]) -> dict[str, object]:
    """``sequential_ship_monitor`` on ``values`` in run order: baseline 0, alpha 0.05 split over the two sides, d
    clipped to [-0.30, +0.30]. ``benefit`` and ``harm`` say whether each side's e-process has ever reached its bound,
    each on its own (the resource's ``verdict`` shows BENEFIT once that crossed, which would hide a later harm
    crossing). The resource's ``mean`` is rounded to one decimal (V1's basis points); it is replaced by the exact
    mean."""
    xs = [float(v) for v in values]
    state = sequential_ship_monitor(xs, 0.0, lo=MONITOR_LO, hi=MONITOR_HI, alpha=MONITOR_ALPHA)
    side = MONITOR_ALPHA / 2.0
    for key, alternative in (("benefit", "greater"), ("harm", "less")):
        e = betting_eprocess(xs, 0.0, lo=MONITOR_LO, hi=MONITOR_HI, alternative=alternative, alpha=side)
        state[key] = e["max_wealth"] >= state["threshold"]
    state["mean"] = statistics.fmean(xs) if xs else None
    return state


def non_overlapping(entries: Sequence[pd.Timestamp], exits: Sequence[pd.Timestamp]) -> list[bool]:
    """Which runs, in time order, the benefit monitor reads: the first, then each whose entry is on or after the exit
    of the last one read, so no two holds it reads overlap (about every fourth weekly run; the fifth when a holiday
    stretches a hold). The monitor's anytime-valid bound assumes independent values; on overlapping d its false
    benefit crossings rose to 2-5% in simulation (Changes, 2026-11-04 #2)."""
    keep, last_exit = [], None
    for entry, exit_ in zip(entries, exits):
        ok = last_exit is None or (pd.notna(entry) and entry >= last_exit)
        keep.append(bool(ok))
        if ok:
            last_exit = exit_
    return keep


def _passes_look(test: HarTest, level: float) -> bool:
    """A look's PASS condition on one series: the one-sided p of "mean d <= 0" below the look's level, that is the
    lower bound of the one-sided (1 - level) interval above 0."""
    return test.p_greater is not None and test.mean > 0 and test.p_greater < level


class _Decision(NamedTuple):
    decision: str
    reason: str
    decided_at: int | None  # the run a PASS or FAIL was reached at
    look: int | None  # the last look that was inconclusive


def _first_crossing(values: Sequence[float], alternative: str) -> int | None:
    """The first run (1-based) at which the monitor's ``alternative`` side ("greater": benefit, "less": harm) reaches
    its bound, or None. The e-process's bets use only earlier values, so a prefix's peak wealth never falls as runs
    are added: a bisection over prefix lengths finds the first crossing."""
    threshold = 1.0 / (MONITOR_ALPHA / 2.0)  # as sequential_ship_monitor: alpha split over the two sides

    def crossed(t: int) -> bool:
        e = betting_eprocess(list(values[:t]), 0.0, lo=MONITOR_LO, hi=MONITOR_HI, alternative=alternative,
                             alpha=MONITOR_ALPHA / 2.0)
        return e["max_wealth"] >= threshold

    if not len(values) or not crossed(len(values)):
        return None
    lo, hi = 0, len(values)  # not crossed at lo (no data), crossed at hi
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if crossed(mid) else (mid, hi)
    return hi


def _decide(d: Sequence[float], d2: Sequence[float], keep: Sequence[bool]) -> _Decision:
    """Walk the first ``LOOKS[-1]`` matured runs in time order and stop at the first run where a registered rule
    fires, so a verdict reached stands however many runs follow. ``keep`` marks the non-overlapping runs.

    - Every run: the harm monitor on all runs crossing is FAIL; the benefit monitor on the kept runs crossing is
      PASS when the 2x series' benefit monitor (same runs) has crossed too. Harm is read first.
    - At 26 and 52 runs (the first 26 or 52, never a later sample), after the monitors: PASS when the one-sided EWC
      p of d and of d_2x are both below the look's level (0.002 at 26, 0.020 at 52); FAIL when mean d <= 0; else
      INCONCLUSIVE. After 26 the study goes on; at 52 it ends, and INCONCLUSIVE is final.
    - Before 26 runs nothing else can give a verdict."""
    window = min(len(d), LOOKS[-1])
    d, d2, keep = list(d[:window]), list(d2[:window]), list(keep[:window])
    harm_at = _first_crossing(d, "less")
    kept = [i for i in range(window) if keep[i]]
    up, up2 = _first_crossing([d[i] for i in kept], "greater"), _first_crossing([d2[i] for i in kept], "greater")
    benefit_at = kept[max(up, up2) - 1] + 1 if up and up2 else None
    inconclusive: tuple[int, str] | None = None
    for t in range(1, window + 1):
        if harm_at == t:
            return _Decision(FAIL, f"the sequential monitor crossed for harm at run {t}", t, None)
        if benefit_at == t:
            return _Decision(PASS, f"the sequential monitor crossed for benefit on {max(up, up2)} non-overlapping "
                             f"runs, and at 2x slippage; {t} runs", t, None)
        if t not in LOOKS:
            continue
        level = LOOK_ALPHA[t]
        test, robust = _test(d[:t]), _test(d2[:t])
        if _passes_look(test, level) and _passes_look(robust, level):
            return _Decision(PASS, f"one-sided p of mean d > 0 is {test.p_greater:.4f} (2x: {robust.p_greater:.4f}), "
                             f"below the {level} level of the {t}-run look", t, None)
        if test.mean <= 0:
            return _Decision(FAIL, f"mean d <= 0 at {t} runs", t, None)
        why = (f"passes at 10 bps but not at 2x slippage (one-sided p {robust.p_greater:.4f})"
               if _passes_look(test, level) else
               f"mean d > 0 but its one-sided p {test.p_greater:.4f} is not below the look's {level}")
        tail = (f"the study continues to {LOOKS[-1]} runs" if t < LOOKS[-1] else
                f"the study ends at {LOOKS[-1]} runs; INCONCLUSIVE is final")
        inconclusive = (t, f"{why}, at {t} runs; {tail}")
    if inconclusive:
        return _Decision(INCONCLUSIVE, inconclusive[1], None, inconclusive[0])
    return _Decision(NO_VERDICT, f"{len(d)} of {MIN_RUNS} matured v2.3+ runs; no verdict before {MIN_RUNS} unless "
                     "the monitor crosses", None, None)


def _evidence(decision: str, sample: pd.DataFrame) -> str:
    n = len(sample)
    if decision == FAIL:
        return (f"PROVEN for SI2601 v2.3+ picks over {n} weekly runs ({sample['run'].min():%Y-%m-%d} to "
                f"{sample['run'].max():%Y-%m-%d}) against matched survivor stocks: no better than matched stocks by "
                f"the kill bar; the rule can also kill a real small edge (23-37% at +0.01 per hold, VH05_PREREG "
                f"Changes, 2026-11-04 #2); INFERRED beyond them; caveats: {CAVEATS}")
    if decision == PASS:
        return (f"PROVEN for SI2601 v2.3+ picks over {n} weekly runs ({sample['run'].min():%Y-%m-%d} to "
                f"{sample['run'].max():%Y-%m-%d}) against matched survivor stocks, under a rule whose simulated "
                f"false-PASS rate is about 2.5% (VH05_PREREG Changes, 2026-11-04 #2); INFERRED beyond them; "
                f"caveats: {CAVEATS}")
    if decision == INCONCLUSIVE:
        return f"UNVERIFIED: {n} runs cannot separate SI2601's picks from matched stocks; caveats: {CAVEATS}"
    return f"UNVERIFIED: {n} of {MIN_RUNS} matured v2.3+ runs, a progress read and not a result; caveats: {CAVEATS}"


def _measured(runs: pd.DataFrame, family: str, h: int) -> pd.DataFrame:
    """The runs of ``family``, in time order, that matured at ``h`` with a d to show for it."""
    keep = runs[(runs["family"] == family) & runs[f"matured{h}"] & runs[f"d{h}"].notna()]
    return keep.sort_values("run")


def _describe(values: Sequence[float]) -> HarTest:
    """The mean and the count only: no interval and no p."""
    xs = [float(v) for v in values]
    return HarTest(len(xs), statistics.fmean(xs) if xs else float("nan"), None, None, None)


def summarize(runs: pd.DataFrame) -> Summary:
    """Read ``run_differences`` output against the decision rules of VH05_PREREG.md and its Changes.

    Primary: H = 20 on the matured v2.3+ runs (2026-09-06 onwards), in run order, the first 52 only (the study ends
    there). ``_decide`` has the exact rules: the harm monitor on every run, the benefit monitor on the non-overlapping
    runs, and the EWC looks at 26 and 52 runs. Runs are never added after a verdict: it stands.

    Secondary, descriptive and never a basis for PASS: H = 5 with its EWC p, Holm-adjusted over the three registered;
    H = 60 with its mean only, because a 60-session hold spans about 12 weekly runs, so 52 runs hold about 4
    independent ones, too few for a p-value (it enters Holm as p = 1); the industry-matched one cannot be measured
    yet and enters Holm with p = 1, as its family slot. v2.1 runs are reported apart, with no verdict."""
    window = LOOKS[-1]
    primary = _measured(runs, FAMILY_PRIMARY, H_PRIMARY)
    primary = primary[primary[f"d{H_PRIMARY}_2x"].notna()]
    d, d2 = primary[f"d{H_PRIMARY}"].tolist(), primary[f"d{H_PRIMARY}_2x"].tolist()
    keep = non_overlapping(primary["entry"].tolist(), primary[f"exit{H_PRIMARY}"].tolist())
    decision, reason, decided_at, look = _decide(d, d2, keep)
    shown = decided_at or look or min(len(d), window)  # the runs behind the decision, else the last look, else so far
    live = decided_at or min(len(d), window)  # the monitors: the state that decided, or that can still decide
    kept = [i for i in range(live) if keep[i]]
    sample = primary.iloc[:shown]
    h5 = _test(_measured(runs, FAMILY_PRIMARY, 5)["d5"].tolist()[:window])
    h60 = _describe(_measured(runs, FAMILY_PRIMARY, 60)["d60"].tolist()[:window])
    adjusted = holm([h5.p_two_sided if h5.p_two_sided is not None else 1.0, 1.0, 1.0])
    secondaries = (
        Secondary("H=5", h5, adjusted[0]),
        Secondary("H=60", h60, adjusted[1], f"mean only, no p: a 60-session hold spans about {H60_OVERLAP} weekly runs, "
                  f"so {h60.weeks} runs hold about {h60.weeks // H60_OVERLAP} independent ones"),
        Secondary(INDUSTRY, HarTest(0, float("nan"), None, None, None), adjusted[2], "not run: no industry data yet"))
    v21 = _test(_measured(runs, FAMILY_OLD, H_PRIMARY)[f"d{H_PRIMARY}"].tolist())
    ours = runs[runs["family"] == FAMILY_PRIMARY]
    n_pending = int(ours["pending"].sum())
    return Summary(decision=decision, reason=reason, evidence=_evidence(decision, sample), n_runs=len(d),
                   n_pending=n_pending, n_unmeasured=len(ours) - n_pending - len(d), n_required=MIN_RUNS,
                   decided_at=decided_at, primary=_test(d[:shown]), robust=_test(d2[:shown]),
                   monitor=monitor_state(d[:live]), monitor_benefit=monitor_state([d[i] for i in kept]),
                   monitor_benefit_2x=monitor_state([d2[i] for i in kept]), secondaries=secondaries, v21=v21)


def measure(bars: pd.DataFrame, runs_csv: Path | str, *, k: int = K_CONTROLS,
            calendar: MarketCalendar | None = None) -> tuple[pd.DataFrame, Summary]:
    """The whole measurement. ``bars`` is ``panel.load_panel`` output (loaded from about 100 sessions before the
    first run to the latest bar; ``ret60`` needs 61 bars and the exits need the bars after the runs);
    ``runs_csv`` is ``docs/studies/VH05_RUNS.csv``. Returns ``run_differences`` and its ``Summary``."""
    features = attach_returns(add_features(split_series(bars)))
    runs = run_differences(features, load_runs(runs_csv), k=k, calendar=calendar)
    return runs, summarize(runs)
