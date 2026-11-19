"""S11-P11: the clock-bound earnings view, and approval hardening (Juno's S11-P01 review round 2, N4 and N6)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from test_orchestrator_seam import CAL, LOADED, SID, WHY, AlwaysBuy, market
from velocity.data import earnings as er
from velocity.engine.clock import Event, Phase, SimClock, timeline
from velocity.engine.fills import Kind, Side
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, run
from velocity.engine.view import EventsView, MarketView, NoEarnings
from velocity.orchestrator import Action, DecisionContext, Leg, Proposal, Reason
from velocity.risk.approval import issue, verify
from velocity.risk import stub as stub_module
from velocity.risk.stub import ApproveAllRisk

UTC = dt.timezone.utc
CSV = """symbol,name,reportDate,fiscalDateEnding,estimate,currency,timeOfTheDay
LHX,L3HARRIS,2026-09-15,2026-06-30,3.0,USD,pre-market
"""


def view(clock: SimClock, fetched: dt.datetime) -> EventsView:
    rows = er.parse_calendar(CSV, fetched)
    past = [dt.datetime(2025, 9, 16, 11, tzinfo=UTC)]  # last year's release

    def releases(security_id: str, as_of: dt.datetime) -> list[dt.datetime]:
        assert security_id == SID  # the wiring is keyed by the seam's id (J7)
        return [r for r in past if r <= as_of]
    return EventsView(clock, CAL, rows, releases)


def at_close(clock: SimClock, day: dt.date) -> None:
    clock.advance(Event(CAL.close_utc(day), Phase.CLOSE, day))


def test_decision_code_sees_earnings_only_as_of_the_engine_clock() -> None:
    clock = SimClock(CAL)
    ev = view(clock, fetched=dt.datetime(2026, 9, 3, 12, tzinfo=UTC))
    at_close(clock, dt.date(2026, 9, 2))  # before the calendar was fetched: only the estimate is known
    early = ev.next_release(SID)
    assert early is not None and early.source == "ESTIMATED"
    at_close(clock, dt.date(2026, 9, 3))  # after the fetch: the scheduled date
    later = ev.next_release(SID)
    assert (later.day, later.source) == (dt.date(2026, 9, 15), "SCHEDULED")
    assert ev.in_blackout(SID)  # 2026-09-15 reacts within 10 sessions of the 09-03 close
    assert ev.bound_to(clock) and not ev.bound_to(SimClock(CAL))


class EarningsAware:
    """A rule that buys only outside the blackout, reading earnings through its context."""

    fees = None  # no cost schedule, named for run()'s fee check (R3-4)

    def __init__(self) -> None:
        self.seen: list[bool] = []

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        self.seen.append(ctx.events.in_blackout(SID))  # never None: no data means NoEarnings (J8)
        return []


def test_run_hands_the_events_view_to_decisions_and_checks_its_clock() -> None:
    store, days = market()
    clock = SimClock(CAL)
    ex = SimExecutor(Portfolio(cash=D("100000")), store=store, mode="BACKTEST")
    rule = EarningsAware()
    run(timeline(CAL, days[0], days[-1]), clock, MarketView(store, clock, vintage=LOADED), rule, ex,
        ApproveAllRisk("BACKTEST"), earnings=view(clock, fetched=dt.datetime(2026, 8, 31, tzinfo=UTC)))
    assert rule.seen and all(rule.seen)  # 2026-09-15 is within 10 sessions of every September close here
    other = SimClock(CAL)
    with pytest.raises(SeamError, match="own clock"):
        run(timeline(CAL, days[0], days[-1]), clock, MarketView(store, clock, vintage=LOADED), AlwaysBuy(), ex,
            ApproveAllRisk("BACKTEST"), earnings=view(other, fetched=LOADED))


# --------------------------------------------------------------------------- N6: approval hardening


class LyingInt(int):
    def __repr__(self) -> str:
        return "10"


def fields(**change: object) -> dict:
    base = dict(approval_id=f"N6-{id(change)}-{len(change)}", decision_id="d", security_id=SID, verdict="APPROVED",
                mode="BACKTEST", reasons=WHY, risk_hash="h", valid_for_session=dt.date(2026, 9, 1),
                legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10),))
    return {**base, **change}


def test_an_int_subclass_is_never_a_quantity() -> None:
    with pytest.raises(ValueError):
        Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, LyingInt(50_000))
    a = issue(**fields(approval_id="N6-swap"))
    leg = a.legs[0]
    object.__setattr__(leg, "quantity", LyingInt(50_000))  # swapped in after issue; its repr still says 10
    with pytest.raises(TypeError, match="whole-number"):
        verify(a)


@pytest.mark.parametrize("change", [dict(mode="LIVE_ISH"), dict(valid_for_session="2026-09-01"),
                                    dict(valid_for_session=dt.datetime(2026, 9, 1, tzinfo=UTC))])
def test_an_approval_names_a_known_mode_and_a_date(change: dict) -> None:
    with pytest.raises(ValueError, match="known mode"):
        issue(**fields(**change))


def test_a_relabelled_stub_never_reaches_an_account_executor() -> None:
    stub = ApproveAllRisk("BACKTEST")
    stub._mode = "PAPER"  # tampering with the private label
    p = Proposal("d-stub", dt.date(2026, 9, 1), SID, Action.BUY, WHY,
                 legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10),))
    with pytest.raises(TypeError, match="stub approval"):
        verify(stub.review(p))


class LyingDecimal(D):
    def __str__(self) -> str:
        return "90"

    def __repr__(self) -> str:
        return "Decimal('90')"


def test_no_subclass_gets_past_the_digest() -> None:
    """A subclass can print one value and hold another, so the digest takes exact types only (N6)."""
    a = issue(**fields(approval_id="N6-decimal", legs=(Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("90")),)))
    object.__setattr__(a.legs[0], "limit", LyingDecimal("9000"))
    with pytest.raises(TypeError, match="plain values"):
        verify(a)
    b = issue(**fields(approval_id="N6-mode"))
    object.__setattr__(b, "mode", type("LyingStr", (str,), {"__repr__": lambda self: "'BACKTEST'"})("PAPER"))
    with pytest.raises(TypeError, match="plain values"):
        verify(b)


class CountingRisk:
    """The approve-all stub, counting its reviews."""

    stub, mode = True, "BACKTEST"  # risk reviews in the run's mode (S11-P09 review, J3)
    fees = halts = None  # a wrapper forwards what run() asks every risk engine (Juno's S12-P02 round 2, N-R2-1)

    def __init__(self) -> None:
        self.inner, self.reviews = ApproveAllRisk("BACKTEST"), 0

    def bound_to(self, clock: object) -> bool:
        return self.inner.bound_to(clock)

    def review(self, proposal: Proposal):  # type: ignore[no-untyped-def]
        self.reviews += 1
        return self.inner.review(proposal)


class Peeks:
    """Proposes, then looks at what risk has done meanwhile."""

    fees = None  # no cost schedule, named for run()'s fee check (R3-4)

    def __init__(self, risk: CountingRisk) -> None:
        self.risk, self.seen = risk, []  # type: ignore[var-annotated]

    def decide(self, ctx: DecisionContext):  # type: ignore[no-untyped-def]
        before = self.risk.reviews
        yield Proposal(f"{ctx.session}:{SID}", ctx.session, SID, Action.BUY, WHY,
                       legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1),))
        self.seen.append(self.risk.reviews - before)


def test_every_proposal_is_fixed_before_risk_reviews_any() -> None:
    """run() takes all of decide() before the first review, so decision code never sees a verdict while it decides
    (S11-P01 finding 3; round 2, N5: the tuple copy in Proposal had hidden this line from the tests)."""
    store, days = market()
    clock = SimClock(CAL)
    risk = CountingRisk()
    rule = Peeks(risk)
    ex = SimExecutor(Portfolio(cash=D("100000")), store=store, mode="BACKTEST")
    run(timeline(CAL, days[0], days[0]), clock, MarketView(store, clock, vintage=LOADED), rule, ex, risk)  # type: ignore[arg-type]
    assert rule.seen == [0] and risk.reviews == 1


# --------------------------------------------------------------------------- Juno's S11-P11 review, J5, J7, J8


@pytest.mark.parametrize("sid", ["LHX", "TSE:SHOP", "NYSE:", "nyse:lhx", "NYSE:LHX:B", "NYSE:lhx", "NYSE:LHX ",
                                 "NYSE: LHX"])
def test_the_events_view_refuses_an_id_it_cannot_key(sid: str) -> None:
    """J7: an id the earnings data cannot be keyed by raises; it never reads as "no release"."""
    clock = SimClock(CAL)
    ev = view(clock, fetched=dt.datetime(2026, 9, 3, 12, tzinfo=UTC))
    at_close(clock, dt.date(2026, 9, 3))
    with pytest.raises(ValueError, match="not a US security id"):
        ev.in_blackout(sid)
    with pytest.raises(ValueError, match="not a US security id"):
        NoEarnings().in_blackout(sid)


def test_without_earnings_data_every_new_entry_is_in_blackout() -> None:
    """J8: no events view means no new entry (ADR-019 fails closed), in run() and in a hand-built context."""
    store, days = market()
    clock = SimClock(CAL)
    rule = EarningsAware()
    run(timeline(CAL, days[0], days[-1]), clock, MarketView(store, clock, vintage=LOADED), rule,
        SimExecutor(Portfolio(cash=D("100000")), store=store, mode="BACKTEST"), ApproveAllRisk("BACKTEST"))
    assert rule.seen and all(rule.seen)
    ctx = DecisionContext(days[0], LOADED, MarketView(store, clock, vintage=LOADED), None, {}, D("0"))
    assert isinstance(ctx.events, NoEarnings) and ctx.events.in_blackout(SID)
    with pytest.raises(LookupError, match="no earnings data"):
        ctx.events.next_release(SID)


def test_a_stub_relabelled_twice_still_never_reaches_an_account_executor(monkeypatch: pytest.MonkeyPatch) -> None:
    """J5: with its reason constant swapped as well as its mode, the stub's other marks still give it away."""
    monkeypatch.setattr(stub_module, "STUB_REASON", Reason("OK", "looks real"))
    stub = ApproveAllRisk("BACKTEST")
    stub._mode = "PAPER"
    p = Proposal("d-stub-2", dt.date(2026, 9, 1), SID, Action.BUY, WHY,
                 legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10),))
    approval = stub.review(p)
    assert all(r.code != "STUB" for r in approval.reasons)
    with pytest.raises(TypeError, match="stub approval"):
        verify(approval)


