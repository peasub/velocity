"""In-memory fake broker for tests (ARCHITECTURE §5.4, review P04-13). It never opens a socket.

`FakeAccount` plays IBKR's side: one order book for the account, order ids bound to the client id that placed
them, `permId`s, and no `orderRef` uniqueness (IBKR does not enforce it); and (S13-P04) the account's cash, its
positions, today's executions and the contracts IBKR knows. `FakeWriter` is one API client session implementing
`BrokerWriter`; `FakeReader` implements `BrokerReader` over the same `FakeAccount`, so later packages test reads and
writes against one fake broker. Tests script a failure for the next call with `FakeWriter.next_outcome`:

- `"ok"` (default): the order reaches IBKR and is acknowledged;
- `"lost_before_send"`: nothing reaches IBKR, the call returns `Unknown`;
- `"lost_after_send"`: the change reaches IBKR, the call returns `Unknown` (the crash/disconnect window);
- `"reject"`: IBKR rejects it;
- `"queued"` (a new order only; S13-P05): the Gateway loses IBKR while the order is on its way (1100). The Gateway
  queues it and resubmits it once its link is back, or deletes it if the Gateway closes first (research 10 §2.5,
  [T-RESUB]); the call returns `Unknown`.

**The Gateway's link** (S13-P05; ARCHITECTURE §5.1 rule 5, §5.4): `FakeAccount.link` is the same `LinkMonitor` the
real connection keeps. `lose_link` (1100), `restore_link` (1102, or 1101 with ``data_kept=False``), `log_out` (the
weekly logout, or the Gateway shut) and `log_in` (a new session) move it; the writer sends only while it is
``CONNECTED`` and the reader reads only while it is readable, so after `restore_link` or `log_in` sends wait for a
fresh read (``account.link.fresh_read(reader.open_orders, now)``). Resting orders stay at IBKR through all of it.

S13 extends it further with fills, OCA groups and execution corrections.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Literal

from velocity.broker.link import LINK_LOST, RESTORED_DATA_KEPT, RESTORED_DATA_LOST, LinkMonitor
from velocity.broker.types import (
    AMEND_STALE,
    IBKR_ORDER_TYPES,
    AccountSnapshot,
    BrokerOrder,
    BrokerPosition,
    ContractDetails,
    DelayedPrice,
    Execution,
    OutsideApiWindow,
    PriceIncrement,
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
    lookup_id,
    utc,
)

Outcome = Literal["ok", "lost_before_send", "lost_after_send", "reject", "queued"]
_EPOCH = dt.datetime(2026, 10, 12, 13, 0, tzinfo=dt.timezone.utc)
_SESSION_START = dt.datetime(2026, 10, 12, 13, 30, tzinfo=dt.timezone.utc)  # 09:30 New York on _EPOCH's day
FAKE_PAPER_ACCOUNT = "DU0000001"  # made up: never a real account (ADR-002 rule 7)
OPEN_STATUSES = frozenset({"PendingSubmit", "PreSubmitted", "Submitted"})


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
    """IBKR's side of one account, and its Gateway. `link_up=False` stands for no link to IBKR (1100, or the Gateway
    shut); `link` is the connection's link state (see the module text); `queued` holds the new orders the Gateway
    keeps during an 1100. `prices` are IBKR's delayed last trades by conId: (price, IBKR's trade time or None).
    `listed` is what IBKR lists under an ISIN or a CUSIP (S13-P06): ``(id_type, value) -> conIds``, each a key of
    `contracts`; `market_rules` are IBKR's market rules by id (a rule missing is one IBKR does not answer)."""

    link_up: bool = True
    account_id: str = FAKE_PAPER_ACCOUNT
    currency: str = "USD"
    cash: Decimal = Decimal("1000.00")
    settled_cash: Decimal = Decimal("1000.00")
    net_liquidation: Decimal = Decimal("1000.00")
    positions: dict[int, tuple[str, int, Decimal]] = field(default_factory=dict)  # con_id -> (symbol, shares, cost)
    executions: list[Execution] = field(default_factory=list)
    contracts: dict[int, ContractDetails] = field(default_factory=dict)
    orders: dict[int, FakeOrder] = field(default_factory=dict)  # by perm_id
    events: list[tuple[str, int]] = field(default_factory=list)  # ("place" | "modify" | "cancel", perm_id)
    link: LinkMonitor = field(default_factory=lambda: LinkMonitor.up(_EPOCH))
    queued: list[OrderIntent] = field(default_factory=list)
    prices: dict[int, tuple[Decimal, dt.datetime | None]] = field(default_factory=dict)
    listed: dict[tuple[str, str], list[int]] = field(default_factory=dict)
    market_rules: dict[int, tuple[PriceIncrement, ...]] = field(default_factory=dict)
    _last_order_id: dict[int, int] = field(default_factory=dict)
    _next_perm: int = 1000

    # -- the Gateway's link (S13-P05) ---------------------------------------------------------------------------
    def lose_link(self, at: dt.datetime) -> None:
        """IBKR's 1100: the Gateway is up, its link to IBKR is not."""
        self.link_up = False
        self.link.system(LINK_LOST, at)

    def restore_link(self, at: dt.datetime, *, data_kept: bool = True) -> None:
        """IBKR's 1102 (``data_kept``) or 1101: the Gateway resubmits the orders it queued ([T-RESUB]), in order."""
        self.link_up = True
        queued, self.queued = self.queued, []
        for intent in queued:
            self._accept(intent)  # a stale order id is refused by IBKR (103), as it would be
        self.link.system(RESTORED_DATA_KEPT if data_kept else RESTORED_DATA_LOST, at)

    def log_out(self, at: dt.datetime) -> None:
        """The weekly logout, or the Gateway shut: the socket ends and the queued orders are deleted ([T-RESUB])."""
        self.link_up = False
        self.queued = []
        self.link.disconnected(at)

    def log_in(self, at: dt.datetime) -> None:
        """A new session after a login, or the restart after a 1101: reads start, sends wait for a fresh read."""
        self.link_up = True
        self.link.disconnected(at)
        self.link.connected(at)

    def sendable(self) -> bool:
        return self.link_up and self.link.sendable()

    def readable(self) -> bool:
        return self.link_up and self.link.readable()

    def working(self, con_id: int | None = None) -> list[FakeOrder]:
        return [o for o in self.orders.values()
                if o.status in OPEN_STATUSES and (con_id is None or o.con_id == con_id)]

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

    def _take_outcome(self, *, new_order: bool = False) -> Outcome:
        outcome, self.next_outcome = self.next_outcome, "ok"
        if outcome == "queued" and not new_order:
            raise ValueError("the 'queued' outcome models a new order only")
        return outcome

    def place(self, intent: OrderIntent) -> PlaceResult:
        if intent.amends is not None:
            return Refused(IS_AN_AMEND, self.now())  # an amend goes through amend(), never place()
        if intent.intent_id in self._sent:
            return Refused(DUPLICATE_INTENT, self.now())
        if not self.account.sendable():
            return Refused(NOT_CONNECTED, self.now())
        if intent.client_id != self.client_id:
            return Refused(CLIENT_ID_MISMATCH, self.now())
        self._sent.add(intent.intent_id)  # before the send: a lost reply still counts as sent
        outcome = self._take_outcome(new_order=True)
        if outcome == "queued":
            self.account.queued.append(intent)
            self.account.lose_link(self.now())
            return Unknown("the Gateway lost IBKR during the send (1100); it may resubmit the order later", self.now())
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
        if not self.account.sendable():
            return Refused(NOT_CONNECTED, self.now())
        # IBKR cancels by order id within the placing client (the `permId` arrives only at ACKNOWLEDGED).
        matches = [o for o in self.account.orders.values()
                   if o.order_id == broker_ref.order_id and o.client_id == broker_ref.client_id]
        order = matches[0] if len(matches) == 1 else None
        if order is None or order.status not in OPEN_STATUSES:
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
        if not self.account.sendable():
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


