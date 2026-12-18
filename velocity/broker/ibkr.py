"""`IbkrReader` and `IbkrWriter` over ib_async (S13-P04; ADR-016 rules 2 and 5, ADR-017 rules 1, 4, 6, 7 and 8;
ARCHITECTURE §4.2).

- **Two objects.** The reader only reads; the writer only places, cancels and amends. A mode without a writer
  (DEV, BACKTEST, LIVE_READ_ONLY) cannot send, whatever IBKR's Read-Only API switch says (ADR-016 rule 2). Which
  objects exist is decided by `velocity.broker.wiring`, never by a flag here.
- **The reader holds no order method** (Juno's review, P2-4): it keeps a `ReadOnlyIB`, the client's read calls and
  nothing else (no ``placeOrder``, ``cancelOrder``, ``reqGlobalCancel``, no ``client``).
- **No connection here.** Both take an ib_async `IB` (or a test double) that the Gateway connection hands them
  (`velocity.broker.gateway`, S13-P05: the right Gateway for the mode, link state, reconnects). Nothing in this
  module connects. Both need ``connected()``, the connection's link state (`velocity.broker.link`), which also knows
  IBKR's 1100 (the Gateway up, IBKR lost) that the client's ``isConnected()`` does not: the link is up only when
  **both** say so (review P1-1, P3-2). The reader's is "readable" and the writer's "sendable", which after a
  reconnect or a 1102 waits for a fresh read of open orders (ARCHITECTURE §5.1 rule 5). Without it a read raises
  `ConnectionError` (ib_async's cached account values would otherwise be returned as fresh) and a send is
  `Refused(NOT_CONNECTED)`.
- **A writer only on the Gateway's own machine** (ADR-017 rule 1, review P2-2): it refuses a client whose host is not
  a loopback address, and one client gets one writer in this process (review P3-4), so the duplicate-intent guard
  sees every send over that connection.
- **ib_async is imported lazily** (ADR-015 rule 4a, S13-P04's choice): only `_api()` imports it, and only when an
  adapter is built without an injected ``api``. So DEV, BACKTEST, the cloud and CI's main tests never load the IBKR
  client. The tests inject a fake client and fake order types; one test also builds the orders with ib_async's own
  classes, so a misspelt field fails there (`tests/velocity/test_broker_ibkr.py`; CI installs the pinned client for
  that test only).
- **Edges.** Floats from IBKR become Decimal through ``str`` and share counts must be whole, else
  `BrokerDataError` (fail closed: a read never rounds), as is any value a read record refuses (review P1-3). Decimal
  prices become floats only in the order sent, and a price that does not survive the round trip is refused
  (`UNSUPPORTED_ORDER`). Times must be timezone-aware (ADR-008). Error texts pass through `velocity.reporting.redact`
  (ADR-002 rule 7).

The writer's results (ARCHITECTURE §4.2; ADR-016 rule 5):
- ``Refused(code)``: Velocity refused before sending; this call sent nothing.
- ``Rejected(code, text)``: IBKR refused: its own status report says so, or one of IBKR's refusal codes
  (`REFUSALS`) came and no working status followed before the wait ended; for an amend, a fresh read also shows the
  old stop still working at its old values. A cancel's error code alone is never `Rejected`.
- ``Unknown(detail)``: the request may have left and no clear answer came in time, any other error code came, or the
  client raised (a transport error): never raised to the caller, and only reconciliation resolves it. A
  ``BaseException`` that is not an ``Exception`` (``KeyboardInterrupt``, ``asyncio.CancelledError`` from
  ``IB.sleep``) is not caught: it stops the process, the intent stays ``SUBMISSION_PENDING`` in the ledger, and a
  restart reads it as ``UNKNOWN`` (ARCHITECTURE §5.1 rule 2 a; review P3-7).
- ``Acknowledged(ref)``: IBKR shows the order working (``PreSubmitted``, ``Submitted`` or already ``Filled``) with no
  error before it; for a cancel, ``Cancelled``; for an amend, a working status report (ib_async's ``Modified`` included) with the
  stop at the amend's targets, or, when the wait ends with no code at all, a fresh read that shows the one working
  stop with this order id at the amend's targets (review R2-1).

ib_async facts the writer relies on (read in ib_async 2.1.0's source, 2026-11-15; PROVEN for that version, IBKR's
side UNVERIFIED until S17 paper):
- ``placeOrder`` and ``cancelOrder`` send at once and return; IBKR's answers arrive while the client's loop runs
  (``IB.sleep``) and are appended to ``Trade.log`` (``TradeLogEntry.errorCode`` for an error). Only entries added
  after the call are read: a trade's earlier state says nothing about this request.
- After **any** error code outside its short warning list ib_async marks the trade ``Cancelled`` locally (the error
  entry's status), a modify error and an informational code included (10349 "Order TIF was set to DAY based on
  order preset"), while IBKR may keep the order working (``wrapper.error``). A later ``orderStatus`` from IBKR is
  still logged (``wrapper.orderStatus`` updates a done trade too). So the writer reads IBKR's status reports, never
  ib_async's mark, and an error code alone is `Rejected` only under the rule above (Juno's review, P1-2).
- Which ``Trade.log`` entries are IBKR's status reports: only those ``wrapper.orderStatus`` writes, with the message
  ``""`` or ``"Modified"`` and no error code. ib_async writes its own entries too, each with the trade's *local*
  status: ``placeOrder``'s (``"Modify"`` for a modify), ``cancelOrder``'s (``PendingCancel``), and ``execDetails``'s
  ``"Fill <shares>@<price>"``, which may carry ib_async's ``Cancelled`` mark. The writer reads only entries added after
  its own call returned, so its own entries are never read; a fill entry counts for a new order as IBKR working it,
  and is no answer to a cancel or a modify.
- IBKR's *warnings* (399, 321, 10167 …) are logged with an ``errorCode`` too, under status ``ValidationError``, and
  the order may still be live: a warning is never `Rejected`; the send waits and is otherwise `Unknown`.
- Code 202 ("Order Canceled") is logged as an order *error*: for a cancel it is the success answer; after a modify
  it says the stop may be gone, so the amend is `Unknown`, never `Rejected`.
- ``Inactive`` can mean an order IBKR holds, not only a refused one: a new order that turns ``Inactive`` without an
  error is `Unknown`, so reconciliation decides (never "nothing is working").
- ``reqCompletedOrders`` builds each trade's status from the status text alone, so the filled count comes from the
  order's ``filledQuantity``.
- ib_async's decoder reads a price field IBKR sends as ``"0"`` as ``0.0`` (only an empty field is unset), so an
  order echo carries 0 in the prices its type does not use: the reader reads only the prices the type uses, and 0
  there is "no price" (review P1-3; that IBKR sends ``"0"`` is INFERRED until S13-P12).
- ``wrapper.orderStatus`` logs IBKR's report only when a status field changes, or as ``"Modified"`` when the status
  is exactly ``Submitted`` and the last entry is the ``"Modify"``. So a price-only modify of a ``PreSubmitted`` stop
  (IBKR's status for an order it simulates, waiting for its trigger) logs nothing, even when IBKR applies it (Juno's
  review, R2-1). When the wait ends with no code, the amend takes one fresh read: IBKR's ``openOrder`` echo is the
  only writer of ``trade.order``'s prices (the writer sends a copy), so the stop at its targets there is IBKR's word.
  Whether IBKR reports Velocity's US stops as ``PreSubmitted`` is UNVERIFIED until S17 paper (V13-06); without a clear
  answer the amend is `Unknown`, which is safe (the old or the new stop works, and the compare-and-set accepts a
  re-send).
"""

