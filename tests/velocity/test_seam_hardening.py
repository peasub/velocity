"""Juno's S11-P01 review, findings 1-7: the decision seam fails closed (docs/reviews/S11-P01_REVIEW_2026-10-12.md).

Every test here is one of Juno's probes, which used to succeed and must now be refused.
"""

from __future__ import annotations

import copy
import dataclasses
import datetime as dt
import pickle
from decimal import Decimal as D

import pytest

from test_orchestrator_seam import CAL, LOADED, SID, WHY, AlwaysBuy, market
from velocity.engine.clock import SimClock, timeline
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, run
from velocity.engine.view import MarketView, ResearchView
from velocity.orchestrator import Action, DecisionContext, Leg, Proposal, Reason
from velocity.risk.approval import Approval, Vetoed, issue, verify
from velocity.risk.stub import ApproveAllRisk

DAY0 = dt.date(2026, 9, 1)


def buy(qty: int = 10, decision_id: str = "d1", session: dt.date = DAY0) -> Proposal:
    return Proposal(decision_id, session, SID, Action.BUY, WHY, legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, qty),))


def executor(mode: str = "BACKTEST") -> tuple[SimExecutor, list[dt.date]]:
    store, days = market()
    return SimExecutor(Portfolio(cash=D("100000")), store=store,
                       mode=mode), days


# --------------------------------------------------------------------------- finding 1


def test_an_approval_cannot_be_copied_changed_or_forged() -> None:
    a = ApproveAllRisk("BACKTEST").review(buy())
    bigger = (Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10_000_000),)
    with pytest.raises(TypeError):
        dataclasses.replace(a, legs=bigger)  # the idiomatic way to "trim" a frozen value
    for clone in (copy.copy, copy.deepcopy, pickle.dumps):
        with pytest.raises(TypeError):
            clone(a)
    with pytest.raises(TypeError, match="only velocity.risk"):
        Approval("x", "d1", SID, bigger, "APPROVED", "BACKTEST", WHY, "h", DAY0)
    with pytest.raises(TypeError, match="subclassed"):
        type("Fake", (Approval,), {})
    forged = object.__new__(Approval)
    for f in dataclasses.fields(Approval):
        object.__setattr__(forged, f.name, getattr(a, f.name))
    object.__setattr__(forged, "legs", bigger)
    with pytest.raises(TypeError, match="changed"):
        verify(forged)
    object.__setattr__(a, "legs", bigger)  # an issued approval changed afterwards
    with pytest.raises(TypeError, match="changed"):
        verify(a)


def test_one_approval_id_names_one_approval() -> None:
    fields = dict(approval_id="RISK-unique-1", decision_id="d1", security_id=SID, verdict="APPROVED",
                  mode="BACKTEST", reasons=WHY, risk_hash="h", valid_for_session=DAY0,
                  legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1),))
    assert verify(issue(**fields))
    with pytest.raises(ValueError, match="another approval"):
        issue(**{**fields, "legs": (Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 2),)})


def test_the_executor_refuses_anything_verify_refuses() -> None:
    ex, days = executor()
    forged = object.__new__(Approval)
    with pytest.raises(TypeError):
        ex.submit([forged], days[0])
    assert ex.working == []


# --------------------------------------------------------------------------- finding 2


def test_an_approval_is_used_once_and_a_refused_batch_queues_nothing() -> None:
    ex, days = executor()
    a = ApproveAllRisk("BACKTEST").review(buy(session=days[0]))
    with pytest.raises(SeamError, match="already used"):
        ex.submit([a, a], days[0])
    assert ex.working == []  # all or nothing
    ex.submit([a], days[0])
    with pytest.raises(SeamError, match="already used"):
        ex.submit([a], days[0])
    assert len(ex.working) == 1


def test_an_approval_of_another_mode_is_refused_and_the_stub_mode_is_fixed() -> None:
    ex, days = executor("BACKTEST")
    with pytest.raises(SeamError, match="DEV"):
        ex.submit([ApproveAllRisk("DEV").review(buy(session=days[0]))], days[0])
    with pytest.raises(TypeError):
        ApproveAllRisk()  # type: ignore[call-arg]  # no default mode
    stub = ApproveAllRisk("BACKTEST")
    with pytest.raises(AttributeError):
        stub.mode = "LIVE"  # type: ignore[misc]
    with pytest.raises(ValueError):
        SimExecutor(Portfolio(cash=D("1")), store=ex.store, mode="LIVE")


