"""`IbkrReader` and `IbkrWriter` over ib_async (S13-P04; ADR-016 rules 2 and 5, ADR-017 rules 4, 6, 7 and 8;
ARCHITECTURE §4.2).

- **Two objects.** The reader only reads; the writer only places, cancels and amends. A mode without a writer
  (DEV, BACKTEST, LIVE_READ_ONLY) cannot send, whatever IBKR's Read-Only API switch says (ADR-016 rule 2). Which
  objects exist is decided by `velocity.broker.wiring`, never by a flag here.
- **No connection here.** Both take an ib_async `IB` (or a test double) that the Gateway connection hands them
  (S13-P05: the right Gateway for the mode, link state, reconnects). Nothing in this module connects. Both take
  ``connected()``, the link state; without the link a read raises `ConnectionError` (ib_async's cached account
  values would otherwise be returned as fresh) and a send is `Refused(NOT_CONNECTED)`.
- **ib_async is imported lazily** (ADR-015 rule 4a, S13-P04's choice): only `_api()` imports it, and only when an
  adapter is built without an injected ``api``. So DEV, BACKTEST, the cloud and CI never load the IBKR client, and
  CI needs no `requirements/ibkr.txt`. The tests inject a fake client and fake order types; where ib_async is
  installed (the operator's Mac), a test also builds the orders with ib_async's own classes, so a misspelt field
  fails there (`tests/velocity/test_broker_ibkr.py`).
- **Edges.** Floats from IBKR become Decimal through ``str`` and share counts must be whole, else
  `BrokerDataError` (fail closed: a read never rounds). Decimal prices become floats only in the order sent, and a
  price that does not survive the round trip is refused (`UNSUPPORTED_ORDER`). Times must be timezone-aware
  (ADR-008). Error texts pass through `velocity.reporting.redact` (ADR-002 rule 7).

The writer's results (ARCHITECTURE §4.2; ADR-016 rule 5):
- ``Refused(code)``: Velocity refused before sending; this call sent nothing.
- ``Rejected(code, text)``: IBKR refused (an error for the order, or the order cancelled on arrival).
- ``Unknown(detail)``: the request may have left and no clear answer came in time, or the client raised (a
  transport error): never raised to the caller, and only reconciliation resolves it.
- ``Acknowledged(ref)``: IBKR shows the order working (``PreSubmitted``, ``Submitted`` or already ``Filled``); for a
  cancel, ``Cancelled``; for an amend, IBKR's ``Modified`` answer or the working stop at the amend's targets.

ib_async facts the writer relies on (read in ib_async 2.1.0's source, 2026-11-15; PROVEN for that version, IBKR's
side UNVERIFIED until S17 paper):
- ``placeOrder`` and ``cancelOrder`` send at once and return; IBKR's answers arrive while the client's loop runs
  (``IB.sleep``) and are appended to ``Trade.log`` (``TradeLogEntry.errorCode`` for an error). Only entries added
  after the call are read: a trade's earlier state says nothing about this request.
- After any order error ib_async marks the trade ``Cancelled`` locally, **a modify error included, although IBKR
  keeps the old order working** (its own comment says so). So the writer reads the error entry, never the local
  status: a failed amend is `Rejected`, never "the stop is gone".
- IBKR's *warnings* (399, 321, 10167 …) are logged with an ``errorCode`` too, under status ``ValidationError``, and
  the order may still be live: a warning is never `Rejected`; the send waits and is otherwise `Unknown`.
- Code 202 ("Order Canceled") is logged as an order *error*: for a cancel it is the success answer; after a modify
  it says the stop may be gone, so the amend is `Unknown`, never `Rejected`.
- ``Inactive`` can mean an order IBKR holds, not only a refused one: a new order that turns ``Inactive`` without an
  error is `Unknown`, so reconciliation decides (never "nothing is working").
- ``reqCompletedOrders`` builds each trade's status from the status text alone, so the filled count comes from the
  order's ``filledQuantity``.
- Whether IBKR answers every accepted modify with an order status is UNVERIFIED (V13-06); without one in time the
  amend is `Unknown`, which is safe (the old or the new stop works, and the compare-and-set accepts a re-send).
"""

from __future__ import annotations

import copy
import datetime as dt
import math
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