from __future__ import annotations

import copy
import datetime as dt
import functools
import math
import weakref
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable, TypeVar

from velocity.broker.types import (
    AMEND_STALE,
    AMEND_TARGET_UNKNOWN,
    CANCEL_PENDING,
    CLIENT_ID_MISMATCH,
    CONTRACT_MISMATCH,
    DUPLICATE_INTENT,
    IBKR_ORDER_TYPES,
    IS_AN_AMEND,
    MODE_MISMATCH,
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
    DelayedPrice,
    Execution,
    OrderIntent,
    OrderType,
    OutsideApiWindow,
    PlaceResult,
    PriceIncrement,
    Refused,
    Rejected,
    Side,
    TimeInForce,
    Unknown,
    client_id_ok,
    decimal_of,
    lookup_id,
    opt_decimal,
    utc,
    whole_shares,
)
from velocity.broker.contracts import refusal
from velocity.config.loader import Mode, is_loopback
from velocity.reporting.redact import redact

WORKING = frozenset({"PreSubmitted", "Submitted"})
NOT_YET_WORKING = frozenset({"PendingSubmit", "ApiPending"})
# An order with shares left to work: ib_async's active states (``OrderStatus.ActiveStates``: ``ValidationError`` is
# its mark after a warning, the order still live; review R2-2), ``PendingCancel``, and a status not yet reported.
STILL_OPEN = WORKING | NOT_YET_WORKING | {"ValidationError", "ApiUpdate", "PendingCancel", "Unreported"}
CANCELLED = frozenset({"Cancelled", "ApiCancelled"})
ORDER_CANCELED = 202  # IBKR's "Order Canceled" (an error code in ib_async's log)
# IBKR's error codes that mean "this order is refused" (IBKR's API message codes; UNVERIFIED on Velocity's orders
# until S17 paper). Only these can make a place or an amend `Rejected`, and only when no working status follows them
# in the wait (Juno's review, P1-2); every other code is `Unknown`, which reconciliation resolves.
REFUSALS = frozenset({
    103,  # duplicate order id
    110,  # the price does not conform to the minimum price variation (an error, not a warning, for a new order)
    200,  # no security definition has been found
    201,  # order rejected, with IBKR's reason
    202,  # order cancelled: for a new order, IBKR does not work it (a cancel's and an amend's 202 are read first, as
    #       success and as Unknown)
    203,  # the security is not available or allowed for this account
})
# The USD account values the snapshot reads, first found wins, and the tag used is recorded (`AccountSnapshot.tags`).
# UNVERIFIED which of these IBKR reports in USD on a Canadian account (CAD base), and they measure different things
# (``TotalCashValue`` is the account's cash, ``CashBalance`` the USD balance): S13-P12 checks them on the real paper
# account and pins one per field (review P3-9). A missing one fails closed.
ACCOUNT_TAGS = {"cash": ("TotalCashValue", "CashBalance"), "settled_cash": ("SettledCash",),
                "net_liquidation": ("NetLiquidationByCurrency", "NetLiquidation")}
# Which prices an order type uses (IBKR's ``orderType`` text). Any other price field in IBKR's echo is not read.
# `BrokerOrder.stop` is the order's trigger price: a stop's, an if-touched order's, and a trailing stop's current stop
# as IBKR's echo of an order this session did not place carries it. ib_async's ``openOrder`` copies only ``permId``,
# ``totalQuantity``, ``lmtPrice``, ``auxPrice``, ``orderType`` and ``orderRef`` onto a trade it already holds, never
# ``trailStopPrice``, so a TRAIL order placed in this session reads ``stop=None`` (unset), not IBKR's current trailing
# stop (review R2-8). Protective stops are STP, so nothing relies on it today.
LIMIT_PRICED = frozenset({"LMT", "STP LMT", "LIT", "TRAIL LIMIT", "LOC", "LOO"})
STOP_FIELD = {"STP": "auxPrice", "STP LMT": "auxPrice", "MIT": "auxPrice", "LIT": "auxPrice",
              "TRAIL": "trailStopPrice", "TRAIL LIMIT": "trailStopPrice"}
IBKR_STATUS = frozenset({"", "Modified"})  # the messages of the entries wrapper.orderStatus writes (IBKR's reports)
FILL = "Fill "  # the start of the entry wrapper.execDetails writes for one of IBKR's executions
# The client calls a reader may make (`ReadOnlyIB`); the writer's are on the client itself. ``reqMarketDataType`` and
# ``reqTickers`` are pinned to free data (S13-P05; D5, D6): delayed data always, IBKR's paid regulatory snapshot never.
# ``ticker`` looks up the ``Ticker`` ib_async keeps per conId and sends no request (Juno's S13-P05 review, P2-1).
# ``reqMarketRule`` reads a contract's price bands (S13-P06), reference data with no order and no market data.
READ_CALLS = ("isConnected", "managedAccounts", "accountValues", "reqPositions", "reqAllOpenOrders",
              "reqCompletedOrders", "reqExecutions", "reqContractDetails", "reqMarketDataType", "reqTickers", "ticker",
              "reqMarketRule")
RULE_ROUTE = "SMART"  # the route whose market rule `ContractDetails` carries: the one Velocity sends to (OrderIntent)
# IBKR's error for a contract request that matches nothing ("No security definition has been found for the request");
# the Gateway connection makes it raise ib_async's ``RequestError`` (``RaiseRequestErrors``). INFERRED, Sage checks it
# (S13-P06 task 7; Juno's round 1, P3-1)
NO_DEFINITION = 200
DELAYED = 3  # IBKR's market data type 3, delayed (1 live, 2 frozen, 4 delayed-frozen; ib_async 2.1.0's docstring)
# The ``Ticker`` fields `IbkrReader.delayed_price` reads, each with the value it is cleared to before a snapshot (Juno's
# S13-P05 review, P2-1). ib_async 2.1.0 keeps one ``Ticker`` per conId for the whole session (``Wrapper.startTicker``),
# and a snapshot updates only the fields IBKR sends, so without the clearing an earlier answer's price, trade time or
# data type would pass as this one's. ``time`` is ib_async's stamp on a ticker that received a tick
# (``Wrapper.tcpDataProcessed``); ``marketDataType`` is cleared to None, "no report", where ib_async's default is 1.
SNAPSHOT_FIELDS: dict[str, Any] = {"time": None, "last": math.nan, "delayedLastTimestamp": None,
                                   "marketDataType": None}

R = TypeVar("R")