@pytest.mark.parametrize("mark", [dict(reasons=(Reason("STUB", "x"),)), dict(risk_hash="stub"),
                                  dict(approval_id="STUB-d-mark")])
def test_each_stub_mark_alone_keeps_an_approval_out_of_an_account(mark: dict) -> None:
    """J5: each of the stub's three marks is checked on its own, so swapping one or two of them is not enough."""
    approval = issue(**fields(**{"approval_id": f"J5-{sorted(mark)[0]}", "mode": "PAPER", **mark}))
    with pytest.raises(TypeError, match="stub approval"):
        verify(approval)
    assert verify(issue(**fields(**{"approval_id": f"J5-ok-{sorted(mark)[0]}", "mode": "PAPER"}))) is not None


def test_the_view_gives_adr_019s_three_way_answer() -> None:
    """Juno's S11-P05 review, F3: CLEAR, BLOCKED or UNKNOWN; only CLEAR lets a new entry through by default."""
    clock = SimClock(CAL)
    ev = EventsView(clock, CAL, er.parse_calendar(CSV, dt.datetime(2026, 9, 3, 12, tzinfo=UTC)), lambda sid, at: [])
    at_close(clock, dt.date(2026, 9, 3))
    blocked, unknown = ev.blackout(SID), ev.blackout("NASDAQ:TLX")
    assert (blocked.state, blocked.reason) == ("BLOCKED", "SCHEDULED")
    assert (unknown.state, unknown.reason, ev.in_blackout("NASDAQ:TLX")) == ("UNKNOWN", "NO_DATE", True)
    at_close(clock, dt.date(2026, 9, 16))  # the 09-15 date has passed with no 8-K seen: overdue, still blocked
    assert (ev.blackout(SID).state, ev.blackout(SID).reason) == ("BLOCKED", "OVERDUE")
    filed = EventsView(clock, CAL, er.parse_calendar(CSV, dt.datetime(2026, 9, 3, 12, tzinfo=UTC)),
                       lambda sid, at: [dt.datetime(2026, 9, 15, 11, tzinfo=UTC)])
    assert (filed.blackout(SID).state, filed.blackout(SID).reason) == ("CLEAR", "ESTIMATED")  # next: a quarter on
    none = NoEarnings().blackout(SID)
    assert (none.state, none.reason, none.blocks_entry) == ("BLOCKED", "NO_DATA", True)



class NoCloseYet:
    """A clock with no closed session yet (round 2, K4)."""

    def now(self) -> dt.datetime:
        return LOADED

    def last_closed_session(self) -> None:
        return None


def test_with_no_closed_session_there_is_no_entry() -> None:
    ev = EventsView(NoCloseYet(), CAL, [], lambda sid, at: [])  # type: ignore[arg-type]
    answer = ev.blackout(SID)
    assert (answer.state, answer.reason, ev.in_blackout(SID)) == ("BLOCKED", "NO_DATA", True)
