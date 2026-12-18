"""IbkrReader and IbkrWriter against a fake ib_async client (S13-P04; ARCHITECTURE §4.2; ADR-016 rules 2, 5, 6;
ADR-017 rules 4, 6, 7, 8). Nothing here opens a connection; every account id is made up (ADR-002 rule 7)."""

from __future__ import annotations

import dataclasses
import datetime as dt
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fake_ib import API, Contract, FakeIB, Order

from velocity.broker import types as t
from velocity.broker.ibkr import IbkrReader, IbkrWriter
from velocity.broker.reader import BrokerReader
from velocity.broker.writer import BrokerWriter
from velocity.config.loader import Mode

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 10, 12, 15, 0, tzinfo=UTC)
OPEN = dt.datetime(2026, 10, 12, 13, 30, tzinfo=UTC)
LHX = t.ContractDetails(4242, "LHX", "STK", "USD", "NYSE", Decimal("0.01"), NOW)


def intent(**kw: object) -> t.OrderIntent:
    base: dict[str, object] = dict(
        intent_id="velpaper-I001", approval_id="A1", decision_id="D1", leg="stop", purpose=t.Purpose.PROTECTIVE,
        con_id=4242, security_id="NYSE:LHX", side=t.Side.SELL, quantity=50, order_type=t.OrderType.STOP,
        tif=t.TimeInForce.GTC, valid_for_session=dt.date(2026, 10, 13), mode="PAPER", client_id=21,
        order_id=101, stop=Decimal("95.00"), oca_group="velpaper-4242-1")
    base.update(kw)
    return t.OrderIntent(**base)  # type: ignore[arg-type]


def entry(**kw: object) -> t.OrderIntent:
    return intent(**{**dict(intent_id="velpaper-I000", leg="entry", purpose=t.Purpose.ENTRY, side=t.Side.BUY,
                            order_type=t.OrderType.LIMIT, tif=t.TimeInForce.DAY, stop=None, limit=Decimal("100.25"),
                            order_id=100, oca_group=None), **kw})


def amend_of(target: t.OrderIntent, **kw: object) -> t.OrderIntent:
    fields: dict[str, object] = dict(intent_id="velpaper-I002", leg="stop-amend", amends=target.intent_id,
                                     from_stop=target.stop, from_quantity=target.quantity)
    fields.update(kw)
    return replace(target, **fields)  # type: ignore[arg-type]


def up() -> bool:
    return True


def writer(ib: FakeIB, **kw: object) -> IbkrWriter:
    base: dict[str, object] = dict(client_id=21, mode=Mode.PAPER, contract_of=lambda c: LHX if c == 4242 else None,
                                   now=lambda: NOW, connected=up, api=API, wait_steps=4)
    base.update(kw)
    return IbkrWriter(ib, **base)  # type: ignore[arg-type]


def reader(ib: FakeIB, connected: object = up) -> IbkrReader:
    return IbkrReader(ib, now=lambda: NOW, session_start=lambda: OPEN, connected=connected, api=API)  # type: ignore


def answer_in_sleep(ib: FakeIB, trade_of: object, *entries: tuple[str, str, int]) -> None:
    """IBKR's answers, as ib_async logs them, arriving in the first IB.sleep: (status, message, errorCode)."""
    ib.answer, slept, done = "silent", ib.sleep, []

    def sleep(seconds: float) -> None:
        slept(seconds)
        if not done:
            trade = trade_of()  # type: ignore[operator]
            for status, message, code in entries:
                trade.log.append(type(trade.log[0])(NOW, status, message, code))
            done.append(True)

    ib.sleep = sleep  # type: ignore[method-assign]


# -- the writer ---------------------------------------------------------------------------------------------------


def test_the_adapters_fit_the_seams() -> None:
    ib = FakeIB()
    w: BrokerWriter = writer(ib)
    r: BrokerReader = reader(ib)
    assert callable(w.place) and callable(r.account)
    for name in ("place", "cancel", "amend"):
        assert not hasattr(r, name)  # the reader holds no order method (ADR-016 rule 2)


def test_place_sends_a_gtc_stop_in_regular_hours_once() -> None:
    ib = FakeIB()
    result = writer(ib).place(intent())
    assert isinstance(result, t.Acknowledged)
    assert result.broker_ref == t.BrokerRef("velpaper-I001", 101, 21, 9001)
    [trade] = ib.trades()
    o = trade.order
    assert (o.action, o.orderType, o.auxPrice, o.totalQuantity, o.tif, o.orderRef) == (
        "SELL", "STP", 95.0, 50.0, "GTC", "velpaper-I001")
    assert (o.outsideRth, o.transmit, o.ocaGroup, o.ocaType, o.clientId, o.orderId) == (
        False, True, "velpaper-4242-1", 1, 21, 101)  # ADR-017 rule 4; ADR-018 (one OCA group)
    assert (trade.contract.conId, trade.contract.secType, trade.contract.currency) == (4242, "STK", "USD")


def test_a_second_place_of_the_same_intent_is_refused() -> None:
    ib = FakeIB()
    w = writer(ib)
    assert isinstance(w.place(intent()), t.Acknowledged)
    again = w.place(intent())
    assert isinstance(again, t.Refused) and again.code == t.DUPLICATE_INTENT
    assert ib.sent == [("place", 101)]


@pytest.mark.parametrize("answer", ["raise_after", "silent"])
def test_a_lost_answer_is_unknown_and_still_counts_as_sent(answer: str) -> None:
    """Never raises for a transport error (ADR-016 rule 5); the intent cannot be sent again in this process."""
    ib = FakeIB(answer=answer)
    w = writer(ib)
    result = w.place(intent())
    assert isinstance(result, t.Unknown)
    assert ib.sent == [("place", 101)]
    assert isinstance(w.place(intent()), t.Refused)
    assert ib.sent == [("place", 101)]


def test_a_client_that_raises_before_sending_is_unknown_too() -> None:
    """The writer cannot tell how far a raising client got, so it never claims "not sent"."""
    ib = FakeIB(answer="raise")
    w = writer(ib)
    assert isinstance(w.place(intent()), t.Unknown)
    assert isinstance(w.place(intent()), t.Refused)


def test_rejected_only_when_ibkr_refused() -> None:
    ib = FakeIB(answer="reject")
    result = writer(ib).place(intent())
    assert isinstance(result, t.Rejected) and result.code == "201"


def test_a_warning_is_never_a_rejection() -> None:
    """ib_async logs a warning with its code under ValidationError, and the order may be live (399): Unknown, so
    only reconciliation says whether it works (a Rejected here would let a second order follow)."""
    ib = FakeIB(answer="warn")
    result = writer(ib).place(intent())
    assert isinstance(result, t.Unknown) and "399" in result.detail


@pytest.mark.parametrize("break_it, code", [
    (lambda ib: setattr(ib, "connected", False), t.NOT_CONNECTED),
    (lambda ib: setattr(ib.client, "clientId", 22), t.CLIENT_ID_MISMATCH),
])
def test_refusals_send_nothing(break_it: object, code: str) -> None:
    ib = FakeIB()
    break_it(ib)  # type: ignore[operator]
    w = writer(ib)
    result = w.place(intent())
    assert isinstance(result, t.Refused) and result.code == code
    assert ib.sent == []


def test_the_intent_must_carry_the_writers_client_id() -> None:
    ib = FakeIB()
    result = writer(ib).place(intent(client_id=31))
    assert isinstance(result, t.Refused) and result.code == t.CLIENT_ID_MISMATCH and ib.sent == []


@pytest.mark.parametrize("details", [
    None, replace(LHX, sec_type="CASH"), replace(LHX, currency="CAD"), replace(LHX, primary_exchange="TSE"),
    replace(LHX, con_id=4243),
])
def test_the_contract_is_checked_by_con_id_before_the_send(details: t.ContractDetails | None) -> None:
    """ADR-016 rule 4's conId check, the writer's copy: a USD stock on a US venue, or nothing is sent (D1)."""
    ib = FakeIB()
    w = writer(ib, contract_of=lambda c: details)
    result = w.place(intent())
    assert isinstance(result, t.Refused) and result.code == t.CONTRACT_MISMATCH and ib.sent == []


def test_a_failed_contract_lookup_refuses() -> None:
    def lookup(con_id: int) -> t.ContractDetails:
        raise TimeoutError("no answer")

    ib = FakeIB()
    result = writer(ib, contract_of=lookup).place(intent())
    assert isinstance(result, t.Refused) and result.code == t.CONTRACT_MISMATCH and ib.sent == []


def test_a_known_order_id_is_never_sent_as_a_new_order() -> None:
    """IBKR reads placeOrder with a known order id as a modify of that order (ADR-017 evidence 8)."""
    ib = FakeIB()
    w = writer(ib)
    assert isinstance(w.place(entry()), t.Acknowledged)  # order id 100
    result = w.place(intent(order_id=100))
    assert isinstance(result, t.Refused) and result.code == t.ORDER_ID_IN_USE
    assert ib.sent == [("place", 100)]
    assert isinstance(w.place(intent()), t.Acknowledged)  # refused sent nothing, so the intent may go as itself


