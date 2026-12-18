"""The ordered broker read of a reconciliation (S14-P03 K3; Rowan's design §5 step 2, §3.1; Juno's S14-P03 reviews
P1-4, P2-3, P2-5 and P3-7; ARCHITECTURE §5.1 rule 5, §5.3; ADR-016 rules 2 and 6; ADR-018 rule 5; EX-1, EX-3).
Juno's K3 review: PASS WITH FIXES (docs/reviews/S14-P03_K3_REVIEW_2026-12-17.md); its P3-1, P3-2 and P3-5 fixes are
PROPOSED until her next diff check.

``read_broker`` makes five reads in Park 9's order, each stamped (``now()``) before its request: the account, every
client's open orders, the positions, today's completed orders, then ``executions(session_start)``. A fill between two
reads is then counted as still open or as not yet held (P1-4). It never raises for a broker failure: each is a problem
(design §7's codes), and any problem makes the read incomplete. An incomplete read hands on no record, so the run has
no ``held``, records no items and is never a baseline (P2-5).

- **The link** must be ``CONNECTED`` with a fresh read before the reads (else ``LINK_NOT_CONNECTED``, and nothing is
  read), and ``CONNECTED`` after them with the same ``epoch`` (else ``LINK_EVENT_DURING_READ``).
- **The account stops the read** when it is the wrong one (P2-3): a kind that does not match the mode is
  ``ACCOUNT_KIND``, and one the injected ``account_check`` (risk's allow-list check) refuses is ``ACCOUNT_NOT_ALLOWED``.
  No other read is made, so nothing of another account can reach the back-fill. Only the masked id and kind are kept.
- **A reader that raises** (``ConnectionError``, ``TimeoutError``, ``BrokerDataError``, ``OutsideApiWindow``) or returns a
  record of another type gives ``READ_FAILED``, with its text redacted. No further read is made. ``IbkrReader`` gives
  IBKR's request error (ib_async's ``RequestError``) as ``BrokerDataError`` (Juno's K3 review, P3-1), so it is one of
  them, and this module never names ib_async.
- **Freshness** (``READ_STALE``): every account, order and position record is stamped at or after its read's stamp, no
  later than the end of the reads and at most ``READ_MAX_AGE`` before it (``LiveExposure._fresh``'s test). The stamps
  never go back, and those of the first four reads strictly increase, as design §7's record and S13-P07's read require
  (``AFTER_STRICTLY``; K3 review, P3-2). An execution carries no read stamp of its own (its ``known_at`` is when its
  row or commission arrived), so, as in ``LiveExposure``, the link checks around the reads cover it.
- **A torn read:** an execution timed at or after ``t_orders − CLOCK_ALLOWANCE`` means a fill came during the reads. All
  five are read again, once; a second torn read is ``READS_TORN``. Before the re-read it waits (the injected ``pause``)
  until that execution is ``CLOCK_ALLOWANCE`` old, at most twice that: Kai's addition, since an immediate re-read is torn
  again by the same fill. Until N5's ``OtherAsset`` (design round 3), every execution can tear a read (fail closed).

It also checks what the reconciler is given: ``check_reader`` refuses any object with ``place``, ``cancel`` or ``amend``
(``TypeError``; ADR-016 rule 2) and ``check_history`` a Flex history without ``account_id`` (``ValueError``, P2-3). And
``read_flex`` reads Flex for earlier sessions, its failures being ``FLEX_UNREADABLE``. It only reads: no clock of its own,
no writer, no order sent, changed or cancelled.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Callable, TypeGuard

from velocity.broker.flex import FlexUnavailable, OutsideStatement
from velocity.broker.link import LinkState, LinkStatus
from velocity.broker.reader import BrokerReader
from velocity.broker.types import (AccountSnapshot, BrokerDataError, BrokerOrder, BrokerPosition, Execution,
                                   OutsideApiWindow, utc)
from velocity.reconcile.types import Problem

READ_MAX_AGE = dt.timedelta(minutes=2)  # LiveExposure's and the ledger's (a test keeps the three equal)
# S13-P07's planned constant, not built yet (design §5 step 2). A safety bound, not a knob: a larger value only refuses
# more. S17 measures the real offset between IBKR's execution times and Velocity's clock.
CLOCK_ALLOWANCE = dt.timedelta(seconds=5)
KIND_OF_MODE = {"PAPER": "PAPER", "LIVE_READ_ONLY": "LIVE", "LIVE": "LIVE"}  # the account kind each mode may read
ORDER_METHODS = ("place", "cancel", "amend")
READS = ("account", "open_orders", "positions", "completed_orders", "executions")  # in this order (P1-4)
# The reads stamped strictly after the one before them: design §7's record and S13-P07's read refuse equal stamps
# there (account < open orders < positions < completed orders <= executions), so the read does too (Juno's K3
# review, P3-2: one rule). The executions read and the end may equal the stamp before them; none may go back. The
# wall clock (``RealClock.wall``) reads microseconds, and a whole read lies between two stamps, so equal stamps there
# mean a clock that stood still (INFERRED); the next run reads again.
AFTER_STRICTLY = ("open_orders", "positions", "completed_orders")
RECORD_TYPES = {"account": AccountSnapshot, "open_orders": BrokerOrder, "positions": BrokerPosition,
                "completed_orders": BrokerOrder, "executions": Execution}
READ_ERRORS = (ConnectionError, TimeoutError, BrokerDataError, OutsideApiWindow)
FLEX_ERRORS = (FlexUnavailable, OutsideStatement, BrokerDataError, ConnectionError, TimeoutError)
AccountCheck = Callable[[AccountSnapshot], str | None]  # "<code>: <redacted text>", or None (design §4)


@dataclass(frozen=True)
class AccountSeen:
    """What a run keeps of the account read: its masked id and kind, never the full id (ADR-002 rule 7)."""

    masked: str
    kind: str | None


@dataclass(frozen=True)
class BrokerReads:
    """One run's broker reads (see the module text). ``as_of`` is the account read's stamp, the earliest (the strictest
    time for every freshness test; with nothing read, the time the link was found down). ``stamps`` are the times taken
    before each read made, in order (present for an empty list too); ``ended_at`` the time after the last one;
    ``attempts`` 0 when nothing was read, else 1 or 2; ``link_states`` the link's state before the reads and after each
    attempt; ``link`` its status before them, also when it stopped the read (None only when it was no ``LinkStatus``).
    The records are kept only when ``complete``."""

    mode: str
    as_of: dt.datetime
    executions_since: dt.datetime | None
    attempts: int
    stamps: tuple[tuple[str, dt.datetime], ...]
    ended_at: dt.datetime | None
    link_states: tuple[str, ...]
    link: LinkStatus | None
    account: AccountSeen | None
    problems: tuple[Problem, ...]
    open_orders: tuple[BrokerOrder, ...] = ()
    positions: tuple[BrokerPosition, ...] = ()
    completed_orders: tuple[BrokerOrder, ...] = ()
    executions: tuple[Execution, ...] = ()

    def __post_init__(self) -> None:
        if self.problems and (self.open_orders or self.positions or self.completed_orders or self.executions):
            raise ValueError("an incomplete read hands on no record (P2-5)")

    @property
    def complete(self) -> bool:
        """``reads_complete`` (P2-5): the link ``CONNECTED`` before and after with one epoch, the account passed both
        checks, and all five reads returned, fresh and not torn."""
        return not self.problems and tuple(name for name, _ in self.stamps) == READS and self.ended_at is not None

    def stamp(self, read: str) -> dt.datetime | None:
        """The time taken before ``read`` (one of ``READS``), or None when it was not made."""
        return dict(self.stamps).get(read)


@dataclass
class _Attempt:
    stamps: list[tuple[str, dt.datetime]] = field(default_factory=list)
    records: dict[str, tuple[Any, ...]] = field(default_factory=dict)
    account: AccountSeen | None = None
    problem: Problem | None = None
    ended_at: dt.datetime | None = None


def check_reader(reader: object) -> None:
    """The reconciler reads only (ADR-016 rule 2; design §4): an object with ``place``, ``cancel`` or ``amend`` (a
    ``FakeWriter``, a broker adapter that also writes) is a ``TypeError``, and so is one without the five reads."""
    sends = [name for name in ORDER_METHODS if hasattr(reader, name)]
    if sends:
        raise TypeError(f"the reconciler reads only: an object with {', '.join(sends)} is refused (ADR-016 rule 2)")
    missing = [name for name in READS if not callable(getattr(reader, name, None))]
    if missing:
        raise TypeError(f"not a BrokerReader: it has no {', '.join(missing)}")


def check_history(history: object) -> None:
    """A Flex history must name the connected account (``account_id``), so ``parse_statement`` refuses another
    account's statement (P2-3): without it, a ``ValueError``. None (no Flex wired) passes."""
    if history is None:
        return
    if not callable(getattr(history, "executions", None)):
        raise TypeError("a Flex history has executions(start, end)")
    if not callable(getattr(history, "account_id", None)):
        raise ValueError("a Flex history without account_id would accept another account's statement (P2-3)")