class Twice:
    fees = None  # no cost schedule, named for run()'s fee check (R3-4)

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        p = buy(decision_id=f"{ctx.session}:{SID}", session=ctx.session)
        return [p, p]


class PaperExecutor:
    mode = "PAPER"


def test_run_refuses_a_repeated_decision_and_the_stub_with_an_account_executor() -> None:
    store, days = market()
    clock = SimClock(CAL)
    view = MarketView(store, clock, vintage=LOADED)
    ex = SimExecutor(Portfolio(cash=D("100000")), store=store, mode="BACKTEST")
    with pytest.raises(SeamError, match="already decided"):
        run(timeline(CAL, days[0], days[-1]), clock, view, Twice(), ex, ApproveAllRisk("BACKTEST"))
    other = SimClock(CAL)
    with pytest.raises(SeamError, match="stub"):
        run(timeline(CAL, days[0], days[-1]), other, MarketView(store, other), AlwaysBuy(),
            PaperExecutor(), ApproveAllRisk("BACKTEST"))  # type: ignore[arg-type]


# --------------------------------------------------------------------------- finding 3


class Interleaved:
    """Juno's generator: one share proposed, then the list changed after the review."""

    fees = None  # no cost schedule, named for run()'s fee check (R3-4)

    def decide(self, ctx: DecisionContext):  # type: ignore[no-untyped-def]
        legs = [Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1)]
        yield Proposal(f"{ctx.session}:{SID}", ctx.session, SID, Action.BUY, WHY, legs=legs)  # type: ignore[arg-type]
        legs[0] = Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 50_000)


def test_what_executes_is_what_risk_reviewed() -> None:
    store, days = market(2)
    clock = SimClock(CAL)
    view = MarketView(store, clock, vintage=LOADED)
    ex = SimExecutor(Portfolio(cash=D("10000000")), store=store, mode="BACKTEST")
    run(timeline(CAL, days[0], days[-1]), clock, view, Interleaved(), ex, ApproveAllRisk("BACKTEST"))
    assert [f.quantity for f in ex.fills] == [1]


def exit_five(session: dt.date) -> Proposal:
    return Proposal(f"{session}:x", session, SID, Action.EXIT, WHY, legs=(Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 5),))


class Answer:
    name, mode = "Answer", "BACKTEST"  # risk reviews in the run's mode (S11-P09 review, J3)
    fees = None  # plans no costs (run() asks every risk engine; Juno's S12-P03 review, P2-1)
    halts = None  # keeps no halt book (a test double): run() drives no kill switch for it (S12-P05)

    @staticmethod
    def bound_to(clock: object) -> bool:  # reads no view (run() asks every risk engine; S12-P02 review S1)
        return True

    def __init__(self, make) -> None:  # type: ignore[no-untyped-def]
        self.make = make

    def review(self, proposal: Proposal) -> Approval | Vetoed:
        return self.make(proposal)


_n = iter(range(10**6))


def approve(proposal: Proposal, **change: object) -> Approval:
    base = dict(approval_id=f"T-{next(_n)}", decision_id=proposal.decision_id, security_id=proposal.security_id,
                legs=proposal.legs, verdict="APPROVED", mode="BACKTEST", reasons=WHY, risk_hash="h",
                valid_for_session=proposal.session)
    return issue(**{**base, **change})


class ExitFive:
    fees = None  # no cost schedule, named for run()'s fee check (R3-4)

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return [exit_five(ctx.session)]


