"""Risk's own view of a connected account (S13-P07 task 5; ARCHITECTURE §4.3, §3.1; RK-1, RK-2; ADR-007 rule 2,
ADR-016, ADR-018 rule 3; Juno's S12-P02 review N3).

``LiveExposure`` is the ``ExposureSource`` wired into risk in PAPER, LIVE_READ_ONLY and LIVE, as ``SimExposure`` is in
a backtest. Each ``exposure()`` call reads IBKR afresh, in Park 9's order (Juno's S13-P02 review, P1-4): every client's
open orders (``BrokerReader.open_orders()``, IBKR's ``reqAllOpenOrders``: the operator's manual orders included), then
the positions, then today's executions, then the account. A fill between two reads is then counted as still open, or
as not yet held, both of which over-count what is being sold or bought (safe). Nothing is cached: risk's review at the
close and its send-time ``confirm`` before every Velocity sell each get a fresh read.

**What it counts:**
- **holdings:** IBKR's positions (IBKR is the truth for holdings), by ``security_id`` through ``securities`` (the
  resolved universe's ``con_id`` → ``VENUE:TICKER``, joined with the ledger intents' own pairs); a position in a
  ``con_id`` Velocity cannot name is kept as ``CONID:<n>``, so it still counts as a position and, with no close to
  value it by, holds new entries back (``NO_MARK``) without blocking an exit or a stop. A short position (SC-1) makes
  the read unusable: risk then vetoes.
- **working orders:** every open order of every client in each ``con_id``, classed by ``velocity.risk.sellers``: a
  BUY is an entry, the position's one matched SELL STP its protective stop, and every other working sell an exit leg,
  hand-placed ones included (N3). Plus each of the ledger's intents that is not terminal (``UNKNOWN`` included) and
  that IBKR does not show open, for its quantity less its recorded fills: written but not yet at IBKR, or in doubt.
  Such an intent counts as an entry when it buys and as an exit leg when it sells, a protective stop in doubt included
  (a stop IBKR does not show cannot be shown to be the position's one stop; fail closed: an exit then waits). An amend
  is no order of its own and is not counted.
- **cash:** IBKR's cash, and IBKR's settled-cash figure (``Exposure.settled_cash``), which risk weighs against its
  own count (the smaller wins). In USD only: an account read in another currency is unusable.
- **sales:** today's sale executions from IBKR's API, and the ledger's recorded sale fills on the decision session
  (yesterday's, before the open, which the API no longer shows), once per execution: a correction (a new suffix of
  its ``exec_id``) counts at its newest row only (S13-P10). Proceeds net of a USD
  commission when it is known, else gross: more unsettled cash, the safe side. A sale made today, while the decision
  session in progress is still yesterday's, is counted on that session, so it stays unsettled (an exposure holds no
  sale after its session). A hand-placed sale of an earlier session that the ledger never saw is not counted by risk
  itself; IBKR's settled-cash figure covers it.

**An unreadable or stale read is a veto** (risk's ``EXPOSURE_UNREADABLE``): ``exposure()`` raises
``ExposureUnreadable`` (or the reader's own error) when the link is not ``CONNECTED`` before and after the reads, a
link event came during them, a record is stamped before the read began or more than ``max_age`` before it ended, the
decision session cannot be named, or a value does not fit (fail closed). It only reads: it has no method that sends.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable, Iterable, Iterator, Mapping, Protocol, TypeVar
from zoneinfo import ZoneInfo

from velocity.broker.reader import BrokerReader
from velocity.broker.types import (AccountSnapshot, BrokerDataError, BrokerOrder, BrokerPosition, Execution, exec_base,
                                   exec_id_parts)
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.ledger.log import TERMINAL
from velocity.orchestrator.types import WorkingOrder
from velocity.risk.sellers import matched_intents, working_orders
from velocity.risk.sources import Exposure, Sale

NEW_YORK = ZoneInfo("America/New_York")  # an execution's session is its New York date (regular hours only, ADR-017)
# How old a read may be when the exposure is built (PROPOSED, S13-P07): the ledger's READ_MAX_AGE for the open-orders
# read and risk's SEND_READ_MAX_AGE for the account read. A safety bound, not a knob: shorter only refuses more.
READ_MAX_AGE = dt.timedelta(minutes=2)
CONNECTED = "CONNECTED"  # velocity.broker.link.LinkState.CONNECTED
UNNAMED = "CONID:"  # the key of a position or order in a con_id Velocity cannot name
R = TypeVar("R")
KINDS = {"MOO": Kind.MARKET_ON_OPEN, "LMT": Kind.LIMIT, "STP": Kind.STOP, "TRAIL": Kind.TRAILING_STOP}
SOLD, BOUGHT = ("SLD", "SELL"), ("BOT", "BUY")  # IBKR's execution sides (ib_async's ``Execution.side``), and ours


class ExposureUnreadable(RuntimeError):
    """The account could not be read whole and fresh: risk vetoes (ARCHITECTURE §4.3)."""


class LedgerReader(Protocol):
    def records(self, kind: str | None = None) -> Iterator[Mapping[str, Any]]: ...


def _decimal(value: object, what: str) -> Decimal | None:
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except ArithmeticError:
        raise ExposureUnreadable(f"{what} is not a number: {value!r}") from None
    if not number.is_finite():
        raise ExposureUnreadable(f"{what} is not a finite number")
    return number


def _time(value: object, what: str) -> dt.datetime:
    try:
        moment = value if isinstance(value, dt.datetime) else dt.datetime.fromisoformat(str(value))
    except ValueError:
        moment = None
    if moment is None or moment.utcoffset() is None:
        raise ExposureUnreadable(f"{what} is no timezone-aware time: {value!r}")
    return moment


def _suffix(exec_id: str) -> int:
    """The correction suffix of an IBKR execution id (``exec_id_parts``), -1 for an id without one."""
    try:
        return exec_id_parts(exec_id)[1]
    except BrokerDataError:
        return -1


def _newest_rows(rows: Iterable[R], exec_id: Callable[[R], str], base: Callable[[R], str]) -> list[R]:
    """One row per execution: the highest suffix of each base (a corrected execution counts once, at its newest row,
    whatever order its rows came in; S13-P10, DATA_CONTRACTS §4)."""
    newest: dict[str, R] = {}
    for row in rows:
        kept = newest.get(base(row))
        if kept is None or _suffix(exec_id(row)) > _suffix(exec_id(kept)):
            newest[base(row)] = row
    return list(newest.values())


def _counted_fills(fills: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The ledger's fills, one row per ``exec_id_base`` (`_newest_rows`). A fill without a base, or with an id that has
    no suffix, is its own execution."""
    return _newest_rows(fills, lambda f: str(f.get("exec_id")),
                        lambda f: f.get("exec_id_base") or exec_base(str(f.get("exec_id"))))