def _state(status: object) -> str:
    return status.state.value if isinstance(status, LinkStatus) else "UNREADABLE"


def _sendable(status: object) -> TypeGuard[LinkStatus]:
    return (isinstance(status, LinkStatus) and status.state is LinkState.CONNECTED
            and status.fresh_read_at is not None)


def _account_stop(account: AccountSnapshot, kind: str, mode: str, account_check: AccountCheck) -> Problem | None:
    if account.kind != kind:
        return Problem("ACCOUNT_KIND", None, f"{mode} reads a {kind} account; the connected one is "
                                             f"{account.kind or 'of an unknown kind'}: nothing else is read (P2-3)")
    refused = account_check(account)
    if refused is not None:
        return Problem("ACCOUNT_NOT_ALLOWED", None, f"{refused or 'refused'}: nothing else is read (P2-3)")
    return None


def _attempt(reader: BrokerReader, kind: str, mode: str, account_check: AccountCheck,
             now: Callable[[], dt.datetime], since: dt.datetime) -> _Attempt:
    """The five reads once, in order; it stops at the first failure or at an account stop."""
    out = _Attempt()
    for name in READS:
        out.stamps.append((name, utc(now(), "now")))
        try:
            got = reader.executions(since) if name == "executions" else getattr(reader, name)()
        except READ_ERRORS as exc:
            out.problem = Problem("READ_FAILED", None, f"{name}: {type(exc).__name__}: {exc}")
            return out
        records = (got,) if name == "account" else got
        if (not isinstance(records, (list, tuple)) or not all(type(r) is RECORD_TYPES[name] for r in records)
                or (name == "executions" and any(r.source != "API" for r in records))):
            out.problem = Problem("READ_FAILED", None, f"{name}: the reader returned a record of another kind")
            return out
        out.records[name] = tuple(records)
        if name == "account":
            out.account = AccountSeen(got.masked, got.kind)
            out.problem = _account_stop(got, kind, mode, account_check)
            if out.problem is not None:
                return out
    out.ended_at = utc(now(), "now")
    return out


