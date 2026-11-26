"""S11-P12, DE3-2 (b): outcomes for HOLD, TRIM and EXIT (``docs/designs/S11-P12_DE3-2b_HELD_OUTCOMES.md``, K1 to K5;
Juno's round 2, P3-R2-1 and P3-R2-2).

A decision on a held position is measured on the shares it is about, from the decision close's mark: "sold at the next
open", "held to the horizon" and its own path (an EXIT's or TRIM's market-on-open leg; a HOLD under its resting stop
and its plan's time limit). The decision record carries the position snapshot it saw (``journal.position_of``), which
never stops a run.

The design's known-answer fixture: decided at Monday 2026-02-02's close (T), a 3-session horizon from Tuesday 02-03
(S1) to Friday 02-06 (END), the default ``Schedule()`` (10 bp of slippage a side; outside FINRA's TAF holiday, so a
sale pays SEC, TAF and CAT). The mark is T's close, 100.00. Hand arithmetic for 10 shares (``held_return``):
- sold at 110.00 on END: 109.89 after slippage, 1098.90; commission 1.00; SEC 0.022637 + TAF 0.00166 + CAT 0.00003
  -> 0.02; cash 1097.88 over 1000.00: 0.097880;
- at 98.00 on S1: 979.02 - 1.02 = 978.00: -0.022000; at a stop of 97.00 (stop slippage, also 10 bp): 968.01:
  -0.031990; through a gap at 93.00: 928.05: -0.071950; at a stop of 95.00: 948.03: -0.051970; at a stop of 97.50:
  974.025 - 1.02 = 973.005: -0.026995; at 101.00 on S3: 1007.97: 0.007970;
- 4 shares at 98.00: 391.608 - 1.01 = 390.598 over 400.00: -0.023505; at 110.00: 438.55: 0.096375.
"""

from __future__ import annotations

import copy
import dataclasses
import datetime as dt
import json
import re
from decimal import Decimal as D
from pathlib import Path
from typing import Any, Callable

import pytest

from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine import journal
from velocity.engine.clock import Event, Phase, SimClock, timeline
from velocity.engine.costs import Schedule
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.outcome_writer import COUNTS, Tally, write_outcomes
from velocity.engine.outcomes import HELD_LIMITS, OutcomeNotYet, OutcomeRefused, censor, measure
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SimExecutor, run
from velocity.engine.view import MarketView
from velocity.ledger import AppendLog, LedgerRefused, stored
from velocity.ledger.log import canonical
from velocity.ledger.outcome import OutcomeInvalid, check_outcome, held_return, net_return
from velocity.orchestrator.types import Action, DecisionContext, ExitPlan, Held, Leg, Proposal, Reason, WorkingOrder
from velocity.risk.stub import ApproveAllRisk

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
SID = "NYSE:LHX"
T, S1, S2, S3, END = (dt.date(2026, 2, 2), dt.date(2026, 2, 3), dt.date(2026, 2, 4), dt.date(2026, 2, 5),
                      dt.date(2026, 2, 6))
AFTER = dt.date(2026, 2, 9)
OPENED = dt.date(2026, 1, 26)
H = 3
STAMP = journal.RunStamp("BACKTEST", "test.v1")
WHY = (Reason("TEST", "a test decision"),)
COSTS = Schedule()
PLAN_20 = ExitPlan("exit.v1", 20, True)

# session -> open, high, low, close: the design's fixture (§6)
BARS = {T: ("99", "101", "98.5", "100"), S1: ("98", "103", "96", "102"), S2: ("99", "101", "96.5", "100"),
        S3: ("101", "105", "99", "104"), END: ("110", "112", "108", "111"), AFTER: ("111", "112", "110", "111")}


def working(kind: Kind, quantity: int = 10, *, level: str | None = None, trail: str | None = None,
            leg: str = "protective", stop: str | None = None, order_id: str = "S000002") -> WorkingOrder:
    """A sell working at T's close, with its resting ``level`` (the simulator's ``stop_level``)."""
    return WorkingOrder(order_id, "b0", SID, leg, Side.SELL, kind, quantity, None,
                        D(stop) if stop is not None else (D(level) if kind is Kind.STOP and level else None),
                        D(trail) if trail else None, TimeInForce.GTC, level=D(level) if level else None)


TRAIL_95 = working(Kind.TRAILING_STOP, level="95", trail="5")  # high-water 100 less 5
TRAIL_93 = working(Kind.TRAILING_STOP, level="93", trail="5")
STP_95 = working(Kind.STOP, level="95")
STP_97 = working(Kind.STOP, level="97")
TRAIL_97_50 = working(Kind.TRAILING_STOP, level="97.5", trail="5")  # raised by an earlier close of 102.50: a pullback


def ctx_at(quantity: int = 10, *orders: WorkingOrder, plan: ExitPlan | None = None, sessions: int = 5,
           placed: bool = True, held: object = None) -> DecisionContext:
    """T's close as decision code sees it: ``quantity`` held, ``orders`` working, and the position's ``Held``."""
    entry = held if held is not None else Held(SID, quantity, "b0", OPENED, sessions, plan)
    return DecisionContext(T, CAL.close_utc(T), None, None, {SID: quantity}, D("0"),  # type: ignore[arg-type]
                           {SID: tuple(orders)} if orders else {}, positions={SID: entry} if placed else {})


def snapshot(quantity: int = 10, *orders: WorkingOrder, **kw: Any) -> dict[str, Any] | None:
    return journal.position_of(ctx_at(quantity, *orders, **kw), SID)


def exit_leg(quantity: int, kind: Kind = Kind.MARKET_ON_OPEN, limit: str | None = None) -> Leg:
    return Leg("exit", Side.SELL, kind, quantity, limit=D(limit) if limit else None, tif=TimeInForce.DAY)


def decided(action: Action, *legs: Leg, position: Any = None, ident: str | None = None) -> dict[str, Any]:
    p = Proposal(ident or f"{T}/{SID}/{action.value}", T, SID, action, WHY, legs=legs)
    return journal.decision_record(p, STAMP, created_at=CAL.close_utc(T), portfolio_state_ref=None, position=position)


def store_with(changes: dict | None = None, *, missing: tuple = ()) -> BarStore:
    prices = {**BARS, **(changes or {})}
    store = BarStore()
    store.add([make_bar(SID, "LHX", d, *p, 1_000_000, "test", CAL.close_utc(d)) for d, p in prices.items()
               if d not in missing])
    return store


def view_at(store: BarStore, session: dt.date = END) -> MarketView:
    clock = SimClock(CAL)
    clock.advance(Event(CAL.close_utc(session), Phase.CLOSE, session))
    return MarketView(store, clock)