@dataclass
class FakeReader:
    """`BrokerReader` over a `FakeAccount` (S13-P04). It only reads: it has no place, cancel or amend.

    ``session_start`` is today's regular-session open; ``executions(since)`` before it raises `OutsideApiWindow`, as
    the IBKR reader does. Without the link (``link_up=False``, or a link state that is not readable) every read
    raises `ConnectionError`: a read never answers from a stale copy. Order types read as IBKR writes them (``MKT`` for a market-on-open), as `IbkrReader`
    does. The fake has no fills yet, so ``filled`` is 0 (S13-P10 adds fills)."""

    book: FakeAccount
    now: Callable[[], dt.datetime] = lambda: _EPOCH
    session_start: Callable[[], dt.datetime] = lambda: _SESSION_START

    def _up(self) -> dt.datetime:
        if not self.book.readable():
            raise ConnectionError(f"no link to IBKR ({self.book.link.status().state.value})")
        return self.now()

    def account(self) -> AccountSnapshot:
        a, at = self.book, self._up()
        return AccountSnapshot(a.account_id, a.currency, a.cash, a.settled_cash, a.net_liquidation, at)

    def positions(self) -> list[BrokerPosition]:
        at = self._up()
        return [BrokerPosition(con_id, symbol, shares, cost, at)
                for con_id, (symbol, shares, cost) in sorted(self.book.positions.items()) if shares != 0]

    def _orders(self, open_: bool) -> list[BrokerOrder]:
        at = self._up()
        return [BrokerOrder(o.order_ref, o.ref, o.con_id, o.side.value, IBKR_ORDER_TYPES[o.order_type], o.quantity, 0,
                            o.quantity if o.status in OPEN_STATUSES else 0, o.status, at, o.limit, o.stop)
                for o in self.book.orders.values() if (o.status in OPEN_STATUSES) is open_]

    def open_orders(self) -> list[BrokerOrder]:
        return self._orders(True)  # every client's: the account holds one book

    def completed_orders(self) -> list[BrokerOrder]:
        return self._orders(False)

    def executions(self, since: dt.datetime) -> list[Execution]:
        self._up()
        since = utc(since, "since")
        if since < self.session_start():
            raise OutsideApiWindow(f"{since.isoformat()} is before today's session start; ask Flex")
        return [e for e in self.book.executions if e.executed_at >= since]

    def contract(self, con_id: int) -> ContractDetails | None:
        self._up()
        return self.book.contracts.get(con_id)

    def contracts_by_id(self, id_type: str, id_value: str) -> list[ContractDetails]:
        """What `listed` gives for the ISIN or CUSIP (S13-P06), without the market rule's bands and stamped with the
        read's time, as `IbkrReader` reads it."""
        wanted = lookup_id(id_type, id_value)
        at = self._up()
        return [replace(self.book.contracts[c], as_of=at, price_increments=())
                for c in self.book.listed.get((id_type, wanted), [])]

    def market_rule(self, rule_id: int) -> tuple[PriceIncrement, ...]:
        """IBKR's market rule from `market_rules` (S13-P06); ``()`` for one IBKR does not answer."""
        self._up()
        return self.book.market_rules.get(rule_id, ())

    def delayed_price(self, con_id: int) -> DelayedPrice | None:
        """IBKR's delayed last trade from ``prices`` (S13-P05), labelled delayed, ``known_at`` the read's time."""
        at = self._up()
        found = self.book.prices.get(con_id)
        return None if found is None else DelayedPrice(con_id, found[0], found[1], at)
