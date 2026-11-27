"""VH-07: a loss-streak pause against random removal (S08-P12; docs/studies/VH07_PREREG.md and its dated Changes).

Requirements: §8's evidence policy (pre-registered, the "buy at next open, hold to horizon" control, net of costs,
clustered statistics, deflated Sharpe and PBO) and RK-2's position cap and planned loss, sized as ``Risk._size`` sizes
one position in a fresh $300 account. Nothing here reaches ``velocity.risk``: a PASS only makes the pause a candidate.

Pure logic: no store, no git, no clock, no network. ``scripts/run_vh07.py`` reads the data and writes the reports.

- **Signals** (VH_COMMON): every eligible stock at a week's last close, bought at the next open and sold at the open 20
  sessions after the entry (``stock_signals``).
- **D18 sizing** (S08-P07 §5.4, dated entry, population (c)): q is the largest whole number with q x close <= $150 and
  q x (close - stop) + the buy's and the stop-out sale's costs <= $5, stop = close - 3 x ATR(14) (``d18_shares``).
- **Books** (``build_books``): 1,000 books of 2 slots, hashed phases and hashed picks (Changes, first entry, item 6).
- **Arms:** C, every entry; P, C less the entries made inside a pause window (``pause``); R, C less k_b entries at
  random, read through its exact mean.
- **Weekly values** (``read``): d_w = mean over books of (k_b/n_b) S(b,w) - X(b,w); e_w = mean of -X(b,w); the
  centred d^c_w = d_w - c_bar / W, c_b from M = 200 block permutations of the book's own results (Changes, first
  entry, item 1; the pairing of the second entry, item 4).
- **The null guard** (``null_series``, ``guard``): two pinned synthetic nulls (G and I), checks 1 to 3, the one-sided
  check 1 and its L fallback (second entry, items 1 and 2), and the B step-down (first entry, item 2).
- **The verdict** (``judge``): "Pass and kill", implemented here, not through ``velocity.studies.stats.verdict``
  (first entry, item 3). Its wiring (``price_signals``, ``weeks_of``, ``analyse``, ``decide``: q at 10 bps for both
  readings, L on every d^c in D18 dollars, the guard's B for every interval and p, Holm, the cap and the words) is
  here too, so the runner's rule pins cover it (Juno's runner review, P2-1); the runner only reads and writes.

Money: the study prices hundreds of thousands of signals, so the costs are the engine's arithmetic vectorised in floats
(ADR-007 allows floats inside statistics; ``velocity.studies.panel`` does the same). ``fill`` follows
``velocity.engine.costs.cost`` with flat bps and no tick floor, as the studies' pre-registrations name it
(docs/PARITY.md, "The studies keep the flat bps"); tests check it against the Decimal engine.
"""

from __future__ import annotations

import bisect
import datetime as dt
import hashlib
import heapq
import math
import random
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd
from velocity_resources.stats.study_stats import holm

from velocity.studies import overfit
from velocity.studies.stats import HarTest, ewc_df, ewc_test, t_ppf

# ------------------------------------------------------------------------------------------------ the pins

HOLD = 20  # sessions from the entry to the exit (VH_COMMON)
BOOKS = 1000  # books numbered 0 to 999
SLOTS = 2  # D18: at most 2 positions
PHASES = 5  # a slot's first entry is at week u = SHA-256("VH07|b|phase|j") mod 5
SHUFFLES = 200  # M, the block permutations per book (Changes, first entry, item 1)
DRAWS = 1000  # R's seeded draws per book, for the S190-style percentile (descriptive)
POSITION_CAP = 150.0  # USD: q x close <= $150
PLANNED_LOSS = 5.0  # USD: q x (close - stop) + both sides' costs <= $5
STOP_ATR = 3.0  # stop = close - 3 x ATR(14), only to size the trade
SLIPPAGE = 10.0  # bps a side: the primary reading, and the sizing of every reading
SLIPPAGE_2X = 20.0  # bps a side: the 2x reading, the same trades re-priced
NOTIONAL_10K = 10_000.0  # VH_COMMON's trade, at least one share (a descriptive look)
TOLERANCE = 1e-9  # USD: float noise allowed at the $150 and $5 bounds (prices carry at most 6 decimals)


@dataclass(frozen=True)
class Variant:
    """A pause rule: ``n`` losing trades in a row start a pause of ``k`` market sessions."""
    name: str
    n: int
    k: int


PRIMARY = Variant("primary (N = 3, K = 20)", 3, 20)
SECONDARIES = (Variant("secondary 1 (N = 2, K = 20)", 2, 20), Variant("secondary 2 (N = 3, K = 10)", 3, 10))
VARIANTS = (PRIMARY, *SECONDARIES)

# The readings (reading -> its column of priced signals, ``price_signals``). The verdict reads 10 and 20 bps; the
# looks are descriptive, the primary re-priced. L goes to the d^c of every reading in D18's dollars, not to the
# $10,000 look, which is in other dollars (Changes, second entry, item 2, :270; Juno's round 3).
READINGS = {"10 bps": "net10", "20 bps": "net20"}
LOOKS = {"1%-cap rule, 10 bps": "net_cap", "$10,000 a trade, 10 bps": "net_10k"}
LIFTED = ("10 bps", "20 bps", "1%-cap rule, 10 bps")

# The null models (Changes, first entry, item 2), pinned.
NULL_MODELS = ("G", "I")
NULL_PATHS = 1000
NULL_MEAN = 0.0004  # the market's mean return a session
NULL_SD = 0.012  # its long-run sd a session (G) or its sd (I)
NULL_IDIO = 0.025  # the idiosyncratic sd a session
NULL_ALPHA, NULL_BETA = 0.10, 0.88  # GARCH(1,1)
NULL_T_DF = 5  # Student-t innovations, scaled to variance 1
NULL_V = (40.0, 150.0)  # the position, uniform, USD
NULL_COMMISSION = 1.0  # USD a side
B_STEPS = (16, 11, 8)  # B steps down from ewc_df(W) to these, in order
SIZE_NOMINAL = 0.05  # check 2: two-sided 5%
RULE_NOMINAL = 0.025  # check 3: the whole PASS rule
MC_SE = 2.0  # each band is the nominal rate plus (or minus) 2 Monte Carlo SE

# The build bars (PROTOCOL §1, "What the verdict decides"); reported, never a verdict word. N is derived
# (``trial_count``), not pinned: "the trial count of the day" (:104; Changes, first entry, item 4).
TRIALS_OWN = len(VARIANTS)  # VH-07's 3 trials: the primary and the 2 secondaries ("Trial budget")
TRIALS_SENSITIVITY = 30
DSR_BAR = 0.95
PBO_BAR = 0.20

PASS, FAIL, INCONCLUSIVE = "PASS", "FAIL", "INCONCLUSIVE"