def _stale(attempt: _Attempt, ended: dt.datetime) -> tuple[Problem, ...]:
    stamps = [*attempt.stamps, ("end", ended)]
    for (first, earlier), (then, later) in zip(stamps, stamps[1:]):
        if later < earlier:
            return (Problem("READ_STALE", None, "the clock went back during the reads: their order cannot be shown"),)
        if later == earlier and then in AFTER_STRICTLY:
            return (Problem("READ_STALE", None, (
                f"the clock did not move between the {first} and {then} reads: their order cannot be shown (account "
                "< open orders < positions < completed orders, design §7)")),)
    found = []
    for name, start in attempt.stamps[:4]:  # every read but the executions
        for record in attempt.records[name]:
            if not start <= record.as_of <= ended or ended - record.as_of > READ_MAX_AGE:
                found.append(Problem("READ_STALE", None, (
                    f"a {type(record).__name__} of the {name} read is stamped {record.as_of.isoformat()}, not within "
                    f"it ({start.isoformat()} to {ended.isoformat()}, at most {int(READ_MAX_AGE.total_seconds())} s "
                    "old)")))
                break
    return tuple(found)


def _tearing(attempt: _Attempt) -> tuple[Execution, ...]:
    """The executions timed at or after the open-orders read's stamp less ``CLOCK_ALLOWANCE``: fills during the reads."""
    since_orders = dict(attempt.stamps)["open_orders"] - CLOCK_ALLOWANCE
    return tuple(e for e in attempt.records["executions"] if e.executed_at >= since_orders)