# name -> (action, legs, position, bar changes); the design's K3 cases
CASES: dict[str, tuple[Action, tuple, dict | None, dict]] = {
    "exit": (Action.EXIT, (exit_leg(10),), snapshot(10, TRAIL_95), {}),
    "trim": (Action.TRIM, (exit_leg(4),), snapshot(10, TRAIL_95), {}),
    "hold_trail": (Action.HOLD, (), snapshot(10, TRAIL_95), {}),
    "hold_stp": (Action.HOLD, (), snapshot(10, STP_95), {}),
    "hold_bare": (Action.HOLD, (), snapshot(10), {}),
    "as_of_ratchet": (Action.HOLD, (), snapshot(10, TRAIL_93), {S1: ("98", "103", "94.5", "102")}),
    "limit_18": (Action.HOLD, (), snapshot(10, STP_95, plan=PLAN_20, sessions=18), {}),
    "limit_17": (Action.HOLD, (), snapshot(10, STP_95, plan=PLAN_20, sessions=17), {}),
    "limit_10": (Action.HOLD, (), snapshot(10, STP_95, plan=PLAN_20, sessions=10), {}),
    "trail_18": (Action.HOLD, (), snapshot(10, TRAIL_95, plan=PLAN_20, sessions=18), {}),
    "gap": (Action.HOLD, (), snapshot(10, TRAIL_95), {S1: ("93", "103", "92", "102")}),
    "end_low": (Action.HOLD, (), snapshot(10, STP_95), {END: ("110", "112", "94", "111")}),
    "stp_stop": (Action.HOLD, (), snapshot(10, STP_97), {}),
    "pullback": (Action.HOLD, (), snapshot(10, TRAIL_97_50), {}),  # high-water 102.50, above T's close (P3-B2, 6)
}
# name -> decision path (end, session, price, how), its return, sell_next_open's and hold_to_horizon's (known answers)
EXPECTED: dict[str, tuple[tuple[str, dt.date, str, str], str, str, str]] = {
    "exit": (("NEXT_OPEN", S1, "98", "open"), "-0.022000", "-0.022000", "0.097880"),
    "trim": (("NEXT_OPEN", S1, "98", "open"), "-0.023505", "-0.023505", "0.096375"),
    "hold_trail": (("STOP", S2, "97", "stop"), "-0.031990", "-0.022000", "0.097880"),
    "hold_stp": (("HORIZON", END, "110", "open"), "0.097880", "-0.022000", "0.097880"),
    "hold_bare": (("HORIZON", END, "110", "open"), "0.097880", "-0.022000", "0.097880"),
    "as_of_ratchet": (("STOP", S1, "95", "stop"), "-0.051970", "-0.022000", "0.097880"),
    "limit_18": (("TIME_LIMIT", S3, "101", "open"), "0.007970", "-0.022000", "0.097880"),
    "limit_17": (("TIME_LIMIT", END, "110", "open"), "0.097880", "-0.022000", "0.097880"),
    "limit_10": (("HORIZON", END, "110", "open"), "0.097880", "-0.022000", "0.097880"),
    "trail_18": (("STOP", S2, "97", "stop"), "-0.031990", "-0.022000", "0.097880"),
    "gap": (("STOP", S1, "93", "gap"), "-0.071950", "-0.071950", "0.097880"),
    "end_low": (("HORIZON", END, "110", "open"), "0.097880", "-0.022000", "0.097880"),
    "stp_stop": (("STOP", S1, "97", "stop"), "-0.031990", "-0.022000", "0.097880"),
    "pullback": (("STOP", S1, "97.5", "stop"), "-0.026995", "-0.022000", "0.097880"),
}


def built(name: str, *, missing: tuple = ()) -> tuple[dict, dict]:
    """Case ``name``'s decision record and its outcome at END's close: measured, or censored with ``missing`` bars."""
    action, legs, position, changes = CASES[name]
    record = decided(action, *legs, position=position)
    view = view_at(store_with(changes, missing=missing))
    return record, (censor(record, view, CAL, H, COSTS) if missing else measure(record, view, CAL, H, COSTS))


def path(end: str, session: dt.date, price: str, how: str) -> dict:
    return {"end": end, "entry": None, "exit": {"session": session, "price": D(price), "how": how}}


# ------------------------------------------------------------------ K1: held_return


def test_held_return_known_answers() -> None:
    """The design's K1 figures (module docstring): the sale half of ``net_return`` over the shares' value at the
    mark, with no buy charged."""
    mark = D("100.00")
    assert held_return(10, mark, END, D("110.00"), COSTS, stop=False) == D("0.097880")
    assert held_return(10, mark, S1, D("98.00"), COSTS, stop=False) == D("-0.022000")
    assert held_return(10, mark, S2, D("97.00"), COSTS, stop=True) == D("-0.031990")
    assert held_return(10, mark, S1, D("93.00"), COSTS, stop=True) == D("-0.071950")
    assert held_return(4, mark, S1, D("98.00"), COSTS, stop=False) == D("-0.023505")
    assert held_return(4, mark, END, D("110.00"), COSTS, stop=False) == D("0.096375")
    for bad in (D("0"), D("-1"), D("NaN")):
        with pytest.raises(OutcomeInvalid, match="from a mark above zero"):
            held_return(10, bad, S1, D("98"), COSTS, stop=False)
    for bad_quantity in (0, True):  # True == 1, so only the int check refuses a bool (Juno's build review, P3-B2, 1)
        with pytest.raises(OutcomeInvalid, match="on 1 share or more"):
            held_return(bad_quantity, mark, S1, D("98"), COSTS, stop=False)  # type: ignore[arg-type]


def test_a_phantom_buy_would_charge_a_held_return_what_never_happens() -> None:
    """§3b's reason for a base of its own: a 3-share round trip at $100.00 returns -0.008662 with a buy charged; held,
    the same sale at the same price returns only the sale's costs: 3 x 99.90 = 299.70, less 1.00 and 0.01 of fees."""
    assert net_return(3, S1, D("100"), S1, D("100"), COSTS, stop=False) == D("-0.008662")
    assert held_return(3, D("100"), S1, D("100"), COSTS, stop=False) == D("-0.004367")  # 298.69 / 300.00


# ------------------------------------------------------------------ K2: the snapshot


class BuyThenHold:
    """A BUY of 10 at T's open under a 5.00 trailing stop and a 20-session plan, then a HOLD at every close while held;
    it records the simulator's own stop levels when each HOLD is decided (before that close's ratchet)."""

    name = "buy-then-hold.v1"

    def __init__(self, executor: SimExecutor) -> None:
        self.executor, self.levels = executor, {}  # type: ignore[var-annotated]

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        if ctx.holdings.get(SID):
            self.levels[ctx.session] = [o.stop_level for o in self.executor.working if o.kind is Kind.TRAILING_STOP]
            return [Proposal(f"{ctx.session}/hold", ctx.session, SID, Action.HOLD, WHY)]
        if ctx.session == T:
            return [Proposal(f"{T}/buy", T, SID, Action.BUY, WHY, plan=PLAN_20, legs=(
                Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10),
                Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("5"))))]
        return [Proposal(f"{ctx.session}/none", ctx.session, SID, Action.NO_TRADE, WHY)]


class KillAt(ApproveAllRisk):
    """The approve-all stub with a kill switch test double: a REDUCE sale of ``quantity`` at ``due``'s close (a TRIM,
    market-on-open, as ``Risk.kill_sales`` proposes it), reviewed like any proposal."""

    halts = ()  # a halt book: run() drives observe_close, kill_sales and cancels

    def __init__(self, due: dt.date, quantity: int) -> None:
        super().__init__("BACKTEST")
        self.due, self.quantity, self.reviewed = due, quantity, []  # type: ignore[var-annotated]

    def observe_close(self, session: dt.date) -> None:
        pass

    def cancels(self) -> tuple[str, ...]:
        return ()

    def kill_sales(self, session: dt.date) -> list[Proposal]:
        if session != self.due:
            return []
        return [Proposal(f"{session}/REDUCE", session, SID, Action.TRIM, (Reason("KILL_REDUCE", "a test REDUCE"),),
                         legs=(exit_leg(self.quantity),))]

    def review(self, proposal: Proposal):  # type: ignore[no-untyped-def]
        self.reviewed.append(proposal.decision_id)
        return super().review(proposal)


class Unplaced(SimExecutor):
    """An executor double that names no opening BUY (no ``Held``) and gives its working orders without ``level``, as an
    executor that predates the field would (P2-3)."""

    def opened(self) -> dict[str, tuple[str, dt.date]]:
        return {}

    def working_orders(self) -> dict[str, tuple[WorkingOrder, ...]]:
        return {sid: tuple(WorkingOrder(o.order_id, o.decision_id, o.security_id, o.leg, o.side, o.kind, o.quantity,
                                        o.limit, o.stop, o.trail, o.tif) for o in orders)
                for sid, orders in super().working_orders().items()}


def backtest(executor_type: type = SimExecutor, risk: Any = None, end: dt.date = S2) -> tuple[list, Any, SimExecutor]:
    store = store_with()
    clock = SimClock(CAL)
    executor = executor_type(Portfolio(cash=D("10000")), COSTS, store=store, mode="BACKTEST")
    rules = BuyThenHold(executor)
    lines = run(timeline(CAL, T, end), clock, MarketView(store, clock), rules, executor,
                risk or ApproveAllRisk("BACKTEST"))
    return lines, rules, executor


def lines_of(lines: list, session: dt.date, kind: str = "decision") -> list[dict]:
    return [line for line in lines if line["kind"] == kind and line.get("as_of", line.get("valid_for_session")) ==
            session.isoformat()]