def seed(*fields: object) -> int:
    """SHA-256 of ``"VH07|" + "|".join(fields)`` (UTF-8, no spaces), read as an unsigned big-endian integer
    (``int(hexdigest, 16)``; Changes, first entry, item 6). ``seed(7, "phase", 1)`` hashes ``"VH07|7|phase|1"``."""
    text = "|".join(("VH07", *(str(f) for f in fields)))
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16)


def phase(book: int, slot: int) -> int:
    """The week of the period at whose signal close slot ``slot`` (1 or 2) of book ``book`` first buys."""
    return seed(book, "phase", slot) % PHASES


# ------------------------------------------------------------------------------------------------ costs and sizing

def _cents(x: np.ndarray) -> np.ndarray:
    """Half-up to the cent for the non-negative amounts here (panel.costs_round_trip's convention)."""
    return np.round(np.asarray(x, float) + 1e-9, 2)


def fill(q: np.ndarray | float, price: np.ndarray | float, bps: float, *, buy: bool, minimum_always: bool = True,
         taf: np.ndarray | bool = True) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One fill of ``q`` shares at ``price`` (before slippage), as ``velocity.engine.costs.cost`` prices it with flat
    ``bps`` and no tick floor: (the price after slippage, the fees (commission plus regulatory), the slippage's cash).

    ``minimum_always``: IBKR's $1 minimum always charged (``costs.minimum_always``), the primary reading; else the 1%
    cap may win (the cheaper reading, a descriptive look). ``taf``: FINRA's TAF is charged on a sale (False inside the
    fee holiday)."""
    q = np.asarray(q, float)
    price = np.asarray(price, float)
    s = bps / 10_000
    worse = price * (1 + s) if buy else np.maximum(price * (1 - s), 0.0)
    value = q * worse
    fee = np.minimum(np.maximum(1.0, 0.005 * q), (1.0 if minimum_always else 0.01) * value)
    if minimum_always:
        fee = np.maximum(fee, 1.0)
    regulatory = 0.000003 * q
    if not buy:
        regulatory = regulatory + 0.0000206 * value + np.where(taf, np.minimum(0.000166 * q, 8.30), 0.0)
    return worse, _cents(fee) + _cents(regulatory), _cents(np.abs(worse - price) * q)


def trade_net(q: np.ndarray, entry: np.ndarray, exit_: np.ndarray, bps: float, *, minimum_always: bool = True,
              taf: np.ndarray | bool = True) -> np.ndarray:
    """A trade's net result in USD: ``q`` shares bought at the ``entry`` open and sold at the ``exit_`` open, after
    commission, regulatory fees and ``bps`` of slippage a side. ``taf`` is the sale's (its exit session's)."""
    bw, bf, _ = fill(q, entry, bps, buy=True, minimum_always=minimum_always)
    sw, sf, _ = fill(q, exit_, bps, buy=False, minimum_always=minimum_always, taf=taf)
    return np.asarray(q, float) * (sw - bw) - bf - sf


def d18_shares(close: np.ndarray, atr: np.ndarray, *, bps: float = SLIPPAGE,
               taf: np.ndarray | bool = True) -> np.ndarray:
    """D18's share count for each signal: the largest whole q with q x close <= $150 and q x (close - stop) + the buy's
    and the stop-out sale's costs <= $5, stop = max(close - 3 x ATR(14), 0) (a trailing stop starts at 0 at worst, as
    ``Risk._size`` starts one). Both sides at ``bps`` with the $1 minimum always charged; the sale is the stop's, priced
    at the signal close's session (``taf``). 0 when no share fits: such a signal is never offered to a book."""
    close = np.asarray(close, float)
    atr = np.asarray(atr, float)
    stop = np.maximum(close - STOP_ATR * atr, 0.0)
    out = np.zeros(close.shape, dtype=np.int64)
    finite = np.isfinite(close) & np.isfinite(atr) & (close > 0)
    if not finite.any():
        return out
    qmax = int(math.floor(POSITION_CAP / float(close[finite].min()) + TOLERANCE))
    for q in range(1, qmax + 1):
        _, bf, bs = fill(q, close, bps, buy=True)
        _, sf, ss = fill(q, stop, bps, buy=False, taf=taf)
        loss = q * (close - stop) + bf + bs + sf + ss
        ok = finite & (q * close <= POSITION_CAP + TOLERANCE) & (loss <= PLANNED_LOSS + TOLERANCE)
        out = np.where(ok, q, out)
    return out


def price_signals(close: np.ndarray, atr: np.ndarray, entry: np.ndarray, exit_: np.ndarray, *,
                  taf_signal: np.ndarray | bool = True, taf_exit: np.ndarray | bool = True) -> dict[str, np.ndarray]:
    """Each signal's D18 shares ``q``, sized once at 10 bps (0: not tradable), its ``position`` (q x the entry open)
    and its net USD at each reading and look (the columns ``READINGS`` and ``LOOKS`` name): the primary (10 bps, the
    $1 minimum always), 2x (20 bps, the same q: it changes the costs, not which trades exist; Changes, first entry,
    item 8), the 1%-cap rule (10 bps, the same q) and VH_COMMON's $10,000 trade (at least one share, 1%-cap costs).
    ``taf_signal``: TAF on the stop's sale at the signal close's session (the sizing); ``taf_exit``: on the exit."""
    entry, exit_ = np.asarray(entry, float), np.asarray(exit_, float)
    q = d18_shares(close, atr, bps=SLIPPAGE, taf=taf_signal)
    qf = q.astype(float)
    q10k = np.maximum(np.floor(NOTIONAL_10K / entry), 1.0)
    return {"q": q, "position": qf * entry,
            "net10": trade_net(qf, entry, exit_, SLIPPAGE, taf=taf_exit),
            "net20": trade_net(qf, entry, exit_, SLIPPAGE_2X, taf=taf_exit),
            "net_cap": trade_net(qf, entry, exit_, SLIPPAGE, minimum_always=False, taf=taf_exit),
            "net_10k": trade_net(q10k, entry, exit_, SLIPPAGE, minimum_always=False, taf=taf_exit)}


# ------------------------------------------------------------------------------------------------ signals

def stock_signals(g: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, ends: set[pd.Timestamp]) -> list[dict]:
    """Every VH_COMMON signal of one stock series (``panel.add_features`` columns): an eligible close with at least 252
    sessions of history, at a week's last session (``ends``), from ``start`` to ``end``, with a finite ATR(14).
    ``exit_session`` is NaT when the stock has no bar 20 sessions after the entry (its data ends, or the vintage):
    such a signal cannot be traded and is counted, not offered (VH_COMMON; Changes, first entry, item 6).
    ``series_end``: the series' last bar, so the count can tell the cause apart (Juno's runner review, P3-7)."""
    g = g.reset_index(drop=True)
    o, c, atr = (g[k].to_numpy(float) for k in ("open", "close", "atr14"))
    sessions = g["session"].tolist()
    sid = g["security_id"].iat[0]
    end_ = sessions[-1] if sessions else pd.NaT
    rows = []
    for i in np.flatnonzero(g["eligible"].to_numpy(bool) & (np.arange(len(g)) >= 251)):
        day = sessions[i]
        if day < start or day > end or day not in ends or not np.isfinite(atr[i]):
            continue
        j = i + 1 + HOLD
        has = j < len(o)
        rows.append({"security_id": sid, "session": day, "close": c[i], "atr": atr[i],
                     "entry_open": o[i + 1] if i + 1 < len(o) else np.nan,
                     "entry_session": sessions[i + 1] if i + 1 < len(o) else pd.NaT,
                     "exit_open": o[j] if has else np.nan, "exit_session": sessions[j] if has else pd.NaT,
                     "series_end": end_})
    return rows


