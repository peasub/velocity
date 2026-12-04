"""S13-P07 task 9: the ``CONNECTION_LOST`` halt (ARCHITECTURE §3.2; ADR-017 rule 9; EX-4; Juno's S13-P05 review P2-2).

Trip the halt once per outage, cancel the pending (unfilled) entry orders once the link is back, and end the halt only
through the reconciliation after it; protective stops stay allowed and are never cancelled. On the in-memory fake
broker only (``velocity.broker.fake``): nothing connects to anything, and the one cancel goes to the fake writer.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest

from test_risk_engine import AAA, BBB, CAL, PAPER_ACCOUNT, PAPER_LIMITS, Account, risk
from test_s13_p07_confirm import Prices
from test_s13_p07_live_exposure import (AAA_CON, BBB_CON, MONDAY, NOW, OPEN, Clock, Records, book, intent, live,
                                        order)
from velocity.broker.fake import FakeReader, FakeWriter
from velocity.broker.link import LinkMonitor, LinkState
from velocity.broker.types import Acknowledged, OrderType, Side
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.link_halt import LinkHalt
from velocity.ledger import AppendLog
from velocity.ledger.halt_file import HaltFile
from velocity.risk.halts import TABLE, HaltBook, HaltCancel, Trigger
from velocity.risk.stop_price import References

TUESDAY = dt.date(2026, 10, 13)  # NOW is Tuesday 10:00 New York; the decision session in progress is MONDAY's
MIN = dt.timedelta(minutes=1)
LOST = Trigger.CONNECTION_LOST


class Desk:
    """The fake broker's account with a held AAA position under its protective stop (VEL-2) and a working BUY limit
    entry in BBB (VEL-1), the ledger's intents for both, risk in PAPER over the live exposure source, and the link
    watch whose cancel goes to the fake writer."""

    def __init__(self, tmp_path: Path) -> None:
        self.account = book(AAA=10)
        self.account.orders[1001] = order("VEL-2", 1001)  # SELL STP 10 AAA at 19, order id 101
        self.account.orders[1002] = order("VEL-1", 1002, con_id=BBB_CON, side=Side.BUY, type_=OrderType.LIMIT, qty=5,
                                          order_id=100)
        self.intents = Records(order_intent=[
            intent("VEL-2"),
            intent("VEL-1", side="BUY", purpose="ENTRY", type_="LMT", qty=5, sid=BBB, con_id=BBB_CON, order_id=100)])
        self.wall = Clock(NOW)
        self.clock = SimClock(CAL)
        self.clock.advance(Event(OPEN, Phase.OPEN, TUESDAY))  # valid all session: MONDAY is in progress
        self.reader = FakeReader(self.account, now=self.wall, session_start=lambda: OPEN)
        self.writer = FakeWriter(self.account, client_id=21, now=self.wall)
        self.ledger = AppendLog.open(tmp_path / "paper.jsonl")
        self.risk = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT),
                         exposure=live(self.account, self.intents, clock=self.wall), clock=self.clock,
                         ledger=self.ledger, references=References(Prices(), CAL))
        self.watch = LinkHalt(self.risk, self.cancel)

    def cancel(self, c: HaltCancel) -> bool:
        """The executor's cancel: the order's IBKR keys from a fresh read, through the writer (the fake's only)."""
        ref = next(o.broker_ref for o in self.reader.open_orders() if o.order_ref == c.order_id)
        return isinstance(self.writer.cancel(ref), Acknowledged)

    def at(self, minutes: int) -> dt.datetime:
        self.wall.at = NOW + minutes * MIN
        return self.wall.at

    def observe(self, minutes: int) -> tuple[HaltCancel, ...]:
        return self.watch.observe(self.account.link.status(), self.at(minutes))

    def status(self, perm: int) -> str:
        return self.account.orders[perm].status

    def lost(self) -> list[Any]:
        return [h for h in self.risk.halts.halts() if h.trigger is LOST]


def reconciliation(at: dt.datetime, result: str = "CLEAN", trigger: str = "RECONNECT") -> dict[str, Any]:
    return {"reconciliation_id": f"REC-{at:%H%M}", "trigger": trigger, "as_of": at, "result": result}


def test_an_entry_working_across_a_logout_and_login_is_cancelled_not_left_working(tmp_path: Path) -> None:
    """Juno's S13-P05 scenario: a bracket's DAY limit parent rests at IBKR; the Gateway logs out at 10:00 and the
    operator logs in at 11:00. The halt trips once, nothing is cancelled while the link is down or before the fresh
    read, and then the entry is cancelled through the fake writer; the position's stop keeps resting."""
    desk = Desk(tmp_path)
    assert desk.observe(0) == () and desk.lost() == []  # connected: nothing to do
    desk.account.log_out(desk.at(1))
    assert desk.observe(2) == ()
    (halt,) = desk.lost()
    assert (halt.policy.value, halt.session, halt.security_id) == ("CANCEL_PENDING_ENTRIES", MONDAY, None)
    assert desk.at(1).isoformat() in halt.text  # the outage, named by down_since
    assert desk.observe(30) == () and len(desk.lost()) == 1  # once per outage
    assert "HALT_CONNECTION_LOST" in {r.code for r in desk.risk.halt_state().entry_vetoes(BBB)}
    desk.account.log_in(desk.at(60))
    assert desk.observe(61) == ()  # reads only, until a fresh read of every client's open orders
    assert desk.status(1002) == "Submitted"
    desk.account.link.fresh_read(desk.reader.open_orders, desk.at(62))
    sent = desk.observe(63)
    assert [(c.order_id, c.leg, c.security_id, [h.trigger for h in c.halts]) for c in sent] == \
        [("VEL-1", "entry", BBB, [LOST])]
    assert desk.status(1002) == "Cancelled" and ("cancel", 1002) in desk.account.events
    assert desk.status(1001) == "Submitted"  # the protective stop is never cancelled (RK-4)
    assert desk.observe(64) == ()  # one cancel per order and halt
    assert len(desk.lost()) == 1


def test_a_cancel_whose_request_did_not_leave_is_tried_again(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    desk.account.log_out(desk.at(1))
    desk.observe(2)
    desk.account.log_in(desk.at(10))
    desk.account.link.fresh_read(desk.reader.open_orders, desk.at(11))
    desk.writer.next_outcome = "reject"
    assert desk.observe(12) == () and desk.status(1002) == "Submitted"
    assert [c.order_id for c in desk.observe(13)] == ["VEL-1"] and desk.status(1002) == "Cancelled"


def test_the_halt_ends_only_through_a_clean_reconciliation_after_the_link_is_back(tmp_path: Path) -> None:
    """S14-P07's RECONNECT reconciliation ends it (by "reconciliation"); a MISMATCH, one taken before the fresh read,
    or another trigger does not. As every release, it still binds the decision session in progress (tighten only)."""
    desk = Desk(tmp_path)
    desk.account.log_out(desk.at(1))
    desk.observe(2)
    (halt,) = desk.lost()
    desk.account.log_in(desk.at(10))
    status = desk.account.link.status()
    assert desk.watch.reconciled(reconciliation(desk.at(11)), status=status, at=desk.at(11)) == ()  # no fresh read
    desk.account.link.fresh_read(desk.reader.open_orders, desk.at(12))
    desk.observe(13)
    status = desk.account.link.status()
    for record in (reconciliation(desk.at(14), "MISMATCH"), reconciliation(desk.at(11)),
                   reconciliation(desk.at(14), trigger="DAILY")):
        assert desk.watch.reconciled(record, status=status, at=desk.at(15)) == ()
    assert desk.risk.halts.releases() == ()
    (release,) = desk.watch.reconciled(reconciliation(desk.at(16)), status=status, at=desk.at(17))
    assert (release.halt_id, release.by, release.after) == (halt.halt_id, "reconciliation", MONDAY)
    assert "REC-" in release.words and "RECONNECT" in release.words
    assert halt in desk.risk.halts.state(MONDAY).halts and desk.risk.halts.state(TUESDAY).halts == ()
    assert desk.watch.open_halts() == ()
    desk.account.log_out(desk.at(30))  # a new outage after the release: a new halt
    desk.observe(31)
    assert len(desk.lost()) == 2


def test_no_other_hand_ends_it(tmp_path: Path) -> None:
    """Not the operator, not another source: the book refuses the release, and one written into the halt file by
    hand is refused at the next read (every entry then waits: fail closed)."""
    assert TABLE[LOST].released_by == "reconciliation"
    book = HaltBook("PAPER", HaltFile(tmp_path / "halts.json"), sessions=CAL)
    halt = book.trip(LOST, text="the link is down", at=NOW)
    for by in ("operator", "reconnect", "flex"):
        with pytest.raises(ValueError, match="ends only through the reconciliation"):
            book.release(halt.halt_id, by=by, words="by hand", at=NOW + MIN)
    path = tmp_path / "halts.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["releases"].append({"halt_id": halt.halt_id, "after": str(MONDAY), "by": "operator", "words": "by hand",
                            "at": (NOW + MIN).isoformat()})
    path.write_text(json.dumps(doc), encoding="utf-8")
    state = book.state(MONDAY)
    assert state.problem and "ends only through the reconciliation" in state.problem
    assert halt in state.halts and "HALT_STATE_UNREADABLE" in {r.code for r in state.entry_vetoes(BBB)}


