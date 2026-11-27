"""S08-P12: VH-07's logic on synthetic data (docs/studies/VH07_PREREG.md and its two dated Changes entries; Juno's
reviews, rounds 1 to 3, "For the runner check"). No market data, no network."""

from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import math
import random
from decimal import Decimal
from statistics import NormalDist

import numpy as np
import pandas as pd
import pytest
from velocity_resources.stats.study_stats import holm

from velocity.engine.costs import Schedule, cost, minimum_always
from velocity.engine.fills import Side
from velocity.studies import stats, vh07
from velocity.studies.panel import costs_round_trip

FLAT_10 = minimum_always(Schedule(slippage_bps=Decimal("10"), stop_slippage_bps=Decimal("10"),
                                  min_slippage_ticks=Decimal("0")))
DAY = dt.date(2020, 3, 2)  # outside FINRA's TAF holiday


# ------------------------------------------------------------------------------------------------ hashes

def test_the_hash_texts_and_their_integer_reading_are_pinned() -> None:
    """Changes, first entry, item 6: UTF-8, fields joined by "|", b in decimal, int(hexdigest, 16)."""
    def h(text: str) -> int:
        return int(hashlib.sha256(text.encode("utf-8")).hexdigest(), 16)

    assert vh07.seed(7, "phase", 1) == h("VH07|7|phase|1")
    assert vh07.seed(999, "2019-01-04", 2) == h("VH07|999|2019-01-04|2")
    assert vh07.seed(0, "shuf", 199) == h("VH07|0|shuf|199")
    assert vh07.seed(12, "rr", 999) == h("VH07|12|rr|999")
    assert vh07.seed("null", "G", 3) == h("VH07|null|G|3") and vh07.seed("null2", "I", 0) == h("VH07|null2|I|0")
    assert vh07.phase(7, 1) == h("VH07|7|phase|1") % 5


def test_the_hashed_phases_put_44_books_at_0_3_and_39_at_1_4() -> None:
    """Juno's round 3 counted them: 83 of 1,000 books start slot 2 three weeks after slot 1."""
    pairs = [(vh07.phase(b, 1), vh07.phase(b, 2)) for b in range(vh07.BOOKS)]
    assert pairs.count((0, 3)) == 44 and pairs.count((1, 4)) == 39
    assert {u for p in pairs for u in p} == set(range(5))


# ------------------------------------------------------------------------------------------------ costs and sizing

def decimal_net(q: int, entry: str, exit_: str, bps: str, *, always: bool = True, day: dt.date = DAY) -> Decimal:
    sched = Schedule(slippage_bps=Decimal(bps), stop_slippage_bps=Decimal(bps), min_slippage_ticks=Decimal("0"))
    sched = minimum_always(sched) if always else sched
    b = cost(Side.BUY, q, Decimal(entry), day, sched)
    s = cost(Side.SELL, q, Decimal(exit_), day, sched)
    return (s.price * q - s.fees) - (b.price * q + b.fees)


def test_a_trade_s_net_is_the_engine_s_decimal_net_at_both_readings_and_both_commission_rules() -> None:
    rng = np.random.default_rng(3)
    for _ in range(400):
        q = int(rng.integers(1, 40))
        entry, exit_ = (f"{x:.2f}" for x in rng.uniform(3, 160, 2))
        for bps in ("10", "20"):
            for always in (True, False):
                got = vh07.trade_net(q, float(entry), float(exit_), float(bps), minimum_always=always)
                assert abs(float(got) - float(decimal_net(q, entry, exit_, bps, always=always))) < 1e-9


def test_a_known_trade_nets_7_79_usd() -> None:
    """10 shares, 10.00 to 11.00, 10 bps a side: 10 x (10.989 - 10.01) - $1 - $1 (fees under half a cent round to 0)."""
    assert float(vh07.trade_net(10, 10.0, 11.0, 10.0)) == pytest.approx(7.79, abs=1e-9)
    assert decimal_net(10, "10.00", "11.00", "10") == Decimal("7.79")
    # Inside the TAF holiday the sale pays no TAF; a 2,000-share sale shows it (0.000166 x 2,000 = $0.33).
    assert float(vh07.trade_net(2000, 10.0, 10.0, 10.0, taf=False) - vh07.trade_net(2000, 10.0, 10.0, 10.0)) == \
        pytest.approx(0.33, abs=1e-9)


def test_the_10k_look_is_vh_common_s_cost_rule_in_dollars() -> None:
    entry = np.array([12.34, 57.0, 151.2, 20_500.0])  # the last buys one share (at least one, VH_COMMON)
    exit_ = np.array([13.0, 55.5, 160.0, 19_000.0])
    q = np.maximum(np.floor(vh07.NOTIONAL_10K / entry), 1.0)
    net = vh07.trade_net(q, entry, exit_, 10.0, minimum_always=False)
    bw, bf, _ = vh07.fill(q, entry, 10.0, buy=True, minimum_always=False)
    ret = costs_round_trip(entry, exit_, pd.Series(pd.to_datetime(["2020-03-02"] * 4)))[1]
    assert np.allclose(net / (q * bw + bf), ret, rtol=0, atol=1e-12)


def decimal_q(close: str, atr: str, day: dt.date = DAY) -> int:
    """Risk._size's POSITION_CAP and PLANNED_LOSS for one position in a fresh $300 account, in Decimal."""
    c = Decimal(close)
    stop = max(c - 3 * Decimal(atr), Decimal(0))
    best = 0
    for q in range(1, 400):
        if q * c > 150:
            break
        loss = (q * (c - stop) + cost(Side.BUY, q, c, day, FLAT_10).total
                + cost(Side.SELL, q, stop, day, FLAT_10, stop=True).total)
        if loss <= 5:
            best = q
    return best


def test_d18_shares_are_the_decimal_sizing_on_a_grid() -> None:
    rng = np.random.default_rng(5)
    closes = [f"{x:.2f}" for x in rng.uniform(5, 160, 300)]
    atrs = [f"{x:.2f}" for x in rng.uniform(0.01, 3, 300)]
    got = vh07.d18_shares(np.array(closes, float), np.array(atrs, float))
    want = [decimal_q(c, a) for c, a in zip(closes, atrs)]
    assert got.tolist() == want and 0 < sum(want) and 0 in want


def test_every_reading_prices_the_q_sized_at_10_bps() -> None:
    """Changes, first entry, item 8: the 2x reading re-prices the same trades (Juno's runner review, P2-1, M26)."""
    rng = np.random.default_rng(8)
    close, atr = rng.uniform(5, 150, 4000), rng.uniform(0.02, 2.5, 4000)
    resized = vh07.d18_shares(close, atr, bps=vh07.SLIPPAGE_2X) != vh07.d18_shares(close, atr)
    assert resized.sum() >= 5  # signals whose q would change if the 2x reading were sized at 20 bps
    close, atr = close[resized], atr[resized]
    entry, exit_ = close * 1.01, close * rng.uniform(0.9, 1.1, len(close))
    got = vh07.price_signals(close, atr, entry, exit_)
    q = vh07.d18_shares(close, atr, bps=10.0).astype(float)
    assert np.array_equal(got["q"], q) and np.allclose(got["position"], q * entry, rtol=0, atol=1e-12)
    assert np.array_equal(got["net10"], vh07.trade_net(q, entry, exit_, 10.0))
    assert np.array_equal(got["net20"], vh07.trade_net(q, entry, exit_, 20.0))
    q20 = vh07.d18_shares(close, atr, bps=20.0).astype(float)
    assert np.all(got["net20"] != vh07.trade_net(q20, entry, exit_, 20.0))
    assert np.array_equal(got["net_cap"], vh07.trade_net(q, entry, exit_, 10.0, minimum_always=False))
    q10k = np.maximum(np.floor(10_000 / entry), 1.0)
    assert np.array_equal(got["net_10k"], vh07.trade_net(q10k, entry, exit_, 10.0, minimum_always=False))
    assert set(got) == {"q", "position", *vh07.READINGS.values(), *vh07.LOOKS.values()}


