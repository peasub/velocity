"""In-memory fake broker for tests (ARCHITECTURE §5.4, review P04-13). It never opens a socket.

`FakeAccount` plays IBKR's side: one order book for the account, order ids bound to the client id that placed
them, `permId`s, and no `orderRef` uniqueness (IBKR does not enforce it). `FakeWriter` is one API client
session implementing `BrokerWriter`. Tests script a failure for the next call with `FakeWriter.next_outcome`:

- `"ok"` (default): the order reaches IBKR and is acknowledged;
- `"lost_before_send"`: nothing reaches IBKR, the call returns `Unknown`;
- `"lost_after_send"`: the change reaches IBKR, the call returns `Unknown` (the crash/disconnect window);
- `"reject"`: IBKR rejects it.

S13 extends it with fills, OCA groups, queued sends during a 1100 outage and execution corrections.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Literal

from velocity.broker.types import (
    AMEND_STALE,
    AMEND_TARGET_UNKNOWN,
    CLIENT_ID_MISMATCH,
    DUPLICATE_INTENT,
    IS_AN_AMEND,
    NOT_AN_AMEND,
    NOT_CONNECTED,
    WOULD_LOOSEN,
    Acknowledged,
    BrokerRef,
    OrderIntent,
    OrderType,
    PlaceResult,
    Refused,
    Rejected,
    Side,
    Unknown,
)

Outcome = Literal["ok", "lost_before_send", "lost_after_send", "reject"]
_EPOCH = dt.datetime(2026, 10, 12, 13, 0, tzinfo=dt.timezone.utc)


@dataclass(frozen=True)
class FakeOrder:
    order_ref: str
    order_id: int
    client_id: int
    perm_id: int
    con_id: int
    side: Side
    order_type: OrderType
    quantity: int
    stop: Decimal | None
    limit: Decimal | None
    status: str = "Submitted"  # IBKR status text: Submitted, Cancelled

    @property
    def ref(self) -> BrokerRef:
        return BrokerRef(self.order_ref, self.order_id, self.client_id, self.perm_id)


@dataclass
class FakeAccount:
    """IBKR's side of one account. `link_up=False` stands for Gateway code 1100 (no link to IBKR)."""

    link_up: bool = True
    orders: dict[int, FakeOrder] = field(default_factory=dict)  # by perm_id
    events: list[tuple[str, int]] = field(default_factory=list)  # ("place" | "modify" | "cancel", perm_id)
    _last_order_id: dict[int, int] = field(default_factory=dict)
    _next_perm: int = 1000

    def working(self, con_id: int | None = None) -> list[FakeOrder]:
        return [o for o in self.orders.values()
                if o.status == "Submitted" and (con_id is None or o.con_id == con_id)]

    def _accept(self, intent: OrderIntent) -> FakeOrder | str:
        if intent.order_id <= self._last_order_id.get(intent.client_id, 0):
            return "103"  # IBKR: duplicate or non-increasing order id
        self._last_order_id[intent.client_id] = intent.order_id
        self._next_perm += 1
        order = FakeOrder(intent.intent_id, intent.order_id, intent.client_id, self._next_perm, intent.con_id,
                          intent.side, intent.order_type, intent.quantity, intent.stop, intent.limit)
        self.orders[order.perm_id] = order
        self.events.append(("place", order.perm_id))
        return order


