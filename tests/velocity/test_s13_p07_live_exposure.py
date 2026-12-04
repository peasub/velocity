"""S13-P07 task 5: the live ``ExposureSource`` (ARCHITECTURE §4.3, §3.1; ADR-007 rule 2, ADR-018 rule 3; Juno's
S12-P02 review N3).

``LiveExposure`` reads IBKR afresh at every call: every client's open orders, the positions, today's sale executions
and the account, plus the ledger's approved intents that are not terminal (``UNKNOWN`` included). A read that is
stale, unreadable or taken without a ``CONNECTED`` link raises, which risk records as a veto. On the in-memory fake
broker only: nothing connects to anything, and nothing is sent (the fake writer only places the test's orders in the
fake book).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from decimal import Decimal as D
from pathlib import Path
from typing import Any, Iterator

import pytest

from test_risk_engine import AAA, BBB, CAL, PAPER_ACCOUNT, PAPER_LIMITS, Account, clock_at, codes, risk, sell
from test_s13_p07_stop_gate import CON, in_doubt
from velocity.broker.fake import FakeAccount, FakeOrder, FakeReader
from velocity.broker.types import BrokerRef, Execution, OrderType, Side
from velocity.engine.fills import Kind
from velocity.engine.live_exposure import ExposureUnreadable, LiveExposure
from velocity.risk.approval import Approval, Vetoed

UTC = dt.timezone.utc
MONDAY, TUESDAY = dt.date(2026, 10, 12), dt.date(2026, 10, 13)
OPEN = dt.datetime(2026, 10, 13, 13, 30, tzinfo=UTC)  # Tuesday's regular open (09:30 New York)
NOW = OPEN + dt.timedelta(minutes=30)
AAA_CON, BBB_CON = 2, 3


class Clock:
    def __init__(self, at: dt.datetime) -> None:
        self.at = at

    def __call__(self) -> dt.datetime:
        return self.at


class Records:
    """The ledger's records by kind (``AppendLog.records``), as plain stored values."""

    def __init__(self, **kinds: list[dict[str, Any]]) -> None:
        self.kinds = kinds

    def records(self, kind: str | None = None) -> Iterator[dict[str, Any]]:
        return iter([dict(r) for r in self.kinds.get(kind or "", [])])


def intent(intent_id: str, *, side: str = "SELL", purpose: str = "PROTECTIVE", type_: str = "STP", qty: int = 10,
           sid: str = AAA, con_id: int = AAA_CON, order_id: int = 101, **more: Any) -> dict[str, Any]:
    return {"intent_id": intent_id, "approval_id": "a1", "decision_id": "d1", "leg": "protective", "purpose": purpose,
            "security_id": sid, "con_id": con_id, "side": side, "type": type_, "quantity": qty, "mode": "PAPER",
            "order_id": order_id, "client_id": 21, "stop": "19" if type_ == "STP" else None,
            "limit": "20" if type_ == "LMT" else None, **more}


def book(**positions: int) -> FakeAccount:
    account = FakeAccount(cash=D("5000"), settled_cash=D("4000"))
    account.link.disconnected(NOW - dt.timedelta(hours=2))
    account.link.connected(NOW - dt.timedelta(hours=2))
    account.link.fresh_read(lambda: None, NOW - dt.timedelta(hours=2))
    cons = {"AAA": AAA_CON, "BBB": BBB_CON}
    for symbol, qty in positions.items():
        account.positions[cons[symbol]] = (symbol, qty, D("20"))
    return account


def order(ref: str, perm: int, *, con_id: int = AAA_CON, side: Side = Side.SELL, type_: OrderType = OrderType.STOP,
          qty: int = 10, client_id: int = 21, order_id: int = 101) -> FakeOrder:
    return FakeOrder(ref, order_id, client_id, perm, con_id, side, type_, qty,
                     D("19") if type_ is OrderType.STOP else None, D("25") if type_ is OrderType.LIMIT else None)


def live(account: FakeAccount, ledger: Any = None, *, clock: Clock | None = None, reader_clock: Clock | None = None,
         session: dt.date = MONDAY, **kw: Any) -> LiveExposure:
    clock = clock or Clock(NOW)
    reader = FakeReader(account, now=reader_clock or clock, session_start=lambda: OPEN)
    return LiveExposure(reader=reader, ledger=ledger or Records(), securities={AAA_CON: AAA, BBB_CON: BBB},
                        session=lambda: session, session_start=lambda: OPEN, now=clock,
                        link=account.link.status, **kw)


def legs(exposure: Any, sid: str = AAA) -> list[tuple[str, str, int]]:
    return sorted((o.leg, o.order_id, o.quantity) for o in exposure.working.get(sid, ()))


# --------------------------------------------------------------------------------------------------- what it reads


