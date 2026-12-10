"""S14-P02: exit plans across a restart (Juno's S11-P04 review, P2-4; DATA_CONTRACTS §3 ``plan``; OR-1, OR-3,
ADR-006), and the root fix routed from S11-P12 (Juno's build review, P3-R2-1): the decision ledger checks each leg
through ``Leg`` on append.

- A restart in the middle of a hold rebuilds the position's plan from the decision record of the BUY that opened it,
  as ``journal.decision_record`` wrote it, never from today's rules: it still sells at the time limit and before an
  earnings release, and a replay stopped and run on gives the exits (and the decision lines) of the run without the
  stop.
- The rebuild sends nothing: a working stop raised above the BUY's first stop stands.
- A BUY record that cannot be found or read leaves the position NO_EXIT_PLAN, with the operator's alert: fail closed.
  The alert's one-seller advice comes first, so the outbox's cut never reaches it (Juno's review, P2-1).
- Juno's round-1 follow-ups: the ledger reads the whole decision with the outcome reader's own reader,
  ``Proposal.from_record`` (P3-1); a plan-less BUY of the same run raises no lost-plan alert (P3-2); a replay stopped
  twice is given every earlier journal, each once (P3-3); the outcome reader reads plans with ``ExitPlan.from_record``
  (P3-6).

Nothing connects to anything: the executor is the simulator or a desk double, the ledger a file in ``tmp_path``, and
no order leaves the process.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from pathlib import Path
from typing import Any, Callable

import pytest
from test_decision_writer_s13p03 import CODE, closes
from test_exit_plan_s11_p04 import (CAL, DAYS, ENTRY, FAR_TRAIL, LOADED, RISK, SID, STOP95, WHY, BuyOnce, bars,
                                    drifting, events, protective, sim)
from test_halts_s12p05 import PaperDesk, bars_at_close, close
from test_risk_engine import SESSIONS

from velocity.engine import clock as clock_module
from velocity.engine.clock import RealClock, SimClock, timeline
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine import outcomes
from velocity.engine.journal import RunStamp, decision_record
from velocity.engine.outcomes import OutcomeRefused
from velocity.engine.plans import EarlierDecisions, PlanUnreadable
from velocity.engine.runner import SeamError, SimExecutor, _plan_lost, run
from velocity.engine.view import MarketView
from velocity.ledger import AppendLog
from velocity.ledger.log import LedgerRefused, stored
from velocity.orchestrator.exits import (EARNINGS_AHEAD, NO_EXIT_PLAN, PLAN, PLAN_HOLD, TIME_LIMIT, ExitRules,
                                         TradePlan)
from velocity.orchestrator.types import Action, DecisionContext, ExitPlan, Held, Leg, Proposal, WorkingOrder
from velocity.reporting.alerts import TEXT_CHARS, Alerts
from velocity.risk.approval import Approval, Vetoed, issue

FAR = DAYS[0] + dt.timedelta(days=120)  # no release inside any hold here
BUY_ID = f"{DAYS[0]}/{SID}/buy-once"  # BuyOnce's BUY, decided at DAYS[0]'s close, filled at DAYS[1]'s open
SHORT = ExitPlan("exit.v0", 5, False)  # a plan exit.v1's rules would not make today


class Recorder:
    """Rules that record the positions each close handed them (``ctx.positions``)."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.name, self.seen = inner, inner.name, {}  # type: ignore[var-annotated]

    @property
    def fees(self) -> Any:
        return self.inner.fees

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        self.seen[ctx.session] = dict(ctx.positions)
        return self.inner.decide(ctx)


def straight(rows: list[Any], last: int, release: dt.date, plan: ExitPlan = PLAN,
             protective_leg: Leg = FAR_TRAIL) -> tuple[SimExecutor, list[dict[str, object]]]:
    """The replay without a stop: BuyOnce's BUY at DAYS[0] carrying ``plan``, to DAYS[last]."""
    store = bars(rows)
    clock = SimClock(CAL)
    ex = sim(store)
    journal = run(timeline(CAL, DAYS[0], DAYS[last]), clock, MarketView(store, clock, vintage=LOADED),
                  TradePlan(BuyOnce(DAYS[0], protective_leg), ExitRules(plan)), ex, RISK,
                  earnings=events(clock, release))
    return ex, journal


def restarted(rows: list[Any], last: int, release: dt.date, cut: int, plan: ExitPlan = PLAN, *,
              edit: Callable[[list[dict[str, Any]]], list[dict[str, Any]]] | None = None,
              between: Callable[[SimExecutor], None] | None = None, earlier: bool = True,
              protective_leg: Leg = FAR_TRAIL) -> tuple[SimExecutor, list[dict[str, object]], Alerts, Recorder]:
    """The same replay stopped after the first ``cut`` events and run on, as a new process would be: a new clock,
    views and rules, and today's rules (exit.v1's default plan); the executor (the simulated broker) and the journal
    (the replay's ledger, passed as ``earlier``, after ``edit``) carry over. ``between`` acts on the executor while
    the engine is down."""
    store = bars(rows)
    ex = sim(store)
    timed = list(timeline(CAL, DAYS[0], DAYS[last]))
    clock = SimClock(CAL)
    journal = run(timed[:cut], clock, MarketView(store, clock, vintage=LOADED),
                  TradePlan(BuyOnce(DAYS[0], protective_leg), ExitRules(plan)), ex, RISK,
                  earnings=events(clock, release))
    if between is not None:
        between(ex)
    given = (edit or list)([dict(line) for line in journal])
    clock = SimClock(CAL)
    alerts = Alerts("BACKTEST")
    rules = Recorder(TradePlan(BuyOnce(DAYS[0], protective_leg)))  # today's settings: exit.v1's own PLAN
    journal += run(timed[cut:], clock, MarketView(store, clock, vintage=LOADED), rules, ex, RISK,
                   earnings=events(clock, release), alerts=alerts, earlier=given if earlier else None)
    return ex, journal, alerts, rules