from velocity.broker.types import (
    AMEND_STALE,
    AMEND_TARGET_UNKNOWN,
    CLIENT_ID_MISMATCH,
    CONTRACT_MISMATCH,
    DUPLICATE_INTENT,
    IBKR_ORDER_TYPES,
    IS_AN_AMEND,
    NOT_AN_AMEND,
    NOT_CONNECTED,
    ORDER_ID_IN_USE,
    UNSUPPORTED_ORDER,
    WOULD_LOOSEN,
    Acknowledged,
    AccountSnapshot,
    BrokerDataError,
    BrokerOrder,
    BrokerPosition,
    BrokerRef,
    ContractDetails,
    Execution,
    OrderIntent,
    OrderType,
    OutsideApiWindow,
    PlaceResult,
    Refused,
    Rejected,
    Side,
    TimeInForce,
    Unknown,
    client_id_ok,
    utc,
)
from velocity.data.universe import US_VENUES
from velocity.reporting.redact import redact

UNSET = 1e300  # ib_async's UNSET_DOUBLE is sys.float_info.max: anything this large is "no value"
WORKING = frozenset({"PreSubmitted", "Submitted"})
CANCELLED = frozenset({"Cancelled", "ApiCancelled"})
ORDER_CANCELED = 202  # IBKR's "Order Canceled" (an error code in ib_async's log)
# The USD account values the snapshot reads, first found wins. UNVERIFIED which of these IBKR reports in USD on a
# Canadian account (CAD base): S13-P12 checks it on the real paper account. A missing one fails closed.
ACCOUNT_TAGS = {"cash": ("TotalCashValue", "CashBalance"), "settled_cash": ("SettledCash",),
                "net_liquidation": ("NetLiquidationByCurrency", "NetLiquidation")}


def _api() -> Any:
    """ib_async, imported here only (ADR-015; the import test in tests/velocity/test_broker_imports.py)."""
    import ib_async

    return ib_async


def _opt_dec(value: Any, name: str) -> Decimal | None:
    """IBKR's float or text as a Decimal (through ``str``, ADR-007); None for an unset, empty or non-finite value."""
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    if isinstance(value, bool) or value is None or value == "":
        return None
    if isinstance(value, float) and (not math.isfinite(value) or abs(value) >= UNSET):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise BrokerDataError(f"{name}: not a number") from None
    return number if number.is_finite() else None


def _dec(value: Any, name: str) -> Decimal:
    number = _opt_dec(value, name)
    if number is None:
        raise BrokerDataError(f"{name}: IBKR sent no value")
    return number


def _shares(value: Any, name: str) -> int:
    """A share count as an int; a fractional one raises (Velocity trades whole shares; never rounded)."""
    number = _dec(value, name)
    if number != number.to_integral_value():
        raise BrokerDataError(f"{name}: {number} is not a whole number of shares")
    return int(number)


def _price(value: Decimal) -> float:
    """A Decimal price as the float ib_async sends; one that does not round-trip exactly is refused."""
    out = float(value)
    if Decimal(repr(out)) != value:
        raise ValueError(f"price {value} does not survive the float edge")
    return out


def _time(value: Any, name: str) -> dt.datetime:
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        raise BrokerDataError(f"{name}: IBKR sent a naive or missing time (ADR-008)")
    return utc(value, name)


def _ref(order: Any) -> BrokerRef:
    perm = int(getattr(order, "permId", 0) or 0)
    return BrokerRef(order.orderRef or "", int(order.orderId), int(order.clientId), perm or None)


def _order(trade: Any, at: dt.datetime) -> BrokerOrder:
    order, status, contract = trade.order, trade.orderStatus, trade.contract
    if not int(getattr(contract, "conId", 0) or 0):
        raise BrokerDataError("an order without a conId")  # never hidden: reconciliation must see every seller
    quantity = _shares(order.totalQuantity, "totalQuantity")
    reported = _opt_dec(getattr(order, "filledQuantity", None), "filledQuantity")  # completed orders carry it here
    filled = max(_shares(status.filled or 0, "filled"), _shares(reported, "filledQuantity") if reported else 0)
    text = status.status or "Unreported"
    if text in WORKING or text in ("PendingSubmit", "ApiPending", "PendingCancel", "Unreported"):
        remaining = max(quantity - filled, 0)
    else:
        remaining = 0  # a completed order works no longer
    kind = order.orderType
    stop_field = order.auxPrice if kind in ("STP", "STP LMT") else getattr(order, "trailStopPrice", None)
    return BrokerOrder(order.orderRef or "", _ref(order), int(contract.conId), order.action, kind, quantity, filled,
                       remaining, text, at, _opt_dec(order.lmtPrice, "lmtPrice"), _opt_dec(stop_field, "stop"))


