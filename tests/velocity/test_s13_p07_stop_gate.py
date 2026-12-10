"""S13-P07, the gating item: the ledger's stop gate (Juno's S11-P07 review round 4, R4-1 and R4-4; ADR-018 rules 1, 3
and 4; ARCHITECTURE §2.2, §5.3 ``MISSING_AT_BROKER``; DATA_CONTRACTS §3 "A re-place beside a stop in doubt", §4
``open_orders_read``).

A crash around ``place()`` leaves the stop ``UNKNOWN``; IBKR's cancel that never confirms leaves it ``CANCEL_PENDING``;
a late status after a final one leaves it ``ERROR``. Until now the ledger refused every re-place then, so the position
had no stop for as long as it took (days for ``UNKNOWN``, never ending for ``CANCEL_PENDING``). Now a re-place beside a
stop in doubt goes on a fresh ``open_orders_read`` that lifts the one-seller guard, and on nothing else; each refusal
below is one condition of that guard. Ledger only: no broker, no network."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from velocity.ledger import AppendLog, LedgerRefused

UTC = dt.timezone.utc
CON = 371886040
RECONNECT = dt.datetime(2026, 10, 13, 12, 0, tzinfo=UTC)  # the Gateway's last reconnect
SENT = dt.datetime(2026, 10, 13, 13, 0, tzinfo=UTC)  # SUBMISSION_PENDING, just before place()
DOUBT = SENT + dt.timedelta(seconds=10)  # the stop's last event: UNKNOWN, CANCEL_PENDING or ERROR
READ = SENT + dt.timedelta(minutes=3)  # the read's first request: past the 120 s settle period from DOUBT
NOW = READ + dt.timedelta(seconds=5)
DECISION = {"decision_id": "d1", "as_of": dt.date(2026, 10, 12), "security_id": "NYSE:LHX", "con_id": CON,
            "action": "BUY", "reasons": [{"code": "ENTRY", "text": "a fresh SI2601 buy run"}],
            "inputs": {"run_id": None}, "mode": "PAPER", "engine_version": "0.1", "config_hash": "c" * 64,
            "research_engine_key": None, "feature_versions": {"trend": "trend.v1"}, "feature_snapshot_ref": "f" * 64,
            "strategy_version": "control", "regime": None, "portfolio_state_ref": "p", "risk_state_ref": "r",
            "model_id": None, "model_version": None, "prediction": None, "calibration": None,
            # the decision's own entry: the ledger reads the whole decision on append (S14-P02, Juno's P3-1)
            "legs": [{"leg": "entry", "side": "BUY", "kind": "LMT", "quantity": 10, "limit": Decimal("100"),
                      "stop": None, "trail": None, "tif": "DAY"}]}
EXIT_LEGS = [{"leg": "exit", "side": "SELL", "kind": "MOO", "quantity": 10, "limit": None, "stop": None, "trail": None,
              "tif": "DAY"}]
LEGS = [{"leg": "entry", "side": "BUY", "kind": "LMT", "proposed": 10, "approved": 10},
        {"leg": "protective", "side": "SELL", "kind": "STP", "proposed": 10, "approved": 10}]
STOP_ONLY = [LEGS[1]]
ENTRY = {"intent_id": "VEL-1", "approval_id": "a1", "decision_id": "d1", "leg": "entry", "purpose": "ENTRY",
         "security_id": "NYSE:LHX", "con_id": CON, "side": "BUY", "type": "LMT", "quantity": 10,
         "limit": Decimal("250.10"), "mode": "PAPER", "order_id": 100, "client_id": 21}
STOP = {**ENTRY, "intent_id": "VEL-2", "leg": "protective", "purpose": "PROTECTIVE", "side": "SELL", "type": "STP",
        "limit": None, "stop": Decimal("240.00"), "tif": None, "order_id": 101}
REPLACE = {**STOP, "intent_id": "VEL-3", "approval_id": "a2", "replaces": "VEL-2", "read_id": "R1", "order_id": 103}
# how each state in doubt is reached (ARCHITECTURE §5.1): a crash or timeout around place(), a cancel never
# confirmed, and a status for an order already final
PATHS = {"UNKNOWN": ("SUBMISSION_PENDING", "UNKNOWN"),
         "CANCEL_PENDING": ("SUBMISSION_PENDING", "ACKNOWLEDGED", "CANCEL_PENDING"),
         "ERROR": ("SUBMISSION_PENDING", "ACKNOWLEDGED", "CANCELLED", "ERROR")}


def review(approval_id: str, **change: Any) -> dict[str, Any]:
    return {"decision_id": "d1", "approval_id": approval_id, "security_id": "NYSE:LHX", "stage": "REVIEW",
            "verdict": "APPROVED", "mode": "PAPER", "risk_hash": "r" * 64, "valid_for_session": dt.date(2026, 10, 12),
            "legs": LEGS, "reasons": [{"code": "WITHIN_LIMITS", "text": "every risk check passed"}], **change}


def confirm(log: AppendLog, approval_id: str = "a2") -> None:
    """risk.confirm's protective-only CONFIRM for the re-place (ARCHITECTURE §3.1 check 2)."""
    log.append("risk_review", review(approval_id, stage="CONFIRM", legs=STOP_ONLY), now=NOW)