def trades(ex: SimExecutor) -> list[tuple[Side, dt.date, D, int]]:
    return [(f.side, f.session, f.price, f.quantity) for f in ex.fills]


def decisions(journal: list[dict[str, object]]) -> list[dict[str, object]]:
    return [j for j in journal if j["kind"] == "decision"]


def reviews(journal: list[dict[str, object]]) -> list[dict[str, object]]:
    """Review lines less the approval id, which a process-wide counter numbers."""
    return [{k: v for k, v in j.items() if k != "approval_id"} for j in journal if j["kind"] == "risk_review"]


def codes(line: dict[str, object]) -> list[str]:
    return [r["code"] for r in line["reasons"]]  # type: ignore[index, union-attr]


def exit_lines(journal: list[dict[str, object]]) -> list[dict[str, object]]:
    return [j for j in decisions(journal) if j["action"] == "EXIT"]


# --------------------------------------------------------------------------- one engine: the restart changes nothing


# cut: the events before the stop (an OPEN and a CLOSE per session; event 2k is DAYS[k]'s OPEN). 2: the BUY decided,
# its entry still working across the restart; 3: mid-session, after the fill; 10, 30: mid-hold after a close; 40: at
# DAYS[19]'s close; 41: right before the close that decides the time limit
@pytest.mark.parametrize("cut", [2, 3, 10, 30, 40, 41])
@pytest.mark.parametrize("plan", [PLAN, SHORT], ids=["exit.v1", "recorded-5"])
def test_a_replay_stopped_mid_hold_sells_at_the_time_limit_as_the_run_without_the_stop(cut: int,
                                                                                       plan: ExitPlan) -> None:
    """Acceptance 1 (time limit; ADR-006): bought at DAYS[1]'s open, the plan's time limit sells it at the open after
    ``hold_sessions`` sessions held, with or without a stop in between. The decision lines (each with its position
    snapshot and portfolio hash, which hold the plan) and the reviews are the same, and no alert is raised. With the
    5-session plan recorded, the restart's rules (exit.v1's 20) do not change it: the plan is read, never recomputed."""
    rows = drifting(24)
    ex_a, journal_a = straight(rows, 23, FAR, plan)
    ex_b, journal_b, alerts, rules = restarted(rows, 23, FAR, cut, plan)
    sold = plan.hold_sessions + 1
    assert trades(ex_a) == [(Side.BUY, DAYS[1], D(rows[1][0]), 10), (Side.SELL, DAYS[sold], D(rows[sold][0]), 10)]
    assert trades(ex_b) == trades(ex_a)
    assert decisions(journal_b) == decisions(journal_a) and reviews(journal_b) == reviews(journal_a)
    assert [codes(j) for j in exit_lines(journal_b)] == [[TIME_LIMIT]]
    assert alerts.all() == []
    held = [p for seen in rules.seen.values() for p in seen.values()]
    if cut <= 2 * sold - 1:  # the restart met the position: it was handed the recorded plan
        assert held and all(h == Held(SID, 10, BUY_ID, DAYS[1], h.sessions, plan) for h in held)


@pytest.mark.parametrize("cut", [2, 3, 7, 13])
def test_a_replay_stopped_mid_hold_sells_before_the_release_as_the_run_without_the_stop(cut: int) -> None:
    """Acceptance 1 (release; ADR-019's sale before an earnings release): the release reacts at DAYS[8]; the DAYS[6]
    close decides EXIT and the position is sold at DAYS[7]'s open, the last before the reaction, after a restart as
    without one."""
    rows = drifting(10)
    ex_a, journal_a = straight(rows, 9, DAYS[8])
    ex_b, journal_b, alerts, _ = restarted(rows, 9, DAYS[8], cut)
    assert trades(ex_a) == [(Side.BUY, DAYS[1], D(rows[1][0]), 10), (Side.SELL, DAYS[7], D(rows[7][0]), 10)]
    assert trades(ex_b) == trades(ex_a) and decisions(journal_b) == decisions(journal_a)
    assert [(j["as_of"], codes(j)) for j in exit_lines(journal_b)] == [(DAYS[6].isoformat(), [EARNINGS_AHEAD])]
    assert alerts.all() == []


def test_a_plan_without_the_sale_before_a_release_holds_through_it_after_a_restart() -> None:
    """The recorded plan's own ``exit_before_release`` (False) is followed after the restart, though today's rules
    (exit.v1) would sell before the release: held through it and sold at its 5-session time limit."""
    rows = drifting(10)
    ex, journal, _, _ = restarted(rows, 9, DAYS[4], 4, SHORT)
    assert trades(ex) == [(Side.BUY, DAYS[1], D(rows[1][0]), 10), (Side.SELL, DAYS[6], D(rows[6][0]), 10)]
    assert [codes(j) for j in exit_lines(journal)] == [[TIME_LIMIT]]


def test_without_the_earlier_journal_a_restart_holds_no_exit_plan_and_alerts() -> None:
    """What this package fixes, kept fail closed: a restart given no records of the BUY holds the position under its
    stop with NO_EXIT_PLAN, past its time limit, and the operator is told once (urgent)."""
    rows = drifting(24)
    ex, journal, alerts, _ = restarted(rows, 23, FAR, 10, earlier=False)
    assert ex.holdings() == {SID: 10} and exit_lines(journal) == []
    after = [j for j in decisions(journal) if j["as_of"] > DAYS[4].isoformat()]
    assert after and all(codes(j) == [NO_EXIT_PLAN] for j in after)
    (alert,) = alerts.all()
    assert alert.alert_id == f"plan:{BUY_ID}" and alert.urgent and "no decision record" in alert.text
    assert "NO_EXIT_PLAN" in alert.text and SID in alert.text


# --------------------------------------------------------------------------- the rebuild never loosens a stop