def test_d18_shares_known_answers() -> None:
    """$10 with ATR 0.10: 9 shares (planned loss $4.88; 10 would be $5.20). $20 with ATR 0.50: 1 share ($3.54; 2 would
    be $5.08). One share of a $200 stock is over $150; a stop 3 ATR below $5 at or under 0 loses the whole price."""
    got = vh07.d18_shares(np.array([10.0, 20.0, 200.0, 5.0, 7.5]), np.array([0.1, 0.5, 0.1, 2.0, 0.0]))
    assert got.tolist() == [9, 1, 0, 0, 20]
    assert decimal_q("10", "0.1") == 9 and decimal_q("20", "0.5") == 1 and decimal_q("7.5", "0") == 20


# ------------------------------------------------------------------------------------------------ signals

def test_signals_are_vh_common_s_week_end_closes_with_history_and_an_exit_or_nat() -> None:
    days = pd.bdate_range("2017-01-02", periods=300)
    g = pd.DataFrame({"security_id": "NYSE:T", "session": days, "open": np.arange(300) + 100.0,
                      "close": np.arange(300) + 100.5, "atr14": 1.0, "eligible": True})
    g.loc[260, "atr14"] = np.nan
    ends = {d for d in days if d.dayofweek == 4}
    rows = vh07.stock_signals(g, days[0], days[-1], ends)
    idx = [days.get_loc(r["session"]) for r in rows]
    assert idx[0] >= 251 and all(days[i].dayofweek == 4 for i in idx) and 260 not in idx
    first = rows[0]
    i = idx[0]
    assert first["entry_open"] == 100.0 + i + 1 and first["exit_open"] == 100.0 + i + 21
    assert first["exit_session"] == days[i + 21] and first["close"] == 100.5 + i
    assert pd.isna(rows[-1]["exit_session"]) and idx[-1] + 21 >= 300  # no bar 20 sessions after the entry
    # series_end is the series' last bar, whatever the signal span or the frame's index: the cause split under Signals
    # reads it (Juno's round 2, R2-P3-1, J11).
    assert all(r["series_end"] == days[-1] for r in rows)
    early = vh07.stock_signals(g.iloc[:290].set_axis(range(10, 300)), days[0], days[270], ends)
    assert early and max(r["session"] for r in early) <= days[270]
    assert all(r["series_end"] == days[289] != r["session"] for r in early)


def test_weeks_of_offers_each_week_s_q_1_signals_sorted_by_id_with_their_rows_and_ties_by_id_rank() -> None:
    """Juno's round 2, R2-P3-1 (J8 to J10), on a shuffled frame with q = 0 rows: a week's pick list is its signals
    with q >= 1 (q = 0 is never offered, :41), sorted by security id (:45), each with its own row; a week with none
    has an empty list; each row's tie is its security id's rank among the signals' ids (exits on one session in id
    order, :51-52). The want is rebuilt here row by row."""
    sessions = pd.bdate_range("2020-01-06", periods=80)
    fridays = [d for d in sessions if d.dayofweek == 4][:8]
    pool = ["NYSE:ZZ", "ARCA:BB", "NASDAQ:MM", "NYSE:AA", "NASDAQ:CC", "ARCA:YY", "NYSE:KK"]
    rng = np.random.default_rng(12)
    rows = []
    for w, day in enumerate(fridays[:7]):  # the 8th week has no signal at all
        i = sessions.get_loc(day)
        for sid in rng.choice(pool, size=int(rng.integers(3, len(pool) + 1)), replace=False):
            q = 0 if w == 5 else int(rng.choice([0, 0, 1, 2, 7]))  # week 5: every signal has q = 0
            rows.append({"security_id": str(sid), "session": day, "entry_session": sessions[i + 1],
                         "exit_session": sessions[i + 21], "q": q})
    sig = pd.DataFrame(rows).sample(frac=1.0, random_state=3).reset_index(drop=True)
    by_day = list(sig.groupby("session"))
    assert any(list(g["security_id"]) != sorted(g["security_id"]) for _, g in by_day)  # ids out of order
    assert any((g["q"] == 0).any() and (g["q"] > 0).any() for _, g in by_day)  # q = 0 beside tradable ones
    position = {d: n for n, d in enumerate(sessions)}

    def index(values: pd.Series) -> np.ndarray:
        return np.array([position[d] for d in pd.to_datetime(values)], dtype=np.int64)

    weeks, entry, exit_, tie = vh07.weeks_of(sig, [d.date() for d in fridays], index)
    assert entry.tolist() == [position[d] for d in sig["entry_session"]]
    assert exit_.tolist() == [position[d] for d in sig["exit_session"]]
    ids = sorted(set(sig["security_id"]))
    assert tie.tolist() == [ids.index(s) for s in sig["security_id"]]
    assert [(wk.close, wk.day) for wk in weeks] == [(position[d], d.date().isoformat()) for d in fridays]
    for wk, day in zip(weeks, fridays):
        want = sorted((r.security_id, r.Index) for r in sig.itertuples() if r.session == day and r.q >= 1)
        assert wk.ids == tuple(s for s, _ in want) and wk.rows == tuple(n for _, n in want)
    assert weeks[5].ids == weeks[7].ids == () and all(weeks[w].ids for w in (0, 1, 2, 3, 4, 6))


# ------------------------------------------------------------------------------------------------ books

def test_a_pick_skips_the_excluded_ids_in_security_id_order() -> None:
    ids = ("A", "B", "C", "D")
    assert [vh07._pick(ids, [], h) for h in range(4)] == [0, 1, 2, 3]
    assert [vh07._pick(ids, ["B"], h) for h in range(3)] == [0, 2, 3]
    assert [vh07._pick(ids, ["A", "C"], h) for h in range(2)] == [1, 3]
    assert vh07._pick(("A",), ["A"], 5) is None and vh07._pick(ids, ["Z"], 6) == 2


def weeks_with(ids_per_week: list[tuple[str, ...]], hold: int = vh07.HOLD):
    """5-session weeks, each id a signal entered at the next session and sold ``hold`` sessions later."""
    weeks, entry, exit_, tie, rows = [], [], [], [], 0
    universe = sorted({i for w in ids_per_week for i in w})
    for w, ids in enumerate(ids_per_week):
        close = 5 * w + 4
        mine = tuple(sorted(ids))
        weeks.append(vh07.Week(close, (dt.date(2020, 1, 3) + dt.timedelta(weeks=w)).isoformat(), mine,
                               tuple(range(rows, rows + len(mine)))))
        for i in mine:
            entry.append(close + 1)
            exit_.append(close + 1 + hold)
            tie.append(universe.index(i))
        rows += len(mine)
    return weeks, np.array(entry), np.array(exit_), np.array(tie)


def ids_of(weeks: list[vh07.Week]) -> dict[int, str]:
    return {row: i for wk in weeks for row, i in zip(wk.rows, wk.ids)}