def test_a_backtests_hold_carries_its_positions_snapshot_with_the_level_before_the_ratchet() -> None:
    """The BUY fills at S1's open (98.00) under a trailing stop started from T's close (100 less 5). At S1's close the
    HOLD's snapshot has the shares, the opening BUY, the session of its first fill, 1 session held, the BUY's plan and
    one protective sell whose level is the simulator's, 95, before S1's close raises it to 97. The BUY at T, when
    nothing was held, has none. The journal is JSON."""
    lines, rules, _ = backtest()
    (buy,), (hold,) = lines_of(lines, T), lines_of(lines, S1)
    assert buy["action"] == "BUY" and buy["position"] is None
    assert rules.levels[S1] == [D("95")]  # SimOrder.stop_level when the HOLD was decided
    assert hold["action"] == "HOLD" and hold["position"] == {
        "quantity": 10, "opened_by": f"{T}/buy", "opened": S1.isoformat(), "sessions": 1,
        "plan": {"version": "exit.v1", "hold_sessions": 20, "exit_before_release": True},
        "sells": [{"leg": "protective", "kind": "TRAIL", "quantity": 10, "level": "95.000000", "limit": None,
                   "trail": "5"}],
        "unreadable": []}  # the store keeps 6 places: the high-water mark is its close, 100.000000
    assert json.loads(json.dumps(lines)) == lines


def test_the_holds_outcome_sells_where_the_simulator_sold() -> None:
    """Parity: the HOLD at S1 measured on its snapshot (mark: S1's close, 102.00) is stopped at 97.00 on S2's low, as
    the simulator's own stop was: 968.01 over 1020.00, -0.050971."""
    lines, _, executor = backtest()
    (hold,) = lines_of(lines, S1)
    out = measure(hold, view_at(store_with(), dt.date(2026, 2, 9)), CAL, H, COSTS)
    (sale,) = [f for f in executor.fills if f.side is Side.SELL]
    assert out["paths"]["decision"]["exit"] == {"session": sale.session, "price": sale.price, "how": "stop"}
    assert out["returns"]["decision"] == D("-0.050971") and out["mark"] == {"session": S1, "price": D("102")}


def test_a_kill_switch_trim_at_the_same_close_carries_the_same_snapshot() -> None:
    lines, _, _ = backtest(risk=KillAt(S1, 4))
    trim, hold = lines_of(lines, S1)
    assert (trim["action"], hold["action"]) == ("TRIM", "HOLD") and trim["position"] == hold["position"]
    assert D(trim["position"]["sells"][0]["level"]) == D("95")


def test_the_snapshot_never_stops_a_run_p2_3() -> None:
    """An executor that names no opening BUY and gives its stop without ``level``, with a kill switch REDUCE due at
    that close: the decision lines are still written, with the fields it could not read null and named; the REDUCE
    sale is still reviewed and submitted (sold at S2's open); the HOLD's outcome is later a named defect, while the
    TRIM's, which reads only its shares, is measured: 4 sold at S2's open, 99.00, from S1's close of 102.00 (395.604 -
    1.01 = 394.594 over 408.00: -0.032858)."""
    risk = KillAt(S1, 4)
    lines, _, executor = backtest(Unplaced, risk)
    trim, hold = lines_of(lines, S1)
    assert hold["position"] == trim["position"] == {
        "quantity": 10, "opened_by": None, "opened": None, "sessions": None, "plan": None,
        "sells": [{"leg": "protective", "kind": "TRAIL", "quantity": 10, "level": None, "limit": None, "trail": "5"}],
        "unreadable": ["opened_by", "opened", "sessions", "plan", "sells[0].level"]}
    assert risk.reviewed == [f"{T}/buy", f"{S1}/REDUCE"] and lines_of(lines, S1, "risk_review")
    assert [(f.session, f.quantity, f.price) for f in executor.fills if f.side is Side.SELL][0] == (S2, 4, D("99"))
    later = view_at(store_with(), dt.date(2026, 2, 9))
    with pytest.raises(OutcomeRefused, match="could not read") as refused:
        measure(hold, later, CAL, H, COSTS)
    assert (refused.value.reason, refused.value.limit) == (None, "SNAPSHOT_UNREADABLE")
    sold = measure(trim, later, CAL, H, COSTS)
    assert sold["returns"]["decision"] == D("-0.032858") and sold["position"]["unreadable"] == hold["position"][
        "unreadable"]


def test_a_snapshot_that_cannot_be_built_at_all_still_never_stops_a_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mutant P2-3: whatever goes wrong inside the snapshot of a held security, ``position_of`` answers, naming
    ``position`` unreadable (a security not held stays null), and the run goes on to submit the REDUCE."""
    def broken(ctx: object, sid: str, quantity: object) -> None:
        raise RuntimeError("a reader bug")
    monkeypatch.setattr(journal, "_snapshot", broken)
    lines, _, executor = backtest(risk=KillAt(S1, 4))
    (buy,), (trim, hold) = lines_of(lines, T), lines_of(lines, S1)
    assert buy["position"] is None  # not held: null, never a snapshot that could not be read
    assert hold["position"]["unreadable"] == ["position"] and trim["position"] == hold["position"]
    assert any(f.side is Side.SELL and f.quantity == 4 for f in executor.fills)


def test_what_the_snapshot_cannot_read_becomes_null_and_is_named() -> None:
    """A float from a live reader, an unknown role or kind, a plan that is not an ExitPlan: each null and named; a plan
    of None is only "the BUY carried none" (P3-R2-1). Every value is one the ledger stores."""
    floaty = dataclasses.replace(TRAIL_95, level=95.0)  # type: ignore[arg-type]
    odd = dataclasses.replace(STP_95, leg="")  # the simulator's default role for an order it cannot place
    weird = dataclasses.replace(STP_95, kind="STOP-LIMIT")  # type: ignore[arg-type]
    taken = snapshot(10, floaty, odd, weird, held=Held(SID, 10, "b0", OPENED, 5, {"hold_sessions": 20}))  # type: ignore
    assert taken is not None and taken["plan"] is None
    assert taken["unreadable"] == ["plan", "sells[0].level", "sells[1].leg", "sells[2].kind"]
    assert taken["sells"][2] == {"leg": "protective", "kind": None, "quantity": 10, "level": None, "limit": None,
                                 "trail": None}
    canonical({"position": taken})  # the ledger stores it
    assert snapshot(10, plan=None)["unreadable"] == [] and snapshot(10)["plan"] is None  # type: ignore[index]
    assert snapshot(0) is None and journal.position_of(ctx_at(10), "NYSE:XYZ") is None  # not held
    entry = WorkingOrder("E1", "b9", SID, "entry", Side.BUY, Kind.LIMIT, 5, D("90"), None, None, TimeInForce.DAY)
    assert snapshot(10, entry)["sells"] == []  # type: ignore[index]  # an entry is not a sell


def test_a_level_of_none_hashes_and_a_float_is_the_readers_contract_p3_r2_2() -> None:
    """``portfolio_state_ref`` hashes every working order's fields before any proposal: a ``level`` of None (an
    executor that does not give it) hashes, and a float stops the run there, so S13's and S14's readers give a finite
    Decimal or None (P3-R2-2)."""
    unset = WorkingOrder("S1", "b0", SID, "protective", Side.SELL, Kind.TRAILING_STOP, 10, None, None, D("5"),
                         TimeInForce.GTC)
    assert unset.level is None and len(journal.portfolio_state_ref(ctx_at(10, unset))) == 64
    with pytest.raises(LedgerRefused, match="no floats"):
        journal.portfolio_state_ref(ctx_at(10, dataclasses.replace(unset, level=95.0)))  # type: ignore[arg-type]


# ------------------------------------------------------------------ K3: the builder


@pytest.mark.parametrize("name", sorted(CASES))
def test_held_decisions_known_answers(name: str) -> None:
    (end, session, price, how), own, next_open, held = EXPECTED[name]
    record, out = built(name)
    assert out["paths"]["decision"] == path(end, session, price, how), name
    assert (out["returns"]["decision"], out["returns"]["sell_next_open"], out["returns"]["hold_to_horizon"]) == (
        D(own), D(next_open), D(held)), name
    assert out["paths"]["sell_next_open"] == path("NEXT_OPEN", S1, CASES[name][3].get(S1, BARS[S1])[0], "open")
    assert out["paths"]["hold_to_horizon"] == path("HORIZON", END, "110", "open")
    assert out["basis"] == "HELD_ON_BARS" and out["notional"] is None and out["status"] == "MEASURED"
    assert out["mark"] == {"session": T, "price": D("100")} and out["position"] == record["position"]
    assert out["quantity"] == (4 if name == "trim" else 10)
    assert out["quantity_basis"] == ("HELD" if record["action"] == "HOLD" else "DECISION")
    assert out["bars_known_at"] == CAL.close_utc(END)


def test_the_ratchet_is_the_trailing_stops_only() -> None:
    """The same HOLD under a fixed STP at 95.00 is never hit (lows 96, 96.5, 99), while the trailing stop rises to 97
    after S1's close and sells on S2; with no stop and no plan, the HOLD is its hold control."""
    _, fixed = built("hold_stp")
    _, bare = built("hold_bare")
    assert fixed["paths"]["decision"]["end"] == "HORIZON" and built("hold_trail")[1]["paths"]["decision"]["end"] == \
        "STOP"
    assert bare["paths"]["decision"] == bare["paths"]["hold_to_horizon"]
    assert bare["returns"]["decision"] == bare["returns"]["hold_to_horizon"]


