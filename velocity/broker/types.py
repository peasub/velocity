"""Order-path value types shared by execution and the broker (ARCHITECTURE §4.1, §5; DATA_CONTRACTS §4).

Pure data: nothing here connects to anything. Money is Decimal, quantities are int shares (ADR-007), and every time
is timezone-aware UTC (ADR-008): a naive time raises. The read records (S13-P04: ``AccountSnapshot``,
``BrokerPosition``, ``BrokerOrder``, ``Execution``, ``ContractDetails``) carry the time Velocity learned them
(``as_of``, or ``known_at`` for an execution), so reconciliation and risk know how fresh each read is.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any, Callable, Iterable, TypeVar
from zoneinfo import ZoneInfo

from velocity.data.bars import as_utc
from velocity.reporting.redact import mask_account

US_ROUTES = frozenset({"SMART", "NYSE", "NASDAQ", "AMEX", "ARCA", "BATS"})  # D1: never a Canadian venue
ACCOUNT_ID = re.compile(r"(DU|U)\d+")  # risk's and the loader's pattern (a test keeps the three equal); fullmatch
NEW_YORK = ZoneInfo("America/New_York")  # an execution's session is its New York date (regular hours only, ADR-017)
R = TypeVar("R")


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    """The engine's set (`velocity.engine.fills.Kind`); a test keeps the two equal (review P04-12). `OrderIntent`
    refuses TRAILING_STOP for every purpose: the engine's trailing stop is the model of an amended STP, never sent as
    IBKR's native TRAIL (Juno's S11-P08 review, should-fix 3)."""

    MARKET_ON_OPEN = "MOO"
    LIMIT = "LMT"
    STOP = "STP"
    TRAILING_STOP = "TRAIL"


# How IBKR writes each type (its ``orderType`` text); a market-on-open is a MKT order with time in force OPG. The
# IBKR adapter sends these and the fake reports them, so a reader shows the same text for the same order (S13-P04).
IBKR_ORDER_TYPES = {OrderType.MARKET_ON_OPEN: "MKT", OrderType.LIMIT: "LMT", OrderType.STOP: "STP",
                    OrderType.TRAILING_STOP: "TRAIL"}


def client_id_ok(value: object) -> bool:
    """The mode's fixed API client id: 1-999 and never 17, which the read-only checks use (ADR-017 rule 7,
    docs/CONFIG_SCHEMA.md). Shared by `OrderIntent` and `velocity.broker.ibkr.IbkrWriter`."""
    return not isinstance(value, bool) and isinstance(value, int) and 1 <= value <= 999 and value != 17


class Purpose(str, Enum):
    ENTRY = "ENTRY"
    PROTECTIVE = "PROTECTIVE"  # the position's one resting stop, or an amend of it
    EXIT = "EXIT"  # TRIM or full exit


class TimeInForce(str, Enum):
    DAY = "DAY"
    GTC = "GTC"
    GTD = "GTD"


@dataclass(frozen=True)
class OrderIntent:
    """What Velocity means to send, written and fsynced before any broker call (ARCHITECTURE §5 rule 1).

    `intent_id` is IBKR's `orderRef`. `order_id` is the planned IBKR order id and `client_id` the connection's
    fixed id, both recorded before the send so reconciliation has a second match key (review P04-6).
    An amend intent names the stop it changes in `amends` (the stop's own intent id) and the working values it
    was computed from (`from_stop`, `from_quantity`), so a stale amend is refused instead of applied
    (compare-and-set, review S04-P09 M3).
    """

    intent_id: str
    approval_id: str
    decision_id: str
    leg: str
    purpose: Purpose
    con_id: int
    security_id: str
    side: Side
    quantity: int
    order_type: OrderType
    tif: TimeInForce
    valid_for_session: dt.date
    mode: str
    client_id: int
    order_id: int
    limit: Decimal | None = None
    stop: Decimal | None = None
    trail: Decimal | None = None
    oca_group: str | None = None
    amends: str | None = None
    from_stop: Decimal | None = None
    from_quantity: int | None = None
    route: str = "SMART"
    sec_type: str = "STK"
    currency: str = "USD"

    def __post_init__(self) -> None:
        for name in ("intent_id", "approval_id", "decision_id", "leg", "security_id", "mode"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name):
                raise ValueError(f"{name} must be a non-empty string")
        if isinstance(self.quantity, bool) or not isinstance(self.quantity, int) or self.quantity <= 0:
            raise ValueError("quantity must be a positive int")
        if self.sec_type != "STK" or self.currency != "USD" or self.route not in US_ROUTES:
            raise ValueError("only USD stocks on a US route (D1, SC-6)")
        if not client_id_ok(self.client_id):
            raise ValueError("client_id must be 1-999 and never 17 (docs/CONFIG_SCHEMA.md)")
        if self.order_id <= 0:
            raise ValueError("order_id must be positive")
        for name in ("limit", "stop", "trail"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, Decimal) or not value.is_finite() or value <= 0):
                raise ValueError(f"{name} must be a positive finite Decimal")
        needs = {OrderType.LIMIT: self.limit, OrderType.STOP: self.stop}
        if self.order_type in needs and needs[self.order_type] is None:
            raise ValueError(f"a {self.order_type.value} order needs its price")
        if self.purpose is Purpose.PROTECTIVE and (self.side is not Side.SELL or self.order_type is not OrderType.STOP):
            raise ValueError("a protective order is a SELL STP (ADR-017)")
        if self.order_type is OrderType.TRAILING_STOP:  # any purpose: entry and exit too
            # The engine's TRAIL models ADR-017's SELL STP amended after each close; IBKR's native TRAIL trails every
            # tick from its fill, so it would sit elsewhere (Remy's S11-P08 finding 4; docs/PARITY.md)
            raise ValueError("Velocity sends no native TRAIL: a trailing stop is a SELL STP amended after each close "
                             "(ADR-017 rule 6; S11-P08 review, should-fix 3)")
        if self.amends is not None and self.purpose is not Purpose.PROTECTIVE:
            raise ValueError("only a protective stop can be amended")
        if self.amends is None:
            if self.from_stop is not None or self.from_quantity is not None:
                raise ValueError("from_stop and from_quantity belong to an amend only")
        else:
            if (not isinstance(self.from_stop, Decimal) or not self.from_stop.is_finite() or self.from_stop <= 0
                    or isinstance(self.from_quantity, bool) or not isinstance(self.from_quantity, int)
                    or self.from_quantity <= 0):
                raise ValueError("an amend needs the working stop's from_stop and from_quantity (compare-and-set)")


@dataclass(frozen=True)
class BrokerRef:
    order_ref: str
    order_id: int
    client_id: int
    perm_id: int | None = None


@dataclass(frozen=True)
class Acknowledged:
    broker_ref: BrokerRef
    at: dt.datetime


@dataclass(frozen=True)
class Rejected:
    """IBKR refused the order."""

    code: str
    text: str
    at: dt.datetime


@dataclass(frozen=True)
class Refused:
    """Velocity refused before sending: this call sent nothing."""

    code: str
    at: dt.datetime


@dataclass(frozen=True)
class Unknown:
    """The request may have left; only reconciliation resolves it (ARCHITECTURE §5)."""

    detail: str
    at: dt.datetime


PlaceResult = Acknowledged | Rejected | Refused | Unknown

# Refused codes (ARCHITECTURE §4.2)
DUPLICATE_INTENT = "DUPLICATE_INTENT"
CONTRACT_MISMATCH = "CONTRACT_MISMATCH"
NOT_CONNECTED = "NOT_CONNECTED"
NOT_AN_AMEND = "NOT_AN_AMEND"  # amend() given a new order (no `amends`)
IS_AN_AMEND = "IS_AN_AMEND"  # place() given an amend intent
AMEND_STALE = "AMEND_STALE"  # the working stop matches neither the amend's from-values nor its targets
AMEND_TARGET_UNKNOWN = "AMEND_TARGET_UNKNOWN"
CLIENT_ID_MISMATCH = "CLIENT_ID_MISMATCH"
WOULD_LOOSEN = "WOULD_LOOSEN"
ORDER_ID_IN_USE = "ORDER_ID_IN_USE"  # IBKR reads a known order id as a modify of that order: never sent as new
UNSUPPORTED_ORDER = "UNSUPPORTED_ORDER"  # an order the adapter cannot build (GTD, a price off the float grid, or a
# price the order type does not use)
MODE_MISMATCH = "MODE_MISMATCH"  # the intent was made in another mode than the writer's (S13-P04 review P3-8)
CANCEL_PENDING = "CANCEL_PENDING"  # cancel(): IBKR's latest status for the order is PendingCancel, so a
# cancel is on its way; none is sent again (Juno's S13-P03 review, P3-5)


# ---------------------------------------------------------------------------------------------------------------
# Read records (S13-P04; ARCHITECTURE §4.1, §4.2; ADR-016 rule 6)


class OutsideApiWindow(LookupError):
    """``executions(since)`` was asked for a time before today's session start. IBKR's API returns only the current
    day (research 10 §2.6), so the reader never answers "none" for a window it cannot see; earlier days come from
    Flex (``velocity.broker.flex``)."""


class BrokerDataError(ValueError):
    """IBKR sent a value Velocity cannot represent exactly (a fractional share count, a non-finite price, a naive
    time). The read fails closed rather than round or guess (ADR-007, ADR-008)."""


def utc(t: dt.datetime, name: str) -> dt.datetime:
    """``t`` in UTC; a naive or non-datetime value raises ValueError (ADR-008, ``velocity.data.bars.as_utc``)."""
    if not isinstance(t, dt.datetime):
        raise ValueError(f"{name} must be a timezone-aware datetime (ADR-008)")
    return as_utc(t, name)


UNSET = 1e300  # ib_async's UNSET_DOUBLE is sys.float_info.max: anything this large is "no value"


def opt_decimal(value: Any, name: str) -> Decimal | None:
    """IBKR's float or text as a Decimal, through ``str`` (the float edge, ADR-007); None for an unset, empty or
    non-finite value; text that is not a number raises `BrokerDataError`. Shared by the IBKR and Flex adapters."""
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


def decimal_of(value: Any, name: str) -> Decimal:
    """As `opt_decimal`, but a missing value raises `BrokerDataError` (fail closed)."""
    number = opt_decimal(value, name)
    if number is None:
        raise BrokerDataError(f"{name}: IBKR sent no value")
    return number


def whole_shares(value: Any, name: str) -> int:
    """A share count as an int; a fractional one raises `BrokerDataError` (whole shares; never rounded)."""
    number = decimal_of(value, name)
    if number != number.to_integral_value():
        raise BrokerDataError(f"{name}: {number} is not a whole number of shares")
    return int(number)


def account_kind(account_id: object) -> str | None:
    """PAPER for a full ``DU…`` id, LIVE for a full ``U…`` id, None for anything else: unknown fails closed, as
    ``velocity.risk.account.account_kind`` (which risk uses; this copy lets the broker label a snapshot without
    importing risk, ARCHITECTURE §2.2's dependency direction)."""
    if not isinstance(account_id, str) or not ACCOUNT_ID.fullmatch(account_id):
        return None
    return "PAPER" if account_id.startswith("DU") else "LIVE"


def _money(value: object, name: str, *, positive: bool = False, optional: bool = False) -> None:
    if value is None and optional:
        return
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError(f"{name} must be a finite Decimal")
    if positive and value <= 0:
        raise ValueError(f"{name} must be > 0")


def _int(value: object, name: str, *, minimum: int | None = None) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")


def _text(value: object, name: str, *, empty: bool = False) -> None:
    if not isinstance(value, str) or (not empty and not value):
        raise ValueError(f"{name} must be {'a' if empty else 'a non-empty'} string")


@dataclass(frozen=True)
class AccountSnapshot:
    """One read of the connected account. ``account_id`` is the full id, which only risk compares with the
    allow-list (ADR-002 rule 4); it is kept out of ``repr`` and every other module shows ``masked`` (ADR-002 rule 7).
    ``kind`` is PAPER, LIVE or None (unknown: risk refuses, RK-5). ``tags`` names the broker field each amount came
    from, as ``(("cash", "TotalCashValue"), …)``, since IBKR's tags measure different things (the USD balance or the
    whole account) and which one IBKR reports is UNVERIFIED until S13-P12 (Juno's S13-P04 review, P3-9); empty for a
    fake."""

    account_id: str = field(repr=False)
    currency: str
    cash: Decimal
    settled_cash: Decimal
    net_liquidation: Decimal
    as_of: dt.datetime
    tags: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        _text(self.account_id, "account_id")
        _text(self.currency, "currency")
        for name in ("cash", "settled_cash", "net_liquidation"):
            _money(getattr(self, name), name)
        if not isinstance(self.tags, tuple) or not all(
                isinstance(p, tuple) and len(p) == 2 and all(isinstance(s, str) and s for s in p) for p in self.tags):
            raise ValueError("tags must be (amount, broker tag) pairs of text")
        object.__setattr__(self, "as_of", utc(self.as_of, "as_of"))

    @property
    def kind(self) -> str | None:
        return account_kind(self.account_id)

    @property
    def masked(self) -> str:
        return mask_account(self.account_id)


@dataclass(frozen=True)
class BrokerPosition:
    """A position IBKR reports (IBKR is the truth for holdings). ``quantity`` is whole shares, and may be negative:
    a short the account should never hold is still reported, never hidden (SC-1; reconciliation, §5.3)."""

    con_id: int
    symbol: str
    quantity: int
    average_cost: Decimal
    as_of: dt.datetime

    def __post_init__(self) -> None:
        _int(self.con_id, "con_id", minimum=1)
        _text(self.symbol, "symbol")
        _int(self.quantity, "quantity")
        _money(self.average_cost, "average_cost")
        object.__setattr__(self, "as_of", utc(self.as_of, "as_of"))


@dataclass(frozen=True)
class BrokerOrder:
    """An order IBKR shows, Velocity's or not. ``order_ref`` is empty for an order without one (a FOREIGN_ORDER,
    §5.3). ``side`` and ``order_type`` are IBKR's own text (``BUY``, ``SELL``, ``SSHORT``; ``STP``, ``LMT``,
    ``STP LMT`` …), so an order outside Velocity's set is still seen as it is. ``status`` is IBKR's status text.
    ``oca_group`` is IBKR's ``ocaGroup`` (None when IBKR shows none), so reconciliation can see whether an exit and its
    stop are in one group on IBKR's word as well as the ledger's (S14-P03 design §6.4 (ii), P3-7; that IBKR then lets
    only one of them fill is UNVERIFIED until S17)."""

    order_ref: str
    broker_ref: BrokerRef
    con_id: int
    side: str
    order_type: str
    quantity: int
    filled: int
    remaining: int
    status: str
    as_of: dt.datetime
    limit: Decimal | None = None
    stop: Decimal | None = None
    oca_group: str | None = None

    def __post_init__(self) -> None:
        _text(self.order_ref, "order_ref", empty=True)
        _int(self.con_id, "con_id", minimum=1)
        _text(self.side, "side")
        _text(self.order_type, "order_type")
        for name in ("quantity", "filled", "remaining"):
            _int(getattr(self, name), name, minimum=0)
        _text(self.status, "status")
        _money(self.limit, "limit", positive=True, optional=True)
        _money(self.stop, "stop", positive=True, optional=True)
        if self.oca_group is not None:
            _text(self.oca_group, "oca_group")  # no group is None, never the empty text
        object.__setattr__(self, "as_of", utc(self.as_of, "as_of"))


@dataclass(frozen=True)
class Execution:
    """One execution (DATA_CONTRACTS §4, ``velocity.fill.v1``'s source fields). ``currency`` is the trade's (the
    contract's); ``commission`` is None until IBKR's commission report arrives, never booked as zero (S13-P10,
    `velocity.engine.executions`), and then comes with its own ``commission_currency``, which on a CAD-base account
    may differ from the trade's (UNVERIFIED until S17 paper executions). ``commission`` is a cost when positive, as
    IBKR's commission report gives it (Flex's negative ``ibCommission`` is turned round, `velocity.broker.flex`).
    ``source`` is ``API`` (today) or ``FLEX``."""

    exec_id: str
    order_ref: str
    broker_ref: BrokerRef
    con_id: int
    side: str
    quantity: int
    price: Decimal
    currency: str
    executed_at: dt.datetime
    known_at: dt.datetime
    source: str
    commission: Decimal | None = None
    commission_currency: str | None = None

    def __post_init__(self) -> None:
        _text(self.exec_id, "exec_id")
        _text(self.order_ref, "order_ref", empty=True)
        _int(self.con_id, "con_id", minimum=1)
        _text(self.side, "side")
        _int(self.quantity, "quantity", minimum=1)
        _money(self.price, "price", positive=True)
        _money(self.commission, "commission", optional=True)
        if (self.commission is None) != (self.commission_currency is None):
            raise ValueError("commission and commission_currency come together")
        if self.commission_currency is not None:
            _text(self.commission_currency, "commission_currency")
        _text(self.currency, "currency")
        if self.source not in ("API", "FLEX"):
            raise ValueError("source must be API or FLEX")
        object.__setattr__(self, "executed_at", utc(self.executed_at, "executed_at"))
        object.__setattr__(self, "known_at", utc(self.known_at, "known_at"))


EXEC_ID = re.compile(r"(?P<base>\S+)\.(?P<suffix>[0-9]+)")  # IBKR's ``ExecId``: a correction changes the final digits


def exec_id_parts(exec_id: object) -> tuple[str, int]:
    """IBKR's execution id as its base and its correction suffix (S13-P10; DATA_CONTRACTS §4, ``velocity.fill.v1``).
    IBKR changes only the digits after the final period when it corrects an execution (research 10 §2.6, [T-EXECOBJ]):
    ``0000e0d5.6576b9d3.01.02`` corrects ``0000e0d5.6576b9d3.01.01``, and the higher suffix is the newer row. The exact
    format is UNVERIFIED until S17's paper executions, so an id without a final period and digits raises
    `BrokerDataError`, never taken whole: a correction of it could not be told from a new execution (fail closed)."""
    found = EXEC_ID.fullmatch(exec_id) if isinstance(exec_id, str) else None
    if found is None:
        raise BrokerDataError(f"execution id {exec_id!r} has no correction suffix (<base>.<digits>): it cannot be "
                              "counted once (S13-P10)")
    return found["base"], int(found["suffix"])


def exec_base(exec_id: str) -> str:
    """``exec_id``'s base (`exec_id_parts`), or the id itself when it has no suffix: for counts where a second row of
    one execution is the safe side (an exposure's sales), never for the halts' money, which refuses such an id."""
    found = EXEC_ID.fullmatch(exec_id)
    return found["base"] if found else exec_id


def _suffix_or_lowest(exec_id: str) -> int:
    """The correction suffix of an IBKR execution id (``exec_id_parts``), -1 for an id without one."""
    try:
        return exec_id_parts(exec_id)[1]
    except BrokerDataError:
        return -1


def newest_rows(rows: Iterable[R], exec_id: Callable[[R], str], base: Callable[[R], str]) -> list[R]:
    """One row per execution: the highest suffix of each base (a corrected execution counts once, at its newest row,
    whatever order its rows came in; S13-P10, DATA_CONTRACTS §4). Moved unchanged from
    ``velocity.engine.live_exposure`` (S14-P03, Juno's round-2 P3-1), so risk's exposure read and the reconciler's
    ``expected`` keep one rule without the reconciler importing the engine."""
    newest: dict[str, R] = {}
    for row in rows:
        kept = newest.get(base(row))
        if kept is None or _suffix_or_lowest(exec_id(row)) > _suffix_or_lowest(exec_id(kept)):
            newest[base(row)] = row
    return list(newest.values())


class RowsContradict(BrokerDataError):
    """IBKR's execution rows contradict each other, so the money cannot be counted once: one ``exec_id`` came again
    with another security, side or quantity, or rows of one ``exec_id_base`` cannot be one execution (S13-P10, P3-7).
    ``velocity.engine.executions.ExecutionBook.ingest`` raises it, and refuses every row of that read (S14-P03 design
    §6.8, Juno's P2-6). ``rows`` are the contradicting rows; ``bases`` names their ``exec_id_base``s, the accounting
    error's key, and ``sessions`` their New York dates. A `BrokerDataError`, so a caller that catches the parent is
    unchanged; it lives here, beside it, so ``velocity.reconcile`` catches it without importing the engine (round-2
    P3-1)."""

    def __init__(self, text: str, rows: Iterable[Execution]) -> None:
        super().__init__(text)
        self.rows = tuple(rows)
        if not self.rows or not all(type(r) is Execution for r in self.rows):
            raise ValueError("a contradiction names the Execution rows that contradict each other")

    def __reduce__(self) -> tuple[Any, ...]:
        return type(self), (str(self), self.rows)

    @property
    def bases(self) -> tuple[str, ...]:
        """The ``exec_id_base``s of the contradicting rows, sorted (design §6.8's key joins them)."""
        return tuple(sorted({exec_base(r.exec_id) for r in self.rows}))

    @property
    def sessions(self) -> tuple[dt.date, ...]:
        """The New York dates the contradicting rows were executed on, sorted."""
        return tuple(sorted({r.executed_at.astimezone(NEW_YORK).date() for r in self.rows}))


DELAYED_SOURCE = "IBKR:DELAYED"  # the one price source a reader gives (D5, D6: free delayed data only)


@dataclass(frozen=True)
class DelayedPrice:
    """IBKR's free delayed last trade for a conId (S13-P05; D5, D6; ARCHITECTURE §5.2 rule P, N5). **Never a live
    quote:** the record has no live form, so ``delayed`` is always true, whatever IBKR's reported data type says.

    - ``trade_time`` is IBKR's time of that trade (its delayed last timestamp), or None when IBKR sent none: the age
      is then unknown, so the price is no fresh reference (rule P);
    - ``known_at`` is when Velocity received it (ADR-008), after the request returned;
    - ``ibkr_data_type`` is IBKR's ``marketDataType`` for the request as ib_async holds it (3 delayed, 4 delayed-frozen),
      kept as evidence only: when IBKR sent no report for this request it is None, or ib_async's default 1 on the
      session's first snapshot of the conId (Juno's S13-P05 review, P2-1; V13-09 checks what paper reports)."""

    con_id: int
    price: Decimal
    trade_time: dt.datetime | None
    known_at: dt.datetime
    ibkr_data_type: int | None = None

    def __post_init__(self) -> None:
        _int(self.con_id, "con_id", minimum=1)
        _money(self.price, "price", positive=True)
        if self.ibkr_data_type is not None:
            _int(self.ibkr_data_type, "ibkr_data_type")
        if self.trade_time is not None:
            object.__setattr__(self, "trade_time", utc(self.trade_time, "trade_time"))
        object.__setattr__(self, "known_at", utc(self.known_at, "known_at"))

    @property
    def delayed(self) -> bool:
        return True

    @property
    def source(self) -> str:
        return DELAYED_SOURCE

    def age(self, at: dt.datetime) -> dt.timedelta | None:
        """How old the trade is at ``at`` (rule P's age), or None when IBKR gave no trade time."""
        return None if self.trade_time is None else utc(at, "at") - self.trade_time


ID_TYPES = ("ISIN", "CUSIP")  # the identifiers a stock is qualified by (S13-P06; IBKR's ``secIdType``)


def lookup_id(id_type: object, id_value: object) -> str:
    """The value a ``contracts_by_id`` lookup sends, stripped and upper case; a ValueError for an ``id_type`` outside
    `ID_TYPES` or an empty value (the caller's argument). One check for `IbkrReader` and `FakeReader` (S13-P06)."""
    if id_type not in ID_TYPES or not isinstance(id_value, str) or not id_value.strip():
        raise ValueError(f"a lookup names one of {', '.join(ID_TYPES)} and its value")
    return id_value.strip().upper()


@dataclass(frozen=True)
class PriceIncrement:
    """One band of IBKR's market rule (ib_async's ``PriceIncrement``; S13-P06): from ``low_edge`` up to the next band's
    edge, a price moves in steps of ``increment``."""

    low_edge: Decimal
    increment: Decimal

    def __post_init__(self) -> None:
        _money(self.low_edge, "low_edge")
        _money(self.increment, "increment", positive=True)
        if self.low_edge < 0:
            raise ValueError("low_edge must be >= 0")


@dataclass(frozen=True)
class ContractDetails:
    """The contract behind a conId (§3.1 check 3: STK, USD, a US venue). Qualified by conId, or by ISIN or CUSIP
    (`velocity.broker.contracts`, S13-P06), never by symbol alone (master prompt l.2608).

    S13-P06 added, each with a default so that a record without it still builds:
    - ``isin``: the ISIN IBKR lists for the contract (its ``secIdList``), or None when it lists none;
    - ``long_name``, ``stock_type``: IBKR's listing name and stock type (``COMMON``, ``ADR``, ``ETF`` …);
    - ``category``: IBKR's ``category`` ("Aerospace/Defense"), the industry label risk's PAPER cap groups by
      (PROPOSED, `velocity.risk.sources.Contract`); None when IBKR gives none;
    - ``market_rule_id`` and ``price_increments``: IBKR's market rule for the ``SMART`` route Velocity sends to, and its
      bands (lowest edge first), for S13-P08's tick rounding where the tick depends on the price. ``()`` means the bands
      were not read: the reader's ``contract`` and ``contracts_by_id`` read none (the send-time check stays one
      request), `velocity.broker.contracts.with_market_rule` adds them, and a rule IBKR does not answer in time leaves
      them ``()``. ``min_tick`` is IBKR's ``minTick``, by IBKR's API notes the smallest of the contract's ticks at any
      price (UNVERIFIED, Sage), so it is never alone the tick at a price: `tick_at` is."""

    con_id: int
    symbol: str
    sec_type: str
    currency: str
    primary_exchange: str
    min_tick: Decimal
    as_of: dt.datetime
    isin: str | None = None
    long_name: str = ""
    stock_type: str = ""
    category: str | None = None
    market_rule_id: int | None = None
    price_increments: tuple[PriceIncrement, ...] = ()

    def __post_init__(self) -> None:
        _int(self.con_id, "con_id", minimum=1)
        for name in ("symbol", "sec_type", "currency"):
            _text(getattr(self, name), name)
        for name in ("primary_exchange", "long_name", "stock_type"):
            _text(getattr(self, name), name, empty=True)
        for name in ("isin", "category"):
            if getattr(self, name) is not None:
                _text(getattr(self, name), name)
        if self.market_rule_id is not None:
            _int(self.market_rule_id, "market_rule_id", minimum=0)
        _money(self.min_tick, "min_tick", positive=True)
        bands = self.price_increments
        if not isinstance(bands, tuple) or not all(type(b) is PriceIncrement for b in bands):
            raise ValueError("price_increments must be a tuple of PriceIncrement")
        if any(a.low_edge >= b.low_edge for a, b in zip(bands, bands[1:])):
            raise ValueError("price_increments must rise strictly by low_edge")
        if bands and self.market_rule_id is None:
            raise ValueError("price increments come with the market rule they belong to")
        object.__setattr__(self, "as_of", utc(self.as_of, "as_of"))

    @property
    def security_id(self) -> str:
        """The readable name ``<primary exchange>:<symbol>`` (ADR-009; `velocity.data.universe.Listing.security_id`)."""
        return f"{self.primary_exchange}:{self.symbol}"

    def tick_at(self, price: Decimal) -> Decimal | None:
        """The price step IBKR's market rule gives at ``price``: the increment of the band with the highest
        ``low_edge`` at or below it (a band's edge belongs to it, INFERRED from IBKR's word "lowEdge", UNVERIFIED,
        Sage). None when the rule was not read, or the price is below its first band: S13-P08 then rounds nothing."""
        if not isinstance(price, Decimal) or not price.is_finite() or price <= 0:
            raise ValueError("price must be a positive finite Decimal")
        bands = [b for b in self.price_increments if b.low_edge <= price]
        return bands[-1].increment if bands else None