def _api() -> Any:
    """ib_async, imported here only (ADR-015; the import test in tests/velocity/test_broker_imports.py)."""
    import ib_async

    return ib_async


class ReadOnlyIB:
    """The read calls of an ib_async ``IB`` (`READ_CALLS`) and nothing else: no ``placeOrder``, ``cancelOrder``,
    ``reqGlobalCancel`` and no ``client`` (Juno's review, P2-4), so a reader is never one attribute away from an order.
    It keeps the bound read methods only. Python can still reach the client through a method's ``__self__``: that is
    deliberate introspection, which the import test's name scan and review catch, never a slip.

    Market data is free only (S13-P05; D5, D6): ``reqMarketDataType()`` takes no argument and always asks for delayed
    data (`DELAYED`), and ``reqTickers(*contracts)`` always sends ``regulatorySnapshot=False`` (IBKR charges for a
    regulatory snapshot). ``ticker(contract)`` only looks up ib_async's cached ``Ticker`` (`SNAPSHOT_FIELDS`)."""

    __slots__ = READ_CALLS

    def __init__(self, ib: Any) -> None:
        for name in READ_CALLS:
            object.__setattr__(self, name, getattr(ib, name))
        data_type, tickers = ib.reqMarketDataType, ib.reqTickers
        object.__setattr__(self, "reqMarketDataType", lambda: data_type(DELAYED))
        object.__setattr__(self, "reqTickers", lambda *contracts: tickers(*contracts, regulatorySnapshot=False))

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("the read-only client cannot be changed")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("the read-only client cannot be changed")


def _price(value: Decimal) -> float:
    """A Decimal price as the float ib_async sends; one that does not round-trip exactly is refused."""
    out = float(value)
    if Decimal(repr(out)) != value:
        raise ValueError(f"price {value} does not survive the float edge")
    return out


def _time(value: Any, name: str) -> dt.datetime:
    try:
        return utc(value, name)
    except ValueError:
        raise BrokerDataError(f"{name}: IBKR sent a naive or missing time (ADR-008)") from None


def _reads(read: Callable[..., R]) -> Callable[..., R]:
    """A reader call: any ValueError or TypeError while turning IBKR's objects into read records is a value Velocity
    cannot represent, so it is `BrokerDataError` (review P1-3: a record refuses a value, never rounds it). A missing
    link (`ConnectionError`), a timeout and `OutsideApiWindow` pass as they are."""

    @functools.wraps(read)
    def wrapped(*args: Any, **kw: Any) -> R:
        try:
            return read(*args, **kw)
        except BrokerDataError:
            raise
        except (ValueError, TypeError) as exc:
            raise BrokerDataError(f"{read.__name__}: {redact(exc)}") from None

    return wrapped


def _request_error(exc: BaseException, api: Any) -> bool:
    """True for ib_async's ``RequestError`` (``api.RequestError``): IBKR's error tied to one request, which the Gateway
    connection makes raise (``RaiseRequestErrors``). A client library without it names none."""
    kind = getattr(api, "RequestError", None)
    return isinstance(kind, type) and isinstance(exc, kind)


def _account_read(read: Callable[..., R]) -> Callable[..., R]:
    """One of the five reads of the account's state (`account`, `positions`, `open_orders`, `completed_orders`,
    `executions`: what reconciliation and `LiveExposure` read). Besides `_reads`' rule, IBKR's error for the request
    (`_request_error`) is `BrokerDataError` too, so the reader keeps its contract (a failed read raises
    ``ConnectionError``, a timeout or `BrokerDataError`) and `velocity.reconcile.reads` records ``READ_FAILED`` without
    naming ib_async (Juno's S14-P03 K3 review, P3-1).

    An ``AttributeError`` or ``KeyError`` is not mapped (the review's optional part, declined): ib_async 2.1.0's
    ``AccountValue``, ``Position``, ``Fill``, ``Execution`` and ``Trade`` always carry every field (named tuples and
    dataclasses; PROVEN in its source), so either is a bug in Velocity's own code, and a bug reaches the engine (a
    failed run), never a ``READ_FAILED`` that looks like IBKR's. The contract reads keep `_reads` alone: S13-P06 reads
    a ``RequestError`` there itself (`_no_definition`), and risk vetoes any raise as ``CONTRACT_UNREADABLE``."""
    checked = _reads(read)

    @functools.wraps(read)
    def wrapped(self: Any, *args: Any, **kw: Any) -> R:
        try:
            return checked(self, *args, **kw)
        except Exception as exc:
            if not _request_error(exc, self.api):
                raise
            raise BrokerDataError(f"{read.__name__}: IBKR's request error: {redact(exc)}") from None

    return wrapped


def _ref(order: Any) -> BrokerRef:
    perm = int(getattr(order, "permId", 0) or 0)
    return BrokerRef(order.orderRef or "", int(order.orderId), int(order.clientId), perm or None)


def _order_price(order: Any, name: str) -> Decimal | None:
    """A price field the order's type uses. IBKR writes 0 for "none" (review P1-3), so 0 is no price; a negative one
    is a value Velocity cannot represent."""
    number = opt_decimal(getattr(order, name, None), name)
    if number is None or number == 0:
        return None
    if number < 0:
        raise BrokerDataError(f"{name}: {number} is not a price")
    return number


def _order(trade: Any, at: dt.datetime) -> BrokerOrder:
    order, status, contract = trade.order, trade.orderStatus, trade.contract
    if not int(getattr(contract, "conId", 0) or 0):
        raise BrokerDataError("an order without a conId")  # never hidden: reconciliation must see every seller
    quantity = whole_shares(order.totalQuantity, "totalQuantity")
    reported = opt_decimal(getattr(order, "filledQuantity", None), "filledQuantity")  # completed orders carry it here
    filled = max(whole_shares(status.filled or 0, "filled"),
                 whole_shares(reported, "filledQuantity") if reported else 0)
    text = status.status or "Unreported"
    remaining = max(quantity - filled, 0) if text in STILL_OPEN else 0  # a completed order works no longer
    kind = order.orderType
    limit = _order_price(order, "lmtPrice") if kind in LIMIT_PRICED else None
    stop = _order_price(order, STOP_FIELD[kind]) if kind in STOP_FIELD else None
    group = getattr(order, "ocaGroup", "")  # ib_async's default is "": no group (S14-P03 P3-7)
    return BrokerOrder(order.orderRef or "", _ref(order), int(contract.conId), order.action, kind, quantity, filled,
                       remaining, text, at, limit, stop, oca_group=group or None)


def _route_rule(details: Any) -> int | None:
    """IBKR's market rule id for `RULE_ROUTE`: ``marketRuleIds`` lists one id per ``validExchanges`` entry, in the same
    order (ib_async 2.1.0 decodes both as comma-separated text; the pairing is IBKR's API note, UNVERIFIED, Sage).
    None when the two lists do not pair, the route is not listed, or the id is not a whole number."""
    exchanges = [e.strip() for e in str(getattr(details, "validExchanges", "") or "").split(",")]
    rules = [r.strip() for r in str(getattr(details, "marketRuleIds", "") or "").split(",")]
    if len(exchanges) != len(rules) or RULE_ROUTE not in exchanges:
        return None
    rule = rules[exchanges.index(RULE_ROUTE)]
    return int(rule) if rule.isascii() and rule.isdigit() else None