def test_a_link_that_never_connected_in_this_process_trips_nothing(tmp_path: Path) -> None:
    """A process starting with the Gateway down: the start sequence's own reconciliation holds entries (S14-P07)."""
    desk = Desk(tmp_path)
    fresh = LinkMonitor(desk.at(0))  # DOWN since it was built, never connected
    assert desk.watch.observe(fresh.status(), desk.at(1)) == () and desk.lost() == []
    assert fresh.status().state is LinkState.DOWN


def test_a_flap_before_the_reconciliation_adds_no_second_halt(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    desk.account.lose_link(desk.at(1))  # IBKR's 1100
    desk.observe(2)
    desk.account.restore_link(desk.at(5))  # 1102: reads only until a fresh read
    desk.account.link.fresh_read(desk.reader.open_orders, desk.at(6))
    desk.observe(7)
    desk.account.lose_link(desk.at(8))
    desk.observe(9)
    assert len(desk.lost()) == 1 and desk.status(1002) == "Cancelled"



def test_an_outage_that_began_and_ended_between_two_observes_still_trips_once(tmp_path: Path) -> None:
    """Code review (S13-P07 session 3): a 1100 and its 1102 seconds apart, both between two polls, show only as a new
    reconnect; the halt trips then, and the entry is cancelled once the fresh read opens sends."""
    desk = Desk(tmp_path)
    assert desk.observe(0) == ()
    desk.account.lose_link(desk.at(1))  # 1100
    desk.account.restore_link(desk.at(1))  # 1102 a moment later: AWAITING_READ, readable
    assert desk.observe(2) == ()  # reads only: no cancel yet, but the halt trips
    (halt,) = desk.lost()
    assert "unseen while it was down" in halt.text
    desk.account.link.fresh_read(desk.reader.open_orders, desk.at(3))
    assert [c.order_id for c in desk.observe(4)] == ["VEL-1"] and len(desk.lost()) == 1


def test_a_reconciliation_before_the_next_observe_leaves_no_second_halt(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    desk.account.log_out(desk.at(1))
    desk.observe(2)
    desk.account.log_in(desk.at(10))
    desk.account.link.fresh_read(desk.reader.open_orders, desk.at(11))
    status = desk.account.link.status()
    assert len(desk.watch.reconciled(reconciliation(desk.at(12)), status=status, at=desk.at(12))) == 1
    desk.observe(13)  # the reconnect the release already accounted for is no new outage
    assert len(desk.lost()) == 1