def check_picks(bk: vh07.Books, weeks: list[vh07.Week], b: int) -> None:
    """Every entry of book b is the hashed pick among the week's ids less those the book holds at that close (an exit
    after the close) and the one slot 1 picked at it."""
    sid = ids_of(weeks)
    n = int(bk.n[b])
    for i in range(n):
        w, j = int(bk.week[b, i]), int(bk.slot[b, i])
        wk = weeks[w]
        excluded = [sid[int(bk.signal[b, o])] for o in range(n) if o != i and (
            (bk.slot[b, o] != j and bk.entry[b, o] <= wk.close < bk.exit_[b, o])  # the book holds it
            or (j == 2 and bk.slot[b, o] == 1 and bk.week[b, o] == w))]  # slot 1 picked it at this close
        at = vh07._pick(wk.ids, excluded, vh07.seed(b, wk.day, j))
        assert wk.rows[at] == bk.signal[b, i]
    same_close = [(sid[int(bk.signal[b, i])], sid[int(bk.signal[b, o])]) for i in range(n) for o in range(i + 1, n)
                  if bk.week[b, i] == bk.week[b, o]]
    assert all(x != y for x, y in same_close)


def test_books_buy_at_their_phase_hold_20_sessions_and_pick_by_the_hash() -> None:
    weeks, entry, exit_, tie = weeks_with([("A", "B", "C")] * 30)
    bk = vh07.build_books(weeks, entry, exit_, tie, n_books=40)
    for b in range(40):
        n = int(bk.n[b])
        for slot in (1, 2):
            w = bk.week[b, np.flatnonzero(bk.slot[b, :n] == slot)]
            assert w[0] == vh07.phase(b, slot) and np.all(np.diff(w) == 5)  # free again at the 5th close after
        check_picks(bk, weeks, b)


def test_a_slot_whose_exit_is_a_signal_close_buys_again_at_that_close() -> None:
    """"A slot is free at a signal close when its last trade's exit session is on or before that close" (:44): with
    19-session holds every exit is the close of the 4th week after the entry's (Juno's runner review, P3-1, M35)."""
    weeks, entry, exit_, tie = weeks_with([("A", "B", "C")] * 30, hold=19)
    closes = {wk.close for wk in weeks}
    assert all(x in closes for x in exit_.tolist() if x <= max(closes))
    bk = vh07.build_books(weeks, entry, exit_, tie, n_books=40)
    for b in range(40):
        n = int(bk.n[b])
        for slot in (1, 2):
            at = np.flatnonzero(bk.slot[b, :n] == slot)
            w = bk.week[b, at]
            assert w[0] == vh07.phase(b, slot) and len(w) > 4 and np.all(np.diff(w) == 4)
            assert np.all(bk.exit_[b, at[:-1]] == [weeks[int(x)].close for x in w[1:]])  # bought at its exit's close
        check_picks(bk, weeks, b)  # the other slot's stock that exits at this close is not held


def test_a_held_stock_is_never_bought_again_and_a_week_without_signals_waits() -> None:
    weeks, entry, exit_, tie = weeks_with([("A", "B")] + [("A",)] * 3 + [()] * 2 + [("A", "B")] * 10)
    bk = vh07.build_books(weeks, entry, exit_, tie, n_books=60)
    sid = ids_of(weeks)
    waited = 0
    for b in range(60):
        n = int(bk.n[b])
        ids = [sid[int(bk.signal[b, i])] for i in range(n)]
        for i in range(n):
            for o in range(n):
                if i != o and bk.entry[b, o] <= bk.entry[b, i] < bk.exit_[b, o]:
                    assert ids[i] != ids[o]
        assert not set(bk.week[b, :n].tolist()) & {4, 5}  # nothing to buy in the empty weeks
        waited += any(vh07.phase(b, s) in (4, 5) for s in (1, 2))
    assert waited  # some slots were due in the empty weeks and bought later


def test_an_exit_after_the_data_is_not_entered_and_is_counted() -> None:
    weeks, entry, exit_, tie = weeks_with([("A", "B")] * 12)
    full = vh07.build_books(weeks, entry, exit_, tie, n_books=30)
    cut = vh07.build_books(weeks, entry, exit_, tie, n_books=30, last_closed=5 * 8 + 4 + 21)
    assert full.dropped == 0 and cut.dropped > 0
    assert cut.exit_[cut.valid].max() <= 5 * 8 + 4 + 21 and cut.n.sum() < full.n.sum()


def test_the_null_books_trade_every_5_weeks_about_158_entries_a_book() -> None:
    bk = vh07.null_books(404, n_books=200)
    assert 158 <= bk.n.min() and bk.n.max() <= 162
    assert np.all(bk.exit_[bk.valid] - bk.entry[bk.valid] == vh07.HOLD)


# ------------------------------------------------------------------------------------------------ the pause

def one_book(trades: list[tuple[int, int, int, int]], week: list[int] | None = None) -> vh07.Books:
    """A book from (entry, exit, slot, tie), already in entry order."""
    e, x, s, t = (np.array([[tr[i] for tr in trades]]) for i in range(4))
    w = np.array([week or list(range(len(trades)))])
    return vh07.Books(np.array([0]), np.array([len(trades)]), e, x, s, w, t, np.arange(len(trades))[None, :])


def removed(book: vh07.Books, losses: list[bool], n: int = 3, k: int = 20) -> list[bool]:
    out, _ = vh07.pause(vh07.events(book), np.array([[losses]]), n, k, book.valid)
    return out[0, 0].tolist()


def test_three_losses_pause_entries_from_x_plus_1_to_x_plus_k() -> None:
    """Back-to-back one-slot trades: the 3rd loss exits at 30; entries at 30 (bought at that open, before the result)
    and 51 are kept, those at 31 and 50 removed."""
    trades = [(0, 10, 1, 0), (10, 20, 1, 0), (20, 30, 1, 0), (30, 31, 1, 0), (31, 40, 1, 0), (50, 60, 1, 0),
              (51, 61, 1, 0)]
    assert removed(one_book(trades), [True, True, True, False, False, False, False]) == \
        [False, False, False, False, True, True, False]


def test_the_streak_runs_over_the_trades_p_took_not_over_c() -> None:
    """After a trigger at 30 the removed entry at 35 lost; C would count it, P never sees it. Two more losses after
    the pause make 2, not 3: no second trigger, so the entry at 120 stays."""
    trades = [(0, 10, 1, 0), (10, 20, 1, 0), (20, 30, 1, 0), (35, 55, 1, 0), (60, 80, 1, 0), (80, 100, 1, 0),
              (120, 140, 1, 0)]
    assert removed(one_book(trades), [True, True, True, True, True, True, False]) == \
        [False, False, False, True, False, False, False]
    # As if the streak ran over C: 4 losses (incl. the removed one) then 2 more would trigger at 80 and remove 120.
    assert removed(one_book(trades[:3] + trades[4:]), [True, True, True, True, True, False]) == \
        [False, False, False, False, False, False]


def test_a_trigger_inside_a_pause_starts_a_new_window_from_its_own_session() -> None:
    """Slot 2's trades, entered before the first trigger, keep losing during the pause: the 3 losses exiting at 35,
    36, 37 trigger at 37, so the window runs to 57, past the first window's end at 50 (trigger at 30)."""
    trades = [(0, 10, 1, 0), (10, 20, 1, 0), (20, 30, 1, 0), (21, 35, 2, 1), (22, 36, 2, 1), (23, 37, 2, 1),
              (52, 70, 1, 0), (58, 75, 1, 0)]
    book = one_book(sorted(trades))
    order = sorted(trades)
    got = removed(book, [True] * 6 + [False, False])
    assert dict(zip(order, got))[(52, 70, 1, 0)] and not dict(zip(order, got))[(58, 75, 1, 0)]


def test_exits_on_one_session_count_in_security_id_order() -> None:
    """Two losses, then two exits at 30: a loss with the lower id first triggers; a win first resets."""
    base = [(0, 10, 1, 0), (10, 20, 1, 0)]
    later = [(31, 50, 1, 0)]
    for tie_loss, tie_win, want in ((1, 2, True), (2, 1, False)):
        trades = base + [(20, 30, 1, tie_loss), (21, 30, 2, tie_win)] + later
        assert removed(one_book(trades), [True, True, True, False, False])[-1] is want


