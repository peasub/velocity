"""The BrokerReader seam and its fake (S13-P04; ARCHITECTURE §4.1, §4.2; ADR-016 rules 2 and 6).

Every account id here is made up (ADR-002 rule 7). Nothing opens a connection.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from decimal import Decimal

import pytest

from velocity.broker import types as t
from velocity.broker.fake import FAKE_PAPER_ACCOUNT, FakeAccount, FakeReader, FakeWriter
from velocity.broker.reader import BrokerReader
from velocity.reporting.redact import mask_account
from velocity.risk import account as risk_account
from velocity.config import loader

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 10, 12, 15, 0, tzinfo=UTC)
OPEN = dt.datetime(2026, 10, 12, 13, 30, tzinfo=UTC)


def stop(**kw: object) -> t.OrderIntent:
    base: dict[str, object] = dict(
        intent_id="velpaper-I001", approval_id="A1", decision_id="D1", leg="stop", purpose=t.Purpose.PROTECTIVE,
        con_id=4242, security_id="NYSE:LHX", side=t.Side.SELL, quantity=50, order_type=t.OrderType.STOP,
        tif=t.TimeInForce.GTC, valid_for_session=dt.date(2026, 10, 13), mode="PAPER", client_id=21,
        order_id=101, stop=Decimal("95.00"))
    base.update(kw)
    return t.OrderIntent(**base)  # type: ignore[arg-type]


def execution(exec_id: str = "0000e1.01", at: dt.datetime = NOW, **kw: object) -> t.Execution:
    base: dict[str, object] = dict(exec_id=exec_id, order_ref="velpaper-I000",
                                   broker_ref=t.BrokerRef("velpaper-I000", 100, 21),
                                   con_id=4242, side="BOT", quantity=50, price=Decimal("100.10"), currency="USD",
                                   executed_at=at, known_at=at, source="API")
    base.update(kw)
    return t.Execution(**base)  # type: ignore[arg-type]


@pytest.fixture
def book() -> FakeAccount:
    account = FakeAccount(positions={4242: ("LHX", 50, Decimal("100.10"))})
    account.contracts[4242] = t.ContractDetails(4242, "LHX", "STK", "USD", "NYSE", Decimal("0.01"), NOW)
    return account


def test_fake_reader_is_a_broker_reader_and_has_no_order_method(book: FakeAccount) -> None:
    reader: BrokerReader = FakeReader(book, now=lambda: NOW)
    for name in ("account", "positions", "open_orders", "completed_orders", "executions", "contract"):
        assert callable(getattr(reader, name))
    for name in ("place", "cancel", "amend", "placeOrder", "cancelOrder"):
        assert not hasattr(reader, name)  # a read-only wiring holds nothing that can send (ADR-016 rule 2)


def test_reader_and_writer_share_one_account(book: FakeAccount) -> None:
    writer, reader = FakeWriter(book, 21), FakeReader(book, now=lambda: NOW)
    placed = writer.place(stop())
    assert isinstance(placed, t.Acknowledged)
    [order] = reader.open_orders()
    assert (order.order_ref, order.broker_ref, order.side, order.order_type, order.stop) == (
        "velpaper-I001", placed.broker_ref, "SELL", "STP", Decimal("95.00"))
    assert (order.quantity, order.filled, order.remaining, order.status) == (50, 0, 50, "Submitted")
    assert reader.completed_orders() == []
    assert isinstance(writer.cancel(placed.broker_ref), t.Acknowledged)
    assert reader.open_orders() == []
    [done] = reader.completed_orders()
    assert done.status == "Cancelled" and done.remaining == 0


def test_open_orders_show_every_client(book: FakeAccount) -> None:
    FakeWriter(book, 21).place(stop())
    FakeWriter(book, 31).place(stop(intent_id="velpaper-I002", client_id=31, order_id=5))
    assert sorted(o.broker_ref.client_id for o in FakeReader(book).open_orders()) == [21, 31]


def test_account_snapshot_masks_the_id(book: FakeAccount) -> None:
    snap = FakeReader(book, now=lambda: NOW).account()
    assert snap.account_id == FAKE_PAPER_ACCOUNT and snap.kind == "PAPER"
    assert FAKE_PAPER_ACCOUNT not in repr(snap) and snap.masked == mask_account(FAKE_PAPER_ACCOUNT)
    assert (snap.cash, snap.settled_cash, snap.as_of) == (Decimal("1000.00"), Decimal("1000.00"), NOW)


@pytest.mark.parametrize("account_id, kind", [("DU0000001", "PAPER"), ("U0000001", "LIVE"), ("DF0000001", None),
                                              ("F0000001", None), ("DU0000001 ", None), ("", None), (None, None)])
def test_account_kind_fails_closed_like_risk(account_id: object, kind: str | None) -> None:
    assert t.account_kind(account_id) == kind == risk_account.account_kind(account_id)


def test_the_account_patterns_are_one() -> None:
    assert t.ACCOUNT_ID.pattern == risk_account.ACCOUNT_ID.pattern == loader.ACCOUNT_ID.pattern


def test_positions_and_contract(book: FakeAccount) -> None:
    reader = FakeReader(book, now=lambda: NOW)
    [pos] = reader.positions()
    assert (pos.con_id, pos.symbol, pos.quantity, pos.average_cost, pos.as_of) == (
        4242, "LHX", 50, Decimal("100.10"), NOW)
    details = reader.contract(4242)
    assert details is not None and details.min_tick == Decimal("0.01")
    assert reader.contract(1) is None


def test_executions_today_only(book: FakeAccount) -> None:
    """ADR-016 rule 6: a window before today's session start raises; it never reads as "no executions"."""
    book.executions.append(execution())
    reader = FakeReader(book, now=lambda: NOW, session_start=lambda: OPEN)
    assert [e.exec_id for e in reader.executions(OPEN)] == ["0000e1.01"]
    assert reader.executions(NOW + dt.timedelta(seconds=1)) == []
    with pytest.raises(t.OutsideApiWindow):
        reader.executions(OPEN - dt.timedelta(microseconds=1))
    with pytest.raises(ValueError):
        reader.executions(dt.datetime(2026, 10, 12, 14, 0))  # naive: refused (ADR-008)