def test_a_mutant_that_skips_the_as_of_ratchet_fails_here(monkeypatch: pytest.MonkeyPatch) -> None:
    """Juno's P3-1: the TRAIL 93/5 stop is lifted to 95 by T's own close, so it sells at 95.00 on S1 (-0.051970);
    without step 1 it would rest at 93 and sell at 97.00 on S2 (-0.031990)."""
    from velocity.engine import outcomes
    real = outcomes.trail_after_close
    calls: list[dt.date] = []

    def skip_the_mark(order, bar):  # type: ignore[no-untyped-def]
        calls.append(bar.session)
        return order if bar.session == T else real(order, bar)
    monkeypatch.setattr(outcomes, "trail_after_close", skip_the_mark)
    _, out = built("as_of_ratchet")
    assert calls[0] == T and out["returns"]["decision"] == D("-0.031990")  # the mutant's answer, not the design's
    monkeypatch.setattr(outcomes, "trail_after_close", real)
    assert built("as_of_ratchet")[1]["returns"]["decision"] == D("-0.051970")


def test_a_trailing_stop_raised_above_the_marks_close_rests_where_it_was_p3_b2() -> None:
    """Juno's build review P3-B2 (6), the commonest real HOLD: a stop raised by an earlier, higher close (102.50 less
    5.00) rests at 97.50 above T's close less the trail, and step 1's ratchet with T's close of 100 leaves it there.
    S1's low of 96.00 sells at 97.50: -0.026995. A high-water rebuilt from the mark (100 less 5) would rest at 95, rise
    to 97 after S1's close and sell on S2 at 97.00 (-0.031990)."""
    record, out = built("pullback")
    assert out["paths"]["decision"] == path("STOP", S1, "97.5", "stop")
    assert out["returns"]["decision"] == D("-0.026995")
    check_outcome(out, stored(record))


def test_a_hold_at_its_time_limit_is_refused() -> None:
    """``sessions`` 20 of a 20-session plan: exit.v1 sells at that close, so a HOLD there is a named defect."""
    for sessions in (20, 21):
        record = decided(Action.HOLD, position=snapshot(10, STP_95, plan=PLAN_20, sessions=sessions))
        with pytest.raises(OutcomeRefused, match="at its time limit exit.v1 sells") as refused:
            measure(record, view_at(store_with()), CAL, H, COSTS)
        assert (refused.value.reason, refused.value.limit) == (None, "AT_TIME_LIMIT")


def _refusal(record: dict) -> OutcomeRefused:
    with pytest.raises(OutcomeRefused) as refused:
        measure(record, view_at(store_with()), CAL, H, COSTS)
    assert refused.value.reason is None  # never censored
    return refused.value


def _hand(position: dict | None, **fields: Any) -> dict:
    """A snapshot edited by hand (no executor makes these), stored as the ledger stores it."""
    return {**stored({"p": position})["p"], **fields}


LIMIT_EXIT = WorkingOrder("X1", "x0", SID, "exit", Side.SELL, Kind.LIMIT, 10, D("120"), None, None, TimeInForce.GTC)
LIMITS: list[tuple[str, Callable[[], dict], str, str]] = [
    ("no position", lambda: decided(Action.HOLD), "NO_POSITION", "has no position snapshot"),
    ("an exit with no position", lambda: decided(Action.EXIT, exit_leg(10)), "NO_POSITION", "no position snapshot"),
    ("no shares", lambda: decided(Action.HOLD, position=_hand(snapshot(10), quantity=0)), "NO_POSITION", "holds 0"),
    ("no Held entry", lambda: decided(Action.HOLD, position=snapshot(10, TRAIL_95, placed=False)),
     "SNAPSHOT_UNREADABLE", "could not read"),
    ("no level", lambda: decided(Action.HOLD, position=snapshot(10, dataclasses.replace(STP_95, level=None))),
     "SNAPSHOT_UNREADABLE", "sells[0].level"),
    ("a snapshot missing a field", lambda: decided(Action.HOLD, position={
        k: v for k, v in _hand(snapshot(10)).items() if k != "plan"}), "SNAPSHOT_UNREADABLE", "cannot be read"),
    ("two exit legs", lambda: decided(Action.EXIT, exit_leg(5), exit_leg(5), position=snapshot(10)), "EXIT_LEGS",
     "one exit leg, not 2"),
    ("a limit exit", lambda: decided(Action.EXIT, exit_leg(10, Kind.LIMIT, "105"), position=snapshot(10)),
     "EXIT_NOT_MOO", "only a market-on-open exit"),
    ("an exit of fewer", lambda: decided(Action.EXIT, exit_leg(8), position=snapshot(10)), "EXIT_SIZE", "of 8 with 10"),
    ("a trim of all", lambda: decided(Action.TRIM, exit_leg(10), position=snapshot(10)), "EXIT_SIZE", "a TRIM fewer"),
    ("a stop for fewer", lambda: decided(Action.HOLD, position=snapshot(10, working(Kind.STOP, 8, level="95"))),
     "SELLS_ANOMALY", "not one stop for exactly"),
    ("two stops", lambda: decided(Action.HOLD, position=snapshot(10, STP_95, dataclasses.replace(TRAIL_95,
                                                                                               order_id="S3"))),
     "SELLS_ANOMALY", "not one stop"),
    ("an exit working", lambda: decided(Action.HOLD, position=snapshot(10, STP_95, LIMIT_EXIT)), "SELLS_ANOMALY",
     "not one stop"),
    ("a stop_fired sale", lambda: decided(Action.HOLD, position=snapshot(10, working(
        Kind.MARKET_ON_OPEN, 10, leg="stop_fired", order_id="F1"))), "STOP_FIRED_WORKING", "rule P"),
    ("a protective market order", lambda: decided(Action.HOLD, position=snapshot(10, working(
        Kind.MARKET_ON_OPEN, 10))), "STOP_UNKNOWN", "rule or level is unknown"),
    ("sessions unknown under a plan", lambda: decided(Action.HOLD, position=_hand(
        snapshot(10, plan=PLAN_20), sessions=None)), "SNAPSHOT_UNREADABLE", "no sessions held"),
]



@pytest.mark.parametrize("label, make, limit, words", LIMITS, ids=[m[0] for m in LIMITS])
def test_each_limit_of_the_rule_is_a_named_defect(label: str, make: Callable[[], dict], limit: str,
                                                   words: str) -> None:
    """Design §2, "Where the rule stops": each refused with no reason (never censored) and the limit it hits."""
    refused = _refusal(make())
    assert refused.limit == limit and limit in HELD_LIMITS and words in str(refused), str(refused)


def test_a_null_working_sell_is_refused_never_skipped_p3_r2_1() -> None:
    """A null entry in ``sells`` would read as "no stop" and price the HOLD unprotected: a named defect instead."""
    position = _hand(snapshot(10, STP_95))
    refused = _refusal(decided(Action.HOLD, position={**position, "sells": [None]}))
    assert refused.limit == "SNAPSHOT_UNREADABLE" and "null working sell" in str(refused)