# ------------------------------------------------------------------------------------------------ books

@dataclass(frozen=True)
class Week:
    """One signal week of the period: its close's session index, its date (YYYY-MM-DD, the pick's hash text) and its
    tradable signals' security ids, sorted, with their rows in the signal arrays."""
    close: int
    day: str
    ids: tuple[str, ...]
    rows: tuple[int, ...]


@dataclass(frozen=True)
class Books:
    """Every book's entries in entry order (entry session, then slot 1 before slot 2), padded to the longest book.
    ``entry``/``exit_`` are session indexes, ``week`` the signal week's index in the period, ``tie`` the order of
    exits on one session (the security id's rank), ``signal`` the signal's row (-1 in padding)."""
    ids: np.ndarray  # (B,) the book numbers, 0 to 999: the seeds' b
    n: np.ndarray  # (B,) entries per book
    entry: np.ndarray  # (B, T)
    exit_: np.ndarray  # (B, T)
    slot: np.ndarray  # (B, T): 1 or 2; 0 in padding
    week: np.ndarray  # (B, T)
    tie: np.ndarray  # (B, T)
    signal: np.ndarray  # (B, T)
    dropped: int = 0  # entries not made because the exit falls after the data (Changes, first entry, item 6)

    @property
    def valid(self) -> np.ndarray:
        return self.slot > 0

    def take(self, values: np.ndarray) -> np.ndarray:
        """Per-signal ``values`` laid out as the books' entries, 0 in padding."""
        return np.where(self.valid, np.asarray(values, float)[np.maximum(self.signal, 0)], 0.0)


def _pick(ids: Sequence[str], excluded: Sequence[str], h: int) -> int | None:
    """The position in ``ids`` (sorted) of the pick: index ``h mod count`` among the ids not ``excluded``."""
    gone = sorted({p for p in (bisect.bisect_left(ids, x) for x in excluded) if p < len(ids) and ids[p] in excluded})
    count = len(ids) - len(gone)
    if count <= 0:
        return None
    at = h % count
    for p in gone:
        if at >= p:
            at += 1
    return at


def build_books(weeks: Sequence[Week], entry: np.ndarray, exit_: np.ndarray, tie: np.ndarray, *,
                n_books: int = BOOKS, last_closed: int | None = None,
                pause: tuple[Variant, np.ndarray] | None = None) -> Books:
    """The books' entries (VH07_PREREG "Entries and books"; Changes, first entry, item 6).

    At each signal close, slot 1 then slot 2 of each book, from the week of its hashed phase on: a slot is free when
    its last trade's exit session is on or before that close; it buys one of the week's tradable signals that the book
    neither holds nor has picked at this close, at index SHA-256("VH07|b|<date>|j") mod their count (sorted by
    security id). With none, it waits for the next signal close. An entry whose exit is after ``last_closed`` is not
    made (counted in ``dropped``).

    ``pause`` = (variant, net per signal) builds the "as built" look instead (descriptive): the streak runs over the
    trades taken, a pause blocks entries at sessions x+1 to x+K, and a free slot refills at the first signal close
    whose entry falls after the pause."""
    per_book: list[list[tuple[int, int, int, int, int, int]]] = []
    dropped = 0
    for b in range(n_books):
        u = (phase(b, 1), phase(b, 2))
        last = [-1, -1]
        held: list[str | None] = [None, None]
        trades: list[tuple[int, int, int, int, int, int]] = []
        open_: list[tuple[int, int, int]] = []  # as built: a heap of (exit, tie, row) of trades taken, not yet known
        streak, until = 0, -1
        for w, wk in enumerate(weeks):
            if pause is not None:
                while open_ and open_[0][0] <= wk.close:  # known at its exit's close, before this close's buys
                    _, _, row = heapq.heappop(open_)
                    streak = streak + 1 if pause[1][row] < 0 else 0
                    if streak >= pause[0].n:
                        until, streak = int(exit_[row]) + pause[0].k, 0
            picked: list[str] = []
            for j in (0, 1):
                if w < u[j] or last[j] > wk.close:
                    continue
                other = 1 - j
                excluded = picked + ([held[other]] if last[other] > wk.close and held[other] is not None else [])
                at = _pick(wk.ids, excluded, seed(b, wk.day, j + 1))
                if at is None:
                    continue
                row = wk.rows[at]
                if last_closed is not None and exit_[row] > last_closed:
                    dropped += 1
                    continue
                if pause is not None and entry[row] <= until:
                    continue  # paused: the slot waits for the first signal close after the pause
                trades.append((int(entry[row]), j + 1, w, int(exit_[row]), int(tie[row]), row))
                last[j], held[j] = int(exit_[row]), wk.ids[at]
                picked.append(wk.ids[at])
                if pause is not None:
                    heapq.heappush(open_, (int(exit_[row]), int(tie[row]), row))
        per_book.append(sorted(trades))
    t = max((len(x) for x in per_book), default=0)
    shape = (n_books, max(t, 1))
    arrays = {k: np.zeros(shape, dtype=np.int64) for k in ("entry", "exit_", "slot", "week", "tie")}
    signal = np.full(shape, -1, dtype=np.int64)
    for b, trades in enumerate(per_book):
        for i, (e, s, w, x, ti, row) in enumerate(trades):
            arrays["entry"][b, i], arrays["slot"][b, i], arrays["week"][b, i] = e, s, w
            arrays["exit_"][b, i], arrays["tie"][b, i], signal[b, i] = x, ti, row
    return Books(np.arange(n_books), np.array([len(x) for x in per_book]), signal=signal, dropped=dropped, **arrays)


