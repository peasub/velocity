"""S13-P07 F2: the spread rule SPR on new entries (ADR-020; ``velocity.risk.spread``; design
``docs/designs/S13-P07_F2_F3_DESIGN_2026-12-09.md`` §2). Built to Juno's acceptance list S1-S14
(``docs/reviews/S13-P07_JUNO_DESIGN_REVIEW_2026-12-09.md``), her round 2's R2-1 (d), R2-3 and R2-4
(``docs/reviews/S13-P07_JUNO_ROUND2_2026-12-10.md``), her F2 diff check's D-1 and D-2
(``docs/reviews/S13-P07_JUNO_F2_DIFFCHECK_2026-12-10.md``) and Remy's O-1 test 12
(``docs/reviews/S13-P07_REMY_O1_SIGNOFF_2026-12-10.md``). Map, design test -> Juno: 1 S1, 2 S2, 3 S3, 4 S4, 5 S5 and
S6, 6 S7, 7 S8, 8 S9, 9 S10, 10 S11; S12 and S13 here too; S14 (design test 11) is in ``test_risk_s12p07.py``; 12 is
O-1's; 13 is R2-1 (d).

Known answers are computed in Decimal inside the tests, never through ``Risk._size``. Every fixture's decision session
is 2026-09-04 (``DAY``), outside FINRA's 2026 fee holiday, so the TAF is charged on every sale (D-1). Fakes and
temporary files only: nothing connects to anything, nothing is sent.
"""

from __future__ import annotations

import ast
import dataclasses
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal as D, localcontext
from pathlib import Path
from typing import Any, Callable, Sequence

import pytest

from test_risk_engine import (AAA, BBB, BIG, CAL, CLOSES, DAY, HASH, HISTORY, LOADED, PAPER_ACCOUNT, PAPER_LIMITS,
                              SID, US, WHY, Account, ExposureCash, Fixed, Runs, buy, candidate, clock_at, codes, flat,
                              last_review, opened, risk, sell)
from test_s13_p07_confirm import AAA_CON, Prices, Swap, a_read
from velocity.data.bars import Bar, make_bar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.costs import TAF_HOLIDAY, Schedule, cost, minimum_always, tick, with_slippage
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.view import LookAheadError, MarketView, ResearchView
from velocity.ledger import AppendLog
from velocity.ledger.halt_file import HaltFile
from velocity.ledger.reads import READ_KIND
from velocity.orchestrator import Action, Leg, Proposal
from velocity.reporting.alerts import Alerts
from velocity.risk import engine as engine_module
from velocity.risk import spread
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.engine import Risk
from velocity.risk.halts import HaltBook, Policy
from velocity.risk.stop_price import References

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
WINDOW = spread.window(DAY, CAL.is_session)  # the 21 sessions ending at the decision session
NEXT = CAL.next_session(DAY)
CLOSE, OPEN_NEXT = CAL.close_utc(DAY), CAL.open_utc(NEXT)
Row = tuple[str, str, str]  # (high, low, close)
NOISY = [("101", "99", "101") if i % 2 == 0 else ("103", "97", "103") for i in range(21)]  # test 12: w 1 and 3
assert not TAF_HOLIDAY[0] <= DAY <= TAF_HOLIDAY[1]  # D-1: every pinned total charges the TAF


def p28(f: Callable[[], D]) -> D:
    """``f()`` in a Decimal context of precision 28, the estimator's own (design SPR-0)."""
    with localcontext() as ctx:
        ctx.prec = 28
        return f()


def cents(x: D) -> D:
    return x.quantize(D("0.01"), ROUND_HALF_UP)


# ------------------------------------------------------------------------------------------------ bars and stores


def bar(sid: str, day: dt.date, h: str, l: str, c: str, *, o: str | None = None, known: dt.datetime = LOADED,
        quality: str = "OK") -> Bar:
    b = make_bar(sid, sid.split(":")[1], day, o or c, h, l, c, 10**6, "test", known)
    return b if quality == "OK" else b.with_quality(quality)


def ranged(sid: str, rows: Sequence[Row] | Row, *, opens: dict[int, str] | None = None,
           known: dt.datetime = LOADED) -> list[Bar]:
    """``sid``'s bars on every ``HISTORY`` session: the ``WINDOW`` sessions take ``rows`` in order (a single row: every
    one of them), sessions before the window are flat at the first row's close and those after it flat at the last
    row's. ``opens``: a window index's open (else its close)."""
    rows = [rows] * len(WINDOW) if isinstance(rows[0], str) else list(rows)  # type: ignore[list-item]
    assert len(rows) == len(WINDOW)
    first, last = rows[0][2], rows[-1][2]
    out = []
    for d in HISTORY:
        if d in WINDOW:
            i = WINDOW.index(d)
            h, l, c = rows[i]
            out.append(bar(sid, d, h, l, c, o=(opens or {}).get(i), known=known))
        else:
            c = first if d < WINDOW[0] else last
            out.append(bar(sid, d, c, c, c, known=known))
    return out


def market(*overrides: list[Bar], drop: Sequence[tuple[str, dt.date]] = ()) -> BarStore:
    """Every test security flat at its close over ``HISTORY`` (``test_risk_engine.store``), except the securities
    whose bars are given; ``drop`` leaves out (security, session) bars."""
    given = {b.security_id for bars in overrides for b in bars}
    s = BarStore()
    for sid, close in CLOSES.items():
        if sid not in given:
            s.add(bar(sid, d, close, close, close) for d in HISTORY if (sid, d) not in drop)
    for bars in overrides:
        s.add(b for b in bars if (b.security_id, b.session) not in drop)
    return s