@pytest.mark.parametrize("make, words", [
    (lambda p: approve(p, decision_id="someone-else"), "does not answer"),
    (lambda p: approve(p, verdict="SHRUNK", legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 999),)), "changes"),
    (lambda p: approve(p, legs=(Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 6),)), "more than"),
    (lambda p: approve(p, verdict="SHRUNK"), "sizes say otherwise"),
    (lambda p: Vetoed("someone-else", WHY), "veto for"),
])
def test_a_verdict_must_answer_its_own_proposal(make, words: str) -> None:  # type: ignore[no-untyped-def]
    store, days = market(2)
    clock = SimClock(CAL)
    view = MarketView(store, clock, vintage=LOADED)
    ex = SimExecutor(Portfolio(cash=D("100000")), store=store, mode="BACKTEST")
    with pytest.raises(SeamError, match=words):
        run(timeline(CAL, days[0], days[-1]), clock, view, ExitFive(), ex, Answer(make))
    assert ex.working == [] and ex.fills == []


class DuckTyped:
    fees = None  # no cost schedule, named for run()'s fee check (R3-4)

    def decide(self, ctx: DecisionContext) -> list[object]:
        real = buy(decision_id=f"{ctx.session}:{SID}", session=ctx.session)
        return [type("Proposalish", (), {k: getattr(real, k) for k in ("decision_id", "session", "security_id",
                                                                         "action", "reasons", "legs")})()]


def test_only_real_proposals_go_through() -> None:
    store, days = market(2)
    clock = SimClock(CAL)
    view = MarketView(store, clock, vintage=LOADED)
    ex = SimExecutor(Portfolio(cash=D("100000")), store=store, mode="BACKTEST")
    with pytest.raises(SeamError, match="not a Proposal"):
        run(timeline(CAL, days[0], days[-1]), clock, view, DuckTyped(), ex, ApproveAllRisk("BACKTEST"))  # type: ignore[arg-type]


# --------------------------------------------------------------------------- finding 4


@pytest.mark.parametrize("make", [
    lambda: Leg("exit", Side.BUY, Kind.MARKET_ON_OPEN, 1000),  # an exit that buys
    lambda: Leg("protective", Side.BUY, Kind.STOP, 500, stop=D("101.5")),  # a protective stop that buys
    lambda: Leg("protective", Side.SELL, Kind.LIMIT, 10, limit=D("90")),  # a protective leg that is not a stop
    lambda: Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("0")),  # a stop at zero
    lambda: Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("-3")),  # a negative trail
    lambda: Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("Infinity")),  # a market order in disguise
    lambda: Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("NaN")),
    lambda: Leg("entry", Side.BUY, Kind.LIMIT, 10),  # no limit price
    lambda: Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10, limit=D("50")),  # a price the kind ignores
    lambda: Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=90.5),  # a float price
    lambda: Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 2**63),
    lambda: Leg("entry", "SELL", Kind.MARKET_ON_OPEN, 1),  # a string side is coerced, then refused
    lambda: Leg("entry", Side.BUY, "NOPE", 1),
])
def test_impossible_legs_are_refused(make) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        make()


@pytest.mark.parametrize("kwargs", [
    dict(action=Action.TRIM, legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1000),)),
    dict(action=Action.EXIT, legs=(Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 10),
                                  Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1000))),
    dict(action=Action.BUY, legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10),
                                 Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 10))),
    dict(action="NOPE"),
    dict(action=Action.NO_TRADE, reasons="x"),
    dict(action=Action.NO_TRADE, reasons=(None,)),
    dict(action=Action.NO_TRADE, reasons=(Reason("C", "t"),), security_id=" "),
])
def test_impossible_proposals_are_refused(kwargs: dict) -> None:
    base = dict(decision_id="d1", session=DAY0, security_id=SID, reasons=WHY)
    with pytest.raises(ValueError):
        Proposal(**{**base, **kwargs})


def test_blank_reasons_and_datetime_sessions_are_refused_and_enums_are_coerced() -> None:
    with pytest.raises(ValueError):
        Reason(" ", " ")
    with pytest.raises(ValueError):
        Proposal("d1", dt.datetime(2026, 9, 1, tzinfo=dt.timezone.utc), SID, Action.NO_TRADE, WHY)  # type: ignore[arg-type]
    leg = Leg("entry", "BUY", "LMT", 10, limit=D("90"))  # type: ignore[arg-type]
    assert (leg.side, leg.kind, leg.tif) == (Side.BUY, Kind.LIMIT, TimeInForce.DAY)
    stop = Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("95"))
    assert stop.tif is TimeInForce.GTC
    assert Proposal("d1", DAY0, SID, "NO_TRADE", WHY).action is Action.NO_TRADE  # type: ignore[arg-type]