def test_limit_and_market_on_open_orders() -> None:
    ib = FakeIB()
    w = writer(ib)
    assert isinstance(w.place(entry()), t.Acknowledged)
    moo = intent(intent_id="velpaper-I005", leg="exit", purpose=t.Purpose.EXIT, order_type=t.OrderType.MARKET_ON_OPEN,
                 stop=None, order_id=105)
    assert isinstance(w.place(moo), t.Acknowledged)
    lmt, mkt = ib.book[(21, 100)].order, ib.book[(21, 105)].order
    assert (lmt.orderType, lmt.lmtPrice, lmt.tif, lmt.action) == ("LMT", 100.25, "DAY", "BUY")
    assert (mkt.orderType, mkt.tif) == ("MKT", "OPG")  # IBKR's market-on-open


def test_gtd_and_off_grid_prices_are_refused_not_guessed() -> None:
    ib = FakeIB()
    w = writer(ib)
    gtd = w.place(entry(tif=t.TimeInForce.GTD))
    assert isinstance(gtd, t.Refused) and gtd.code == t.UNSUPPORTED_ORDER
    odd = w.place(entry(intent_id="velpaper-I009", limit=Decimal("100.123456789012345678")))
    assert isinstance(odd, t.Refused) and odd.code == t.UNSUPPORTED_ORDER
    assert ib.sent == []


def test_place_refuses_an_amend() -> None:
    result = writer(FakeIB()).place(amend_of(intent()))
    assert isinstance(result, t.Refused) and result.code == t.IS_AN_AMEND


def test_the_writer_refuses_the_read_only_client_id() -> None:
    for bad in (0, 17, 1000, True):
        with pytest.raises(ValueError):
            writer(FakeIB(), client_id=bad)


# -- cancel -------------------------------------------------------------------------------------------------------


def test_cancel_own_order() -> None:
    ib = FakeIB()
    w = writer(ib)
    placed = w.place(intent())
    assert isinstance(placed, t.Acknowledged)
    result = w.cancel(placed.broker_ref)
    assert isinstance(result, t.Acknowledged) and ib.book[(21, 101)].live == "Cancelled"


def test_cancel_of_another_clients_order_sends_nothing() -> None:
    ib = FakeIB()
    result = writer(ib).cancel(t.BrokerRef("velpaper-I001", 101, 31))
    assert isinstance(result, t.Refused) and result.code == t.CLIENT_ID_MISMATCH and ib.sent == []


@pytest.mark.parametrize("answer, kind", [("reject", t.Unknown), ("silent", t.Unknown), ("raise", t.Unknown)])
def test_cancel_outcomes(answer: str, kind: type) -> None:
    """A cancel's error code alone is never Rejected (Juno's review, P1-2): here IBKR keeps the order working after
    the error, so "the cancel failed" or "the order is gone" would both be a guess; reconciliation reads it."""
    ib = FakeIB()
    w = writer(ib)
    placed = w.place(intent())
    assert isinstance(placed, t.Acknowledged)
    ib.answer = answer
    assert isinstance(w.cancel(placed.broker_ref), kind)


def test_cancel_of_an_order_this_session_does_not_track_is_unknown() -> None:
    ib = FakeIB()
    result = writer(ib).cancel(t.BrokerRef("velpaper-I001", 101, 21))
    assert isinstance(result, t.Unknown) and ib.sent == [("cancel", 101)]


# -- amend --------------------------------------------------------------------------------------------------------


@pytest.fixture
def stop_working() -> tuple[FakeIB, IbkrWriter]:
    ib = FakeIB()
    w = writer(ib)
    assert isinstance(w.place(intent()), t.Acknowledged)
    return ib, w


def test_amend_modifies_the_same_order(stop_working: tuple[FakeIB, IbkrWriter]) -> None:
    ib, w = stop_working
    result = w.amend(amend_of(intent(), stop=Decimal("97.50")))
    assert isinstance(result, t.Acknowledged)
    assert result.broker_ref == t.BrokerRef("velpaper-I001", 101, 21, 9001)  # the stop's orderRef, id and permId
    order = ib.book[(21, 101)].order
    assert (order.auxPrice, order.totalQuantity, order.orderRef) == (97.5, 50.0, "velpaper-I001")
    assert ib.sent == [("place", 101), ("modify", 101)]  # never a cancel


@pytest.mark.parametrize("change, code", [
    (dict(stop=Decimal("94.99")), t.WOULD_LOOSEN),
    (dict(from_stop=Decimal("96.00"), stop=Decimal("97")), t.AMEND_STALE),
    (dict(order_id=999), t.AMEND_TARGET_UNKNOWN),
    (dict(amends="velpaper-I404"), t.AMEND_TARGET_UNKNOWN),
    (dict(client_id=31), t.CLIENT_ID_MISMATCH),
])
def test_amend_refusals_send_nothing(stop_working: tuple[FakeIB, IbkrWriter], change: dict[str, object],
                                     code: str) -> None:
    ib, w = stop_working
    result = w.amend(amend_of(intent(), **change))
    assert isinstance(result, t.Refused) and result.code == code
    assert ib.sent == [("place", 101)]


def test_amend_refuses_a_new_order(stop_working: tuple[FakeIB, IbkrWriter]) -> None:
    result = stop_working[1].amend(intent())
    assert isinstance(result, t.Refused) and result.code == t.NOT_AN_AMEND


def test_a_failed_amend_leaves_the_stop_working(stop_working: tuple[FakeIB, IbkrWriter]) -> None:
    """ib_async marks the trade Cancelled after a modify error; IBKR keeps the stop. The writer says Rejected, and
    the next fresh read still finds the old stop, so a new amend from it goes through."""
    ib, w = stop_working
    ib.answer = "reject"
    result = w.amend(amend_of(intent(), stop=Decimal("97")))
    assert isinstance(result, t.Rejected)
    assert ib.book[(21, 101)].live == "Submitted" and ib.book[(21, 101)].order.auxPrice == 95.0
    again = w.amend(amend_of(intent(), intent_id="velpaper-I003", stop=Decimal("97")))
    assert isinstance(again, t.Acknowledged) and ib.book[(21, 101)].order.auxPrice == 97.0


def test_an_unknown_amend_may_be_sent_again(stop_working: tuple[FakeIB, IbkrWriter]) -> None:
    ib, w = stop_working
    raise_to = amend_of(intent(), stop=Decimal("97"))
    ib.answer = "raise_after"
    assert isinstance(w.amend(raise_to), t.Unknown)
    ib.sleep(0)  # IBKR applied it meanwhile
    assert isinstance(w.amend(raise_to), t.Acknowledged)  # the working stop equals its targets
    assert ib.book[(21, 101)].order.auxPrice == 97.0


def test_a_stale_amend_is_refused_not_applied(stop_working: tuple[FakeIB, IbkrWriter]) -> None:
    """Juno's S04-P09 reproduction on the adapter: amend A applied while Unknown; a later amend B computed before A
    was read is AMEND_STALE, and so is A re-sent after a fresh B."""
    ib, w = stop_working
    amend_a = amend_of(intent(), stop=Decimal("97"))
    ib.answer = "raise_after"
    assert isinstance(w.amend(amend_a), t.Unknown)
    ib.sleep(0)
    stale_b = amend_of(intent(), intent_id="velpaper-I003", stop=Decimal("97"), quantity=30)
    assert w.amend(stale_b) == t.Refused(t.AMEND_STALE, NOW)
    fresh_b = replace(stale_b, intent_id="velpaper-I004", from_stop=Decimal("97"), from_quantity=50)
    assert isinstance(w.amend(fresh_b), t.Acknowledged)
    assert w.amend(amend_a) == t.Refused(t.AMEND_STALE, NOW)
    order = ib.book[(21, 101)].order
    assert (order.auxPrice, order.totalQuantity) == (97.0, 30.0)


def test_amend_without_a_fresh_read_sends_nothing(stop_working: tuple[FakeIB, IbkrWriter]) -> None:
    ib, w = stop_working

    def broken() -> list[object]:
        raise TimeoutError("no answer")

    ib.reqAllOpenOrders = broken  # type: ignore[method-assign]
    result = w.amend(amend_of(intent(), stop=Decimal("97")))
    assert isinstance(result, t.Refused) and result.code == t.NOT_CONNECTED
    assert ib.sent == [("place", 101)]


# -- the reader ---------------------------------------------------------------------------------------------------


def value(tag: str, amount: str, currency: str = "USD", account: str = "DU0000001") -> SimpleNamespace:
    return SimpleNamespace(account=account, tag=tag, value=amount, currency=currency, modelCode="")


def test_account_reads_usd_values_as_decimals() -> None:
    ib = FakeIB(values=[value("TotalCashValue", "1234.56"), value("SettledCash", "1000.5"),
                        value("NetLiquidationByCurrency", "1500.25"), value("TotalCashValue", "99", "CAD")])
    snap = reader(ib).account()
    assert (snap.cash, snap.settled_cash, snap.net_liquidation, snap.currency, snap.kind) == (
        Decimal("1234.56"), Decimal("1000.5"), Decimal("1500.25"), "USD", "PAPER")
    assert "DU0000001" not in repr(snap)


def test_account_fails_closed_without_a_usd_value_or_with_two_accounts() -> None:
    with pytest.raises(t.BrokerDataError):
        reader(FakeIB(values=[value("TotalCashValue", "1"), value("SettledCash", "1", "CAD"),
                              value("NetLiquidation", "1")])).account()
    with pytest.raises(t.BrokerDataError):
        reader(FakeIB(accounts=["DU0000001", "DU0000002"])).account()


