"""The BrokerWriter contract on the in-memory fake (S04-P09; ARCHITECTURE §4.2, §5; ADR-017 rule 6, ADR-018)."""

from __future__ import annotations

import ast
import datetime as dt
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from velocity.broker import types as t
from velocity.broker.fake import FakeAccount, FakeWriter
from velocity.broker.writer import BrokerWriter
from velocity.engine.fills import Kind

CLIENT = 21  # config/paper.toml


def intent(**kw: object) -> t.OrderIntent:
    base: dict[str, object] = dict(
        intent_id="velpaper-I001", approval_id="A1", decision_id="D1", leg="stop", purpose=t.Purpose.PROTECTIVE,
        con_id=4242, security_id="NYSE:LHX", side=t.Side.SELL, quantity=50, order_type=t.OrderType.STOP,
        tif=t.TimeInForce.GTC, valid_for_session=dt.date(2026, 10, 13), mode="PAPER", client_id=CLIENT,
        order_id=101, stop=Decimal("95.00"))
    base.update(kw)
    return t.OrderIntent(**base)  # type: ignore[arg-type]


def amend_of(target: t.OrderIntent, **kw: object) -> t.OrderIntent:
    """An amend of `target`, computed from its values as working now (from_stop, from_quantity)."""
    fields: dict[str, object] = dict(intent_id="velpaper-I002", leg="stop-amend", amends=target.intent_id,
                                     from_stop=target.stop, from_quantity=target.quantity)
    fields.update(kw)
    return replace(target, **fields)  # type: ignore[arg-type]


@pytest.fixture
def broker() -> tuple[FakeAccount, FakeWriter]:
    account = FakeAccount()
    return account, FakeWriter(account, CLIENT)


def test_fake_is_a_broker_writer(broker: tuple[FakeAccount, FakeWriter]) -> None:
    writer: BrokerWriter = broker[1]  # static check under mypy; runtime: the methods exist
    assert callable(writer.place) and callable(writer.cancel) and callable(writer.amend)


def test_order_types_are_the_engine_set() -> None:  # review P04-12
    assert {k.value for k in t.OrderType} == {k.value for k in Kind}