# --------------------------------------------------------------------------- finding 5


class PullbackEntry:
    """Juno's row 13: the same limit entry re-proposed at every close while the price stays above it."""

    fees = None  # no cost schedule, named for run()'s fee check (R3-4)

    def __init__(self, tif: TimeInForce | None = None) -> None:
        self.tif = tif

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        if ctx.holdings.get(SID) or ctx.working.get(SID):
            return [Proposal(f"{ctx.session}:wait", ctx.session, SID, Action.NO_TRADE,
                             (Reason("WORKING", "an entry is already working or filled"),))]
        return [Proposal(f"{ctx.session}:{SID}", ctx.session, SID, Action.BUY, WHY,
                         legs=(Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("90"), tif=self.tif),))]


def gap_market():  # type: ignore[no-untyped-def]
    from velocity.data.bars import make_bar
    from velocity.data.store import BarStore
    sessions = CAL.sessions(dt.date(2026, 9, 1), dt.date(2026, 9, 30))[:6]
    store = BarStore()
    prices = ["100", "100", "100", "100", "80", "80"]  # the gap to 80 on the fifth session
    store.add(make_bar(SID, "LHX", d, p, p, p, p, 10**6, "test", LOADED) for d, p in zip(sessions, prices))
    return store, sessions


@pytest.mark.parametrize("tif", [None, TimeInForce.GTC])
def test_re_proposed_entries_never_stack(tif: TimeInForce | None) -> None:
    store, days = gap_market()
    clock = SimClock(CAL)
    view = MarketView(store, clock, vintage=LOADED)
    ex = SimExecutor(Portfolio(cash=D("100000")), store=store, mode="BACKTEST")
    run(timeline(CAL, days[0], days[-1]), clock, view, PullbackEntry(tif), ex, ApproveAllRisk("BACKTEST"))
    assert ex.holdings() == {SID: 10}  # was 40 before the fix (finding 5)


def test_a_second_working_entry_is_refused_by_the_executor() -> None:
    ex, days = executor()
    risk = ApproveAllRisk("BACKTEST")
    gtc = Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("90"), tif=TimeInForce.GTC)
    first = Proposal("e1", days[0], SID, Action.BUY, WHY, legs=(gtc,))
    second = Proposal("e2", days[0], SID, Action.BUY, WHY, legs=(gtc,))
    ex.submit([risk.review(first)], days[0])
    with pytest.raises(SeamError, match="working entry"):
        ex.submit([risk.review(second)], days[0])
    assert [o.decision_id for o in ex.working_orders()[SID]] == ["e1"]


# --------------------------------------------------------------------------- findings 6 and 7


def test_decision_code_cannot_reach_the_store_or_the_clock() -> None:
    store, _ = market()
    view = MarketView(store, SimClock(CAL), vintage=LOADED)
    assert not hasattr(view, "store") and not hasattr(view, "clock")


def test_run_refuses_views_on_another_clock() -> None:
    store, days = market()
    clock = SimClock(CAL)
    ex = SimExecutor(Portfolio(cash=D("100000")), store=store,
                     mode="BACKTEST")
    with pytest.raises(SeamError, match="own clock"):
        run(timeline(CAL, days[0], days[-1]), clock, MarketView(store, SimClock(CAL), vintage=LOADED), AlwaysBuy(),
            ex, ApproveAllRisk("BACKTEST"))

    class NoProvider:
        def candidates(self, as_of):  # type: ignore[no-untyped-def]
            return []

    with pytest.raises(SeamError, match="own clock"):
        run(timeline(CAL, days[0], days[-1]), clock, MarketView(store, clock, vintage=LOADED), AlwaysBuy(), ex,
            ApproveAllRisk("BACKTEST"), research=ResearchView(NoProvider(), SimClock(CAL)))  # type: ignore[arg-type]