def test_positions_are_whole_shares_or_refused() -> None:
    held = SimpleNamespace(account="DU0000001", contract=Contract(conId=4242, symbol="LHX"), position=50.0,
                           avgCost=100.105)
    other = SimpleNamespace(account="DU0000002", contract=Contract(conId=1, symbol="X"), position=5.0, avgCost=1.0)
    [pos] = reader(FakeIB(positions_=[held, other])).positions()
    assert (pos.con_id, pos.quantity, pos.average_cost) == (4242, 50, Decimal("100.105"))
    with pytest.raises(t.BrokerDataError):
        reader(FakeIB(positions_=[replace_ns(held, position=50.5)])).positions()


def replace_ns(ns: SimpleNamespace, **kw: object) -> SimpleNamespace:
    return SimpleNamespace(**{**vars(ns), **kw})


def test_open_and_completed_orders_of_every_client() -> None:
    ib = FakeIB()
    w = writer(ib)
    w.place(intent())
    manual = FakeIB(client_id=0)  # the operator's manual order: no orderRef, client 0
    trade = manual.placeOrder(Contract(conId=4242), Order(orderId=7, action="SELL", totalQuantity=10.0,
                                                          orderType="LMT", lmtPrice=120.0))
    manual.sleep(0)
    ib.book[(0, 7)] = trade
    orders = reader(ib).open_orders()
    assert sorted((o.order_ref, o.broker_ref.client_id, o.order_type) for o in orders) == [
        ("", 0, "LMT"), ("velpaper-I001", 21, "STP")]
    stop = next(o for o in orders if o.order_type == "STP")
    assert (stop.stop, stop.limit, stop.quantity, stop.remaining) == (Decimal("95.0"), None, 50, 50)
    w.cancel(stop.broker_ref)
    assert [o.status for o in reader(ib).completed_orders()] == ["Cancelled"]


def test_open_and_completed_orders_carry_ibkrs_oca_group() -> None:
    """S14-P03 K3 (P3-7): the reader fills ``BrokerOrder.oca_group`` from IBKR's ``order.ocaGroup``; ib_async's empty
    text (no group) reads as None, so reconciliation sees whether an exit and its stop are one group on IBKR's word."""
    ib = FakeIB()
    w = writer(ib)
    w.place(intent())  # the stop, in the group velpaper-4242-1
    w.place(entry())  # an entry with no group
    manual(ib, 7, orderType="LMT", lmtPrice=120.0)  # the operator's order: ocaGroup ""
    manual(ib, 8, orderType="LMT", lmtPrice=121.0, ocaGroup="mine")
    got = {o.broker_ref.order_id: o.oca_group for o in reader(ib).open_orders()}
    assert got == {101: "velpaper-4242-1", 100: None, 7: None, 8: "mine"}
    w.cancel(t.BrokerRef("velpaper-I001", 101, 21))
    assert [(o.broker_ref.order_id, o.oca_group) for o in reader(ib).completed_orders()] == [(101, "velpaper-4242-1")]


def fill(exec_id: str, at: dt.datetime, *, commission_for: str | None = None, account: str = "DU0000001",
         shares: float = 50.0) -> SimpleNamespace:
    ex = SimpleNamespace(execId=exec_id, time=at, acctNumber=account, side="BOT", shares=shares, price=100.1,
                         permId=9001, clientId=21, orderId=100, orderRef="velpaper-I000")
    report = SimpleNamespace(execId=commission_for or "", commission=1.0 if commission_for else 0.0,
                             currency="USD" if commission_for else "")
    return SimpleNamespace(contract=Contract(conId=4242, currency="USD"), execution=ex, commissionReport=report,
                           time=at)


def test_executions_today_only_with_pending_commissions() -> None:
    ib = FakeIB(fills=[fill("e1.01", NOW, commission_for="e1.01"), fill("e2.01", NOW),
                       fill("e3.01", NOW, account="DU0000002")])
    r = reader(ib)
    got = {e.exec_id: e for e in r.executions(OPEN)}
    assert set(got) == {"e1.01", "e2.01"}
    assert got["e1.01"].commission == Decimal("1.0")
    assert got["e2.01"].commission is None  # pending: never booked as 0 (ib_async's empty report has 0.0)
    assert got["e1.01"].source == "API" and got["e1.01"].price == Decimal("100.1")
    with pytest.raises(t.OutsideApiWindow):
        r.executions(OPEN - dt.timedelta(seconds=1))


def test_execution_with_a_naive_time_or_a_fraction_fails_closed() -> None:
    with pytest.raises(t.BrokerDataError):
        reader(FakeIB(fills=[fill("e1.01", dt.datetime(2026, 10, 12, 15))])).executions(OPEN)
    with pytest.raises(t.BrokerDataError):
        reader(FakeIB(fills=[fill("e1.01", NOW, shares=0.5)])).executions(OPEN)


def test_contract_by_con_id() -> None:
    details = SimpleNamespace(contract=Contract(conId=4242, symbol="LHX", secType="STK", currency="USD",
                                                primaryExchange="NYSE"), minTick=0.01)
    ib = FakeIB(details={4242: [details], 7: [details, details]})
    got = reader(ib).contract(4242)
    assert got is not None and (got.symbol, got.primary_exchange, got.min_tick) == ("LHX", "NYSE", Decimal("0.01"))
    assert reader(ib).contract(1) is None
    with pytest.raises(t.BrokerDataError):
        reader(ib).contract(7)  # ambiguous
    ib.details[8] = [details]
    with pytest.raises(t.BrokerDataError):
        reader(ib).contract(8)  # IBKR answered another conId


# The client call behind each of the five reads of the account's state.
ACCOUNT_READS = {"account": "accountValues", "open_orders": "reqAllOpenOrders", "positions": "reqPositions",
                 "completed_orders": "reqCompletedOrders", "executions": "reqExecutions"}


def readable() -> FakeIB:
    """A client whose five account reads all answer (a USD account, nothing held, no order, no fill)."""
    return FakeIB(values=[value(tag, "1") for tag in ("TotalCashValue", "SettledCash", "NetLiquidation")])


def ask(r: IbkrReader, name: str) -> object:
    return r.executions(OPEN) if name == "executions" else getattr(r, name)()


def client_raising(name: str, error: BaseException, api: object = API) -> IbkrReader:
    """A reader whose client raises ``error`` on the call behind ``name`` (set before the reader copies it)."""
    ib = readable()

    def failing(*args: object, **kw: object) -> object:
        raise error

    setattr(ib, ACCOUNT_READS[name], failing)
    return IbkrReader(ib, now=lambda: NOW, session_start=lambda: OPEN, connected=up, api=api)  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ACCOUNT_READS)
def test_ibkrs_request_error_on_an_account_read_is_a_broker_data_error(name: str) -> None:
    """Juno's S14-P03 K3 review, P3-1: the Gateway connection sets ``RaiseRequestErrors``, so IBKR's error for a read
    raises ib_async's ``RequestError``. The reader keeps its contract (``ConnectionError``, a timeout or
    `BrokerDataError`), so reconciliation records ``READ_FAILED`` instead of a failed run; the text is redacted."""
    from fake_ib import RequestError

    assert ask(reader(readable()), name) is not None  # the control: each read answers
    with pytest.raises(t.BrokerDataError, match="request error") as raised:
        ask(client_raising(name, RequestError(7, 321, "Error validating request, account DU1234567")), name)
    assert "321" in str(raised.value) and "DU1234567" not in str(raised.value)


@pytest.mark.parametrize("name", ACCOUNT_READS)
@pytest.mark.parametrize("error", [TimeoutError("IBKR did not answer"), ConnectionError("socket closed"),
                                   RuntimeError("a bug")])
def test_an_account_read_maps_only_ibkrs_errors(name: str, error: Exception) -> None:
    """A timeout and a lost socket keep their own types (the reader's contract), and any other exception is a bug,
    never a read failure: it reaches the caller as it is."""
    with pytest.raises(type(error)):  # BrokerDataError is a ValueError, none of these
        ask(client_raising(name, error), name)


@pytest.mark.parametrize("name, spoil", [
    ("account", lambda ib: setattr(ib, "values", [SimpleNamespace(account="DU0000001", value="1", currency="USD")])),
    ("positions", lambda ib: setattr(ib, "positions_", [SimpleNamespace(account="DU0000001", position=5.0,
                                                                        avgCost=1.0)])),
    ("open_orders", lambda ib: setattr(ib, "reqAllOpenOrders", lambda: [{"order": None}["trade"]])),
])
def test_a_field_or_key_missing_on_an_account_read_is_a_bug_not_a_read_failure(name: str, spoil: object) -> None:
    """P3-1's optional part, declined: ib_async's read objects always carry every field (named tuples and
    dataclasses), so a missing one is a bug in Velocity's code. It reaches the caller as it is, never a
    `BrokerDataError` that would look like IBKR's failure."""
    ib = readable()
    spoil(ib)  # type: ignore[operator]
    with pytest.raises((AttributeError, KeyError)):  # BrokerDataError is a ValueError, neither of these
        ask(reader(ib), name)