def _bands(answer: Any) -> tuple[PriceIncrement, ...]:
    """ib_async's ``reqMarketRule`` answer (a list of ``PriceIncrement(lowEdge, increment)``, or None when IBKR did not
    answer in its 1-second wait: PROVEN in ib_async 2.1.0's ``reqMarketRuleAsync``) as bands, lowest edge first; ``()``
    when there is none or any band cannot be read exactly. The rule is auxiliary: an unreadable one leaves the tick
    unknown (`ContractDetails.tick_at` is None, so S13-P08 rounds nothing), never the contract."""
    try:
        bands = tuple(sorted((PriceIncrement(decimal_of(b.lowEdge, "lowEdge"), decimal_of(b.increment, "increment"))
                              for b in answer or ()), key=lambda b: b.low_edge))
        return bands if all(a.low_edge < b.low_edge for a, b in zip(bands, bands[1:])) else ()
    except (ValueError, TypeError, AttributeError):  # BrokerDataError is a ValueError
        return ()


def _details(details: Any, at: dt.datetime, *, strict: bool) -> ContractDetails:
    """One of IBKR's contract details as the read record (S13-P06: with the ISIN from ``secIdList``, the listing
    name, the stock type, the ``category`` and the ``SMART`` route's market rule id; no bands, `IbkrReader.market_rule`
    reads those). Two different ISINs for one contract fail a ``strict`` read (a lookup by ISIN or CUSIP, where the ISIN
    is evidence) and read as no ISIN otherwise (the send-time check by conId needs none, so an auxiliary field never
    blocks it)."""
    c = details.contract
    isins = {str(t.value).strip().upper() for t in (getattr(details, "secIdList", None) or [])
             if getattr(t, "tag", None) == "ISIN" and str(getattr(t, "value", "") or "").strip()}
    if len(isins) > 1 and strict:
        raise BrokerDataError(f"conId {c.conId}: IBKR lists {len(isins)} ISINs")
    category = str(getattr(details, "category", "") or "").strip() or None
    return ContractDetails(int(c.conId), c.symbol, c.secType, c.currency, c.primaryExchange or "",
                           decimal_of(details.minTick, "minTick"), at,
                           isin=next(iter(isins)) if len(isins) == 1 else None,
                           long_name=str(getattr(details, "longName", "") or ""),
                           stock_type=str(getattr(details, "stockType", "") or ""), category=category,
                           market_rule_id=_route_rule(details))


def _link(ib: Any, connected: Callable[[], bool]) -> bool:
    """Up only when the client's socket is (``isConnected``) **and** the connection's link state says so (S13-P05's,
    which also knows 1100); a check that raises is a broken link (review P3-2)."""
    try:
        return bool(ib.isConnected()) and bool(connected())
    except Exception:
        return False


def _code(entry: Any) -> int:
    return int(getattr(entry, "errorCode", 0) or 0)


def _no_definition(exc: Exception, api: Any) -> bool:
    """True for ib_async's ``RequestError`` (``api.RequestError``; ``code`` is IBKR's error code, PROVEN in ib_async
    2.1.0's ``wrapper.py``) with `NO_DEFINITION`; any other error is not an answer."""
    return _request_error(exc, api) and getattr(exc, "code", None) == NO_DEFINITION


