"""S13-P14: the follow-ups from Juno's S13-P03 review (docs/reviews/S13-P03_REVIEW_2026-12-01.md).

- P2-2, resuming a close already recorded (DATA_CONTRACTS §3 "Resuming a close"; ``velocity.engine.resume``): a
  restart inside a close the mode's ledger already holds records nothing twice, sends nothing of it, runs the ratchet
  and alerts the operator about what waits; the refusals that stay (a second event of a close in one run, a decision
  id recorded at an earlier close, a close whose window has passed) still stop the run.
- P3-5, the executor's cancel contract: a cancel counts as made only when a request left, and none is sent again while
  the order's cancel is pending, so the loop writes one ``halt_cancel`` line per request.
- Round 2, R2-P3-2: a bare id whose cancel raises never costs the valid cancels their lines.
- Juno's S13-P14 review, round 1: P2-1, a HaltCancel whose cancel raises never holds back the later cancels or the
  lines of those made; P2-2, the resume alert says what happens next to each unsent approval (a REDUCE's sale is not
  sold again).

Nothing connects to anything: the desks and the IBKR client are fakes, the account ids obvious fakes, and no order is
placed.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pytest
from fake_ib import FakeIB
from test_broker_ibkr import entry, intent, writer
from test_decision_writer_s13p03 import CODE, Counting, Kill, ReviewDies, closes, holding, watch
from test_halts_s12p05 import PaperDesk, RestingDesk, Script, bars_at_close, bracket, close, file_book, opening
from test_risk_engine import BBB, CAL, PAPER_LIMITS, SESSIONS, SID, MemoryOutbox

from velocity.broker import types as t
from velocity.broker.writer import cancel_sent
from velocity.engine import clock as clock_module
from velocity.engine.clock import Event, EventTooLate, Phase, RealClock
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.journal import CANCEL_KIND
from velocity.engine.resume import FLATTEN, REDUCE, SALE_POLICIES, RecordedApproval, recorded_close
from velocity.engine.runner import SeamError, run
from velocity.engine.view import MarketView
from velocity.ledger import AppendLog
from velocity.ledger.log import LedgerRefused
from velocity.orchestrator import DecisionContext, Proposal
from velocity.orchestrator.types import WorkingOrder
from velocity.reporting.alerts import Alerts
from velocity.risk.engine import KILL_CODES
from velocity.risk.halts import HaltCancel, Policy, Trigger

S = SESSIONS
T, T1 = S[2], S[3]
UTC = dt.timezone.utc


class Crash(Exception):
    """The process dies (a kill -9 or a power cut stands for it): raised where the test says."""


class Desk(PaperDesk):
    """``PaperDesk`` that records its ratchets (``on_close``) and, when told, dies at ``submit``: after every
    decision and review of the close is recorded, before anything is sent."""

    def __init__(self, mode: str = "PAPER", *, dies: bool = False) -> None:
        super().__init__(mode)
        self.dies, self.closed = dies, []  # type: ignore[var-annotated]

    def submit(self, approvals: list[Any], session: dt.date) -> None:
        if self.dies:
            raise Crash("the process died before sending")
        super().submit(approvals, session)

    def on_close(self, session: dt.date) -> None:
        self.closed.append(session)


class Seen:
    """An orchestrator that proposes a NO_TRADE at each close and records the closes it was asked about."""

    name = "seen.v1"

    def __init__(self) -> None:
        self.asked: list[dt.date] = []

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        self.asked.append(ctx.session)
        return [watch(ctx.session)]


def ids(ledger: AppendLog, kind: str) -> list[str]:
    return [str(x["decision_id"]) for x in ledger.records(kind)]


# --------------------------------------------------------------------------- P2-2: resuming a close


def test_a_restart_inside_a_recorded_close_records_nothing_twice_sends_nothing_and_alerts(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Juno's S13-P03 review, P2-2 (her ``probe_rerun.py``): the operator's FLATTEN of the 10 SID held is in force. At
    T's close the first process records the sale and the NO_TRADE, risk approves the sale, and the process dies before
    sending. It restarts the same evening, inside T's window: T's close is resumed, not decided again. Nothing is
    appended or reviewed for it, the Orchestrator is not asked, nothing is submitted, the ratchet runs, and an urgent
    alert names the approved sale that waits. At T+1's close the FLATTEN sells again under T+1's id and it is sent.
    Before this package the restart stopped at ``decision_id … is already recorded`` and T+1 never came."""
    path = tmp_path / "paper.jsonl"
    ledger = AppendLog.open(path, mode="PAPER")
    real, r, _, wall = holding(monkeypatch, tmp_path, ledger)
    opening(r.halts, S[1], "300000", PAPER_LIMITS)
    halt = r.halts.kill(Policy.FLATTEN, words="the operator: sell SID", at=close(S[1]), security_id=SID)
    with pytest.raises(Crash):
        run(closes(wall, (T,)), real, MarketView(bars_at_close(), real), Seen(), Desk(dies=True), r, ledger=ledger,
            **CODE)
    sale = f"kill/{halt.halt_id}/{T}"
    assert ids(ledger, "decision") == [sale, f"{T}:{SID}:watch"]
    assert [(x["decision_id"], x["verdict"]) for x in ledger.records("risk_review")] == [(sale, "APPROVED")]
    before = list(ledger.records())
    ledger.close()

    ledger = AppendLog.open(path, mode="PAPER")  # the restart: a new process, the same ledger and halt book
    real, r, _, wall = holding(monkeypatch, tmp_path, ledger)
    rules, desk = Seen(), Desk()
    journal = run(closes(wall, (T, T1)), real, MarketView(bars_at_close(), real), rules, desk, r, ledger=ledger,
                  **CODE)
    after = list(ledger.records())
    assert after[:len(before)] == before  # the chain kept, and nothing of T's close appended again
    assert [x["decision_id"] for x in after[len(before):] if x["kind"] == "decision"] == [
        f"kill/{halt.halt_id}/{T1}", f"{T1}:{SID}:watch"]
    assert rules.asked == [T1] and desk.submitted[T] == [] and desk.closed == [T, T1]
    assert [(a.decision_id, [g.quantity for g in a.legs]) for a in desk.submitted[T1]] == [
        (f"kill/{halt.halt_id}/{T1}", [10])]
    assert all(j.get("as_of") != T.isoformat() for j in journal)  # the resumed close adds no line
    (alert,) = [a for a in Alerts("PAPER", tmp_path / "alerts.jsonl").all() if a.alert_id == f"resume:{T}"]
    assert alert.urgent and sale in alert.text and "never sent" in alert.text and "next close" in alert.text
    assert "1 FLATTEN sale approved but never sent: the FLATTEN sells again at the next close while it stands" \
        in alert.text  # and it did, at T+1 (Juno's S13-P14 review, P2-2)


