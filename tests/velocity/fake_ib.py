"""A fake ib_async client for the adapter tests (S13-P04). It opens no socket and imports no IBKR library.

It copies the ib_async 2.1.0 behaviour that `velocity/broker/ibkr.py` relies on (read in its source, 2026-11-15):
- ``placeOrder`` sends and returns at once; a known ``(clientId, orderId)`` is a modify (a ``Modify`` log entry);
- IBKR's answer arrives during ``sleep``: a working status, ``Modified`` for an accepted modify of a ``Submitted``
  order (see `FakeIB._report` for the rest), ``Cancelled`` for a cancel; an error is a log entry with its
  ``errorCode`` **and marks the trade Cancelled locally, a modify error included**, while IBKR keeps the order
  (``live`` below is IBKR's truth, ``orderStatus.status`` ib_async's mark);
- a warning is a log entry with its ``errorCode`` under status ``ValidationError``;
- ``reqAllOpenOrders`` refreshes the local status of every order IBKR still works.

- a cancel answered with code 202 ("Order Canceled"), which ib_async logs as an error;
- ``cancelOrder`` on a trade ib_async already marks done adds no entry, and an unchanged status adds none either;
- ``reqCompletedOrders`` trades carry only the status text; the fill count is the order's ``filledQuantity``;
- an error code outside ib_async's warning list marks the trade Cancelled locally even when it is informational,
  and IBKR's later ``orderStatus`` is still logged (``wrapper.orderStatus`` updates a done trade too);
- IBKR's open- and completed-order echoes write ``"0"`` in a price field the order type does not use, which
  ib_async's decoder reads as ``0.0`` (only an empty field is unset; INFERRED for IBKR's side, Juno's S13-P04
  review P1-3): ``reqAllOpenOrders`` and ``reqCompletedOrders`` echo an unset price as 0.0;
- the client keeps the ``host`` and ``port`` it connected to (``IB.client.host``, ``.port``);
- IBKR's status report is logged as ``wrapper.orderStatus`` does (`FakeIB._report`; Juno's S13-P04 review, R2-1):
  only when a status field changes, else as ``"Modified"`` when the status is exactly ``Submitted`` and the last
  entry is the ``"Modify"``, else not at all. So a price-only modify of a ``PreSubmitted`` stop logs nothing;
- IBKR keeps a modified order's status (an accepted modify leaves a ``PreSubmitted`` stop ``PreSubmitted``), and
  ``FakeIB.works_as`` is the status IBKR gives a new order it works: ``Submitted``, or ``PreSubmitted`` for an order
  type IBKR simulates (a stop waiting for its trigger).

The Gateway connection (S13-P05) also uses, as ib_async 2.1.0 has them: ``connect(host, port, clientId, timeout,
readonly, raiseSyncErrors)`` (refused while ``gateway_up`` is false: the Gateway down or logged out), ``disconnect()``
(``disconnectedEvent`` only when it was connected; ``client.host`` and ``.port`` stay, as ib_async's ``Client.reset``
leaves them), ``errorEvent`` (reqId, errorCode, errorString, contract) and ``disconnectedEvent``; `FakeIB.system` emits
one of IBKR's system codes and `FakeIB.close_socket` ends the socket from the Gateway's side. Market data:
``reqMarketDataType`` and ``reqTickers`` record what was asked; ``quotes`` holds IBKR's answer to a snapshot per conId,
as the `Ticker` fields its ticks set. As in ib_async 2.1.0 (Juno's S13-P05 review, P2-1), the client keeps one
`Ticker` per conId for the session (``tickers``, ``ticker(contract)``; cleared at a disconnect, as ``Wrapper.reset``
does); a snapshot updates only the fields IBKR sends, and stamps ``time`` only when a tick came (a ``marketDataType``
report is not a tick).

Tests script IBKR's next answer with ``FakeIB.answer``: ``ack``, ``reject``, ``warn``, ``inactive``, ``cancel_202``,
``info`` (IBKR sends the informational code ``FakeIB.code``, 10349 by default, then works the order or applies the
modify), ``info_silent`` (the code, then nothing in the wait while IBKR works the order), ``silent``, ``raise`` (the
client raises before anything leaves) or ``raise_after`` (it raises after the request left).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field, replace
from types import SimpleNamespace
from typing import Any

UTC = dt.timezone.utc
UNSET_DOUBLE = 1.7976931348623157e308


@dataclass
class Contract:  # the ib_async field names the adapter uses
    conId: int = 0
    symbol: str = ""
    secType: str = ""
    currency: str = ""
    exchange: str = ""
    primaryExchange: str = ""
    secIdType: str = ""  # an ISIN or CUSIP lookup (S13-P06)
    secId: str = ""


@dataclass
class Order:  # the ib_async field names the adapter uses
    orderId: int = 0
    clientId: int = 0
    permId: int = 0
    action: str = ""
    totalQuantity: float = 0.0
    orderType: str = ""
    lmtPrice: float = UNSET_DOUBLE
    auxPrice: float = UNSET_DOUBLE
    trailStopPrice: float = UNSET_DOUBLE
    filledQuantity: float = UNSET_DOUBLE
    tif: str = ""
    ocaGroup: str = ""
    ocaType: int = 0
    orderRef: str = ""
    outsideRth: bool = False
    transmit: bool = True


@dataclass
class OrderStatus:
    status: str = ""
    filled: float = 0.0
    remaining: float = 0.0


@dataclass
class Ticker:  # ib_async 2.1.0's ``Ticker`` fields the reader uses, with its defaults
    contract: Contract
    time: dt.datetime | None = None  # ib_async's stamp on a ticker that received a tick (``tcpDataProcessed``)
    marketDataType: int | None = 1
    last: float = float("nan")
    lastTimestamp: dt.datetime | None = None  # tick 45, a live trade's time
    delayedLastTimestamp: dt.datetime | None = None  # tick 88


@dataclass
class LogEntry:
    time: dt.datetime
    status: str = ""
    message: str = ""
    errorCode: int = 0


@dataclass
class Trade:
    contract: Contract
    order: Order
    orderStatus: OrderStatus
    log: list[LogEntry] = field(default_factory=list)
    live: str = "PendingSubmit"  # IBKR's truth


class Event:
    """ib_async's ``Event``, as far as the connection uses it: ``+=`` a handler, ``emit`` calls each in order."""

    def __init__(self) -> None:
        self.handlers: list[Any] = []

    def __iadd__(self, handler: Any) -> Event:
        self.handlers.append(handler)
        return self

    def __isub__(self, handler: Any) -> Event:
        self.handlers.remove(handler)
        return self

    def emit(self, *args: Any) -> None:
        for handler in list(self.handlers):
            handler(*args)