def test_the_contract_reads_leave_ibkrs_request_error_as_it_is() -> None:
    """The mapping is the account reads' only: S13-P06 reads a ``RequestError`` in the ISIN lookup itself (error 200
    is "none"), and the send-time read by conId raises it as before (``CONTRACT_UNREADABLE``)."""
    from fake_ib import RequestError

    with pytest.raises(RequestError):
        reader(FakeIB(RaiseRequestErrors=True)).contract(4242)


# -- ib_async's own classes (where installed) ---------------------------------------------------------------------


def test_ib_async_s_own_request_error_on_an_account_read_is_a_broker_data_error() -> None:
    """P3-1 with ib_async's own ``RequestError`` (reqId, code, message), as its wrapper raises it."""
    ib_async = pytest.importorskip("ib_async")
    for name in ACCOUNT_READS:
        with pytest.raises(t.BrokerDataError, match="request error"):
            ask(client_raising(name, ib_async.RequestError(9, 162, "Historical market data service error"),
                               ib_async), name)


def test_the_orders_build_with_ib_async_s_own_classes() -> None:
    """A misspelt field passes the fake but fails here (ib_async's Order and Contract are dataclasses). Runs where
    ib_async is installed (the operator's Mac); CI does not install it (ADR-015, S13-P04)."""
    ib_async = pytest.importorskip("ib_async")
    w = writer(FakeIB(), api=ib_async)
    for i in (intent(), entry(), intent(intent_id="velpaper-I005", leg="exit", purpose=t.Purpose.EXIT,
                                      order_type=t.OrderType.MARKET_ON_OPEN, stop=None, order_id=105),
              intent(intent_id="velpaper-I006", leg="exit", purpose=t.Purpose.EXIT, order_type=t.OrderType.LIMIT,
                     stop=None, limit=Decimal("110"), order_id=106)):  # no native TRAIL (S11-P08 review, should-fix 3)
        contract, order = w._build(i)
        assert type(order) is ib_async.Order and type(contract) is ib_async.Contract
        assert order.orderRef == i.intent_id and order.outsideRth is False and order.transmit is True
    fake_fields = {f.name for f in dataclasses.fields(Order)} | {f.name for f in dataclasses.fields(Contract)}
    real = ({f.name for f in dataclasses.fields(ib_async.Order)}
            | {f.name for f in dataclasses.fields(ib_async.Contract)})
    assert fake_fields <= real  # the fake speaks ib_async's names


def test_ib_async_s_own_classes_read_ibkrs_zero_echo() -> None:
    """Juno's review, P1-3, with ib_async's own Order, Trade and decoder: the wire text "0" in an unused price becomes
    0.0 (only an empty field is unset), and the reader still reads a STP, a MKT and a LMT. Runs where ib_async is
    installed (CI's last step installs the pinned client for these tests)."""
    ib_async = pytest.importorskip("ib_async")
    from ib_async.decoder import Decoder

    def echo(order_id: int, kind: str, lmt: str, aux: str) -> object:
        order = ib_async.Order(orderId=order_id, clientId=21, permId=9000 + order_id, action="SELL",
                               totalQuantity="50", orderType=kind, lmtPrice=lmt, auxPrice=aux, orderRef="x")
        Decoder.parse(None, order)  # type: ignore[arg-type]  # as ib_async's decoder does to IBKR's fields
        return ib_async.Trade(ib_async.Contract(conId=4242), order, ib_async.OrderStatus(status="Submitted"))

    trades = [echo(1, "STP", "0", "95.5"), echo(2, "MKT", "0", "0"), echo(3, "LMT", "120.25", "0")]
    assert [tr.order.lmtPrice for tr in trades] == [0.0, 0.0, 120.25]  # the decoder's 0.0, not UNSET
    ib = FakeIB()
    ib.reqAllOpenOrders = lambda: trades  # type: ignore[method-assign]
    got = [(o.order_type, o.limit, o.stop) for o in reader(ib).open_orders()]
    assert got == [("STP", None, Decimal("95.5")), ("MKT", None, None), ("LMT", Decimal("120.25"), None)]


def test_the_read_only_client_and_the_connection_fit_ib_async_s_own_classes(tmp_path: Path) -> None:
    """S13-P05, with ib_async's own ``IB`` (built, never connected: no socket opens): every read call the reader keeps
    exists, the two pinned to free data among them; the connection's events (``errorEvent``, ``disconnectedEvent``)
    and request settings are ib_async's names; an 1100 emitted the way ib_async's wrapper emits it reaches the link
    state. Runs where ib_async is installed (CI's last step)."""
    ib_async = pytest.importorskip("ib_async")
    import inspect
    import shutil

    from velocity.broker import gateway
    from velocity.broker.ibkr import READ_CALLS, SNAPSHOT_FIELDS, ReadOnlyIB
    from velocity.broker.link import LinkState
    from velocity.config import load
    from velocity.config.loader import RECEIPT_KEY

    ib = ib_async.IB()
    ro = ReadOnlyIB(ib)
    assert all(callable(getattr(ro, name)) for name in READ_CALLS)
    assert set(inspect.signature(ib.reqTickers).parameters) == {"contracts", "regulatorySnapshot"}
    assert list(inspect.signature(ib.reqMarketDataType).parameters) == ["marketDataType"]
    assert list(inspect.signature(ib.ticker).parameters) == ["contract"]  # S13-P05 review P2-1
    assert set(SNAPSHOT_FIELDS) <= {f.name for f in dataclasses.fields(ib_async.Ticker)}
    assert {"host", "port", "clientId", "timeout", "readonly", "raiseSyncErrors"} <= set(
        inspect.signature(ib.connect).parameters)
    cfg = tmp_path / "config"
    shutil.copytree(Path(__file__).resolve().parents[2] / "config", cfg)
    settings = load("PAPER", config_dir=cfg, local_path=tmp_path / "none.toml",
                    secrets=lambda name: "fake-receipt-key-for-tests-only-0123456789" if name == RECEIPT_KEY else "x")
    try:
        conn = gateway.GatewayConnection(settings, now=lambda: NOW, api=ib_async, ib=ib)
        assert (ib.RequestTimeout, ib.RaiseRequestErrors) == (gateway.REQUEST_TIMEOUT_SECONDS, True)
        conn._link.connected(NOW)  # as if connected: nothing here opens a socket
        ib.errorEvent.emit(-1, 1100, "Connectivity between IB and TWS has been lost.", None)
        assert conn._link.status().state is LinkState.LINK_LOST
        ib.disconnectedEvent.emit()
        assert conn._link.status().state is LinkState.DOWN
    finally:
        owner = gateway._owner()
        if owner is not None:
            owner.closed = True  # never connected, so nothing to disconnect
        gateway._OWNER.clear()


# -- Kai's code-review round (S13-P04, before handover) -----------------------------------------------------------


def test_a_cancel_answered_with_202_is_acknowledged() -> None:
    """ib_async logs IBKR's 202 ("Order Canceled") as an order error; for a cancel it is the success answer."""
    ib = FakeIB()
    w = writer(ib)
    placed = w.place(intent())
    assert isinstance(placed, t.Acknowledged)
    ib.answer = "cancel_202"
    assert isinstance(w.cancel(placed.broker_ref), t.Acknowledged)
    assert ib.book[(21, 101)].live == "Cancelled"


def test_a_cancel_after_a_failed_amend_never_answers_from_the_old_error() -> None:
    """After a modify error ib_async marks the trade Cancelled with error 201 while IBKR keeps the stop. A cancel
    then must not read that old entry: neither Rejected('201') nor Acknowledged from the stale status. Once a fresh
    read has refreshed the status (the amend's own confirmation read does), the cancel's real answer counts."""
    ib = FakeIB()
    w = writer(ib)
    placed = w.place(intent())
    assert isinstance(placed, t.Acknowledged)
    trade = ib.book[(21, 101)]
    trade.orderStatus.status = "Cancelled"  # ib_async's mark after the modify error; IBKR still works the stop
    trade.log.append(type(trade.log[0])(NOW, "Cancelled", "Error 201, reqId 101: modify rejected", 201))
    result = w.cancel(placed.broker_ref)
    assert isinstance(result, t.Unknown)  # IBKR's answer is not visible on a trade ib_async marks done
    assert trade.live == "Cancelled"  # the cancel did reach IBKR: reconciliation will see it
    ib2 = FakeIB()
    w2 = writer(ib2)
    assert isinstance(w2.place(intent()), t.Acknowledged)
    ib2.answer = "reject"
    assert isinstance(w2.amend(amend_of(intent(), stop=Decimal("97"))), t.Rejected)
    assert isinstance(w2.cancel(placed.broker_ref), t.Acknowledged)  # from the cancel's own Cancelled entry


def test_an_order_held_inactive_is_unknown_not_rejected() -> None:
    """IBKR uses Inactive for orders it holds too: never "nothing is working" without an error."""
    result = writer(FakeIB(answer="inactive")).place(intent())
    assert isinstance(result, t.Unknown)


def test_a_202_after_a_modify_is_unknown() -> None:
    ib = FakeIB()
    w = writer(ib)
    assert isinstance(w.place(intent()), t.Acknowledged)
    # IBKR's answer to the modify: 202, which ib_async logs as an order error
    answer_in_sleep(ib, lambda: ib.book[(21, 101)], ("Cancelled", "Error 202, reqId 101: Order Canceled", 202))
    result = w.amend(amend_of(intent(), stop=Decimal("97")))
    assert isinstance(result, t.Unknown) and "202" in result.detail