def test_an_unreadable_plan_is_refused_never_read_as_no_plan_p3_r2_1() -> None:
    """A plan the snapshot cannot copy is not "the BUY carried none": the HOLD would be priced with no time limit. A
    named defect; the same HOLD whose BUY carried no plan is measured (held to the horizon)."""
    bad = Held(SID, 10, "b0", OPENED, 18, object())  # type: ignore[arg-type]
    refused = _refusal(decided(Action.HOLD, position=snapshot(10, STP_95, held=bad)))
    assert refused.limit == "SNAPSHOT_UNREADABLE" and "['plan']" in str(refused)
    out = measure(decided(Action.HOLD, position=snapshot(10, STP_95, plan=None, sessions=18)),
                  view_at(store_with()), CAL, H, COSTS)
    assert out["paths"]["decision"]["end"] == "HORIZON"


def test_a_mark_bar_corrected_later_is_the_newest_bar_read_p3_b2() -> None:
    """Juno's build review P3-B2 (4), the round-1 P3-2: T's bar corrected at 02-09's close (the same prices), read at
    02-09. The mark is the newest bar read, so ``bars_known_at`` is 02-09's close (21:00 UTC), not END's."""
    store = store_with()
    store.add([make_bar(SID, "LHX", T, *BARS[T], 1_000_000, "a correction", CAL.close_utc(AFTER))])
    record = decided(Action.HOLD, position=snapshot(10, STP_95))
    out = measure(record, view_at(store, AFTER), CAL, H, COSTS)
    assert out["bars_known_at"] == CAL.close_utc(AFTER) == dt.datetime(2026, 2, 9, 21, tzinfo=UTC)
    assert out["mark"] == {"session": T, "price": D("100")} and out["returns"]["decision"] == D("0.097880")
    check_outcome(out, stored(record))


def test_before_the_end_sessions_close_it_is_not_yet() -> None:
    record, _ = built("hold_trail")
    with pytest.raises(OutcomeNotYet):
        measure(record, view_at(store_with(), S3), CAL, H, COSTS)


# name -> (case, missing bars, kept path or None, last_bar_session)
CENSORED: dict[str, tuple[str, tuple, dict | None, dt.date]] = {
    "exit_s3": ("exit", (S3,), {**path("NEXT_OPEN", S1, "98", "open"), "return": D("-0.022000")}, END),
    "stopped_then_s3": ("hold_trail", (S3,), {**path("STOP", S2, "97", "stop"), "return": D("-0.031990")}, END),
    "time_limit_then_end": ("limit_18", (END,), {**path("TIME_LIMIT", S3, "101", "open"), "return": D("0.007970")},
                            S3),
    "hold_s1": ("hold_trail", (S1,), None, END),
    "mark_missing": ("hold_trail", (T,), None, END),
    "exit_mark_missing": ("exit", (T,), None, END),
    "exit_s1": ("exit", (S1,), None, END),  # its sale's own bar missing: nothing kept, mark null (P3-B2, 5)
}


@pytest.mark.parametrize("name", sorted(CENSORED))
def test_held_censorings_keep_what_the_bars_fixed(name: str) -> None:
    """Every held censoring keeps its position; a path, its mark, quantity and costs, only when the bars before the gap
    fixed it (an EXIT's next-open sale; a HOLD's stop or time limit); a missing mark keeps nothing."""
    case, missing, kept, seen = CENSORED[name]
    record, out = built(case, missing=missing)
    assert out["status"] == "CENSORED" and out["censored"]["reason"] == "MISSING_BAR"
    assert out["censored"]["decision"] == kept and out["censored"]["last_bar_session"] == seen
    assert out["position"] == record["position"] and out["returns"] is None and out["paths"] is None
    assert (out["mark"] is None) == (kept is None) == (out["quantity"] is None) == (out["costs"] is None)
    if kept is not None:
        assert out["mark"] == {"session": T, "price": D("100")}


# ------------------------------------------------------------------ K4: the ledger


def ledger(tmp_path: Path, *records: dict, mode: str = "BACKTEST") -> AppendLog:
    log = AppendLog.open(tmp_path / "ledger.jsonl", mode=mode)
    for record in records:
        log.append("decision", record, now=CAL.close_utc(T))
    return log


@pytest.mark.parametrize("name", sorted(CASES) + sorted(CENSORED))
def test_each_held_outcome_appends_and_reads_back_unchanged(tmp_path: Path, name: str) -> None:
    record, out = built(CENSORED[name][0], missing=CENSORED[name][1]) if name in CENSORED else built(name)
    with ledger(tmp_path, record) as log:
        written = log.append("outcome", out, now=CAL.close_utc(END))
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="BACKTEST") as log:
        (kept,) = log.records("outcome")
        decision = next(log.records("decision"))
    assert kept == written and kept["position"] == decision["position"] == stored(record)["position"]
    assert {k: v for k, v in kept.items() if k not in journal.LEDGER_OWN + ("kind",)} == stored(out)


def _at(out: dict, where: str) -> tuple[Any, str]:
    *parents, leaf = where.split(".")
    node: Any = out
    for key in parents:
        node = node[int(key)] if isinstance(node, list) else node[key]
    return node, leaf


def _set(where: str, value: Any) -> Callable[[dict], None]:
    def change(out: dict) -> None:
        node, leaf = _at(out, where)
        node[int(leaf) if isinstance(node, list) else leaf] = value
    return change


def _then(*changes: Callable[[dict], None]) -> Callable[[dict], None]:
    def change(out: dict) -> None:
        for c in changes:
            c(out)
    return change


def _repriced(*names: str) -> Callable[[dict], None]:
    """Each named path's return priced again from its changed sale, so a test reaches the check after the money's."""
    def change(out: dict) -> None:
        schedule = Schedule(**out["costs"])
        mark = out["mark"]["price"]
        for name in names:
            if name == "kept":
                held = out["censored"]["decision"]
                held["return"] = held_return(out["quantity"], mark, held["exit"]["session"], held["exit"]["price"],
                                             schedule, stop=held["end"] == "STOP")
                continue
            sold = out["paths"][name]
            out["returns"][name] = held_return(out["quantity"], mark, sold["exit"]["session"], sold["exit"]["price"],
                                               schedule, stop=sold["end"] == "STOP")
    return change


def _sale(session: dt.date, price: str, how: str) -> dict:
    return {"session": session, "price": D(price), "how": how}


def _keep(end: str, session: dt.date, price: str, how: str) -> Callable[[dict], None]:
    return _then(_set("censored.decision", {**path(end, session, price, how), "return": D("0")}), _repriced("kept"))