def event(log: AppendLog, intent_id: str, state: str, at: dt.datetime = DOUBT) -> None:
    log.append("order_event", {"intent_id": intent_id, "state": state, "known_at": at}, now=at)


def order(ref: str, *, side: str = "SELL", remaining: int = 10, intent_id: str | None = None, order_id: int = 7,
          client_id: int = 0) -> dict[str, Any]:
    return {"order_ref": ref, "order_id": order_id, "client_id": client_id, "perm_id": None, "side": side,
            "order_type": "STP", "quantity": remaining, "filled": 0, "remaining": remaining, "status": "Submitted",
            "intent_id": intent_id}


def read(read_id: str = "R1", **change: Any) -> dict[str, Any]:
    """A read that lifts the guard: link CONNECTED at every request and return, settled, no Velocity sell open or
    pending, 10 held and protected. ``change`` replaces a top-level field; nested ones are given whole."""
    base: dict[str, Any] = {
        "schema": "velocity.open_orders_read.v1", "read_id": read_id, "mode": "PAPER", "security_id": "NYSE:LHX",
        "con_id": CON, "orders_as_of": READ, "positions_as_of": READ + dt.timedelta(seconds=1),
        "completed_as_of": READ + dt.timedelta(seconds=2), "executions_as_of": READ + dt.timedelta(seconds=2),
        "link": {"states": ["CONNECTED"] * 8, "last_reconnect_at": RECONNECT},
        "settle": {"seconds": 120, "start": DOUBT, "passed": True},
        "orders": [], "completed": [], "pending": [], "ended": [], "executions": [], "unmatched_sell_open": 0,
        "position": {"held": 10},
        "agreement": {"baseline": "REC-1", "buys": [], "sells": [], "residual": 0, "result": "AGREES",
                      "held_used": 10, "is_baseline": True, "unseen_since": None},
        "sizing": {"expected": 10, "protected": 10}, "created_at": READ + dt.timedelta(seconds=3)}
    return {**base, **change}


def in_doubt(path: Path, state: str) -> AppendLog:
    """The BUY, its entry and its stop; the stop then in doubt by ``state``'s path."""
    log = AppendLog.open(path)
    log.append("decision", DECISION, now=SENT)
    log.append("risk_review", review("a1"), now=SENT)
    log.append("order_intent", ENTRY, now=SENT)
    log.append("order_intent", STOP, now=SENT)
    *before, last = PATHS[state]
    for s in before:
        event(log, "VEL-2", s, SENT)
    event(log, "VEL-2", last)
    return log


CANCELLED_AT_IBKR = order("VEL-2", intent_id="VEL-2", order_id=101, client_id=21) | {"remaining": 0,
                                                                                     "status": "Cancelled"}
ENDED = {"intent_id": "VEL-2", "perm_id": None, "filled": 0}