def reference_pause(entry, exit_, tie, slot, losses, n, k) -> list[bool]:
    """A plain sequential reading of "The pause", for comparison."""
    ev = sorted([(2 * entry[i], 0, slot[i], i) for i in range(len(entry))] +
                [(2 * exit_[i] + 1, 1, tie[i], i) for i in range(len(entry))])
    streak, until, taken = 0, -1, [False] * len(entry)
    for time, kind, _, i in ev:
        if kind == 0:
            taken[i] = entry[i] > until
        elif taken[i]:
            streak = streak + 1 if losses[i] else 0
            if streak >= n:
                until, streak = exit_[i] + k, 0
    return [not t for t in taken]


def test_the_vectorised_pause_is_the_sequential_rule_on_random_books() -> None:
    weeks, entry, exit_, tie = weeks_with([("A", "B", "C")] * 60)
    bk = vh07.build_books(weeks, entry, exit_, tie, n_books=30)
    ev = vh07.events(bk)
    rng = np.random.default_rng(11)
    loss = rng.random((30, 7, bk.entry.shape[1])) < 0.6
    for n, k in ((3, 20), (2, 20), (3, 10)):
        got, _ = vh07.pause(ev, loss, n, k, bk.valid)
        for b in range(30):
            m = int(bk.n[b])
            for p in range(7):
                want = reference_pause(bk.entry[b, :m], bk.exit_[b, :m], bk.tie[b, :m], bk.slot[b, :m], loss[b, p, :m],
                                       n, k)
                assert got[b, p, :m].tolist() == want and not got[b, p, m:].any()


# ---------------------------------------------------------------------------------------- blocks and permutations

def null_schedule(u1: int, u2: int, weeks: int = 40) -> tuple[list[int], list[int], list[int]]:
    entries = sorted([(5 * w + 5, 1) for w in range(u1, weeks, 5)] + [(5 * w + 5, 2) for w in range(u2, weeks, 5)])
    return [e for e, _ in entries], [e + 20 for e, _ in entries], [s for _, s in entries]


@pytest.mark.parametrize("u1, u2", [(0, 3), (1, 4)])
def test_the_0_3_and_1_4_schedules_pair_at_10_sessions_with_one_single_in_each_slot(u1: int, u2: int) -> None:
    """Juno's round 2, R2-P3-1, and round 3: each slot-1 trade pairs with the slot-2 trade before it."""
    e, x, s = null_schedule(u1, u2)
    pairs, one, two = vh07.blocks(e, x, s)
    shared = [min(x[a], x[c]) - max(e[a], e[c]) for a, c in pairs]
    assert set(shared) == {10} and len(one) == 1 and len(two) == 1
    assert e[one[0]] == min(e[i] for i in range(len(e)) if s[i] == 1)  # the first slot-1 trade is left over
    assert [e[a] for a, _ in pairs] == sorted(e[a] for a, _ in pairs)  # in order of their slot-1 entry


@pytest.mark.parametrize("u1, u2", list(itertools.product(range(5), repeat=2)))
def test_every_pair_shares_the_most_sessions_its_offset_allows(u1: int, u2: int) -> None:
    """All 25 phase pairs (Juno's round 3): 20, 15 or 10 shared sessions, 20 - 5 min(d, 5 - d) for d = u2 - u1 mod 5."""
    d = (u2 - u1) % 5
    best = 20 - 5 * min(d, 5 - d)
    e, x, s = null_schedule(u1, u2)
    pairs, one, two = vh07.blocks(e, x, s)
    assert {min(x[a], x[c]) - max(e[a], e[c]) for a, c in pairs} == {best}
    left = one + two  # leftover singles never overlap each other
    assert all(min(x[a], x[c]) - max(e[a], e[c]) < 1 for a in one for c in two)
    assert len(pairs) * 2 + len(left) == len(e)


def test_the_permutations_follow_the_pinned_seeds_and_list_order() -> None:
    """One random.Random(SHA-256("VH07|b|shuf|m")) shuffles a copy of the pairs list, then the single slot-1 trades,
    then the single slot-2 trades; the i-th pair takes the i-th shuffled pair's results, each in its slot."""
    bk = vh07.null_books(60, n_books=12)
    perms = vh07.shuffle_perms(bk, 6)
    for b in range(12):
        n = int(bk.n[b])
        pairs, one, two = vh07.blocks(bk.entry[b, :n], bk.exit_[b, :n], bk.slot[b, :n])
        for m in range(6):
            rng = random.Random(vh07.seed(b, "shuf", m))
            p2, o2, t2 = list(pairs), list(one), list(two)
            rng.shuffle(p2)
            rng.shuffle(o2)
            rng.shuffle(t2)
            want = list(range(bk.entry.shape[1]))
            for (a1, a2), (c1, c2) in zip(pairs, p2):
                want[a1], want[a2] = c1, c2
            for a, c in zip(one + two, o2 + t2):
                want[a] = c
            assert perms[b, m].tolist() == want
            assert all(bk.slot[b, perms[b, m, i]] == bk.slot[b, i] for i in range(n))  # each result stays in its slot
    assert np.array_equal(perms, vh07.shuffle_perms(bk, 6))


def test_the_pairs_then_each_slot_s_singles_are_shuffled_in_that_order_by_one_generator() -> None:
    """With 2 pairs and 3 singles in each slot, every list draws (a list of one draws nothing), so the order of the
    three shuffles shows: pairs, then slot-1 singles, then slot-2 singles (Changes, first entry, item 1; Juno's
    runner review, P3-1, M21)."""
    trades = sorted([(e, e + 20, 1, 0) for e in (0, 25, 100, 200, 500)] + [(e, e + 20, 2, 1) for e in (5, 30, 300, 400,
                                                                                                         600)])
    book = one_book(trades)
    pairs, one, two = vh07.blocks(book.entry[0], book.exit_[0], book.slot[0])
    assert len(pairs) == 2 and len(one) == 3 and len(two) == 3
    perms = vh07.shuffle_perms(book, 40)
    orders = set()
    for m in range(40):
        rng = random.Random(vh07.seed(0, "shuf", m))
        lists = [list(pairs), list(one), list(two)]
        for x in lists:
            rng.shuffle(x)
        want = list(range(len(trades)))
        for (a1, a2), (c1, c2) in zip(pairs, lists[0]):
            want[a1], want[a2] = c1, c2
        for a, c in zip(one + two, lists[1] + lists[2]):
            want[a] = c
        assert perms[0, m].tolist() == want
        orders.add(tuple(want))
    assert len(orders) > 20  # the singles move: a test with one single per slot could not see the order


def all_block_orders(book: vh07.Books) -> np.ndarray:
    """Every block permutation of a one-book schedule."""
    n = int(book.n[0])
    pairs, one, two = vh07.blocks(book.entry[0, :n], book.exit_[0, :n], book.slot[0, :n])
    out = []
    for pp in itertools.permutations(pairs):
        for oo in itertools.permutations(one):
            for tt in itertools.permutations(two):
                perm = list(range(book.entry.shape[1]))
                for (a1, a2), (c1, c2) in zip(pairs, pp):
                    perm[a1], perm[a2] = c1, c2
                for a, c in zip(one + two, list(oo) + list(tt)):
                    perm[a] = c
                out.append(perm)
    return np.array([out], dtype=np.int32)


def small_book() -> vh07.Books:
    """Slot 1 at 0, 25, 50, 75; slot 2 at 10, 35, 60 (holds of 20): 3 pairs of 10 shared sessions and 1 single."""
    trades = sorted([(e, e + 20, 1, 0) for e in (0, 25, 50, 75)] + [(e, e + 20, 2, 1) for e in (10, 35, 60)])
    return one_book(trades, week=[i for i in range(len(trades))])