@dataclass(frozen=True)
class IbkrReader:
    """`BrokerReader` over a connected ib_async ``IB`` (ADR-017 rule 8). It holds only a `ReadOnlyIB` of it.

    ``session_start()`` is today's regular-session open from the exchange calendar (the wiring's); executions before
    it raise `OutsideApiWindow`. Reads raise `ConnectionError` without the link, raise when IBKR does not answer
    (ib_async's request timeout), and raise `BrokerDataError` for a value Velocity cannot represent: a failed read is
    never an empty answer. The five reads of the account's state also give IBKR's request error (ib_async's
    ``RequestError``) as `BrokerDataError` (`_account_read`; Juno's S14-P03 K3 review, P3-1); the contract reads
    leave a ``RequestError`` as it is.

    The reader keeps no ``client`` (review P2-4), so unlike the writer (R2-7) it cannot see the client reconnect to
    another host or port; the connection's ``connected()`` reads down after such a reconnect
    (`velocity.broker.gateway.GatewayConnection.readable`, S13-P05)."""

    ib: Any
    now: Callable[[], dt.datetime]
    session_start: Callable[[], dt.datetime]
    connected: Callable[[], bool]
    api: Any = None

    def __post_init__(self) -> None:
        if not callable(self.connected):
            raise ValueError("the reader needs the connection's link state (review P1-1)")
        if not isinstance(self.ib, ReadOnlyIB):
            object.__setattr__(self, "ib", ReadOnlyIB(self.ib))
        if self.api is None:
            object.__setattr__(self, "api", _api())

    def _up(self) -> dt.datetime:
        if not _link(self.ib, self.connected):
            raise ConnectionError("no link to IBKR: no read is answered from a stale copy")
        return self.now()

    def _account_id(self) -> str:
        accounts = list(self.ib.managedAccounts())
        if len(accounts) != 1:  # the account is dedicated to Velocity (S04-P09): one, never a pick among several
            raise BrokerDataError(f"{len(accounts)} accounts are visible on this connection; Velocity expects one")
        return accounts[0]

    @_account_read
    def account(self) -> AccountSnapshot:
        at = self._up()
        account_id = self._account_id()
        values = {(v.tag, v.currency): v.value for v in self.ib.accountValues(account_id)}
        found: dict[str, Decimal] = {}
        used: list[tuple[str, str]] = []
        for name, tags in ACCOUNT_TAGS.items():
            read = ((tag, opt_decimal(values.get((tag, "USD")), tag)) for tag in tags)
            tag, number = next(((t, n) for t, n in read if n is not None), ("", None))
            if number is None:
                raise BrokerDataError(f"no USD {name} in the account values ({', '.join(tags)}); fail closed")
            found[name] = number
            used.append((name, tag))
        return AccountSnapshot(account_id, "USD", found["cash"], found["settled_cash"], found["net_liquidation"], at,
                               tags=tuple(used))

    @_account_read
    def positions(self) -> list[BrokerPosition]:
        at = self._up()
        account_id = self._account_id()
        return [BrokerPosition(int(p.contract.conId), p.contract.symbol, whole_shares(p.position, "position"),
                               decimal_of(p.avgCost, "avgCost"), at)
                for p in self.ib.reqPositions() if p.account == account_id and p.position]

    @_account_read
    def open_orders(self) -> list[BrokerOrder]:
        at = self._up()
        return [_order(trade, at) for trade in self.ib.reqAllOpenOrders()]  # every client's (§5.3)

    @_account_read
    def completed_orders(self) -> list[BrokerOrder]:
        at = self._up()
        return [_order(trade, at) for trade in self.ib.reqCompletedOrders(apiOnly=False)]  # manual ones too

    def executions(self, since: dt.datetime) -> list[Execution]:
        since = utc(since, "since")  # the caller's argument: a naive one is a ValueError, not IBKR's data
        if since < utc(self.session_start(), "session_start"):
            raise OutsideApiWindow(f"{since.isoformat()} is before today's session start; ask Flex")
        return self._executions(since)

    @_account_read
    def _executions(self, since: dt.datetime) -> list[Execution]:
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
                int(fill.contract.conId), ex.side, whole_shares(ex.shares, "shares"), decimal_of(ex.price, "price"),
                currency, executed, at, "API",
                commission=decimal_of(report.commission, "commission") if arrived else None,
                commission_currency=(report.currency or currency) if arrived else None))
        return out

    @_reads
    def contract(self, con_id: int) -> ContractDetails | None:
        """The contract for ``con_id``, in one request: the send-time check's read. It names the ``SMART`` route's
        market rule id; the bands come from `market_rule` (S13-P06). On the Gateway a conId IBKR does not know raises
        (error 200, `NO_DEFINITION`) rather than answering None: risk vetoes it ``CONTRACT_UNREADABLE`` instead of
        ``CONTRACT_UNKNOWN`` and the writer refuses it; both fail closed, and only the lookup by ISIN was changed
        (Juno's S13-P06 round 1, P3-1)."""
        at = self._up()
        found = self.ib.reqContractDetails(self.api.Contract(conId=con_id))
        if not found:
            return None
        if len(found) > 1:
            raise BrokerDataError(f"conId {con_id} matched {len(found)} contracts")
        details, c = found[0], found[0].contract
        if int(c.conId) != con_id:
            raise BrokerDataError(f"asked for conId {con_id}, IBKR answered {c.conId}")
        return _details(details, at, strict=False)

    def contracts_by_id(self, id_type: str, id_value: str) -> list[ContractDetails]:
        """Every stock contract IBKR lists under the ISIN or CUSIP (S13-P06), at any venue and in any currency: the
        request names ``secIdType``, ``secId``, ``secType="STK"`` and ``exchange="SMART"`` and no currency, as IBKR's
        own "by ISIN" example does but for the currency (IBKR's sample sets USD; leaving it out lists the Canadian and
        other listings too, INFERRED from the symbol lookups of ``scripts/resolve_universe.py``, UNVERIFIED for an ISIN
        or a CUSIP from a Canadian account, Sage and the Mac). The caller's argument is checked here (ValueError); a
        value IBKR sends that Velocity cannot represent fails the whole lookup (`BrokerDataError`).

        Each record's ``as_of`` is the time the answer arrived, taken after the request with the link still up: a
        mapping's ``known_at`` is never earlier (`velocity.broker.contracts.record`), the stricter time there (no
        look-ahead). The other reads stamp before the request, the stricter time for freshness (Park 9).

        IBKR's error 200 (`NO_DEFINITION`: no contract under the identifier, INFERRED) on an ISIN lookup is the
        answer "none", ``[]``, so `velocity.broker.contracts.qualify` says ``NOT_FOUND`` on the Gateway too (Juno's
        S13-P06 round 1, P3-1). On a CUSIP lookup it still raises, an unreadable answer: whether IBKR gives the same
        code to an account without its CUSIP data is UNVERIFIED (task 7), and a missing entitlement must not read as
        "no such stock" (Kai's self-review). Every other request error raises."""
        return self._contracts_by_id(id_type, lookup_id(id_type, id_value))

    @_reads
    def _contracts_by_id(self, id_type: str, id_value: str) -> list[ContractDetails]:
        self._up()
        try:
            found = self.ib.reqContractDetails(self.api.Contract(secType="STK", exchange="SMART", secIdType=id_type,
                                                                 secId=id_value))
        except Exception as exc:
            if id_type != "ISIN" or not _no_definition(exc, self.api):
                raise
            found = []
        arrived = self._up()  # still linked after the answer, else ConnectionError
        return [_details(details, arrived, strict=True) for details in found]

    @_reads
    def market_rule(self, rule_id: int) -> tuple[PriceIncrement, ...]:
        """IBKR's market rule ``rule_id`` as bands, lowest edge first (``reqMarketRule``; S13-P06, for S13-P08's tick
        rounding through `velocity.broker.contracts.with_market_rule`). ``()`` when IBKR does not answer in ib_async's
        1-second wait or a band cannot be read (`_bands`): the tick is then unknown, never guessed."""
        self._up()
        return _bands(self.ib.reqMarketRule(rule_id))

    @_reads
    def delayed_price(self, con_id: int) -> DelayedPrice | None:
        """IBKR's free delayed last trade for ``con_id`` (S13-P05; D5, D6), from one snapshot: never a live quote.

        It asks for delayed data before each snapshot (`ReadOnlyIB`'s pinned calls), so no reader asks for paid data.
        ``known_at`` is the time after the snapshot returned, and the link must still be up then (an 1100 during the
        request leaves ib_async's copy unrefreshed). None when IBKR shows no last trade: ib_async keeps an unset
        price as NaN and IBKR's empty price is -1 (PROVEN in ib_async 2.1.0's ``Ticker`` and ``priceSizeTick``).
        The delayed last arrives as IBKR's tick 68 in ib_async's ``last``, its time as tick 88 in
        ``delayedLastTimestamp`` (UTC-aware); a live tick (4) uses the same ``last``, so the price is labelled delayed
        whatever came (`DelayedPrice`).

        **Only this snapshot's answer counts** (Juno's S13-P05 review, P2-1): ib_async reuses one ``Ticker`` per conId
        for the session, so the fields read (`SNAPSHOT_FIELDS`) are cleared before the request, and a ticker that
        ib_async did not stamp during it (no tick came) is None. A trade time with no price (tick 88 without tick 68)
        is then None too, never an earlier price made to look fresh. The trade time is tick 88's only: a live trade's
        (tick 45, ``lastTimestamp``) is never paired with a price that may be delayed, so a price without tick 88 has
        no age (no fresh reference for rule P). Whether IBKR answers a delayed snapshot for every US stock, with both
        tick 68 and tick 88, is UNVERIFIED until S17 paper (V13-09)."""
        self._up()
        contract = self.api.Contract(conId=con_id, exchange="SMART")
        cached = self.ib.ticker(contract)  # None before this session's first snapshot of the conId
        if cached is not None:
            for name, empty in SNAPSHOT_FIELDS.items():
                setattr(cached, name, empty)
        self.ib.reqMarketDataType()
        tickers = list(self.ib.reqTickers(contract))
        known_at = self._up()  # still linked after the snapshot, else ConnectionError
        if len(tickers) != 1:
            raise BrokerDataError(f"conId {con_id}: {len(tickers)} snapshots for one request")
        ticker = tickers[0]
        if getattr(ticker, "time", None) is None:  # not stamped during this request: IBKR sent no tick
            return None
        price = opt_decimal(getattr(ticker, "last", None), "last")
        if price is None or price <= 0:
            return None
        stamp = getattr(ticker, "delayedLastTimestamp", None)
        kind = getattr(ticker, "marketDataType", None)
        return DelayedPrice(con_id, price, None if stamp is None else _time(stamp, "trade time"), known_at,
                            kind if type(kind) is int else None)