@pytest.mark.parametrize("state, shown", [
    ("UNKNOWN", {}),  # never acknowledged: not pending, so the read need not name it (Park 10)
    ("CANCEL_PENDING", {"completed": [CANCELLED_AT_IBKR]}),  # IBKR's completed orders show the cancel done
    ("CANCEL_PENDING", {"ended": [ENDED]}),  # or the read counts it ended (round 2, R2-4; round 3, R3-1)
    ("ERROR", {"completed": [CANCELLED_AT_IBKR]}),
])
def test_a_stop_in_doubt_is_re_placed_on_a_fresh_read_that_lifts_the_guard(tmp_path: Path, state: str,
                                                                           shown: dict) -> None:
    """R4-1: without a read the re-place is refused as before; with a read that lifts the guard, recorded before the
    CONFIRM that sizes from it, it goes, once: the stop is replaced and the read backs no second send, after a
    reopen too."""
    path = tmp_path / "ledger.jsonl"
    with in_doubt(path, state) as log:
        log.append("open_orders_read", read(**shown), now=NOW)
        confirm(log)
        with pytest.raises(LedgerRefused, match=f"stop VEL-2 is {state}, not in a final state .* this one names no read"):
            log.append("order_intent", {**REPLACE, "read_id": None}, now=NOW)
        log.append("order_intent", REPLACE, now=NOW)
    with AppendLog.open(path) as log:
        confirm(log, "a3")
        with pytest.raises(LedgerRefused, match="stop VEL-2 was already replaced"):
            log.append("order_intent", {**REPLACE, "intent_id": "VEL-4", "approval_id": "a3", "read_id": None},
                       now=NOW)
        with pytest.raises(LedgerRefused, match="read R1 already backs VEL-3: one read backs one send"):
            log.append("order_intent", {**REPLACE, "intent_id": "VEL-4", "approval_id": "a3", "replaces": "VEL-3"},
                       now=NOW)
        assert [r["intent_id"] for r in log.records("order_intent")] == ["VEL-1", "VEL-2", "VEL-3"]


LATE = READ - dt.timedelta(seconds=30)  # inside the settle period


@pytest.mark.parametrize("change, words", [
    # the link: CONNECTED at every request and return; a fresh read taken in AWAITING_READ backs no send
    ({"link": {"states": ["AWAITING_READ"] + ["CONNECTED"] * 7, "last_reconnect_at": RECONNECT}},
     "not taken with the link CONNECTED"),
    ({"link": {"states": ["CONNECTED"] * 7 + ["LINK_LOST"], "last_reconnect_at": RECONNECT}},
     "not taken with the link CONNECTED"),
    ({"link": {"states": ["CONNECTED"] * 8, "last_reconnect_at": None}}, "names no last reconnect"),
    # the settle period: passed at the read time, from a start no earlier than the reconnect and the stop's last event
    ({"settle": {"seconds": 120, "start": DOUBT, "passed": False}}, "before its settle period"),
    ({"settle": {"seconds": 240, "start": DOUBT, "passed": True}}, "before its settle period of 240 s"),  # recomputed
    ({"settle": {"seconds": 120, "start": SENT, "passed": True}}, "settle period starts at .* before .* newest event"),
    ({"settle": {"seconds": 120, "start": RECONNECT - dt.timedelta(hours=1), "passed": True}},
     "settle period starts at"),
    ({"settle": {"seconds": 120, "start": None, "passed": True}}, "names no last reconnect or no settle start"),
    ({"link": {"states": ["CONNECTED"] * 8, "last_reconnect_at": LATE},
      "settle": {"seconds": 120, "start": LATE, "passed": True}}, "before its settle period"),
    # a sell order Velocity can match, open or pending: it may be the stop in doubt
    ({"orders": [order("VEL-2", intent_id="VEL-2")]}, "shows a sell order Velocity can match.*\\(VEL-2\\)"),
    ({"orders": [order("VEL-2")]}, "shows a sell order Velocity can match"),  # by orderRef, the executor missed it
    ({"orders": [order("", order_id=101, client_id=21)]}, "shows a sell order Velocity can match"),  # by its keys
    ({"pending": [order("VEL-2", intent_id="VEL-2") | {"read_id": "R0"}]}, "shows a sell order Velocity can match"),
    ({"orders": [order("VEL-2", side="SSHORT")]}, "shows a sell order Velocity can match"),  # any side but BUY
    # an order counted ended only with every change in held explained
    ({"ended": [{"intent_id": "VEL-2", "perm_id": None, "filled": 0}],
      "agreement": {"residual": 1, "result": "UNEXPLAINED", "held_used": 10}}, "counts VEL-2 as ended"),
    # the quantity: Invariant S (a) from the read, 0 when flat (R4-3)
    ({"sizing": {"expected": 10, "protected": 6}}, "for 10 shares and read R1 allows at most 6"),
    ({"position": {"held": 0}, "agreement": {"residual": 0, "result": "AGREES", "held_used": 0}},
     "allows at most 0"),
    ({"agreement": {"residual": 3, "result": "UNSEEN_SELLS", "held_used": 7}}, "allows at most 7"),
    ({"unmatched_sell_open": 4}, "allows at most 6"),  # a hand-placed sell for 4: subtracted, never sold twice
    ({"orders": [order("", remaining=3)]}, "allows at most 7"),  # listed and unmatched, though the total says 0
    ({"position": {"held": 8}}, "allows at most 8"),  # held_used never above held
])
def test_a_read_that_does_not_lift_the_guard_refuses_the_re_place(tmp_path: Path, change: dict, words: str) -> None:
    """Each condition of the guard (DATA_CONTRACTS §3; ARCHITECTURE §2.2): one broken, the re-place is refused."""
    with in_doubt(tmp_path / "ledger.jsonl", "UNKNOWN") as log:
        log.append("open_orders_read", read(**change), now=NOW)
        confirm(log)
        with pytest.raises(LedgerRefused, match=words):
            log.append("order_intent", REPLACE, now=NOW)
        assert [r["intent_id"] for r in log.records("order_intent")] == ["VEL-1", "VEL-2"]