def test_the_centring_term_is_the_exact_mean_over_all_block_orders_and_centres_d() -> None:
    """Juno's round 2: on a book small enough to enumerate, c_b is the mean over every block order of
    (k'/n) S - X'; and, the blocks being exchangeable, the mean of d_b over the orders is c_b, so E[d^c] = 0."""
    book = small_book()
    perms = all_block_orders(book)
    assert perms.shape[1] == 6  # 3! orders of the pairs, the single fixed
    ev = vh07.events(book)
    r = np.array([[-5.0, -4.0, -3.0, -2.0, 6.0, -1.0, 2.0]])
    rv = vh07.PRIMARY
    k_prime, x_prime = vh07.centring(ev, book, r, perms, rv)
    s = r.sum()
    exact = []
    for perm in perms[0]:
        rp = r[:, perm]
        rem, _ = vh07.pause(ev, (rp < 0)[:, None, :], rv.n, rv.k, book.valid)
        k, x = rem[0, 0].sum(), rp[0][rem[0, 0]].sum()
        exact.append((k / 7) * s - x)
    c = (k_prime[0] / 7) * s - x_prime[0]
    assert c == pytest.approx(np.mean(exact), abs=1e-12)
    # d_b on each order of the same results: its mean over the orders is c_b, so d_b - c_b averages 0.
    d_b = []
    for perm in perms[0]:
        rd = vh07.read(book, ev, r[:, perm], perms, rv, 7)
        d_b.append(rd.d.sum())
        assert rd.c_bar == pytest.approx(c, abs=1e-12)  # c_b does not depend on which order is the real one
    assert np.mean(d_b) == pytest.approx(c, abs=1e-12)


# ------------------------------------------------------------------------------------------------ one reading

def test_a_reading_is_the_registered_d_and_e_and_d_c_is_d_shifted_with_the_same_se() -> None:
    weeks, entry, exit_, tie = weeks_with([("A", "B", "C")] * 50)
    bk = vh07.build_books(weeks, entry, exit_, tie, n_books=25)
    ev = vh07.events(bk)
    perms = vh07.shuffle_perms(bk, 5)
    rng = np.random.default_rng(2)
    r = np.where(bk.valid, rng.normal(-0.5, 3, bk.entry.shape), 0.0)
    x = vh07.read(bk, ev, r, perms, vh07.PRIMARY, 50)
    s_w, x_w = np.zeros((25, 50)), np.zeros((25, 50))
    for b in range(25):
        for i in range(int(bk.n[b])):
            s_w[b, bk.week[b, i]] += r[b, i]
            x_w[b, bk.week[b, i]] += r[b, i] if x.removed[b, i] else 0.0
    share = x.k / bk.n
    assert np.allclose(x.d, (share[:, None] * s_w - x_w).mean(axis=0))  # the unit: the week, means over the books
    assert np.allclose(x.e, (-x_w).mean(axis=0))
    assert np.allclose(x.dc, x.d - x.c_bar / 50) and x.k.sum() > 0
    a, b_ = stats.ewc_test(x.d.tolist()), stats.ewc_test(x.dc.tolist())
    assert a.se == pytest.approx(b_.se, rel=1e-9) and b_.mean == pytest.approx(a.mean - x.c_bar / 50)
    assert (b_.hi - b_.lo) == pytest.approx(a.hi - a.lo, rel=1e-9)


def test_the_vectorised_ewc_is_stats_ewc_test() -> None:
    rng = np.random.default_rng(9)
    x = rng.normal(0.1, 1, (5, 120)) + np.cumsum(rng.normal(0, 0.2, (5, 120)), axis=1)
    for b in (stats.ewc_df(120), 16, 8, 1):
        mean, se, t = vh07.ewc_t(x, b)
        for i in range(5):
            ref = stats.ewc_test(x[i].tolist(), df=b)
            assert mean[i] == pytest.approx(ref.mean, rel=1e-12) and se[i] == pytest.approx(ref.se, rel=1e-9)
            assert bool(vh07.passes(mean[i], se[i], b)) == (ref.mean > 0 and ref.lo > 0)
    _, se, t = vh07.ewc_t(np.ones((1, 30)), 4)
    assert se[0] == 0 and t[0] == np.inf


# ------------------------------------------------------------------------------------------------ the bars

def test_pass_and_kill_every_branch() -> None:
    """Changes, first entry, item 3: a test for each branch."""
    good, weak, bad = (1.0, 0.2), (1.0, -0.2), (-0.1, -1.0)
    assert vh07.judge(vh07.Bars(good, good, good, good)) == "PASS"
    assert vh07.judge(vh07.Bars(bad, good, good, good)) == "FAIL"  # mean d^c <= 0
    assert vh07.judge(vh07.Bars((0.0, -1.0), good, good, good)) == "FAIL"
    assert vh07.judge(vh07.Bars(good, (0.0, -1.0), good, good)) == "FAIL"  # mean e <= 0: no better than not pausing
    assert vh07.judge(vh07.Bars(good, good, weak, good)).startswith("INCONCLUSIVE (PASS at 10 bps only")
    assert vh07.judge(vh07.Bars(good, good, good, bad)).startswith("INCONCLUSIVE (PASS at 10 bps only")
    assert vh07.judge(vh07.Bars(weak, good, good, good)) == "INCONCLUSIVE"
    assert vh07.judge(vh07.Bars(good, weak, good, good)) == "INCONCLUSIVE"
    assert vh07.judge(vh07.Bars(good, good, good, good), capped=True).startswith("INCONCLUSIVE (the null guard")
    assert vh07.judge(vh07.Bars(good, good, good, good), holm_p=0.051).startswith("INCONCLUSIVE (Holm")
    assert vh07.judge(vh07.Bars(good, good, good, good), holm_p=0.049) == "PASS"
    assert vh07.judge(vh07.Bars(bad, good, good, good), capped=True) == "FAIL"


def test_the_bands_at_1000_paths() -> None:
    lo, hi = vh07.size_band(1000)
    assert round(lo, 4) == 0.0362 and round(hi, 4) == 0.0638 and round(vh07.rule_cap(1000), 4) == 0.0349
    assert vh07.b_steps(404) == [22, 16, 11, 8] and vh07.b_steps(60) == [6] and vh07.b_steps(200) == [14, 11, 8]


# ------------------------------------------------------------------------------------------------ the null guard

W = 60


def base_noise(model: str, round_: str, weeks: int) -> tuple[np.ndarray, float]:
    rng = np.random.default_rng(vh07.seed("test", model, round_) % 2**32)
    base = rng.normal(0, 1, weeks)
    base -= base.mean()
    return base, float(vh07.ewc_t(base[None, :], vh07.ewc_df(weeks))[1][0])


def series(model: str, round_: str, *, mean_t: float = 0.0, spread: float = 1.0, paths: int = 400, weeks: int = W,
           rule: float = 0.0) -> vh07.NullSeries:
    """Synthetic paths with known t's at B = ewc_df(weeks): every path shares one zero-mean noise pattern, so every
    path has the same EWC se and its t is its mean over that se. The t's are normal scores with mean ``mean_t`` and sd
    ``spread``. ``rule``: that share of paths passes the whole PASS rule (t of d^c at mean_t + 3, e and d^c at 20 bps
    at 9), each with a mirror path at mean_t - 3, so the mean t stays ``mean_t``; e fails on every other path."""
    base, se = base_noise(model, round_, weeks)
    z = np.array([NormalDist().inv_cdf((i + 0.5) / paths) for i in range(paths)])
    t = mean_t + spread * (z - z.mean()) / z.std(ddof=1)
    good = np.zeros(paths, bool)
    for j in range(int(round(rule * paths))):
        i = paths // 2 - 1 - j
        t[i], t[paths - 1 - i], good[i] = mean_t + 3.0, mean_t - 3.0, True
    dc = base[None, :] + (t * se)[:, None]
    e = base[None, :] + np.where(good, 9.0, -3.0)[:, None] * se
    d20 = np.where(good[:, None], base[None, :] + 9.0 * se, dc)
    return vh07.NullSeries(model, round_, dc, d20, e, e, dc - 0.4 * se, np.full(paths, 0.14))


