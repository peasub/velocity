"""S14-P03 K3: the ordered read (``velocity.reconcile.reads``; Rowan's design §5 step 2, §9 K3; Juno's S14-P03 reviews
P1-4, P2-3, P2-5 and P3-7; ARCHITECTURE §5.1 rule 5, §5.3; ADR-016 rules 2 and 6; ADR-018 rule 5; EX-1, EX-3).

Fakes only (``FakeAccount``, ``FakeReader``, a fake Flex opener): no network, and an autouse fixture asserts that no
``FakeAccount`` saw an order placed, modified or cancelled. Every account id is made up (ADR-002 rule 7).

Built later, with the run (``run.py``, after K4 and K5), and tested there: the ledger snapshot taken before the first
broker call, the MISMATCH record with no items, and the back-fill and Flex never called after an account stop. Here,
an account stop makes no other read and hands on no execution to back-fill.
"""

from __future__ import annotations

import ast
import datetime as dt
import subprocess
import sys
from dataclasses import fields, replace
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterator

import pytest

from velocity.broker import keys as broker_keys
from velocity.broker.fake import FakeAccount, FakeOrder, FakeReader, FakeWriter
from velocity.broker.flex import ExecutionHistory
from velocity.broker.link import LinkState, LinkStatus
from velocity.broker.types import (AccountSnapshot, BrokerDataError, BrokerRef, Execution, OrderType, OutsideApiWindow,
                                   Side)
from velocity.engine import live_exposure
from velocity.ledger import reads as ledger_reads
from velocity.reconcile import reads as reads_module
from velocity.reconcile import types as reconcile_types
from velocity.reconcile.reads import (CLOCK_ALLOWANCE, READ_MAX_AGE, READS, BrokerReads, check_history, check_reader,
                                      read_broker, read_flex)
from velocity.reconcile.types import PROBLEM_CODES, READ_PROBLEMS, Problem
from velocity.risk import account as risk_account

UTC = dt.timezone.utc
T0 = dt.datetime(2026, 12, 14, 15, 0, tzinfo=UTC)  # a Monday, 10:00 in New York
OPEN = dt.datetime(2026, 12, 14, 14, 30, tzinfo=UTC)  # its regular open
CON = 265598
TICK = dt.timedelta(milliseconds=10)
FLEX_FIXTURE = Path(__file__).parent / "fixtures" / "flex" / "statement_2026-10-09_2026-10-13.xml"
FLEX_SENT = ('<FlexStatementResponse><Status>Success</Status><ReferenceCode>1111111111</ReferenceCode>'
             '<Url>https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService/GetStatement</Url>'
             '</FlexStatementResponse>')