def test_a_smaller_re_place_within_what_the_read_protects_goes(tmp_path: Path) -> None:
    """R11's "subtract" (ADR-018 rule 3): a hand-placed sell for 4 leaves 6 to protect, and a stop for 6 goes."""
    with in_doubt(tmp_path / "ledger.jsonl", "UNKNOWN") as log:
        log.append("open_orders_read", read(orders=[order("", remaining=4)], unmatched_sell_open=4), now=NOW)
        confirm(log)
        with pytest.raises(LedgerRefused, match="for 7 shares and read R1 allows at most 6"):  # one share over
            log.append("order_intent", {**REPLACE, "quantity": 7}, now=NOW)
        log.append("order_intent", {**REPLACE, "quantity": 6}, now=NOW)


@pytest.mark.parametrize("state", ["CANCEL_PENDING", "ERROR"])
def test_a_stop_ibkr_acknowledged_is_pending_unless_the_read_shows_it_completed_or_ended(tmp_path: Path,
                                                                                         state: str) -> None:
    """Park 10's pending, checked by the ledger itself (Juno's S13-P02 review P1-4): the stop was acknowledged, so a
    read that neither shows it open, nor completed, nor ended leaves it pending, and it may still work at IBKR. The
    ledger does not trust the read's own pending list for this."""
    with in_doubt(tmp_path / "ledger.jsonl", state) as log:
        log.append("open_orders_read", read(), now=NOW)
        confirm(log)
        with pytest.raises(LedgerRefused, match="read R1 does not show what became of VEL-2, which IBKR acknowledged"):
            log.append("order_intent", REPLACE, now=NOW)


@pytest.mark.parametrize("what", ["event", "intent", "fill", "approval", "con_id", "security", "no con_id",
                                  "unknown read"])