def weeks_of(sig: pd.DataFrame, days: Sequence[dt.date], index: Callable[[pd.Series], np.ndarray]
             ) -> tuple[list[Week], np.ndarray, np.ndarray, np.ndarray]:
    """The period's signal weeks for ``build_books`` (every week end in ``days``, with or without tradable signals)
    and, per row of ``sig`` (``price_signals``' rows, with an exit), its entry and exit session indexes and its
    security id's rank (the order of exits on one session). A week's pick list is its signals with q >= 1, sorted by
    security id (VH07_PREREG "Entries and books"; :41, q = 0 is never offered). ``index``: dates to session indexes.
    ``sig``'s index must be its row numbers (0 to n - 1): a week keeps them as the rows of the signal arrays."""
    entry, exit_ = index(sig["entry_session"]), index(sig["exit_session"])
    ranks = {s: i for i, s in enumerate(sorted(sig["security_id"].unique()))}
    tie = sig["security_id"].map(ranks).to_numpy(np.int64) if len(sig) else np.zeros(0, np.int64)
    tradable = sig[sig["q"] > 0]
    by_day = {d: g.sort_values("security_id", kind="stable") for d, g in tradable.groupby(tradable["session"].dt.date)}
    closes = index(pd.Series(pd.to_datetime(list(days))))
    weeks = []
    for day, close in zip(days, closes):
        g = by_day.get(day)
        ids = tuple(g["security_id"]) if g is not None else ()
        weeks.append(Week(int(close), day.isoformat(), ids, tuple(g.index) if g is not None else ()))
    return weeks, entry, exit_, tie


# ------------------------------------------------------------------------------------------------ the pause

@dataclass(frozen=True)
class Events:
    """Each book's entries and exits in time order: an entry at session e is decided at its open, an exit's result is
    known at its session's close, so an exit at x comes before an entry at e only when x < e. Exits on one session
    come in ``tie`` order (security id). ``kind``: 0 padding, 1 entry, 2 exit."""
    kind: np.ndarray
    trade: np.ndarray
    session: np.ndarray


def events(books: Books) -> Events:
    big = 1 << 22
    valid = books.valid
    t = books.entry.shape[1]
    top = np.iinfo(np.int64).max
    k_entry = np.where(valid, (2 * books.entry) * big + books.slot, top)
    k_exit = np.where(valid, (2 * books.exit_ + 1) * big + books.tie, top)
    order = np.argsort(np.concatenate([k_entry, k_exit], axis=1), axis=1, kind="stable")
    trade = order % t
    kind = np.where(order < t, 1, 2)
    rows = np.arange(len(books.n))[:, None]
    kind = np.where(valid[rows, trade], kind, 0)
    session = np.where(kind == 1, books.entry[rows, trade], books.exit_[rows, trade])
    return Events(kind, trade, session)