def test_completed_orders_carry_their_fill_count() -> None:
    """reqCompletedOrders gives only the status text; the filled shares are the order's filledQuantity."""
    ib = FakeIB()
    w = writer(ib)
    w.place(intent())
    trade = ib.book[(21, 101)]
    trade.live, trade.order.filledQuantity = "Filled", 50.0
    [done] = reader(ib).completed_orders()
    assert (done.status, done.filled, done.remaining) == ("Filled", 50, 0)


def test_the_execution_currency_is_the_trades_and_the_commission_keeps_its_own() -> None:
    f = fill("e1.01", NOW, commission_for="e1.01")
    f.commissionReport.currency = "CAD"
    [e] = reader(FakeIB(fills=[f])).executions(OPEN)
    assert (e.currency, e.commission, e.commission_currency) == ("USD", Decimal("1.0"), "CAD")
    [pending] = reader(FakeIB(fills=[fill("e2.01", NOW)])).executions(OPEN)
    assert (pending.currency, pending.commission, pending.commission_currency) == ("USD", None, None)


def test_the_reader_answers_nothing_without_the_link() -> None:
    """ib_async keeps account values cached; without the link they would read as fresh."""
    ib = FakeIB(values=[value("TotalCashValue", "1"), value("SettledCash", "1"), value("NetLiquidation", "1")])
    link = [True]
    r = reader(ib, connected=lambda: link[0])
    assert r.account().cash == Decimal("1")
    link[0] = False
    for read in (r.account, r.positions, r.open_orders, r.completed_orders, lambda: r.executions(OPEN),
                 lambda: r.contract(4242)):
        with pytest.raises(ConnectionError):
            read()
    ib.connected, link[0] = False, True
    with pytest.raises(ConnectionError):
        r.account()  # both must say up (review P3-2): the link state alone may lag a dropped socket


# -- Juno's review, round 1 (S13-P04, 2026-11-15) -----------------------------------------------------------------


@pytest.mark.parametrize("answer", ["info", "info_silent"])
def test_an_informational_code_is_never_a_rejection(answer: str) -> None:
    """P1-2: ib_async marks the trade Cancelled after any code outside its warning list, 10349 ("Order TIF was set to
    DAY based on order preset") included, while IBKR works the order. Rejected would let execution place a second
    stop: Unknown, so reconciliation reads what IBKR holds."""
    ib = FakeIB(answer=answer)
    result = writer(ib).place(intent())
    assert isinstance(result, t.Unknown) and "10349" in result.detail
    assert ib.book[(21, 101)].live == "Submitted"  # IBKR's side: the stop works


def test_even_a_refusal_code_followed_by_a_working_status_is_unknown() -> None:
    """P1-2: IBKR's own status report outranks a code: a working order after error 201 is not "nothing is working"."""
    ib = FakeIB(answer="info", code=201)
    result = writer(ib).place(intent())
    assert isinstance(result, t.Unknown) and "201" in result.detail and "Submitted" in result.detail


def test_a_refusal_waits_for_the_whole_answer() -> None:
    """P1-2: an error alone never ends the wait; a refusal code is Rejected only once the wait has ended without a
    working status (here IBKR sends none)."""
    ib = FakeIB(answer="reject")
    w = writer(ib)
    assert w.place(intent()) == t.Rejected("201", "Error 201, reqId 1: Order rejected", NOW)
    assert ib.sleeps == w.wait_steps


@pytest.mark.parametrize("answer", ["info", "info_silent"])
def test_an_amend_answered_with_an_informational_code_is_never_rejected(
        stop_working: tuple[FakeIB, IbkrWriter], answer: str) -> None:
    """P1-2 for amend: a Rejected amend reads as "the old stop still works" (ARCHITECTURE §4.2)."""
    ib, w = stop_working
    ib.answer = answer
    result = w.amend(amend_of(intent(), stop=Decimal("97")))
    assert isinstance(result, t.Unknown) and "10349" in result.detail
    assert ib.book[(21, 101)].order.auxPrice == 97.0  # IBKR applied it


@pytest.mark.parametrize("after", ["gone", "moved", "unreadable"])
def test_a_refused_amend_is_rejected_only_if_the_old_stop_still_works(
        stop_working: tuple[FakeIB, IbkrWriter], after: str) -> None:
    """P1-2: before an amend is Rejected, a fresh read must show the old stop working at its old values."""
    ib, w = stop_working
    ib.answer = "reject"
    reads = [0]
    fresh = ib.reqAllOpenOrders

    def second_read() -> list[object]:
        reads[0] += 1
        trades = fresh()
        if reads[0] == 1:
            return trades  # the amend's own guards
        if after == "unreadable":
            raise TimeoutError("no answer")
        if after == "moved":
            for tr in trades:
                tr.order.auxPrice = 96.0
            return trades
        return []

    ib.reqAllOpenOrders = second_read  # type: ignore[method-assign]
    result = w.amend(amend_of(intent(), stop=Decimal("97")))
    assert isinstance(result, t.Unknown) and "201" in result.detail and reads[0] == 2


def test_an_answer_after_the_last_wait_step_is_read_and_no_step_is_wasted() -> None:
    """P3-3: the log is read once more after the last IB.sleep, and no sleep follows the last read."""
    ib = FakeIB(answer="silent")
    w = writer(ib)
    assert isinstance(w.place(intent()), t.Unknown)
    assert ib.sleeps == w.wait_steps
    late = FakeIB()
    w2 = writer(late, wait_steps=1)
    assert isinstance(w2.place(intent()), t.Acknowledged) and late.sleeps == 1  # the answer came in the one sleep


def manual(ib: FakeIB, order_id: int, **order: object) -> None:
    """An order another client placed (the operator's: client 0, no orderRef), as IBKR works it."""
    other = FakeIB(client_id=0)
    trade = other.placeOrder(Contract(conId=4242), Order(orderId=order_id, action="SELL", totalQuantity=10.0,
                                                         **order))  # type: ignore[arg-type]
    other.sleep(0)
    ib.book[(0, order_id)] = trade


def test_the_reader_reads_ibkrs_zero_echo_of_unused_prices() -> None:
    """P1-3: IBKR echoes "0" in a price the order type does not use and ib_async reads it as 0.0, so a STP echoes
    lmtPrice 0.0 and a MKT both 0.0. The book of every stop must still read."""
    ib = FakeIB()
    w = writer(ib)
    assert isinstance(w.place(intent()), t.Acknowledged)  # STP 95
    manual(ib, 7, orderType="MKT")
    manual(ib, 8, orderType="LMT", lmtPrice=120.0)
    manual(ib, 9, orderType="STP LMT", lmtPrice=89.5, auxPrice=90.0)
    manual(ib, 10, orderType="TRAIL", auxPrice=2.0, trailStopPrice=93.0)
    manual(ib, 11, orderType="MKT", lmtPrice=3.0, auxPrice=4.0, trailStopPrice=5.0)  # leftovers of another type
    got = {o.broker_ref.order_id: (o.order_type, o.limit, o.stop) for o in reader(ib).open_orders()}
    assert ib.book[(21, 101)].order.lmtPrice == 0.0 and ib.book[(0, 7)].order.auxPrice == 0.0  # the echo
    assert got == {101: ("STP", None, Decimal("95.0")), 7: ("MKT", None, None), 8: ("LMT", Decimal("120.0"), None),
                   9: ("STP LMT", Decimal("89.5"), Decimal("90.0")), 10: ("TRAIL", None, Decimal("93.0")),
                   11: ("MKT", None, None)}  # only the prices the type uses are read
    w.cancel(t.BrokerRef("velpaper-I001", 101, 21))
    [done] = reader(ib).completed_orders()
    assert (done.order_type, done.limit, done.stop, done.status) == ("STP", None, Decimal("95.0"), "Cancelled")


def test_a_used_price_of_zero_is_no_price_and_a_negative_one_fails_closed() -> None:
    ib = FakeIB()
    manual(ib, 7, orderType="LMT", lmtPrice=0.0)
    [order] = reader(ib).open_orders()
    assert order.limit is None
    ib.book[(0, 7)].order.lmtPrice = -1.0
    with pytest.raises(t.BrokerDataError, match="lmtPrice"):
        reader(ib).open_orders()


def _bad_side(ib: FakeIB) -> None:
    manual(ib, 7, orderType="LMT", lmtPrice=120.0)
    ib.book[(0, 7)].order.action = ""


@pytest.mark.parametrize("read, spoil", [
    ("open_orders", _bad_side),
    ("positions", lambda ib: ib.positions_.append(SimpleNamespace(
        account="DU0000001", contract=Contract(conId=4242, symbol=""), position=5.0, avgCost=1.0))),
    ("executions", lambda ib: setattr(ib.fills[0].execution, "price", 0.0)),
    ("contract", lambda ib: setattr(ib.details[4242][0], "minTick", 0.0)),
    ("account", lambda ib: setattr(ib, "accounts", [""])),
])
def test_a_value_a_record_refuses_is_a_broker_data_error(read: str, spoil: object) -> None:
    """P1-3: the reader's contract is BrokerDataError for a value Velocity cannot represent, never a bare ValueError
    from a record (a side of "", a symbol of "", a price of 0, a min tick of 0, an empty account id)."""
    ib = FakeIB(fills=[fill("e1.01", NOW, account="")],
                values=[value(tag, "1", account="") for tag in ("TotalCashValue", "SettledCash", "NetLiquidation")],
                details={4242: [SimpleNamespace(contract=Contract(conId=4242, symbol="LHX", secType="STK",
                                                                  currency="USD", primaryExchange="NYSE"),
                                                minTick=0.01)]})
    ib.accounts = [""] if read != "positions" else ["DU0000001"]
    r = reader(ib)
    call = {"executions": lambda: r.executions(OPEN), "contract": lambda: r.contract(4242)}.get(read, getattr(r, read))
    if read not in ("account", "executions"):
        call()  # reads before the value is spoilt
    spoil(ib)  # type: ignore[operator]
    with pytest.raises(t.BrokerDataError) as caught:
        call()
    assert type(caught.value) is t.BrokerDataError