def test_the_ledger_ties_the_read_to_the_re_place(tmp_path: Path, what: str) -> None:
    """What only the ledger knows: no Velocity sell intent or event in the con_id after the read (P2-4); the CONFIRM
    after the read; the read of the intent's security and con_id; the intent names its con_id and a recorded read."""
    words = {"event": "read R1 is older than order_event .* of VEL-2", "intent": "read R1 is older than order_intent",
             "fill": "read R1 is older than fill .* of VEL-2",
             "approval": "approval a2 was recorded before read R1", "con_id": "read R1 is of PAPER NYSE:LHX \\(con_id 9",
             "security": "read R1 is of PAPER NASDAQ:LHX", "no con_id": "this one names no con_id",
             "unknown read": "read_id R9 names no recorded open_orders_read"}[what]
    with in_doubt(tmp_path / "ledger.jsonl", "UNKNOWN") as log:
        if what == "approval":
            confirm(log)
        log.append("decision", {**DECISION, "decision_id": "d2", "action": "EXIT", "legs": EXIT_LEGS}, now=NOW)
        exits = [{"leg": "exit", "side": "SELL", "kind": "MOO", "approved": 10}]
        log.append("risk_review", review("x1", decision_id="d2", legs=exits), now=NOW)
        sale = {**ENTRY, "intent_id": "VEL-X", "approval_id": "x1", "decision_id": "d2", "leg": "exit",
                "purpose": "EXIT", "side": "SELL", "type": "MOO", "limit": None, "con_id": None, "order_id": 109}
        change = {"con_id": {"con_id": 9}, "security": {"security_id": "NASDAQ:LHX"}}.get(what, {})
        log.append("open_orders_read", read(**change), now=NOW)
        if what == "event":
            event(log, "VEL-2", "UNKNOWN", READ)  # a second Unknown answer about the stop, after the read
        if what == "intent":
            log.append("order_intent", sale, now=NOW)  # a sell in the security (no con_id named), after the read
        if what == "fill":  # the stop in doubt was working after all: it sold 4 after the read
            log.append("fill", {"intent_id": "VEL-2", "exec_id": "e1", "quantity": 4, "price": Decimal("240"),
                                "commission": Decimal("1"), "executed_at": READ, "known_at": NOW}, now=NOW)
        if what != "approval":
            confirm(log)
        intent = {**REPLACE, "con_id": None} if what == "no con_id" else \
            {**REPLACE, "read_id": "R9"} if what == "unknown read" else REPLACE
        with pytest.raises(LedgerRefused, match=words):
            log.append("order_intent", intent, now=NOW)


@pytest.mark.parametrize("states", [(), ("SUBMISSION_PENDING",), ("SUBMITTED",), ("SUBMISSION_PENDING", "ACKNOWLEDGED"),
                                    ("ACKNOWLEDGED", "PARTIALLY_FILLED")])