def pause(ev: Events, loss: np.ndarray, n: int, k: int, valid: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The pause arm P over ``loss`` (books, orders, entries): True where that entry's result is below 0.

    The streak counts losing trades in a row among the trades P took, in exit order; a trade that is not a loss resets
    it. When it reaches ``n`` at session x, no entry is made at sessions x+1 to x+``k`` and it resets to 0; a trigger
    inside a pause starts a new window from its own session. A removed entry's result is never seen. Returns
    (removed (books, orders, entries), triggers (books, orders))."""
    books, orders, t = loss.shape
    lost_at = np.ascontiguousarray(loss.transpose(0, 2, 1))  # (books, entries, orders): one entry's orders contiguous
    streak = np.zeros((books, orders), dtype=np.int64)
    until = np.full((books, orders), -1, dtype=np.int64)
    triggers = np.zeros((books, orders), dtype=np.int64)
    taken = np.zeros((books, t, orders), dtype=bool)
    for c in range(ev.kind.shape[1]):
        kind, trade, sess = ev.kind[:, c], ev.trade[:, c], ev.session[:, c]
        rows = np.flatnonzero(kind == 1)
        if rows.size:
            taken[rows, trade[rows]] = sess[rows, None] > until[rows]
        rows = np.flatnonzero(kind == 2)
        if rows.size:
            at = trade[rows]
            took = taken[rows, at]
            st = np.where(took, np.where(lost_at[rows, at], streak[rows] + 1, 0), streak[rows])
            fire = took & (st >= n)
            streak[rows] = np.where(fire, 0, st)
            until[rows] = np.where(fire, sess[rows, None] + k, until[rows])
            triggers[rows] += fire
    return ~taken.transpose(0, 2, 1) & valid[:, None, :], triggers


# ------------------------------------------------------------------------------------------------ the centring blocks

def blocks(entry: Sequence[int], exit_: Sequence[int], slot: Sequence[int]) -> tuple[list[tuple[int, int]], list[int],
                                                                                       list[int]]:
    """One book's blocks (Changes, second entry, item 4): every pair of a slot-1 and a slot-2 trade whose holds share
    a session (a hold runs from the entry session to the session before the exit), taken most shared sessions first,
    ties to the earlier slot-1 entry, then the earlier slot-2 entry; a pair is formed when neither trade is in one.
    Returns (pairs in order of their slot-1 entry, single slot-1 trades, single slot-2 trades), as trade indexes."""
    e, x, s = (np.asarray(v, np.int64) for v in (entry, exit_, slot))
    one, two = np.flatnonzero(s == 1), np.flatnonzero(s == 2)
    cand: list[tuple[int, int, int, int, int]] = []
    if one.size and two.size:
        shared = np.minimum(x[one][:, None], x[two][None, :]) - np.maximum(e[one][:, None], e[two][None, :])
        for a, c in zip(*np.nonzero(shared >= 1)):
            cand.append((-int(shared[a, c]), int(e[one[a]]), int(e[two[c]]), int(one[a]), int(two[c])))
    cand.sort()
    used: set[int] = set()
    pairs = []
    for _, _, _, a, c in cand:
        if a not in used and c not in used:
            pairs.append((a, c))
            used.update((a, c))
    pairs.sort(key=lambda p: (e[p[0]], p[0]))
    return pairs, [int(i) for i in one if i not in used], [int(i) for i in two if i not in used]


def shuffle_perms(books: Books, shuffles: int = SHUFFLES) -> np.ndarray:
    """(books, shuffles, entries): permutation m of book b gives each entry the result of another entry of its block
    kind, ``r'[i] = r[perm[i]]``. One ``random.Random(SHA-256("VH07|b|shuf|m"))`` shuffles, in this order, the pairs
    (in order of their slot-1 entry), the single slot-1 trades and the single slot-2 trades; the i-th pair takes the
    results of the i-th pair of the shuffled list, each result staying in its slot (Changes, first entry, item 1).
    Shuffling a list of positions is shuffling the list: ``random.shuffle`` moves places, never reads them."""
    nb, t = books.entry.shape
    out = np.empty((nb, shuffles, t), dtype=np.int32)
    out[:] = np.arange(t, dtype=np.int32)
    for b in range(nb):
        m_ = int(books.n[b])
        pairs, one, two = blocks(books.entry[b, :m_], books.exit_[b, :m_], books.slot[b, :m_])
        a1 = np.array([p[0] for p in pairs], np.int32)
        a2 = np.array([p[1] for p in pairs], np.int32)
        s1, s2 = np.array(one, np.int32), np.array(two, np.int32)
        book = int(books.ids[b])
        for m in range(shuffles):
            rng = random.Random(seed(book, "shuf", m))
            ip, i1, i2 = list(range(len(a1))), list(range(len(s1))), list(range(len(s2)))
            rng.shuffle(ip)
            rng.shuffle(i1)
            rng.shuffle(i2)
            row = out[b, m]
            if len(a1):
                row[a1], row[a2] = a1[ip], a2[ip]
            if len(s1):
                row[s1] = s1[i1]
            if len(s2):
                row[s2] = s2[i2]
    return out


# ------------------------------------------------------------------------------------------------ one reading

@dataclass(frozen=True)
class Reading:
    """One variant at one reading. Weekly series (one value per signal week of the period, USD per book): ``d`` as
    registered, ``dc`` centred (before any L), ``e``. Per book: ``n`` entries, ``k`` removed, ``k_prime`` the mean
    removed over the permutations, ``c`` the centring term, ``triggers``, ``x`` P's removed result and ``s`` C's."""
    variant: Variant
    d: np.ndarray
    dc: np.ndarray
    e: np.ndarray
    c_bar: float
    n: np.ndarray
    k: np.ndarray
    k_prime: np.ndarray
    c: np.ndarray
    triggers: np.ndarray
    x: np.ndarray
    s: np.ndarray
    removed: np.ndarray  # (books, entries): the entries P removed


def _by_week(books: Books, values: np.ndarray, weeks: int) -> np.ndarray:
    out = np.zeros((len(books.n), weeks))
    rows = np.broadcast_to(np.arange(len(books.n))[:, None], values.shape)
    v = books.valid
    np.add.at(out, (rows[v], books.week[v]), values[v])
    return out


def centring(ev: Events, books: Books, results: np.ndarray, perms: np.ndarray, variant: Variant, *,
             chunk: int = 100) -> tuple[np.ndarray, np.ndarray]:
    """The pause on each permutation of each book's results: (mean k', mean X') per book over the permutations."""
    nb, m, _ = perms.shape
    k_sum, x_sum = np.zeros(nb), np.zeros(nb)
    for lo in range(0, m, chunk):
        p = perms[:, lo:lo + chunk, :]
        r = np.take_along_axis(np.broadcast_to(results[:, None, :], p.shape), p, axis=2)
        removed, _ = pause(ev, r < 0, variant.n, variant.k, books.valid)
        k_sum += removed.sum(axis=(1, 2))
        x_sum += np.where(removed, r, 0.0).sum(axis=(1, 2))
    return k_sum / m, x_sum / m


def read(books: Books, ev: Events, results: np.ndarray, perms: np.ndarray, variant: Variant, weeks: int) -> Reading:
    """d, d^c and e for one variant and one reading (``results``: each entry's net USD at that reading)."""
    removed, trig = pause(ev, (results < 0)[:, None, :], variant.n, variant.k, books.valid)
    removed, trig = removed[:, 0, :], trig[:, 0]
    n = books.n.astype(float)
    k = removed.sum(axis=1).astype(float)
    share = np.divide(k, n, out=np.zeros_like(k), where=n > 0)
    s_w = _by_week(books, results, weeks)
    x_w = _by_week(books, np.where(removed, results, 0.0), weeks)
    d = (share[:, None] * s_w - x_w).mean(axis=0)
    e = (-x_w).mean(axis=0)
    k_prime, x_prime = centring(ev, books, results, perms, variant)
    s_b = s_w.sum(axis=1)
    c = np.divide(k_prime, n, out=np.zeros_like(k_prime), where=n > 0) * s_b - x_prime
    c_bar = float(c.mean())
    return Reading(variant, d, d - c_bar / weeks, e, c_bar, books.n.copy(), k, k_prime, c, trig, x_w.sum(axis=1), s_b,
                   removed)


# ------------------------------------------------------------------------------------------------ statistics

def ewc_t(values: np.ndarray, b: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """``velocity.studies.stats.ewc_test``'s mean, se and t for each row of ``values`` (paths, weeks), vectorised for
    the null paths; a test pins it to ``ewc_test``. A row with se 0 has t of +-inf (0 when its mean is 0)."""
    x = np.atleast_2d(np.asarray(values, float))
    w = x.shape[1]
    if not 1 <= b <= w - 1:
        raise ValueError(f"B must be between 1 and {w - 1} for {w} values, not {b}")
    mean = x.mean(axis=1)
    j = np.arange(1, b + 1)[:, None]
    basis = math.sqrt(2.0 / w) * np.cos(np.pi * j * (np.arange(w)[None, :] + 0.5) / w)
    lam = (x - mean[:, None]) @ basis.T
    se = np.sqrt((lam * lam).sum(axis=1) / b / w)
    sign = np.where(mean > 0, np.inf, np.where(mean < 0, -np.inf, 0.0))
    t = np.divide(mean, se, out=sign, where=se > 0)
    return mean, se, t


def passes(mean: np.ndarray | float, se: np.ndarray | float, b: int) -> np.ndarray | bool:
    """PASS's bar for one series: mean > 0 and the lower bound of its 95% two-sided EWC interval (t with B df) > 0."""
    return (np.asarray(mean) > 0) & (np.asarray(mean) - t_ppf(0.975, b) * np.asarray(se) > 0)


@dataclass(frozen=True)
class Bars:
    """One variant's four series read at B: (mean, lower bound) of d^c and e at 10 and 20 bps."""
    dc10: tuple[float, float]
    e10: tuple[float, float]
    dc20: tuple[float, float]
    e20: tuple[float, float]


def judge(bars: Bars, *, capped: bool = False, holm_p: float | None = None) -> str:
    """"Pass and kill" (VH07_PREREG; Changes, first entry, items 1, 3 and 9). PASS: d^c and e each with mean > 0 and a
    lower bound > 0, at 10 and at 20 bps. FAIL at 10 bps: mean d^c <= 0, or mean e <= 0. Otherwise INCONCLUSIVE; a
    PASS at 10 bps only is INCONCLUSIVE. ``capped``: the null guard capped the study (at most INCONCLUSIVE).
    ``holm_p``: a secondary's Holm-adjusted two-sided p of d^c at 10 bps, which must be below 0.05 for its PASS."""
    def ok(x: tuple[float, float]) -> bool:
        return x[0] > 0 and x[1] > 0

    if bars.dc10[0] <= 0 or bars.e10[0] <= 0:
        return FAIL
    if ok(bars.dc10) and ok(bars.e10):
        if not (ok(bars.dc20) and ok(bars.e20)):
            return f"{INCONCLUSIVE} (PASS at 10 bps only)"
        if capped:
            return f"{INCONCLUSIVE} (the null guard caps VH-07 at INCONCLUSIVE)"
        if holm_p is not None and not holm_p < 0.05:
            return f"{INCONCLUSIVE} (Holm-adjusted p {holm_p:.3f} is not below 0.05)"
        return PASS
    return INCONCLUSIVE


def removal_percentile(books: Books, results: np.ndarray, removed: np.ndarray, *, draws: int = DRAWS) -> np.ndarray:
    """The S190-style percentile (descriptive): for each book, where P's gain over C (minus its removed result) ranks
    among the gains of ``draws`` seeded random removals of the same count. Draw ``d`` of book b removes
    ``random.Random(SHA-256("VH07|b|rr|d")).sample(range(n_b), k_b)``, indices into the book's entries in entry order
    (Changes, first entry, item 6). Percentile: 100 x (draws below + half the ties) / draws."""
    out = np.full(len(books.n), np.nan)
    for b in range(len(books.n)):
        n, k = int(books.n[b]), int(removed[b].sum())
        if n == 0:
            continue
        r = results[b, :n]
        mine = -float(r[removed[b, :n]].sum())
        gains = np.array([-float(r[random.Random(seed(int(books.ids[b]), "rr", d)).sample(range(n), k)].sum())
                          for d in range(draws)])
        below, ties = (gains < mine - 1e-9).sum(), (np.abs(gains - mine) <= 1e-9).sum()
        out[b] = 100.0 * (below + 0.5 * ties) / draws
    return out


def moments(values: np.ndarray) -> tuple[float, float]:
    """Skewness and raw (not excess) kurtosis of a series, population moments: the DSR's inputs."""
    x = np.asarray(values, float)
    dev = x - x.mean()
    var = float((dev ** 2).mean())
    if var <= 0:
        return 0.0, 3.0
    return float((dev ** 3).mean() / var ** 1.5), float((dev ** 4).mean() / var ** 2)


def weekly_sharpe(values: np.ndarray, b: int) -> float:
    """mean / (se x sqrt(W)), se the EWC se at B (Changes, first entry, item 4)."""
    mean, se, _ = ewc_t(values, b)
    return float(mean[0] / (se[0] * math.sqrt(len(values)))) if se[0] > 0 else float("nan")


def trial_count(registered: int) -> int:
    """N for the deflated Sharpe ratio: "the trial count of the day (16 once this study has run: S08-P07's 13 plus
    3)" (:104; Changes, first entry, item 4). ``registered``: the registered return comparisons before VH-07
    (``scripts/run_overfit_checks.py``'s ``N_TRIALS``), to which VH-07's three are added."""
    return registered + TRIALS_OWN


def dsr(values: np.ndarray, b: int, n_trials: int, var_sharpe: float) -> float | None:
    """The deflated Sharpe ratio of a weekly series at B (``overfit.deflated_sharpe``), None where its moments make
    the PSR undefined."""
    sr = weekly_sharpe(values, b)
    skew, kurt = moments(values)
    try:
        return overfit.deflated_sharpe(sr, len(values), n_trials, var_sharpe, skew=skew, kurtosis=kurt)
    except ValueError:
        return None


# ------------------------------------------------------------------------------------------------ the null models

def null_weeks(n_weeks: int) -> tuple[list[Week], np.ndarray, np.ndarray, np.ndarray]:
    """The null's weeks for ``build_books``, so the null runs the real run's mechanics: 5-session weeks (the close of
    week w is session 5w + 4), two interchangeable signals a week (so two slots free at one close pick different
    ones), each entered at the next session and sold 20 sessions later."""
    weeks, entry, exit_, tie = [], [], [], []
    for w in range(n_weeks):
        close = 5 * w + 4
        rows = (2 * w, 2 * w + 1)
        weeks.append(Week(close, f"null-{w}", ("NULL:1", "NULL:2"), rows))
        entry += [close + 1, close + 1]
        exit_ += [close + 1 + HOLD, close + 1 + HOLD]
        tie += [0, 1]
    return weeks, np.array(entry), np.array(exit_), np.array(tie)


def null_books(n_weeks: int, n_books: int = BOOKS) -> Books:
    weeks, entry, exit_, tie = null_weeks(n_weeks)
    return build_books(weeks, entry, exit_, tie, n_books=n_books)


def null_market(model: str, rng: np.random.Generator, sessions: int) -> np.ndarray:
    """The market's return for each session (open to next open): (I) independent normal with sd 1.2%; (G) GARCH(1,1)
    with alpha 0.10, beta 0.88, a long-run sd of 1.2% and Student-t(5) innovations scaled to variance 1, its variance
    starting at the long-run value. Both with a constant mean of 0.04% a session."""
    if model == "I":
        return NULL_MEAN + NULL_SD * rng.standard_normal(sessions)
    if model != "G":
        raise ValueError(f"the null models are G and I, not {model!r}")
    eta = rng.standard_t(NULL_T_DF, sessions) * math.sqrt((NULL_T_DF - 2) / NULL_T_DF)
    long_run = NULL_SD ** 2
    omega = long_run * (1 - NULL_ALPHA - NULL_BETA)
    var, out = long_run, np.empty(sessions)
    for t in range(sessions):
        eps = math.sqrt(var) * eta[t]
        out[t] = eps
        var = omega + NULL_ALPHA * eps * eps + NULL_BETA * var
    return NULL_MEAN + out


def null_results(model: str, round_: str, path: int, books: Books) -> tuple[np.ndarray, np.ndarray]:
    """Path ``path`` of model ``model`` (round ``"null"`` or ``"null2"``): each entry's result at 10 and at 20 bps,
    V x R - costs, with V uniform on $40 to $150, R the sum over the hold's sessions of the market's return plus an
    idiosyncratic normal return (sd 2.5% a session), and $1 a side plus the slippage on V. Seeded from
    SHA-256("VH07|<round>|<model>|<path>"); numpy's default generator draws the market, then V, then the idiosyncratic
    sums (each the sum of the hold's independent session returns, drawn as one normal)."""
    rng = np.random.default_rng(seed(round_, model, path))
    valid = books.valid
    sessions = int(books.exit_[valid].max()) if valid.any() else 1
    market = null_market(model, rng, sessions)
    v = rng.uniform(*NULL_V, size=books.entry.shape)
    hold = np.where(valid, books.exit_ - books.entry, 0)
    idio = rng.standard_normal(books.entry.shape) * NULL_IDIO * np.sqrt(hold)
    csum = np.concatenate([[0.0], np.cumsum(market)])
    ret = np.where(valid, csum[np.where(valid, books.exit_, 0)] - csum[np.where(valid, books.entry, 0)] + idio, 0.0)
    out = []
    for bps in (SLIPPAGE, SLIPPAGE_2X):
        out.append(np.where(valid, v * ret - 2 * NULL_COMMISSION - 2 * bps / 10_000 * v, 0.0))
    return out[0], out[1]


@dataclass(frozen=True)
class NullSeries:
    """One model's paths of one round: the primary's weekly d^c (before L) and e at 10 and 20 bps, the raw d at 10 bps,
    and each path's share of entries removed (10 bps)."""
    model: str
    round_: str
    dc10: np.ndarray  # (paths, weeks)
    dc20: np.ndarray
    e10: np.ndarray
    e20: np.ndarray
    d10: np.ndarray
    removed: np.ndarray  # (paths,)


_SHARED: dict[str, object] = {}


def _init_null(books: Books, ev: Events, perms: np.ndarray, weeks: int) -> None:
    _SHARED.update(books=books, ev=ev, perms=perms, weeks=weeks)


def _null_path(job: tuple[str, str, int]) -> tuple[np.ndarray, ...]:
    model, round_, path = job
    books, ev, perms, weeks = (_SHARED[k] for k in ("books", "ev", "perms", "weeks"))
    assert isinstance(books, Books) and isinstance(ev, Events) and isinstance(perms, np.ndarray)
    r10, r20 = null_results(model, round_, path, books)
    a = read(books, ev, r10, perms, PRIMARY, int(weeks))  # type: ignore[arg-type]
    c = read(books, ev, r20, perms, PRIMARY, int(weeks))  # type: ignore[arg-type]
    return a.dc, c.dc, a.e, c.e, a.d, np.array([a.k.sum() / max(a.n.sum(), 1)])


def null_series(model: str, round_: str, books: Books, perms: np.ndarray, weeks: int, *, paths: int = NULL_PATHS,
                workers: int = 1) -> NullSeries:
    """Every path of one model and round, through ``read`` (the real run's code). ``workers`` > 1 spreads the paths
    over processes; each path's seed fixes its numbers, so the answer does not depend on ``workers``."""
    ev = events(books)
    jobs = [(model, round_, p) for p in range(paths)]
    if workers > 1:
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn"), initializer=_init_null,
                                 initargs=(books, ev, perms, weeks)) as pool:
            rows = list(pool.map(_null_path, jobs, chunksize=max(1, paths // (4 * workers))))
    else:
        _init_null(books, ev, perms, weeks)
        rows = [_null_path(j) for j in jobs]
    cols = [np.vstack([r[i] for r in rows]) for i in range(5)]
    return NullSeries(model, round_, *cols, removed=np.concatenate([r[5] for r in rows]))


# ------------------------------------------------------------------------------------------------ the guard

def size_band(paths: int) -> tuple[float, float]:
    """Check 2's band: 5% -+ 2 Monte Carlo SE (3.6% and 6.4% at 1,000 paths)."""
    se = math.sqrt(SIZE_NOMINAL * (1 - SIZE_NOMINAL) / paths)
    return SIZE_NOMINAL - MC_SE * se, SIZE_NOMINAL + MC_SE * se


def rule_cap(paths: int) -> float:
    """Check 3's cap: 2.5% + 2 Monte Carlo SE (3.5% at 1,000 paths)."""
    return RULE_NOMINAL + MC_SE * math.sqrt(RULE_NOMINAL * (1 - RULE_NOMINAL) / paths)


def b_steps(weeks: int) -> list[int]:
    """B from ewc_df(W), then 16, 11 and 8 (those below it)."""
    b0 = ewc_df(weeks)
    return [b0, *(b for b in B_STEPS if b < b0)]


@dataclass(frozen=True)
class ModelCheck:
    """Checks 1 to 3 on one model's paths, with ``lift`` (L) subtracted from every d^c. Check 1 at ewc_df(W): the
    mean t of d^c at most +2 Monte Carlo SE (one-sided; Changes, second entry, item 1). Checks 2 and 3 at each B of
    the step-down."""
    model: str
    round_: str
    paths: int
    lift: float
    mean_t: float
    sd_t: float
    mc_se: float
    check1: bool
    against: bool  # mean t below -2 Monte Carlo SE: a residual lean against the pause (lost power; R3-P3-1)
    lean: float  # the mean over paths of each path's mean weekly d^c, USD per book per week (after ``lift``)
    raw_t: float  # the raw d's mean t
    mean_se: float  # the mean EWC se of d^c at ewc_df(W), USD per book per week
    removed: float  # the share of entries removed, mean over paths
    size: dict[int, float]  # check 2: the two-sided size at each B
    rule: dict[int, float]  # check 3: the share of paths the whole PASS rule passes, at each B

    def check2(self, b: int) -> bool:
        return self.size[b] <= size_band(self.paths)[1]

    def check3(self, b: int) -> bool:
        return self.rule[b] <= rule_cap(self.paths)

    def low(self, b: int) -> bool:
        """The size below 5% - 2 Monte Carlo SE: lost power, reported; nothing is loosened."""
        return self.size[b] < size_band(self.paths)[0]


def model_check(s: NullSeries, lift: float, steps: Sequence[int]) -> ModelCheck:
    dc10, dc20 = s.dc10 - lift, s.dc20 - lift
    paths = dc10.shape[0]
    b0 = steps[0]
    size, rule = {}, {}
    for b in steps:
        m10, se10, t10 = ewc_t(dc10, b)
        if b == b0:
            se0, t0 = se10, t10
        size[b] = float(np.mean(np.abs(t10) > t_ppf(0.975, b)))
        ok = passes(m10, se10, b)
        for x in (s.e10, dc20, s.e20):
            m, se, _ = ewc_t(x, b)
            ok = ok & passes(m, se, b)
        rule[b] = float(np.mean(ok))
    sd = float(np.std(t0, ddof=1)) if paths > 1 else float("nan")
    mc = sd / math.sqrt(paths) if paths > 1 else float("nan")
    mean_t = float(np.mean(t0))
    return ModelCheck(s.model, s.round_, paths, lift, mean_t, sd, mc, mean_t <= MC_SE * mc, mean_t < -MC_SE * mc,
                      float(dc10.mean()), float(np.mean(ewc_t(s.d10, b0)[2])), float(np.mean(se0)),
                      float(np.mean(s.removed)), size, rule)


@dataclass(frozen=True)
class Guard:
    """The null guard's outcome: ``lift`` (L, USD per book per week, subtracted from every d^c, real and null), ``b``
    (the B for every EWC interval and p of the study), ``capped`` (VH-07 can at most be INCONCLUSIVE) and why, each
    round's checks, and the flags reported beside the verdict."""
    rounds: tuple[dict[str, ModelCheck], ...]
    lift: float
    b: int
    capped: bool
    why: str
    steps: tuple[int, ...]

    @property
    def final(self) -> dict[str, ModelCheck]:
        return self.rounds[-1]

    @property
    def lost_power(self) -> list[str]:
        return [m for m, c in self.final.items() if c.low(self.b)]

    @property
    def code_check(self) -> list[str]:
        """Models whose mean t of d^c is below -2 Monte Carlo SE in the final round: the null code gets Juno's check
        for a centring bug before the verdict run (Juno's round 3, R3-P3-1)."""
        return [m for m, c in self.final.items() if c.against]


def guard(series: Callable[[str, str], NullSeries], weeks: int) -> Guard:
    """The null guard (Changes, first entry, item 2, as the second entry amends it), in the order Juno's round 3 reads
    it: check 1 first. If it fails on a model, L = max(0, the failing models' leans) is subtracted from every d^c and
    checks 1 to 3 run again on fresh paths (round ``"null2"``), once; there is no second subtraction. Then, on the
    round in force, B steps down from ewc_df(W) to 16, 11 and 8 until both models pass checks 2 and 3. VH-07 is capped
    at INCONCLUSIVE when check 1 fails on the second round, or when no B passes (B is then the last tried).
    ``series(round, model)`` gives a model's paths."""
    steps = b_steps(weeks)
    first = {m: model_check(series("null", m), 0.0, steps) for m in NULL_MODELS}
    rounds: tuple[dict[str, ModelCheck], ...] = (first,)
    lift, capped, why = 0.0, False, ""
    failed = [m for m in NULL_MODELS if not first[m].check1]
    if failed:
        lift = max(0.0, *(first[m].lean for m in failed))
        second = {m: model_check(series("null2", m), lift, steps) for m in NULL_MODELS}
        rounds = (first, second)
        still = [m for m in NULL_MODELS if not second[m].check1]
        if still:
            capped, why = True, f"check 1 fails again on the fresh paths ({', '.join(still)}) after L"
    final = rounds[-1]
    chosen = next((b for b in steps if all(final[m].check2(b) and final[m].check3(b) for m in NULL_MODELS)), None)
    if chosen is None:
        chosen = steps[-1]
        capped, why = True, (why + "; " if why else "") + f"no B of {steps} passes checks 2 and 3 on both models"
    return Guard(rounds, lift, chosen, capped, why, tuple(steps))


# ------------------------------------------------------------------------------------------------ the verdict's wiring

@dataclass(frozen=True)
class Tested:
    """One weekly series as tested: its values (L subtracted where it applies) and its EWC test at B."""
    values: np.ndarray
    test: HarTest

    @property
    def bar(self) -> tuple[float, float]:
        """(mean, lower bound of the 95% two-sided interval): ``judge``'s input."""
        return self.test.mean, self.test.lo if self.test.lo is not None else float("nan")


def tested(values: np.ndarray, b: int, lift: float = 0.0) -> Tested:
    v = np.asarray(values, float) - lift
    return Tested(v, ewc_test(v.tolist(), df=b))


@dataclass(frozen=True)
class Decision:
    """The verdict from the readings and the guard. ``tests``: (variant name, reading) -> (d^c less L, e), each at B;
    ``holm``: the secondaries' Holm-adjusted p, in ``SECONDARIES`` order; ``words``: variant name -> its word."""
    tests: dict[tuple[str, str], tuple[Tested, Tested]]
    holm: list[float]
    words: dict[str, str]
    b: int
    lift: float
    capped: bool


def decide(readings: Mapping[tuple[str, str], Reading], guard: Guard | None) -> Decision:
    """The verdict's wiring, one pure step (VH07_PREREG "Pass and kill" and "Secondaries", as the Changes amend them;
    Juno's runner review, P2-1):

    - B is the guard's, for every interval and p of the study (first entry, item 2);
    - L is subtracted from every d^c in D18's dollars (``LIFTED``: both readings of every variant, and the 1%-cap
      look), never from e (second entry, item 2);
    - Holm runs over the two secondaries' two-sided EWC p of d^c at 10 bps, after L (first entry, items 1 and 9);
    - every variant's word is ``judge``'s, with the guard's cap; a secondary's also needs its Holm p below 0.05.

    ``guard`` None is the design run, which has no null guard (it is pinned to the verdict weeks): B = ewc_df(W), L =
    0, no cap. Every variant needs both readings in ``readings``."""
    weeks = len(readings[(PRIMARY.name, "10 bps")].dc)
    b = guard.b if guard is not None else ewc_df(weeks)
    lift = guard.lift if guard is not None else 0.0
    capped = guard.capped if guard is not None else False
    tests = {key: (tested(x.dc, b, lift if key[1] in LIFTED else 0.0), tested(x.e, b)) for key, x in readings.items()}

    def bars(v: Variant) -> Bars:
        (d10, e10), (d20, e20) = tests[(v.name, "10 bps")], tests[(v.name, "20 bps")]
        return Bars(d10.bar, e10.bar, d20.bar, e20.bar)

    ps = [tests[(v.name, "10 bps")][0].test.p_two_sided for v in SECONDARIES]
    adj = holm([1.0 if p is None else p for p in ps])
    words = {PRIMARY.name: judge(bars(PRIMARY), capped=capped)}
    for v, p in zip(SECONDARIES, adj):
        words[v.name] = judge(bars(v), capped=capped, holm_p=p)
    return Decision(tests, adj, words, b, lift, capped)


@dataclass(frozen=True)
class Analysis:
    """C, P and R on the books: each (variant name, reading)'s ``Reading``, each entry's net USD per reading
    (``results``: books x entries) and the verdict (``decide``)."""
    weeks: list[Week]
    books: Books
    readings: dict[tuple[str, str], Reading]
    results: dict[str, np.ndarray]
    decision: Decision


def analyse(priced: pd.DataFrame | Mapping[str, np.ndarray], weeks: list[Week], entry: np.ndarray,
            exit_: np.ndarray, tie: np.ndarray, *, last: int, guard: Guard | None, books: int = BOOKS,
            shuffles: int = SHUFFLES, log: Callable[[str], None] = lambda _: None) -> Analysis:
    """Every variant at both readings, the primary at the looks, and the verdict. ``priced``: the signals' columns
    (``price_signals``), row for row with ``weeks_of``'s arrays; ``last``: the last closed session's index."""
    log("building the books ...")
    bk = build_books(weeks, entry, exit_, tie, n_books=books, last_closed=last)
    ev = events(bk)
    log("block permutations ...")
    perms = shuffle_perms(bk, shuffles)
    results = {r: bk.take(np.asarray(priced[col], float)) for r, col in {**READINGS, **LOOKS}.items()}
    w = len(weeks)
    readings: dict[tuple[str, str], Reading] = {}
    for v in VARIANTS:
        for r in READINGS:
            log(f"{v.name}, {r} ...")
            readings[(v.name, r)] = read(bk, ev, results[r], perms, v, w)
    for r in LOOKS:  # descriptive: the primary re-priced
        readings[(PRIMARY.name, r)] = read(bk, ev, results[r], perms, PRIMARY, w)
    return Analysis(weeks, bk, readings, results, decide(readings, guard))


def summary(values: np.ndarray) -> tuple[float, float, float]:
    """(median, minimum, maximum) of a per-book or per-week figure."""
    x = np.asarray(values, float)
    x = x[np.isfinite(x)]
    if not x.size:
        return float("nan"), float("nan"), float("nan")
    return float(np.median(x)), float(x.min()), float(x.max())


def empirical_variance(sharpes: Sequence[float]) -> float:
    """The empirical V: the variance of the trials' effective weekly Sharpe ratios (``run_overfit_checks.py``)."""
    xs = [s for s in sharpes if s is not None and math.isfinite(s)]
    return statistics.variance(xs) if len(xs) > 1 else float("nan")