class Fake:
    """``series`` for ``guard``: the paths each (round, model) gives, and the calls made."""

    def __init__(self, table: dict[tuple[str, str], vh07.NullSeries]) -> None:
        self.table, self.calls = table, []

    def __call__(self, round_: str, model: str) -> vh07.NullSeries:
        self.calls.append((round_, model))
        return self.table[(round_, model)]


def test_check_1_is_one_sided_it_passes_far_below_and_fails_just_above_2_mc_se() -> None:
    mc = 1.0 / math.sqrt(400)
    below = vh07.model_check(series("G", "null", mean_t=-3 * mc), 0.0, [vh07.ewc_df(W)])
    assert below.check1 and below.against  # a lean against the pause: lost power, reported (R3-P3-1)
    edge = vh07.model_check(series("G", "null", mean_t=1.9 * mc), 0.0, [vh07.ewc_df(W)])
    above = vh07.model_check(series("G", "null", mean_t=2.1 * mc), 0.0, [vh07.ewc_df(W)])
    assert edge.check1 and not edge.against and not above.check1
    assert above.mc_se == pytest.approx(above.sd_t / 20) and above.mean_t == pytest.approx(2.1 * mc, rel=1e-6)


def test_no_failure_no_fallback_one_round_and_b_from_ewc_df() -> None:
    fake = Fake({("null", m): series(m, "null") for m in vh07.NULL_MODELS})
    g = vh07.guard(fake, W)
    assert fake.calls == [("null", "G"), ("null", "I")] and len(g.rounds) == 1
    assert g.lift == 0.0 and g.b == vh07.ewc_df(W) and not g.capped and g.why == ""


def test_check_1_failing_subtracts_l_runs_null2_once_with_l_and_never_again() -> None:
    mc = 1.0 / math.sqrt(400)
    table = {("null", "G"): series("G", "null", mean_t=4 * mc), ("null", "I"): series("I", "null"),
             ("null2", "G"): series("G", "null2", mean_t=8 * mc), ("null2", "I"): series("I", "null2")}
    lean = float(table[("null", "G")].dc10.mean())
    assert lean > 0
    fake = Fake(table)
    g = vh07.guard(fake, W)
    assert fake.calls == [("null", "G"), ("null", "I"), ("null2", "G"), ("null2", "I")]  # no third round
    assert g.lift == pytest.approx(lean) and len(g.rounds) == 2
    assert all(c.lift == pytest.approx(lean) for c in g.rounds[1].values())  # L applied on the null2 paths
    assert g.rounds[1]["G"].lean == pytest.approx(float(table[("null2", "G")].dc10.mean()) - lean)
    # On the null2 paths G's mean t, after L, is still above +2 MC SE: VH-07 is capped, with no second subtraction.
    assert g.rounds[1]["G"].mean_t > 2 * g.rounds[1]["G"].mc_se
    assert g.capped and "check 1 fails again" in g.why


def test_l_is_the_larger_lean_when_both_fail_and_the_rerun_can_pass() -> None:
    mc = 1.0 / math.sqrt(400)
    table = {("null", "G"): series("G", "null", mean_t=3 * mc), ("null", "I"): series("I", "null", mean_t=6 * mc),
             ("null2", "G"): series("G", "null2"), ("null2", "I"): series("I", "null2")}
    g = vh07.guard(Fake(table), W)
    assert g.lift == pytest.approx(max(float(table[("null", m)].dc10.mean()) for m in vh07.NULL_MODELS))
    assert g.lift == pytest.approx(float(table[("null", "I")].dc10.mean()))
    assert not g.capped and g.b == vh07.ewc_df(W)  # L only moves d^c against the pause: the rerun passes


def test_l_is_0_when_the_failing_model_s_dollar_lean_is_not_positive() -> None:
    """A mean t above +2 MC SE with a dollar lean at or below 0 (high-volatility paths weigh more in dollars)."""
    base, se = base_noise("G", "null", W)
    quiet = base[None, :] + np.full((380, 1), 0.5 * se)  # t = +0.5
    loud = 100 * base[None, :] + np.full((20, 1), -100 * se)  # t = -1, in dollars 200 times a quiet path's mean
    dc = np.vstack([quiet, loud])
    bad = vh07.NullSeries("G", "null", dc, dc, -dc, -dc, dc, np.full(400, 0.14))
    check = vh07.model_check(bad, 0.0, [vh07.ewc_df(W)])
    assert not check.check1 and check.mean_t == pytest.approx((380 * 0.5 - 20) / 400) and check.lean < 0
    table = {("null", "G"): bad, ("null", "I"): series("I", "null"), ("null2", "G"): series("G", "null2"),
             ("null2", "I"): series("I", "null2")}
    g = vh07.guard(Fake(table), W)
    assert g.lift == 0.0 and len(g.rounds) == 2 and not g.capped


def test_b_steps_down_until_both_models_pass_checks_2_and_3_and_caps_when_none_does() -> None:
    w = 404
    b0 = vh07.ewc_df(w)
    wide = series("G", "null", spread=1.2, weeks=w)  # a size above 6.4% at B = 22; smaller B, larger t critical
    sizes = vh07.model_check(wide, 0.0, vh07.b_steps(w)).size
    assert sizes[b0] > vh07.size_band(400)[1]
    g = vh07.guard(Fake({("null", "G"): wide, ("null", "I"): series("I", "null", weeks=w)}), w)
    assert g.b == next(b for b in vh07.b_steps(w) if sizes[b] <= vh07.size_band(400)[1]) and g.b < b0
    assert not g.capped and len(g.rounds) == 1
    rule = series("I", "null", rule=0.06, weeks=w)  # 6% of paths pass the whole rule at every B: check 3 fails
    g = vh07.guard(Fake({("null", "G"): series("G", "null", weeks=w), ("null", "I"): rule}), w)
    assert g.capped and g.b == vh07.b_steps(w)[-1] and "no B" in g.why


def test_after_the_check_1_fallback_the_b_step_down_reads_the_null2_paths() -> None:
    """Juno's round 3: when check 1 fails with check 3 failing too in round 1, the fallback runs first; checks 2 and
    3 then keep their B step-down on the null2 paths, and "still fail" means check 1 fails there or no B passes."""
    mc = 1.0 / math.sqrt(400)
    table = {("null", "G"): series("G", "null", mean_t=4 * mc, rule=0.08), ("null", "I"): series("I", "null"),
             ("null2", "G"): series("G", "null2"), ("null2", "I"): series("I", "null2")}
    g = vh07.guard(Fake(table), W)
    assert not g.rounds[0]["G"].check3(vh07.ewc_df(W)) and len(g.rounds) == 2
    assert not g.capped and g.b == vh07.ewc_df(W)
    table[("null2", "I")] = series("I", "null2", rule=0.08)
    g = vh07.guard(Fake(table), W)
    assert g.capped and "no B" in g.why and "check 1" not in g.why


def test_a_size_below_the_band_is_reported_as_lost_power_and_never_loosens_b() -> None:
    narrow = series("G", "null", spread=0.6)
    fair = series("I", "null", spread=1.25)  # normal t's with t(6)'s 5% tails at B = 6: 2.447 / 1.25 = 1.96
    assert vh07.size_band(400)[0] <= vh07.model_check(fair, 0.0, [vh07.ewc_df(W)]).size[vh07.ewc_df(W)]
    g = vh07.guard(Fake({("null", "G"): narrow, ("null", "I"): fair}), W)
    assert g.b == vh07.ewc_df(W) and g.lost_power == ["G"] and not g.capped