@pytest.fixture(autouse=True)
def nothing_is_sent(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Design §9: after every reconciler test, no ``FakeAccount`` saw a place, modify or cancel."""
    made: list[FakeAccount] = []
    init = FakeAccount.__init__

    def tracking(self: FakeAccount, *args: Any, **kw: Any) -> None:
        init(self, *args, **kw)
        made.append(self)

    monkeypatch.setattr(FakeAccount, "__init__", tracking)
    yield
    assert [b.events for b in made] == [[] for _ in made]


class Clock:
    """One wall clock for the reader and the reconciler: each ``now()`` moves it on by ``tick``; ``pause`` moves it on
    by the seconds asked and records them, and the time it started from."""

    def __init__(self, at: dt.datetime = T0, tick: dt.timedelta = TICK) -> None:
        self.at, self.tick = at, tick
        self.paused: list[float] = []
        self.paused_from: list[dt.datetime] = []

    def now(self) -> dt.datetime:
        self.at += self.tick
        return self.at

    def pause(self, seconds: float) -> None:
        self.paused.append(seconds)
        self.paused_from.append(self.at)
        self.at += dt.timedelta(seconds=seconds)


class Recording:
    """A ``FakeReader`` that records each read, runs ``before[read]`` ahead of it and passes its answer through
    ``change[read]``. It reads only: it has no place, cancel or amend."""

    def __init__(self, reader: FakeReader) -> None:
        self.reader = reader
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.before: dict[str, Callable[[], None]] = {}
        self.change: dict[str, Callable[[Any], Any]] = {}

    def _read(self, name: str, *args: Any) -> Any:
        self.calls.append((name, args))
        if name in self.before:
            self.before[name]()
        answer = getattr(self.reader, name)(*args)
        return self.change[name](answer) if name in self.change else answer

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]

    def account(self) -> Any:
        return self._read("account")

    def open_orders(self) -> Any:
        return self._read("open_orders")

    def positions(self) -> Any:
        return self._read("positions")

    def completed_orders(self) -> Any:
        return self._read("completed_orders")

    def executions(self, since: dt.datetime) -> Any:
        return self._read("executions", since)


def rest(book: FakeAccount, perm: int, *, ref: str = "VEL-S1", order_id: int = 101, side: Side = Side.SELL,
         kind: OrderType = OrderType.STOP, status: str = "Submitted", oca: str | None = None) -> None:
    """An order IBKR shows (placed before the test: nothing is sent here)."""
    book.orders[perm] = FakeOrder(ref, order_id, 21, perm, CON, side, kind, 100,
                                  D("90") if kind is OrderType.STOP else None, None if kind is OrderType.STOP else D("95"),
                                  status, oca_group=oca)


def executed(book: FakeAccount, at: dt.datetime, exec_id: str = "0000e0d5.0001.01.01") -> Execution:
    """An execution IBKR lists today, timed ``at``."""
    found = Execution(exec_id, "VEL-E1", BrokerRef("VEL-E1", 100, 21, 9100), CON, "BOT", 100, D("95"), "USD", at, at,
                      "API")
    book.executions.append(found)
    return found


def setup(**account: Any) -> tuple[FakeAccount, Recording, Clock]:
    clock = Clock()
    book = FakeAccount(**account)
    return book, Recording(FakeReader(book, now=clock.now, session_start=lambda: OPEN)), clock


def read(book: FakeAccount, reader: Any, clock: Clock, *, mode: str = "PAPER", link: Callable[[], object] | None = None,
         check: Callable[[AccountSnapshot], str | None] = lambda a: None, since: dt.datetime = OPEN,
         now: Callable[[], dt.datetime] | None = None) -> BrokerReads:
    return read_broker(reader, mode=mode, link=link or book.link.status, now=now or clock.now,
                       session_start=lambda: since, account_check=check, pause=clock.pause)


def codes(reads: BrokerReads) -> tuple[str, ...]:
    return tuple(p.code for p in reads.problems)


def nothing_handed_on(reads: BrokerReads) -> bool:
    return not (reads.complete or reads.open_orders or reads.positions or reads.completed_orders or reads.executions)


# --------------------------------------------------------------------------------------------------- the order


def test_the_five_reads_come_in_park_9s_order_each_stamped_before_its_request_even_when_empty() -> None:
    """Design §5 step 2 (P1-4): account, open orders, positions, completed orders, then ``executions(session_start)``;
    a stamp is taken before each, strictly increasing, and present for an empty list. ``as_of`` is the account's."""
    book, reader, clock = setup()
    got = read(book, reader, clock)
    assert reader.names() == list(READS) and reader.calls[-1] == ("executions", (OPEN,))
    assert got.complete and got.problems == () and got.attempts == 1 and got.executions_since == OPEN
    assert [name for name, _ in got.stamps] == list(READS)
    times = [t for _, t in got.stamps]
    assert all(a < b for a, b in zip(times, times[1:])) and got.ended_at is not None and times[-1] < got.ended_at
    assert got.as_of == got.stamp("account") == times[0] and got.stamp("nothing") is None
    assert (got.open_orders, got.positions, got.completed_orders, got.executions) == ((), (), (), ())
    assert got.link_states == ("CONNECTED", "CONNECTED") and got.link == book.link.status()


def test_a_complete_read_hands_on_every_record_and_keeps_only_the_masked_account() -> None:
    book, reader, clock = setup(positions={CON: ("AAPL", 100, D("95"))})
    rest(book, 5001, oca="OCA-1")
    rest(book, 5002, ref="", order_id=7, status="Cancelled")
    early = executed(book, T0 - dt.timedelta(minutes=10))
    got = read(book, reader, clock)
    assert got.complete and got.attempts == 1
    assert [(o.broker_ref.perm_id, o.oca_group) for o in got.open_orders] == [(5001, "OCA-1")]  # IBKR's ocaGroup
    assert [(o.broker_ref.perm_id, o.oca_group) for o in got.completed_orders] == [(5002, None)]
    assert [(p.con_id, p.quantity) for p in got.positions] == [(CON, 100)] and got.executions == (early,)
    assert (got.account.masked, got.account.kind) == ("DU*****01", "PAPER")  # type: ignore[union-attr]
    assert "DU0000001" not in repr(got)  # the full id stays with risk (ADR-002 rule 7)


def test_each_record_is_stamped_within_its_own_read() -> None:
    book, reader, clock = setup(positions={CON: ("AAPL", 100, D("95"))})
    rest(book, 5001)
    got = read(book, reader, clock)
    for name, records in (("open_orders", got.open_orders), ("positions", got.positions)):
        start = got.stamp(name)
        assert start is not None and all(start < r.as_of < got.ended_at for r in records)  # type: ignore[operator]


@pytest.mark.parametrize("mode, account_id", [("PAPER", "DU0000001"), ("LIVE_READ_ONLY", "U0000001"),
                                              ("LIVE", "U0000001")])
def test_each_mode_reads_its_own_kind_of_account(mode: str, account_id: str) -> None:
    book, reader, clock = setup(account_id=account_id)
    got = read(book, reader, clock, mode=mode)
    assert got.complete and got.account is not None and got.account.kind == ("PAPER" if mode == "PAPER" else "LIVE")


@pytest.mark.parametrize("mode", ["DEV", "BACKTEST", "paper", "", None])
def test_a_mode_without_an_account_is_refused(mode: Any) -> None:
    book, reader, clock = setup()
    with pytest.raises(ValueError, match="PAPER, LIVE_READ_ONLY or LIVE"):
        read(book, reader, clock, mode=mode)
    assert reader.calls == []


# --------------------------------------------------------------------------------------------------- the link


def _down(book: FakeAccount) -> None:
    book.log_out(T0)


def _awaiting(book: FakeAccount) -> None:
    book.log_in(T0)  # connected, no fresh read yet: reads only


@pytest.mark.parametrize("spoil", [_down, _awaiting])
def test_a_link_not_connected_before_the_reads_reads_nothing(spoil: Callable[[FakeAccount], None]) -> None:
    """Design §5 step 2: the link must be ``CONNECTED`` (``sendable``) with a fresh read; otherwise
    ``LINK_NOT_CONNECTED``, nothing is read, and the run has no items (P2-5)."""
    book, reader, clock = setup()
    spoil(book)
    got = read(book, reader, clock)
    assert codes(got) == ("LINK_NOT_CONNECTED",) and reader.calls == [] and got.attempts == 0
    assert nothing_handed_on(got) and got.stamps == () and got.account is None and got.as_of > T0
    assert got.link == book.link.status()  # Juno's K3 review, P3-2: its reconnect and fresh-read times are kept


@pytest.mark.parametrize("status", [
    "CONNECTED", None, LinkStatus(LinkState.CONNECTED, T0, T0, None, None, 3)])  # text; nothing; no fresh read
def test_a_link_status_that_is_not_a_connected_one_after_a_fresh_read_reads_nothing(status: object) -> None:
    book, reader, clock = setup()
    got = read(book, reader, clock, link=lambda: status)
    assert codes(got) == ("LINK_NOT_CONNECTED",) and reader.calls == []
    assert got.link == (status if isinstance(status, LinkStatus) else None)


def _flap(book: FakeAccount, clock: Clock, *, fresh: bool) -> Callable[[], None]:
    def flap() -> None:
        book.lose_link(clock.now())  # IBKR's 1100, then 1102: the Gateway may have queued or missed an order
        book.restore_link(clock.now())
        if fresh:
            book.link.fresh_read(lambda: None, clock.now())  # CONNECTED again, but a later epoch
    return flap


@pytest.mark.parametrize("fresh", [False, True])
def test_a_link_event_during_the_reads_is_a_problem_even_when_connected_again(fresh: bool) -> None:
    """The link must be ``CONNECTED`` after the reads **with the same epoch**: a 1100 and a 1102 during them, even
    with a fresh read after, gives ``LINK_EVENT_DURING_READ``, and nothing is handed on."""
    book, reader, clock = setup()
    reader.before["positions"] = _flap(book, clock, fresh=fresh)
    got = read(book, reader, clock)
    assert codes(got) == ("LINK_EVENT_DURING_READ",) and nothing_handed_on(got)
    assert got.link_states == ("CONNECTED", "CONNECTED" if fresh else "AWAITING_READ")
    assert reader.names() == list(READS)  # each read itself returned


@pytest.mark.parametrize("after", ["DOWN", "AWAITING_READ", "text", "none"])
def test_the_link_after_the_reads_must_be_connected_whatever_its_epoch(after: str) -> None:
    """The after-check reads the state as well as the epoch: a status that is not ``CONNECTED`` (or not a status at
    all) fails it even when its epoch is the one before, which a ``LinkMonitor`` never gives but a wiring might."""
    book, reader, clock = setup()
    first = book.link.status()
    later = {"DOWN": replace(first, state=LinkState.DOWN), "AWAITING_READ": replace(first, state=LinkState.AWAITING_READ),
             "text": "CONNECTED", "none": None}[after]
    statuses = iter([first, later])
    got = read(book, reader, clock, link=lambda: next(statuses))
    assert codes(got) == ("LINK_EVENT_DURING_READ",) and nothing_handed_on(got)


def test_a_link_lost_during_the_reads_fails_the_read_and_is_named() -> None:
    book, reader, clock = setup()
    reader.before["positions"] = lambda: book.lose_link(clock.now())
    got = read(book, reader, clock)
    assert codes(got) == ("READ_FAILED", "LINK_EVENT_DURING_READ") and got.link_states == ("CONNECTED", "LINK_LOST")
    assert reader.names() == ["account", "open_orders", "positions"] and nothing_handed_on(got)


# --------------------------------------------------------------------------------------------------- freshness


def _older(by: dt.timedelta) -> Callable[[Any], Any]:
    return lambda records: [replace(r, as_of=r.as_of - by) for r in records]


@pytest.mark.parametrize("name, change", [
    ("positions", _older(dt.timedelta(seconds=1))),  # a copy from before this read
    ("open_orders", _older(dt.timedelta(microseconds=1) + TICK)),  # 1 µs before its read's stamp
    ("completed_orders", lambda rs: [replace(r, as_of=T0 + dt.timedelta(hours=1)) for r in rs]),  # after the end
    ("account", lambda a: replace(a, as_of=a.as_of - dt.timedelta(minutes=5))),
])
def test_a_record_stamped_outside_its_read_is_read_stale(name: str, change: Callable[[Any], Any]) -> None:
    """Design §5 step 2: every record is stamped at or after its read's stamp and at most ``READ_MAX_AGE`` before the
    end (``LiveExposure._fresh``'s test), and never after the end; otherwise ``READ_STALE``, with nothing handed on."""
    book, reader, clock = setup(positions={CON: ("AAPL", 100, D("95"))})
    rest(book, 5001)
    rest(book, 5002, ref="", order_id=7, status="Filled")
    reader.change[name] = change
    got = read(book, reader, clock)
    assert codes(got) == ("READ_STALE",) and nothing_handed_on(got) and got.attempts == 1
    assert name in got.problems[0].detail or name == "account"


def test_reads_slower_than_the_max_age_make_the_first_record_stale() -> None:
    book, reader, clock = setup()
    reader.before["executions"] = lambda: setattr(clock, "at", clock.at + READ_MAX_AGE)
    assert codes(read(book, reader, clock)) == ("READ_STALE",)
    book2, reader2, clock2 = setup()
    reader2.before["executions"] = lambda: setattr(clock2, "at", clock2.at + READ_MAX_AGE - 10 * TICK)
    assert read(book2, reader2, clock2).complete  # within the bound: the account is just under 2 minutes old


def test_a_clock_that_goes_back_during_the_reads_is_read_stale() -> None:
    book, reader, clock = setup()
    reader.before["positions"] = lambda: setattr(clock, "at", clock.at - dt.timedelta(seconds=1))
    got = read(book, reader, clock)
    assert codes(got) == ("READ_STALE",) and "clock went back" in got.problems[0].detail


def _stands_still(clock: Clock, reading: int) -> Callable[[], dt.datetime]:
    """The reconciler's clock, whose reading number ``reading`` (0 the account's stamp, 1 to 4 the next reads', 5 the
    end) repeats the one before it. The reader's own clock moves on as before, so every record stays fresh."""
    seen: list[dt.datetime] = []

    def now() -> dt.datetime:
        seen.append(seen[-1] if len(seen) == reading else clock.now())
        return seen[-1]

    return now


@pytest.mark.parametrize("reading", [1, 2, 3])
def test_equal_stamps_among_the_first_four_reads_are_read_stale(reading: int) -> None:
    """Juno's K3 review, P3-2: design §7's record and S13-P07's read want ``account < open orders < positions <
    completed orders``, so a run whose clock did not move between two of them is ``READ_STALE`` in the read (recorded),
    not a record K5's check refuses later."""
    book, reader, clock = setup(positions={CON: ("AAPL", 100, D("95"))})
    rest(book, 5001)
    got = read(book, reader, clock, now=_stands_still(clock, reading))
    first, then = READS[reading - 1], READS[reading]
    assert got.stamp(first) == got.stamp(then) and got.attempts == 1
    assert codes(got) == ("READ_STALE",) and nothing_handed_on(got)
    assert "did not move" in got.problems[0].detail and f"{first} and {then}" in got.problems[0].detail


@pytest.mark.parametrize("reading", [4, 5])
def test_the_executions_read_and_the_end_may_share_the_stamp_before_them(reading: int) -> None:
    """Design §7: ``completed orders <= executions``; the end is never before the executions read's stamp."""
    book, reader, clock = setup(positions={CON: ("AAPL", 100, D("95"))})
    rest(book, 5001)
    got = read(book, reader, clock, now=_stands_still(clock, reading))
    stamps = [t for _, t in got.stamps] + [got.ended_at]
    assert stamps[reading] == stamps[reading - 1] and got.complete


# --------------------------------------------------------------------------------------------------- torn reads


def test_a_fill_during_the_reads_gives_one_re_read_after_it_is_the_allowance_old() -> None:
    """Design §5 step 2: an execution timed at or after ``t_orders − CLOCK_ALLOWANCE`` tears the read; all five are
    read again, once. The re-read waits until that fill is ``CLOCK_ALLOWANCE`` old, so the same fill does not tear it
    again, and the run's ``as_of`` is the re-read's."""
    book, reader, clock = setup()
    fills: list[Execution] = []
    reader.before["positions"] = lambda: fills.append(executed(book, clock.at)) if not fills else None
    got = read(book, reader, clock)
    assert got.complete and got.attempts == 2 and got.executions == tuple(fills)
    assert reader.names() == list(READS) * 2 and len(clock.paused) == 1
    assert 0 < clock.paused[0] <= CLOCK_ALLOWANCE.total_seconds()
    assert got.as_of == got.stamp("account") and got.as_of > fills[0].executed_at + CLOCK_ALLOWANCE
    assert got.link_states == ("CONNECTED",) * 3


def test_a_second_torn_read_is_reads_torn_and_there_is_never_a_third() -> None:
    book, reader, clock = setup()
    count = iter(range(1, 10))
    reader.before["completed_orders"] = lambda: executed(book, clock.at, f"0000e0d5.{next(count):04d}.01.01")
    got = read(book, reader, clock)
    assert codes(got) == ("READS_TORN",) and got.attempts == 2 and nothing_handed_on(got)
    assert reader.names() == list(READS) * 2 and len(clock.paused) == 1
    assert "0000e0d5.0002.01.01" in got.problems[0].detail


@pytest.mark.parametrize("before_edge, attempts", [(dt.timedelta(0), 2), (dt.timedelta(microseconds=1), 1)])
def test_the_tear_edge_is_the_open_orders_stamp_less_the_clock_allowance(before_edge: dt.timedelta,
                                                                          attempts: int) -> None:
    book, reader, clock = setup()
    seen: list[dt.datetime] = []

    def at_the_edge() -> None:
        if not seen:  # the open-orders read's stamp is the clock now: no tick since it was taken
            seen.append(clock.at)
            executed(book, clock.at - CLOCK_ALLOWANCE - before_edge)

    reader.before["open_orders"] = at_the_edge
    got = read(book, reader, clock)
    assert got.complete and got.attempts == attempts


def test_a_fill_timed_far_ahead_waits_at_most_twice_the_allowance_then_is_reads_torn() -> None:
    """IBKR's clock an hour ahead (or a time-zone slip) never makes the run wait an hour: one pause of at most twice
    ``CLOCK_ALLOWANCE``, then ``READS_TORN`` (fail closed)."""
    book, reader, clock = setup()
    executed(book, T0 + dt.timedelta(hours=1))
    got = read(book, reader, clock)
    assert codes(got) == ("READS_TORN",) and clock.paused == [2 * CLOCK_ALLOWANCE.total_seconds()]


def test_the_re_read_waits_for_the_latest_tearing_fill_not_the_earliest() -> None:
    """Juno's K3 review, P3-5 (2): two fills 3 s apart both tear the first read. The pause runs until the later one is
    ``CLOCK_ALLOWANCE`` old, so the re-read is clean; a pause measured from the earlier one is torn again by the
    later (``READS_TORN``)."""
    book, reader, clock = setup()
    early = executed(book, T0 - dt.timedelta(seconds=3), "0000e0d5.0001.01.01")
    late = executed(book, T0, "0000e0d5.0002.01.01")
    got = read(book, reader, clock)
    assert got.complete and got.attempts == 2 and set(got.executions) == {early, late}
    assert clock.paused == [(late.executed_at + CLOCK_ALLOWANCE - clock.paused_from[0]).total_seconds()]
    re_read = got.stamp("open_orders")
    assert re_read is not None and late.executed_at < re_read - CLOCK_ALLOWANCE


def test_an_execution_before_the_reads_tears_nothing() -> None:
    book, reader, clock = setup()
    executed(book, T0 - CLOCK_ALLOWANCE - dt.timedelta(seconds=1))
    got = read(book, reader, clock)
    assert got.complete and got.attempts == 1 and clock.paused == []


# --------------------------------------------------------------------------------------------------- failures


def _raise(error: BaseException) -> Callable[..., None]:
    def raising(*args: Any, **kw: Any) -> None:
        raise error
    return raising


@pytest.mark.parametrize("name", READS)
@pytest.mark.parametrize("error", [
    ConnectionError("socket closed, token=abcdef0123456789xyz"), TimeoutError("IBKR did not answer"),
    BrokerDataError("positions: 0.5 is not a whole number of shares (account DU1234567)"),
    OutsideApiWindow("before today's session start; ask Flex")])
def test_a_reader_that_raises_gives_read_failed_recorded_never_raised(name: str, error: Exception) -> None:
    """Design §5 step 2: ``ConnectionError``, ``BrokerDataError`` and ``OutsideApiWindow`` (and a ``TimeoutError``,
    IBKR not answering) give ``READ_FAILED``, with the text redacted; no further read is made and nothing is handed
    on (P2-5)."""
    book, reader, clock = setup()
    reader.before[name] = _raise(error)
    got = read(book, reader, clock)
    assert codes(got) == ("READ_FAILED",) and nothing_handed_on(got) and got.attempts == 1
    assert reader.names() == list(READS[:READS.index(name) + 1])
    detail = got.problems[0].detail
    assert name in detail and type(error).__name__ in detail
    assert "abcdef0123456789xyz" not in detail and "DU1234567" not in detail


def test_an_executions_window_before_todays_start_is_read_failed() -> None:
    book, reader, clock = setup()
    got = read(book, reader, clock, since=OPEN - dt.timedelta(minutes=1))
    assert codes(got) == ("READ_FAILED",) and "OutsideApiWindow" in got.problems[0].detail


def test_any_other_exception_is_not_a_broker_failure_and_reaches_the_engine() -> None:
    """A bug is not a read failure: it propagates, and the engine handles it as a failed run (design §5 step 10,
    P3-4)."""
    book, reader, clock = setup()
    reader.before["positions"] = _raise(RuntimeError("a bug"))
    with pytest.raises(RuntimeError, match="a bug"):
        read(book, reader, clock)


@pytest.mark.parametrize("name, change", [
    ("account", lambda a: None),
    ("positions", lambda rs: [*rs, {"con_id": CON, "quantity": 5}]),
    ("open_orders", lambda rs: iter(rs)),
    ("executions", lambda rs: [replace(e, source="FLEX") for e in rs]),
    ("completed_orders", lambda rs: None),
])
def test_a_reader_that_answers_with_another_kind_of_record_gives_read_failed(name: str,
                                                                              change: Callable[[Any], Any]) -> None:
    book, reader, clock = setup()
    executed(book, T0 - dt.timedelta(minutes=10))
    reader.change[name] = change
    got = read(book, reader, clock)
    assert codes(got) == ("READ_FAILED",) and nothing_handed_on(got) and "another kind" in got.problems[0].detail


def _subclassed(record: Any) -> Any:
    """The same record, as an instance of a subclass of its type."""
    kind = type(f"Sub{type(record).__name__}", (type(record),), {})
    return kind(**{f.name: getattr(record, f.name) for f in fields(record) if f.init})


@pytest.mark.parametrize("name", READS)
def test_a_record_of_a_subclass_of_the_reads_type_gives_read_failed(name: str) -> None:
    """Juno's K3 review, P3-5 (1): the read takes each record's exact type (``type(r) is``), so a subclass, which may
    change any field's meaning, is another kind of record."""
    book, reader, clock = setup(positions={CON: ("AAPL", 100, D("95"))})
    rest(book, 5001)
    rest(book, 5002, ref="", order_id=7, status="Cancelled")
    executed(book, T0 - dt.timedelta(minutes=10))
    reader.change[name] = _subclassed if name == "account" else (lambda rs: [_subclassed(r) for r in rs])
    got = read(book, reader, clock)
    assert codes(got) == ("READ_FAILED",) and nothing_handed_on(got) and "another kind" in got.problems[0].detail
    assert reader.names() == list(READS[:READS.index(name) + 1])


IB_CALLS = {"account": "accountValues", "open_orders": "reqAllOpenOrders", "positions": "reqPositions",
            "completed_orders": "reqCompletedOrders", "executions": "reqExecutions"}  # the client call behind each read


def _over_ibkr(spoil: Callable[[Any], None] = lambda ib: None) -> BrokerReads:
    """``read_broker`` over the real ``IbkrReader`` and the project's fake client (``fake_ib``): nothing connects."""
    from fake_ib import API, FakeIB

    from velocity.broker.ibkr import IbkrReader

    clock = Clock()
    ib = FakeIB(values=[SimpleNamespace(account="DU0000001", tag=tag, value="1000", currency="USD", modelCode="")
                        for tag in ("TotalCashValue", "SettledCash", "NetLiquidation")])
    spoil(ib)
    reader = IbkrReader(ib, now=clock.now, session_start=lambda: OPEN, connected=lambda: True, api=API)
    linked = LinkStatus(LinkState.CONNECTED, T0, T0, T0, None, 1)
    return read_broker(reader, mode="PAPER", link=lambda: linked, now=clock.now, session_start=lambda: OPEN,
                       account_check=lambda a: None, pause=clock.pause)


def _client_raises(call: str, error: Exception) -> Callable[[Any], None]:
    return lambda ib: setattr(ib, call, _raise(error))


@pytest.mark.parametrize("name", READS)
def test_ibkrs_request_error_on_any_read_is_read_failed_not_a_failed_run(name: str) -> None:
    """Juno's K3 review, P3-1: the Gateway connection sets ``RaiseRequestErrors``, so an IBKR error for one of the five
    requests raises ib_async's ``RequestError``. ``IbkrReader`` gives it as ``BrokerDataError``, so the run records
    ``READ_FAILED`` (cleared by the next CLEAN run) instead of leaving ``run()`` as a failed run, which would trip
    ``STALE_INPUT``. Its text is redacted and no further read is made."""
    from fake_ib import RequestError

    assert _over_ibkr().complete  # the control: the same read with no error is complete
    got = _over_ibkr(_client_raises(IB_CALLS[name], RequestError(7, 321, "Error validating request, DU1234567")))
    assert codes(got) == ("READ_FAILED",) and nothing_handed_on(got) and got.attempts == 1
    assert [read_name for read_name, _ in got.stamps] == list(READS[:READS.index(name) + 1])
    detail = got.problems[0].detail
    assert detail.startswith(f"{name}: BrokerDataError") and "321" in detail and "DU1234567" not in detail


def test_any_other_error_under_the_ibkr_reader_still_reaches_the_engine() -> None:
    """Only IBKR's request error becomes ``READ_FAILED``. Any other exception is a bug and reaches the engine (a failed
    run). That includes an ``AttributeError`` on an object without its field (Juno's probe): ib_async's read objects
    always carry every field, so only Velocity's own code can raise it (P3-1's optional part, declined)."""
    def tagless(ib: Any) -> None:
        ib.values = [SimpleNamespace(account="DU0000001", value="1", currency="USD")]

    with pytest.raises(AttributeError):
        _over_ibkr(tagless)
    with pytest.raises(RuntimeError, match="a bug"):
        _over_ibkr(_client_raises("reqPositions", RuntimeError("a bug")))


# --------------------------------------------------------------------------------------------------- the account stop


@pytest.mark.parametrize("mode, account_id, kind", [
    ("LIVE", "DU0000001", "PAPER"), ("LIVE_READ_ONLY", "DU0000001", "PAPER"), ("PAPER", "U0000001", "LIVE"),
    ("PAPER", "DF0000001", None), ("LIVE", "DF0000001", None)])
def test_an_account_of_another_kind_stops_the_read_at_once(mode: str, account_id: str, kind: str | None) -> None:
    """P2-3: a kind that does not match the mode is ``ACCOUNT_KIND``; no other read is made, so no execution of
    another account reaches the back-fill; only the masked id and kind are kept; the read is incomplete."""
    book, reader, clock = setup(account_id=account_id, positions={CON: ("AAPL", 100, D("95"))})
    executed(book, T0 - dt.timedelta(minutes=10))
    got = read(book, reader, clock, mode=mode)
    assert codes(got) == ("ACCOUNT_KIND",) and reader.names() == ["account"] and nothing_handed_on(got)
    assert got.account is not None and got.account.kind == kind and got.stamp("account") == got.as_of
    assert account_id not in repr(got) and account_id not in got.problems[0].detail


def test_an_account_risks_check_refuses_stops_the_read_with_the_reason_redacted() -> None:
    """P2-3: the injected ``account_check`` (risk's ``account_mismatch`` with the mode's allow-list, through the
    engine's ``account_check_of``) gets the full snapshot; a refusal is ``ACCOUNT_NOT_ALLOWED`` and stops the read."""
    book, reader, clock = setup(positions={CON: ("AAPL", 100, D("95"))})
    seen: list[AccountSnapshot] = []

    def check(account: AccountSnapshot) -> str | None:
        seen.append(account)
        reason = risk_account.account_mismatch("PAPER", account.account_id, ("DU0000002",))
        return None if reason is None else f"{reason.code}: {reason.text} ({account.account_id})"

    got = read(book, reader, clock, check=check)
    assert codes(got) == ("ACCOUNT_NOT_ALLOWED",) and reader.names() == ["account"] and nothing_handed_on(got)
    assert [a.account_id for a in seen] == ["DU0000001"]
    assert got.problems[0].detail.startswith("ACCOUNT_NOT_ALLOWED: ") and "DU0000001" not in got.problems[0].detail
    book2, reader2, clock2 = setup()  # an empty refusal still refuses: only None allows
    assert codes(read(book2, reader2, clock2, check=lambda a: "")) == ("ACCOUNT_NOT_ALLOWED",)


# --------------------------------------------------------------------------------------------------- the reader


def test_the_reconciler_refuses_a_writer_and_anything_that_can_send() -> None:
    """Design §4: ``TypeError`` for a ``FakeWriter`` and for any object with ``place``, ``cancel`` or ``amend``, before
    the link or any read is touched."""
    book, reader, clock = setup()
    writer = FakeWriter(book, 21)
    touched: list[str] = []

    def link() -> object:
        touched.append("link")
        return book.link.status()

    for bad in (writer, type("R", (Recording,), {"cancel": lambda self, ref: None})(reader.reader),
                type("R", (Recording,), {"amend": None})(reader.reader),
                type("R", (Recording,), {"place": lambda self, i: None})(reader.reader)):
        with pytest.raises(TypeError, match="reads only"):
            check_reader(bad)
        with pytest.raises(TypeError, match="reads only"):
            read(book, bad, clock, link=link)
    assert touched == [] and book.events == []
    with pytest.raises(TypeError, match="no completed_orders"):
        check_reader(type("Partial", (), {n: lambda self: [] for n in READS if n != "completed_orders"})())
    check_reader(reader.reader)
    check_reader(reader)


def test_the_ibkr_reader_passes_the_check() -> None:
    from fake_ib import API, FakeIB  # the adapter over a fake client: nothing connects

    from velocity.broker.ibkr import IbkrReader
    check_reader(IbkrReader(FakeIB(), now=lambda: T0, session_start=lambda: OPEN, connected=lambda: True, api=API))


# --------------------------------------------------------------------------------------------------- Flex


class Opener:
    """A fake urlopen: answers in order (``test_broker_flex.py``'s); nothing connects."""

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)

    def __call__(self, request: Any, timeout: float) -> Any:
        import io
        return io.BytesIO(self.answers.pop(0).encode("utf-8"))