class RequestError(Exception):
    """ib_async 2.1.0's ``RequestError`` (``wrapper.py``): an IBKR error tied to one request, raised when the client's
    ``RaiseRequestErrors`` is set (the Gateway connection sets it)."""

    def __init__(self, reqId: int, code: int, message: str) -> None:
        super().__init__(f"[reqId {reqId}] API error: {code}: {message}")
        self.reqId, self.code, self.message = reqId, code, message


API = SimpleNamespace(Contract=Contract, Order=Order, RequestError=RequestError)


def _echo(order: Order) -> Order:
    """IBKR's echo of an order: 0.0 in every price field it leaves unset (see the module text)."""
    for name in ("lmtPrice", "auxPrice", "trailStopPrice"):
        if getattr(order, name) == UNSET_DOUBLE:
            setattr(order, name, 0.0)
    return order


@dataclass
class FakeIB:
    client_id: int = 21
    host: str = "127.0.0.1"
    port: int = 4002
    code: int = 10349  # the informational code the "info" answers send (outside ib_async's warning list)
    works_as: str = "Submitted"  # IBKR's status for a new order it works ("PreSubmitted": a simulated stop)
    accounts: list[str] = field(default_factory=lambda: ["DU0000001"])
    values: list[Any] = field(default_factory=list)
    positions_: list[Any] = field(default_factory=list)
    fills: list[Any] = field(default_factory=list)
    details: dict[int, list[Any]] = field(default_factory=dict)
    by_id: dict[tuple[str, str], list[Any]] = field(default_factory=dict)  # (secIdType, secId) -> details (S13-P06)
    rules: dict[int, Any] = field(default_factory=dict)  # marketRuleId -> ib_async's answer (None: no answer in time)
    asked: list[Contract] = field(default_factory=list)  # every reqContractDetails request, as sent
    rule_calls: list[int] = field(default_factory=list)
    connected: bool = True
    answer: str = "ack"
    book: dict[tuple[int, int], Trade] = field(default_factory=dict)
    sent: list[tuple[str, int]] = field(default_factory=list)  # ("place" | "modify" | "cancel", orderId)
    sleeps: int = 0
    gateway_up: bool = True  # the Gateway listens and is logged in (False: down or logged out: connect is refused)
    connects: list[dict[str, Any]] = field(default_factory=list)
    data_types: list[int] = field(default_factory=list)
    snapshots: list[tuple[int, bool]] = field(default_factory=list)  # (conId, regulatorySnapshot)
    quotes: dict[int, dict[str, Any]] = field(default_factory=dict)  # IBKR's ticks per snapshot: {field: value}
    tickers: dict[int, Ticker] = field(default_factory=dict)  # ib_async's one Ticker per conId for the session
    history_calls: int = 0
    RequestTimeout: float = 0
    RaiseRequestErrors: bool = False
    _pending: list[tuple[str, Trade, Any]] = field(default_factory=list)
    _perm: int = 9000

    def __post_init__(self) -> None:
        self.client = SimpleNamespace(clientId=self.client_id, host=self.host, port=self.port)
        self.errorEvent = Event()
        self.disconnectedEvent = Event()

    # -- the connection (S13-P05) -------------------------------------------------------------------------------
    def connect(self, host: str = "127.0.0.1", port: int = 7497, clientId: int = 1, timeout: float = 4,
                readonly: bool = False, account: str = "", raiseSyncErrors: bool = False) -> FakeIB:
        self.connects.append(dict(host=host, port=port, clientId=clientId, timeout=timeout, readonly=readonly,
                                  raiseSyncErrors=raiseSyncErrors))
        self.client = SimpleNamespace(clientId=clientId, host=host, port=port)  # set anew, as connectAsync does
        if not self.gateway_up:
            raise ConnectionRefusedError("Connect call failed")
        self.connected = True
        return self

    def disconnect(self) -> None:
        if not self.connected:
            return
        self.connected = False
        self.tickers.clear()  # Wrapper.reset
        self.disconnectedEvent.emit()

    def close_socket(self) -> None:
        """The Gateway ends the socket (the weekly logout, a crash, its nightly restart): ib_async's ``apiEnd``."""
        self.gateway_up = False
        if self.connected:
            self.connected = False
            self.tickers.clear()  # Wrapper.reset
            self.disconnectedEvent.emit()

    def system(self, code: int) -> None:
        """One of IBKR's system messages (1100, 1101, 1102), as ib_async emits it (reqId -1, no contract)."""
        self.errorEvent.emit(-1, code, f"system message {code}", None)

    # -- market data and history --------------------------------------------------------------------------------
    def reqMarketDataType(self, marketDataType: int) -> None:
        self.data_types.append(marketDataType)

    def ticker(self, contract: Contract) -> Ticker | None:
        return self.tickers.get(contract.conId)

    def reqTickers(self, *contracts: Contract, regulatorySnapshot: bool = False) -> list[Ticker]:
        out = []
        for contract in contracts:
            self.snapshots.append((contract.conId, regulatorySnapshot))
            ticker = self.tickers.setdefault(contract.conId, Ticker(contract))  # Wrapper.startTicker reuses it
            sent = self.quotes.get(contract.conId, {})
            for name, value in sent.items():
                if not hasattr(ticker, name):
                    raise AttributeError(f"ib_async's Ticker has no field {name!r}")
                setattr(ticker, name, value)
            if set(sent) - {"marketDataType"}:
                ticker.time = self._now()
            out.append(ticker)
        return out

    def reqHistoricalData(self, contract: Any, **kw: Any) -> list[Any]:
        self.history_calls += 1
        return []

    # -- reads --------------------------------------------------------------------------------------------------
    def isConnected(self) -> bool:
        return self.connected

    def managedAccounts(self) -> list[str]:
        return list(self.accounts)

    def accountValues(self, account: str = "") -> list[Any]:
        return [v for v in self.values if v.account == account]

    def reqPositions(self) -> list[Any]:
        return list(self.positions_)

    def trades(self) -> list[Trade]:
        return list(self.book.values())

    def reqAllOpenOrders(self) -> list[Trade]:
        out = []
        for trade in self.book.values():
            if trade.live in ("PreSubmitted", "Submitted"):
                _echo(trade.order)  # ib_async's openOrder copies IBKR's prices onto the trade's order
                self._report(trade, trade.live)  # IBKR's orderStatus refreshes ib_async's mark
                out.append(trade)
        return out

    def reqCompletedOrders(self, apiOnly: bool) -> list[Trade]:
        assert apiOnly is False
        return [Trade(t.contract, _echo(replace(t.order)), OrderStatus(t.live))  # a new order: status text only
                for t in self.book.values() if t.live in ("Cancelled", "Filled", "Inactive")]

    def reqExecutions(self) -> list[Any]:
        return list(self.fills)

    def reqContractDetails(self, contract: Contract) -> list[Any]:
        """A request that matches nothing is IBKR's error 200 (INFERRED; Juno's S13-P06 round 1, P3-1): ib_async ends
        it with ``RequestError`` under ``RaiseRequestErrors``, else with an empty list."""
        self.asked.append(contract)
        if contract.secIdType:  # a lookup by ISIN or CUSIP (S13-P06)
            found = list(self.by_id.get((contract.secIdType, contract.secId), []))
        else:
            found = list(self.details.get(contract.conId, []))
        if not found and self.RaiseRequestErrors:
            raise RequestError(len(self.asked), 200, "No security definition has been found for the request")
        return found

    def reqMarketRule(self, marketRuleId: int) -> Any:
        """ib_async 2.1.0's answer: a list of ``PriceIncrement(lowEdge, increment)``, or None when IBKR does not answer
        in its 1-second wait (``reqMarketRuleAsync``)."""
        self.rule_calls.append(marketRuleId)
        return self.rules.get(marketRuleId)

    # -- sends --------------------------------------------------------------------------------------------------
    def _now(self) -> dt.datetime:
        return dt.datetime(2026, 10, 12, 15, 0, tzinfo=UTC)

    def _take(self) -> str:
        answer, self.answer = self.answer, "ack"
        return answer

    def _report(self, trade: Trade, status: str) -> None:
        """IBKR's ``orderStatus`` for ``trade``, logged as ib_async 2.1.0's ``wrapper.orderStatus`` logs it: an entry
        only when a status field changes, else ``"Modified"`` for an unchanged ``Submitted`` right after the
        ``"Modify"``, else nothing (Juno's S13-P04 review, R2-1). ib_async compares every ``OrderStatus`` field; the
        fake models only ``status``, ``filled`` and ``remaining``, and its answers change no other one."""
        current = trade.orderStatus
        remaining = max(trade.order.totalQuantity - current.filled, 0.0)
        if (current.status, current.remaining) != (status, remaining):
            current.status, current.remaining = status, remaining  # updated in place, as dataclassUpdate does
            trade.log.append(LogEntry(self._now(), status))
        elif status == "Submitted" and trade.log and trade.log[-1].message == "Modify":
            trade.log.append(LogEntry(self._now(), status, "Modified"))

    def placeOrder(self, contract: Contract, order: Order) -> Trade:
        answer = self._take()
        if answer == "raise":
            raise ConnectionError("socket closed")
        key = (self.client.clientId, order.orderId)
        trade = self.book.get(key)
        if trade is not None:
            self.sent.append(("modify", order.orderId))
            trade.log.append(LogEntry(self._now(), trade.orderStatus.status, "Modify"))
            self._pending.append((answer, trade, ("modify", order)))
        else:
            self.sent.append(("place", order.orderId))
            order.clientId = self.client.clientId
            trade = Trade(contract, order, OrderStatus("PendingSubmit", 0.0, order.totalQuantity),
                          [LogEntry(self._now(), "PendingSubmit")])
            self.book[key] = trade
            self._pending.append((answer, trade, ("new", None)))
        if answer == "raise_after":
            raise ConnectionError("socket closed after the send")
        return trade

    def cancelOrder(self, order: Order, manualCancelOrderTime: str = "") -> Trade | None:
        answer = self._take()
        if answer == "raise":
            raise ConnectionError("socket closed")
        self.sent.append(("cancel", order.orderId))
        trade = self.book.get((order.clientId, order.orderId))
        if trade is None:
            return None
        done = trade.orderStatus.status in ("Cancelled", "ApiCancelled", "Filled", "Inactive")
        if not done:  # ib_async adds nothing for a trade it already marks done
            trade.orderStatus.status = "PendingCancel"
            trade.log.append(LogEntry(self._now(), "PendingCancel"))
        self._pending.append((answer, trade, ("cancel", done)))
        return trade

    def sleep(self, seconds: float) -> None:
        self.sleeps += 1
        pending, self._pending = self._pending, []
        for answer, trade, (what, sent) in pending:
            if answer == "silent":
                continue
            if answer == "raise_after":  # the request reached IBKR: it works the order
                answer = "ack"
            if answer == "warn":
                trade.orderStatus.status = "ValidationError"
                trade.log.append(LogEntry(self._now(), "ValidationError", "Warning 399: placed at the open", 399))
                if what == "new":
                    trade.live = "PreSubmitted"  # IBKR holds it: it is working
                continue
            if answer == "inactive" and what == "new":
                trade.live = "Inactive"  # held by IBKR, no error
                self._report(trade, "Inactive")
                continue
            if answer in ("info", "info_silent") and what in ("new", "modify"):
                if trade.orderStatus.status not in ("Cancelled", "ApiCancelled", "Filled", "Inactive"):
                    trade.orderStatus.status = "Cancelled"  # ib_async's mark after any non-warning code
                    trade.log.append(LogEntry(self._now(), "Cancelled", f"Error {self.code}, reqId 1: for information",
                                              self.code))
                if what == "new":
                    self._perm += 1
                    trade.order.permId = self._perm
                    trade.live = self.works_as  # IBKR works the order
                else:
                    trade.order.auxPrice, trade.order.totalQuantity = sent.auxPrice, sent.totalQuantity  # applied
                if answer == "info":
                    self._report(trade, trade.live)  # a change from ib_async's Cancelled mark, so it is logged
                continue
            if answer == "cancel_202" and what == "cancel":
                trade.live = "Cancelled"
                if not sent:
                    trade.orderStatus.status = "Cancelled"
                    trade.log.append(LogEntry(self._now(), "Cancelled", "Error 202, reqId 101: Order Canceled", 202))
                continue
            if answer == "reject":
                trade.orderStatus.status = "Cancelled"  # ib_async's local mark, also after a modify error
                trade.log.append(LogEntry(self._now(), "Cancelled", "Error 201, reqId 1: Order rejected", 201))
                if what == "new":
                    trade.live = "Cancelled"
                continue
            if what == "new":
                self._perm += 1
                trade.order.permId = self._perm
                trade.live = self.works_as
                self._report(trade, trade.live)
            elif what == "modify":
                # IBKR's openOrder echo carries the new values; its orderStatus keeps the order's status
                trade.order.auxPrice, trade.order.totalQuantity = sent.auxPrice, sent.totalQuantity
                self._report(trade, trade.live)
            else:
                trade.live = "Cancelled"
                self._report(trade, "Cancelled")  # an unchanged status adds no entry in ib_async