# (label, case or censored case, change, words): each refused, and nothing written (rules 1 to 11)
MUTANTS: list[tuple[str, str, Callable[[dict], None], str]] = [
    # rule 1: the action and the basis, both ways
    ("basis", "hold_trail", _set("basis", "PROPOSED_LEGS_ON_BARS"), "the basis of a HOLD is HELD_ON_BARS"),
    # rule 2: the position
    ("position differs", "hold_trail", _set("position.sells.0.level", D("94")), "position is not its decision's"),
    ("position gone", "exit", _set("position", None), "position is not its decision's"),
    # rule 3: the mark
    ("mark session", "hold_trail", _set("mark.session", S1), "the mark is the close of 2026-02-02"),
    ("mark price", "hold_trail", _set("mark.price", D("101")), "its sale at the record's quantity, mark and costs"),
    ("mark zero", "hold_trail", _set("mark.price", D("0")), "mark.price is above zero"),
    ("mark gone", "exit", _set("mark", None), "mark names exactly"),
    # rule 4: the size
    ("quantity", "hold_trail", _set("quantity", 9), "measured on the 10 shares held"),
    ("quantity basis", "hold_trail", _set("quantity_basis", "DECISION"), "measured on the 10 shares held: HELD"),
    ("trim quantity", "trim", _set("quantity", 5), "measured on its exit leg's quantity"),
    ("exit basis", "exit", _set("quantity_basis", "HELD"), "on its exit leg's quantity (10): DECISION"),
    ("a notional", "exit", _set("notional", D("10000")), "with no notional"),
    # rule 5: the costs (DEV and BACKTEST take any schedule; the floor is test_paper's)
    ("costs field", "exit", _set("costs.fx", D("0")), "costs names exactly"),
    # rule 6: the returns
    ("return off", "hold_trail", _set("returns.decision", D("-0.031991")), "mark and costs gives -0.031990"),
    ("control return off", "exit", _set("returns.hold_to_horizon", D("0.097881")), "gives 0.097880"),
    ("7 places", "exit", _set("returns.sell_next_open", D("-0.0220000")), "rounded to 6 places"),
    ("return missing", "exit", lambda out: out["returns"].pop("decision"), "returns names exactly"),
    # rule 7: the controls
    ("next open on another session", "exit", _then(_set("paths.sell_next_open.exit", _sale(S2, "99", "open")),
                                                   _set("paths.decision.exit", _sale(S2, "99", "open")),
                                                   _repriced("sell_next_open", "decision")),
     "is sold at the next open: 2026-02-03's"),
    ("hold control stopped", "hold_trail", _then(_set("paths.hold_to_horizon", path("STOP", S2, "97", "stop")),
                                                 _repriced("hold_to_horizon")), "held to 2026-02-06's open"),
    ("next open control at the horizon", "hold_stp", _then(_set("paths.sell_next_open", path("HORIZON", END, "110",
                                                                                              "open")),
                                                            _repriced("sell_next_open")), "is sold at 2026-02-03"),
    ("horizon on another session", "hold_stp", _then(_set("paths.hold_to_horizon.exit", _sale(S3, "101", "open")),
                                                     _repriced("hold_to_horizon")), "sold at 2026-02-06's open"),
    ("an entry fill", "hold_stp", _set("paths.decision.entry", _sale(S1, "98", "open")), "has no entry fill"),
    ("unknown end", "hold_stp", _set("paths.decision.end", "TARGET"), "end is one of"),
    ("sold before the window", "hold_trail", _then(_set("paths.decision.exit", _sale(T, "97", "stop")),
                                                   _repriced("decision")), "sells from the next session"),
    ("a stop sold at the open", "hold_trail", _set("paths.decision.exit.how", "open"), "sold at the stop or through"),
    ("an open sold at a stop", "hold_stp", _set("paths.decision.exit.how", "stop"), "sold at an open"),
    # rule 8: the decision path
    ("exit path apart", "exit", _then(_set("paths.decision", path("HORIZON", END, "110", "open")),
                                      _repriced("decision")), "the sell_next_open control's"),
    ("trim path apart", "trim", _then(_set("paths.decision", path("STOP", S2, "97", "stop")), _repriced("decision")),
     "the sell_next_open control's"),
    ("a hold at the next open", "hold_stp", _then(_set("paths.decision", path("NEXT_OPEN", S1, "98", "open")),
                                                  _repriced("decision")), "not sold at the next open"),
    ("stp sold over its level", "stp_stop", _then(_set("paths.decision.exit.price", D("97.5")), _repriced("decision")),
     "a sell stop at 97 sells at it"),
    ("stp stop sold under its level", "stp_stop", _then(_set("paths.decision.exit.price", D("96.5")),
                                                        _repriced("decision")), "a sell stop at 97 sells at it"),
    ("stp gapped over its level", "stp_stop", _then(_set("paths.decision.exit", _sale(S1, "97.5", "gap")),
                                                    _repriced("decision")), "a sell stop at 97 sells at it"),
    ("a stop on end_session", "hold_trail", _then(_set("paths.decision.exit.session", END), _repriced("decision")),
     "ends at its stop on 2026-02-06"),
    ("a stop with no stop working", "hold_bare", _then(_set("paths.decision", path("STOP", S2, "97", "stop")),
                                                       _repriced("decision")), "only a HOLD with a protective stop"),
    ("trail sold under its level", "hold_trail", _then(_set("paths.decision.exit.price", D("94.9")),
                                                       _repriced("decision")), "trailing stop resting at 95"),
    ("time limit off its session", "limit_18", _then(_set("paths.decision.exit", _sale(S2, "99", "open")),
                                                     _repriced("decision")), "its plan's, at the open of 2026-02-05"),
    ("time limit with no plan", "hold_stp", _then(_set("paths.decision", path("TIME_LIMIT", S3, "101", "open")),
                                                  _repriced("decision")), "its plan's, at the open of None"),
    ("horizon past the limit", "limit_18", _then(_set("paths.decision", path("HORIZON", END, "110", "open")),
                                                 _repriced("decision")), "inside the window: not held to the horizon"),
    ("stop after the limit", "trail_18", _then(_set("paths.decision.exit", _sale(S3, "99", "stop")),
                                               _repriced("decision")), "the plan's time limit sells first"),
    # rule 9: paths that read one open agree
    ("a gap off the next open", "gap", _then(_set("paths.decision.exit.price", D("92")), _repriced("decision")),
     "sells at 2026-02-03's open at 92"),
    ("a time limit off the end's open", "limit_17", _then(_set("paths.decision.exit.price", D("111")),
                                                          _repriced("decision")), "sells at 2026-02-06's open at 111"),
    # rules 10 and 11: censorings
    ("a kept path's position gone", "exit_s3", _set("position", None), "position is not its decision's"),
    ("a censoring's position differs", "hold_s1", _set("position.quantity", 9), "position is not its decision's"),
    ("a kept path with no mark", "stopped_then_s3", _set("mark", None), "mark names exactly"),
    ("a mark with no kept path", "hold_s1", _set("mark", {"session": T, "price": D("100")}), "has no mark"),
    ("kept next open before the entry session", "exit_s3", _set("censored.last_bar_session", T),
     "after the newest session with a bar, 2026-02-02"),
    ("kept after the last bar", "time_limit_then_end", _set("censored.last_bar_session", S2),
     "after the newest session with a bar"),
    ("kept horizon", "hold_s1", _then(_set("quantity", 10), _set("quantity_basis", "HELD"), _set("costs", dataclasses.asdict(COSTS)),
                                      _set("mark", {"session": T, "price": D("100")}),
                                      _keep("HORIZON", END, "110", "open")), "kept path ends at STOP or TIME_LIMIT"),
    ("kept exit at a stop", "exit_s3", _keep("STOP", S2, "97", "stop"), "kept path ends at NEXT_OPEN"),
    ("kept time limit on the end", "time_limit_then_end", _then(_set("censored.last_bar_session", END),
                                                                _set("bars_known_at", CAL.close_utc(END)),
                                                                _keep("TIME_LIMIT", END, "110", "open")),
     "sells on 2026-02-06, the last session"),
    ("kept time limit off its session", "time_limit_then_end", _keep("TIME_LIMIT", S2, "99", "open"),
     "its plan's, at the open of 2026-02-05"),
    ("kept return off", "stopped_then_s3", _set("censored.decision.return", D("-0.031991")), "gives -0.031990"),
]


def _built(name: str) -> tuple[dict, dict]:
    return built(CENSORED[name][0], missing=CENSORED[name][1]) if name in CENSORED else built(name)


@pytest.mark.parametrize("label, name, change, words", MUTANTS, ids=[m[0] for m in MUTANTS])
def test_a_changed_held_outcome_is_refused_and_nothing_is_written(tmp_path: Path, label: str, name: str,
                                                                 change: Callable[[dict], None], words: str) -> None:
    record, out = _built(name)
    changed = copy.deepcopy(out)
    change(changed)
    assert repr(changed) != repr(out), f"{label}: the mutant changed nothing"
    with ledger(tmp_path, record) as log:
        before = (tmp_path / "ledger.jsonl").read_bytes()
        with pytest.raises(LedgerRefused, match=re.escape(words)):
            log.append("outcome", changed, now=CAL.close_utc(END))
        assert (tmp_path / "ledger.jsonl").read_bytes() == before
        log.append("outcome", out, now=CAL.close_utc(END))  # the unchanged record still appends


def test_an_exit_of_fewer_and_a_trim_of_all_are_refused_p3_4() -> None:
    """The builder refuses both (``EXIT_SIZE``); the ledger refuses a record that claims either for its decision."""
    _, trim = built("trim")  # 4 of 10
    exit_8 = stored(decided(Action.EXIT, exit_leg(4), position=snapshot(10, TRAIL_95)))
    with pytest.raises(OutcomeInvalid, match=r"an EXIT sells every share held \(10\), not 4"):
        check_outcome({**trim, "action": "EXIT", "decision_id": exit_8["decision_id"]}, exit_8)
    _, exit_10 = built("exit")
    trim_10 = stored(decided(Action.TRIM, exit_leg(10), position=snapshot(10, TRAIL_95)))
    with pytest.raises(OutcomeInvalid, match="a TRIM sells fewer than the 10 shares held, not 10"):
        check_outcome({**exit_10, "action": "TRIM", "decision_id": trim_10["decision_id"]}, trim_10)