def read_broker(reader: BrokerReader, *, mode: str, link: Callable[[], object], now: Callable[[], dt.datetime],
                session_start: Callable[[], dt.datetime], account_check: AccountCheck,
                pause: Callable[[float], None]) -> BrokerReads:
    """The reads of one run (see the module text). ``link`` gives the connection's ``LinkStatus`` now, ``now`` the wall
    clock (``RealClock.wall``), ``session_start`` today's regular open, ``account_check`` risk's allow-list check (the
    engine's ``account_check_of``) and ``pause`` a wait in seconds (``time.sleep``). A mode outside PAPER,
    LIVE_READ_ONLY and LIVE is a ``ValueError``, and a reader that can send a ``TypeError``."""
    kind = KIND_OF_MODE.get(mode) if isinstance(mode, str) else None
    if kind is None:
        raise ValueError(f"a reconciliation reads in PAPER, LIVE_READ_ONLY or LIVE, not {mode!r}")
    check_reader(reader)
    before = link()
    states = [_state(before)]
    if not _sendable(before):
        held = before if isinstance(before, LinkStatus) else None  # its reconnect and fresh-read times (P3-2)
        return BrokerReads(mode, utc(now(), "now"), None, 0, (), None, tuple(states), held, None, (Problem(
            "LINK_NOT_CONNECTED", None, f"the link is {states[0]}, not CONNECTED after a fresh read: nothing is read "
                                        "(ARCHITECTURE §5.1 rule 5)"),))
    since = utc(session_start(), "session_start")
    for attempts in (1, 2):
        attempt = _attempt(reader, kind, mode, account_check, now, since)
        after = link()
        states.append(_state(after))
        problems = [] if attempt.problem is None else [attempt.problem]
        if not _sendable(after) or after.epoch != before.epoch:
            problems.append(Problem("LINK_EVENT_DURING_READ", None, (
                f"the link went from {states[0]} (event {before.epoch}) to {states[-1]} "
                f"(event {getattr(after, 'epoch', '?')}) during the reads: they may have missed an order")))
        if not problems and attempt.ended_at is not None:
            problems.extend(_stale(attempt, attempt.ended_at))
        torn = () if problems else _tearing(attempt)
        if torn and attempts == 1:
            wait = max(e.executed_at for e in torn) + CLOCK_ALLOWANCE - utc(now(), "now")
            if wait > dt.timedelta(0):
                pause(min(wait, 2 * CLOCK_ALLOWANCE).total_seconds())
            continue
        if torn:
            problems.append(Problem("READS_TORN", None, (
                f"executions {', '.join(e.exec_id for e in torn)} came during the reads twice: the views do not "
                "agree in time")))
        break
    records = {} if problems else attempt.records
    return BrokerReads(
        mode, attempt.stamps[0][1], since, attempts, tuple(attempt.stamps), attempt.ended_at, tuple(states), before,
        attempt.account, tuple(problems), records.get("open_orders", ()), records.get("positions", ()),
        records.get("completed_orders", ()), records.get("executions", ()))


@dataclass(frozen=True)
class FlexRead:
    """One Flex read over the trade dates ``start``..``end``: its rows, or none and the problem ``FLEX_UNREADABLE``."""

    start: dt.date
    end: dt.date
    rows: tuple[Execution, ...]
    problem: Problem | None


def read_flex(history: Any, start: dt.date, end: dt.date) -> FlexRead:
    """Flex executions of ``start``..``end`` (design §5 step 4). ``FlexUnavailable``, ``OutsideStatement`` or a
    ``BrokerDataError`` (another account's statement included: ``parse_statement`` compares the account, P2-3; and an
    ``account_id`` that names none), a ``ConnectionError`` or ``TimeoutError`` (the account read behind ``account_id``),
    no history wired, or a row that is not a Flex ``Execution``, each give ``FLEX_UNREADABLE`` and no row: nothing of
    it can be booked. Days the caller gets wrong (``start`` after ``end``) are a ``ValueError``."""
    if not (isinstance(start, dt.date) and isinstance(end, dt.date)) or start > end:
        raise ValueError("start and end are trade dates, start <= end")
    if history is None:
        return FlexRead(start, end, (), Problem("FLEX_UNREADABLE", None, f"Flex {start} to {end}: no Flex history "
                                                                         "is wired"))
    check_history(history)
    try:
        rows = history.executions(start, end)
    except FLEX_ERRORS as exc:
        return FlexRead(start, end, (), Problem("FLEX_UNREADABLE", None,
                                                f"Flex {start} to {end}: {type(exc).__name__}: {exc}"))
    if not isinstance(rows, (list, tuple)) or not all(type(r) is Execution and r.source == "FLEX" for r in rows):
        return FlexRead(start, end, (), Problem("FLEX_UNREADABLE", None, f"Flex {start} to {end}: the history "
                                                                         "returned a row of another kind"))
    return FlexRead(start, end, tuple(rows), None)