def test_a_link_check_that_raises_is_a_broken_link() -> None:
    """P3-1 (mutant P8): a link check that raises never reads as up, for the reader and the writer alike."""
    def broken() -> bool:
        raise RuntimeError("link state unreadable")

    ib = FakeIB()
    with pytest.raises(ConnectionError):
        reader(ib, connected=broken).positions()
    result = writer(ib, connected=broken).place(intent())
    assert result == t.Refused(t.NOT_CONNECTED, NOW) and ib.sent == []
    ib2 = FakeIB()
    ib2.isConnected = broken  # type: ignore[method-assign]
    with pytest.raises(ConnectionError):
        reader(ib2).positions()


def test_two_managed_accounts_are_never_a_pick() -> None:
    """P3-1 (mutant R4): with the first account's values all present, two visible accounts still fail closed."""
    ib = FakeIB(accounts=["DU0000001", "DU0000002"],
                values=[value(tag, "1") for tag in ("TotalCashValue", "SettledCash", "NetLiquidation")],
                fills=[fill("e1.01", NOW)])
    r = reader(ib)
    for read in (r.account, r.positions, lambda: r.executions(OPEN)):
        with pytest.raises(t.BrokerDataError, match="2 accounts"):
            read()
    assert reader(FakeIB(values=ib.values)).account().cash == Decimal("1")  # one account: the same values read


def test_an_order_id_whose_send_raised_is_never_reused() -> None:
    """P3-5: ib_async keeps no trade when placeOrder raises, yet the request may have left with that order id."""
    ib = FakeIB(answer="raise")
    w = writer(ib)
    assert isinstance(w.place(entry()), t.Unknown) and ib.trades() == []
    result = w.place(intent(order_id=100))
    assert result == t.Refused(t.ORDER_ID_IN_USE, NOW) and ib.sent == []


@pytest.mark.parametrize("change", [
    dict(limit=Decimal("94.50")),  # a STP with a limit
    dict(trail=Decimal("2")),  # a STP with a trail
    dict(order_type=t.OrderType.MARKET_ON_OPEN, purpose=t.Purpose.EXIT, stop=None, limit=Decimal("94.50")),
    dict(order_type=t.OrderType.LIMIT, purpose=t.Purpose.EXIT, stop=Decimal("95"), limit=Decimal("99")),
])
def test_a_price_the_order_type_does_not_use_is_refused(change: dict[str, object]) -> None:
    """P3-6: never sent for IBKR to ignore or misread."""
    ib = FakeIB()
    result = writer(ib).place(intent(**change))
    assert result == t.Refused(t.UNSUPPORTED_ORDER, NOW) and ib.sent == []


def test_a_native_trail_that_got_past_order_intent_is_still_never_sent() -> None:
    """S11-P08 review, should-fix 3: ``OrderIntent`` refuses a TRAIL for every purpose, and the writer checks again.
    Without that check, this intent would go out as orderType TRAIL with no trailing amount."""
    ib = FakeIB()
    sneaked = intent(intent_id="velpaper-I007", leg="exit", purpose=t.Purpose.EXIT, oca_group=None,
                     order_type=t.OrderType.MARKET_ON_OPEN, stop=None, order_id=107)
    object.__setattr__(sneaked, "order_type", t.OrderType.TRAILING_STOP)  # past __post_init__, as a refactor might
    assert writer(ib).place(sneaked) == t.Refused(t.UNSUPPORTED_ORDER, NOW) and ib.sent == []


def test_an_intent_from_another_mode_is_refused(stop_working: tuple[FakeIB, IbkrWriter]) -> None:
    """P3-8: the writer knows its mode; risk checks it too."""
    ib, w = stop_working
    assert w.place(intent(intent_id="vellive-I001", order_id=102, mode="LIVE")) == t.Refused(t.MODE_MISMATCH, NOW)
    assert w.amend(amend_of(intent(), stop=Decimal("97"), mode="LIVE")) == t.Refused(t.MODE_MISMATCH, NOW)
    assert ib.sent == [("place", 101)]
    for bad in (Mode.LIVE_READ_ONLY, Mode.DEV, "PAPER", None):
        with pytest.raises(ValueError):
            writer(FakeIB(), mode=bad)
    with pytest.raises(ValueError, match="link state"):
        writer(FakeIB(), connected=None)


def test_the_contract_must_be_the_intents_security() -> None:
    """P3-8: ``VENUE:TICKER`` of the contract found by conId must be the intent's security id (risk's rule)."""
    for details in (replace(LHX, symbol="LHXW"), replace(LHX, primary_exchange="NASDAQ")):
        ib = FakeIB()
        result = writer(ib, contract_of=lambda c: details).place(intent())
        assert result == t.Refused(t.CONTRACT_MISMATCH, NOW) and ib.sent == []


def test_the_snapshot_records_which_tags_it_read() -> None:
    """P3-9: IBKR's tags measure different things, and which ones it reports is UNVERIFIED until S13-P12."""
    ib = FakeIB(values=[value("TotalCashValue", "1"), value("SettledCash", "2"), value("NetLiquidationByCurrency", "3"),
                        value("NetLiquidation", "4")])
    assert reader(ib).account().tags == (("cash", "TotalCashValue"), ("settled_cash", "SettledCash"),
                                         ("net_liquidation", "NetLiquidationByCurrency"))
    ib2 = FakeIB(values=[value("CashBalance", "1"), value("SettledCash", "2"), value("NetLiquidation", "4")])
    snap = reader(ib2).account()
    assert snap.tags == (("cash", "CashBalance"), ("settled_cash", "SettledCash"),
                         ("net_liquidation", "NetLiquidation"))
    assert snap.net_liquidation == Decimal("4")


def test_one_writer_per_connection_until_it_is_gone() -> None:
    """P3-4: a second writer over the same client would start with an empty duplicate-intent set."""
    import gc

    ib = FakeIB()
    first = writer(ib)
    with pytest.raises(ValueError, match="already has a writer"):
        writer(ib)
    del first
    gc.collect()
    assert isinstance(writer(ib), IbkrWriter)


# -- Kai's code review of the round-1 fixes -----------------------------------------------------------------------


def test_a_fill_entry_is_never_read_as_ibkrs_status() -> None:
    """ib_async's execDetails logs "Fill …" with the trade's local status, which is its own Cancelled mark after an
    informational code: the order filled, so never Rejected; a fill is IBKR working the order."""
    ib = FakeIB()
    answer_in_sleep(ib, lambda: ib.book[(21, 100)], ("Cancelled", "Error 10349, reqId 100: TIF set to DAY", 10349),
                    ("Cancelled", "Fill 50.0@100.25", 0))
    result = writer(ib).place(entry())
    assert isinstance(result, t.Unknown) and "10349" in result.detail
    ib2 = FakeIB()
    answer_in_sleep(ib2, lambda: ib2.book[(21, 100)], ("PendingSubmit", "Fill 50.0@100.25", 0))
    assert isinstance(writer(ib2).place(entry()), t.Acknowledged)  # a fill with no error: working (filled)


def test_ib_async_s_own_entries_after_a_cancel_are_no_answer() -> None:
    """The mark is taken after cancelOrder returns: its own local entry (here a Cancelled one, as ib_async writes for
    an untransmitted order) is never IBKR's answer."""
    ib = FakeIB()
    w = writer(ib)
    placed = w.place(intent())
    assert isinstance(placed, t.Acknowledged)
    original = ib.cancelOrder

    def local_cancel(order: Order, manualCancelOrderTime: str = "") -> object:
        trade = original(order)
        trade.log.append(type(trade.log[0])(NOW, "Cancelled"))  # ib_async's own guess, before IBKR answers
        return trade

    ib.cancelOrder = local_cancel  # type: ignore[method-assign]
    ib.answer = "silent"
    assert isinstance(w.cancel(placed.broker_ref), t.Unknown)


@pytest.mark.parametrize("status, kind, code", [("Cancelled", t.Acknowledged, None), ("Filled", t.Rejected, "FILLED")])
def test_ibkrs_own_report_on_a_cancel_stands_after_an_error(status: str, kind: type, code: str | None) -> None:
    """For a cancel, IBKR's own status after an error code is the answer: Cancelled is done, Filled is FILLED."""
    ib = FakeIB()
    w = writer(ib)
    placed = w.place(intent())
    assert isinstance(placed, t.Acknowledged)
    answer_in_sleep(ib, lambda: ib.book[(21, 101)], ("Cancelled", "Error 10148, reqId 101: cannot cancel", 10148),
                    (status, "", 0))
    result = w.cancel(placed.broker_ref)
    assert isinstance(result, kind) and getattr(result, "code", None) == code