def test_check_3_reads_e_and_d_c_at_20_bps_and_the_lean_reads_d_c_at_10_bps() -> None:
    """Juno's runner review, P3-1: M20 (check 3 with e at 10 bps for e at 20) and M37 (the lean at 20 bps). The 20 bps
    series differ from the 10 bps ones here, as the helper's do not."""
    s = series("G", "null", rule=0.10)
    assert vh07.model_check(s, 0.0, [vh07.ewc_df(W)]).rule[vh07.ewc_df(W)] == pytest.approx(0.10)
    e20_fails = vh07.NullSeries("G", "null", s.dc10, s.dc20, s.e10, s.e10 - 1e3, s.d10, s.removed)
    dc20_fails = vh07.NullSeries("G", "null", s.dc10, s.dc20 - 1e3, s.e10, s.e20, s.d10, s.removed)
    for bad in (e20_fails, dc20_fails):
        c = vh07.model_check(bad, 0.0, [vh07.ewc_df(W)])
        assert c.rule[vh07.ewc_df(W)] == 0.0 and c.size == vh07.model_check(s, 0.0, [vh07.ewc_df(W)]).size
    mc = 1.0 / math.sqrt(400)
    lean = series("G", "null", mean_t=4 * mc)  # check 1 fails: the fallback reads its lean
    shifted = vh07.NullSeries("G", "null", lean.dc10, lean.dc10 + 7.0, lean.e10, lean.e20, lean.d10, lean.removed)
    c = vh07.model_check(shifted, 0.25, [vh07.ewc_df(W)])
    assert c.lean == pytest.approx(float(lean.dc10.mean()) - 0.25)
    table = {("null", "G"): shifted, ("null", "I"): series("I", "null"), ("null2", "G"): series("G", "null2"),
             ("null2", "I"): series("I", "null2")}
    g = vh07.guard(Fake(table), W)
    assert g.lift == pytest.approx(float(lean.dc10.mean())) and g.lift != pytest.approx(float(shifted.dc20.mean()))


T975 = {22: 2.073873, 16: 2.119905, 11: 2.200985, 8: 2.306004}  # Student's t, 0.975 quantile (printed tables)


def test_check_2_s_size_at_each_b_uses_that_b_s_critical_value() -> None:
    """The size at B is the share of |t at B| above t(0.975, B), from a fixed table here, not from the code under
    test (Juno's runner review, P3-1, M25: the critical value of B = 22 at every B)."""
    w = 404
    s = series("G", "null", spread=1.2, weeks=w)
    got = vh07.model_check(s, 0.0, vh07.b_steps(w)).size
    assert sorted(got) == sorted(T975)
    means = s.dc10.mean(axis=1)
    mutant = {}
    for b, crit in T975.items():
        se = stats.ewc_test(s.dc10[0].tolist(), df=b).se  # every path shares one noise pattern, so one se at each B
        t = np.abs(means) / se
        assert got[b] == pytest.approx(float(np.mean(t > crit)), abs=1e-12)
        mutant[b] = float(np.mean(t > T975[22]))
    assert any(mutant[b] != got[b] for b in (16, 11, 8))  # the test sees a critical value read at the wrong B


# ------------------------------------------------------------------------------------------------ the verdict's wiring

def reading(v: vh07.Variant, dc: np.ndarray, e: np.ndarray) -> vh07.Reading:
    """A Reading carrying only what ``decide`` reads: d^c and e (d = d^c here)."""
    z = np.zeros(2)
    return vh07.Reading(v, np.asarray(dc, float), np.asarray(dc, float), np.asarray(e, float), 0.0, z, z, z, z, z, z, z,
                        np.zeros((2, 1), bool))


def at_t(t: float, b: int, weeks: int = W, shift: float = 0.0) -> np.ndarray:
    """A weekly series whose EWC t at B is ``t`` before ``shift`` is added: one zero-mean noise pattern, moved."""
    base, _ = base_noise("decide", str(b), weeks)
    return base + t * stats.ewc_test(base.tolist(), df=b).se + shift


def all_readings(dc: dict[str, np.ndarray], e: np.ndarray) -> dict[tuple[str, str], vh07.Reading]:
    """Every variant at both readings, and the primary at the looks: d^c per variant name, one e for all."""
    out = {(v.name, r): reading(v, dc[v.name], e) for v in vh07.VARIANTS for r in vh07.READINGS}
    out.update({(vh07.PRIMARY.name, r): reading(vh07.PRIMARY, dc[vh07.PRIMARY.name], e) for r in vh07.LOOKS})
    return out


def a_guard(lift: float, b: int, capped: bool) -> vh07.Guard:
    return vh07.Guard(({},), lift, b, capped, "capped for the test" if capped else "", (b,))


def test_decide_applies_the_guard_s_l_b_and_cap_to_every_variant_and_reading() -> None:
    """Juno's runner review, P2-1: M7 (L only on the primary), M8 (e not at the guard's B), M9 (the secondaries
    ignore the cap). A capped guard with L > 0 and B = 4, not ewc_df(60) = 6."""
    lift, b = 0.3, 4
    assert b != vh07.ewc_df(W)
    strong = at_t(12.0, b, shift=lift)  # t = 12 at B = 4 once L is subtracted
    readings = all_readings({v.name: strong + 0.01 * i for i, v in enumerate(vh07.VARIANTS)}, at_t(12.0, b))
    capped = vh07.decide(readings, a_guard(lift, b, True))
    assert capped.b == b and capped.lift == lift and capped.capped
    for (name, r), x in readings.items():
        dc, e = capped.tests[(name, r)]
        assert np.allclose(dc.values, x.dc - (lift if r in vh07.LIFTED else 0.0), rtol=0, atol=1e-15)
        assert np.array_equal(e.values, x.e)  # e is never shifted
        assert dc.test.df == b and e.test.df == b
    assert set(vh07.LIFTED) == {*vh07.READINGS, "1%-cap rule, 10 bps"}
    assert np.array_equal(capped.tests[(vh07.PRIMARY.name, "$10,000 a trade, 10 bps")][0].values, strong)
    assert all(w.startswith("INCONCLUSIVE (the null guard") for w in capped.words.values())
    assert set(capped.words) == {v.name for v in vh07.VARIANTS}
    free = vh07.decide(readings, a_guard(lift, b, False))
    assert all(w == "PASS" for w in free.words.values())
    # Holm reads the secondaries' p of d^c after L: without L each p would be smaller.
    ps = [free.tests[(v.name, "10 bps")][0].test.p_two_sided for v in vh07.SECONDARIES]
    assert free.holm == pytest.approx(holm(ps))
    raw = [stats.ewc_test(readings[(v.name, "10 bps")].dc.tolist(), df=b).p_two_sided for v in vh07.SECONDARIES]
    assert all(r < p for r, p in zip(raw, ps))