def checks(r: Risk, record: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    return {c["check"]: c for c in (record or last_review(r))["checks"]}


def reviews(r: Risk) -> list[dict[str, Any]]:
    return list(r.ledger.records("risk_review"))


# ------------------------------------------------------------------------------------------- hand computation


def half_tick(price: D) -> D:
    return D("0.005") if price >= 1 else D("0.00005")  # half of Rule 612's tick: $0.01 from $1, $0.0001 below


def hand_costs(q: int, price: D, stop: D, sale_bps: D) -> tuple[D, D]:
    """(buy, sell) costs of ``q`` shares bought at ``price`` and sold by the stop at ``stop``, from IBKR Pro Fixed's
    published schedule (``costs.py``'s module text), written out here: $0.005 a share, at least $1.00 an order (risk's
    ``minimum_always``: at these values the 100% cap never binds), CAT $0.000003 a share, SEC $0.0000206 of a sale's
    value, FINRA TAF $0.000166 a share sold (at most $8.30; DAY is outside the fee holiday, D-1); slippage 10 bps on
    the buy and ``sale_bps`` on the stop's sale, each at least half a tick."""
    up, down = max(price * D("0.0010"), half_tick(price)), max(stop * sale_bps / 10_000, half_tick(stop))
    sold = stop - down
    commission = cents(max(D("1.00"), D("0.005") * q))
    buy_cost = commission + cents(D("0.000003") * q) + cents(up * q)
    sell_fees = D("0.000003") * q + D("0.0000206") * q * sold + min(D("0.000166") * q, D("8.30"))
    sell_cost = commission + cents(sell_fees) + cents(down * q)
    return buy_cost, sell_cost


def hand_loss(q: int, price: D, stop: D, sale_bps: D) -> D:
    buy_cost, sell_cost = hand_costs(q, price, stop, sale_bps)
    return q * (price - stop) + buy_cost + sell_cost


def most(limit: D, high: int, loss: Callable[[int], D]) -> int:
    return max(q for q in range(high + 1) if q == 0 or loss(q) <= limit)


# =================================================================================== 1 (S1): known answers


@pytest.mark.parametrize("h, l, estimate, half_bps", [("101", "99", "0.0201", "100.5"),
                                                       ("105", "95", "0.1001", "500.5")])
def test_1_a_constant_range_with_the_close_at_the_high(h: str, l: str, estimate: str, half_bps: str) -> None:
    """S1: every product is (ln(h/l) / 2)², so ``raw`` is ln(h/l); rounded up to 0.0001 it is the estimate. Every
    product is equal, so ``se`` is 0 and the lower bound is the estimate (O-1). ``raw`` is compared to 26 places: at
    precision 28 its last digit differs from ``ln(h/l)``'s by the rounding of the separate logarithms."""
    found = spread.measure([bar(SID, d, h, l, h) for d in WINDOW], WINDOW)
    assert isinstance(found, spread.Estimate)
    exact = p28(lambda: (D(h) / D(l)).ln())
    assert abs(found.raw - exact) < D("1e-26") and str(found.raw).startswith(str(exact)[:20])
    assert found.estimate == D(estimate) and found.half_spread_bps == D(half_bps)
    assert found.se == 0 and found.lower == found.estimate and found.lower_raw == found.raw
    square = p28(lambda: exact * exact / 4)
    assert abs(found.mean_product - square) <= square * D("1e-25")
    assert (found.first_session, found.last_session, found.pairs) == (WINDOW[0], DAY, 20)


# =================================================================================== 2 (S2): the staircase


def test_2_a_staircase_reads_a_negative_mean_and_sits_at_the_tick_floor() -> None:
    """S2: close at the day's high and the next day's range wholly above it (high 101+2i, low 100+2i): the mean product
    is negative (−0.0000534…), so ``raw`` is 0 and the estimate is the tick floor at the last close, unrounded. The
    mean minus 2 standard errors is below 0 too, so the lower bound is the floor as well (Juno's diff check)."""
    rows = [(str(101 + 2 * i), str(100 + 2 * i), str(101 + 2 * i)) for i in range(21)]
    found = spread.measure([bar(SID, d, *row) for d, row in zip(WINDOW, rows)], WINDOW)
    assert isinstance(found, spread.Estimate)
    assert found.mean_product < 0 and str(found.mean_product).startswith("-0.0000534180")
    assert found.raw == 0 and found.lower_raw == 0 and found.se > 0
    floor = p28(lambda: D("0.01") / D(141))
    assert found.floor == floor and found.estimate == floor and found.lower == floor


# =================================================================================== 3 (S3, R2-3, D-1): flat bars


@pytest.mark.parametrize("close", ["50", "5", "0.50"])
def test_3_flat_bars_estimate_the_tick_over_the_close(close: str) -> None:
    found = spread.measure([bar(SID, d, close, close, close) for d in WINDOW], WINDOW)
    assert isinstance(found, spread.Estimate)
    floor = p28(lambda: tick(D(close)) / D(close))
    assert found.raw == 0 and found.estimate == floor and found.lower == floor


def moves(close: D, stop: D) -> bool:
    """R2-3's rule, as built: the stop's sale moves only when half the tick floor is above the 10 bps knob (a close
    under $5 from $1 up; under $0.05 below $1, where the tick is $0.0001) and ``stop × tick(close) / close >
    tick(stop)``. Juno's wording "the close is under $5" holds for closes from $1; under $1 the first condition is
    the one written here (0.50 with a stop of 0.55 does not move: half the floor is 1 bps)."""
    floor = p28(lambda: tick(close) / close)
    return floor / 2 * 10_000 > 10 and stop * floor > tick(stop)


def sale(close: D, stop: D, quantity: int = 1000) -> tuple[Any, Any]:
    """The stop's sale of ``quantity`` at ``stop`` (``costs.cost``), today and with SPR-1 on flat bars at ``close``."""
    found = spread.measure([bar(SID, d, str(close), str(close), str(close)) for d in WINDOW], WINDOW)
    assert isinstance(found, spread.Estimate)
    fees = minimum_always(Schedule())
    used = spread.stop_slippage(found, fees.stop_slippage_bps)
    return (cost(Side.SELL, quantity, stop, DAY, fees, stop=True),
            cost(Side.SELL, quantity, stop, DAY, dataclasses.replace(fees, stop_slippage_bps=used), stop=True))


@pytest.mark.parametrize("close, stop, today, with_spr", [
    ("1.50", "0.90", "6.09", "8.19"),  # documented change: 0.0009 a share of slippage becomes 0.0030
    ("4.00", "4.20", "10.26", "10.51"),  # documented change: a stop above the close, both under $5
    ("4.00", "3.80", "10.25", "10.25"),  # unchanged
    ("5.00", "5.50", "10.78", "10.78"),  # unchanged: a close of $5 or more never moves
])
def test_3_the_stops_sale_moves_only_in_r2_3s_region(close: str, stop: str, today: str, with_spr: str) -> None:
    """R2-3 with D-1: 1,000 shares, the stop's sale cost in total, on 2026-09-04 (outside the fee holiday; inside it
    every total is $0.17 lower and the deltas are the same)."""
    before, after = sale(D(close), D(stop))
    assert (before.total, after.total) == (D(today), D(with_spr))
    assert moves(D(close), D(stop)) == (before.total != after.total)
    if (close, stop) == ("1.50", "0.90"):
        assert (D(stop) - before.price, D(stop) - after.price) == (D("0.0009"), D("0.0030"))


@pytest.mark.parametrize("close", ["0.04", "0.50", "1.50", "2", "4", "4.99", "5", "50"])
@pytest.mark.parametrize("stop", ["0.03", "0.045", "0.45", "0.55", "0.90", "1.20", "1.60", "2.50", "3.80", "4.20",
                                  "5.50"])
def test_3_the_rule_names_every_moved_stop_price(close: str, stop: str) -> None:
    """The rule against the cost model, a share at a time (``with_slippage``), on a grid of closes and stops."""
    fees = minimum_always(Schedule())
    found = spread.measure([bar(SID, d, close, close, close) for d in WINDOW], WINDOW)
    assert isinstance(found, spread.Estimate)
    adjusted = dataclasses.replace(fees, stop_slippage_bps=spread.stop_slippage(found, fees.stop_slippage_bps))
    today = with_slippage(Side.SELL, D(stop), fees, stop=True)
    assert (with_slippage(Side.SELL, D(stop), adjusted, stop=True) != today) == moves(D(close), D(stop))


def test_3_every_flat_fixture_close_of_the_risk_suites_keeps_the_knob() -> None:
    """S3: ``test_risk_engine.store()`` writes flat bars at closes of $10 to $100, so half the tick floor is under the
    10 bps knob and every existing sizing answer there is unchanged to the cent (that file's expected values are not
    edited: design P3-9)."""
    for close in CLOSES.values():
        found = spread.measure([bar(SID, d, close, close, close) for d in WINDOW], WINDOW)
        assert isinstance(found, spread.Estimate) and found.half_spread_bps <= 10
        assert spread.stop_slippage(found, D("10")) == D("10")


def test_3_the_engine_prices_the_corner_stop_at_three_tenths_of_a_cent(tmp_path: Path) -> None:
    """S3 (P3-3): close $1.50 on flat bars, a LIMIT at $1.60 with its stop at $0.90: the stop's sale pays 33.3 bps,
    half the floor, so 0.0030 a share; the buy keeps the knob."""
    r = risk(tmp_path, bars=market(ranged(SID, ("1.50", "1.50", "1.50"))))
    r.review(buy(SID, qty=100, limit="1.60", stop="0.90"))
    loss = checks(r)["planned_loss_per_trade_usd"]
    used = p28(lambda: D("0.01") / D("1.50")) / 2 * 10_000
    assert D(loss["stop_slippage_bps_used"]) == used and D(checks(r)["spread"]["half_spread_bps"]) == used
    approved = last_review(r)["legs"][0]["approved"]
    buy_cost, sell_cost = hand_costs(approved, D("1.60"), D("0.90"), used)
    assert D(loss["costs"]) == buy_cost + sell_cost


# =================================================================================== 4 (S4): the window


def test_4_the_constants_are_pinned() -> None:
    """P3-1's note and O-6 (i): both are method, code constants here only, never in the settings."""
    assert spread.SPREAD_SESSIONS == 21 and spread.SPREAD_LOWER_BOUND_SE == 2
    for path in (ROOT / "config").rglob("*.toml"):  # never in config/knobs.toml, a mode file or the settings (O-6 i)
        text = path.read_text(encoding="utf-8")
        assert not any(name in text for name in ("SPREAD_SESSIONS", "SPREAD_LOWER_BOUND_SE", "lower_bound_se",
                                                 "spread_sessions", "velocity.risk.spread")), path


def test_4a_a_bar_after_the_decision_session_is_never_read(tmp_path: Path) -> None:
    """The store holds bars to 2026-09-30; at DAY's close the window ends at DAY and nothing raises."""
    r = risk(tmp_path)
    assert type(r.review(buy(SID, qty=1))) is Approval
    s = checks(r)["spread"]
    assert (s["first_session"], s["last_session"], s["pairs"], s["result"]) == \
        (WINDOW[0].isoformat(), DAY.isoformat(), 20, "PASS")


def unknown(r: Risk, proposal: Proposal) -> tuple[Vetoed, dict[str, Any]]:
    verdict = r.review(proposal)
    assert type(verdict) is Vetoed and codes(verdict) == {"SPREAD_UNKNOWN"}
    rec = last_review(r)
    assert [c["check"] for c in rec["checks"]] == ["spread"]  # P3-5: the early return records its check
    s = rec["checks"][0]
    assert s["result"] == "UNKNOWN" and s["estimate"] is None and s["lower"] is None
    assert s["why"] in verdict.reasons[0].text
    return verdict, s


def test_4b_a_missing_session_is_unknown_and_named(tmp_path: Path) -> None:
    r = risk(tmp_path, bars=market(drop=[(SID, WINDOW[5])]))
    verdict, s = unknown(r, buy(SID, qty=1))
    assert f"no bar of {WINDOW[5].isoformat()}" in s["why"]
    assert (s["first_session"], s["last_session"]) == (WINDOW[0].isoformat(), DAY.isoformat())


def test_4c_twenty_sessions_of_history_are_unknown(tmp_path: Path) -> None:
    r = risk(tmp_path, bars=market(drop=[(SID, d) for d in HISTORY if d <= WINDOW[0]]))
    _, s = unknown(r, buy(SID, qty=1))
    assert f"no bar of {WINDOW[0].isoformat()}" in s["why"]


@pytest.mark.parametrize("bad, said", [
    (dict(h="101", l="99", c="101", quality="SUSPECT"), "is SUSPECT"),
    (dict(h="101", l="99", c="102"), "not 0 < low ≤ close ≤ high"),  # close above the high
    (dict(h="101", l="0", c="100"), "not 0 < low ≤ close ≤ high"),  # low at 0
])
def test_4d_a_bad_bar_is_unknown(tmp_path: Path, bad: dict[str, str], said: str) -> None:
    broken = bar(SID, WINDOW[7], bad["h"], bad["l"], bad["c"], quality=bad.get("quality", "OK"))
    bars = [b for b in ranged(SID, ("100", "100", "100")) if b.session != WINDOW[7]] + [broken]
    r = risk(tmp_path, bars=market(bars))
    _, s = unknown(r, buy(SID, qty=1))
    assert said in s["why"] and WINDOW[7].isoformat() in s["why"]


def test_4d_a_duplicate_bar_or_one_off_the_window_is_not_whole() -> None:
    """The store gives one version per session, so this is the pure rule's own check (defensive)."""
    bars = [bar(SID, d, "100", "100", "100") for d in WINDOW]
    assert "two bars of" in str(spread.measure(bars + [bars[3]], WINDOW))
    assert "not one of them" in str(spread.measure(bars + [bar(SID, dt.date(2026, 9, 5), "1", "1", "1")], WINDOW))
    assert "not 21" in str(spread.measure(bars[1:], WINDOW[1:]))


class Faulty:
    """A store that answers as ``inner`` except for the spread's own window read (it starts at ``WINDOW[0]``), which
    raises ``error`` or returns ``inner``'s bars plus a bar of a session not closed yet (a store leak)."""

    def __init__(self, inner: BarStore, error: Exception | None = None) -> None:
        self.inner, self.error, self.calls = inner, error, 0

    def bars(self, security_id: str, start: dt.date, end: dt.date, as_of: dt.datetime) -> list[Bar]:
        found = self.inner.bars(security_id, start, end, as_of)
        if security_id != SID or start != WINDOW[0]:
            return found
        self.calls += 1
        if self.error is not None:
            raise self.error
        return found + [bar(SID, NEXT, "100", "100", "100")]


def test_4e_a_market_read_that_fails_is_unknown_and_a_leak_raises(tmp_path: Path) -> None:
    store = Faulty(market(), OSError("disk"))
    r = risk(tmp_path, bars=store)
    _, s = unknown(r, buy(SID, qty=1))
    assert store.calls == 1 and "the market could not be read" in s["why"] and s["known_at"] is None
    leak = Faulty(market())
    r2 = risk(tmp_path / "leak", bars=leak)
    with pytest.raises(LookAheadError):
        r2.review(buy(SID, qty=1))
    assert leak.calls == 1 and reviews(r2) == []  # nothing recorded: a leak invalidates the run (master prompt §19)


def test_4f_a_window_over_an_exchange_holiday_is_whole(tmp_path: Path) -> None:
    """2026-09-08, the session after Labor Day: its 21 sessions skip 2026-09-07 and the window is whole."""
    tuesday = CAL.next_session(dt.date(2026, 9, 4))
    assert tuesday == dt.date(2026, 9, 8) and not CAL.is_session(dt.date(2026, 9, 7))
    sessions = spread.window(tuesday, CAL.is_session)
    assert dt.date(2026, 9, 7) not in sessions and len(sessions) == 21 == len(set(sessions))
    r = risk(tmp_path, clock=clock_at(tuesday), exposure=Fixed(flat(day=tuesday)))
    assert type(r.review(buy(SID, qty=1, session=tuesday))) is Approval
    s = checks(r)["spread"]
    assert (s["result"], s["first_session"], s["last_session"]) == \
        ("PASS", sessions[0].isoformat(), tuesday.isoformat())


# =================================================================================== 5 (S5, S6): SPR-1 sizing


def test_5_the_stops_sale_is_priced_at_half_the_lower_bound(tmp_path: Path) -> None:
    """S5. BACKTEST with ``BIG``'s paper-shaped limits on $100,000 cash: one position at most $10,000 (10%), $100,000 in
    all, 8 positions, a planned loss of at most $500 (0.5% of the equity too). A LIMIT BUY of 1,000 at $102 with its
    stop at $96, over test 1's 2.01% history (close $101): the stop's sale pays 100.5 bps. One window bar opens at $99
    after a $101 close, a 1.98% gap (rounded down to −0.0199), so the gap's fill is $94.0896 and its loss uses the
    same adjusted sale (P3-4). The quantity is the planned-loss limit's, computed here from the fee schedule."""
    bars = ranged(SID, ("101", "99", "101"), opens={10: "99"})
    r = risk(tmp_path, bars=market(bars))
    verdict = r.review(buy(SID, qty=1000, limit="102", stop="96"))
    price, stop, bps = D("102"), D("96"), D("100.5")
    q = most(D("500"), 1000, lambda n: hand_loss(n, price, stop, bps))
    assert q == 70 and type(verdict) is Approval and verdict.verdict == "SHRUNK"
    assert [g.quantity for g in verdict.legs] == [q, q] and codes(verdict) == {"PLANNED_LOSS"}
    loss = checks(r)["planned_loss_per_trade_usd"]
    assert loss["allows"] == q and D(loss["stop_slippage_bps_used"]) == bps
    paid = sum(hand_costs(q, price, stop, bps), D(0))
    assert D(loss["costs"]) == paid and D(loss["planned_loss"]) == q * (price - stop) + paid
    assert D(loss["cost_share"]) == (paid / (q * (price - stop) + paid)).quantize(D("0.0001"), ROUND_HALF_UP)
    fill = stop * (1 + D("-0.0199"))
    assert D(loss["worst_gap"]) == D("-0.0199") and D(loss["gap_fill"]) == fill == D("94.0896")
    assert D(loss["gap_loss"]) == cents(hand_loss(q, price, fill, bps))
    s = checks(r)["spread"]
    assert (D(s["estimate"]), D(s["lower"]), D(s["half_spread_bps"]), D(s["stop_slippage_bps_used"])) == \
        (D("0.0201"), D("0.0201"), bps, bps)


def test_5_at_or_under_ten_bps_the_answer_is_todays(tmp_path: Path) -> None:
    """Flat bars at $101: half the floor is 0.495 bps, so the knob's 10 bps stands and the quantity is today's."""
    r = risk(tmp_path, bars=market(ranged(SID, ("101", "101", "101"))))
    verdict = r.review(buy(SID, qty=1000, limit="102", stop="96"))
    q = most(D("500"), 1000, lambda n: hand_loss(n, D("102"), D("96"), D("10")))
    assert q == 80 and [g.quantity for g in verdict.legs] == [q, q]  # type: ignore[union-attr]
    loss = checks(r)["planned_loss_per_trade_usd"]
    assert D(loss["stop_slippage_bps_used"]) == 10 and D(loss["costs"]) == sum(
        hand_costs(q, D("102"), D("96"), D("10")), D(0))
    assert D(checks(r)["spread"]["half_spread_bps"]) < 1


def test_6_the_entry_side_is_unchanged_for_a_dev_buy_stop(tmp_path: Path) -> None:
    """S6 (P3-4): a DEV buy-STOP entry (trigger $101.50 over the $101 close) over the 2.01% history: its buy is priced
    as a stop fill at the knob's 10 bps, and its ``settled_cash.outlay`` is what it was before SPR; only the stop's
    sale pays 100.5 bps."""
    r = risk(tmp_path, mode="DEV", bars=market(ranged(SID, ("101", "99", "101"))))
    proposal = Proposal("d-stp", DAY, SID, Action.BUY, WHY, legs=(
        Leg("entry", Side.BUY, Kind.STOP, 10, stop=D("101.50")), Leg("protective", Side.SELL, Kind.STOP, 10,
                                                                      stop=D("96"))))
    verdict = r.review(proposal)
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [10, 10]
    buy_cost, sell_cost = hand_costs(10, D("101.50"), D("96"), D("100.5"))
    assert D(checks(r)["planned_loss_per_trade_usd"]["costs"]) == buy_cost + sell_cost
    up = D("101.50") * D("0.0010")  # the knob's 10 bps on the buy, a stop fill or not
    assert D(checks(r)["settled_cash"]["outlay"]) == 10 * (D("101.50") + up) + D("1.00") + cents(D("0.000003") * 10)


# =================================================================================== 6 (S7): SPR-2's boundary


@pytest.mark.parametrize("limit, stop, wide", [("105", "94", False), ("105", "95", True), ("100", "89.99", False)])
def test_7_spr_2_compares_the_point_estimate_with_the_stop_distance(tmp_path: Path, limit: str, stop: str,
                                                                    wide: bool) -> None:
    """S7, on test 1's second history (s = 0.1001, close $105), ``BIG``'s limits ($500 planned loss, $10,000 a
    position) and $100,000 cash, a BUY of 100. With half the spread at 500.5 bps a share carries about $15.70 of
    planned loss at 105/94 (11 + 94 × 0.05005), so the planned loss allows 31; at 100/89.99, d = 0.1001 = s exactly and
    strict ``>`` passes: 34. At 105/95, d = 0.0952… < s: ``SPREAD_WIDE``, and every limit's check is still recorded."""
    r = risk(tmp_path, bars=market(ranged(SID, ("105", "95", "105"))))
    verdict = r.review(buy(SID, qty=100, limit=limit, stop=stop))
    s = checks(r)["spread"]
    d = p28(lambda: (D(limit) - D(stop)) / D(limit))
    assert D(s["estimate"]) == D("0.1001") and D(s["stop_distance"]) == d
    q = most(D("500"), 100, lambda n: hand_loss(n, D(limit), D(stop), D("500.5")))
    assert checks(r)["planned_loss_per_trade_usd"]["allows"] == q
    if wide:
        assert type(verdict) is Vetoed and codes(verdict) == {"SPREAD_WIDE"} and s["result"] == "WIDE"
        assert {"max_position_usd", "total_capital_usd", "max_positions", "planned_loss_per_trade_usd",
                "settled_cash", "industry_share", "spread"} == set(checks(r))
    else:
        assert q == {"105": 31, "100": 34}[limit]
        assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [q, q] and s["result"] == "PASS"
    if limit == "100":
        assert d == D("0.1001")


# =================================================================================== 7 (S8): never on a sale or a stop

WIDE_AAA: Row = ("21", "19", "21")  # test 1's 10% history at a fifth of the price: 21/19 = 105/95, s = 0.1001


@pytest.fixture()
def spied(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every security ``Risk._spread`` is asked for (the method itself runs as built)."""
    calls: list[str] = []
    original = Risk._spread

    def spy(self: Risk, security_id: str, *args: Any) -> Any:
        calls.append(security_id)
        return original(self, security_id, *args)

    monkeypatch.setattr(Risk, "_spread", spy)
    return calls


def wide_paper(tmp_path: Path, exposure: Any) -> tuple[Risk, Swap, AppendLog]:
    source = Swap(exposure)
    log = AppendLog.open(tmp_path / "paper.jsonl")
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), exposure=source, ledger=log,
             bars=market(ranged(AAA, WIDE_AAA)), references=References(Prices(), CAL))
    return r, source, log


def no_spread(r: Risk, verdict: Approval | Vetoed) -> None:
    assert type(verdict) is Approval, verdict
    assert not any(c.startswith("SPREAD_") for c in codes(verdict))
    assert "spread" not in checks(r)


def test_8_no_exit_trim_kill_sale_or_stop_reads_the_spread(tmp_path: Path, spied: list[str]) -> None:
    """S8 (RK-4): on a 10% history where a BUY with a 4.8% stop is ``SPREAD_WIDE``, a SELL EXIT, a TRIM, FLATTEN's
    sale, ``confirm(EXIT)`` and ``confirm(STOP)`` are approved with no ``SPREAD_*`` reason and no ``spread`` check,
    and never ask for the spread at all."""
    held = flat("300000", holdings={AAA: 10})
    r, _, _ = wide_paper(tmp_path / "exit", held)
    exit_approval = r.review(sell(AAA, qty=10, con_id=AAA_CON))
    no_spread(r, exit_approval)
    no_spread(r, r.confirm(exit_approval, send="EXIT"))  # type: ignore[arg-type]
    r, _, _ = wide_paper(tmp_path / "trim", held)
    no_spread(r, r.review(Proposal("d-trim", DAY, AAA, Action.TRIM, WHY,
                                   legs=(Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 4),))))
    r, _, _ = wide_paper(tmp_path / "flatten", held)
    r.halts.kill(Policy.FLATTEN, words="the operator: flatten everything", at=CLOSE - dt.timedelta(hours=1))
    (kill,) = r.kill_sales(DAY)
    no_spread(r, r.review(kill))
    r, source, log = wide_paper(tmp_path / "stop", flat("300000"))
    bought = r.review(buy(AAA, qty=10, limit="21", stop="18", decision="d-buy", con_id=AAA_CON))  # d = 14.3% > 10.01%
    assert type(bought) is Approval and spied == [AAA]
    log.append(READ_KIND, a_read(held=10), now=CLOSE + dt.timedelta(minutes=1))
    no_spread(r, r.confirm(bought, send="STOP", read_id="R1", stop=D("18.50")))
    assert spied == [AAA]  # only the BUY's review asked
    r, _, _ = wide_paper(tmp_path / "buy", flat("300000"))
    assert codes(r.review(buy(AAA, qty=10, limit="21", stop="20"))) == {"SPREAD_WIDE"}  # the same history, a BUY


# =================================================================================== 8 (S9, R2-4, D-2): confirm


@dataclasses.dataclass
class Book:
    """One PAPER account's files and sources, which a restarted ``Risk`` opens again: the same ledger, halt file,
    alert outbox, store, exposure and clock (Juno's S9: "a new Risk built over the same ledger and store")."""

    tmp: Path
    store: BarStore
    exposure: Any = None
    clock: SimClock = dataclasses.field(default_factory=clock_at)
    opened: Risk | None = None

    def risk(self) -> Risk:
        """A ``Risk`` over the book's files; a second call is a restart: the first process's ledger lock is released
        first, as its death would (one writer per file)."""
        self.tmp.mkdir(parents=True, exist_ok=True)
        if self.opened is not None:
            self.opened.ledger.close()  # type: ignore[attr-defined]
        r = Risk(mode="PAPER", limits=PAPER_LIMITS, risk_hash=HASH,
                 exposure=self.exposure or Fixed(flat("300000")), market=MarketView(self.store, self.clock),
                 research=ResearchView(Runs(*(candidate(s) for s in CLOSES)), self.clock), contracts=US,
                 ledger=AppendLog.open(self.tmp / "ledger.jsonl"), account=Account(PAPER_ACCOUNT),
                 halts=HaltBook("PAPER", HaltFile(self.tmp / "halts.json"), sessions=CAL),
                 alerts=Alerts("PAPER", self.tmp / "alerts.jsonl"), money=ExposureCash())
        self.opened = r
        return opened(r)

    def to_the_open(self) -> None:
        self.clock.advance(Event(OPEN_NEXT, Phase.OPEN, NEXT))


def send(tmp: Path, bars: list[Bar], proposal: Proposal, *, restated: Sequence[Bar] = (), restart: bool,
         exposure: Any = None) -> tuple[Any, dict[str, Any], Any, dict[str, Any]]:
    """Review ``proposal`` at DAY's close, restate ``restated`` that evening (known 2 hours after the close), and
    confirm the entry at NEXT's open, in the ``Risk`` that reviewed or (``restart``) in a new one over the same
    files: (the review's verdict, its record, the CONFIRM's verdict, its record)."""
    book = Book(tmp, market(bars), exposure)
    first = book.risk()
    reviewed = first.review(proposal)
    review_rec = last_review(first)
    assert type(reviewed) is Approval, reviewed
    book.store.add(restated)
    book.to_the_open()
    second = book.risk() if restart else first
    confirmed = second.confirm(reviewed.approval_id, send="ENTRY")
    return reviewed, review_rec, confirmed, last_review(second)


def evening(sid: str, index: int, row: Row) -> list[Bar]:
    return [bar(sid, WINDOW[index], *row, known=CLOSE + dt.timedelta(hours=2))]


def test_9a_the_same_bars_give_the_same_spread_check_at_the_send(tmp_path: Path) -> None:
    for restart in (False, True):
        reviewed, review_rec, confirmed, confirm_rec = send(
            tmp_path / str(restart), ranged(SID, ("101", "99", "101")), buy(SID, qty=100, limit="102", stop="96"),
            restart=restart)
        assert checks(Any, confirm_rec)["spread"] == checks(Any, review_rec)["spread"]  # type: ignore[arg-type]
        assert type(confirmed) is Approval and confirmed.legs == reviewed.legs and confirmed.verdict == "APPROVED"


def test_9b_a_bar_restated_wide_before_the_send_vetoes_it_in_either_process(tmp_path: Path) -> None:
    """S9 (b), P1-1: an evening restatement of one window bar to (140, 70, 140) takes the estimate past the stop
    distance (6/102 = 5.9%). The process that reviewed and a restarted one both veto ``SPREAD_WIDE`` with equal
    ``spread`` checks."""
    found = []
    for restart in (False, True):
        _, review_rec, confirmed, confirm_rec = send(
            tmp_path / str(restart), ranged(SID, ("101", "99", "101")), buy(SID, qty=100, limit="102", stop="96"),
            restated=evening(SID, 10, ("140", "70", "140")), restart=restart)
        assert type(confirmed) is Vetoed and codes(confirmed) == {"SPREAD_WIDE"}
        assert checks(Any, review_rec)["spread"]["result"] == "PASS"  # type: ignore[arg-type]
        found.append(checks(Any, confirm_rec)["spread"])  # type: ignore[arg-type]
    assert found[0] == found[1] and found[0]["result"] == "WIDE" and D(found[0]["estimate"]) > D("0.0588")
    assert found[0]["known_at"] == (CLOSE + dt.timedelta(hours=2)).isoformat()


def test_9b_a_smaller_restatement_shrinks_the_send_in_either_process(tmp_path: Path) -> None:
    """D-2: from test 12's noisy history one restated bar can raise SPR-1's bound (from test 1's constant range it
    cannot). Bar 2 restated to (103, 97, 97): the lower bound goes from 0.0356 to 0.0378 (189 bps), the estimate to
    0.0464, still under the 5% stop distance; PAPER's planned loss ($1,500) binds, so the send shrinks, the same in
    both processes."""
    proposal = buy(SID, qty=1000, limit="100", stop="95")
    found = []
    for restart in (False, True):
        reviewed, review_rec, confirmed, confirm_rec = send(
            tmp_path / str(restart), ranged(SID, NOISY), proposal, restated=evening(SID, 2, ("103", "97", "97")),
            restart=restart)
        before = checks(Any, review_rec)["spread"]  # type: ignore[arg-type]
        after = checks(Any, confirm_rec)["spread"]  # type: ignore[arg-type]
        assert (D(before["lower"]), D(before["half_spread_bps"])) == (D("0.0356"), D("178.0"))
        assert (D(after["lower"]), D(after["half_spread_bps"]), D(after["estimate"]), after["result"]) == \
            (D("0.0378"), D("189.0"), D("0.0464"), "PASS")
        q_review = most(D("1500"), 1000, lambda n: hand_loss(n, D("100"), D("95"), D("178.0")))
        q_send = most(D("1500"), 1000, lambda n: hand_loss(n, D("100"), D("95"), D("189.0")))
        assert [g.quantity for g in reviewed.legs] == [q_review, q_review] and q_send < q_review
        assert type(confirmed) is Approval and confirmed.verdict == "SHRUNK"
        assert [g.quantity for g in confirmed.legs] == [q_send, q_send] and codes(confirmed) == {"PLANNED_LOSS"}
        found.append(checks(Any, confirm_rec))  # type: ignore[arg-type]
    assert found[0] == found[1]


def test_9c_a_narrower_restatement_never_approves_more_than_the_approval(tmp_path: Path) -> None:
    """Bar 1 of the noisy history (103, 97, 103) restated to (101, 99, 101): the bound falls from 0.0356 to 0.0334, at
    which the planned loss alone would allow 223 shares, not the 220 approved; the send still carries the 220 approved
    (``_terms`` never enlarges, and ``confirm`` sizes no limit past the approved legs)."""
    for restart in (False, True):
        reviewed, review_rec, confirmed, confirm_rec = send(
            tmp_path / str(restart), ranged(SID, NOISY), buy(SID, qty=1000, limit="100", stop="95"),
            restated=evening(SID, 1, ("101", "99", "101")), restart=restart)
        before = checks(Any, review_rec)["spread"]  # type: ignore[arg-type]
        after = checks(Any, confirm_rec)["spread"]  # type: ignore[arg-type]
        assert (D(before["lower"]), D(after["lower"])) == (D("0.0356"), D("0.0334"))
        wider = most(D("1500"), 1000, lambda n: hand_loss(n, D("100"), D("95"), D(after["half_spread_bps"])))
        assert (reviewed.legs[0].quantity, wider) == (220, 223)
        assert type(confirmed) is Approval and confirmed.legs == reviewed.legs and confirmed.verdict == "APPROVED"


def same_price_and_stop(record: dict[str, Any]) -> None:
    """R2-4: the ``spread`` check's entry price and stop are ``_size``'s own, the planned-loss check's."""
    by = checks(Any, record)  # type: ignore[arg-type]
    assert (by["spread"]["entry_price"], by["spread"]["stop"]) == \
        (by["planned_loss_per_trade_usd"]["price"], by["planned_loss_per_trade_usd"]["stop"])
    assert D(by["spread"]["stop_distance"]) == p28(lambda: (D(by["spread"]["entry_price"]) - D(by["spread"]["stop"]))
                                                   / D(by["spread"]["entry_price"]))


def test_9d_the_spread_check_records_sizes_own_price_and_stop(tmp_path: Path) -> None:
    for restart in (False, True):
        _, review_rec, _, confirm_rec = send(tmp_path / str(restart), ranged(SID, ("101", "99", "101")),
                                             buy(SID, qty=100, limit="102", stop="96"), restart=restart)
        same_price_and_stop(review_rec)
        same_price_and_stop(confirm_rec)
    r = risk(tmp_path / "dev", mode="DEV", bars=market(ranged(SID, ("101", "99", "101"))))
    assert type(r.review(buy(SID, qty=10, limit="102", stop=None, trail="5"))) is Approval
    same_price_and_stop(last_review(r))
    assert D(checks(r)["spread"]["stop"]) == D("96")  # the trailing guard starts at the close, $101, less $5


# =================================================================================== 9 (S10): parity


def test_10_backtest_and_paper_give_the_same_spread_check_and_verdict(tmp_path: Path) -> None:
    """S10: the same proposal in BACKTEST with paper-shaped limits (``PAPER_LIMITS``; its view's vintage after every
    bar) and in PAPER (no vintage, the clock at the decision event)."""
    bars = ranged(SID, ("101", "99", "101"))
    proposal = buy(SID, qty=1000, limit="102", stop="96", decision="d-parity")
    sim = risk(tmp_path / "sim", limits=PAPER_LIMITS, bars=market(bars), exposure=Fixed(flat("300000")))
    paper = Book(tmp_path / "paper", market(bars)).risk()
    a, b = sim.review(proposal), paper.review(proposal)
    assert type(a) is Approval and type(b) is Approval and (a.verdict, a.legs) == (b.verdict, b.legs)
    assert checks(sim)["spread"] == checks(paper)["spread"]
    assert checks(sim)["planned_loss_per_trade_usd"] == checks(paper)["planned_loss_per_trade_usd"]


# =================================================================================== 10 (S11): leakage


def test_11_a_bar_restated_after_the_review_is_not_used_by_it_and_is_by_the_send(tmp_path: Path) -> None:
    """S11: the restated version (known an hour after the close) is already in the store when the review runs at the
    close; the review reads the earlier version, the send at the next open the new one (the fresh-read rule)."""
    restated = bar(SID, WINDOW[10], "140", "70", "140", known=CLOSE + dt.timedelta(hours=1))
    book = Book(tmp_path, market(ranged(SID, ("101", "99", "101")) + [restated]))
    r = book.risk()
    approval = r.review(buy(SID, qty=100, limit="102", stop="96"))
    at_review = checks(r)["spread"]
    assert type(approval) is Approval and D(at_review["estimate"]) == D("0.0201")
    assert dt.datetime.fromisoformat(at_review["known_at"]) == LOADED <= CLOSE
    book.to_the_open()
    assert codes(r.confirm(approval, send="ENTRY")) == {"SPREAD_WIDE"}
    assert dt.datetime.fromisoformat(checks(r)["spread"]["known_at"]) == CLOSE + dt.timedelta(hours=1)


# =================================================================================== S12: purity


def test_12_the_spread_module_imports_no_clock_file_store_or_network() -> None:
    tree = ast.parse((ROOT / "velocity" / "risk" / "spread.py").read_text())
    modules, names = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            modules.add(node.module or "")
            if (node.module or "").startswith("velocity"):
                names |= {a.name for a in node.names}
    assert modules == {"__future__", "datetime", "dataclasses", "decimal", "typing", "velocity.data.bars",
                       "velocity.engine.costs"}
    assert names == {"Bar", "tick"}
    called = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not called & {"open", "print", "input", "eval", "exec", "__import__"}
    attributes = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not attributes & {"now", "utcnow", "today", "clock", "store", "_store", "_clock"}


class RecordingClock:
    """A clock whose calendar is its own: every weekday is a session (Labor Day too), and each question is kept."""

    def __init__(self) -> None:
        self.asked: list[dt.date] = []

    def now(self) -> dt.datetime:
        return CLOSE

    def last_closed_session(self) -> dt.date:
        return DAY

    def is_trading_day(self, day: dt.date) -> bool:
        self.asked.append(day)
        return day.weekday() < 5


def test_12_the_market_view_asks_its_own_clock_for_the_calendar() -> None:
    clock = RecordingClock()
    view = MarketView(BarStore(), clock)  # type: ignore[arg-type]
    labor_day = dt.date(2026, 9, 7)
    assert view.is_trading_day(labor_day) is True and clock.asked == [labor_day]  # the clock's answer, not XNYS's
    assert spread.window(DAY, view.is_trading_day)[0] == dt.date(2026, 8, 7)  # 21 weekdays to Friday 2026-09-04


# =================================================================================== S13: the record's shape

FIELDS = {"check", "estimator", "first_session", "last_session", "pairs", "raw", "mean_product", "se", "floor",
          "estimate", "lower_bound_se", "lower_raw", "lower", "used", "half_spread_bps", "stop_slippage_bps_used",
          "entry_price", "stop", "stop_distance", "known_at", "result", "why"}


def test_13_the_spread_check_has_the_designs_fields_and_types(tmp_path: Path) -> None:
    found = spread.measure([bar(SID, d, *row) for d, row in zip(WINDOW, NOISY)], WINDOW)
    assert isinstance(found, spread.Estimate)
    check = spread.as_check(found, first=WINDOW[0], last=DAY, known_at=LOADED, entry_price=D("100"), stop=D("95"),
                            knob=D("10"))
    assert set(check) == FIELDS
    decimals = {"raw", "mean_product", "se", "floor", "estimate", "lower_raw", "lower", "half_spread_bps",
                "stop_slippage_bps_used", "entry_price", "stop", "stop_distance"}
    assert all(type(check[k]) is D and check[k].is_finite() for k in decimals)  # type: ignore[union-attr]
    assert type(check["first_session"]) is dt.date and type(check["last_session"]) is dt.date
    assert type(check["known_at"]) is dt.datetime and check["known_at"].utcoffset() == dt.timedelta(0)  # type: ignore
    assert (check["check"], check["estimator"], check["pairs"], check["lower_bound_se"], check["used"]) == \
        ("spread", "CHL", 20, 2, {"SPR-1": "lower", "SPR-2": "estimate"})
    gone = spread.as_check("no bar of 2026-09-01", first=WINDOW[0], last=DAY, known_at=None, entry_price=D("100"),
                           stop=D("95"), knob=D("10"))
    assert set(gone) == FIELDS and gone["result"] == "UNKNOWN" and gone["lower_bound_se"] == 2
    r = risk(tmp_path, bars=market(ranged(SID, NOISY)))
    r.review(buy(SID, qty=10, limit="100", stop="95"))  # the ledger takes it (no float, UTC times)
    assert set(checks(r)["spread"]) == FIELDS and checks(r)["spread"]["lower_bound_se"] == 2


# =================================================================================== 12 (O-1): two forms


def test_o1_spr_1_reads_the_lower_bound_and_spr_2_the_point_estimate(tmp_path: Path,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    """Remy's test: noisy bars (w 1 and 3, the close at the high, the last close $101), so ``se > 0``. Rowan's values,
    recomputed here from first principles at precision 28: mean 0.000496269…, se 0.0000899908…, raw 0.0445542… (the
    estimate 0.0446), lower_raw 0.0355689… (the bound 0.0356, 178.0 bps). A LIMIT 100 BUY with its stop at $95 (d =
    0.05) passes and its stop's sale pays 178.0 bps, not the estimate's 223; with its stop at $96 (d = 0.04, between
    the two forms) it is ``SPREAD_WIDE``. The mutant that swaps the two forms fails both."""
    def by_hand() -> tuple[D, D, D, D]:
        with localcontext() as ctx:
            ctx.prec = 40  # wider than the estimator's 28, so its digits are checked, not repeated
            eta = [(D(h).ln() + D(l).ln()) / 2 for h, l, _ in NOISY]
            c = [D(close).ln() for *_, close in NOISY]
            products = [(c[t] - eta[t]) * (c[t] - eta[t + 1]) for t in range(20)]
            mean = sum(products, D(0)) / 20
            se = (sum(((x - mean) ** 2 for x in products), D(0)) / 19).sqrt() / D(20).sqrt()
            return mean, se, (4 * mean).sqrt(), (4 * (mean - 2 * se)).sqrt()

    mean, se, raw, lower_raw = by_hand()
    found = spread.measure([bar(SID, d, *row) for d, row in zip(WINDOW, NOISY)], WINDOW)
    assert isinstance(found, spread.Estimate)
    for mine, theirs, prefix in ((found.mean_product, mean, "0.000496269"), (found.se, se, "0.0000899908"),
                                 (found.raw, raw, "0.0445542"), (found.lower_raw, lower_raw, "0.0355689")):
        assert abs(mine - theirs) <= abs(theirs) * D("1e-25") and str(mine).startswith(prefix)
    assert (found.estimate, found.lower, found.half_spread_bps) == (D("0.0446"), D("0.0356"), D("178.0"))

    def run(stop: str, where: Path) -> tuple[Approval | Vetoed, dict[str, Any]]:
        r = risk(where, bars=market(ranged(SID, NOISY)))
        return r.review(buy(SID, qty=10, limit="100", stop=stop)), checks(r)

    passed, by = run("95", tmp_path / "95")
    assert type(passed) is Approval and by["spread"]["result"] == "PASS" and by["spread"]["used"]["SPR-1"] == "lower"
    assert D(by["planned_loss_per_trade_usd"]["stop_slippage_bps_used"]) == D("178.0")
    wide, by = run("96", tmp_path / "96")
    assert codes(wide) == {"SPREAD_WIDE"} and by["spread"]["used"]["SPR-2"] == "estimate"
    assert D(by["spread"]["lower"]) < D("0.04") < D(by["spread"]["estimate"])

    measured = engine_module.measure
    monkeypatch.setattr(engine_module, "measure", lambda bars, sessions: (lambda e: dataclasses.replace(
        e, estimate=e.lower, lower=e.estimate) if isinstance(e, spread.Estimate) else e)(measured(bars, sessions)))
    mutant, by = run("95", tmp_path / "m95")
    assert D(by["planned_loss_per_trade_usd"]["stop_slippage_bps_used"]) == D("223.0")  # not 178.0: fails above
    mutant, by = run("96", tmp_path / "m96")
    assert type(mutant) is Approval  # not SPREAD_WIDE: fails above


# =================================================================================== 13 (R2-1 d): fresh closes


def o3(tmp: Path, *, restate: bool, restart: bool) -> tuple[Approval, Any, dict[str, Any]]:
    """Juno's ``o3_probe.py`` as a test: PAPER, cash $10,000, 100 BBB held at $50, a BUY of 100 AAA with limit $20 and
    stop $19.50 on 21 flat sessions (SPR does not bind: half the floor is 2.5 bps, d is 2.5%). The review shrinks it
    to 75 (10% of $15,000). That evening BBB's T bar is restated to $30, known 3 hours after the close; the entry is
    confirmed at the next open."""
    book = Book(tmp, market(), Fixed(flat("10000", holdings={BBB: 100})))
    first = book.risk()
    approval = first.review(buy(AAA, qty=100, limit="20", stop="19.50"))
    assert type(approval) is Approval and [g.quantity for g in approval.legs] == [75, 75]
    if restate:
        book.store.add([bar(BBB, DAY, "30", "30", "30", known=CLOSE + dt.timedelta(hours=3))])
    book.to_the_open()
    r = book.risk() if restart else first
    return approval, r.confirm(approval.approval_id, send="ENTRY"), last_review(r)


def test_14_confirm_reads_the_closes_afresh_in_either_process(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """R2-1 (d): with the restatement the process that reviewed and a restarted one both CONFIRM SHRUNK 65 (10% of
    $13,000), with equal checks; without it both CONFIRM 75. The mutant that keeps the review's closes across calls
    (the code before R2-1: ``confirm`` straight into its body) confirms 75 after the restatement, and fails."""
    found = {}
    for restate in (True, False):
        for restart in (False, True):
            _, confirmed, rec = o3(tmp_path / f"{restate}-{restart}", restate=restate, restart=restart)
            assert type(confirmed) is Approval
            want = 65 if restate else 75
            assert [g.quantity for g in confirmed.legs] == [want, want]
            assert confirmed.verdict == ("SHRUNK" if restate else "APPROVED")
            found[restate, restart] = rec["checks"]
            assert D(checks(Any, rec)["max_position_usd"]["equity"]) == (13000 if restate else 15000)  # type: ignore
    assert found[True, False] == found[True, True] and found[False, False] == found[False, True]

    monkeypatch.setattr(Risk, "confirm", Risk.confirm.__wrapped__)  # type: ignore[attr-defined]  # without _own_reads
    _, mutant, _ = o3(tmp_path / "mutant", restate=True, restart=False)
    assert [g.quantity for g in mutant.legs] == [75, 75]  # the stale close: not 65


def test_14_the_reviews_own_reads_survive_a_confirm(tmp_path: Path) -> None:
    """R2-1 scopes the fresh read to ``confirm``: a review later at the same close keeps the close's reads."""
    book = Book(tmp_path, market())
    r = book.risk()
    approval = r.review(buy(AAA, qty=5, limit="20", stop="19.50"))
    newest = dict(r._newest)  # type: ignore[attr-defined]
    r.confirm(approval, send="ENTRY")  # type: ignore[arg-type]
    assert r._newest == newest and AAA in newest  # type: ignore[attr-defined]