def test_the_rebuild_never_lowers_a_working_stop_raised_by_an_amend() -> None:
    """ARCHITECTURE §3.2 (risk only tightens a stop): the BUY's first stop was 95; while the engine was down the stop
    was amended up to 98. The restart rebuilds the plan from the BUY's record, whose protective leg still says 95, and
    sends nothing: no modify and no cancel. The 98 stop rests until the time limit sells the position (its OCA group
    then cancels it); every snapshot after the restart shows 98."""
    calls: list[str] = []

    def amend_then_watch(ex: SimExecutor) -> None:
        (stop,) = protective(ex)
        assert stop.stop == D("95")
        ex.modify(stop.order_id, stop=D("98"))
        for name in ("modify", "cancel"):
            original = getattr(ex, name)
            setattr(ex, name, lambda *a, _o=original, _n=name, **k: (calls.append(_n), _o(*a, **k))[1])

    rows = drifting(24)
    ex, journal, alerts, _ = restarted(rows, 23, FAR, 10, between=amend_then_watch, protective_leg=STOP95)
    buy = next(j for j in decisions(journal) if j["action"] == "BUY")
    assert [g["stop"] for g in buy["legs"] if g["leg"] == "protective"] == ["95"]  # type: ignore[union-attr, index]
    assert calls == []  # the restart sent nothing
    after = [j for j in decisions(journal) if DAYS[4].isoformat() < str(j["as_of"]) <= DAYS[20].isoformat()]
    assert after and all([s["level"] for s in j["position"]["sells"]] == ["98"] for j in after)  # type: ignore[index]
    assert trades(ex)[-1] == (Side.SELL, DAYS[21], D(rows[21][0]), 10) and ex.working == []
    assert alerts.all() == []


# --------------------------------------------------------------------------- a record that cannot be found or read


def _buy(lines: list[dict[str, Any]]) -> dict[str, Any]:
    return next(j for j in lines if j["kind"] == "decision" and j["action"] == "BUY")