def _link(ib: Any, connected: Callable[[], bool] | None) -> bool:
    try:
        return bool(connected() if connected is not None else ib.isConnected())
    except Exception:  # a broken link check is a broken link
        return False


@dataclass
class IbkrReader:
    """`BrokerReader` over a connected ib_async ``IB`` (ADR-017 rule 8). It calls no order method.

    ``session_start()`` is today's regular-session open from the exchange calendar (the wiring's); executions before
    it raise `OutsideApiWindow`. Reads raise `ConnectionError` without the link, raise when IBKR does not answer
    (ib_async's request timeout), and raise `BrokerDataError` for a value Velocity cannot represent: a failed read is
    never an empty answer."""

    ib: Any
    now: Callable[[], dt.datetime]
    session_start: Callable[[], dt.datetime]
    connected: Callable[[], bool] | None = None
    api: Any = None

    def __post_init__(self) -> None:
        if self.api is None:
            self.api = _api()

    def _up(self) -> dt.datetime:
        if not _link(self.ib, self.connected):
            raise ConnectionError("no link to IBKR: no read is answered from a stale copy")
        return self.now()

    def _account_id(self) -> str:
        accounts = list(self.ib.managedAccounts())
        if len(accounts) != 1:  # the account is dedicated to Velocity (S04-P09): one, never a pick among several
            raise BrokerDataError(f"{len(accounts)} accounts are visible on this connection; Velocity expects one")
        return accounts[0]

    def account(self) -> AccountSnapshot:
        at = self._up()
        account_id = self._account_id()
        values = {(v.tag, v.currency): v.value for v in self.ib.accountValues(account_id)}
        found: dict[str, Decimal] = {}
        for name, tags in ACCOUNT_TAGS.items():
            number = next((n for n in (_opt_dec(values.get((tag, "USD")), tag) for tag in tags) if n is not None), None)
            if number is None:
                raise BrokerDataError(f"no USD {name} in the account values ({', '.join(tags)}); fail closed")
            found[name] = number
        return AccountSnapshot(account_id, "USD", found["cash"], found["settled_cash"], found["net_liquidation"], at)

    def positions(self) -> list[BrokerPosition]:
        at = self._up()
        account_id = self._account_id()
        return [BrokerPosition(int(p.contract.conId), p.contract.symbol, _shares(p.position, "position"),
                               _dec(p.avgCost, "avgCost"), at)
                for p in self.ib.reqPositions() if p.account == account_id and p.position]

    def open_orders(self) -> list[BrokerOrder]:
        at = self._up()
        return [_order(trade, at) for trade in self.ib.reqAllOpenOrders()]  # every client's (§5.3)

    def completed_orders(self) -> list[BrokerOrder]:
        at = self._up()
        return [_order(trade, at) for trade in self.ib.reqCompletedOrders(apiOnly=False)]  # manual ones too

    def executions(self, since: dt.datetime) -> list[Execution]:
        since = utc(since, "since")
        if since < utc(self.session_start(), "session_start"):
            raise OutsideApiWindow(f"{since.isoformat()} is before today's session start; ask Flex")
        at = self._up()
        account_id = self._account_id()
        out = []
        for fill in self.ib.reqExecutions():
            ex, report = fill.execution, fill.commissionReport
            if ex.acctNumber != account_id:
                continue
            executed = _time(ex.time, "execution time")
            if executed < since:
                continue
            arrived = report is not None and report.execId == ex.execId  # else pending: never booked as 0
            currency = fill.contract.currency  # the trade's; the commission's is its own (may be CAD)
            out.append(Execution(
                ex.execId, ex.orderRef or "", BrokerRef(ex.orderRef or "", int(ex.orderId), int(ex.clientId),
                                                        int(ex.permId) or None),
                int(fill.contract.conId), ex.side, _shares(ex.shares, "shares"), _dec(ex.price, "price"), currency,
                executed, at, "API",
                commission=_dec(report.commission, "commission") if arrived else None,
                commission_currency=(report.currency or currency) if arrived else None))
        return out

    def contract(self, con_id: int) -> ContractDetails | None:
        at = self._up()
        found = self.ib.reqContractDetails(self.api.Contract(conId=con_id))
        if not found:
            return None
        if len(found) > 1:
            raise BrokerDataError(f"conId {con_id} matched {len(found)} contracts")
        details, c = found[0], found[0].contract
        if int(c.conId) != con_id:
            raise BrokerDataError(f"asked for conId {con_id}, IBKR answered {c.conId}")
        return ContractDetails(con_id, c.symbol, c.secType, c.currency, c.primaryExchange or "",
                               _dec(details.minTick, "minTick"), at)