def test_a_censoring_is_held_to_a_trims_or_exits_leg_limits_too_p3_b1() -> None:
    """Juno's build review P3-B1: a censoring that keeps no path is held to the builder's leg limits too, so a decision
    the builder refuses as a named defect never becomes a censoring: a TRIM of every share, an EXIT of fewer, a limit
    EXIT, an EXIT of two legs. A leg's quantity that is not a whole number is refused, never a TypeError."""
    position = snapshot(10, TRAIL_95)
    one_leg = "an EXIT is measured on its one market-on-open exit leg"
    for action, legs, limit, words in [
        (Action.TRIM, (exit_leg(10),), "EXIT_SIZE", "a TRIM sells fewer than the 10 shares held, not 10"),
        (Action.EXIT, (exit_leg(8),), "EXIT_SIZE", "an EXIT sells every share held (10), not 8"),
        (Action.EXIT, (exit_leg(10, Kind.LIMIT, "105"),), "EXIT_NOT_MOO", one_leg),
        (Action.EXIT, (exit_leg(5), exit_leg(5)), "EXIT_LEGS", one_leg),
    ]:
        record = decided(action, *legs, position=position)
        assert _refusal(record).limit == limit  # the builder: a named defect, never censored
        _, out = built(action.value.lower(), missing=(T,))  # the builder's censoring of a good one: nothing kept
        assert out["status"] == "CENSORED" and out["censored"]["decision"] is None and out["mark"] is None
        check_outcome(out, stored(built(action.value.lower())[0]))
        with pytest.raises(OutcomeInvalid, match=re.escape(words)):
            check_outcome(out, stored(record))
    trim = stored(decided(Action.TRIM, exit_leg(4), position=position))
    trim["legs"][0]["quantity"] = "4"
    with pytest.raises(OutcomeInvalid, match="exit leg sells a whole number of shares, 1 or more, not '4'"):
        check_outcome(built("trim", missing=(T,))[1], trim)


def test_a_leg_the_builder_cannot_read_is_refused_by_the_ledger_too_p3_r2_1() -> None:
    """Juno's build review round 2, P3-R2-1: the leg check counts the decision's raw legs (a null leg beside the exit
    leg is not filtered away), wants 1 share or more, a SELL side and the ``exit`` role, in a censoring too."""
    position = snapshot(10, TRAIL_95)
    out = built("trim", missing=(T,))[1]
    good = stored(decided(Action.TRIM, exit_leg(4), position=position))

    def edited(change) -> dict:
        record = copy.deepcopy(good)
        change(record["legs"])
        return record

    for words, change in [
        ("1 or more", lambda legs: legs[0].update(quantity=0)),
        ("1 or more", lambda legs: legs[0].update(quantity=-3)),
        ("one market-on-open exit leg", lambda legs: legs.append(None)),
        ("one market-on-open exit leg", lambda legs: legs.insert(0, None)),
        ("one market-on-open exit leg", lambda legs: legs[0].update(side="BUY")),
        ("one market-on-open exit leg", lambda legs: legs[0].update(leg="protective")),
    ]:
        with pytest.raises(OutcomeInvalid, match=re.escape(words)):
            check_outcome(out, edited(change))


def test_what_the_snapshot_holds_is_checked_by_the_ledger_too() -> None:
    """A decision whose stored snapshot names an unreadable field, a null sell, no shares, a sell missing a field, a
    HOLD beside a sell the builder refuses (design §2), or no snapshot at all: the outcome is refused, so a hand-built
    record never measures what the builder would not. A limit exit leg likewise."""
    record, out = built("hold_stp")
    plain = stored(record)
    position = plain["position"]
    stop = position["sells"][0]
    fired = {**stop, "leg": "stop_fired", "kind": "MOO", "level": None}
    beside = "a HOLD is measured under one protective STP or TRAIL for exactly the 10 shares held"
    for words, changed in [
        ("could not read ['plan']", {**position, "unreadable": ["plan"]}),
        ("never a null entry", {**position, "sells": [None]}),
        ("1 or more", {**position, "quantity": 0}),
        ("position.sells[] names exactly", {**position, "sells": [{k: v for k, v in stop.items() if k != "level"}]}),
        ("held fewer sessions than its time limit (5 of 5)", {**position, "plan": {
            "version": "exit.v1", "hold_sessions": 5, "exit_before_release": True}}),
        (beside, {**position, "sells": [stop, fired]}),  # a stop_fired sale working
        (beside, {**position, "sells": [fired]}),
        (beside, {**position, "sells": [stop, {**stop, "kind": "TRAIL", "trail": "5"}]}),  # two stops
        (beside, {**position, "sells": [{**stop, "quantity": 8}]}),
        (beside, {**position, "sells": [{**stop, "level": None}]}),
        (beside, {**position, "sells": [{**stop, "kind": "MOO"}]}),
        (beside, {**position, "sells": [{**stop, "kind": "TRAIL"}]}),  # a trail with no trail
        (beside, {**position, "sells": [{**stop, "leg": "exit"}]}),  # protective only (P3-B2, 2)
        (beside, {**position, "sells": [{**stop, "leg": "stop_fired"}]}),
    ]:
        with pytest.raises(OutcomeInvalid, match=re.escape(words)):
            check_outcome({**out, "position": changed}, {**plain, "position": changed})
    with pytest.raises(OutcomeInvalid, match="the decision has none"):
        check_outcome(out, {**plain, "position": None})
    _, exit_10 = built("exit")
    limit_exit = stored(decided(Action.EXIT, exit_leg(10, Kind.LIMIT, "105"), position=snapshot(10, TRAIL_95)))
    with pytest.raises(OutcomeInvalid, match="one market-on-open exit leg"):
        check_outcome({**exit_10, "decision_id": limit_exit["decision_id"]}, limit_exit)


def test_a_trim_or_exit_reads_only_its_shares_of_the_snapshot_p3_r2_1() -> None:
    """A TRIM or EXIT reads nothing of its snapshot but the shares held, so a stop level the executor did not give (a
    PAPER executor before S14) does not refuse it, in the builder or the ledger; its shares unreadable, or the whole
    snapshot, do. A HOLD with the same snapshot is a named defect."""
    unplaced = snapshot(10, dataclasses.replace(TRAIL_95, level=None), placed=False)
    assert unplaced is not None and unplaced["unreadable"] == ["opened_by", "opened", "sessions", "plan",
                                                               "sells[0].level"]
    view = view_at(store_with())
    for action, leg, expected in ((Action.EXIT, exit_leg(10), "-0.022000"), (Action.TRIM, exit_leg(4), "-0.023505")):
        record = decided(action, leg, position=unplaced)
        out = measure(record, view, CAL, H, COSTS)
        check_outcome(out, stored(record))
        assert out["returns"]["decision"] == D(expected)
        for words in (["quantity"], ["position"]):
            hand = {**stored({"p": unplaced})["p"], "unreadable": words}
            assert _refusal(decided(action, leg, position=hand)).limit == "SNAPSHOT_UNREADABLE"
            with pytest.raises(OutcomeInvalid, match="could not read"):
                check_outcome({**out, "position": hand}, {**stored(record), "position": hand})
    assert _refusal(decided(Action.HOLD, position=unplaced)).limit == "SNAPSHOT_UNREADABLE"


def test_a_legs_outcome_never_carries_a_mark_or_a_position_p3_3() -> None:
    """A NO TRADE's, WATCH's or BUY's outcome, measured or censored, is measured on its legs."""
    from test_outcomes_s11_p07 import CAL as OCT, NO_SLIP, decision, store_with as october, view_at as at_end
    from test_outcome_review_round2_s11_p07 import without
    from test_outcomes_s11_p07 import PRICES, S2 as OCT_S2
    record = decision()
    measured = measure(record, at_end(october()), OCT, H, NO_SLIP)
    censored = censor(record, at_end(october(without(PRICES, OCT_S2))), OCT, H, NO_SLIP)
    assert measured["mark"] is None and measured["position"] is None and censored["position"] is None
    for out in (measured, censored):
        for field, value in (("mark", {"session": record["as_of"], "price": D("50")}), ("position", {"quantity": 1})):
            with pytest.raises(OutcomeInvalid, match="it has no mark and no position"):
                check_outcome({**out, field: value}, stored(record))
    with pytest.raises(OutcomeInvalid, match="the basis of a BUY is PROPOSED_LEGS_ON_BARS"):
        check_outcome({**measured, "basis": "HELD_ON_BARS"}, stored(record))