def test_a_flatten_ordered_after_the_crash_sells_at_the_resumed_close_and_no_sale_is_recorded_twice(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """P2-2's "FLATTEN and REDUCE sales must not wait a session when they can be resumed": at T's close the first
    process records the sale of the operator's FLATTEN of SID, and dies before risk's review of it is recorded. The
    operator then flattens the whole account. The restart resumes T: the sale already recorded is not proposed again
    (the ledger would refuse it) and waits, named in the alert; the new FLATTEN's sale is recorded, reviewed and sent
    at T itself, a fresh approval of this process. The Orchestrator is not asked."""
    path = tmp_path / "paper.jsonl"
    dying = ReviewDies(AppendLog.open(path, mode="PAPER"))
    real, r, _, wall = holding(monkeypatch, tmp_path, dying)
    opening(r.halts, S[1], "300000", PAPER_LIMITS)
    first = r.halts.kill(Policy.FLATTEN, words="the operator: sell SID", at=close(S[1]), security_id=SID)
    with pytest.raises(OSError, match="No space left"):
        run(closes(wall, (T,)), real, MarketView(bars_at_close(), real), Seen(), Desk(), r, ledger=dying, **CODE)
    recorded = f"kill/{first.halt_id}/{T}"
    assert ids(dying.inner, "decision") == [recorded] and ids(dying.inner, "risk_review") == []
    dying.inner.close()

    ledger = AppendLog.open(path, mode="PAPER")
    real, r, _, wall = holding(monkeypatch, tmp_path, ledger)
    second = r.halts.kill(Policy.FLATTEN, words="the operator: sell everything", at=close(T) + dt.timedelta(minutes=30))
    rules, desk = Seen(), Desk()
    journal = run(closes(wall, (T,)), real, MarketView(bars_at_close(), real), rules, desk, r, ledger=ledger, **CODE)
    sale = f"kill/{second.halt_id}/{T}/{SID}"
    assert ids(ledger, "decision") == [recorded, sale] and ids(ledger, "risk_review") == [sale]
    assert [j["decision_id"] for j in journal if j["kind"] == "decision"] == [sale]
    assert [(a.decision_id, [g.quantity for g in a.legs]) for a in desk.submitted[T]] == [(sale, [10])]
    assert rules.asked == [] and desk.closed == [T]
    (alert,) = [a for a in Alerts("PAPER", tmp_path / "alerts.jsonl").all() if a.alert_id == f"resume:{T}"]
    assert alert.urgent and recorded in alert.text and "never reviewed" in alert.text


def recorded_by_an_earlier_process(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, day: dt.date,
                                   rules: Any) -> Path:
    """An earlier PAPER process that decided ``day``'s close (risk vetoes every order) and ended."""
    path = tmp_path / "paper.jsonl"
    with AppendLog.open(path, mode="PAPER") as ledger:
        one_close(monkeypatch, day, rules, Counting("PAPER", ledger), ledger)
    return path


def one_close(monkeypatch: pytest.MonkeyPatch, day: dt.date, rules: Any, risk: Any, ledger: Any,
              alerts: Any = None, events: int = 1) -> list[Any]:
    """``events`` CLOSE events of ``day`` on the real clock, the wall time an hour after the close."""
    monkeypatch.setattr(clock_module, "utc_now", lambda: close(day) + dt.timedelta(hours=1))
    real = RealClock(CAL)
    at = close(day) + dt.timedelta(minutes=5)
    return run([Event(at, Phase.CLOSE, day)] * events, real, MarketView(bars_at_close(), real), rules, Desk(), risk,
               ledger=ledger, alerts=alerts or MemoryOutbox("PAPER"), **CODE)


class Buys:
    """Proposes one BUY of SID at each close, under ``decision_id`` when given (a rules bug that reuses an id)."""

    name = "buys.v1"

    def __init__(self, decision_id: str | None = None) -> None:
        self.decision_id, self.asked = decision_id, 0

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        self.asked += 1
        p = bracket(ctx.session, SID, 1, "100", "95")
        return [p if self.decision_id is None else Proposal(self.decision_id, p.session, p.security_id, p.action,
                                                            p.reasons, legs=p.legs)]


def test_a_resumed_close_with_nothing_waiting_alerts_nobody_and_a_second_event_of_it_is_refused(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """An earlier process decided T's close in full (a NO_TRADE: nothing to review or send). The restart resumes T
    without an alert (nothing waits) and without asking the Orchestrator or risk. A second CLOSE event of T in that
    same run is no resume: it is decided as usual, so the ledger refuses its decision (``already recorded``), fail
    closed."""
    path = recorded_by_an_earlier_process(monkeypatch, tmp_path, T, Seen())
    with AppendLog.open(path, mode="PAPER") as ledger:
        rules, risk, alerts = Seen(), Counting("PAPER", ledger), MemoryOutbox("PAPER")
        assert one_close(monkeypatch, T, rules, risk, ledger, alerts) == []
        assert (rules.asked, risk.reviews, alerts.added) == ([], 0, [])
        assert ids(ledger, "decision") == [f"{T}:{SID}:watch"]
        rules = Seen()
        with pytest.raises(LedgerRefused, match="already recorded"):
            one_close(monkeypatch, T, rules, Counting("PAPER", ledger), ledger, events=2)
        assert rules.asked == [T] and ids(ledger, "decision") == [f"{T}:{SID}:watch"]


def test_a_decision_id_recorded_at_an_earlier_close_still_stops_the_run(monkeypatch: pytest.MonkeyPatch,
                                                                       tmp_path: Path) -> None:
    """Only the close the ledger holds is resumed. At T+1's close a rules bug proposes the id T's close recorded: the
    ledger refuses it (``already recorded``), so it is never reviewed, and the run stops."""
    path = recorded_by_an_earlier_process(monkeypatch, tmp_path, T, Buys("the-same-id"))
    with AppendLog.open(path, mode="PAPER") as ledger:
        rules, risk = Buys("the-same-id"), Counting("PAPER", ledger)
        with pytest.raises(LedgerRefused, match="decision_id the-same-id is already recorded"):
            one_close(monkeypatch, T1, rules, risk, ledger)
        assert rules.asked == 1 and risk.reviews == 0 and ids(ledger, "decision") == ["the-same-id"]


def test_a_restart_after_the_closes_window_never_acts_on_it(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A restart after T+1's open is too late for T's close (``RealClock.window_end``): the event is refused before
    anything is read, cancelled, decided or sent."""
    path = recorded_by_an_earlier_process(monkeypatch, tmp_path, T, Buys())
    monkeypatch.setattr(clock_module, "utc_now", lambda: CAL.open_utc(T1) + dt.timedelta(minutes=1))
    real, desk = RealClock(CAL), Desk()
    with AppendLog.open(path, mode="PAPER") as ledger:
        with pytest.raises(EventTooLate):
            run([Event(close(T) + dt.timedelta(minutes=5), Phase.CLOSE, T)], real, MarketView(bars_at_close(), real),
                Buys(), desk, Counting("PAPER", ledger), ledger=ledger, alerts=MemoryOutbox("PAPER"), **CODE)
        assert desk.closed == [] and desk.submitted == {}


def stored_decision(decision_id: str, day: dt.date, legs: bool = True, codes: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"kind": "decision", "decision_id": decision_id, "as_of": day.isoformat(), "security_id": SID,
            "legs": [{"leg": "entry"}] if legs else [], "reasons": [{"code": c, "text": "t"} for c in codes]}


def stored_review(decision_id: str, verdict: str, approval_id: str | None = None,
                  legs: tuple[str, ...] = ("entry", "protective")) -> dict[str, Any]:
    return {"kind": "risk_review", "decision_id": decision_id, "verdict": verdict, "approval_id": approval_id,
            "security_id": SID, "valid_for_session": T.isoformat(), "legs": [{"leg": g} for g in legs]}


def intent_of(approval_id: str) -> dict[str, Any]:
    return {"kind": "order_intent", "intent_id": f"velpaper-{approval_id}", "approval_id": approval_id}


def test_the_recorded_close_sorts_what_waits_and_what_the_executor_holds() -> None:
    """Known answers (``recorded_close``, records in the ledger's stored form): T's decisions in ledger order; a BUY
    never reviewed waits; an approval no intent names waits; one an intent names is the executor's, a veto after its
    intent or not; a NO_TRADE and another session's records are none of these. A veto ends approvals as the ledger
    does: those before it, the one it names (here another decision's), and every later one but a protective stop's
    alone. A session with no
    decision is None."""
    records = [
        stored_decision("d1", T), stored_review("d1", "APPROVED", "A1"), intent_of("A1"),
        stored_decision("d2", T), stored_review("d2", "SHRUNK", "A2"),
        stored_decision("d3", T),
        stored_decision("d4", T, legs=False),
        stored_decision("d5", T), stored_review("d5", "APPROVED", "A5"), stored_review("d5", "VETOED"),
        stored_review("d5", "APPROVED", "A5b"), stored_review("d5", "APPROVED", "A5p", legs=("protective",)),
        stored_decision("d7", T), stored_review("d7", "APPROVED", "A7"), stored_review("d7", "VETOED", "A7"),
        stored_decision("d8", T), stored_review("d8", "APPROVED", "A8"), intent_of("A8"), stored_review("d8", "VETOED"),
        stored_decision("d9", T), stored_review("d9", "APPROVED", "A9"), stored_review("d7", "VETOED", "A9"),
        stored_decision("d6", T1), stored_review("d6", "APPROVED", "A6"),
    ]
    found = recorded_close(records, T)
    assert found is not None
    assert found.decisions == ("d1", "d2", "d3", "d4", "d5", "d7", "d8", "d9")
    assert found.unreviewed == ("d3",)
    assert [a.approval_id for a in found.unsent] == ["A2", "A5p"]
    assert found.unsent[0] == RecordedApproval("A2", "d2", SID)
    assert [a.approval_id for a in found.intended] == ["A1", "A8"]
    assert found.waiting and recorded_close(records, S[5]) is None
    assert found.alert_text() == (
        f"Velocity restarted inside the close of {T}, after 8 recorded decisions: none was decided, reviewed or sent "
        "again, and the Orchestrator was not asked again. 2 Orchestrator orders approved but never sent, and not sent "
        "later: the next close decides again: d2, d5. 1 Orchestrator order never reviewed by risk, so never sent: the "
        "next close decides again: d3. 2 approved orders with intents: reconciliation settles them.")
    many = recorded_close([x for n in range(5) for x in (stored_decision(f"b{n}", T),)], T)
    assert many is not None and "b0, b1, b2 and 2 more." in many.alert_text()
    quiet = recorded_close([stored_decision("w", T, legs=False)], T)
    assert quiet is not None and not quiet.waiting


def test_the_resume_alert_says_what_happens_next_to_each_kind_of_order() -> None:
    """Juno's S13-P14 review, P2-2, known answers: whose decision it is comes from its reason codes (the kill
    switch's ``KILL_REDUCE`` and ``KILL_FLATTEN``, ``Risk._sale_reason``; any other is the Orchestrator's). An
    approved REDUCE sale never sent is not sold again (risk counts it as sold), so the operator is told to sell by
    hand, first, whatever its place in the ledger; an approved FLATTEN sale sells again at the next close; an
    approved Orchestrator order is never sent and the next close decides again; a kill-switch sale never reviewed
    is proposed again at the next close; an Orchestrator order never reviewed is decided again. An approval an
    intent names is reconciliation's, a REDUCE's too."""
    assert set(SALE_POLICIES) == KILL_CODES  # the codes risk gives its sales
    records = [
        stored_decision("b1", T, codes=("ENTRY_OK",)), stored_review("b1", "APPROVED", "AB"),
        stored_decision("kill/F1/T/SID", T, codes=("KILL_FLATTEN",)), stored_review("kill/F1/T/SID", "APPROVED", "AF",
                                                                                    legs=("exit",)),
        stored_decision("kill/F2/T/SID", T, codes=("KILL_FLATTEN",)),
        stored_decision("b2", T),
        stored_decision("kill/R2/T", T, codes=("KILL_REDUCE",)),
        stored_decision("kill/R3/T", T, codes=("KILL_REDUCE",)), stored_review("kill/R3/T", "APPROVED", "AR3",
                                                                               legs=("exit",)), intent_of("AR3"),
        stored_decision("kill/R1/T", T, codes=("KILL_REDUCE",)), stored_review("kill/R1/T", "APPROVED", "AR",
                                                                               legs=("exit",)),
    ]
    found = recorded_close(records, T)
    assert found is not None
    assert [(a.decision_id, a.policy) for a in found.unsent] == [("b1", None), ("kill/F1/T/SID", FLATTEN),
                                                                 ("kill/R1/T", REDUCE)]
    assert [(a.decision_id, a.policy) for a in found.intended] == [("kill/R3/T", REDUCE)]
    assert found.unreviewed == ("kill/F2/T/SID", "b2", "kill/R2/T")
    assert found.sales == {"kill/F1/T/SID", "kill/F2/T/SID", "kill/R2/T", "kill/R3/T", "kill/R1/T"}
    assert found.alert_text() == (
        f"Velocity restarted inside the close of {T}, after 7 recorded decisions: none was decided, reviewed or sent "
        "again, and the Orchestrator was not asked again. 1 REDUCE sale approved but never sent, which Velocity will "
        "not sell again by itself (risk counts a REDUCE as sold once reviewed): sell the excess by hand, or wait for "
        f"the daily reconciliation (S14): {SID} (kill/R1/T). 1 FLATTEN sale approved but never sent: the FLATTEN "
        "sells again at the next close while it stands: kill/F1/T/SID. 1 Orchestrator order approved but never sent, "
        "and not sent later: the next close decides again: b1. 2 kill-switch sales never reviewed by risk, so never "
        "sent: proposed again at the next close while their halts stand: kill/F2/T/SID, kill/R2/T. 1 Orchestrator "
        "order never reviewed by risk, so never sent: the next close decides again: b2. 1 approved order with intents: "
        "reconciliation settles them.")
    odd = recorded_close([{**stored_decision("odd", T), "reasons": [{"code": ["KILL_REDUCE"]}, "KILL_REDUCE", None]}],
                         T)  # a malformed reason is no kill code, and never stops the resume
    assert odd is not None and odd.unreviewed == ("odd",) and odd.sales == frozenset()


def test_an_unsent_reduce_sale_is_never_sold_again_and_the_alert_says_so(monkeypatch: pytest.MonkeyPatch,
                                                                        tmp_path: Path) -> None:
    """Juno's S13-P14 review, P2-2 (her probe 2): the operator's REDUCE of 3 SID is in force. At T's close the first
    process records the sale, risk approves it, and the process dies before sending. The restart resumes T and runs
    T+1 and T+2: nothing is submitted at any of them, since ``Risk._sold`` counts the REDUCE as sold once its review
    is recorded. So the urgent alert must not say the sale waits for the next close: it says Velocity will not sell
    it again by itself and names the security to sell by hand."""
    t2 = S[4]
    path = tmp_path / "paper.jsonl"
    ledger = AppendLog.open(path, mode="PAPER")
    real, r, _, wall = holding(monkeypatch, tmp_path, ledger)
    opening(r.halts, S[1], "300000", PAPER_LIMITS)
    halt = r.halts.kill(Policy.REDUCE, words="the operator: sell 3 SID", at=close(S[1]), security_id=SID, quantity=3)
    with pytest.raises(Crash):
        run(closes(wall, (T,)), real, MarketView(bars_at_close(), real), Seen(), Desk(dies=True), r, ledger=ledger,
            **CODE)
    sale = f"kill/{halt.halt_id}/{T}"
    assert [(x["decision_id"], x["verdict"]) for x in ledger.records("risk_review")] == [(sale, "APPROVED")]
    ledger.close()

    ledger = AppendLog.open(path, mode="PAPER")
    real, r, _, wall = holding(monkeypatch, tmp_path, ledger)
    desk = Desk()
    run(closes(wall, (T, T1, t2)), real, MarketView(bars_at_close(), real), Seen(), desk, r, ledger=ledger, **CODE)
    assert desk.submitted == {T: [], T1: [], t2: []}  # the REDUCE is never sold again
    assert not any(str(x["decision_id"]).startswith("kill/") for x in ledger.records("decision")
                   if x["as_of"] != T.isoformat())
    (alert,) = [a for a in Alerts("PAPER", tmp_path / "alerts.jsonl").all() if a.alert_id == f"resume:{T}"]
    assert alert.urgent and alert.text == (
        f"Velocity restarted inside the close of {T}, after 2 recorded decisions: none was decided, reviewed or sent "
        "again, and the Orchestrator was not asked again. 1 REDUCE sale approved but never sent, which Velocity will "
        "not sell again by itself (risk counts a REDUCE as sold once reviewed): sell the excess by hand, or wait for "
        f"the daily reconciliation (S14): {SID} ({sale}).")
    assert "waiting for the next close" not in alert.text and "sells again" not in alert.text


# --------------------------------------------------------------------------- P3-5: the executor's cancel contract


def test_a_cancel_is_never_sent_again_while_it_is_pending() -> None:
    """Juno's S13-P03 review, P3-5: the first cancel leaves and IBKR has not answered (``Unknown``; ib_async marks the
    trade ``PendingCancel``). A second cancel sends nothing (``Refused(CANCEL_PENDING)``). After an error code ib_async
    marks the trade ``Cancelled`` while IBKR may still work it, so the cancel goes out again (ARCHITECTURE §4.2); so
    does one when the session cannot be read (a cancel only lowers risk)."""
    ib = FakeIB()
    w = writer(ib)
    placed = w.place(intent())
    assert isinstance(placed, t.Acknowledged)
    ib.answer = "silent"
    assert isinstance(w.cancel(placed.broker_ref), t.Unknown)
    assert ib.book[(21, 101)].orderStatus.status == "PendingCancel"
    again = w.cancel(placed.broker_ref)
    assert isinstance(again, t.Refused) and again.code == t.CANCEL_PENDING
    assert ib.sent == [("place", 101), ("cancel", 101)]
    ib.answer = "reject"
    ib.book[(21, 101)].orderStatus.status = "Submitted"  # a fresh read: IBKR still works it, the cancel was lost
    assert isinstance(w.cancel(placed.broker_ref), t.Unknown)  # the error code: ib_async marks it Cancelled
    assert isinstance(w.cancel(placed.broker_ref), t.Unknown)  # not pending: sent again
    assert ib.sent == [("place", 101), ("cancel", 101), ("cancel", 101), ("cancel", 101)]
    ib.trades = lambda: (_ for _ in ()).throw(RuntimeError("unreadable"))  # type: ignore[method-assign]
    w.cancel(placed.broker_ref)  # whether a cancel is pending cannot be read: it goes out, since it lowers risk
    assert ib.sent[-1] == ("cancel", 101) and len(ib.sent) == 5


def test_a_cancel_counts_as_made_only_when_a_request_left() -> None:
    """``cancel_sent``, known answers: Acknowledged, Rejected and Unknown left; Refused sent nothing."""
    at = dt.datetime(2026, 10, 12, 15, 0, tzinfo=UTC)
    ref = t.BrokerRef("velpaper-I001", 101, 21)
    left = [t.Acknowledged(ref, at), t.Rejected("FILLED", "the order filled before the cancel", at),
            t.Unknown("no clear answer", at)]
    stayed = [t.Refused(code, at) for code in (t.CANCEL_PENDING, t.NOT_CONNECTED, t.CLIENT_ID_MISMATCH)]
    assert [cancel_sent(r) for r in left + stayed] == [True] * len(left) + [False] * len(stayed)


class WriterDesk(RestingDesk):
    """A PAPER desk whose cancels go through ``IbkrWriter`` over the fake client, by Velocity's text id (the intent id,
    IBKR's ``orderRef``): the S13 executor's contract (``cancel_sent``). The order stays listed until IBKR ends it."""

    def __init__(self, ib: FakeIB, resting: tuple[WorkingOrder, ...]) -> None:
        super().__init__("PAPER", resting)
        self.writer, self.refs = writer(ib), {}  # type: ignore[var-annotated]

    def send(self, order: t.OrderIntent) -> None:
        placed = self.writer.place(order)
        assert isinstance(placed, t.Acknowledged)
        self.refs[order.intent_id] = placed.broker_ref

    def cancel(self, order_id: str) -> bool:
        self.cancelled.append(order_id)
        ref = self.refs.get(order_id)
        return ref is not None and cancel_sent(self.writer.cancel(ref))


def test_the_loop_writes_one_line_per_cancel_request_sent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """P3-5's reason: the kill switch's cancels run twice at a close (before and after the figure). The first cancel
    of the resting entry leaves and IBKR has not answered; the second finds it pending and sends nothing. So one
    request left and one ``halt_cancel`` line is written, not one per call."""
    ib = FakeIB()
    order = entry()
    resting = WorkingOrder(order.intent_id, "D1", order.security_id, "entry", Side.BUY, Kind.LIMIT, order.quantity,
                           order.limit, None, None, TimeInForce.DAY)
    desk = WriterDesk(ib, (resting,))
    desk.send(order)
    ib.answer = "silent"
    halt = file_book(tmp_path, "PAPER").trip(Trigger.RECONCILIATION_MISMATCH, text="held 1, expected 2", at=close(T))
    cancel = HaltCancel(order.intent_id, "D1", order.security_id, "entry", T, (halt,))
    ledger = AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER")
    monkeypatch.setattr(clock_module, "utc_now", lambda: close(T) + dt.timedelta(hours=1))
    real = RealClock(CAL)
    journal = run([Event(close(T) + dt.timedelta(minutes=5), Phase.CLOSE, T)], real,
                  MarketView(bars_at_close(), real), Script({}), desk, Kill("PAPER", ledger, (cancel,)),
                  alerts=MemoryOutbox("PAPER"), ledger=ledger, **CODE)
    assert desk.cancelled == [order.intent_id, order.intent_id]  # asked twice at the close
    assert [c for c in ib.sent if c[0] == "cancel"] == [("cancel", order.order_id)]  # sent once
    assert [x["order_id"] for x in ledger.records(CANCEL_KIND)] == [order.intent_id]
    assert [j["order_id"] for j in journal if j["kind"] == CANCEL_KIND] == [order.intent_id]


# --------------------------------------------------------------------------- R2-P3-2: a bare cancel that raises


def test_a_bare_cancel_that_raises_never_costs_the_valid_cancels_their_lines(monkeypatch: pytest.MonkeyPatch,
                                                                            tmp_path: Path) -> None:
    """Juno's S13-P03 review round 2, R2-P3-2: risk names a HaltCancel and a bare text id, and cancelling the bare id
    raises (an executor that breaks its contract). The HaltCancel's cancel went out, so its line is written; then the
    run stops with ``SeamError`` naming the failure, raised from it."""
    halt = file_book(tmp_path, "PAPER").trip(Trigger.RECONCILIATION_MISMATCH, text="held 1, expected 2", at=close(T))
    entries = tuple(WorkingOrder(f"E-{n}", f"d{n}", BBB, "entry", Side.BUY, Kind.LIMIT, 1, None, None, None,
                                 TimeInForce.GTC) for n in (1, 2))

    class Breaks(RestingDesk):
        def cancel(self, order_id: str) -> bool:
            if order_id == "E-2":
                raise ConnectionError("the client broke")
            return super().cancel(order_id)

    ledger = AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER")
    desk = Breaks("PAPER", entries)
    kill = Kill("PAPER", ledger, ("E-2", HaltCancel("E-1", "d1", BBB, "entry", T, (halt,))))
    monkeypatch.setattr(clock_module, "utc_now", lambda: close(T) + dt.timedelta(hours=1))
    real = RealClock(CAL)
    with pytest.raises(SeamError, match="raised ConnectionError") as stopped:
        run([Event(close(T) + dt.timedelta(minutes=5), Phase.CLOSE, T)], real, MarketView(bars_at_close(), real),
            Script({}), desk, kill, alerts=MemoryOutbox("PAPER"), ledger=ledger, **CODE)
    assert isinstance(stopped.value.__cause__, ConnectionError)
    assert desk.cancelled == ["E-1"] and [x["order_id"] for x in ledger.records(CANCEL_KIND)] == ["E-1"]
    assert list(ledger.records("decision")) == [] and kill.reviews == 0


# --------------------------------------------------------------------------- Juno's S13-P14 round 1, P2-1


def test_a_halt_cancel_that_raises_never_holds_back_the_other_cancels_or_their_lines(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Juno's S13-P14 review, P2-1 (her probe 4): risk names E-1, E-2 and E-3 under a halt, each a HaltCancel.
    Cancelling E-1 raises (S13-P08's map of a text id to its BrokerRef can), and so does E-3's. E-2 is still cancelled
    and its line written; E-1 and E-3 get no line (whether a request left is unknown). Then the run stops with a
    ``SeamError`` naming both, raised from the first failure, before anything is decided or reviewed."""
    halt = file_book(tmp_path, "PAPER").trip(Trigger.RECONCILIATION_MISMATCH, text="held 1, expected 2", at=close(T))
    entries = tuple(WorkingOrder(f"E-{n}", f"d{n}", BBB, "entry", Side.BUY, Kind.LIMIT, 1, None, None, None,
                                 TimeInForce.GTC) for n in (1, 2, 3))
    first = ConnectionError("the client broke")

    class Breaks(RestingDesk):
        def cancel(self, order_id: str) -> bool:
            if order_id == "E-1":
                raise first
            if order_id == "E-3":
                raise TimeoutError("no answer")
            return super().cancel(order_id)

    ledger = AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER")
    desk = Breaks("PAPER", entries)
    kill = Kill("PAPER", ledger, tuple(HaltCancel(f"E-{n}", f"d{n}", BBB, "entry", T, (halt,)) for n in (1, 2, 3)))
    rules = Seen()
    monkeypatch.setattr(clock_module, "utc_now", lambda: close(T) + dt.timedelta(hours=1))
    real = RealClock(CAL)
    with pytest.raises(SeamError, match="cancelling E-1, E-3 raised ConnectionError") as stopped:
        run([Event(close(T) + dt.timedelta(minutes=5), Phase.CLOSE, T)], real, MarketView(bars_at_close(), real),
            rules, desk, kill, alerts=MemoryOutbox("PAPER"), ledger=ledger, **CODE)
    assert stopped.value.__cause__ is first
    assert "HaltCancel" not in str(stopped.value)  # every cancel named was a HaltCancel
    assert desk.cancelled == ["E-2"] and [o.order_id for o in desk.resting] == ["E-1", "E-3"]
    assert [x["order_id"] for x in ledger.records(CANCEL_KIND)] == ["E-2"]
    assert rules.asked == [] and kill.reviews == 0 and list(ledger.records("decision")) == []