def test_a_stop_not_in_doubt_and_not_final_is_never_re_placed_even_on_a_read(tmp_path: Path, states: tuple) -> None:
    """Only UNKNOWN, CANCEL_PENDING and ERROR take the read: a stop not sent, in flight or working is amended or waited
    for, never re-placed beside itself (ADR-018 rules 3 and 4)."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=SENT)
        log.append("risk_review", review("a1"), now=SENT)
        log.append("order_intent", ENTRY, now=SENT)
        log.append("order_intent", STOP, now=SENT)
        for s in states:
            event(log, "VEL-2", s, SENT)
        log.append("open_orders_read", read(settle={"seconds": 120, "start": SENT, "passed": True}), now=NOW)
        confirm(log)
        with pytest.raises(LedgerRefused, match="not in a final state .* a working stop is amended, never re-placed"):
            log.append("order_intent", REPLACE, now=NOW)


@pytest.mark.parametrize("change, words", [
    ({"schema": "velocity.open_orders_read.v0"}, "has the schema velocity.open_orders_read.v1"),
    ({"positions_as_of": READ}, "the reads come in order"),
    ({"completed_as_of": READ + dt.timedelta(seconds=3)}, "the reads come in order"),  # after the executions
    ({"orders_as_of": "2026-10-13T13:03:00+00:00"}, "are UTC datetimes"),
    ({"link": {"states": [], "last_reconnect_at": RECONNECT}}, "link names the state at each request"),
    ({"settle": {"seconds": 0, "start": DOUBT, "passed": True}}, "settle names its seconds \\(at least 1\\)"),
    ({"settle": {"seconds": 120, "start": DOUBT, "passed": "yes"}}, "settle names its seconds"),
    ({"orders": [order("x") | {"remaining": Decimal("10")}]}, "remaining is whole shares"),
    ({"orders": [{k: v for k, v in order("x").items() if k != "intent_id"}]}, "names order_ref, order_id"),
    ({"pending": [{"order_ref": "", "order_id": None, "client_id": None, "perm_id": None, "remaining": -1,
                   "intent_id": None}]}, "remaining is whole shares"),
    ({"ended": [{"intent_id": "", "filled": 0}]}, "ended lists each Velocity order"),
    ({"unmatched_sell_open": -1}, "unmatched_sell_open is whole shares"),
    ({"position": {"held": Decimal("10")}}, "position names held"),
    ({"agreement": {"residual": 0, "result": "FINE", "held_used": 10}}, "agreement names its result"),
    ({"sizing": {"expected": 10}}, "sizing names expected and protected"),
    ({"con_id": True}, "its con_id as a whole number"),
])
def test_a_read_that_does_not_hold_together_is_never_written(tmp_path: Path, change: dict, words: str) -> None:
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        with pytest.raises(LedgerRefused, match=words):
            log.append("open_orders_read", read(**change), now=NOW)
        log.append("open_orders_read", read(), now=NOW)
        with pytest.raises(LedgerRefused, match="read_id R1 is already recorded"):
            log.append("open_orders_read", read(), now=NOW)
        with pytest.raises(LedgerRefused, match="is missing sizing"):
            log.append("open_orders_read", {k: v for k, v in read("R2").items() if k != "sizing"}, now=NOW)
        assert [r["read_id"] for r in log.records("open_orders_read")] == ["R1"]


# --------------------------------------------------------------------------- R4-4: the approval is the newest check


def test_an_approval_older_than_the_stops_terminal_event_or_latest_amend_backs_nothing(tmp_path: Path) -> None:
    """R4-4 (Juno's probe C6 and her note on test_ledger's re-place): risk's check behind an approval recorded before
    the event that ended the stop, or before the stop's latest amend, saw neither a corporate action's adjusted price
    nor its adjusted share count (ADR-018 rules 3 and 4). So an amend's approval is later than the stop's latest
    event and amend, and a re-place's later than the named stop's terminal event, before and after a reopen."""
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=SENT)
        log.append("risk_review", review("a1"), now=SENT)
        log.append("order_intent", ENTRY, now=SENT)
        log.append("order_intent", STOP, now=SENT)
        event(log, "VEL-2", "ACKNOWLEDGED", SENT)
        confirm(log, "a2")
        confirm(log, "a3")
        amend = {**STOP, "approval_id": "a2", "amends": "VEL-2", "stop": Decimal("242.00")}
        log.append("order_intent", {**amend, "intent_id": "VEL-3"}, now=NOW)  # the first ratchet under a2
        with pytest.raises(LedgerRefused, match="approval a3 was recorded before seq .* the latest event or amend of "
                                                "the stop VEL-2 it amends"):
            log.append("order_intent", {**amend, "intent_id": "VEL-4", "approval_id": "a3"}, now=NOW)
        confirm(log, "a4")
        log.append("fill", {"intent_id": "VEL-2", "exec_id": "e1", "quantity": 4, "price": Decimal("240"),
                            "commission": Decimal("1"), "executed_at": NOW, "known_at": NOW}, now=NOW)
        with pytest.raises(LedgerRefused, match="approval a4 was recorded before seq"):  # a partial fill since
            log.append("order_intent", {**amend, "intent_id": "VEL-4", "approval_id": "a4", "quantity": 6}, now=NOW)
        confirm(log, "a5")
        log.append("order_intent", {**amend, "intent_id": "VEL-4", "approval_id": "a5", "quantity": 6}, now=NOW)
        confirm(log, "a6")
        event(log, "VEL-2", "CANCELLED", NOW)  # IBKR cancels the stop on a corporate action
    with AppendLog.open(path) as log:
        replace = {**STOP, "intent_id": "VEL-5", "approval_id": "a6", "replaces": "VEL-2", "quantity": 6}
        with pytest.raises(LedgerRefused, match="approval a6 was recorded before seq .* the stop VEL-2 it replaces"):
            log.append("order_intent", replace, now=NOW)
        confirm(log, "a7")
        log.append("order_intent", {**replace, "approval_id": "a7"}, now=NOW)


# --------------------------------------------------------------------------- Kai's self-review (code-review, high)


def test_a_ratcheted_stop_in_doubt_is_re_placed_its_amend_is_no_order_of_its_own(tmp_path: Path) -> None:
    """An amend is no order of its own (IBKR's orderRef stays the stop's, ARCHITECTURE §4.2), so its acknowledged
    ratchet never counts as a second, pending order the read must show: a ratcheted stop whose cancel never confirms
    is re-placed like any other."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=SENT)
        log.append("risk_review", review("a1"), now=SENT)
        log.append("order_intent", ENTRY, now=SENT)
        log.append("order_intent", STOP, now=SENT)
        event(log, "VEL-2", "SUBMISSION_PENDING", SENT)
        event(log, "VEL-2", "ACKNOWLEDGED", SENT)
        confirm(log, "a2")
        log.append("order_intent", {**STOP, "intent_id": "VEL-A", "approval_id": "a2", "amends": "VEL-2",
                                    "stop": Decimal("242.00"), "from_stop": Decimal("240.00"), "from_quantity": 10},
                   now=SENT)  # the daily ratchet
        event(log, "VEL-A", "ACKNOWLEDGED", SENT)
        event(log, "VEL-2", "CANCEL_PENDING")
        log.append("open_orders_read", read(completed=[CANCELLED_AT_IBKR]), now=NOW)
        confirm(log, "a3")
        log.append("order_intent", {**REPLACE, "approval_id": "a3"}, now=NOW)