Status = Callable[[Any], "PlaceResult | None"]  # one of IBKR's status reports -> a result, or None (not yet clear)
WRITER_MODES = frozenset({Mode.PAPER, Mode.LIVE})  # ARCHITECTURE §2.1: the only modes with a writer (the wiring's)
# The live writer of each client object in this process (review P3-4): a second one would start with an empty
# duplicate-intent set. Keyed by the client's id (a writer holds its client, so the id is not reused while it lives);
# a writer that is gone drops out by itself and frees its client.
_WRITERS: weakref.WeakValueDictionary[int, IbkrWriter] = weakref.WeakValueDictionary()


@dataclass(frozen=True, eq=False)
class IbkrWriter:
    """`BrokerWriter` over a connected ib_async ``IB`` (ADR-016 rule 5, ADR-017 rules 1, 4, 6, 7). Built only by
    `velocity.broker.wiring` in PAPER and LIVE.

    - ``client_id`` is the mode's one fixed ``broker.client_id`` (ADR-017 rule 7); the connection must use it.
    - ``mode`` is the process's mode (`Mode.PAPER` or `Mode.LIVE`); an intent made in another mode is refused
      (``MODE_MISMATCH``; risk checks it too, review P3-8).
    - ``contract_of`` is the reader's ``contract``: before a new order is sent its conId must be a USD stock on a US
      venue whose ``VENUE:TICKER`` is the intent's ``security_id`` (``CONTRACT_MISMATCH`` otherwise, or when the
      lookup fails: unconfirmed is not confirmed).
    - ``connected()`` is the connection's send gate (`velocity.broker.gateway.GatewayConnection.sendable`: true only
      in ``CONNECTED``, so never during 1100, 1101 or a logout, nor after a reconnect before a fresh read), ANDed with
      the client's.
    - ``wait_steps`` × ``step`` seconds of ``IB.sleep`` is how long a send waits for IBKR's answer before `Unknown`;
      a refused order also waits it out, so that a working status after the refusal code is seen (review P1-2).
    - One writer per client object while it lives (review P3-4): the Gateway connection (S13-P05) keeps its one
      `Broker` across reconnects and never builds a second writer for the same client.
    - **Frozen** (review R2-7): no field can be reassigned after ``__post_init__`` checked loopback, mode and one
      writer per client; only the two guard sets change, inside. The client's ``host`` and ``port`` at construction
      (the ones the wiring checked against the settings) are kept, and every send checks them again: ib_async
      keeps the last host and port after a disconnect and ``connectAsync`` sets them anew, so a reconnect to another
      Gateway is `Refused(NOT_CONNECTED)` and sends nothing.
    """

    ib: Any
    client_id: int
    mode: Mode
    contract_of: Callable[[int], ContractDetails | None]
    now: Callable[[], dt.datetime]
    connected: Callable[[], bool]
    wait_steps: int = 40
    step: float = 0.25
    api: Any = None
    _sent: set[str] = field(default_factory=set, repr=False)
    _order_ids: set[int] = field(default_factory=set, repr=False)
    _gateway: tuple[Any, Any] = field(default=(None, None), init=False, repr=False)  # the client's (host, port)

    def __post_init__(self) -> None:
        if not client_id_ok(self.client_id):
            raise ValueError("client_id must be 1-999 and never 17 (ADR-017 rule 7; 17 is the read-only checks')")
        if type(self.mode) is not Mode or self.mode not in WRITER_MODES:
            raise ValueError(f"a writer exists only in PAPER and LIVE, not {self.mode!r} (ARCHITECTURE §2.1)")
        if not callable(self.connected):
            raise ValueError("the writer needs the connection's link state (review P1-1)")
        gateway = self._session()
        if not is_loopback(gateway[0]):
            raise ValueError("a writer sends only through a Gateway on its own machine: the connection's host is not "
                             "a loopback address (ADR-017 rule 1, ADR-014 rule 3; review P2-2)")
        if _WRITERS.get(id(self.ib)) is not None:
            raise ValueError("this connection already has a writer: one per connection in a process, so the "
                             "duplicate-intent guard sees every send (review P3-4)")
        object.__setattr__(self, "_gateway", gateway)
        if self.api is None:
            object.__setattr__(self, "api", _api())
        _WRITERS[id(self.ib)] = self

    # -- guards (each sends nothing) --------------------------------------------------------------------------
    def _session(self) -> tuple[Any, Any]:
        """The ``host`` and ``port`` the client is connected to now (ib_async keeps them on ``IB.client``)."""
        session = getattr(self.ib, "client", None)
        return getattr(session, "host", None), getattr(session, "port", None)

    def _linked(self) -> bool:
        """The link is up (`_link`) and the client is still on the Gateway this writer was built for (review R2-7)."""
        try:
            same = self._session() == self._gateway
        except Exception:
            return False
        return same and _link(self.ib, self.connected)

    def _client_matches(self, client_id: int) -> bool:
        session = getattr(getattr(self.ib, "client", None), "clientId", None)
        return client_id == self.client_id and session == self.client_id

    def _known(self, order_id: int) -> Any:
        """This client's trade with ``order_id`` in this session, or None; raises when the session cannot be read."""
        found = [tr for tr in self.ib.trades()
                 if int(tr.order.orderId) == order_id and int(tr.order.clientId) == self.client_id]
        return found[-1] if found else None

    def _order_id_free(self, order_id: int) -> bool:
        """No order this writer sent, and no order of this client in this session, has ``order_id``. IBKR, and
        ib_async's ``placeOrder``, treat a known order id as a modify of that order, so a new intent with a reused id
        could change a working order (ADR-017 evidence 8). The writer remembers every id it sent, also one whose
        ``placeOrder`` raised before ib_async kept the trade (review P3-5). The planned id is strictly increasing from
        ``nextValidId`` (S13-P08), which also covers an earlier session's orders; this is the writer's own guard. A
        failed check is not free."""
        if order_id in self._order_ids:
            return False
        try:
            return self._known(order_id) is None
        except Exception:
            return False

    def _contract_ok(self, intent: OrderIntent) -> bool:
        try:
            details = self.contract_of(intent.con_id)
        except Exception:
            return False
        # the one contract rule (`contracts.refusal`: STK, USD, a US venue), and the intent's VENUE:TICKER (review P3-8)
        return (details is not None and details.con_id == intent.con_id and refusal(details) is None
                and details.security_id == intent.security_id)

    def _build(self, intent: OrderIntent) -> tuple[Any, Any]:
        """The ib_async contract and order for a new intent; ValueError for one it cannot build: GTD, a price off the
        float grid, or a price the order type does not use (review P3-6: never sent for IBKR to ignore or misread), or a
        native TRAIL, which ``OrderIntent`` already refuses (S11-P08 review, should-fix 3; checked again here)."""
        if intent.tif is TimeInForce.GTD:
            raise ValueError("GTD needs an expiry time the intent does not carry yet (S13-P08)")
        if intent.order_type is OrderType.TRAILING_STOP:
            raise ValueError("Velocity sends no native TRAIL (S11-P08 review, should-fix 3)")
        uses = {OrderType.LIMIT: "limit", OrderType.STOP: "stop"}.get(intent.order_type)
        extra = [name for name in ("limit", "stop", "trail") if name != uses and getattr(intent, name) is not None]
        if extra:
            raise ValueError(f"a {intent.order_type.value} order uses no {', '.join(extra)}")
        kind = IBKR_ORDER_TYPES[intent.order_type]
        tif = "OPG" if intent.order_type is OrderType.MARKET_ON_OPEN else intent.tif.value  # MKT + OPG = at the open
        fields: dict[str, Any] = dict(
            orderId=intent.order_id, clientId=self.client_id, action=intent.side.value,
            totalQuantity=float(intent.quantity), orderType=kind, tif=tif, orderRef=intent.intent_id,
            outsideRth=False, transmit=True)  # ADR-017 rule 4: regular hours only, never left untransmitted
        if intent.order_type is OrderType.LIMIT:
            fields["lmtPrice"] = _price(intent.limit)  # type: ignore[arg-type]
        if intent.order_type is OrderType.STOP:
            fields["auxPrice"] = _price(intent.stop)  # type: ignore[arg-type]
        if intent.oca_group is not None:
            fields.update(ocaGroup=intent.oca_group, ocaType=1)  # ADR-018: cancel the rest, with block
        contract = self.api.Contract(conId=intent.con_id, secType="STK", currency="USD", exchange=intent.route)
        return contract, self.api.Order(**fields)

    # -- the wait for IBKR's answer ---------------------------------------------------------------------------
    def _scan(self, new: list[Any], status: Status, what: str, on_code: dict[int, Callable[[], PlaceResult]] | None,
              fill: Callable[[], PlaceResult] | None, doubt: bool) -> tuple[PlaceResult | None, Any]:
        """One read of the entries since the call, in order: a result, or None; and the first error entry seen.

        Only IBKR's status reports are read as statuses (see the module text); a fill entry gives ``fill()``. With
        ``doubt`` (a place or an amend), a success after an error is `Unknown` (IBKR works the order, but not as sent
        without comment) and a failure is `Rejected` with the error's code. A cancel's success or failure after an
        error stands: IBKR's own report says the order is cancelled or filled."""
        error = None
        for entry in new:
            code = _code(entry)
            if code and entry.status == "ValidationError":
                continue  # a warning: the order may be live
            if code:
                if on_code and code in on_code:
                    return on_code[code](), error
                error = error or entry  # its status is ib_async's local mark, not IBKR's: never read as a status
                continue
            message = entry.message or ""
            if message.startswith(FILL):
                result = fill() if fill is not None else None  # its status is ib_async's, perhaps its Cancelled mark
            elif message in IBKR_STATUS:
                result = status(entry)
            else:
                continue  # an entry ib_async wrote itself
            if result is None:
                continue
            if error is None or not doubt:
                return result, error
            if isinstance(result, Acknowledged):
                seen = message if message.startswith(FILL) else entry.status
                return Unknown(f"IBKR answered error {_code(error)} and then {seen} for the {what}; reconciliation "
                               "decides", self.now()), error
            return Rejected(str(_code(error)), redact(error.message), self.now()), error  # IBKR's status confirms it
        return None, error

    def _await(self, trade: Any, mark: int, status: Status, what: str, *,
               on_code: dict[int, Callable[[], PlaceResult]] | None = None, refusals: frozenset[int] = frozenset(),
               confirmed: Callable[[], bool] | None = None, fill: Callable[[], PlaceResult] | None = None,
               settle: Callable[[], PlaceResult | None] | None = None, doubt: bool = True) -> PlaceResult:
        """Read the entries IBKR's answers add to ``trade.log`` after ``mark``, before each ``IB.sleep`` and once
        after the last (review P3-3).

        - ``status(entry)`` reads one of IBKR's status reports, and ``fill()`` answers a fill entry. A success with no
          error before it ends the wait, and so does a failure; after an error, see `_scan`.
        - An error entry (not a warning) never ends the wait by itself (review P1-2), unless ``on_code`` names its
          code. If no status follows it, it is `Rejected` at the end only for a code in ``refusals`` and only when
          ``confirmed()`` (if given) agrees; any other code is `Unknown`.
        - When the wait ends with no answer and no code at all (no error, no warning), ``settle()`` (if given) may
          answer from one fresh read (review R2-1); its answer stands only if no code came during that read either.
        """
        error = None
        for step in range(self.wait_steps + 1):
            if step:
                self.ib.sleep(self.step)
            result, error = self._scan(list(trade.log[mark:]), status, what, on_code, fill, doubt)
            if result is not None:
                return result
        seconds = f"{self.wait_steps * self.step:.0f} s"
        if error is not None:
            code = _code(error)
            if code in refusals and (confirmed is None or confirmed()):
                return Rejected(str(code), redact(error.message), self.now())
            return Unknown(f"IBKR error {code} for the {what} and no status after it in {seconds}; ib_async marks the "
                           "trade cancelled after any error, so reconciliation decides", self.now())
        def codes() -> str:
            return ", ".join(sorted({str(_code(e)) for e in trade.log[mark:] if _code(e)}))

        detail = f"no clear answer from IBKR for the {what} in {seconds}"
        if warnings := codes():
            detail += f" (warnings {warnings})"
        elif settle is not None:
            settled = settle()
            late = codes()
            if settled is not None and not late:
                return settled
            detail += f"; IBKR sent code {late} during the fresh read" if late else "; a fresh read does not show it"
        return Unknown(detail, self.now())

    # -- BrokerWriter -----------------------------------------------------------------------------------------
    def place(self, intent: OrderIntent) -> PlaceResult:
        if intent.amends is not None:
            return Refused(IS_AN_AMEND, self.now())  # an amend goes through amend(), never place()
        if intent.intent_id in self._sent:
            return Refused(DUPLICATE_INTENT, self.now())
        if intent.mode != self.mode.value:
            return Refused(MODE_MISMATCH, self.now())
        if not self._linked():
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
        self._order_ids.add(intent.order_id)
        try:
            trade = self.ib.placeOrder(contract, order)
            mark = len(trade.log)  # after placeOrder's own PendingSubmit entry

            def working() -> PlaceResult:
                perm = int(getattr(trade.order, "permId", 0) or 0) or None
                return Acknowledged(BrokerRef(intent.intent_id, intent.order_id, self.client_id, perm), self.now())

            def acked(entry: Any) -> PlaceResult | None:
                if entry.status in WORKING or entry.status == "Filled":
                    return working()
                if entry.status in CANCELLED:
                    return Rejected(entry.status, "IBKR cancelled the order on arrival", self.now())
                return None  # Inactive, PendingSubmit: not yet clear

            return self._await(trade, mark, acked, "order", refusals=REFUSALS, fill=working)
        except Exception as exc:  # a transport error after the request may have left: never raised (ADR-016 rule 5)
            return Unknown(f"the client raised {type(exc).__name__} while sending", self.now())

    def _cancel_pending(self, order_id: int) -> bool:
        """This client's trade with ``order_id`` shows ``PendingCancel``: ib_async's mark when a cancel left in this
        session and no answer came yet, or IBKR's own report. After a reconnect the fresh read of open orders brings
        IBKR's status for each order, which replaces the mark (INFERRED from ib_async 2.1.0's ``wrapper.orderStatus``;
        UNVERIFIED until S17), so a cancel lost with the link goes out again once the link is ``CONNECTED``.
        Unreadable is not pending: the cancel goes out, since it only lowers risk and IBKR refuses a second one."""
        try:
            trade = self._known(order_id)
        except Exception:
            return False
        return trade is not None and getattr(trade.orderStatus, "status", None) == "PendingCancel"

    def cancel(self, broker_ref: BrokerRef) -> PlaceResult:
        """A cancel's error code alone is never `Rejected` (review P1-2): IBKR's cancel errors (10147 not found, 10148
        or 161 not cancellable) do not say whether the order still works, so they are `Unknown` and the cancel may be
        sent again once reconciliation shows the order working (ARCHITECTURE §4.2). While the order's cancel is
        pending (``PendingCancel``) nothing is sent again, `Refused(CANCEL_PENDING)`: the engine loop asks at every
        event, twice at a close, and IBKR's answer to the first request is still to come (Juno's S13-P03 review,
        P3-5). After an error ib_async marks the trade ``Cancelled``, so a cancel after an `Unknown` with a code goes
        out again, as §4.2 allows."""
        if not self._linked():
            return Refused(NOT_CONNECTED, self.now())
        if not self._client_matches(broker_ref.client_id):
            return Refused(CLIENT_ID_MISMATCH, self.now())  # IBKR binds an order id to its client id
        if self._cancel_pending(broker_ref.order_id):
            return Refused(CANCEL_PENDING, self.now())
        try:
            trade = self.ib.cancelOrder(self.api.Order(orderId=broker_ref.order_id, clientId=broker_ref.client_id,
                                                       permId=broker_ref.perm_id or 0))
            if trade is None:  # this session does not track the order: the cancel left, its answer cannot be seen
                return Unknown("cancel sent for an order this session does not track; reconciliation decides",
                               self.now())
            mark = len(trade.log)  # after cancelOrder's own entry: IBKR answers only while IB.sleep runs

            def cancelled(entry: Any) -> PlaceResult | None:
                if entry.status in CANCELLED:
                    return Acknowledged(_ref(trade.order), self.now())
                if entry.status == "Filled":
                    return Rejected("FILLED", "the order filled before the cancel", self.now())
                return None

            return self._await(trade, mark, cancelled, "cancel", doubt=False,
                               on_code={ORDER_CANCELED: lambda: Acknowledged(_ref(trade.order), self.now())})
        except Exception as exc:
            return Unknown(f"the client raised {type(exc).__name__} while cancelling", self.now())

    def _stops(self, intent: OrderIntent) -> list[Any]:
        """A fresh read of IBKR's open orders: the working SELL STPs with the amend's ``orderRef`` and conId."""
        return [tr for tr in self.ib.reqAllOpenOrders()
                if tr.order.orderRef == intent.amends and tr.order.orderType == "STP"
                and tr.order.action == Side.SELL.value and int(tr.contract.conId) == intent.con_id
                and tr.orderStatus.status in WORKING | NOT_YET_WORKING]

    def amend(self, intent: OrderIntent) -> PlaceResult:
        """Modify the working protective stop in place (ADR-017 rule 6): same order id, client id and ``orderRef``
        (the stop's, ``intent.amends``), never a cancel first. The guards, compare-and-set included, read IBKR's
        open orders fresh, as the fake does its book (``velocity/broker/fake.py``). A refusal code is `Rejected`
        only when a second fresh read shows the old stop still working at the values it had before the send
        (review P1-2): `Rejected` here means "the old stop keeps working" (ARCHITECTURE §4.2). A wait that ends with
        no answer and no code at all also takes one fresh read: `Acknowledged` only if it shows exactly one working
        stop, this order id and client, at the amend's targets (review R2-1: ib_async logs no answer to a price-only
        modify of a ``PreSubmitted`` stop); otherwise `Unknown`."""
        if intent.amends is None:
            return Refused(NOT_AN_AMEND, self.now())
        if intent.mode != self.mode.value:
            return Refused(MODE_MISMATCH, self.now())
        if not self._linked():
            return Refused(NOT_CONNECTED, self.now())
        try:
            targets = self._stops(intent)
        except Exception:
            return Refused(NOT_CONNECTED, self.now())  # no fresh read, so no amend: nothing was sent
        if len(targets) != 1 or int(targets[0].order.orderId) != intent.order_id:
            return Refused(AMEND_TARGET_UNKNOWN, self.now())  # none, a duplicate, or another order id
        target = targets[0]
        if int(target.order.clientId) != self.client_id or not self._client_matches(intent.client_id):
            return Refused(CLIENT_ID_MISMATCH, self.now())

        def values(trade: Any) -> tuple[Decimal, int]:
            return (decimal_of(trade.order.auxPrice, "auxPrice"),
                    whole_shares(trade.order.totalQuantity, "totalQuantity"))

        try:
            working = values(target)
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

        def at_targets(trade: Any) -> bool:
            try:
                return values(trade) == (intent.stop, intent.quantity)
            except BrokerDataError:
                return False

        def old_stop_works() -> bool:
            try:
                found = [tr for tr in self._stops(intent) if int(tr.order.orderId) == intent.order_id]
                return len(found) == 1 and values(found[0]) == working
            except Exception:
                return False

        def applied_now() -> PlaceResult | None:
            """One fresh read (review R2-1): the one working stop, this order id and client, at the amend's targets.
            The writer sent a copy, so only IBKR's ``openOrder`` echo writes these prices: this is IBKR's word."""
            try:
                found = self._stops(intent)
                one = found[0] if len(found) == 1 else None
                if (one is not None and int(one.order.orderId) == intent.order_id
                        and int(one.order.clientId) == self.client_id and one.orderStatus.status in WORKING
                        and at_targets(one)):
                    return Acknowledged(ref, self.now())
            except Exception:
                pass
            return None

        try:
            trade = self.ib.placeOrder(target.contract, modified)  # ib_async returns the same trade for a modify
            mark = len(trade.log)  # after placeOrder's own Modify entry: IBKR answers only while IB.sleep runs

            def modified_ok(entry: Any) -> PlaceResult | None:
                if entry.status in WORKING and at_targets(trade):
                    return Acknowledged(ref, self.now())
                return None

            return self._await(trade, mark, modified_ok, "modify", refusals=REFUSALS, confirmed=old_stop_works,
                               settle=applied_now, on_code={ORDER_CANCELED: lambda: Unknown(
                                   "IBKR reported the stop cancelled (202) after the modify; reconciliation decides",
                                   self.now())})
        except Exception as exc:
            return Unknown(f"the client raised {type(exc).__name__} while modifying", self.now())