def _shares(value: object, what: str) -> int:
    if type(value) is not int or value <= 0:
        raise ExposureUnreadable(f"{what} is not a whole number of shares above 0: {value!r}")
    return value


@dataclass(frozen=True)
class LiveExposure:
    """``ExposureSource`` over a connected account (see the module text). ``session`` names the decision session in
    progress (the engine's ``MarketView.last_closed_session``), ``session_start`` today's regular-session open (the
    one the reader is wired with: ``executions(since)`` before it raises ``OutsideApiWindow``), ``now`` the wall clock
    (``RealClock.wall``) and ``link`` the connection's ``LinkStatus`` now (``GatewayConnection``'s monitor)."""

    reader: BrokerReader
    ledger: LedgerReader
    securities: Mapping[int, str]
    session: Callable[[], dt.date | None]
    session_start: Callable[[], dt.datetime]
    now: Callable[[], dt.datetime]
    link: Callable[[], Any]
    max_age: dt.timedelta = READ_MAX_AGE
    _named: dict[int, str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        named = dict(self.securities)
        if not all(type(c) is int and c > 0 and isinstance(s, str) and s for c, s in named.items()):
            raise ValueError("securities maps each con_id (a whole number above 0) to its security id")
        if len(set(named.values())) != len(named):
            raise ValueError("one con_id per security id: two con_ids named alike would merge two positions")
        if type(self.max_age) is not dt.timedelta or not dt.timedelta(0) < self.max_age <= READ_MAX_AGE:
            raise ValueError(f"max_age is above 0 and at most {READ_MAX_AGE} (it may only tighten)")
        object.__setattr__(self, "_named", named)

    # -- the read ------------------------------------------------------------------------------------------------
    def exposure(self) -> Exposure:
        session = self.session()
        if type(session) is not dt.date:
            raise ExposureUnreadable("no decision session in progress: there is no exposure to read")
        before = self._connected("before the read")
        started = self.now()
        orders = list(self.reader.open_orders())
        positions = list(self.reader.positions())
        executions = list(self.reader.executions(self.session_start()))
        account = self.reader.account()
        after = self._connected("after the read")
        if getattr(after, "epoch", None) != getattr(before, "epoch", None):
            raise ExposureUnreadable("a link event came during the read: it may have missed an order (§5.1 rule 5)")
        self._fresh(started, self.now(), orders, positions, account)
        if account.currency != "USD":
            raise ExposureUnreadable(f"the account is read in {account.currency}, not USD: its cash cannot be weighed "
                                     "against USD prices (SC-6)")
        intents = list(self.ledger.records("order_intent"))
        named = self._names(intents)
        return Exposure(session, self._holdings(positions, named), self._working(orders, intents, named),
                        account.cash, self._sales(executions, intents, named, session),
                        settled_cash=account.settled_cash)

    def _connected(self, when: str) -> Any:
        status = self.link()
        state = getattr(getattr(status, "state", None), "value", getattr(status, "state", None))
        if state != CONNECTED:
            raise ExposureUnreadable(f"the link is {state or 'unknown'} {when}, not CONNECTED: a read then may miss an "
                                     "order queued at the Gateway (ARCHITECTURE §5.1 rule 5)")
        return status

    def _fresh(self, started: dt.datetime, ended: dt.datetime, orders: list[BrokerOrder],
               positions: list[BrokerPosition], account: AccountSnapshot) -> None:
        """Every record is a read of this call: stamped at or after its start, and no more than ``max_age`` before
        its end. The reader stamps each record before its request (S13-P04, Park 9), so an older stamp is a copy."""
        if type(account) is not AccountSnapshot or not all(type(o) is BrokerOrder for o in orders) or not all(
                type(p) is BrokerPosition for p in positions):
            raise ExposureUnreadable("the reader returned records of another type")
        for record in (*orders, *positions, account):
            if record.as_of < started or ended - record.as_of > self.max_age:
                raise ExposureUnreadable(f"a {type(record).__name__} is stamped {record.as_of.isoformat()}, not within "
                                         f"this read ({started.isoformat()} to {ended.isoformat()}, at most "
                                         f"{int(self.max_age.total_seconds())} s old): stale (ARCHITECTURE §4.3)")

    def _names(self, intents: Iterable[Mapping[str, Any]]) -> dict[int, str]:
        """``securities`` joined with the con_id each ledger intent names for its security; a con_id named two ways, or
        a security under two con_ids, makes the read unusable (fail closed)."""
        named = dict(self._named)
        for rec in intents:
            con_id, sid = rec.get("con_id"), rec.get("security_id")
            if type(con_id) is int and isinstance(sid, str) and sid:
                if named.setdefault(con_id, sid) != sid:
                    raise ExposureUnreadable(f"con_id {con_id} is {named[con_id]} and, in intent "
                                             f"{rec.get('intent_id')}, {sid}")
        if len(set(named.values())) != len(named):
            raise ExposureUnreadable("a security id stands for two con_ids in the universe and the ledger")
        return named

    @staticmethod
    def _name(con_id: int, named: Mapping[int, str]) -> str:
        return named.get(con_id, f"{UNNAMED}{con_id}")

    def _holdings(self, positions: list[BrokerPosition], named: Mapping[int, str]) -> dict[str, int]:
        held: dict[str, int] = {}
        for p in positions:
            if p.quantity < 0:
                raise ExposureUnreadable(f"IBKR shows a short position in con_id {p.con_id}: Velocity is long or flat "
                                         "(SC-1); reconciliation must explain it first")
            sid = self._name(p.con_id, named)
            if sid in held:
                raise ExposureUnreadable(f"IBKR shows two positions in con_id {p.con_id}")
            held[sid] = p.quantity
        return held

    def _working(self, orders: list[BrokerOrder], intents: list[Mapping[str, Any]],
                 named: Mapping[int, str]) -> dict[str, tuple[WorkingOrder, ...]]:
        """IBKR's open orders, classed per con_id; then the ledger's intents that are neither terminal nor shown open."""
        working: dict[str, list[WorkingOrder]] = {}
        for con_id in sorted({o.con_id for o in orders}):
            sid = self._name(con_id, named)
            working.setdefault(sid, []).extend(
                working_orders(orders, security_id=sid, con_id=con_id, intents=intents))
        states: dict[str, Any] = {}
        for event in self.ledger.records("order_event"):
            states[event.get("intent_id")] = event.get("state")
        filled: dict[str, int] = {}
        for fill in _counted_fills(self.ledger.records("fill")):
            filled[fill.get("intent_id")] = filled.get(fill.get("intent_id"), 0) + _shares(
                fill.get("quantity"), f"fill {fill.get('exec_id')}'s quantity")
        seen = matched_intents(orders, intents)
        for rec in intents:
            intent_id = rec.get("intent_id")
            if type(rec.get("amends")) is str or states.get(intent_id) in TERMINAL or intent_id in seen:
                continue
            left = _shares(rec.get("quantity"), f"intent {intent_id}'s quantity") - filled.get(intent_id, 0)
            if left <= 0:
                continue
            side = Side.BUY if rec.get("side") == "BUY" else Side.SELL  # a side that is neither sells (fail closed)
            sid = rec.get("security_id")
            if not isinstance(sid, str) or not sid:
                raise ExposureUnreadable(f"intent {intent_id} names no security")
            kind = KINDS.get(rec.get("type"), Kind.MARKET_ON_OPEN)  # unknown: unbounded, holds entries back (NO_MARK)
            tif = rec.get("sent_tif") or rec.get("tif")
            stop = _decimal(rec.get("stop"), f"intent {intent_id}'s stop")
            working.setdefault(sid, []).append(WorkingOrder(
                order_id=str(intent_id), decision_id=str(rec.get("decision_id") or ""), security_id=sid,
                leg="entry" if side is Side.BUY else "exit", side=side, kind=kind, quantity=left,
                limit=_decimal(rec.get("limit"), f"intent {intent_id}'s limit"), stop=stop, trail=None,
                tif=TimeInForce.DAY if tif in ("DAY", "OPG") else TimeInForce.GTC,
                level=stop if kind is Kind.STOP else None))
        return {sid: tuple(found) for sid, found in working.items()}

    def _sales(self, executions: list[Execution], intents: list[Mapping[str, Any]], named: Mapping[int, str],
               session: dt.date) -> tuple[Sale, ...]:
        """Today's sale executions (IBKR's API) and the ledger's sale fills on or after the decision session, once per
        execution (its newest row), each on its New York session, no later than the decision session (see the module
        text)."""
        sales: dict[str, Sale] = {}
        for e in executions:  # every row is checked, a superseded one too (fail closed)
            if type(e) is not Execution:
                raise ExposureUnreadable("the reader returned an execution of another type")
            if e.side not in BOUGHT + SOLD:
                raise ExposureUnreadable(f"execution {e.exec_id} has the side {e.side!r}: neither a buy nor a sale")
            if e.side in SOLD and e.currency != "USD":
                raise ExposureUnreadable(f"execution {e.exec_id} is in {e.currency}: Velocity trades USD only (SC-6)")
        newest = {exec_base(e.exec_id): e for e in _newest_rows(executions, lambda e: e.exec_id,
                                                                  lambda e: exec_base(e.exec_id))}
        for base, e in newest.items():
            if e.side in BOUGHT:
                continue
            fee = e.commission if e.commission_currency == "USD" else None
            sales[base] = self._sale(self._name(e.con_id, named), e.executed_at, e.quantity, e.price, fee, session)
        sells = {r.get("intent_id"): r for r in intents if r.get("side") == "SELL"}
        later = {c.get("exec_id"): c for c in self.ledger.records("commission")
                 if c.get("commission_currency") == "USD"}
        for f in _counted_fills(self.ledger.records("fill")):
            intent = sells.get(f.get("intent_id"))
            base = f.get("exec_id_base") or exec_base(str(f.get("exec_id")))
            if intent is None or base in sales or base in newest:
                continue
            when = _time(f.get("executed_at"), f"fill {f.get('exec_id')}'s executed_at")
            if when.astimezone(NEW_YORK).date() < session:
                continue  # settled before the decision session: risk counts only later sales as unsettled
            price = _decimal(f.get("price"), f"fill {f.get('exec_id')}'s price")
            if price is None:
                raise ExposureUnreadable(f"fill {f.get('exec_id')} has no price")
            if f.get("commission") is not None:
                # the fill's own commission nets only in USD, never converted: another currency, or none named,
                # counts the sale gross, the safe side (Juno's S13-P10 round 2, R2-P3-2)
                fee = f["commission"] if f.get("commission_currency") == "USD" else None
            else:  # its commission came later (velocity.commission.v1), or not yet
                fee = later.get(f.get("exec_id"), {}).get("commission")
            sales[base] = self._sale(
                str(intent.get("security_id")), when, _shares(f.get("quantity"), f"fill {f.get('exec_id')}'s quantity"),
                price, _decimal(fee, f"fill {f.get('exec_id')}'s commission"), session)
        return tuple(sales.values())

    @staticmethod
    def _sale(security_id: str, when: dt.datetime, quantity: int, price: Decimal, fee: Decimal | None,
              session: dt.date) -> Sale:
        traded = min(when.astimezone(NEW_YORK).date(), session)  # today's sale stays unsettled on the session's count
        proceeds = Decimal(quantity) * price - (fee if fee is not None else Decimal(0))  # unknown fee: gross (more)
        return Sale(security_id, traded, quantity, proceeds)
