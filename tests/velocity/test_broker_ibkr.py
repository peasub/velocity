"""IbkrReader and IbkrWriter against a fake ib_async client (S13-P04; ARCHITECTURE §4.2; ADR-016 rules 2, 5, 6;
ADR-017 rules 4, 6, 7, 8). Nothing here opens a connection; every account id is made up (ADR-002 rule 7)."""

from __future__ import annotations

import dataclasses
import datetime as dt
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fake_ib import API, Contract, FakeIB, Order

from velocity.broker import types as t
from velocity.broker.ibkr import IbkrReader, IbkrWriter
from velocity.broker.reader import BrokerReader
from velocity.broker.writer import BrokerWriter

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


def writer(ib: FakeIB, **kw: object) -> IbkrWriter:
    return IbkrWriter(ib, 21, contract_of=lambda c: LHX if c == 4242 else None, now=lambda: NOW, api=API,
                      wait_steps=4, **kw)  # type: ignore[arg-type]


def reader(ib: FakeIB) -> IbkrReader:
    return IbkrReader(ib, now=lambda: NOW, session_start=lambda: OPEN, api=API)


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
    w = IbkrWriter(ib, 21, contract_of=lambda c: details, now=lambda: NOW, api=API)
    result = w.place(intent())
    assert isinstance(result, t.Refused) and result.code == t.CONTRACT_MISMATCH and ib.sent == []


def test_a_failed_contract_lookup_refuses() -> None:
    def lookup(con_id: int) -> t.ContractDetails:
        raise TimeoutError("no answer")

    ib = FakeIB()
    result = IbkrWriter(ib, 21, contract_of=lookup, now=lambda: NOW, api=API).place(intent())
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
            IbkrWriter(FakeIB(), bad, contract_of=lambda c: LHX, now=lambda: NOW, api=API)  # type: ignore[arg-type]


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


@pytest.mark.parametrize("answer, kind", [("reject", t.Rejected), ("silent", t.Unknown), ("raise", t.Unknown)])
def test_cancel_outcomes(answer: str, kind: type) -> None:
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


# -- ib_async's own classes (where installed) ---------------------------------------------------------------------


def test_the_orders_build_with_ib_async_s_own_classes() -> None:
    """A misspelt field passes the fake but fails here (ib_async's Order and Contract are dataclasses). Runs where
    ib_async is installed (the operator's Mac); CI does not install it (ADR-015, S13-P04)."""
    ib_async = pytest.importorskip("ib_async")
    w = IbkrWriter(FakeIB(), 21, contract_of=lambda c: LHX, now=lambda: NOW, api=ib_async)
    for i in (intent(), entry(), intent(intent_id="velpaper-I005", leg="exit", purpose=t.Purpose.EXIT,
                                      order_type=t.OrderType.MARKET_ON_OPEN, stop=None, order_id=105),
              intent(intent_id="velpaper-I006", purpose=t.Purpose.EXIT, order_type=t.OrderType.TRAILING_STOP, stop=None,
                     trail=Decimal("3.5"), order_id=106)):
        contract, order = w._build(i)
        assert type(order) is ib_async.Order and type(contract) is ib_async.Contract
        assert order.orderRef == i.intent_id and order.outsideRth is False and order.transmit is True
    fake_fields = {f.name for f in dataclasses.fields(Order)} | {f.name for f in dataclasses.fields(Contract)}
    real = ({f.name for f in dataclasses.fields(ib_async.Order)}
            | {f.name for f in dataclasses.fields(ib_async.Contract)})
    assert fake_fields <= real  # the fake speaks ib_async's names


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
    """After a rejected amend ib_async marks the trade Cancelled with error 201 while IBKR keeps the stop. A cancel
    then must not read that old entry: neither Rejected('201') nor Acknowledged from the stale status."""
    ib = FakeIB()
    w = writer(ib)
    placed = w.place(intent())
    assert isinstance(placed, t.Acknowledged)
    ib.answer = "reject"
    assert isinstance(w.amend(amend_of(intent(), stop=Decimal("97"))), t.Rejected)
    result = w.cancel(placed.broker_ref)
    assert isinstance(result, t.Unknown)  # IBKR's answer is not visible on a trade ib_async marks done
    assert ib.book[(21, 101)].live == "Cancelled"  # the cancel did reach IBKR: reconciliation will see it


def test_an_order_held_inactive_is_unknown_not_rejected() -> None:
    """IBKR uses Inactive for orders it holds too: never "nothing is working" without an error."""
    result = writer(FakeIB(answer="inactive")).place(intent())
    assert isinstance(result, t.Unknown)


def test_a_202_after_a_modify_is_unknown() -> None:
    ib = FakeIB()
    w = writer(ib)
    assert isinstance(w.place(intent()), t.Acknowledged)
    trade = ib.book[(21, 101)]
    w.ib.placeOrder = lambda c, o: (trade.log.append(type(trade.log[0])(NOW, "Cancelled", "Error 202: canceled", 202))
                                    or trade)  # type: ignore[method-assign]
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
    r = IbkrReader(ib, now=lambda: NOW, session_start=lambda: OPEN, connected=lambda: link[0], api=API)
    assert r.account().cash == Decimal("1")
    link[0] = False
    for read in (r.account, r.positions, r.open_orders, r.completed_orders, lambda: r.executions(OPEN),
                 lambda: r.contract(4242)):
        with pytest.raises(ConnectionError):
            read()
    ib.connected, link[0] = False, True
    assert r.account().cash == Decimal("1")  # the injected link state wins over the client's own
    with pytest.raises(ConnectionError):
        reader(ib).account()  # without one, the client's isConnected()