Done = Callable[[list[Any]], "PlaceResult | None"]


@dataclass
class IbkrWriter:
    """`BrokerWriter` over a connected ib_async ``IB`` (ADR-016 rule 5, ADR-017 rules 4, 6, 7). Built only by
    `velocity.broker.wiring` in PAPER and LIVE.

    - ``client_id`` is the mode's one fixed ``broker.client_id`` (ADR-017 rule 7); the connection must use it.
    - ``contract_of`` is the reader's ``contract``: before a new order is sent its conId must be a USD stock on a US
      venue (``CONTRACT_MISMATCH`` otherwise, or when the lookup fails: unconfirmed is not confirmed).
    - ``connected()`` is the link state (S13-P05 passes its own, which also knows 1100); by default the client's.
    - ``wait_steps`` × ``step`` seconds of ``IB.sleep`` is how long a send waits for IBKR's answer before `Unknown`.
    """

    ib: Any
    client_id: int
    contract_of: Callable[[int], ContractDetails | None]
    now: Callable[[], dt.datetime]
    connected: Callable[[], bool] | None = None
    wait_steps: int = 40
    step: float = 0.25
    api: Any = None
    _sent: set[str] = field(default_factory=set, repr=False)

    def __post_init__(self) -> None:
        if not client_id_ok(self.client_id):
            raise ValueError("client_id must be 1-999 and never 17 (ADR-017 rule 7; 17 is the read-only checks')")
        if self.api is None:
            self.api = _api()

    # -- guards (each sends nothing) --------------------------------------------------------------------------
    def _client_matches(self, client_id: int) -> bool:
        session = getattr(getattr(self.ib, "client", None), "clientId", None)
        return client_id == self.client_id and session == self.client_id

    def _known(self, order_id: int) -> Any:
        """This client's trade with ``order_id`` in this session, or None; raises when the session cannot be read."""
        found = [tr for tr in self.ib.trades()
                 if int(tr.order.orderId) == order_id and int(tr.order.clientId) == self.client_id]
        return found[-1] if found else None

    def _order_id_free(self, order_id: int) -> bool:
        """No order of this client in this session has ``order_id``. IBKR, and ib_async's ``placeOrder``, treat a
        known order id as a modify of that order, so a new intent with a reused id could change a working order
        (ADR-017 evidence 8). The planned id is strictly increasing from ``nextValidId`` (S13-P08); this is the
        writer's own guard. A failed check is not free."""
        try:
            return self._known(order_id) is None
        except Exception:
            return False

    def _contract_ok(self, intent: OrderIntent) -> bool:
        try:
            details = self.contract_of(intent.con_id)
        except Exception:
            return False
        return (details is not None and details.con_id == intent.con_id and details.sec_type == "STK"
                and details.currency == "USD" and details.primary_exchange in US_VENUES)

    def _build(self, intent: OrderIntent) -> tuple[Any, Any]:
        """The ib_async contract and order for a new intent; ValueError for one it cannot build yet."""
        if intent.tif is TimeInForce.GTD:
            raise ValueError("GTD needs an expiry time the intent does not carry yet (S13-P08)")
        kind = IBKR_ORDER_TYPES[intent.order_type]
        tif = "OPG" if intent.order_type is OrderType.MARKET_ON_OPEN else intent.tif.value  # MKT + OPG = at the open
        fields: dict[str, Any] = dict(
            orderId=intent.order_id, clientId=self.client_id, action=intent.side.value,
            totalQuantity=float(intent.quantity), orderType=kind, tif=tif, orderRef=intent.intent_id,
            outsideRth=False, transmit=True)  # ADR-017 rule 4: regular hours only, never left untransmitted
        if intent.limit is not None:
            fields["lmtPrice"] = _price(intent.limit)
        if intent.order_type is OrderType.STOP:
            fields["auxPrice"] = _price(intent.stop)  # type: ignore[arg-type]
        if intent.order_type is OrderType.TRAILING_STOP:
            fields["auxPrice"] = _price(intent.trail)  # type: ignore[arg-type]  # IBKR: the trailing amount
        if intent.oca_group is not None:
            fields.update(ocaGroup=intent.oca_group, ocaType=1)  # ADR-018: cancel the rest, with block
        contract = self.api.Contract(conId=intent.con_id, secType="STK", currency="USD", exchange=intent.route)
        return contract, self.api.Order(**fields)

    # -- the wait for IBKR's answer ---------------------------------------------------------------------------
    def _await(self, trade: Any, mark: int, done: Done, what: str,
               on_code: dict[int, Callable[[], PlaceResult]] | None = None) -> PlaceResult:
        """Read the entries IBKR's answers add to ``trade.log`` after ``mark``. An error entry (not a warning) is
        `Rejected` unless ``on_code`` names its code; ``done`` decides from the new entries; else `Unknown`."""
        for _ in range(self.wait_steps + 1):
            new = list(trade.log[mark:])
            for entry in new:
                code = int(getattr(entry, "errorCode", 0) or 0)
                if code and entry.status != "ValidationError":
                    if on_code and code in on_code:
                        return on_code[code]()
                    return Rejected(str(code), redact(entry.message), self.now())
            result = done(new)
            if result is not None:
                return result
            self.ib.sleep(self.step)
        warnings = sorted({str(e.errorCode) for e in trade.log[mark:] if getattr(e, "errorCode", 0)})
        return Unknown(f"no clear answer from IBKR for the {what} in {self.wait_steps * self.step:.0f} s"
                       + (f" (warnings {', '.join(warnings)})" if warnings else ""), self.now())

    # -- BrokerWriter -----------------------------------------------------------------------------------------
    def place(self, intent: OrderIntent) -> PlaceResult:
        if intent.amends is not None:
            return Refused(IS_AN_AMEND, self.now())  # an amend goes through amend(), never place()
        if intent.intent_id in self._sent:
            return Refused(DUPLICATE_INTENT, self.now())
        if not _link(self.ib, self.connected):
            return Refused(NOT_CONNECTED, self.now())
        if not self._client_matches(intent.client_id):
            return Refused(CLIENT_ID_MISMATCH, self.now())
        if not self._order_id_free(intent.order_id):
            return Refused(ORDER_ID_IN_USE, self.now())
        if not self._contract_ok(intent):
            return Refused(CONTRACT_MISMATCH, self.now())
        try:
            contract, order = self._build(intent)
        except (ValueError, TypeError):
            return Refused(UNSUPPORTED_ORDER, self.now())
        self._sent.add(intent.intent_id)  # before the send: a lost reply still counts as sent
        try:
            trade = self.ib.placeOrder(contract, order)
            mark = len(trade.log)  # after placeOrder's own PendingSubmit entry

            def acked(new: list[Any]) -> PlaceResult | None:
                statuses = [e.status for e in new]
                if any(s in WORKING or s == "Filled" for s in statuses):
                    perm = int(getattr(trade.order, "permId", 0) or 0) or None
                    return Acknowledged(BrokerRef(intent.intent_id, intent.order_id, self.client_id, perm), self.now())
                if any(s in CANCELLED for s in statuses):
                    return Rejected(statuses[-1], "IBKR cancelled the order on arrival", self.now())
                return None  # Inactive, PendingSubmit, a warning: not yet clear

            return self._await(trade, mark, acked, "order")
        except Exception as exc:  # a transport error after the request may have left: never raised (ADR-016 rule 5)
            return Unknown(f"the client raised {type(exc).__name__} while sending", self.now())

    def cancel(self, broker_ref: BrokerRef) -> PlaceResult:
        if not _link(self.ib, self.connected):
            return Refused(NOT_CONNECTED, self.now())
        if not self._client_matches(broker_ref.client_id):
            return Refused(CLIENT_ID_MISMATCH, self.now())  # IBKR binds an order id to its client id
        try:
            before = self._known(broker_ref.order_id)
        except Exception:
            before = None  # nothing has left yet; the mark falls back to cancelOrder's own entry
        mark = len(before.log) if before is not None else None
        try:
            trade = self.ib.cancelOrder(self.api.Order(orderId=broker_ref.order_id, clientId=broker_ref.client_id,
                                                       permId=broker_ref.perm_id or 0))
            if trade is None:  # this session does not track the order: the cancel left, its answer cannot be seen
                return Unknown("cancel sent for an order this session does not track; reconciliation decides",
                               self.now())
            if mark is None:
                mark = max(len(trade.log) - 1, 0)  # cancelOrder's own PendingCancel entry is the first new one

            def cancelled(new: list[Any]) -> PlaceResult | None:
                statuses = [e.status for e in new]
                if any(s in CANCELLED for s in statuses):
                    return Acknowledged(_ref(trade.order), self.now())
                if "Filled" in statuses:
                    return Rejected("FILLED", "the order filled before the cancel", self.now())
                return None

            return self._await(trade, mark, cancelled, "cancel",
                               on_code={ORDER_CANCELED: lambda: Acknowledged(_ref(trade.order), self.now())})
        except Exception as exc:
            return Unknown(f"the client raised {type(exc).__name__} while cancelling", self.now())

    def amend(self, intent: OrderIntent) -> PlaceResult:
        """Modify the working protective stop in place (ADR-017 rule 6): same order id, client id and ``orderRef``
        (the stop's, ``intent.amends``), never a cancel first. The guards, compare-and-set included, read IBKR's
        open orders fresh, as the fake does its book (``velocity/broker/fake.py``)."""
        if intent.amends is None:
            return Refused(NOT_AN_AMEND, self.now())
        if not _link(self.ib, self.connected):
            return Refused(NOT_CONNECTED, self.now())
        try:
            trades = list(self.ib.reqAllOpenOrders())
        except Exception:
            return Refused(NOT_CONNECTED, self.now())  # no fresh read, so no amend: nothing was sent
        targets = [tr for tr in trades
                   if tr.order.orderRef == intent.amends and tr.order.orderType == "STP"
                   and tr.order.action == Side.SELL.value and int(tr.contract.conId) == intent.con_id
                   and tr.orderStatus.status in WORKING | {"PendingSubmit", "ApiPending"}]
        if len(targets) != 1 or int(targets[0].order.orderId) != intent.order_id:
            return Refused(AMEND_TARGET_UNKNOWN, self.now())  # none, a duplicate, or another order id
        target = targets[0]
        if int(target.order.clientId) != self.client_id or not self._client_matches(intent.client_id):
            return Refused(CLIENT_ID_MISMATCH, self.now())
        try:
            working = (_dec(target.order.auxPrice, "auxPrice"), _shares(target.order.totalQuantity, "totalQuantity"))
        except BrokerDataError:
            return Refused(AMEND_TARGET_UNKNOWN, self.now())
        assert intent.stop is not None  # a protective intent is a STP (types.py)
        if working not in {(intent.from_stop, intent.from_quantity), (intent.stop, intent.quantity)}:
            return Refused(AMEND_STALE, self.now())  # computed from a stop that has changed since (S04-P09 M3)
        if intent.stop < working[0]:
            return Refused(WOULD_LOOSEN, self.now())
        try:
            modified = copy.copy(target.order)
            modified.auxPrice = _price(intent.stop)
            modified.totalQuantity = float(intent.quantity)
            modified.transmit = True
        except ValueError:
            return Refused(UNSUPPORTED_ORDER, self.now())
        ref = BrokerRef(intent.amends, intent.order_id, self.client_id,
                        int(getattr(target.order, "permId", 0) or 0) or None)
        try:
            before = len(target.log)
            trade = self.ib.placeOrder(target.contract, modified)
            mark = before if trade is target else 0  # ib_async returns the same trade for a modify

            def modified_ok(new: list[Any]) -> PlaceResult | None:
                answered = [e for e in new if e.message != "Modify"]  # placeOrder's own entry is not an answer
                at_targets = (_opt_dec(trade.order.auxPrice, "auxPrice") == intent.stop
                              and _opt_dec(trade.order.totalQuantity, "totalQuantity") == intent.quantity)
                if any(e.message == "Modified" for e in answered) or (
                        at_targets and any(e.status in WORKING for e in answered)):
                    return Acknowledged(ref, self.now())
                return None

            gone = lambda: Unknown("IBKR reported the stop cancelled (202) after the modify; reconciliation decides",
                                   self.now())  # noqa: E731
            return self._await(trade, mark, modified_ok, "modify", on_code={ORDER_CANCELED: gone})
        except Exception as exc:
            return Unknown(f"the client raised {type(exc).__name__} while modifying", self.now())