def test_if_touched_orders_show_their_trigger_price() -> None:
    ib = FakeIB()
    manual(ib, 12, orderType="MIT", auxPrice=110.0)
    manual(ib, 13, orderType="LIT", lmtPrice=109.5, auxPrice=110.0)
    got = {o.broker_ref.order_id: (o.limit, o.stop) for o in reader(ib).open_orders()}
    assert got == {12: (None, Decimal("110.0")), 13: (Decimal("109.5"), Decimal("110.0"))}


def test_a_naive_since_is_the_callers_error_not_ibkrs_data() -> None:
    with pytest.raises(ValueError) as caught:
        reader(FakeIB()).executions(dt.datetime(2026, 10, 12, 14))
    assert type(caught.value) is ValueError


def test_only_the_entries_ibkrs_order_status_writes_are_statuses() -> None:
    """An entry ib_async writes itself (``"Modify"``, or any message but ``""``/``"Modified"``) carries the trade's
    local status: never read as IBKR's answer, even a working one."""
    ib = FakeIB()
    answer_in_sleep(ib, lambda: ib.book[(21, 101)], ("Submitted", "Modify", 0), ("PreSubmitted", "local note", 0))
    assert isinstance(writer(ib).place(intent()), t.Unknown)


# -- Juno's review, round 2 (S13-P04, 2026-11-15) -----------------------------------------------------------------


def reads_of(ib: FakeIB) -> list[int]:
    """Count the client's fresh reads of the open orders (the amend's guards, its confirmation, its R2-1 read)."""
    count, fresh = [0], ib.reqAllOpenOrders

    def counted() -> list[object]:
        count[0] += 1
        return fresh()

    ib.reqAllOpenOrders = counted  # type: ignore[method-assign]
    return count


@pytest.fixture
def stop_resting() -> tuple[FakeIB, IbkrWriter]:
    """A stop IBKR shows as PreSubmitted: an order type it simulates, waiting for its trigger (review R2-1)."""
    ib = FakeIB(works_as="PreSubmitted")
    w = writer(ib)
    assert isinstance(w.place(intent()), t.Acknowledged)
    assert ib.book[(21, 101)].orderStatus.status == "PreSubmitted"
    return ib, w


def test_the_fake_logs_ibkrs_status_as_ib_async_does(stop_resting: tuple[FakeIB, IbkrWriter]) -> None:
    """R2-1, the fake's side: ib_async's wrapper.orderStatus logs only a changed status field, or "Modified" for an
    unchanged Submitted right after the "Modify"; IBKR keeps a modified order's status."""
    ib, _ = stop_resting
    trade = ib.book[(21, 101)]
    before = len(trade.log)
    ib.reqAllOpenOrders()
    assert len(trade.log) == before  # an unchanged report logs nothing
    ib.placeOrder(trade.contract, replace(trade.order, auxPrice=97.0))  # price only, PreSubmitted
    ib.sleep(0)
    assert [(e.status, e.message) for e in trade.log[before:]] == [("PreSubmitted", "Modify")]
    ib.placeOrder(trade.contract, replace(trade.order, totalQuantity=30.0))  # the remaining count changes
    ib.sleep(0)
    assert [(e.status, e.message) for e in trade.log[before + 1:]] == [("PreSubmitted", "Modify"), ("PreSubmitted", "")]
    submitted = FakeIB()
    assert isinstance(writer(submitted).place(intent()), t.Acknowledged)
    other = submitted.book[(21, 101)]
    submitted.placeOrder(other.contract, replace(other.order, auxPrice=97.0))
    submitted.sleep(0)
    assert [(e.status, e.message) for e in other.log[-2:]] == [("Submitted", "Modify"), ("Submitted", "Modified")]


def test_a_price_only_amend_of_a_resting_stop_is_acknowledged_by_a_fresh_read(
        stop_resting: tuple[FakeIB, IbkrWriter]) -> None:
    """R2-1: IBKR applies the ratchet 95 -> 97 on a PreSubmitted stop and ib_async logs nothing after the "Modify". The
    wait ends with no code, so one fresh read decides: the one working stop, this order id, at the targets."""
    ib, w = stop_resting
    reads = reads_of(ib)
    result = w.amend(amend_of(intent(), stop=Decimal("97")))
    assert result == t.Acknowledged(t.BrokerRef("velpaper-I001", 101, 21, 9001), NOW)
    assert reads[0] == 2  # the guards' read and the R2-1 read
    trade = ib.book[(21, 101)]
    assert (trade.log[-1].status, trade.log[-1].message) == ("PreSubmitted", "Modify")  # no answer was logged
    assert trade.order.auxPrice == 97.0 and ib.sent == [("place", 101), ("modify", 101)]


def test_a_resting_stop_amended_in_quantity_is_acknowledged_from_its_status() -> None:
    """R2-1: a quantity amend changes ``remaining``, so ib_async logs IBKR's report and no fresh read is needed."""
    ib = FakeIB(works_as="PreSubmitted")
    w = writer(ib)
    assert isinstance(w.place(intent()), t.Acknowledged)
    reads = reads_of(ib)
    assert isinstance(w.amend(amend_of(intent(), stop=Decimal("97"), quantity=30)), t.Acknowledged)
    assert reads[0] == 1 and ib.sleeps == 2  # the guards' read; answered in the first wait step


@pytest.mark.parametrize("after", ["not_applied", "unreadable", "gone", "two_stops", "not_working", "other_id",
                                   "other_client", "late_code"])
def test_a_price_only_amend_stays_unknown_unless_the_fresh_read_shows_it_applied(
        stop_resting: tuple[FakeIB, IbkrWriter], after: str) -> None:
    """R2-1: the fresh read is `Acknowledged` only for exactly one working stop with this order id and client at the
    targets, and only if no code came; the old price, a failed read, no stop, two stops, a stop not yet working,
    another order id or client, or a code during the read keep `Unknown`."""
    ib, w = stop_resting
    trade = ib.book[(21, 101)]
    if after == "not_applied":
        ib.answer = "silent"  # IBKR never applies it: the read shows 95
    calls, fresh = [0], ib.reqAllOpenOrders

    def second_read() -> list[object]:
        calls[0] += 1
        trades = fresh()
        if calls[0] == 1 or after == "not_applied":
            return trades
        if after == "unreadable":
            raise TimeoutError("no answer")
        if after == "gone":
            return []
        if after == "two_stops":
            return [*trades, SimpleNamespace(contract=trade.contract, order=replace(trade.order, orderId=102),
                                             orderStatus=replace(trade.orderStatus))]
        if after == "not_working":
            return [SimpleNamespace(contract=trade.contract, order=trade.order,
                                    orderStatus=replace(trade.orderStatus, status="PendingSubmit"))]
        if after in ("other_id", "other_client"):
            change = dict(orderId=102) if after == "other_id" else dict(clientId=0)
            return [SimpleNamespace(contract=trade.contract, order=replace(trade.order, **change),
                                    orderStatus=trade.orderStatus)]
        trade.log.append(type(trade.log[0])(NOW, "Cancelled", "Error 201, reqId 101: late refusal", 201))
        return trades  # late_code: the stop reads at its targets, but a code came during the read

    ib.reqAllOpenOrders = second_read  # type: ignore[method-assign]
    result = w.amend(amend_of(intent(), stop=Decimal("97")))
    assert isinstance(result, t.Unknown) and calls[0] == 2
    assert "fresh read" in result.detail
    assert ("201" in result.detail) is (after == "late_code")


def test_a_code_in_the_wait_skips_the_fresh_read(stop_resting: tuple[FakeIB, IbkrWriter]) -> None:
    """R2-1: Unknown after any code, a warning included, even when the stop would read at its targets."""
    ib, w = stop_resting
    trade = ib.book[(21, 101)]

    def applied_with_a_warning() -> object:
        trade.order.auxPrice = 97.0
        return trade

    answer_in_sleep(ib, applied_with_a_warning, ("ValidationError", "Warning 399: placed at the open", 399))
    reads = reads_of(ib)
    result = w.amend(amend_of(intent(), stop=Decimal("97")))
    assert isinstance(result, t.Unknown) and "399" in result.detail
    assert reads[0] == 1  # the guards' read only


@pytest.mark.parametrize("status", ["ValidationError", "ApiUpdate"])
def test_an_order_ib_async_marks_active_still_works_its_shares(status: str) -> None:
    """R2-2: ib_async marks an order ValidationError after a warning (399 before the open) and the order is still
    live; read without a fresh status report it must not read as remaining=0 (reconciliation would see no shares
    under the stop, Invariant S)."""
    ib = FakeIB()
    assert isinstance(writer(ib).place(intent()), t.Acknowledged)
    trade = ib.book[(21, 101)]
    trade.orderStatus.status = status
    ib.reqAllOpenOrders = lambda: [trade]  # type: ignore[method-assign]  # no fresh orderStatus
    [order] = reader(ib).open_orders()
    assert (order.status, order.remaining) == (status, 50)


def test_still_open_holds_ib_async_s_active_states() -> None:
    """R2-2: ib_async 2.1.0's ``OrderStatus.ActiveStates``, written out (the pinned client checks it below)."""
    from velocity.broker import ibkr

    active = {"PendingSubmit", "ApiPending", "PreSubmitted", "Submitted", "ValidationError", "ApiUpdate"}
    assert active <= ibkr.STILL_OPEN
    assert not {"Filled", "Cancelled", "ApiCancelled", "Inactive"} & ibkr.STILL_OPEN


