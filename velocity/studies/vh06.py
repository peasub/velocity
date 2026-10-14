"""VH-06: does an earnings blackout cut the trades hit by an earnings gap, and at what cost (S08-P09;
docs/studies/VH06_PREREG.md, on VH_COMMON.md's signals, costs and periods).

Per signal (every eligible stock at a week's last close, bought at the next open, sold 20 sessions later at the open):
- the release expected at the signal close, from the SEC 8-K item 2.02 times public then: the pinned estimator,
  ``next_release`` with no calendar rows;
- the actual reaction session of every release: ``reaction_session`` of its corrected time;
- each arm's exit, net return and hits.

The trade bears the opening gaps of the 20 sessions after its entry session, the last one at its exit (it sells at that
open). Those 20 sessions are its hold here (VH06_PREREG.md, Changes, 2026-10-14).
"""

from __future__ import annotations

import bisect
import datetime as dt
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from velocity.data.calendar import MarketCalendar
from velocity.data.earnings import NextRelease, blackout, next_release, reaction_session
from velocity.studies.panel import costs_round_trip
from velocity.studies.paths import hold

HOLD = 20
WINDOW = HOLD + 1  # ADR-019 counts from the decision close: the entry session, then the 20 sessions of the hold
INTERIM_WINDOW = 10  # ADR-019's interim knob (EARNINGS_BLACKOUT_SESSIONS): VH-06's first secondary
HIT = -0.10
HIT_5 = -0.05
SEED = 20261013
FAR = dt.datetime(2100, 1, 1, tzinfo=dt.timezone.utc)


class FastSessions:
    """XNYS sessions held in memory: MarketCalendar's answers without a library call per question (the estimator asks
    several per signal, for hundreds of thousands of signals)."""

    def __init__(self, start: dt.date, end: dt.date, calendar: MarketCalendar | None = None) -> None:
        cal = calendar or MarketCalendar()
        self.days = cal.sessions(start, end)
        self._open = {d: cal.open_utc(d) for d in self.days}
        self._close = {d: cal.close_utc(d) for d in self.days}
        self._start, self._end = start, end

    def sessions(self, start: dt.date, end: dt.date) -> list[dt.date]:
        if start < self._start or end > self._end:
            raise ValueError(f"{start} to {end} is outside the sessions held ({self._start} to {self._end})")
        return self.days[bisect.bisect_left(self.days, start):bisect.bisect_right(self.days, end)]

    def open_utc(self, session: dt.date) -> dt.datetime:
        return self._open[session]

    def close_utc(self, session: dt.date) -> dt.datetime:
        return self._close[session]

    def index(self, day: dt.date) -> int:
        """Position of the first session on or after ``day``."""
        return bisect.bisect_left(self.days, day)


def cik_map(lines: Iterable[str]) -> dict[str, int]:
    """security_id -> SEC CIK, from the broad SEC load's table rows (``| NASDAQ:AACG | 1420529 Name | ...``): the
    mapping that load used (SEC's ticker list then). A later row for the same stock wins."""
    out: dict[str, int] = {}
    for line in lines:
        m = re.match(r"^\| (\S+:\S+) \| (\d+) ", line)
        if m:
            out[m.group(1)] = int(m.group(2))
    return out


@dataclass(frozen=True)
class Releases:
    """One company's 8-K item 2.02 releases, in stored order: when each became public (``known``, stored
    ``known_at``), when it really happened (``true``, the corrected time) and its reaction session."""

    known: list[dt.datetime]
    true: list[dt.datetime]
    reactions: list[dt.date]

    @classmethod
    def build(cls, known: list[dt.datetime], true: list[dt.datetime], cal: FastSessions) -> Releases:
        return cls(known, true, [reaction_session(t, cal) for t in true])

    def public(self, as_of: dt.datetime) -> list[dt.datetime]:
        """Corrected times of the releases public at ``as_of``: ``release_times(cik, kind, as_of)``."""
        return self.true[:bisect.bisect_right(self.known, as_of)]

    def next_reaction(self, as_of: dt.datetime) -> dt.date | None:
        """Reaction session of the first release made public after ``as_of``: what the estimate was for."""
        k = bisect.bisect_right(self.known, as_of)
        return self.reactions[k] if k < len(self.reactions) else None


def _first_hit(gaps: np.ndarray, at: np.ndarray, lo: int, hi: int, threshold: float) -> bool:
    """A gap at or below ``threshold`` at any bar of ``at`` from ``lo`` to ``hi`` (bar indexes, inclusive)."""
    sel = at[(at >= lo) & (at <= hi)]
    return bool(len(sel) and (gaps[sel] <= threshold).any())