def _drop(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [j for j in lines if j is not _buy(lines)]


def _twice(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return lines + [dict(_buy(lines))]


def _set(**change: Any) -> Callable[[list[dict[str, Any]]], list[dict[str, Any]]]:
    def edit(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
        _buy(lines).update(change)
        return lines
    return edit


def _plan(**change: Any) -> Callable[[list[dict[str, Any]]], list[dict[str, Any]]]:
    def edit(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
        buy = _buy(lines)
        buy["plan"] = {**buy["plan"], **change}
        return lines
    return edit


def _no_plan_field(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    del _buy(lines)["plan"]
    return lines


UNREADABLE = {
    "missing": (_drop, "no decision record"),
    "recorded twice": (_twice, "2 decision records"),
    "another schema": (_set(schema="velocity.decision.v0"), "not a velocity.decision.v1"),
    "another mode": (_set(mode="DEV"), "of mode 'DEV'"),
    "not a BUY": (_set(action="HOLD"), "not the BUY"),
    "another security": (_set(security_id="NYSE:BBB"), "not the NYSE:LHX held"),
    "decided at its fill": (_set(as_of=DAYS[1].isoformat()), "not before the position's first fill"),
    "no session": (_set(as_of="not a date"), "names no session"),
    "a float in it": (_set(inputs={"close": 100.5}), "cannot be read"),
    "no plan field": (_no_plan_field, "has no plan field"),
    "a plan that is text": (_set(plan="exit.v1"), "holds exactly"),
    "a field added to the plan": (_plan(stop="95"), "holds exactly"),
    "hold_sessions as text": (_plan(hold_sessions="20"), "time limit"),
    "hold_sessions a bool": (_plan(hold_sessions=True), "time limit"),
    "hold_sessions 0": (_plan(hold_sessions=0), "time limit"),
    "exit_before_release as text": (_plan(exit_before_release="true"), "True or False"),
}


@pytest.mark.parametrize("defect", sorted(UNREADABLE))
def test_a_buy_record_that_cannot_be_found_or_read_holds_no_exit_plan_with_its_alert(defect: str) -> None:
    """Acceptance 2: the restart never guesses a plan. The position is held under its stop with NO_EXIT_PLAN at every
    close after the restart (not sold at its time limit), and the operator gets one urgent alert that says why."""
    edit, why = UNREADABLE[defect]
    rows = drifting(24)
    ex, journal, alerts, rules = restarted(rows, 23, FAR, 10, edit=edit)
    assert ex.holdings() == {SID: 10} and exit_lines(journal) == []
    after = [j for j in decisions(journal) if j["as_of"] > DAYS[4].isoformat()]
    assert len(after) == 19 and all(codes(j) == [NO_EXIT_PLAN] for j in after)
    assert all(h.plan is None for seen in rules.seen.values() for h in seen.values())
    (alert,) = alerts.all()
    assert alert.alert_id == f"plan:{BUY_ID}" and alert.urgent and why in alert.text, alert.text
    assert "one seller at a time" in alert.text and "could sell the shares twice" in alert.text  # P2-1, uncut


def test_a_buy_recorded_without_a_plan_is_read_as_no_plan_and_is_no_lost_plan() -> None:
    """A BUY whose record says ``plan`` null (entry rules run alone) carried no plan: the restart holds the position
    NO_EXIT_PLAN as the run without the stop does, and raises no lost-plan alert (the HOLD itself alerts in PAPER and
    LIVE at each close)."""
    rows = drifting(24)
    ex, journal, alerts, _ = restarted(rows, 23, FAR, 10, edit=_set(plan=None))
    assert ex.holdings() == {SID: 10} and alerts.all() == []
    assert all(codes(j) == [NO_EXIT_PLAN] for j in decisions(journal) if j["as_of"] > DAYS[4].isoformat())


class EntryAlone:
    """Entry rules run alone beside the exit rules: the BUY carries no plan (``TradePlan`` would attach exit.v1's),
    and the exit rules decide the position it opens."""

    name = "buy-once+exit.v1"

    def __init__(self, day: dt.date) -> None:
        self.entries, self.exits = BuyOnce(day), ExitRules()

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        exits = self.exits.decide(ctx)
        held = {p.security_id for p in exits}
        return exits + [p for p in self.entries.decide(ctx) if p.security_id not in held]


def test_a_plan_less_buy_approved_in_this_run_is_never_looked_up_as_a_lost_plan() -> None:
    """Juno's S14-P02 review, P3-2 (her mutant M9): a BUY risk approved in this run is never rebuilt, a BUY that
    carried no plan included. Bought and held in one run with no restart, the position holds NO_EXIT_PLAN (what it
    carried), and the operator gets no "held without its exit plan after a restart" alert."""
    rows = drifting(24)
    store = bars(rows)
    clock = SimClock(CAL)
    ex = sim(store)
    alerts = Alerts("BACKTEST")
    journal = run(timeline(CAL, DAYS[0], DAYS[23]), clock, MarketView(store, clock, vintage=LOADED),
                  EntryAlone(DAYS[0]), ex, RISK, earnings=events(clock, FAR), alerts=alerts)
    assert ex.holdings() == {SID: 10} and trades(ex) == [(Side.BUY, DAYS[1], D(rows[1][0]), 10)]
    assert [(j["action"], j["plan"]) for j in decisions(journal) if j["as_of"] == DAYS[0].isoformat()] == [
        ("BUY", None)]
    held = [j for j in decisions(journal) if j["as_of"] > DAYS[0].isoformat()]
    assert len(held) == 23 and all(codes(j) == [NO_EXIT_PLAN] for j in held)
    assert alerts.all() == []


def every(journals: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Every earlier journal of the replay, in order, each once: what ``earlier`` is."""
    return [line for journal in journals for line in journal]


def restarted_twice(rows: list[Any], last: int, release: dt.date, cuts: tuple[int, int], plan: ExitPlan,
                    given: Callable[[list[list[dict[str, Any]]]], list[dict[str, Any]]] = every,
                    ) -> tuple[SimExecutor, list[dict[str, object]], Alerts]:
    """The replay stopped after ``cuts[0]`` and after ``cuts[1]`` events and run on each time as a new process
    (``restarted``): the first run's rules carry ``plan``, the later ones today's; each later run is given
    ``given(the journals before it)`` as ``earlier``."""
    store = bars(rows)
    ex = sim(store)
    timed = list(timeline(CAL, DAYS[0], DAYS[last]))
    alerts = Alerts("BACKTEST")
    journals: list[list[dict[str, Any]]] = []
    bounds = [0, *cuts, len(timed)]
    for n, (start, end) in enumerate(zip(bounds, bounds[1:])):
        clock = SimClock(CAL)
        rules = TradePlan(BuyOnce(DAYS[0]), ExitRules(plan)) if n == 0 else TradePlan(BuyOnce(DAYS[0]))
        journals.append(run(timed[start:end], clock, MarketView(store, clock, vintage=LOADED), rules, ex, RISK,
                            earnings=events(clock, release), alerts=alerts,
                            earlier=None if n == 0 else [dict(line) for line in given(journals)]))
    return ex, every(journals), alerts  # type: ignore[return-value]


# cuts: (2, 9) the entry working across the first stop; (4, 8) and (10, 30) mid-hold, both before the time limit
@pytest.mark.parametrize(("plan", "cuts"), [(SHORT, (2, 9)), (SHORT, (4, 8)), (PLAN, (10, 30))],
                         ids=["recorded-5-entry-working", "recorded-5-mid-hold", "exit.v1-mid-hold"])
def test_a_replay_stopped_twice_with_every_earlier_journal_exits_as_the_run_without_the_stops(
        plan: ExitPlan, cuts: tuple[int, int]) -> None:
    """Juno's S14-P02 review, P3-3 (ADR-006): after a second stop the BUY's record is in the first run's journal
    only. Given the journals of every earlier run, in order, each once, the third run follows the recorded plan: the
    same fills, decision lines and reviews as the run without the stops, and no alert."""
    rows = drifting(24)
    ex_a, journal_a = straight(rows, 23, FAR, plan)
    ex_b, journal_b, alerts = restarted_twice(rows, 23, FAR, cuts, plan)
    assert trades(ex_b) == trades(ex_a) and len(trades(ex_a)) == 2
    assert decisions(journal_b) == decisions(journal_a) and reviews(journal_b) == reviews(journal_a)
    assert [codes(j) for j in exit_lines(journal_b)] == [[TIME_LIMIT]]
    assert alerts.all() == []


@pytest.mark.parametrize(("given", "why"), [
    (lambda journals: journals[-1], "no decision record"),  # the previous run's journal only
    (lambda journals: journals[0] + every(journals), "2 decision records"),  # the first run's twice
], ids=["previous-only", "first-twice"])
def test_a_replay_stopped_twice_without_every_earlier_journal_once_fails_closed(given: Any, why: str) -> None:
    """The contract's edges (P3-3): the previous run's journal alone holds no record of the BUY, and a journal given
    twice holds it twice. Either way the plan is never guessed: held NO_EXIT_PLAN past its time limit, one alert."""
    rows = drifting(24)
    ex, journal, alerts = restarted_twice(rows, 23, FAR, (10, 30), PLAN, given)
    assert ex.holdings() == {SID: 10} and exit_lines(journal) == []
    (alert,) = alerts.all()
    assert alert.alert_id == f"plan:{BUY_ID}" and why in alert.text, alert.text


def test_the_lost_plan_alert_keeps_its_one_seller_caution_whatever_the_reason() -> None:
    """Juno's S14-P02 review, P2-1: the alert points to the runbook's one-seller sale (stop the engine, then turn the
    stop into the sale), never "sell by hand" beside a resting stop. The outbox keeps an alert's first ``TEXT_CHARS``
    characters, so the advice comes before the reason, whose length varies: a long reason is cut, never the advice."""
    alerts = Alerts("BACKTEST")
    _plan_lost(SID, BUY_ID, "a reason " * 200, alerts, CAL.close_utc(DAYS[0]))
    (alert,) = alerts.all()
    assert alert.urgent and len(alert.text) == TEXT_CHARS and "sell by hand" not in alert.text
    for words in ("NO_EXIT_PLAN", "docs/runbooks/KILL_COMMAND.md §2", "stop the engine",
                  "turn the stop into the sale, one seller at a time", "could sell the shares twice"):
        assert words in alert.text


def test_earlier_is_a_journal_and_only_a_replay_takes_one() -> None:
    store = bars(drifting(3))
    clock = SimClock(CAL)
    with pytest.raises(SeamError, match="journals of every earlier run of this replay, in order, each once"):
        run(timeline(CAL, DAYS[0], DAYS[1]), clock, MarketView(store, clock, vintage=LOADED), ExitRules(), sim(store),
            RISK, earlier={"kind": "decision"})  # type: ignore[arg-type]


# --------------------------------------------------------------------------- the reader itself


def _record(plan: ExitPlan | None = PLAN, mode: str = "BACKTEST") -> dict[str, Any]:
    p = Proposal(BUY_ID, DAYS[0], SID, Action.BUY, WHY, legs=(ENTRY, FAR_TRAIL), plan=plan)
    return {"kind": "decision", **stored(decision_record(p, RunStamp(mode, "buy-once+exit.v1"),
                                                         created_at=CAL.close_utc(DAYS[0]), portfolio_state_ref=None))}


def test_the_reader_reads_the_plan_decision_record_wrote_in_either_form() -> None:
    """``EarlierDecisions`` reads the record as stored (a journal line, a ledger record) and as built; journal lines
    of other kinds and records without a text id are passed over."""
    line = _record(SHORT)
    built = {"kind": "decision", **decision_record(Proposal(BUY_ID, DAYS[0], SID, Action.BUY, WHY,
                                                            legs=(ENTRY, FAR_TRAIL), plan=SHORT),
                                                   RunStamp("BACKTEST", "x"), created_at=CAL.close_utc(DAYS[0]),
                                                   portfolio_state_ref=None)}
    for record in (line, built):
        earlier = EarlierDecisions.of([{"kind": "risk_review", "decision_id": BUY_ID}, {"kind": "decision"}, record],
                                      "BACKTEST")
        assert earlier.plan(BUY_ID, SID, DAYS[1]) == SHORT
    assert EarlierDecisions.of([_record(None)], "BACKTEST").plan(BUY_ID, SID, DAYS[1]) is None
    with pytest.raises(PlanUnreadable, match="of mode 'BACKTEST', the run is PAPER"):
        EarlierDecisions.of([line], "PAPER").plan(BUY_ID, SID, DAYS[1])


def test_a_masked_decision_id_is_found_as_the_record_keeps_it() -> None:
    """``decision_record`` masks account-shaped text in every text, the decision id included; the executor names the
    clear id, so the reader looks it up masked."""
    clear = f"{DAYS[0]}/{SID}/U1234567 HOLDINGS"
    p = Proposal(clear, DAYS[0], SID, Action.BUY, WHY, legs=(ENTRY, FAR_TRAIL), plan=SHORT)
    line = {"kind": "decision", **stored(decision_record(p, RunStamp("BACKTEST", "x"),
                                                         created_at=CAL.close_utc(DAYS[0]), portfolio_state_ref=None))}
    assert "U1234567" not in str(line["decision_id"])
    assert EarlierDecisions.of([line], "BACKTEST").plan(clear, SID, DAYS[1]) == SHORT


# --------------------------------------------------------------------------- PAPER: the mode's ledger, a new process


class Approving:
    """A PAPER risk double that approves every proposal as proposed; it names its mode, hash and ledger and keeps no
    halt book. It writes no review: the test reads the decisions."""

    name, fees, halts = "Approving", None, None
    _n = 0

    def __init__(self, ledger: Any) -> None:
        self.mode, self.risk_hash, self.ledger = "PAPER", "a" * 64, ledger

    @staticmethod
    def bound_to(clock: object) -> bool:
        return True

    def review(self, p: Proposal) -> Approval | Vetoed:
        Approving._n += 1
        return issue(approval_id=f"T-{p.decision_id}-{Approving._n}", decision_id=p.decision_id,
                     security_id=p.security_id, legs=p.legs, verdict="APPROVED", mode="PAPER", reasons=WHY,
                     risk_hash=self.risk_hash, valid_for_session=p.session)


class Buys:
    """The first process's rules: one BUY of 10 SID at ``day``'s close, carrying ``plan``."""

    name = "entry.v1+exit.v1"

    def __init__(self, day: dt.date, plan: ExitPlan) -> None:
        self.day, self.plan = day, plan

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return [Proposal(f"{ctx.session}:{SID}:buy", ctx.session, SID, Action.BUY, WHY, plan=self.plan, legs=(
            Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("100")),
            Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("95"))))] if ctx.session == self.day else []


class Nothing:
    name = "entry.v1"

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return []


class HeldDesk(PaperDesk):
    """The paper account after the restart, as the executor reads it from IBKR: 10 SID held since ``first`` (the
    entry's fill), opened by ``opened_by``, with its stop resting at 98 (raised from the BUY's 95)."""

    def __init__(self, opened_by: str, first: dt.date) -> None:
        super().__init__("PAPER")
        self.opened_by, self.first = opened_by, first

    def holdings(self) -> dict[str, int]:
        return {SID: 10}

    def opened(self) -> dict[str, Any]:
        return {SID: (self.opened_by, self.first)}

    def working_orders(self) -> dict[str, Any]:
        return {SID: (WorkingOrder("ref-stop", self.opened_by, SID, "protective", Side.SELL, Kind.STOP, 10, None,
                                   D("98"), None, TimeInForce.GTC, level=D("98")),)}


S = SESSIONS


def paper_restart(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, plan: ExitPlan, *, buy: bool = True,
                  release: dt.date = S[0] + dt.timedelta(days=120)) -> tuple[HeldDesk, list[dict[str, object]],
                                                                              Alerts, AppendLog]:
    """Process 1 decides a BUY carrying ``plan`` at S[1]'s close and records it in the PAPER ledger (``buy`` False:
    it records nothing); it fills at S[2]'s open. Process 2 (a new clock, ledger object and rules, exit.v1's default
    plan) opens the same ledger and decides the S[3] and S[4] closes for the position IBKR shows; the release
    reacts on ``release`` (far by default)."""
    wall = [close(S[1]) + dt.timedelta(hours=1)]
    monkeypatch.setattr(clock_module, "utc_now", lambda: wall[0])
    path = tmp_path / "paper.jsonl"
    ledger = AppendLog.open(path, mode="PAPER")
    real = RealClock(CAL)
    alerts = Alerts("PAPER", tmp_path / "alerts.jsonl")
    run(closes(wall, (S[1],)), real, MarketView(bars_at_close(), real), Buys(S[1], plan) if buy else Nothing(),
        PaperDesk("PAPER"), Approving(ledger), ledger=ledger, alerts=alerts, **CODE)
    ledger.close()

    ledger = AppendLog.open(path, mode="PAPER")  # the restart
    real = RealClock(CAL)
    desk = HeldDesk(f"{S[1]}:{SID}:buy", S[2])
    journal = run(closes(wall, (S[3], S[4])), real, MarketView(bars_at_close(), real), TradePlan(Nothing()), desk,
                  Approving(ledger), earnings=events(real, release, fetched=S[0]), ledger=ledger, alerts=alerts,
                  **CODE)
    return desk, journal, alerts, ledger


def test_a_paper_restart_rebuilds_the_plan_from_the_ledger_and_sells_at_its_time_limit(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The plan the BUY carried (3 sessions) is read from the PAPER ledger as the writer appended it: held at S[3]
    (2 of 3), EXIT at S[4]'s close (the plan's time limit, not exit.v1's 20), approved and handed to the executor
    for the next open. The stop at 98 is untouched; the ledger holds the EXIT decision; no alert."""
    desk, journal, alerts, ledger = paper_restart(monkeypatch, tmp_path, ExitPlan("exit.v1", 3, True))
    held, sold = decisions(journal)
    assert (held["action"], codes(held)[0]) == ("HOLD", PLAN_HOLD)
    assert (sold["action"], codes(sold)[0]) == ("EXIT", TIME_LIMIT)
    assert sold["position"]["plan"] == {"version": "exit.v1", "hold_sessions": 3,  # type: ignore[index]
                                        "exit_before_release": True}
    assert [s["level"] for s in sold["position"]["sells"]] == ["98"]  # type: ignore[index]
    assert [(a.decision_id, [(g.leg, g.quantity) for g in a.legs]) for a in desk.submitted[S[4]]] == [
        (sold["decision_id"], [("exit", 10)])]
    assert [x["decision_id"] for x in ledger.records("decision")][-1] == sold["decision_id"]
    assert alerts.all() == []
    ledger.close()


def test_a_paper_restart_sells_before_a_release(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The rebuilt plan's sale before a release: the release reacts at S[6] (pre-market); S[3]'s close holds (three
    sessions on), S[4]'s sells at the next open (two sessions on)."""
    desk, journal, alerts, ledger = paper_restart(monkeypatch, tmp_path, PLAN, release=S[6])
    held, sold = decisions(journal)
    assert held["action"] == "HOLD" and (sold["action"], codes(sold)) == ("EXIT", [EARNINGS_AHEAD])
    assert desk.submitted[S[3]] == [] and len(desk.submitted[S[4]]) == 1
    assert alerts.all() == []
    ledger.close()


def test_a_paper_restart_without_the_buys_record_holds_no_exit_plan_and_alerts(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The ledger holds no record of the BUY IBKR's position names: held NO_EXIT_PLAN at both closes, nothing sold,
    one urgent lost-plan alert, and the HOLD's own alert at each close (S11-P04 review, P2-3)."""
    desk, journal, alerts, ledger = paper_restart(monkeypatch, tmp_path, PLAN, buy=False)
    assert [(j["action"], codes(j)) for j in decisions(journal)] == [("HOLD", [NO_EXIT_PLAN])] * 2
    assert desk.submitted[S[3]] == [] and desk.submitted[S[4]] == []
    buy_id = f"{S[1]}:{SID}:buy"
    found = {a.alert_id: a for a in alerts.all()}
    assert found[f"plan:{buy_id}"].urgent and "no decision record" in found[f"plan:{buy_id}"].text
    assert sorted(found) == sorted([f"plan:{buy_id}", *(f"hold:{j['decision_id']}:{NO_EXIT_PLAN}"
                                                         for j in decisions(journal))])
    ledger.close()


def test_a_connected_run_reads_its_ledger_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    wall = [close(S[1]) + dt.timedelta(hours=1)]
    monkeypatch.setattr(clock_module, "utc_now", lambda: wall[0])
    ledger = AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER")
    real = RealClock(CAL)
    with pytest.raises(SeamError, match="from its mode's ledger only"):
        run(closes(wall, (S[1],)), real, MarketView(bars_at_close(), real), Nothing(), PaperDesk("PAPER"),
            Approving(ledger), ledger=ledger, alerts=Alerts("PAPER", tmp_path / "alerts.jsonl"), earlier=[], **CODE)
    assert list(ledger.records()) == []
    ledger.close()


# --------------------------------------------------------------------------- root fix: the ledger checks each leg


def _paper(p: Proposal) -> dict[str, Any]:
    return decision_record(p, RunStamp("PAPER", "entry.v1+exit.v1", "v0.9-paper", "c" * 64),
                           created_at=close(S[1]), portfolio_state_ref=None)


def test_a_recorded_leg_and_plan_read_back_as_the_proposal_carried_them(tmp_path: Path) -> None:
    """``Leg.from_record`` and ``ExitPlan.from_record`` are the inverse of ``decision_record``, in its built form and
    as the ledger stores it and reads it back."""
    legs = (Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("100.25")),
            Leg("protective", Side.SELL, Kind.TRAILING_STOP, 10, trail=D("4.50")))
    p = Proposal("d-buy", S[1], SID, Action.BUY, WHY, legs=legs, plan=SHORT)
    record = _paper(p)
    with AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER") as ledger:
        ledger.append("decision", record, now=close(S[1]))
        (back,) = ledger.records("decision")
    for form in (record, back):
        assert tuple(Leg.from_record(g) for g in form["legs"]) == legs
        assert ExitPlan.from_record(form["plan"]) == SHORT
    exit_leg = Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 10, tif=TimeInForce.DAY)
    assert Leg.from_record(_paper(Proposal("d-exit", S[1], SID, Action.EXIT, WHY, legs=(exit_leg,)))["legs"][0]) \
        == exit_leg


def _leg(**change: Any) -> dict[str, Any]:
    good = {"leg": "protective", "side": "SELL", "kind": "STP", "quantity": 10, "limit": None, "stop": D("95"),
            "trail": None, "tif": "GTC"}
    return {**good, **change}


BAD_LEGS = {
    "a protective BUY": ([_leg(side="BUY")], "is a SELL"),
    "a protective market-on-open": ([_leg(kind="MOO", stop=None)], "a stop or a trailing stop"),
    "a market-on-open exit with a stop price": ([_leg(leg="exit", kind="MOO", tif="DAY")], "carries no stop"),
    "a stop with no price": ([_leg(stop=None)], "needs its stop"),
    "a stop at zero": ([_leg(stop=D("0"))], "above zero"),
    "a price that is no number": ([_leg(stop="ninety-five")], "not a number"),
    "a role it does not know": ([_leg(leg="target")], "unknown leg"),
    "an order type it does not know": ([_leg(kind="FOO")], "not a valid Kind"),
    "no side": ([{k: v for k, v in _leg().items() if k != "side"}], "KeyError"),
    "no shares": ([_leg(quantity=0)], "positive whole number"),
    "shares as text": ([_leg(quantity="10")], "positive whole number"),
    "a protective stop for the day": ([_leg(tif="DAY")], "GTC"),
    "a leg that is text": (["protective"], "mapping"),
    "legs that are a mapping": (_leg(), "a list of legs"),
}


EXIT_MOO = Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 10, tif=TimeInForce.DAY)
EXIT_RECORD = _leg(leg="exit", kind="MOO", stop=None, tif="DAY")  # EXIT_MOO as decision_record writes it


@pytest.mark.parametrize("defect", sorted(BAD_LEGS))
def test_the_ledger_refuses_a_decision_whose_leg_leg_would_refuse(tmp_path: Path, defect: str) -> None:
    """Root fix (S11-P12, Juno's build review P3-R2-1): a bad leg is refused when the decision is appended, before
    anything is written, not first by the outcome reader. The same check runs on the record as stored, so a leg that
    passes it reads back: an EXIT's exit leg, and a HOLD's null legs (Juno's S14-P02 review, P3-1: a HOLD with a leg
    is refused whole, below)."""
    legs, words = BAD_LEGS[defect]
    record = {**_paper(Proposal("d-bad", S[1], SID, Action.EXIT, WHY, legs=(EXIT_MOO,))), "legs": legs}
    with AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER") as ledger:
        with pytest.raises(LedgerRefused, match=words):
            ledger.append("decision", record, now=close(S[1]))
        assert list(ledger.records()) == []
        ledger.append("decision", {**record, "legs": [EXIT_RECORD]}, now=close(S[1]))  # a good leg passes
        hold = _paper(Proposal("d-none", S[1], SID, Action.HOLD, WHY))
        ledger.append("decision", {**hold, "legs": None}, now=close(S[1]))
        assert [x["decision_id"] for x in ledger.records("decision")] == ["d-bad", "d-none"]


ENTRY_LMT = {"leg": "entry", "side": "BUY", "kind": "LMT", "quantity": 10, "limit": D("100"), "stop": None,
             "trail": None, "tif": "DAY"}
PLAN_RECORD = {"version": "exit.v1", "hold_sessions": 20, "exit_before_release": True}
# Juno's S14-P02 review, P3-1 (her probe_ledger.py): each leg alone is one Leg builds, but the decision is not one
# Proposal builds. Action, legs, plan, and the words of Proposal's own refusal.
WHOLE = {
    "a HOLD with a leg": ("HOLD", [_leg()], None, "a HOLD decision carries no order legs"),
    "a BUY with an exit leg": ("BUY", [ENTRY_LMT, EXIT_RECORD], None, "carries no exit leg"),
    "a BUY with two entries": ("BUY", [ENTRY_LMT, ENTRY_LMT], None, "a BUY has one entry leg"),
    "a BUY with no entry": ("BUY", [_leg()], None, "a BUY needs an entry leg"),
    "an EXIT with an entry leg": ("EXIT", [EXIT_RECORD, ENTRY_LMT], None, "a EXIT carries exit legs only"),
    "a BUY whose stop is at its limit entry": ("BUY", [ENTRY_LMT, _leg(stop=D("100"))], None, "would sell at once"),
    "a BUY whose stop is for fewer shares": ("BUY", [ENTRY_LMT, _leg(quantity=9)], None,
                                             "for exactly the entry's quantity"),
    "a HOLD with a plan": ("HOLD", [], PLAN_RECORD, "only a BUY carries an exit plan"),
    "a TRIM as a limit order": ("TRIM", [_leg(leg="exit", kind="LMT", quantity=5, stop=None, limit=D("101"),
                                              tif="DAY")], None, "a TRIM is a market-on-open order"),
}


@pytest.mark.parametrize("defect", sorted(WHOLE))
def test_the_ledger_refuses_a_decision_proposal_would_refuse_as_the_outcome_reader_does(tmp_path: Path,
                                                                                       defect: str) -> None:
    """Juno's S14-P02 review, P3-1: the ledger reads the whole decision with the outcome reader's own reader
    (``Proposal.from_record``), so a decision the outcome reader would refuse later is refused when it is appended,
    before anything is written, with the same words."""
    action, legs, plan, words = WHOLE[defect]
    record = {**_paper(Proposal("d-whole", S[1], SID, Action.HOLD, WHY)), "action": action, "legs": legs,
              "plan": plan}
    with pytest.raises(OutcomeRefused, match=words):
        outcomes._read(record)
    with AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER") as ledger:
        with pytest.raises(LedgerRefused, match=f"is not a decision velocity.orchestrator.Proposal builds: .*{words}"):
            ledger.append("decision", record, now=close(S[1]))
        assert list(ledger.records()) == []


@pytest.mark.parametrize("as_of", ["20261015", "2026-W42-4", "2026-10-15T00:00:00+00:00", None, 20261015])
def test_a_decisions_session_is_a_date_or_its_iso_text(tmp_path: Path, as_of: Any) -> None:
    """``as_of`` is read as the date it was written (``YYYY-MM-DD`` in the stored form): other text ``fromisoformat``
    reads is refused on append, since readers compare it as text (a close already recorded, ``resume``)."""
    record = {**_paper(Proposal("d-day", S[1], SID, Action.HOLD, WHY)), "as_of": as_of}
    with pytest.raises(OutcomeRefused, match="cannot be read as a decision"):
        outcomes._read(record)
    with AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER") as ledger:
        with pytest.raises(LedgerRefused, match="is not a decision velocity.orchestrator.Proposal builds"):
            ledger.append("decision", record, now=close(S[1]))
        assert list(ledger.records()) == []


def test_the_outcome_reader_reads_both_plans_with_the_restarts_reader() -> None:
    """Juno's S14-P02 review, P3-6: one reader of a recorded plan. A plan with a field the writer never writes is
    refused by the outcome reader as by the restart and the ledger: the BUY's own ``plan``, and the ``plan`` in a
    held decision's position snapshot (``SNAPSHOT_UNREADABLE``, before any bar is read)."""
    buy = _paper(Proposal("d-buy", S[1], SID, Action.BUY, WHY, legs=(ENTRY,), plan=PLAN))
    with pytest.raises(OutcomeRefused, match="holds exactly"):
        outcomes._read({**buy, "plan": {**PLAN_RECORD, "stop": "95"}})
    hold = Proposal("d-hold", S[3], SID, Action.HOLD, WHY)
    stop = {"leg": "protective", "kind": "STP", "quantity": 10, "level": "95", "limit": None, "trail": None}
    snapshot = {"quantity": 10, "opened_by": "d-buy", "opened": S[2].isoformat(), "sessions": 2, "plan": PLAN_RECORD,
                "sells": [stop], "unreadable": []}
    assert outcomes._terms(hold, snapshot).limit_at == 18  # the plan as recorded: 20 sessions, 2 held
    with pytest.raises(OutcomeRefused, match="holds exactly") as refused:
        outcomes._terms(hold, {**snapshot, "plan": {**PLAN_RECORD, "stop": "95"}})
    assert refused.value.limit == "SNAPSHOT_UNREADABLE"


ROUND_TRIP = [
    Proposal("d-buy", S[1], SID, Action.BUY, WHY, legs=(Leg("entry", Side.BUY, Kind.LIMIT, 10, limit=D("100.25")),
                                                        Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("95"))),
             plan=SHORT),
    Proposal("d-plain", S[1], SID, Action.BUY, WHY, legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10),)),
    Proposal("d-exit", S[1], SID, Action.EXIT, WHY, legs=(EXIT_MOO,)),
    Proposal("d-trim", S[1], SID, Action.TRIM, WHY, legs=(Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 4),)),
    Proposal("d-hold", S[1], SID, Action.HOLD, WHY),
    Proposal("d-none", S[1], SID, Action.NO_TRADE, WHY),
]


