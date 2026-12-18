"""S13-P10 task: Juno's S12-P06 round-2 findings R2-P3-1 to R2-P3-4 (docs/reviews/S12-P06_REVIEW_ROUND2_2026-11-19.md).

- **R2-P3-1:** two pins of the early ``STALE_SESSION`` path (mutants K13 and K16): an off-session decision reviewed
  again is ``ALREADY_REVIEWED`` too, and a review on a clock before its first close is a recorded ``STALE_SESSION``,
  never a raise.
- **R2-P3-2:** ``Risk.observe_close`` refuses any session but the newest closed one, before anything is read, reset or
  recorded, so it cannot make risk forget this close's approvals or observe the halt book for a past session.
- **R2-P3-3:** a read the views refuse (``LookAheadError``) goes through the entry rules and stops ``run()``, as it
  does in risk, never a ``RESEARCH_UNREADABLE`` or ``MARKET_DATA`` NO TRADE (master prompt §19).
- **R2-P3-4:** a kill sale held back beside a working sell at a later close than the first one it waited at is told to
  the operator, urgent, once per halt and security.

Fakes only: nothing connects to anything, no order is placed, account ids are obvious fakes.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from test_guards_s12p06 import BEFORE, CLOSE, Leaky, kill_book, working
from test_risk_engine import (AAA, BBB, CAL, DAY, LOADED, PAPER_ACCOUNT, PAPER_LIMITS, SESSIONS, Account, Fixed, Runs,
                              buy, candidate, checked, codes, flat, last_review, risk, sell, store)
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.data.bars import make_bar
from velocity.engine.clock import Event, Phase, SimClock, timeline
from velocity.engine.fills import Kind, Side
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SimExecutor, run
from velocity.engine.view import LookAheadError, MarketView, ResearchView
from velocity.orchestrator import Action, DecisionContext, WorkingOrder
from velocity.orchestrator.entry import EntryRules
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.engine import Risk
from velocity.risk.halts import Policy
from velocity.risk.stub import ApproveAllRisk

NEXT, THIRD, FOURTH = SESSIONS[4], SESSIONS[5], SESSIONS[6]  # the sessions after DAY (2026-09-08, -09, -10)


def paper() -> dict[str, Any]:
    return dict(mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), exposure=Fixed(flat("300000")))


# --------------------------------------------------------------------------- R2-P3-1: the early STALE_SESSION path


def test_an_off_session_decision_reviewed_again_is_already_reviewed_too(tmp_path: Path) -> None:
    """Mutant K13: the early path keeps one review per decision. The same decision for the session before, reviewed
    twice, is STALE_SESSION the first time and STALE_SESSION with ALREADY_REVIEWED the second; both are recorded."""
    r = risk(tmp_path)
    old = buy(BBB, qty=1, limit="50", stop="49", decision="old", session=BEFORE)
    assert codes(r.review(old)) == {"STALE_SESSION"}
    again = r.review(old)
    assert type(again) is Vetoed and codes(again) == {"STALE_SESSION", "ALREADY_REVIEWED"}
    assert [x["decision_id"] for x in r._ledger.records("risk_review")] == ["old", "old"]


class OpensOnDay(MarketCalendar):
    """XNYS with no session before DAY: a clock at DAY's open is before its calendar's first close."""

    def is_session(self, day: dt.date) -> bool:
        return day >= DAY and super().is_session(day)


def before_first_close() -> SimClock:
    clock = SimClock(OpensOnDay("XNYS"))
    clock.advance(Event(CAL.open_utc(DAY), Phase.OPEN, DAY))
    assert clock.last_closed_session() is None
    return clock


def test_a_review_before_any_session_has_closed_is_a_recorded_stale_session(tmp_path: Path) -> None:
    """Mutant K16: before the first close the newest closed session is none. A BUY and an exit (of shares the exposure
    lists) are each a recorded STALE_SESSION naming "none", never a LookAheadError from a bar read, and nothing of a
    close is read or observed; observe_close refuses that session too (R2-P3-2)."""
    clock = before_first_close()
    r = risk(tmp_path, clock=clock, exposure=Fixed(flat(holdings={AAA: 10})))
    for proposal in (buy(BBB, qty=1, limit="50", stop="49"), sell(AAA, qty=10)):
        verdict = r.review(proposal)
        assert type(verdict) is Vetoed and codes(verdict) == {"STALE_SESSION"}
        assert "the newest session the calendar says has closed is none" in verdict.reasons[0].text
        record = last_review(r)
        assert (record["decision_id"], record["verdict"]) == (proposal.decision_id, "VETOED")
        assert (record["exposure_session"], record["halt_state"]) == (None, None)
    assert r.halts.marks() == ()
    with pytest.raises(ValueError, match="newest session the calendar says has closed is none"):
        r.observe_close(DAY)


# --------------------------------------------------------------------------- R2-P3-2: observe_close, newest only


@pytest.mark.parametrize("mode", ["BACKTEST", "PAPER"])
def test_observe_close_refuses_any_session_but_the_newest_closed_and_forgets_nothing(tmp_path: Path,
                                                                                    mode: str) -> None:
    """Juno's probe: BUY AAA approved, then observe_close(the session before), then BUY AAA again used to be
    WITHIN_LIMITS (the close's approvals forgotten), and the halt book was observed for the past session on an
    exposure of another. Now an older or a later session raises before anything is read, reset or recorded: the
    second BUY is DUPLICATE_ORDER, the settled cash still counts the first's outlay, and no mark or alert is added.
    The newest close is observed as ever (the control)."""
    r = risk(tmp_path, **(paper() if mode == "PAPER" else {}))
    assert type(r.review(buy(AAA, qty=5, limit="20", stop="19", decision="first"))) is Approval
    outlay = D(checked(r)["settled_cash"]["outlay"])
    marks = r.halts.marks()
    for other in (BEFORE, NEXT):
        with pytest.raises(ValueError, match=rf"observe_close\({other.isoformat()}\).* is {DAY.isoformat()}"):
            r.observe_close(other)
    assert r.halts.marks() == marks and r.halts.state(BEFORE).halts == ()
    again = r.review(buy(AAA, qty=5, limit="20", stop="19", decision="again"))
    assert codes(again) == {"DUPLICATE_ORDER"} and "1 entry approval(s) earlier at this close" in again.reasons[0].text
    assert D(checked(r)["settled_cash"]["committed"]) == outlay > 0
    assert r.observe_close(DAY).halts == () and r.halts.marks() == marks
    if mode == "PAPER":
        assert [a.alert_id for a in r.alerts.all()] == []  # type: ignore[union-attr]


# --------------------------------------------------------------------------- R2-P3-3: a leak stops the entry rules


def entry_context(provider: Any, bars: Any = None) -> DecisionContext:
    """The entry rules' view of DAY's close, on ``provider``'s research and ``bars`` (default: the test market)."""
    clock = SimClock(CAL)
    clock.advance(Event(CLOSE, Phase.CLOSE, DAY))
    return DecisionContext(DAY, clock.now(), MarketView(bars or store(), clock, vintage=LOADED),
                           ResearchView(provider, clock), {}, D("100000"))


class Unreadable:
    def candidates(self, as_of: dt.datetime) -> list[Any]:
        raise FileNotFoundError("research folder not found")


def test_a_run_the_research_view_refuses_raises_from_the_entry_rules(tmp_path: Path) -> None:
    """A provider that hands over a run first seen after the decision event is broken: the view refuses it, and the
    entry rules let that through as risk does, never one RESEARCH_UNREADABLE NO TRADE that reads as "no entry this
    close". A feed that cannot be read at all is still that NO TRADE (the control)."""
    with pytest.raises(LookAheadError, match="known only after"):
        EntryRules().decide(entry_context(Leaky()))
    (p,) = EntryRules().decide(entry_context(Unreadable()))
    assert (p.action, p.security_id, codes(p)) == (Action.NO_TRADE, "RESEARCH:FEED", {"RESEARCH_UNREADABLE"})


class Ticking:
    """A clock whose now moves a microsecond at every read (none of the engine's does: Juno's S11-P03 round 5, R5-1),
    so the research lookup reads the provider again after the close's first read."""

    def __init__(self) -> None:
        self.n = 0

    def now(self) -> dt.datetime:
        self.n += 1
        return CLOSE + dt.timedelta(microseconds=self.n)

    def last_closed_session(self) -> dt.date:
        return DAY

    def is_trading_day(self, day: dt.date) -> bool:
        return CAL.is_session(day)


class LeaksLater:
    """A provider that is clean at its first read and leaks a BBB run at every later one."""

    def __init__(self) -> None:
        self.reads = 0

    def candidates(self, as_of: dt.datetime) -> list[Any]:
        self.reads += 1
        late = [dataclasses.replace(candidate(BBB), known_at=as_of + dt.timedelta(seconds=1))] if self.reads > 1 else []
        return [candidate(AAA), *late]


def test_a_leak_the_research_lookup_meets_raises_too(tmp_path: Path) -> None:
    """The research lookup of a security (``research_features`` on the view) lets the view's refusal through as well,
    never RESEARCH_UNREADABLE for that security: on a clock whose now moves, the lookup reads the provider again, and
    the leak it meets there stops the decision."""
    clock, provider = Ticking(), LeaksLater()
    ctx = DecisionContext(DAY, clock.now(), MarketView(store(), clock, vintage=LOADED),  # type: ignore[arg-type]
                          ResearchView(provider, clock), {}, D("100000"))  # type: ignore[arg-type]
    with pytest.raises(LookAheadError, match="known only after"):
        EntryRules().decide(ctx)
    assert provider.reads >= 2  # the close's first read was clean: the lookup met the leak


class LeakyStore(BarStore):
    """A broken store: with AAA's bars it also returns AAA's bar of a session that has not closed."""

    def bars(self, security_id: str, start: dt.date, end: dt.date, as_of: dt.datetime) -> list[Any]:
        found = super().bars(security_id, start, end, as_of)
        if security_id != AAA:
            return found
        return found + [make_bar(AAA, "AAA", NEXT, "20", "20", "20", "20", 10**6, "test", LOADED)]


class FailingStore(BarStore):
    def bars(self, security_id: str, start: dt.date, end: dt.date, as_of: dt.datetime) -> list[Any]:
        raise OSError("the store could not be read")


def test_a_bar_read_the_market_view_refuses_raises_from_the_entry_rules(tmp_path: Path) -> None:
    """The market read: a store that returns a session not yet closed is refused by the view (``LookAheadError``),
    and the entry rules raise it rather than decide MARKET_DATA. A read that fails is still MARKET_DATA (the
    control)."""
    leaky = LeakyStore()
    leaky.add(store().bars(AAA, SESSIONS[0] - dt.timedelta(days=60), DAY, LOADED))
    with pytest.raises(LookAheadError, match="unclosed sessions"):
        EntryRules().decide(entry_context(Runs(candidate(AAA)), bars=leaky))
    (p,) = EntryRules().decide(entry_context(Runs(candidate(AAA)), bars=FailingStore()))
    assert p.security_id == AAA and p.action is Action.NO_TRADE and "MARKET_DATA" in codes(p)
    assert "could not be read (OSError)" in " ".join(r.text for r in p.reasons)


def test_a_leaking_provider_stops_a_backtest_instead_of_a_quiet_close(tmp_path: Path) -> None:
    """Through ``run()``: a leaking provider ends the run with the view's LookAheadError (master prompt §19: a leak
    invalidates the result); before this fix the run went on with one RESEARCH_UNREADABLE NO TRADE every close. An
    unreadable feed still runs to the end with that NO TRADE in the journal (the control)."""
    def backtest(provider: Any) -> list[dict[str, object]]:
        clock = SimClock(CAL)
        bars = store()
        ex = SimExecutor(Portfolio(cash=D("100000")), store=bars, mode="BACKTEST")
        return run(timeline(CAL, DAY, DAY), clock, MarketView(bars, clock, vintage=LOADED), EntryRules(), ex,
                   ApproveAllRisk("BACKTEST"), research=ResearchView(provider, clock))

    with pytest.raises(LookAheadError, match="known only after"):
        backtest(Leaky())
    journal = backtest(Unreadable())
    assert [(line["security_id"], [r["code"] for r in line["reasons"]]) for line in journal  # type: ignore[union-attr]
            if line.get("kind") == "decision"] == [("RESEARCH:FEED", ["RESEARCH_UNREADABLE"])]


# --------------------------------------------------------------------------- R2-P3-4: a held-back kill sale is told


STOP = working(AAA, "STP1", "protective", Side.SELL, Kind.STOP, 10)


def close_at(r: Risk, clock: SimClock, book: Fixed, day: dt.date, *orders: WorkingOrder, held: int = 10) -> None:
    """Move to ``day``'s close with ``held`` AAA, its stop and ``orders`` working."""
    clock.advance(Event(CAL.close_utc(day), Phase.CLOSE, day))
    book.value = flat("300000", day=day, holdings={AAA: held}, working={AAA: (STOP, *orders)})


def held_back(r: Risk) -> dict[str, Any]:
    return {a.alert_id: a for a in r.alerts.all() if a.alert_id.startswith("kill-held-back:")}  # type: ignore


def test_a_reduce_held_back_past_one_close_is_told_once_and_urgent(tmp_path: Path) -> None:
    """REDUCE of 3 beside a stuck GTC sell (an order IBKR shows pending cancel, say): at its first close the sale
    waits quietly, as it does beside a market-on-open TRIM that sells at the next open. Still held back at the next
    close: one urgent alert naming the halt, the sale and the sell it waits on; at the close after, no second alert.
    When the sell ends, the sale is proposed (unchanged)."""
    clock = SimClock(CAL)
    clock.advance(Event(CLOSE, Phase.CLOSE, DAY))
    stuck = working(AAA, "X1", "exit", Side.SELL, Kind.LIMIT, 2)
    r, book = kill_book(tmp_path, stuck, clock=clock)
    (halt,) = r.halts.halts()
    r.observe_close(DAY)
    assert r.kill_sales(DAY) == [] and held_back(r) == {}
    close_at(r, clock, book, NEXT, stuck)
    r.observe_close(NEXT)
    assert r.kill_sales(NEXT) == [] and r.kill_sales(NEXT) == []
    (alert,) = held_back(r).values()
    assert alert.alert_id == f"kill-held-back:{halt.halt_id}:{AAA}" and alert.urgent
    assert f"since {DAY.isoformat()}'s close to sell 3 shares of {AAA}" in alert.text
    assert f"at {NEXT.isoformat()}'s close it still waits" in alert.text and "X1 (exit LMT for 2)" in alert.text
    close_at(r, clock, book, THIRD, stuck)
    assert r.kill_sales(THIRD) == [] and list(held_back(r)) == [alert.alert_id]
    close_at(r, clock, book, FOURTH)
    assert [[g.quantity for g in p.legs] for p in r.kill_sales(FOURTH)] == [[3]]


def test_a_sell_working_with_nothing_held_holds_no_sale_back(tmp_path: Path) -> None:
    """With no share held there is nothing to sell, so a sell still working at two closes (an order IBKR still lists
    after the position's stop sold it) holds no sale back: no held-back alert."""
    clock = SimClock(CAL)
    clock.advance(Event(CLOSE, Phase.CLOSE, DAY))
    stuck = working(AAA, "X1", "exit", Side.SELL, Kind.LIMIT, 2)
    r, book = kill_book(tmp_path, stuck, clock=clock)
    for day in (DAY, NEXT, THIRD):
        close_at(r, clock, book, day, stuck, held=0)
        assert r.kill_sales(day) == [] and held_back(r) == {}, day


def test_the_usual_one_close_wait_is_not_told(tmp_path: Path) -> None:
    """Juno's P2-2 probe: beside a market-on-open TRIM at DAY's close the REDUCE waits one close, and at the next close
    (the TRIM sold at the open) it is proposed: no held-back alert."""
    clock = SimClock(CAL)
    clock.advance(Event(CLOSE, Phase.CLOSE, DAY))
    r, book = kill_book(tmp_path, working(AAA, "T1", "exit", Side.SELL, Kind.MARKET_ON_OPEN, 2), clock=clock)
    assert r.kill_sales(DAY) == []
    close_at(r, clock, book, NEXT, held=8)
    assert len(r.kill_sales(NEXT)) == 1 and held_back(r) == {}


def test_a_flatten_wait_counts_from_its_latest_first_close(tmp_path: Path) -> None:
    """FLATTEN asks at every close. Held back at DAY, sold at the next close (proposed: nothing waits), then held back
    again at the third: that is a new first wait, not told; still held back at the fourth, it is told, and the text
    names the third close as the start."""
    clock = SimClock(CAL)
    clock.advance(Event(CLOSE, Phase.CLOSE, DAY))
    r = risk(tmp_path, clock=clock, **paper())
    book = r._exposure_source  # type: ignore[attr-defined]
    halt = r.halts.kill(Policy.FLATTEN, words="the operator: flatten AAA", at=CLOSE, security_id=AAA)
    resting = working(AAA, "X1", "exit", Side.SELL, Kind.LIMIT, 5)
    for day, orders, proposed in ((DAY, (resting,), 0), (NEXT, (), 1), (THIRD, (resting,), 0)):
        close_at(r, clock, book, day, *orders)
        assert len(r.kill_sales(day)) == proposed and held_back(r) == {}, day
    close_at(r, clock, book, FOURTH, resting)
    assert r.kill_sales(FOURTH) == []
    (alert,) = held_back(r).values()
    assert alert.alert_id == f"kill-held-back:{halt.halt_id}:{AAA}"
    assert f"since {THIRD.isoformat()}'s close to sell every share of {AAA}" in alert.text