def test_outside_dev_and_backtest_a_held_outcome_is_never_cheaper_than_its_run() -> None:
    """DE3-5 for held outcomes, measured and kept: the costs are refused when cheaper than the run's floor."""
    cheaper = dataclasses.asdict(Schedule(slippage_bps=D("5")))
    for name in ("hold_trail", "stopped_then_s3"):
        record, out = _built(name)
        check_outcome(out, stored(record), floor=COSTS)
        with pytest.raises(OutcomeInvalid, match="cheaper than its run's schedule in slippage_bps"):
            check_outcome({**out, "costs": cheaper}, stored(record), floor=COSTS)


# ------------------------------------------------------------------ K5: the writer


AAA, BBB, CCC = "NYSE:AAA", "NYSE:BBB", "NYSE:CCC"


def bars_of(sid: str, *, missing: tuple = ()) -> list:
    return [make_bar(sid, sid.split(":")[1], d, *p, 1_000_000, "test", CAL.close_utc(d)) for d, p in BARS.items()
            if d not in missing]


def held_decision(sid: str, action: Action, *legs: Leg, position: Any, tag: str = "") -> dict:
    p = Proposal(f"{T}/{sid}/{action.value}{tag}", T, sid, action, WHY, legs=legs)
    return journal.decision_record(p, STAMP, created_at=CAL.close_utc(T), portfolio_state_ref=None, position=position)


def on(sid: str, *orders: WorkingOrder) -> dict | None:
    """``sid``'s snapshot: 10 shares under ``orders``."""
    ctx = DecisionContext(T, CAL.close_utc(T), None, None, {sid: 10}, D("0"),  # type: ignore[arg-type]
                          {sid: tuple(dataclasses.replace(o, security_id=sid) for o in orders)} if orders else {},
                          positions={sid: Held(sid, 10, "b0", OPENED, 5, None)})
    return journal.position_of(ctx, sid)


def writer_ledger(path: Path) -> AppendLog:
    no_trade = journal.decision_record(Proposal(f"{T}/{SID}/NO_TRADE", T, SID, Action.NO_TRADE, WHY), STAMP,
                                       created_at=CAL.close_utc(T), portfolio_state_ref=None)
    fired = on(SID, TRAIL_95, working(Kind.MARKET_ON_OPEN, 10, leg="stop_fired", order_id="F1"))
    records = (held_decision(SID, Action.HOLD, position=on(SID, TRAIL_95)),
               held_decision(SID, Action.EXIT, exit_leg(10), position=on(SID, TRAIL_95)),
               held_decision(SID, Action.TRIM, exit_leg(4), position=on(SID, TRAIL_95)),
               held_decision(AAA, Action.HOLD, position=on(AAA, TRAIL_95)),
               held_decision(BBB, Action.HOLD, position=on(BBB, TRAIL_95)),
               held_decision(CCC, Action.HOLD, position=on(CCC, TRAIL_95)),
               held_decision(SID, Action.HOLD, position=None, tag="-bare"),
               held_decision(SID, Action.HOLD, position=fired, tag="-fired"),
               no_trade)
    log = AppendLog.open(path, mode="BACKTEST")
    for record in records:
        log.append("decision", record, now=CAL.close_utc(T))
    return log


def writer_market() -> BarStore:
    """LHX whole; AAA halted on S3; BBB's END bar not stored yet; CCC's mark bar (T) missing and its END bar too."""
    store = BarStore()
    store.add(bars_of(SID) + bars_of(AAA, missing=(S3,)) + bars_of(BBB, missing=(END,)) + bars_of(CCC, missing=(T,
                                                                                                                  END)))
    return store


def row(**counts: int) -> dict[str, int]:
    return {k: counts.get(k, 0) for k in COUNTS}


def test_held_pairs_are_measured_waited_for_censored_and_named_like_any_other(tmp_path: Path) -> None:
    """At END's close: the HOLD, EXIT and TRIM on LHX are measured (the known answers), and the NO TRADE beside them;
    AAA's halt waits as AWAITING_REPAIR; BBB's END bar, the window's only gap, is END_BAR_PENDING; CCC's END bar is
    its only window gap too, but its mark bar is missing, so it is AWAITING_REPAIR (the mark counts); the HOLD with no
    snapshot and the HOLD beside a fired stop's sale are named defects, the second apart, as rule P's live state. The
    tally reconciles in total and per action."""
    with writer_ledger(tmp_path / "ledger.jsonl") as log:
        tally = write_outcomes(log, view_at(writer_market(), END), CAL, (H,), wired=COSTS, now=CAL.close_utc(END))
        returns = {r["action"]: r["returns"]["decision"] for r in log.records("outcome")}
    assert returns == {"HOLD": "-0.031990", "EXIT": "-0.022000", "TRIM": "-0.023505", "NO_TRADE": "0.000000"}
    assert (tally.total, tally.past, tally.before, tally.measured, tally.censored) == (9, 9, 0, 4, 0)
    assert tally.not_yet == {"HORIZON_OPEN": 0, "END_BAR_PENDING": 1, "AWAITING_REPAIR": 2}
    assert [(d.decision_id, d.limit) for d in tally.defects] == [(f"{T}/{SID}/HOLD-bare", "NO_POSITION"),
                                                                 (f"{T}/{SID}/HOLD-fired", "STOP_FIRED_WORKING")]
    assert "documented live state" in tally.defects[1].why
    assert tally.by_action == {"NO_TRADE": row(past=1, measured=1), "WATCH": row(), "BUY": row(),
                               "HOLD": row(past=6, measured=1, not_yet=3, defects=2),
                               "TRIM": row(past=1, measured=1), "EXIT": row(past=1, measured=1)}
    assert tally.reconciles and tally.written == {"MEASURED": 4}


def test_once_the_patience_is_over_held_gaps_are_censored_keeping_what_the_bars_fixed(tmp_path: Path) -> None:
    """Five sessions after END: AAA's and BBB's trailing stops sold on S2, before their gaps, so their censorings keep
    the stop-out (-0.031990); CCC's mark is missing, so it keeps nothing."""
    later = dt.date(2026, 2, 13)
    assert len(CAL.sessions(END, later)) - 1 == 5
    with writer_ledger(tmp_path / "ledger.jsonl") as log:
        tally = write_outcomes(log, view_at(writer_market(), later), CAL, (H,), wired=COSTS, now=CAL.close_utc(later))
        censored = {r["security_id"]: r for r in log.records("outcome") if r["status"] == "CENSORED"}
    assert {sid: (r["censored"]["decision"] or {}).get("return") for sid, r in censored.items()} == {
        AAA: "-0.031990", BBB: "-0.031990", CCC: None}
    assert censored[CCC]["mark"] is None and censored[CCC]["position"] == censored[AAA]["position"] is not None
    assert tally.censorings == {("MISSING_BAR", True): 2, ("MISSING_BAR", False): 1}
    assert tally.by_action["HOLD"] == row(past=6, measured=1, censored=3, defects=2) and tally.reconciles


def test_a_tally_whose_actions_do_not_add_up_does_not_reconcile() -> None:
    """``reconciles`` checks each action and their sum, not only the totals."""
    good = Tally(END, (H,), 2, 2, 0, 2, 0, {}, (), {}, (), {}, (), {"HOLD": row(past=1, measured=1),
                                                                   "BUY": row(past=1, measured=1)})
    assert good.reconciles
    assert not dataclasses.replace(good, by_action={"HOLD": row(past=1, measured=2), "BUY": row(past=1)}).reconciles
    assert not dataclasses.replace(good, by_action={"HOLD": row(past=1, measured=1)}).reconciles
    assert not dataclasses.replace(good, total=3).reconciles