def test_a_replaced_stop_left_in_error_never_blocks_the_next_re_place(tmp_path: Path) -> None:
    """A stop re-placed beside its ERROR was settled by the read that backed its re-place; a later day's completed
    orders no longer list it, and it does not have to be shown again (were it working, the read would show it open)."""
    later = SENT + dt.timedelta(hours=1)
    with in_doubt(tmp_path / "ledger.jsonl", "ERROR") as log:
        log.append("open_orders_read", read(completed=[CANCELLED_AT_IBKR]), now=NOW)
        confirm(log)
        log.append("order_intent", REPLACE, now=NOW)  # VEL-3
        event(log, "VEL-3", "SUBMISSION_PENDING", later)
        event(log, "VEL-3", "ACKNOWLEDGED", later)
        event(log, "VEL-3", "CANCEL_PENDING", later)
        taken = later + dt.timedelta(minutes=3)
        shown = order("VEL-3", intent_id="VEL-3", order_id=103, client_id=21) | {"remaining": 0, "status": "Cancelled"}
        log.append("open_orders_read", read("R2", orders_as_of=taken, positions_as_of=taken + dt.timedelta(seconds=1),
                                            completed_as_of=taken + dt.timedelta(seconds=2),
                                            executions_as_of=taken + dt.timedelta(seconds=2), completed=[shown],
                                            settle={"seconds": 120, "start": later, "passed": True}), now=taken)
        confirm(log, "a3")
        log.append("order_intent", {**REPLACE, "intent_id": "VEL-4", "approval_id": "a3", "replaces": "VEL-3",
                                    "read_id": "R2", "order_id": 104}, now=taken + dt.timedelta(seconds=5))


@pytest.mark.parametrize("when, newer, words", [
    (READ + dt.timedelta(minutes=2, seconds=1), False, "a read backs a send written within 120 s after it"),
    (READ - dt.timedelta(seconds=1), False, "never before it"),
    (NOW, True, "read R1 is not the newest open_orders_read of con_id 371886040 \\(R2 is\\)"),
])
def test_a_re_place_goes_only_on_the_newest_read_written_moments_before_it(tmp_path: Path, when: dt.datetime,
                                                                          newer: bool, words: str) -> None:
    """A fresh read (ADR-018 rule 4): §3.1 runs the read and the intent in one pass, so a read older than
    ``READ_MAX_AGE``, one stamped after the intent, or one a newer read of the con_id superseded, backs nothing."""
    with in_doubt(tmp_path / "ledger.jsonl", "UNKNOWN") as log:
        log.append("open_orders_read", read(), now=NOW)
        if newer:
            log.append("open_orders_read", read("R2"), now=NOW)
        confirm(log)
        with pytest.raises(LedgerRefused, match=words):
            log.append("order_intent", REPLACE, now=when)