def stock_signals(g: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, ends: set, rel: Releases | None,
                  cal: FastSessions) -> tuple[list[dict], list[np.ndarray], list[np.ndarray]]:
    """Every VH_COMMON signal of one stock series with VH-06's columns and, per signal, the opens and session dates of
    its entry session and the 20 after it (the placebo C′ draws its exit from them)."""
    g = g.reset_index(drop=True)
    o, c, atr = (g[k].to_numpy(float) for k in ("open", "close", "atr14"))
    days = [ts.date() for ts in g["session"]]
    day64 = g["session"].to_numpy(dtype="datetime64[D]")
    gaps = np.full(len(g), np.nan)
    gaps[1:] = o[1:] / c[:-1] - 1
    react = (np.unique(np.searchsorted(day64, np.array(rel.reactions, dtype="datetime64[D]")))
             if rel is not None and rel.reactions else np.array([], dtype=int))
    ticker = str(g["security_id"].iat[0]).split(":")[-1]
    rows, opens, dates = [], [], []
    for i in np.flatnonzero(g["eligible"].to_numpy() & (np.arange(len(g)) >= 251)):
        day = g["session"].iat[i]
        if day < start or day > end or day not in ends or hold(o, i, HOLD) is None or not np.isfinite(atr[i]):
            continue
        e, x = i + 1, i + 1 + HOLD
        as_of = cal.close_utc(days[i])
        nr: NextRelease | None = None
        if rel is not None:
            public = rel.public(as_of)
            nr = next_release(ticker, public, [], as_of, cal) if public else None
        c_exit, expected_in = x, False
        if nr is not None:
            if nr.source == "OVERDUE":  # expected already and not come: it may react at any open, so no safe hold
                c_exit, expected_in = e, True
            else:
                jr = bisect.bisect_left(days, nr.reaction)
                if e + 1 <= jr <= x:
                    c_exit, expected_in = jr - 1, True
        actual_in = bool(((react >= e + 1) & (react <= x)).any())
        nxt = rel.next_reaction(as_of) if rel is not None else None
        err = (cal.index(nxt) - cal.index(nr.reaction)) if (nr is not None and nxt is not None) else np.nan
        rows.append({
            "security_id": g["security_id"].iat[0], "session": day, "up": bool(c[i] > g["sma200"].iat[i]),
            "entry_open": o[e], "exit_open": o[x], "exit_session": g["session"].iat[x],
            "c_exit_open": o[c_exit], "c_exit_session": g["session"].iat[c_exit], "c_off": c_exit - e,
            "unknown": nr is None, "source": nr.source if nr is not None else "",
            "b": nr is not None and blackout(nr, days[i], cal, WINDOW).state == "BLOCKED",
            "b10": nr is not None and blackout(nr, days[i], cal, INTERIM_WINDOW).state == "BLOCKED",
            "actual_in": actual_in, "expected_in": expected_in, "err": err,
            "hit": _first_hit(gaps, react, e + 1, x, HIT), "hit5": _first_hit(gaps, react, e + 1, x, HIT_5),
            "any": bool((gaps[e + 1:x + 1] <= HIT).any()),
            "c_hit": _first_hit(gaps, react, e + 1, c_exit, HIT), "c_hit5": _first_hit(gaps, react, e + 1, c_exit, HIT_5),
            "c_any": bool((gaps[e + 1:c_exit + 1] <= HIT).any())})
        opens.append(o[e:x + 1].copy())
        dates.append(day64[e:x + 1].copy())
    return rows, opens, dates


def add_returns(sig: pd.DataFrame) -> pd.DataFrame:
    """Net returns at 10 and 20 bps: A (the control, every signal) and C (sold before the expected reaction; a signal
    C sells at its entry open is never bought and earns 0)."""
    for bps, suffix in ((10.0, ""), (20.0, "_2x")):
        _, net = costs_round_trip(sig["entry_open"].to_numpy(float), sig["exit_open"].to_numpy(float),
                                  sig["exit_session"], slippage_bps=bps)
        sig[f"net{suffix}"] = net
        _, c_net = costs_round_trip(sig["entry_open"].to_numpy(float), sig["c_exit_open"].to_numpy(float),
                                    sig["c_exit_session"], slippage_bps=bps)
        sig[f"c_net{suffix}"] = np.where(sig["c_off"].to_numpy() == 0, 0.0, c_net)
    iso = sig["session"].dt.isocalendar()
    sig["week"] = iso["year"].astype(str) + "-W" + iso["week"].astype(str).str.zfill(2)
    return sig


def placebo(sig: pd.DataFrame, opens: np.ndarray, dates: np.ndarray, seed: int = SEED) -> pd.DataFrame:
    """C′: among signals with no actual or expected release in the hold, sell at the open of session k after the
    entry, k drawn (fixed seed) from C's early exits (k = 0: never bought, earns 0). Returns the pool with ``k`` and
    C′'s net at 10 and 20 bps. ``opens`` and ``dates`` hold each signal's entry session and the 20 after it, row for
    row with ``sig``. A signal with no known date is left out: a company with no 8-K item 2.02 history (a foreign
    filer, say) may still have had a release in the hold."""
    pool = sig[~sig["actual_in"] & ~sig["expected_in"] & ~sig["unknown"]]
    pool = pool.sort_values(["session", "security_id"], kind="stable")
    offsets = np.sort(sig.loc[sig["c_off"] < HOLD, "c_off"].to_numpy())
    out = pool[["security_id", "session", "week", "entry_open", "net", "net_2x"]].copy()
    if not len(offsets) or not len(pool):
        out["k"] = HOLD
        out["p_net"], out["p_net_2x"] = out["net"], out["net_2x"]
        return out
    k = np.random.default_rng(seed).choice(offsets, size=len(pool))
    exit_open = opens[pool.index.to_numpy(), k]
    exit_day = pd.Series(dates[pool.index.to_numpy(), k].astype("datetime64[ns]"))
    for bps, suffix in ((10.0, ""), (20.0, "_2x")):
        _, net = costs_round_trip(pool["entry_open"].to_numpy(float), exit_open, exit_day, slippage_bps=bps)
        out[f"p_net{suffix}"] = np.where(k == 0, 0.0, net)
    out["k"] = k
    return out