def test_positions_every_clients_orders_and_the_cash_are_read_fresh() -> None:
    """N3: the position's own matched stop is protective; a hand-placed sell (no orderRef, client 0) is an exit leg;
    IBKR's settled cash rides along for risk's smaller-wins check."""
    account = book(AAA=10)
    account.orders[1001] = order("VEL-2", 1001)
    account.orders[9001] = order("", 9001, type_=OrderType.LIMIT, qty=5, client_id=0, order_id=7)
    ledger = Records(order_intent=[intent("VEL-2")])
    e = live(account, ledger).exposure()
    assert (e.session, e.holdings, e.cash, e.settled_cash, e.sales) == (MONDAY, {AAA: 10}, D("5000"), D("4000"), ())
    assert legs(e) == [("exit", "perm/9001", 5), ("protective", "VEL-2", 10)]


def test_the_ledgers_intents_not_terminal_and_not_at_ibkr_count_as_working() -> None:
    """§4.3: approved intents that are not terminal, UNKNOWN included, count; a buy as an entry, a sell (a stop in
    doubt too) as an exit leg, for their quantity less their recorded fills. A terminal intent, one IBKR shows open
    and an amend (no order of its own) do not count twice."""
    account = book(AAA=10)
    account.orders[1001] = order("VEL-2", 1001)
    ledger = Records(
        order_intent=[intent("VEL-2"),  # the stop, shown open at IBKR
                      intent("VEL-3", amends="VEL-2", order_id=101),  # an amend of it: never an order of its own
                      intent("VEL-4", side="BUY", purpose="ENTRY", type_="LMT", qty=8, sid=BBB, con_id=BBB_CON,
                             order_id=102),  # UNKNOWN entry, 3 filled
                      intent("VEL-5", order_id=103, qty=4),  # a sell written, not yet acknowledged
                      intent("VEL-6", order_id=104, qty=4)],  # cancelled: terminal
        order_event=[{"intent_id": "VEL-4", "state": "UNKNOWN"}, {"intent_id": "VEL-6", "state": "CANCELLED"}],
        fill=[{"intent_id": "VEL-4", "exec_id": "E1", "quantity": 3, "price": "20", "commission": None,
               "executed_at": "2026-10-13T13:31:00+00:00"}])
    e = live(account, ledger).exposure()
    assert legs(e) == [("exit", "VEL-5", 4), ("protective", "VEL-2", 10)]
    (entry,) = e.working[BBB]
    assert (entry.leg, entry.quantity, entry.kind, entry.limit) == ("entry", 5, Kind.LIMIT, D("20"))


def test_a_real_ledger_with_a_stop_in_doubt(tmp_path: Path) -> None:
    """Session 1's ledger: the stop VEL-2 UNKNOWN after a crash around place(); IBKR shows nothing. It counts as a
    seller (fail closed): an exit waits until reconciliation says what became of it."""
    log = in_doubt(tmp_path / "ledger.jsonl", "UNKNOWN")
    account = book()
    account.positions[CON] = ("LHX", 10, D("250"))
    e = dataclasses.replace(live(account, log), securities={}).exposure()
    assert e.holdings == {"NYSE:LHX": 10}
    assert sorted((o.leg, o.order_id, o.quantity) for o in e.working["NYSE:LHX"]) == [("entry", "VEL-1", 10),
                                                                                      ("exit", "VEL-2", 10)]


def test_todays_sales_and_the_decision_sessions_ledger_sales_count_once() -> None:
    """ADR-007 rule 2: today's API executions and Monday's recorded fills (the API no longer shows them), once per
    exec_id; net of a USD commission, gross when it is not known yet (more unsettled: safe). Today's sale is counted on
    the decision session in progress (Monday), so it stays unsettled. A buy is no sale."""
    account = book()
    ref = BrokerRef("VEL-9", 109, 21, 5009)
    account.executions += [
        Execution("E-today", "VEL-9", ref, AAA_CON, "SLD", 10, D("21"), "USD", NOW - dt.timedelta(minutes=5),
                  NOW - dt.timedelta(minutes=5), "API", D("1.00"), "USD"),
        Execution("E-buy", "", ref, BBB_CON, "BOT", 3, D("50"), "USD", NOW - dt.timedelta(minutes=4),
                  NOW - dt.timedelta(minutes=4), "API")]
    ledger = Records(
        order_intent=[intent("VEL-8", purpose="EXIT", type_="MOO", qty=5, order_id=108),
                      intent("VEL-9", purpose="EXIT", type_="MOO", qty=10, order_id=109)],
        order_event=[{"intent_id": "VEL-8", "state": "FILLED"}, {"intent_id": "VEL-9", "state": "FILLED"}],
        fill=[{"intent_id": "VEL-8", "exec_id": "E-monday", "quantity": 5, "price": "19.50", "commission": None,
               "executed_at": "2026-10-12T19:00:00+00:00"},
              {"intent_id": "VEL-8", "exec_id": "E-friday", "quantity": 5, "price": "19", "commission": "1",
               "executed_at": "2026-10-09T19:00:00+00:00"},  # settled before the decision session: not counted
              {"intent_id": "VEL-9", "exec_id": "E-today", "quantity": 10, "price": "21", "commission": "1.00",
               "executed_at": (NOW - dt.timedelta(minutes=5)).isoformat()}])
    e = live(account, ledger).exposure()
    assert sorted((s.security_id, s.session, s.quantity, s.proceeds) for s in e.sales) == [
        (AAA, MONDAY, 5, D("97.50")), (AAA, MONDAY, 10, D("209.00"))]


