"""Order-path value types shared by execution and the broker (ARCHITECTURE §4.1, §5; DATA_CONTRACTS §4).

Pure data: nothing here connects to anything. Money is Decimal, quantities are int shares (ADR-007).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

US_ROUTES = frozenset({"SMART", "NYSE", "NASDAQ", "AMEX", "ARCA", "BATS"})  # D1: never a Canadian venue


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    """The engine's set (`velocity.engine.fills.Kind`); a test keeps the two equal (review P04-12)."""

    MARKET_ON_OPEN = "MOO"
    LIMIT = "LMT"
    STOP = "STP"
    TRAILING_STOP = "TRAIL"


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
        if not (1 <= self.client_id <= 999) or self.client_id == 17:
            raise ValueError("client_id must be 1-999 and never 17 (docs/CONFIG_SCHEMA.md)")
        if self.order_id <= 0:
            raise ValueError("order_id must be positive")
        for name in ("limit", "stop", "trail"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, Decimal) or not value.is_finite() or value <= 0):
                raise ValueError(f"{name} must be a positive finite Decimal")
        needs = {OrderType.LIMIT: self.limit, OrderType.STOP: self.stop, OrderType.TRAILING_STOP: self.trail}
        if self.order_type in needs and needs[self.order_type] is None:
            raise ValueError(f"a {self.order_type.value} order needs its price")
        if self.purpose is Purpose.PROTECTIVE and (self.side is not Side.SELL or self.order_type is not OrderType.STOP):
            raise ValueError("a protective order is a SELL STP (ADR-017)")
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