@pytest.mark.parametrize("p", ROUND_TRIP, ids=[p.decision_id for p in ROUND_TRIP])
def test_a_recorded_decision_reads_back_as_the_proposal_it_was(tmp_path: Path, p: Proposal) -> None:
    """``Proposal.from_record`` is the inverse of ``decision_record`` for what it reads (id, session, security,
    action, reasons, legs, plan), built and as the ledger stores and reads it back; the outcome reader reads the same
    proposal."""
    record = _paper(p)
    with AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER") as ledger:
        ledger.append("decision", record, now=close(S[1]))
        (back,) = ledger.records("decision")
    for form in (record, stored(record), back):
        assert Proposal.from_record(form) == p
    assert outcomes._read(back)[0] == p
    with pytest.raises(ValueError, match="mapping of its fields"):
        Proposal.from_record([record])
    with pytest.raises(ValueError, match="cannot be read: KeyError"):
        Proposal.from_record({k: v for k, v in record.items() if k != "reasons"})


@pytest.mark.parametrize(("plan", "words"), [
    ({"version": "exit.v1", "hold_sessions": 20}, "holds exactly"),
    ({**PLAN.__dict__, "stop": "95"}, "holds exactly"),
    ({"version": "exit.v1", "hold_sessions": 0, "exit_before_release": True}, "time limit"),
    ({"version": "exit.v1", "hold_sessions": True, "exit_before_release": True}, "time limit"),
    ({"version": " ", "hold_sessions": 20, "exit_before_release": True}, "rule version"),
    ("exit.v1", "holds exactly"),
])
def test_the_ledger_refuses_a_plan_the_restart_could_not_read(tmp_path: Path, plan: Any, words: str) -> None:
    """The plan this package reads at a restart is checked by the same reader when the BUY is appended."""
    record = {**_paper(Proposal("d-buy", S[1], SID, Action.BUY, WHY, legs=(ENTRY,), plan=PLAN)), "plan": plan}
    with AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER") as ledger:
        with pytest.raises(LedgerRefused, match=words):
            ledger.append("decision", record, now=close(S[1]))
        assert list(ledger.records()) == []