def test_no_link_no_answer(book: FakeAccount) -> None:
    book.link_up = False
    reader = FakeReader(book)
    for read in (reader.account, reader.positions, reader.open_orders, reader.completed_orders,
                 lambda: reader.executions(OPEN), lambda: reader.contract(4242)):
        with pytest.raises(ConnectionError):
            read()


@pytest.mark.parametrize("bad", [
    dict(quantity=0), dict(quantity=1.0), dict(price=Decimal("0")), dict(price=100.1), dict(price=Decimal("NaN")),
    dict(commission=0.5), dict(source="TWS"), dict(executed_at=dt.datetime(2026, 10, 12, 15)), dict(exec_id=""),
])
def test_execution_refuses_bad_values(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        execution(**bad)


def test_commission_may_arrive_later() -> None:
    assert execution().commission is None  # pending, never zero (S13-P10)


def test_read_records_refuse_naive_times_and_floats() -> None:
    with pytest.raises(ValueError):
        t.AccountSnapshot("DU0000001", "USD", Decimal("1"), Decimal("1"), Decimal("1"), dt.datetime(2026, 10, 12))
    with pytest.raises(ValueError):
        t.AccountSnapshot("DU0000001", "USD", 1.0, Decimal("1"), Decimal("1"), NOW)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        t.BrokerPosition(4242, "LHX", 50.0, Decimal("1"), NOW)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        t.ContractDetails(4242, "LHX", "STK", "USD", "NYSE", Decimal("0"), NOW)
    with pytest.raises(ValueError):
        t.BrokerOrder("", t.BrokerRef("", 0, 0), 4242, "SELL", "STP", 10, 0, 10, "Submitted", NOW, stop=Decimal("-1"))
    toronto = dt.timezone(dt.timedelta(hours=-4))
    assert t.BrokerPosition(4242, "LHX", -5, Decimal("1"), NOW.astimezone(toronto)).as_of.tzinfo is UTC  # a short shows


def test_the_fake_reports_ibkr_s_order_types_and_one_open_rule(book: FakeAccount) -> None:
    """Review (S13-P04): the fake reads an order as IbkrReader does (a market-on-open is IBKR's MKT), and an order
    the reader lists as open is one the fake writer can amend and cancel."""
    writer = FakeWriter(book, 21)
    exit_ = stop(intent_id="velpaper-I005", leg="exit", purpose=t.Purpose.EXIT, order_type=t.OrderType.MARKET_ON_OPEN,
                 stop=None, order_id=100)
    assert isinstance(writer.place(exit_), t.Acknowledged)
    assert [o.order_type for o in FakeReader(book).open_orders()] == ["MKT"]
    placed = writer.place(stop())
    assert isinstance(placed, t.Acknowledged)
    perm = placed.broker_ref.perm_id
    book.orders[perm] = replace(book.orders[perm], status="PreSubmitted")  # IBKR's usual status for a held stop
    assert placed.broker_ref in [o.broker_ref for o in FakeReader(book).open_orders()]
    amend = replace(stop(), intent_id="velpaper-I006", leg="stop-amend", amends="velpaper-I001",
                    from_stop=Decimal("95.00"), from_quantity=50, stop=Decimal("96.00"))
    assert isinstance(writer.amend(amend), t.Acknowledged)
    assert isinstance(writer.cancel(placed.broker_ref), t.Acknowledged)


def test_the_fake_shows_each_orders_oca_group(book: FakeAccount) -> None:
    """S14-P03 K3 (P3-7): an order keeps its intent's ``oca_group``, and ``FakeReader`` shows it as IBKR's
    ``ocaGroup`` (None for no group), open and completed alike."""
    writer = FakeWriter(book, 21)
    grouped = writer.place(stop(oca_group="velpaper-4242-1"))
    loose = writer.place(stop(intent_id="velpaper-I005", leg="exit", purpose=t.Purpose.EXIT,
                              order_type=t.OrderType.LIMIT, stop=None, limit=Decimal("120"), order_id=102))
    assert isinstance(grouped, t.Acknowledged) and isinstance(loose, t.Acknowledged)
    assert {o.order_ref: o.oca_group for o in FakeReader(book).open_orders()} == {
        "velpaper-I001": "velpaper-4242-1", "velpaper-I005": None}
    writer.cancel(grouped.broker_ref)
    assert [(o.order_ref, o.oca_group) for o in FakeReader(book).completed_orders()] == [
        ("velpaper-I001", "velpaper-4242-1")]


def test_an_order_record_names_no_group_as_none_never_as_empty_text() -> None:
    order = t.BrokerOrder("", t.BrokerRef("", 7, 0), 4242, "SELL", "LMT", 10, 0, 10, "Submitted", NOW,
                          limit=Decimal("120"))
    assert order.oca_group is None and replace(order, oca_group="G1").oca_group == "G1"
    for bad in ("", 5, b"G1"):
        with pytest.raises(ValueError, match="oca_group"):
            replace(order, oca_group=bad)


def test_commission_and_its_currency_come_together() -> None:
    assert execution(commission=Decimal("1"), commission_currency="CAD").commission_currency == "CAD"
    for bad in (dict(commission=Decimal("1")), dict(commission_currency="USD")):
        with pytest.raises(ValueError):
            execution(**bad)