@pytest.mark.parametrize("code", [103, 110, 200, 201, 202, 203])
def test_each_refusal_code_with_no_working_status_is_rejected(code: int) -> None:
    """R2-3 (A8-A10): every code in REFUSALS rejects a new order when no working status follows in the wait (ib_async
    logs a new order's 110 as an error, not a warning, while it is PendingSubmit)."""
    from velocity.broker import ibkr

    assert ibkr.REFUSALS == {103, 110, 200, 201, 202, 203}  # ARCHITECTURE §4.2's list
    ib = FakeIB()
    answer_in_sleep(ib, lambda: ib.book[(21, 101)], ("Cancelled", f"Error {code}, reqId 101: refused", code))
    result = writer(ib).place(intent())
    assert isinstance(result, t.Rejected) and result.code == str(code)


@pytest.mark.parametrize("code", [161, 10147, 10349])
def test_a_code_outside_the_refusals_is_unknown(code: int) -> None:
    ib = FakeIB()
    answer_in_sleep(ib, lambda: ib.book[(21, 101)], ("Cancelled", f"Error {code}, reqId 101: not a refusal", code))
    result = writer(ib).place(intent())
    assert isinstance(result, t.Unknown) and str(code) in result.detail


@pytest.mark.parametrize("status", ["Cancelled", "ApiCancelled"])
def test_ibkr_cancelling_a_new_order_with_no_code_is_rejected(status: str) -> None:
    """R2-3 (A11): IBKR's own status report says the new order is not worked, with no code before it."""
    ib = FakeIB()
    answer_in_sleep(ib, lambda: ib.book[(21, 101)], (status, "", 0))
    result = writer(ib).place(intent())
    assert isinstance(result, t.Rejected) and result.code == status


@pytest.mark.parametrize("working", ["PreSubmitted", "Submitted"])
def test_a_warning_then_a_working_status_is_acknowledged(working: str) -> None:
    """R2-3 (A12): a warning (logged under ValidationError) is not an error; IBKR's working status after it stands."""
    ib = FakeIB()
    answer_in_sleep(ib, lambda: ib.book[(21, 101)], ("ValidationError", "Warning 399: placed at the open", 399),
                    (working, "", 0))
    assert isinstance(writer(ib).place(intent()), t.Acknowledged)


def test_a_working_status_with_the_old_quantity_is_not_the_amend_applied(
        stop_working: tuple[FakeIB, IbkrWriter]) -> None:
    """R2-3 (A13): the amend's targets are the stop **and** the quantity. IBKR's echo shows 97 but still 50 shares
    (the 30 was not applied): not Acknowledged from that status, nor from the fresh read."""
    ib, w = stop_working
    trade = ib.book[(21, 101)]

    def price_only() -> object:
        trade.order.auxPrice = 97.0
        return trade

    answer_in_sleep(ib, price_only, ("Submitted", "", 0))
    result = w.amend(amend_of(intent(), stop=Decimal("97"), quantity=30))
    assert isinstance(result, t.Unknown)
    assert (trade.order.auxPrice, trade.order.totalQuantity) == (97.0, 50.0)


def test_the_writer_cannot_be_changed_after_its_checks() -> None:
    """R2-7: the checks in __post_init__ (loopback, mode, one writer per client) hold for the writer's life."""
    ib = FakeIB()
    w = writer(ib)
    for name, value in (("ib", FakeIB(host="10.0.0.238")), ("mode", Mode.LIVE), ("client_id", 31),
                        ("connected", lambda: True), ("contract_of", lambda c: LHX), ("api", None), ("wait_steps", 0),
                        ("_gateway", ("10.0.0.238", 4002))):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(w, name, value)
    assert isinstance(w.place(intent()), t.Acknowledged) and w.place(intent()).code == t.DUPLICATE_INTENT


@pytest.mark.parametrize("moved", [dict(host="10.0.0.238"), dict(host="127.0.0.2"), dict(port=4001),
                                   dict(host=None, port=None)])
def test_a_client_on_another_gateway_sends_nothing(stop_working: tuple[FakeIB, IbkrWriter],
                                                   moved: dict[str, object]) -> None:
    """R2-7: ib_async keeps the last host and port after a disconnect and connectAsync sets them anew; every send
    checks them against the ones the writer was built (and the wiring checked) with."""
    ib, w = stop_working
    seen = (ib.client.host, ib.client.port)
    for name, value in moved.items():
        setattr(ib.client, name, value)
    refused = t.Refused(t.NOT_CONNECTED, NOW)
    assert w.place(entry()) == refused
    assert w.cancel(t.BrokerRef("velpaper-I001", 101, 21)) == refused
    assert w.amend(amend_of(intent(), stop=Decimal("97"))) == refused
    assert ib.sent == [("place", 101)]
    ib.client.host, ib.client.port = seen
    assert isinstance(w.place(entry()), t.Acknowledged)  # back on the checked Gateway


# -- ib_async's own wrapper (where installed; CI's last step) -----------------------------------------------------


def _ib_async_gateway(ib_async: object, works_as: str, applies: bool) -> object:
    """ib_async's own ``IB`` with no socket: the client's sends are recorded, and IBKR's answers are scripted as calls
    into the real ``Wrapper.openOrder`` and ``Wrapper.orderStatus``, so ``Trade.log`` is written by ib_async's code."""
    import copy

    ib = ib_async.IB()  # type: ignore[attr-defined]
    ib.client.host, ib.client.port, ib.client.clientId = "127.0.0.1", 4002, 21
    ib.wrapper.clientId = 21
    sent: list[object] = []
    ib.client.placeOrder = lambda order_id, contract, order: sent.append(copy.copy(order))
    ib.isConnected = lambda: True

    def ibkr_says(trade: object, order: object) -> None:
        state = ib_async.OrderState(status=works_as)  # type: ignore[attr-defined]
        ib.wrapper.openOrder(order.orderId, trade.contract, order, state)  # type: ignore[attr-defined]
        ib.wrapper.orderStatus(order.orderId, works_as, 0.0, order.totalQuantity, 0.0, 9001, 0, 0.0, 21, "")

    def sleep(seconds: float = 0) -> None:
        while sent:
            order = sent.pop(0)
            if applies or not ib.wrapper.trades[(21, order.orderId)].log[-1].message == "Modify":
                echo = copy.copy(order)
                echo.permId = 9001
                ibkr_says(ib.wrapper.trades[(21, order.orderId)], echo)

    def all_open() -> list[object]:
        trades = list(ib.wrapper.trades.values())
        for trade in trades:
            ibkr_says(trade, copy.copy(trade.order))  # IBKR's echo of what it holds
        return trades

    ib.sleep, ib.reqAllOpenOrders = sleep, all_open
    return ib


@pytest.mark.parametrize("works_as, applies, kind", [
    ("PreSubmitted", True, t.Acknowledged), ("Submitted", True, t.Acknowledged),
    ("PreSubmitted", False, t.Unknown), ("Submitted", False, t.Unknown),
])
def test_ib_async_s_own_classes_answer_a_price_only_amend(works_as: str, applies: bool, kind: type) -> None:
    """R2-1 over ib_async 2.1.0's own wrapper: IBKR applies (or ignores) a ratchet 95 -> 97. A PreSubmitted stop gets
    no log entry for it, so only the fresh read can acknowledge it; a Submitted one gets ib_async's "Modified"."""
    ib_async = pytest.importorskip("ib_async")
    ib = _ib_async_gateway(ib_async, works_as, applies)
    w = writer(ib, api=ib_async)  # type: ignore[arg-type]
    assert isinstance(w.place(intent()), t.Acknowledged)
    result = w.amend(amend_of(intent(), stop=Decimal("97")))
    assert isinstance(result, kind)
    trade = ib.wrapper.trades[(21, 101)]  # type: ignore[attr-defined]
    assert trade.order.auxPrice == (97.0 if applies else 95.0)
    if works_as == "PreSubmitted":
        assert (trade.log[-1].status, trade.log[-1].message) == ("PreSubmitted", "Modify")  # ib_async logged nothing


def test_ib_async_s_own_classes_active_states_are_still_open() -> None:
    """R2-2 against the pinned client's own list."""
    ib_async = pytest.importorskip("ib_async")
    from velocity.broker import ibkr

    assert ib_async.OrderStatus.ActiveStates <= ibkr.STILL_OPEN
    assert not ib_async.OrderStatus.DoneStates & ibkr.STILL_OPEN


def test_a_modified_entry_with_the_old_price_is_not_acknowledged() -> None:
    """R3-1: ib_async's "Modified" only means an unchanged Submitted status followed the modify; the stop must be at
    the amend's targets before the writer says Acknowledged."""
    ib = FakeIB()
    w = writer(ib)
    assert isinstance(w.place(intent()), t.Acknowledged)
    answer_in_sleep(ib, lambda: ib.book[(21, 101)], ("Submitted", "Modified", 0))  # stop still at 95
    result = w.amend(amend_of(intent(), stop=Decimal("97")))
    assert isinstance(result, t.Unknown) and ib.book[(21, 101)].order.auxPrice == 95.0