API_ROW = Execution("0000e0d5.0001.01.01", "VEL-E1", BrokerRef("VEL-E1", 100, 21, 9100), CON, "BOT", 100, D("95"),
                    "USD", T0, T0, "API")


def history(*answers: str, account: str | None = "DU0000001", token: str | None = "fake-flex-token-0123") -> Any:
    return ExecutionHistory("000000", now=lambda: T0, secret=lambda name: token, urlopen=Opener(*answers),
                            account_id=(lambda: account) if account else None, sleep=lambda s: None)


def test_a_history_without_the_account_id_is_refused() -> None:
    """P2-3: without ``account_id`` a statement of another account would be accepted, so ``ValueError``."""
    with pytest.raises(ValueError, match="account_id"):
        check_history(history(account=None))
    with pytest.raises(ValueError, match="account_id"):
        read_flex(history(account=None), dt.date(2026, 10, 12), dt.date(2026, 10, 13))
    with pytest.raises(TypeError, match="executions"):
        check_history(object())
    check_history(None)
    check_history(history())


def test_a_statement_of_another_account_is_flex_unreadable_and_nothing_is_handed_on() -> None:
    """P2-3 through ``parse_statement``'s account check: ``FLEX_UNREADABLE``, no row (so nothing can be booked)."""
    got = read_flex(history(FLEX_SENT, FLEX_FIXTURE.read_text(), account="DU0000002"), dt.date(2026, 10, 12),
                    dt.date(2026, 10, 13))
    assert got.rows == () and got.problem is not None and got.problem.code == "FLEX_UNREADABLE"
    assert "another account" in got.problem.detail and "DU0000002" not in got.problem.detail