def test_a_position_velocity_cannot_name_is_kept_and_a_short_one_refuses() -> None:
    account = book(AAA=10)
    account.positions[77] = ("ZZZ", 3, D("5"))
    assert live(account).exposure().holdings == {AAA: 10, "CONID:77": 3}
    account.positions[77] = ("ZZZ", -3, D("5"))
    with pytest.raises(ExposureUnreadable, match="short position"):
        live(account).exposure()


# --------------------------------------------------------------------------------------------------- stale or unreadable


def test_a_read_stamped_before_this_call_is_stale() -> None:
    """A reader that answers from a copy (stamped before the call began) is no fresh read: it raises."""
    account = book(AAA=10)
    stale = live(account, reader_clock=Clock(NOW - dt.timedelta(seconds=1)))
    with pytest.raises(ExposureUnreadable, match="stale"):
        stale.exposure()


def test_a_read_older_than_its_bound_is_stale() -> None:
    clock = Clock(NOW)

    class Slow(FakeReader):
        def account(self) -> Any:
            snapshot = super().account()
            clock.at = NOW + dt.timedelta(minutes=3)  # the reads took three minutes in all
            return snapshot

    source = live(book(AAA=10), clock=clock)
    source = dataclasses.replace(source, reader=Slow(source.reader.book, now=lambda: NOW, session_start=lambda: OPEN))
    with pytest.raises(ExposureUnreadable, match="stale"):
        source.exposure()


@pytest.mark.parametrize("event", ["lost", "awaiting_read", "down"])
def test_no_read_counts_without_a_connected_link(event: str) -> None:
    account = book(AAA=10)
    if event == "lost":
        account.link.system(1100, NOW - dt.timedelta(minutes=1))
    elif event == "awaiting_read":
        account.link.system(1100, NOW - dt.timedelta(minutes=2))
        account.link.system(1102, NOW - dt.timedelta(minutes=1))  # back, but no fresh read yet
    else:
        account.log_out(NOW - dt.timedelta(minutes=1))
    with pytest.raises((ExposureUnreadable, ConnectionError)):
        live(account).exposure()


def test_a_link_event_during_the_read_spoils_it() -> None:
    account = book(AAA=10)

    class Blink(FakeReader):
        def positions(self) -> Any:
            found = super().positions()
            account.link.system(1100, NOW)  # lost and back during the read: an order may have been missed
            account.link.system(1102, NOW)
            account.link.fresh_read(lambda: None, NOW)
            return found

    source = live(account)
    source = dataclasses.replace(source, reader=Blink(account, now=lambda: NOW, session_start=lambda: OPEN))
    with pytest.raises(ExposureUnreadable, match="link event"):
        source.exposure()


def test_an_account_read_in_another_currency_or_no_session_refuses() -> None:
    account = book(AAA=10)
    account.currency = "CAD"
    with pytest.raises(ExposureUnreadable, match="CAD"):
        live(account).exposure()
    with pytest.raises(ExposureUnreadable, match="no decision session"):
        dataclasses.replace(live(book()), session=lambda: None).exposure()


def test_a_bad_wiring_is_refused_at_start() -> None:
    with pytest.raises(ValueError, match="one con_id per security"):
        dataclasses.replace(live(book()), securities={2: AAA, 3: AAA})
    with pytest.raises(ValueError, match="only tighten"):
        live(book(), max_age=dt.timedelta(minutes=5))


# --------------------------------------------------------------------------------------------------- wired into risk


def paper_risk(tmp_path: Path, source: LiveExposure) -> Any:
    return risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), exposure=source,
                clock=clock_at(MONDAY))


def test_risk_vetoes_on_a_stale_live_read(tmp_path: Path) -> None:
    account = book(AAA=10)
    stale = live(account, reader_clock=Clock(NOW - dt.timedelta(minutes=10)))
    verdict = paper_risk(tmp_path, stale).review(dataclasses.replace(sell(AAA, qty=10), session=MONDAY))
    assert type(verdict) is Vetoed and codes(verdict) == {"EXPOSURE_UNREADABLE"}


def test_a_hand_placed_sell_read_live_holds_the_exit_back_at_send_time(tmp_path: Path) -> None:
    """N3 end to end: the exit approved at Monday's close; by the send a sell placed by hand in TWS works at IBKR.
    The live read counts it as an exit leg, so the send-time check refuses the exit."""
    account = book(AAA=10)
    r = paper_risk(tmp_path, live(account))
    approval = r.review(dataclasses.replace(sell(AAA, qty=10), session=MONDAY))
    assert type(approval) is Approval
    account.orders[9001] = order("", 9001, type_=OrderType.LIMIT, qty=5, client_id=0, order_id=7)
    vetoed = r.confirm(approval, send="EXIT")
    assert type(vetoed) is Vetoed and codes(vetoed) == {"SHORT_SALE", "DUPLICATE_ORDER"}
    assert "perm/9001 (exit LMT for 5)" in next(x.text for x in vetoed.reasons if x.code == "DUPLICATE_ORDER")