def test_decide_lets_holm_gate_a_secondary_and_the_design_run_reads_b_from_w() -> None:
    """Changes, first entry, item 9 (M19): two secondaries with raw p 0.040 and 0.045 each pass their own bars, and
    Holm makes both 0.08. With no guard (the design run): B = ewc_df(W), L = 0, no cap."""
    b = vh07.ewc_df(W)
    strong = at_t(12.0, b)
    dc = {vh07.PRIMARY.name: strong}
    for v, p in zip(vh07.SECONDARIES, (0.040, 0.045)):
        dc[v.name] = at_t(stats.t_ppf(1 - p / 2, b), b)
    readings = all_readings(dc, strong)
    for (name, r), x in readings.items():
        readings[(name, r)] = x if r == "10 bps" else reading(x.variant, strong, strong)  # 20 bps passes outright
    got = vh07.decide(readings, None)
    assert got.b == b and got.lift == 0.0 and not got.capped
    raw = [got.tests[(v.name, "10 bps")][0].test.p_two_sided for v in vh07.SECONDARIES]
    assert raw == pytest.approx([0.040, 0.045], abs=1e-6) and got.holm == pytest.approx([0.08, 0.08], abs=1e-5)
    for v in vh07.SECONDARIES:
        assert vh07.judge(vh07.Bars(*(t.bar for t in (*got.tests[(v.name, "10 bps")],
                                                      *got.tests[(v.name, "20 bps")])))) == "PASS"  # alone, it passes
        assert got.words[v.name].startswith("INCONCLUSIVE (Holm-adjusted p 0.080")
    assert got.words[vh07.PRIMARY.name] == "PASS"  # the primary has no Holm step


def test_the_trial_count_is_the_registered_count_plus_vh07_s_three() -> None:
    """VH07_PREREG :104 and the first entry's item 4: 16 once VH-07 has run (Juno's runner review, P3-5)."""
    assert vh07.TRIALS_OWN == 3 and vh07.trial_count(13) == 16 and vh07.trial_count(20) == 23


# ------------------------------------------------------------------------------------------------ the null models

def test_the_null_paths_are_seeded_by_model_round_and_path() -> None:
    bk = vh07.null_books(30, n_books=8)
    a10, a20 = vh07.null_results("G", "null", 3, bk)
    b10, _ = vh07.null_results("G", "null", 3, bk)
    assert np.array_equal(a10, b10)
    assert not np.array_equal(a10, vh07.null_results("G", "null2", 3, bk)[0])
    assert not np.array_equal(a10, vh07.null_results("I", "null", 3, bk)[0])
    assert not np.array_equal(a10, vh07.null_results("G", "null", 4, bk)[0])
    v = (a10 - a20)[bk.valid] / (2 * (vh07.SLIPPAGE_2X - vh07.SLIPPAGE) / 10_000)  # 20 bps costs 2 x 10 bps more on V
    assert v.min() >= 40 and v.max() <= 150 and np.all(a10[~bk.valid] == 0)
    with pytest.raises(ValueError, match="G and I"):
        vh07.null_market("X", np.random.default_rng(0), 5)


def test_the_null_market_has_the_pinned_mean_and_volatility() -> None:
    rng = np.random.default_rng(vh07.seed("test", "I"))
    i = vh07.null_market("I", rng, 200_000)
    assert i.mean() == pytest.approx(0.0004, abs=0.0001) and i.std() == pytest.approx(0.012, rel=0.01)
    g = vh07.null_market("G", np.random.default_rng(vh07.seed("test", "G")), 200_000)
    assert g.mean() == pytest.approx(0.0004, abs=0.0002) and g.std() == pytest.approx(0.012, rel=0.15)
    sq = (g - g.mean()) ** 2
    assert np.corrcoef(sq[:-1], sq[1:])[0, 1] > 0.05  # volatility clusters (GARCH); model I's do not
    sq_i = (i - i.mean()) ** 2
    assert abs(np.corrcoef(sq_i[:-1], sq_i[1:])[0, 1]) < 0.01


def test_null_series_reads_each_path_through_the_real_code_and_workers_change_nothing() -> None:
    bk = vh07.null_books(40, n_books=10)
    perms = vh07.shuffle_perms(bk, 3)
    one = vh07.null_series("I", "null", bk, perms, 40, paths=4)
    two = vh07.null_series("I", "null", bk, perms, 40, paths=4, workers=2)
    for name in ("dc10", "dc20", "e10", "e20", "d10", "removed"):
        assert np.array_equal(getattr(one, name), getattr(two, name))
    ev = vh07.events(bk)
    r10, _ = vh07.null_results("I", "null", 2, bk)
    x = vh07.read(bk, ev, r10, perms, vh07.PRIMARY, 40)
    assert np.allclose(one.dc10[2], x.dc) and np.allclose(one.d10[2], x.d) and np.allclose(one.e10[2], x.e)
    assert one.dc10.shape == (4, 40) and 0 < one.removed.mean() < 0.5


# ------------------------------------------------------------------------------------------------ the descriptive looks

def test_random_removal_draws_are_reproducible_from_their_seeds() -> None:
    weeks, entry, exit_, tie = weeks_with([("A", "B", "C")] * 40)
    bk = vh07.build_books(weeks, entry, exit_, tie, n_books=6)
    rng = np.random.default_rng(4)
    r = np.where(bk.valid, rng.normal(-0.3, 2, bk.entry.shape), 0.0)
    rem = np.zeros_like(bk.valid)
    rem[:, 2:5] = True
    rem &= bk.valid
    a = vh07.removal_percentile(bk, r, rem, draws=50)
    assert np.array_equal(a, vh07.removal_percentile(bk, r, rem, draws=50))
    n, k = int(bk.n[1]), int(rem[1].sum())
    gains = [-r[1, random.Random(vh07.seed(1, "rr", d)).sample(range(n), k)].sum() for d in range(50)]
    mine = -r[1, :n][rem[1, :n]].sum()
    assert a[1] == pytest.approx(100 * (sum(g < mine - 1e-9 for g in gains) +
                                        0.5 * sum(abs(g - mine) <= 1e-9 for g in gains)) / 50)
    none = vh07.removal_percentile(bk, r, np.zeros_like(rem), draws=20)
    assert np.all(none == 50.0)  # k = 0: every draw removes nothing, a tie


def test_as_built_blocks_entries_inside_its_own_pauses_and_refills_sooner_than_p() -> None:
    weeks, entry, exit_, tie = weeks_with([("A", "B", "C")] * 40)
    net = np.full(len(entry), -1.0)  # every trade loses: each 3rd exit of the trades taken pauses 20 sessions
    plain = vh07.build_books(weeks, entry, exit_, tie, n_books=10)
    built = vh07.build_books(weeks, entry, exit_, tie, n_books=10, pause=(vh07.PRIMARY, net))
    for b in range(10):
        n = int(built.n[b])
        order = sorted(range(n), key=lambda i: (built.exit_[b, i], built.tie[b, i]))
        triggers = [int(built.exit_[b, i]) for c, i in enumerate(order, 1) if c % 3 == 0]
        assert triggers and not any(x < built.entry[b, i] <= x + 20 for x in triggers for i in range(n))
    rem, _ = vh07.pause(vh07.events(plain), plain.take(net)[:, None, :] < 0, 3, 20, plain.valid)
    kept = plain.n - rem[:, 0].sum(axis=1)
    assert np.all(built.n < plain.n) and built.n.sum() > kept.sum()  # the refill buys sooner than P's cash slot


def test_moments_and_the_weekly_sharpe_ratio() -> None:
    x = np.array([1.0, 2.0, 3.0, 4.0, 10.0])
    skew, kurt = vh07.moments(x)
    dev = x - x.mean()
    assert skew == pytest.approx((dev ** 3).mean() / (dev ** 2).mean() ** 1.5)
    assert kurt == pytest.approx((dev ** 4).mean() / (dev ** 2).mean() ** 2) and vh07.moments(np.ones(4)) == (0.0, 3.0)
    rng = np.random.default_rng(1)
    v = rng.normal(0.1, 1, 200)
    ref = stats.ewc_test(v.tolist(), df=12)
    assert vh07.weekly_sharpe(v, 12) == pytest.approx(ref.mean / (ref.se * math.sqrt(200)))
    assert 0 <= vh07.dsr(v, 12, 16, 1 / 199) <= 1