def _account_read_fails() -> str:
    raise ConnectionError("the account read behind account_id lost the link")


@pytest.mark.parametrize("account", [lambda: None, lambda: "", _account_read_fails])
def test_an_account_id_that_names_no_account_or_fails_is_flex_unreadable(account: Callable[[], Any]) -> None:
    """Kai's K3 self-review: a wired ``account_id`` that answers no account would skip ``parse_statement``'s check
    (P2-3), and one whose account read fails would escape the run; each is ``FLEX_UNREADABLE``, with no row."""
    source = ExecutionHistory("000000", now=lambda: T0, secret=lambda name: "fake-flex-token-0123",
                              urlopen=Opener(FLEX_SENT, FLEX_FIXTURE.read_text()), account_id=account,
                              sleep=lambda s: None)
    got = read_flex(source, dt.date(2026, 10, 12), dt.date(2026, 10, 13))
    assert got.rows == () and got.problem is not None and got.problem.code == "FLEX_UNREADABLE"


def test_flex_reads_its_rows_and_every_failure_is_flex_unreadable() -> None:
    day, next_day = dt.date(2026, 10, 12), dt.date(2026, 10, 13)
    good = read_flex(history(FLEX_SENT, FLEX_FIXTURE.read_text()), day, next_day)
    assert good.problem is None and [e.exec_id for e in good.rows] == ["0000f1a1.0002.01.01", "0000f1a1.0003.01.01"]
    assert all(e.source == "FLEX" for e in good.rows) and (good.start, good.end) == (day, next_day)
    failures = {
        "no token": history(token=None),  # FlexUnavailable
        "outside": history(FLEX_SENT, FLEX_FIXTURE.read_text()),  # OutsideStatement (asked from 2026-10-08)
        "unreadable": history(FLEX_SENT, FLEX_FIXTURE.read_text().replace('quantity="-20"', 'quantity="-20.5"', 1)),
        "not wired": None,
        "api rows": type("H", (), {"account_id": lambda self: "DU0000001",
                                   "executions": lambda self, s, e: [API_ROW]})(),
    }
    for why, source in failures.items():
        start = dt.date(2026, 10, 8) if why == "outside" else day
        got = read_flex(source, start, next_day)
        assert got.rows == () and got.problem is not None and got.problem.code == "FLEX_UNREADABLE", why
    with pytest.raises(ValueError, match="start <= end"):
        read_flex(history(), next_day, day)