@pytest.mark.parametrize("bad", [
    dict(route="TSE"), dict(currency="CAD"), dict(sec_type="CASH"), dict(client_id=17), dict(client_id=0),
    dict(quantity=0), dict(quantity=True), dict(stop=None), dict(stop=Decimal("NaN")), dict(stop=95.0),
    dict(order_type=t.OrderType.LIMIT, limit=Decimal("1")),  # protective must be a STP
    dict(side=t.Side.BUY), dict(intent_id=""),
])
def test_intent_refuses_bad_values(bad: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        intent(**bad)


def test_only_a_protective_stop_can_be_amended() -> None:
    with pytest.raises(ValueError):
        intent(purpose=t.Purpose.EXIT, order_type=t.OrderType.MARKET_ON_OPEN, stop=None, amends="velpaper-I001")


def test_place_once_then_refuse_the_same_id(broker: tuple[FakeAccount, FakeWriter]) -> None:
    account, writer = broker
    first = writer.place(intent())
    assert isinstance(first, t.Acknowledged) and first.broker_ref.order_ref == "velpaper-I001"
    again = writer.place(intent())
    assert isinstance(again, t.Refused) and again.code == t.DUPLICATE_INTENT
    assert len(account.working()) == 1


def test_lost_reply_still_counts_as_sent(broker: tuple[FakeAccount, FakeWriter]) -> None:
    """Review P04-1: the order reached IBKR but the reply was lost. The result is Unknown, and a second place of
    the same id is refused, so a retry cannot double the order."""
    account, writer = broker
    writer.next_outcome = "lost_after_send"
    assert isinstance(writer.place(intent()), t.Unknown)
    assert len(account.working()) == 1
    assert isinstance(writer.place(intent()), t.Refused)
    assert len(account.working()) == 1


def test_lost_before_send_is_also_unknown(broker: tuple[FakeAccount, FakeWriter]) -> None:
    account, writer = broker
    writer.next_outcome = "lost_before_send"
    assert isinstance(writer.place(intent()), t.Unknown)  # absent, but only reconciliation may say so
    assert account.working() == []


def test_no_send_without_the_ibkr_link(broker: tuple[FakeAccount, FakeWriter]) -> None:  # review P04-9
    account, writer = broker
    account.link_up = False
    result = writer.place(intent())
    assert isinstance(result, t.Refused) and result.code == t.NOT_CONNECTED
    assert account.events == []
    account.link_up = True
    assert isinstance(writer.place(intent()), t.Acknowledged)  # refused means nothing was sent


def test_a_second_process_can_duplicate_an_order_ref() -> None:
    """Why ARCHITECTURE §5.1 rule 4 needs the single-instance lock: IBKR accepts two orders with one orderRef."""
    account = FakeAccount()
    FakeWriter(account, CLIENT).place(intent())
    FakeWriter(account, CLIENT).place(intent(order_id=102))
    refs = [o.order_ref for o in account.working()]
    assert refs == ["velpaper-I001", "velpaper-I001"]  # reconciliation class DUPLICATE


def test_order_ids_must_increase(broker: tuple[FakeAccount, FakeWriter]) -> None:
    _, writer = broker
    writer.place(intent())
    result = writer.place(intent(intent_id="velpaper-I009", order_id=101))
    assert isinstance(result, t.Rejected) and result.code == "103"


def test_amend_raises_the_same_order_and_never_cancels(broker: tuple[FakeAccount, FakeWriter]) -> None:
    account, writer = broker
    placed = writer.place(intent())
    assert isinstance(placed, t.Acknowledged)
    result = writer.amend(amend_of(intent(), stop=Decimal("97.50")))
    assert isinstance(result, t.Acknowledged)
    assert result.broker_ref == placed.broker_ref  # same orderRef, order id, client id and permId
    [stop] = account.working(4242)
    assert stop.stop == Decimal("97.50") and stop.quantity == 50
    assert [kind for kind, _ in account.events] == ["place", "modify"]  # no cancel, never two stops


def test_amend_may_resize_the_stop_to_the_shares_held(broker: tuple[FakeAccount, FakeWriter]) -> None:
    account, writer = broker
    writer.place(intent())
    assert isinstance(writer.amend(amend_of(intent(), quantity=30)), t.Acknowledged)  # TRIM of 20 (ADR-018)
    assert account.working(4242)[0].quantity == 30


def test_amend_never_loosens(broker: tuple[FakeAccount, FakeWriter]) -> None:
    account, writer = broker
    writer.place(intent())
    result = writer.amend(amend_of(intent(), stop=Decimal("94.99")))
    assert isinstance(result, t.Refused) and result.code == t.WOULD_LOOSEN
    assert account.working(4242)[0].stop == Decimal("95.00")


def test_amend_only_from_the_client_that_placed_it(broker: tuple[FakeAccount, FakeWriter]) -> None:
    """Review P04-6: after a restart under another client id the stop cannot be modified; the writer refuses
    rather than cancel-and-replace."""
    account, writer = broker
    writer.place(intent())
    other = FakeWriter(account, 31)
    result = other.amend(amend_of(intent(client_id=31), stop=Decimal("97")))
    assert isinstance(result, t.Refused) and result.code == t.CLIENT_ID_MISMATCH
    assert account.working(4242)[0].stop == Decimal("95.00")
    assert [kind for kind, _ in account.events] == ["place"]


def test_amend_needs_a_working_stop_target(broker: tuple[FakeAccount, FakeWriter]) -> None:
    _, writer = broker
    result = writer.amend(amend_of(intent()))
    assert isinstance(result, t.Refused) and result.code == t.AMEND_TARGET_UNKNOWN
    writer.place(intent())
    wrong_id = writer.amend(amend_of(intent(), order_id=999))
    assert isinstance(wrong_id, t.Refused) and wrong_id.code == t.AMEND_TARGET_UNKNOWN


def test_place_and_amend_do_not_substitute(broker: tuple[FakeAccount, FakeWriter]) -> None:
    _, writer = broker
    by_place = writer.place(amend_of(intent()))
    assert isinstance(by_place, t.Refused) and by_place.code == t.IS_AN_AMEND
    by_amend = writer.amend(intent())
    assert isinstance(by_amend, t.Refused) and by_amend.code == t.NOT_AN_AMEND


def test_an_amend_must_carry_its_from_values() -> None:
    with pytest.raises(ValueError):
        intent(amends="velpaper-I001")  # no from_stop / from_quantity
    with pytest.raises(ValueError):
        intent(amends="velpaper-I001", from_stop=Decimal("95"), from_quantity=0)
    with pytest.raises(ValueError):
        intent(from_stop=Decimal("95"), from_quantity=50)  # a new order carries no from-values


@pytest.mark.parametrize("outcome", ["reject", "lost_before_send"])
def test_a_failed_amend_leaves_the_old_stop_working(broker: tuple[FakeAccount, FakeWriter], outcome: str) -> None:
    account, writer = broker
    writer.place(intent())
    writer.next_outcome = outcome  # type: ignore[assignment]
    result = writer.amend(amend_of(intent(), stop=Decimal("97")))
    assert isinstance(result, (t.Rejected, t.Unknown))
    [stop] = account.working(4242)
    assert stop.stop == Decimal("95.00") and stop.status == "Submitted"


def test_an_unknown_amend_may_be_sent_again(broker: tuple[FakeAccount, FakeWriter]) -> None:
    """ADR-017 rule 6: unlike place, the same amend may be re-sent at once after an `Unknown`: the working stop
    equals either its from-values or its targets, so the compare-and-set accepts it (nothing changed between)."""
    account, writer = broker
    writer.place(intent())
    raise_to = amend_of(intent(), stop=Decimal("97"))
    writer.next_outcome = "lost_after_send"
    assert isinstance(writer.amend(raise_to), t.Unknown)
    assert isinstance(writer.amend(raise_to), t.Acknowledged)
    assert len(account.working(4242)) == 1 and account.working(4242)[0].stop == Decimal("97")


def test_a_stale_amend_is_refused_not_applied(broker: tuple[FakeAccount, FakeWriter]) -> None:
    """Juno's S04-P09 reproduction (finding 3): amend A (stop 97, qty 100) returns Unknown after IBKR applied it;
    a TRIM of 40 then amends the stop to 60; re-sending A must not resize the stop back to 100 with 60 held."""
    account, writer = broker
    stop = intent(quantity=100)
    assert isinstance(writer.place(stop), t.Acknowledged)
    amend_a = amend_of(stop, stop=Decimal("97"))  # from (95, 100) to (97, 100)
    writer.next_outcome = "lost_after_send"
    assert isinstance(writer.amend(amend_a), t.Unknown)
    stale_b = amend_of(stop, intent_id="velpaper-I003", stop=Decimal("97"), quantity=60)  # still from (95, 100)
    refused_b = writer.amend(stale_b)
    assert isinstance(refused_b, t.Refused) and refused_b.code == t.AMEND_STALE  # computed before A was read
    fresh_b = replace(stale_b, intent_id="velpaper-I004", from_stop=Decimal("97"), from_quantity=100)
    assert isinstance(writer.amend(fresh_b), t.Acknowledged)
    again_a = writer.amend(amend_a)
    assert isinstance(again_a, t.Refused) and again_a.code == t.AMEND_STALE
    [working] = account.working(4242)
    assert (working.stop, working.quantity) == (Decimal("97"), 60)  # never above the 60 shares held
    assert [kind for kind, _ in account.events] == ["place", "modify", "modify"]


def test_cancel_own_order_only(broker: tuple[FakeAccount, FakeWriter]) -> None:
    account, writer = broker
    placed = writer.place(intent())
    assert isinstance(placed, t.Acknowledged)
    assert isinstance(FakeWriter(account, 31).cancel(placed.broker_ref), t.Refused)
    assert isinstance(writer.cancel(placed.broker_ref), t.Acknowledged)
    assert account.working() == []


def test_cancel_by_order_id_before_the_perm_id_is_known(broker: tuple[FakeAccount, FakeWriter]) -> None:
    """Review S04-P09 nit 11: a `SUBMITTED` ref has the order id and client id only; IBKR cancels by order id."""
    account, writer = broker
    writer.place(intent())
    ref = t.BrokerRef("velpaper-I001", 101, CLIENT)  # no perm_id yet
    assert isinstance(writer.cancel(ref), t.Acknowledged)
    assert account.working() == []


@pytest.mark.parametrize("outcome, still_working", [("reject", True), ("lost_before_send", True),
                                                    ("lost_after_send", False)])
def test_cancel_outcomes(broker: tuple[FakeAccount, FakeWriter], outcome: str, still_working: bool) -> None:
    """The CANCEL_PENDING rows (§5.1): a rejected or unknown cancel; an unknown one may be sent again only while
    reconciliation shows the order still working."""
    account, writer = broker
    placed = writer.place(intent())
    assert isinstance(placed, t.Acknowledged)
    writer.next_outcome = outcome  # type: ignore[assignment]
    result = writer.cancel(placed.broker_ref)
    assert isinstance(result, t.Rejected if outcome == "reject" else t.Unknown)
    assert bool(account.working()) is still_working
    again = writer.cancel(placed.broker_ref)
    if still_working:
        assert isinstance(again, t.Acknowledged) and account.working() == []
    else:
        assert isinstance(again, t.Rejected) and again.code == "10147"  # already cancelled: nothing to send


# contracts.py (S13-P06): qualification over a reader it is handed, and the conId map through the store it is handed.
# keys.py (S14-P03 K2): the one matcher, pure rules over the ledger records it is handed
PURE_MODULES = frozenset({"__init__.py", "types.py", "writer.py", "reader.py", "fake.py", "wiring.py", "link.py",
                          "contracts.py", "keys.py"})
# The only modules that may reach IBKR (S13-P04, ADR-015): the adapters, and the Gateway connection (S13-P05), which
# connects the client it is handed and imports no client itself (test_broker_imports.py).
ADAPTER_MODULES = frozenset({"ibkr.py", "flex.py", "gateway.py"})


def _imports(path: Path) -> list[str]:
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names.append(node.module or "")
    return names


def test_every_broker_module_is_classified() -> None:
    """A new module in velocity/broker must be put on one list on purpose: pure (no network) or an adapter."""
    root = Path(__file__).resolve().parents[2] / "velocity" / "broker"
    found = {p.name for p in root.glob("*.py")}
    assert found <= PURE_MODULES | ADAPTER_MODULES, sorted(found - PURE_MODULES - ADAPTER_MODULES)
    assert not PURE_MODULES & ADAPTER_MODULES


def test_broker_package_opens_no_connection() -> None:
    """The fake, the types, the Protocols and the wiring must not reach a network: no socket, asyncio streams or
    IBKR client imports. Narrowed in S13-P04 to these modules: the adapters (``ibkr.py``, ``flex.py``) are the only
    ones that may, and they are tested against fakes (test_broker_ibkr.py, test_broker_flex.py)."""
    banned = {"socket", "ib_async", "ibapi", "asyncio", "http", "urllib", "requests", "ssl", "subprocess"}
    root = Path(__file__).resolve().parents[2] / "velocity" / "broker"
    checked = 0
    for path in root.glob("*.py"):
        if path.name not in PURE_MODULES:
            continue
        checked += 1
        for name in _imports(path):
            assert name.split(".")[0] not in banned, f"{path.name} imports {name}"
    assert checked >= 4  # __init__, types, writer, reader, fake (wiring once built)