@dataclass
class FakeWriter:
    """One API client session (fixed client id per mode, ADR-017 rule 7) implementing `BrokerWriter`."""

    account: FakeAccount
    client_id: int
    now: Callable[[], dt.datetime] = lambda: _EPOCH
    next_outcome: Outcome = "ok"
    _sent: set[str] = field(default_factory=set)

    def _take_outcome(self) -> Outcome:
        outcome, self.next_outcome = self.next_outcome, "ok"
        return outcome

    def place(self, intent: OrderIntent) -> PlaceResult:
        if intent.amends is not None:
            return Refused(IS_AN_AMEND, self.now())  # an amend goes through amend(), never place()
        if intent.intent_id in self._sent:
            return Refused(DUPLICATE_INTENT, self.now())
        if not self.account.link_up:
            return Refused(NOT_CONNECTED, self.now())
        if intent.client_id != self.client_id:
            return Refused(CLIENT_ID_MISMATCH, self.now())
        self._sent.add(intent.intent_id)  # before the send: a lost reply still counts as sent
        outcome = self._take_outcome()
        if outcome == "lost_before_send":
            return Unknown("connection lost before IBKR received the order", self.now())
        if outcome == "reject":
            return Rejected("201", "order rejected (scripted)", self.now())
        accepted = self.account._accept(intent)
        if isinstance(accepted, str):
            return Rejected(accepted, "duplicate or non-increasing order id", self.now())
        if outcome == "lost_after_send":
            return Unknown("connection lost after IBKR received the order", self.now())
        return Acknowledged(accepted.ref, self.now())

    def cancel(self, broker_ref: BrokerRef) -> PlaceResult:
        if not self.account.link_up:
            return Refused(NOT_CONNECTED, self.now())
        # IBKR cancels by order id within the placing client (the `permId` arrives only at ACKNOWLEDGED).
        matches = [o for o in self.account.orders.values()
                   if o.order_id == broker_ref.order_id and o.client_id == broker_ref.client_id]
        order = matches[0] if len(matches) == 1 else None
        if order is None or order.status != "Submitted":
            return Rejected("10147", "order to cancel not found", self.now())
        if order.client_id != self.client_id:
            return Refused(CLIENT_ID_MISMATCH, self.now())
        outcome = self._take_outcome()
        if outcome == "lost_before_send":
            return Unknown("connection lost before IBKR received the cancel", self.now())
        if outcome == "reject":
            return Rejected("201", "cancel rejected (scripted)", self.now())
        self.account.orders[order.perm_id] = replace(order, status="Cancelled")
        self.account.events.append(("cancel", order.perm_id))
        if outcome == "lost_after_send":
            return Unknown("connection lost after IBKR received the cancel", self.now())
        return Acknowledged(order.ref, self.now())

    def amend(self, intent: OrderIntent) -> PlaceResult:
        if intent.amends is None:
            return Refused(NOT_AN_AMEND, self.now())
        if not self.account.link_up:
            return Refused(NOT_CONNECTED, self.now())
        targets = [o for o in self.account.working(intent.con_id)
                   if o.order_ref == intent.amends and o.order_type is OrderType.STOP and o.side is Side.SELL]
        if len(targets) != 1 or targets[0].order_id != intent.order_id:
            return Refused(AMEND_TARGET_UNKNOWN, self.now())  # none, a duplicate, or another order id
        target = targets[0]
        if target.client_id != self.client_id or intent.client_id != self.client_id:
            return Refused(CLIENT_ID_MISMATCH, self.now())  # IBKR binds an order to its client id
        assert intent.stop is not None and target.stop is not None  # a protective intent is a STP (types.py)
        working = (target.stop, target.quantity)
        if working not in {(intent.from_stop, intent.from_quantity), (intent.stop, intent.quantity)}:
            return Refused(AMEND_STALE, self.now())  # computed from a stop that has changed since (S04-P09 M3)
        if intent.stop < target.stop:
            return Refused(WOULD_LOOSEN, self.now())
        outcome = self._take_outcome()
        if outcome == "lost_before_send":
            return Unknown("connection lost before IBKR received the modify", self.now())
        if outcome == "reject":
            return Rejected("201", "modify rejected (scripted); the old stop keeps working", self.now())
        self.account.orders[target.perm_id] = replace(target, stop=intent.stop, quantity=intent.quantity)
        self.account.events.append(("modify", target.perm_id))
        if outcome == "lost_after_send":
            return Unknown("connection lost after IBKR received the modify", self.now())
        return Acknowledged(target.ref, self.now())