# --------------------------------------------------------------------------------------------------- records


def test_an_incomplete_read_can_hand_on_no_record() -> None:
    book, reader, clock = setup(positions={CON: ("AAPL", 100, D("95"))})
    got = read(book, reader, clock)
    with pytest.raises(ValueError, match="no record"):
        replace(got, problems=(Problem("READ_STALE", None, "stale"),))
    assert not replace(got, stamps=got.stamps[:4]).complete and not replace(got, ended_at=None).complete


def test_a_problem_is_redacted_and_names_a_known_code() -> None:
    p = Problem("READ_FAILED", None, "socket closed, token=abcdef0123456789xyz, account U1234567")
    assert "abcdef0123456789xyz" not in p.detail and "U1234567" not in p.detail
    for bad in (dict(code="NOPE"), dict(con_id=0), dict(con_id=True), dict(detail=""), dict(refs=["a"]),
                dict(refs=("",)), dict(sessions=(T0,))):
        with pytest.raises(ValueError):
            Problem(**{**dict(code="BACKFILL_REFUSED", con_id=CON, detail="x"), **bad})  # type: ignore[arg-type]
    assert Problem("BACKFILL_REFUSED", CON, "x", ("aa01.0001.01",), (dt.date(2026, 12, 14),)).refs == ("aa01.0001.01",)
    assert {broker_keys.KEY_CONFLICT, broker_keys.INTENT_MISMATCH} <= set(PROBLEM_CODES) and len(PROBLEM_CODES) == 21
    assert READ_PROBLEMS == ("LINK_NOT_CONNECTED", "READ_STALE", "LINK_EVENT_DURING_READ", "READS_TORN", "READ_FAILED",
                             "ACCOUNT_KIND", "ACCOUNT_NOT_ALLOWED")


def test_the_max_age_is_the_one_risk_and_the_ledger_use() -> None:
    assert READ_MAX_AGE == live_exposure.READ_MAX_AGE == ledger_reads.READ_MAX_AGE == risk_account.SEND_READ_MAX_AGE
    assert CLOCK_ALLOWANCE == dt.timedelta(seconds=5)


# --------------------------------------------------------------------------------------------------- seams


ALLOWED = {"__future__", "dataclasses", "datetime", "typing", "velocity.broker.flex", "velocity.broker.link",
           "velocity.broker.reader", "velocity.broker.types", "velocity.reconcile.types", "velocity.reporting.redact"}
DENIED = ("velocity.broker.writer", "velocity.broker.ibkr", "velocity.broker.gateway", "velocity.broker.wiring",
          "velocity.broker.fake", "velocity.risk.engine", "velocity.risk.halts", "velocity.risk.approval",
          "velocity.engine.executions")


@pytest.mark.parametrize("module", [reads_module, reconcile_types])
def test_the_read_imports_only_what_design_3_2_allows_and_sends_nothing(module: Any) -> None:
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert imported <= ALLOWED, imported - ALLOWED
    calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not calls & {"place", "cancel", "amend", "today", "time", "sleep"}
    assert not any(isinstance(n, ast.Attribute) and n.attr == "now" and isinstance(n.value, (ast.Name, ast.Attribute))
                   and getattr(n.value, "attr", getattr(n.value, "id", "")) in ("datetime", "dt") for n in ast.walk(tree))


def test_a_fresh_interpreter_importing_the_read_loads_no_writer_and_no_engine() -> None:
    probe = ("import sys, velocity.reconcile.reads; "
             f"print(sorted(m for m in sys.modules if m.startswith({DENIED!r})))")
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True,
                         cwd=Path(__file__).resolve().parents[2])
    assert out.stdout.strip() == "[]"
