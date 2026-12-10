"""S13-P10: executions, commissions and Flex: every result counted once, never booked at zero
(``velocity.engine.executions``; ARCHITECTURE §3.2, §4.2, §5.4; DATA_CONTRACTS §4; Finch's S5 design note; Juno's
S12-P05 review P2-4 and round 2, R2-P3-6).

Acceptance:
- a repeated and a corrected execution are booked once; a result without its commission stays PENDING and resolves
  from the commission report, then the next day's Flex;
- the §5.4 rows "Partial fill, then a disconnect", "Execution correction" and "The price gaps through the stop", on
  the fake broker;
- a commission booked at ``resolve()`` is counted once in every figure, and a refused ``pending()`` stops the run or
  trips STALE_INPUT.

On the in-memory fake broker and a fake Flex only: nothing connects to anything, no order is placed, changed or
cancelled (the fake's orders are put in its book by the test), and every account id is an obvious fake.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from test_ledger import DECISION, INTENT, NOW as LEDGER_NOW, approve
from test_risk_engine import (AAA, BIG, LIVE_ACCOUNT, LIVE_LIMITS, Account, Fixed, flat, risk)
from test_risk_engine import DAY as SEP_DAY
from test_s13_p07_live_exposure import Clock, Records, book as exposure_book, intent as exposure_intent, live
from velocity.broker.fake import FakeAccount, FakeOrder, FakeReader
from velocity.broker.flex import FlexUnavailable
from velocity.broker.types import (BrokerDataError, BrokerRef, Execution, OrderType, OutsideApiWindow, Side, exec_base,
                                   exec_id_parts)
from velocity.data.calendar import MarketCalendar
from velocity.engine import costs
from velocity.engine.executions import (ExecutionBook, ExecutionMoney, ExecutionsRefused, fill_record,
                                        session_of)
from velocity.engine.live_exposure import ExposureUnreadable, _counted_fills
from velocity.ledger import AppendLog, LedgerRefused
from velocity.ledger.halt_file import HaltFile
from velocity.reporting import redact
from velocity.risk.halts import HaltBook, ResultState, Trigger
from velocity.risk.sources import Exposure

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
MON, TUE = dt.date(2026, 10, 12), dt.date(2026, 10, 13)
FRI = CAL.previous_session(MON)
CON, SID, CLIENT = 371886040, "NYSE:LHX", 21  # the ledger fixtures' security (test_ledger.DECISION)
NOTHING = Exposure(MON, {}, {}, D("0"), ())  # the money source reads IBKR, never the exposure


class Flex:
    """A fake Flex ``ExecutionHistory``: the rows it was given, by trade date, or an error. It records each ask."""

    def __init__(self, rows: list[Execution] | None = None, error: Exception | None = None) -> None:
        self.rows, self.error, self.asked = rows or [], error, []  # type: ignore[var-annotated]

    def executions(self, start: dt.date, end: dt.date) -> list[Execution]:
        self.asked.append((start, end))
        if self.error is not None:
            raise self.error
        return [r for r in self.rows if start <= session_of(r) <= end]


def at(day: dt.date, minutes: int) -> dt.datetime:
    """``minutes`` after ``day``'s regular open."""
    return CAL.open_utc(day) + dt.timedelta(minutes=minutes)


def working(account: FakeAccount, ref: str, side: Side, qty: int, *, kind: OrderType = OrderType.LIMIT,
            price: str = "250.10", con_id: int = CON, order_id: int = 0) -> int:
    """Put a working order in the fake book (the test's, never a send) and return its permId."""
    account._next_perm += 1
    perm = account._next_perm
    account.orders[perm] = FakeOrder(ref, order_id or perm, CLIENT, perm, con_id, side, kind, qty,
                                     D(price) if kind is OrderType.STOP else None,
                                     D(price) if kind is OrderType.LIMIT else None)
    return perm


def ledger(tmp_path: Path) -> AppendLog:
    """The PAPER ledger with VEL-1 (BUY 10 NYSE:LHX) approved and written (test_ledger's fixtures)."""
    log = AppendLog.open(tmp_path / "ledger.jsonl")
    log.append("decision", DECISION, now=LEDGER_NOW)
    approve(log, "a1")
    log.append("order_intent", {**INTENT, "con_id": CON, "order_id": 9, "client_id": CLIENT}, now=LEDGER_NOW)
    return log


def setup(tmp_path: Path, *, mode: str = "PAPER", log: AppendLog | None = None, flex: Flex | None = None,
          clock: Clock | None = None, cash: str = "10000",
          anchored: dt.datetime | None = None) -> tuple[FakeAccount, ExecutionMoney, Clock]:
    clock = clock or Clock(at(MON, 60))
    account = FakeAccount(cash=D(cash), settled_cash=D(cash))
    halts = HaltBook(mode, HaltFile(tmp_path / f"halts-{mode}.json"), sessions=CAL)
    reader = FakeReader(account, now=clock, session_start=lambda: CAL.open_utc(clock.at.date()))
    book = ExecutionBook(halts, mode, securities={CON: SID}, ledger=log)
    money = ExecutionMoney(book, reader, session_start=lambda: CAL.open_utc(clock.at.date()), history=flex)
    anchor_at = anchored or CAL.open_utc(MON) - dt.timedelta(hours=1)
    money.anchor(D(cash), at=anchor_at, session=CAL.last_closed_session(anchor_at),
                 source="test: the pre-open account read")
    return account, money, clock


def observe(halts: HaltBook, day: dt.date, equity: D) -> list[Trigger]:
    return [h.trigger for h in halts.observe(day, equity, limits=BIG, section_7=False, quiet=False,
                                             at=CAL.close_utc(day))]


# --------------------------------------------------------------------------------------------------- the id


def test_an_execution_id_is_its_base_and_a_correction_suffix() -> None:
    """IBKR corrects an execution by changing only the digits after its final period (research 10 §2.6). An id
    without them is refused for the money (UNVERIFIED format: fail closed), and is its own base elsewhere."""
    assert exec_id_parts("0000e0d5.6576b9d3.01.02") == ("0000e0d5.6576b9d3.01", 2)
    for bad in ("E1", "0000e0d5.6576b9d3.01.", "0000.01.x", "", None):
        with pytest.raises(BrokerDataError, match="suffix"):
            exec_id_parts(bad)
    assert exec_base("E1") == "E1" and exec_base("a.b.01.03") == "a.b.01"


# --------------------------------------------------------------------------------------------------- counted once


def test_a_repeated_execution_is_counted_once_and_recorded_once(tmp_path: Path) -> None:
    log = ledger(tmp_path)
    account, money, _ = setup(tmp_path, log=log)
    account.fill(working(account, "VEL-1", Side.BUY, 10, order_id=9), 10, D("250.00"), at(MON, 1),
                 commission=D("1.00"))
    for _ in range(3):  # three reads of the same day: one execution
        assert money.cash(MON, NOTHING) == D("10000") - D("2500.00") - D("1.00")
    (fill,) = log.records("fill")
    assert fill["exec_id_base"] == exec_base(fill["exec_id"]) and fill["supersedes"] is None
    assert (fill["source"], fill["commission"], fill["side"], fill["quantity"]) == ("API", "1.00", "BUY", 10)
    assert money.book.halts.results() == {}  # its commission came with it: nothing pending


def test_a_corrected_execution_supersedes_and_is_never_booked_twice(tmp_path: Path) -> None:
    """§5.4 "Execution correction (new exec-id suffix)": the newest row counts; the earlier one stays, superseded."""
    log = ledger(tmp_path)
    account, money, _ = setup(tmp_path, log=log)
    first = account.fill(working(account, "VEL-1", Side.BUY, 10, order_id=9), 10, D("250.00"), at(MON, 1),
                         commission=D("1.00"))
    assert money.cash(MON, NOTHING) == D("7499.00")
    second = account.correct(first.exec_id, at(MON, 20), price=D("249.90"), commission=D("1.00"))
    assert exec_base(second.exec_id) == exec_base(first.exec_id) and second.exec_id != first.exec_id
    assert money.cash(MON, NOTHING) == D("10000") - D("2499.00") - D("1.00")  # once, at the corrected price
    rows = list(log.records("fill"))
    assert [r["exec_id"] for r in rows] == [first.exec_id, second.exec_id]
    assert rows[1]["supersedes"] == first.exec_id
    assert [f["exec_id"] for f in _counted_fills(rows)] == [second.exec_id]  # the position math reads one row
    assert account.positions[CON][1] == 10  # IBKR's side moved by the difference only
    assert account.cash == money.cash(MON, NOTHING)  # the fake charges the correction's commission in place


def test_a_row_read_after_its_correction_supersedes_nothing_and_is_not_counted(tmp_path: Path) -> None:
    """Rows may come in any order (whether IBKR's API lists the original beside its correction is UNVERIFIED): the
    original read after the correction is recorded beside it, supersedes nothing, and the highest suffix counts."""
    log = ledger(tmp_path)
    account, money, _ = setup(tmp_path, log=log)
    first = account.fill(working(account, "VEL-1", Side.BUY, 10, order_id=9), 10, D("250.00"), at(MON, 1),
                         commission=D("1.00"))
    second = account.correct(first.exec_id, at(MON, 20), price=D("249.90"), commission=D("1.00"))
    account.executions.remove(first)
    assert money.cash(MON, NOTHING) == D("7500.00")
    account.executions.insert(0, first)
    assert money.cash(MON, NOTHING) == D("7500.00")
    rows = list(log.records("fill"))
    assert [(r["exec_id"], r["supersedes"]) for r in rows] == [(second.exec_id, None), (first.exec_id, None)]
    assert [f["exec_id"] for f in _counted_fills(rows)] == [second.exec_id]


def test_a_correction_whose_commission_comes_later_keeps_the_last_known_one_booked(tmp_path: Path) -> None:
    """INFERRED: a correction changes the price or the quantity; until its own report comes, the execution's last
    known commission stays booked (never zero), and then the new one replaces it."""
    account, money, _ = setup(tmp_path)
    first = account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1), commission=D("1.00"))
    money.cash(MON, NOTHING)
    second = account.correct(first.exec_id, at(MON, 20), quantity=9)
    assert money.cash(MON, NOTHING) == D("10000") - D("2250.00") - D("1.00")
    account.report_commission(second.exec_id, D("1.10"), at(MON, 21))
    assert money.cash(MON, NOTHING) == D("10000") - D("2250.00") - D("1.10")
    assert money.book.halts.results() == {}


def test_rows_of_one_base_that_are_not_one_order_are_refused(tmp_path: Path) -> None:
    """Juno's S13-P10 review, P3-7: rows that share a base are merged only when they can be one execution. Another
    security, side or permanent order id is refused (the suffix format is UNVERIFIED: two executions sharing a base
    would otherwise drop one, and a dropped buy overstates the cash); the book is left as it was. A row with no
    permanent order id (a Flex row without ``ibOrderID``) cannot be compared on it and is taken as the correction."""
    account, money, _ = setup(tmp_path)
    e = account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1), commission=D("1.00"))
    assert money.cash(MON, NOTHING) == D("7499.00")
    base = exec_base(e.exec_id)
    other = Execution(**{**e.__dict__, "exec_id": f"{base}.02", "known_at": at(MON, 20)})
    perm = e.broker_ref.perm_id or 0
    for changed in ({"side": "SLD"}, {"con_id": CON + 1},
                    {"broker_ref": BrokerRef(e.order_ref, e.broker_ref.order_id, CLIENT, perm + 1)}):
        with pytest.raises(BrokerDataError, match="share a base"):
            money.book.ingest([Execution(**{**other.__dict__, **changed})])
        assert money.book.rows(base) == (e,)
    assert money.book.cash(MON, money.anchored) == D("7499.00")  # type: ignore[arg-type]
    flex_like = Execution(**{**other.__dict__, "price": D("249.90"), "broker_ref": BrokerRef("", 0, 0, None),
                             "source": "FLEX"})
    money.book.ingest([flex_like])
    assert money.book.cash(MON, money.anchored) == D("10000") - D("2499.00") - D("1.00")  # type: ignore[arg-type]


def test_only_the_newest_rows_commission_resolves_a_corrected_execution(tmp_path: Path) -> None:
    """Juno's S13-P10 review, P3-3 (M2): the original is pending, a correction comes with no commission, then the
    original's own report: the result stays pending (that report is of a superseded row), and only the correction's
    report resolves it. The superseded row's report is still kept as a ``commission`` record, which follows no
    resolution (P3-5)."""
    log = ledger(tmp_path)
    account, money, _ = setup(tmp_path, log=log)
    first = account.fill(working(account, "VEL-1", Side.BUY, 10, order_id=9), 10, D("250.00"), at(MON, 1))
    assert money.cash(MON, NOTHING) == D("7500.00")
    second = account.correct(first.exec_id, at(MON, 20), price=D("249.00"))
    assert money.cash(MON, NOTHING) == D("7510.00")
    account.report_commission(first.exec_id, D("1.00"), at(MON, 21))
    base = exec_base(first.exec_id)
    halts = money.book.halts
    assert money.cash(MON, NOTHING) == D("7510.00") and halts.results() == {base: None}
    assert halts.result(base, at(MON, 21)) is ResultState.PENDING
    assert [(c["exec_id"], c["commission"]) for c in log.records("commission")] == [(first.exec_id, "1.00")]
    account.report_commission(second.exec_id, D("1.20"), at(MON, 22))
    assert money.cash(MON, NOTHING) == D("7508.80") == account.cash
    assert halts.results() == {base: D("-1.20")}
    (release,) = halts.releases()
    assert release.by == "commissionReport" and second.exec_id in release.words


def test_a_correction_that_raises_the_worst_case_makes_the_money_unknown_until_it_resolves(tmp_path: Path) -> None:
    """Juno's S13-P10 review, P3-4: 1 share at 10.00 is pending at its worst case, $1.00; a correction to 500 shares
    plans $2.50. The registered estimate is never registered again, so the halt book would count the smaller one:
    the money is unknown instead (a daily halt through risk), until the correction's own commission resolves it."""
    account, money, _ = setup(tmp_path)
    first = account.fill(working(account, "VEL-1", Side.BUY, 500, price="10.00"), 1, D("10.00"), at(MON, 1))
    assert money.cash(MON, NOTHING) == D("9990.00")
    (pending,) = money.book.halts.pending_results()
    assert pending.estimate == D("-1.00")
    second = account.correct(first.exec_id, at(MON, 20), quantity=500)
    with pytest.raises(ExecutionsRefused, match=r"worst case.*-2\.50.*-1\.00"):
        money.cash(MON, NOTHING)
    assert [r.exec_id for r in money.book.rows(exec_base(first.exec_id))] == [first.exec_id, second.exec_id]
    account.report_commission(second.exec_id, D("2.50"), at(MON, 21))
    assert money.cash(MON, NOTHING) == D("10000") - D("5000.00") - D("2.50") == account.cash
    assert money.book.halts.results() == {exec_base(first.exec_id): D("-2.50")}


# --------------------------------------------------------------------------------------------------- never at zero


def test_a_result_without_its_commission_stays_pending_and_resolves_from_the_commission_report(
        tmp_path: Path) -> None:
    log = ledger(tmp_path)
    account, money, clock = setup(tmp_path, log=log)
    e = account.fill(working(account, "VEL-1", Side.BUY, 10, order_id=9), 10, D("250.00"), at(MON, 1))
    assert money.cash(MON, NOTHING) == D("7500.00")  # the commission is not booked at zero: it is pending
    base = exec_base(e.exec_id)
    halts = money.book.halts
    assert halts.result(base, e.executed_at) is ResultState.PENDING
    assert halts.result(base, clock.at) is ResultState.UNRESOLVED  # 30 minutes on: one urgent alert (risk's)
    (pending,) = halts.pending_results()
    planned = costs.commission(10, D("250.00"), costs.minimum_always(costs.Schedule()))
    assert (pending.estimate, pending.counted, pending.session, pending.security_id) == (-planned, D("0"), MON, SID)
    assert pending.set_at == e.executed_at  # IBKR's time, never a restart's clock (R5-P3-1)
    assert any(h.trigger is Trigger.UNKNOWN_RESULT for h in halts.state(FRI).halts)  # entries fenced
    (fill,) = log.records("fill")
    assert fill["commission"] is None
    account.report_commission(e.exec_id, D("1.00"), at(MON, 2))
    assert money.cash(MON, NOTHING) == D("7499.00")
    assert halts.result(base, clock.at) is ResultState.KNOWN
    assert halts.results() == {base: D("-1.00")}
    (release,) = halts.releases()
    assert release.by == "commissionReport" and e.exec_id in release.words
    (later,) = log.records("commission")
    assert (later["exec_id"], later["commission"], later["source"]) == (e.exec_id, "1.00", "API")
    assert money.cash(MON, NOTHING) == D("7499.00") and len(list(log.records("commission"))) == 1  # once


def test_a_pending_result_is_dated_at_the_execution_never_at_the_read(tmp_path: Path) -> None:
    """Juno's S13-P10 review, P3-3 (M11): ``IbkrReader`` stamps each row's ``known_at`` at the read, which can be long
    after the execution (a restart, a late read). The pending result and its halt carry IBKR's execution time
    (R5-P3-1), never the read's. The fake keeps the fill's own time, so the row is read late here."""
    account, money, clock = setup(tmp_path)
    e = account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1))
    account.executions[-1] = Execution(**{**e.__dict__, "known_at": clock.at})  # as IbkrReader stamps it
    money.cash(MON, NOTHING)
    (pending,) = money.book.halts.pending_results()
    assert pending.set_at == e.executed_at != clock.at
    (halt,) = [h for h in money.book.halts.halts() if h.trigger is Trigger.UNKNOWN_RESULT]
    assert halt.set_at == e.executed_at


def test_then_the_next_days_flex_resolves_it(tmp_path: Path) -> None:
    """No report came on Monday; Tuesday's API window cannot see Monday (``OutsideApiWindow``, never "none"), so the
    next day's Flex statement resolves it (``flex``). Before that, a Flex failure leaves it pending."""
    flex = Flex(error=FlexUnavailable("the Flex request failed (ConnectionResetError)"))
    account, money, clock = setup(tmp_path, flex=flex)
    e = account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1))
    money.cash(MON, NOTHING)
    assert flex.asked == []  # today's results wait for today's report
    clock.at = at(TUE, 30)
    with pytest.raises(OutsideApiWindow):
        money.reader.executions(at(MON, 0))
    assert money.cash(TUE, NOTHING) == D("7500.00")
    base = exec_base(e.exec_id)
    assert flex.asked == [(MON, MON)] and "FlexUnavailable" in (money.flex_problem or "")
    assert money.book.halts.result(base, clock.at) is ResultState.UNRESOLVED  # past its deadline: alerted
    flex.error, flex.rows = None, [Execution(e.exec_id, "VEL-1", e.broker_ref, CON, "BOT", 10, D("250"), "USD",
                                             e.executed_at, clock.at, "FLEX", D("1.00"), "USD")]
    assert money.cash(TUE, NOTHING) == D("7499.00") and money.flex_problem is None
    (release,) = money.book.halts.releases()
    assert release.by == "flex"


def test_a_restarted_process_still_asks_flex_and_anchors_only_once_it_is_resolved(tmp_path: Path) -> None:
    """Code review (S13-P10): a restart holds only today's executions, so the pending days and the anchor's check come
    from the halt book itself. Monday's result stays pending; Tuesday's new process cannot anchor on IBKR's cash until
    Flex resolves it, and then asks Flex for Monday although it never read Monday's execution."""
    flex = Flex()
    account, money, clock = setup(tmp_path, flex=flex)
    e = account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1))
    money.cash(MON, NOTHING)
    clock.at = at(TUE, -60)
    halts = HaltBook("PAPER", HaltFile(tmp_path / "halts-PAPER.json"), sessions=CAL)  # the new process's
    again = ExecutionMoney(ExecutionBook(halts, "PAPER", securities={CON: SID}), money.reader,
                           session_start=money.session_start, history=flex)
    with pytest.raises(ExecutionsRefused, match="no booked commission"):
        again.anchor(account.cash, at=clock.at, session=MON, source="test: the pre-open account read")
    assert flex.asked == [(MON, MON)]  # asked, though this process never read Monday's execution
    flex.rows = [Execution(e.exec_id, "VEL-1", e.broker_ref, CON, "BOT", 10, D("250"), "USD", e.executed_at,
                           clock.at, "FLEX", D("1.00"), "USD")]
    account.report_commission(e.exec_id, D("1.00"), clock.at)  # IBKR's cash has paid it
    again.anchor(account.cash, at=clock.at, session=MON, source="test: the pre-open account read")
    assert halts.results() == {exec_base(e.exec_id): D("-1.00")}
    assert again.cash(MON, NOTHING) == D("7499.00") == account.cash


def test_a_price_that_differs_between_the_api_and_flex_is_listed_never_a_block(tmp_path: Path) -> None:
    """The two sources' price precision is UNVERIFIED (S17): a repeat at another price keeps the first and lists the
    difference, so it never fails every count; another quantity is a different fact and is refused."""
    flex = Flex()
    account, money, clock = setup(tmp_path, flex=flex)
    e = account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.1234"), at(MON, 1))
    money.cash(MON, NOTHING)
    clock.at = at(TUE, 30)
    flex.rows = [Execution(e.exec_id, "VEL-1", e.broker_ref, CON, "BOT", 10, D("250.12"), "USD", e.executed_at,
                           clock.at, "FLEX", D("1.00"), "USD")]
    assert money.cash(TUE, NOTHING) == D("10000") - D("2501.234") - D("1.00")  # the first price, its commission
    assert any("price 250.1234 first, then 250.12" in d for d in money.book.disagreements)
    with pytest.raises(BrokerDataError, match="other facts"):
        money.book.ingest([Execution(**{**e.__dict__, "quantity": 9})])


def test_a_flex_row_without_its_order_reference_keeps_the_fills_identity(tmp_path: Path) -> None:
    """Juno's S13-P10 review, P3-2: Flex has no order or client id, may lack the Order Reference column, and its time
    zone is UNVERIFIED. When it brings the commission of a recorded fill, the row keeps the API's identity and time and
    takes only the commission, its currency, ``known_at`` and ``source``: the fill is still Velocity's, so the
    ``commission`` record is written."""
    log = ledger(tmp_path)
    flex = Flex()
    account, money, clock = setup(tmp_path, log=log, flex=flex)
    e = account.fill(working(account, "VEL-1", Side.BUY, 10, order_id=9), 10, D("250.00"), at(MON, 1))
    assert money.cash(MON, NOTHING) == D("7500.00")
    clock.at = at(TUE, 30)
    flex.rows = [Execution(e.exec_id, "", BrokerRef("", 0, 0, e.broker_ref.perm_id), CON, "BOT", 10, D("250.00"),
                           "USD", e.executed_at + dt.timedelta(hours=1), clock.at, "FLEX", D("1.00"), "USD")]
    assert money.cash(TUE, NOTHING) == D("7499.00")
    (row,) = money.book.rows(exec_base(e.exec_id))
    assert (row.order_ref, row.broker_ref, row.executed_at) == (e.order_ref, e.broker_ref, e.executed_at)
    assert (row.commission, row.commission_currency, row.known_at, row.source) == (D("1.00"), "USD", clock.at, "FLEX")
    (release,) = money.book.halts.releases()
    assert release.by == "flex"
    (fill,) = log.records("fill")
    (later,) = log.records("commission")
    assert (later["exec_id"], later["intent_id"], later["commission"], later["source"]) == (
        e.exec_id, fill["intent_id"], "1.00", "FLEX")


def test_after_a_restart_a_flex_row_without_its_order_reference_still_writes_the_commission_record(
        tmp_path: Path) -> None:
    """Juno's S13-P10 round 2, R2-P3-1: Monday's process recorded the fill with no commission, then stopped. Tuesday's
    new process holds only Flex's row (the API window cannot see Monday), and that row has no order reference and no
    order or client id. The recorded fill names its intent, so the ``commission`` record is still written, once."""
    log = ledger(tmp_path)
    flex = Flex()
    account, money, clock = setup(tmp_path, log=log, flex=flex)
    e = account.fill(working(account, "VEL-1", Side.BUY, 10, order_id=9), 10, D("250.00"), at(MON, 1))
    assert money.cash(MON, NOTHING) == D("7500.00")
    (fill,) = log.records("fill")
    assert fill["commission"] is None
    log.close()
    clock.at = at(TUE, -60)
    flex.rows = [Execution(e.exec_id, "", BrokerRef("", 0, 0, e.broker_ref.perm_id), CON, "BOT", 10, D("250.00"),
                           "USD", e.executed_at + dt.timedelta(hours=1), clock.at, "FLEX", D("1.00"), "USD")]
    account.report_commission(e.exec_id, D("1.00"), clock.at)  # IBKR's cash has paid it
    with AppendLog.open(tmp_path / "ledger.jsonl") as again_log:  # the new process's
        halts = HaltBook("PAPER", HaltFile(tmp_path / "halts-PAPER.json"), sessions=CAL)
        again = ExecutionMoney(ExecutionBook(halts, "PAPER", securities={CON: SID}, ledger=again_log), money.reader,
                               session_start=money.session_start, history=flex)
        again.anchor_read(MON)
        assert halts.results() == {exec_base(e.exec_id): D("-1.00")}
        (later,) = again_log.records("commission")
        assert (later["exec_id"], later["intent_id"], later["commission"], later["source"]) == (
            e.exec_id, fill["intent_id"], "1.00", "FLEX")
        assert [f["exec_id"] for f in again_log.records("fill")] == [e.exec_id]  # no second fill
        assert again.cash(MON, NOTHING) == D("7499.00") == account.cash
        again.refresh()  # a later read writes nothing more
        assert len(list(again_log.records("commission"))) == 1


def test_a_flex_failure_never_shows_the_flex_token(tmp_path: Path) -> None:
    """ADR-002 rule 7: the Flex token comes only from the Keychain (``velocity.broker.flex``; tested there, with the
    missing token blocking entries in ``test_config``), and a Flex failure the money source keeps for the operator
    never carries it, even when the error text does."""
    token = "fake-flex-token-0123456789abcdef"
    redact.register_secret(token)
    try:
        flex = Flex(error=FlexUnavailable(f"Flex error 1012: Token {token} has expired."))
        account, money, clock = setup(tmp_path, flex=flex)
        account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1))
        money.cash(MON, NOTHING)
        clock.at = at(TUE, 30)
        money.cash(TUE, NOTHING)
        assert money.flex_problem is not None and token not in money.flex_problem and "1012" in money.flex_problem
        assert token not in repr(money)
    finally:
        redact.clear_secrets()


def test_a_commission_known_only_in_another_currency_is_never_booked(tmp_path: Path) -> None:
    """UNVERIFIED on a CAD-base account (S13-P12, S17): a CAD commission is not converted, so the result stays
    pending at its worst case rather than booked as zero."""
    account, money, clock = setup(tmp_path)
    e = account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1), commission=D("1.37"))
    account.executions[-1] = Execution(**{**e.__dict__, "commission_currency": "CAD"})
    assert money.cash(MON, NOTHING) == D("7500.00")
    assert money.book.halts.result(exec_base(e.exec_id), e.executed_at) is ResultState.PENDING


def test_an_execution_in_another_currency_makes_the_cash_unknown(tmp_path: Path) -> None:
    account, money, _ = setup(tmp_path)
    e = account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1), commission=D("1"))
    account.executions[-1] = Execution(**{**e.__dict__, "currency": "CAD"})
    with pytest.raises(ExecutionsRefused, match="never converted"):
        money.cash(MON, NOTHING)


def test_the_anchor_waits_for_every_commission_before_it(tmp_path: Path) -> None:
    """An anchor is the account's cash with every earlier execution and commission in it: refused while one is
    still pending (IBKR's cash may or may not hold it), and it only moves forward. No anchor: unknown. An anchor after
    the reader's now is refused (Juno's S13-P10 review, P3-1): the executions between would be skipped."""
    account, money, clock = setup(tmp_path)
    e = account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1))
    money.cash(MON, NOTHING)
    after_close = CAL.close_utc(MON) + dt.timedelta(hours=1)
    with pytest.raises(ValueError, match="after the reader's now"):
        money.anchor(D("7499.00"), at=after_close, session=MON, source="test")
    clock.at = after_close
    with pytest.raises(ExecutionsRefused, match="no booked commission"):
        money.anchor(D("7499.00"), at=after_close, session=MON, source="test")
    account.report_commission(e.exec_id, D("1.00"), at(MON, 2))
    money.refresh()
    with pytest.raises(ValueError, match="only moves forward"):
        money.anchor(D("7499.00"), at=at(MON, -120), session=FRI, source="test")
    money.anchor(D("7499.00"), at=after_close, session=MON, source="test")
    assert money.cash(MON, NOTHING) == D("7499.00")  # the execution is inside the anchor now
    with pytest.raises(ExecutionsRefused, match="after"):
        money.book.cash(FRI, money.anchored)  # type: ignore[arg-type]
    fresh = ExecutionMoney(money.book, money.reader, session_start=money.session_start)
    assert fresh.cash(MON, NOTHING) is None


def test_the_wirings_anchor_is_a_fresh_account_read_at_its_own_time(tmp_path: Path) -> None:
    """Juno's S13-P10 review, P3-1: the anchor is taken from a fresh pre-open account read, its ``at`` that read's own
    time (never a time the caller picks), as close to the open as the wiring can. An account read in another currency
    is never converted."""
    account, money, clock = setup(tmp_path)
    account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1), commission=D("1.00"))
    assert money.cash(MON, NOTHING) == D("7499.00")
    clock.at = at(TUE, -5)
    made = money.anchor_read(MON)
    assert (made.cash, made.at, made.session) == (account.cash, clock.at, MON) and made is money.anchored
    assert "account read" in made.source and account.account_id not in made.source
    assert money.cash(TUE, NOTHING) == D("7499.00")  # Monday's execution is inside the anchor now: once
    account.currency = "CAD"
    clock.at = at(TUE, -1)
    with pytest.raises(ExecutionsRefused, match="not USD"):
        money.anchor_read(MON)
    assert money.anchored is made


def test_the_wirings_anchor_is_refused_once_todays_session_has_opened(tmp_path: Path) -> None:
    """Juno's S13-P10 round 2, R2-P3-3: ``anchor_read`` is pre-open only. IBKR's account values may lag a fill
    (UNVERIFIED until S17-P07); an anchor read just after one would hold neither the fill nor count it, as ``cash``
    skips rows before the anchor. Here the read still shows the cash before Monday's buy: at the open, a minute after
    the buy and after the close, it is refused, and the money stays right. Tuesday's pre-open read anchors."""
    account, money, clock = setup(tmp_path)
    account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1), commission=D("1.00"))
    paid, account.cash = account.cash, D("10000")  # IBKR's account values lag the fill (simulated)
    first = money.anchored
    for minutes in (0, 2, 7 * 60):  # at the open, a minute after the buy, after the close (16:30 New York)
        clock.at = at(MON, minutes)
        with pytest.raises(ExecutionsRefused, match="not before the open"):
            money.anchor_read(FRI)
        assert money.anchored is first
    assert money.cash(MON, NOTHING) == D("7499.00") == paid  # never the lagging 10000
    account.cash = paid
    clock.at = at(TUE, -1)
    made = money.anchor_read(MON)
    assert (made.cash, made.at) == (D("7499.00"), clock.at) and money.cash(TUE, NOTHING) == D("7499.00")


# --------------------------------------------------------------------------------------------------- P2-4, R2-P3-6


def test_a_commission_booked_at_resolve_is_counted_once_in_every_figure(tmp_path: Path) -> None:
    """Juno's S12-P05 review P2-4: the money books a commission exactly when ``resolve()`` records it. A close
    observed while it is pending counts its worst case (the money booked 0 of it); once resolved, that figure counts
    the real result in its place (never on top), and the next close's figure has it in the cash: the day between
    reads 0, so it is counted once in each figure."""
    account, money, clock = setup(tmp_path)
    halts = money.book.halts
    halts.opening(FRI, D("10000"), limits=BIG, section_7=False, source="test", at=CAL.close_utc(FRI))
    e = account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1))
    cash = money.cash(MON, NOTHING)
    assert cash == D("7500.00")
    observe(halts, MON, cash + 10 * D("250"))
    assert halts.figure(MON) == D("9999.00")  # the worst case, $1.00, in place of the 0 booked
    clock.at = CAL.close_utc(MON) + dt.timedelta(minutes=5)
    account.report_commission(e.exec_id, D("0.35"), clock.at)  # cheaper than the plan: replaced, not added
    cash = money.cash(MON, NOTHING)
    assert cash == D("7499.65") and halts.figure(MON) == D("9999.65")
    observe(halts, TUE, money.cash(TUE, NOTHING) + 10 * D("250"))
    assert halts.figure(TUE) == halts.figure(MON) == D("9999.65")  # the day between: 0, never the commission again


def test_a_commission_is_never_booked_before_its_resolve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The same fact from the other side: when the halt book refuses the resolution, the result stays pending (its
    fence binds) and the money books nothing of the commission, though the report is in hand."""
    account, money, clock = setup(tmp_path)
    halts = money.book.halts
    e = account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1))
    money.cash(MON, NOTHING)
    account.report_commission(e.exec_id, D("1.00"), at(MON, 2))

    def refuse(*args: Any, **kw: Any) -> Any:
        raise ValueError("the halt store refused the write")

    monkeypatch.setattr(halts, "resolve", refuse)
    with pytest.raises(ExecutionsRefused, match="refused the resolution"):
        money.cash(MON, NOTHING)
    assert money.book.cash(MON, money.anchored) == D("7500.00")  # type: ignore[arg-type]
    assert halts.result(exec_base(e.exec_id), e.executed_at) is ResultState.PENDING
    monkeypatch.undo()
    assert money.cash(MON, NOTHING) == D("7499.00")


def test_a_refused_pending_trips_stale_input_and_stops_the_run(tmp_path: Path,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """Juno's S12-P05 round 2, R2-P3-6: the halt book refuses the registration (here the same key with other facts,
    which another writer recorded after this book's read). No UNKNOWN_RESULT fence was set, so the book trips
    STALE_INPUT and raises; it never logs it and goes on."""
    account, money, clock = setup(tmp_path)
    halts = money.book.halts
    e = account.fill(working(account, "VEL-1", Side.BUY, 10), 10, D("250.00"), at(MON, 1))
    base = exec_base(e.exec_id)
    other = HaltBook("PAPER", HaltFile(tmp_path / "halts-PAPER.json"), sessions=CAL)
    other.pending(base, security_id="NYSE:OTHER", session=MON, worst=D("-5"), counted=D("0"), why="another writer",
                  at=e.executed_at)
    monkeypatch.setattr(halts, "results", lambda: {})  # this book's read came before the other writer's record
    with pytest.raises(ExecutionsRefused, match="R2-P3-6"):
        money.cash(MON, NOTHING)
    state = halts.state(FRI)
    assert [h.trigger for h in state.halts if h.trigger is Trigger.STALE_INPUT] == [Trigger.STALE_INPUT]
    assert base in next(h.text for h in state.halts if h.trigger is Trigger.STALE_INPUT)


def test_a_refused_pending_through_risk_is_a_daily_halt_and_stale_input(tmp_path: Path,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    """Through risk: the money source raises, so the close's figure is unknown (a daily halt), and STALE_INPUT stays
    after that session, until the operator's recorded check."""
    halts, money, account = gap_money(tmp_path, stop_fill="19.00", commission=None)

    def refuse(*args: Any, **kw: Any) -> Any:
        raise ValueError("a pending result is the unbooked commission and fees: counted above 0")

    monkeypatch.setattr(halts, "pending", refuse)
    r = gap_risk(tmp_path, halts, money)
    names = {h.trigger for h in r.observe_close(SEP_DAY).halts}
    assert {Trigger.DAILY_LOSS, Trigger.STALE_INPUT} <= names
    assert any(h.trigger is Trigger.STALE_INPUT for h in halts.state(CAL.next_session(SEP_DAY)).halts)


# --------------------------------------------------------------------------------------------------- §5.4 rows


def test_partial_fill_then_a_disconnect(tmp_path: Path) -> None:
    """§5.4 "Partial fill, then a disconnect": 4 of 10 fill on Monday, no commission report yet, and the Gateway goes
    down. Reads fail (never answered from a copy), so the halts' money is unknown. On Tuesday, after the login and a
    fresh read, the order shows 4 filled and 6 working and the position 4 (what the executor amends the stop to);
    Monday's executions are outside the API's window, so the result resolves from Tuesday's Flex. The fill is recorded
    once, from Monday's executions."""
    log = ledger(tmp_path)
    flex = Flex()
    account, money, clock = setup(tmp_path, log=log, flex=flex)
    perm = working(account, "VEL-1", Side.BUY, 10, order_id=9)
    e = account.fill(perm, 4, D("250.00"), at(MON, 1))
    assert money.cash(MON, NOTHING) == D("9000.00")
    account.log_out(at(MON, 2))
    with pytest.raises(ConnectionError):
        money.cash(MON, NOTHING)
    clock.at = at(TUE, -60)
    account.log_in(clock.at)
    account.link.fresh_read(money.reader.open_orders, clock.at)
    (open_order,) = money.reader.open_orders()
    assert (open_order.filled, open_order.remaining) == (4, 6)
    assert [(p.con_id, p.quantity) for p in money.reader.positions()] == [(CON, 4)]
    flex.rows = [Execution(e.exec_id, "VEL-1", e.broker_ref, CON, "BOT", 4, D("250.00"), "USD", e.executed_at,
                           clock.at, "FLEX", D("1.00"), "USD")]
    assert money.cash(TUE, NOTHING) == D("8999.00")
    assert [(r["exec_id"], r["quantity"], r["source"]) for r in log.records("fill")] == [(e.exec_id, 4, "API")]
    (later,) = log.records("commission")
    assert later["source"] == "FLEX"


def gap_money(tmp_path: Path, *, stop_fill: str, commission: str | None = "1.00") -> tuple[HaltBook, ExecutionMoney,
                                                                                          FakeAccount]:
    """LIVE, D18's $15 a day: 10 AAA bought at 22.00 the session before (inside the anchor), stop at 19.00; the
    stop fills at ``stop_fill`` at the open."""
    prev = CAL.previous_session(SEP_DAY)
    clock = Clock(at(SEP_DAY, 5))
    account = FakeAccount(cash=D("300"), settled_cash=D("300"))
    halts = HaltBook("LIVE", HaltFile(tmp_path / "halts-gap.json"), sessions=CAL)
    reader = FakeReader(account, now=clock, session_start=lambda: CAL.open_utc(SEP_DAY))
    money = ExecutionMoney(ExecutionBook(halts, "LIVE", securities={2: AAA}), reader,
                           session_start=lambda: CAL.open_utc(SEP_DAY))
    account.fill(working(account, "VEL-1", Side.BUY, 10, price="22.00", con_id=2), 10, D("22.00"), at(prev, 1),
                 commission=D("1.00"))
    money.anchor(account.cash, at=CAL.open_utc(SEP_DAY) - dt.timedelta(hours=1), session=prev,
                 source="test: the pre-open account read")
    halts.opening(prev, account.cash + 10 * D("20"), limits=LIVE_LIMITS, section_7=False, source="test",
                  at=CAL.close_utc(prev))  # AAA closed at 20 (test_risk_engine's bars)
    stop = working(account, "VEL-2", Side.SELL, 10, kind=OrderType.STOP, price="19.00", con_id=2)
    account.fill(stop, 10, D(stop_fill), at(SEP_DAY, 0), commission=None if commission is None else D(commission))
    return halts, money, account


def gap_risk(tmp_path: Path, halts: HaltBook, money: ExecutionMoney) -> Any:
    return risk(tmp_path, mode="LIVE", limits=LIVE_LIMITS, account=Account(LIVE_ACCOUNT), allow_list=(LIVE_ACCOUNT,),
                exposure=Fixed(flat("300")), halts=halts, money=money)


@pytest.mark.parametrize("stop_fill, halted", [("18.50", True), ("19.00", False)])
def test_the_price_gaps_through_the_stop(tmp_path: Path, stop_fill: str, halted: bool) -> None:
    """§5.4 "The price gaps through the stop": the fill is recorded at the real price, and the loss counts against
    the halts. 10 AAA from 22.00, closed at 20 (279 with 79 cash); the open gaps through the 19.00 stop to 18.50:
    79 + 185 - 1 = 263, a $16 day, over D18's $15. At the stop's own price it would have been $11."""
    halts, money, _ = gap_money(tmp_path, stop_fill=stop_fill)
    r = gap_risk(tmp_path, halts, money)
    tripped = {h.trigger for h in r.observe_close(SEP_DAY).halts}
    assert halts.figure(SEP_DAY) == D("79") + 10 * D(stop_fill) - D("1.00")
    assert (Trigger.DAILY_LOSS in tripped) is halted
    assert r.money is money and r.money.source.startswith("IBKR executions")


def test_the_gap_while_its_commission_is_pending_counts_the_worst_case(tmp_path: Path) -> None:
    halts, money, account = gap_money(tmp_path, stop_fill="18.50", commission=None)
    r = gap_risk(tmp_path, halts, money)
    tripped = {h.trigger for h in r.observe_close(SEP_DAY).halts}
    worst = costs.commission(10, D("18.50"), costs.minimum_always(costs.Schedule())) + costs.regulatory(
        costs.Side.SELL, 10, D("18.50"), SEP_DAY)
    assert halts.figure(SEP_DAY) == D("79") + D("185.00") - worst
    assert {Trigger.DAILY_LOSS, Trigger.UNKNOWN_RESULT} <= tripped | {h.trigger for h in halts.halts()}


# --------------------------------------------------------------------------------------------------- the ledger


def test_the_ledger_keeps_one_chain_per_execution_and_one_later_commission(tmp_path: Path) -> None:
    log = ledger(tmp_path)
    e = Execution("0000abcd.00000001.01.01", "VEL-1", _ref(), CON, "BOT", 10, D("250"), "USD", at(MON, 1),
                  at(MON, 1), "API")
    first = fill_record(e, {"intent_id": "VEL-1"}, mode="PAPER", security_id=SID, supersedes=None)
    log.append("fill", first)
    corrected = Execution(**{**e.__dict__, "exec_id": "0000abcd.00000001.01.02"})
    with pytest.raises(LedgerRefused, match="no recorded row"):
        log.append("fill", {**fill_record(corrected, {"intent_id": "VEL-1"}, mode="PAPER", security_id=SID,
                                          supersedes="0000abcd.00000009.01.01")})
    with pytest.raises(LedgerRefused, match="not its exec_id_base"):
        log.append("fill", {**fill_record(corrected, {"intent_id": "VEL-1"}, mode="PAPER", security_id=SID,
                                          supersedes=None), "exec_id_base": "0000abcd.00000002.01"})
    log.append("fill", fill_record(corrected, {"intent_id": "VEL-1"}, mode="PAPER", security_id=SID,
                                   supersedes=e.exec_id))
    third = Execution(**{**e.__dict__, "exec_id": "0000abcd.00000001.01.03"})
    with pytest.raises(LedgerRefused, match="not the newest"):
        log.append("fill", fill_record(third, {"intent_id": "VEL-1"}, mode="PAPER", security_id=SID,
                                       supersedes=e.exec_id))
    later = {"schema": "velocity.commission.v1", "intent_id": "VEL-1", "exec_id": e.exec_id, "exec_id_base":
             exec_base(e.exec_id), "commission": D("1.00"), "commission_currency": "USD", "source": "API",
             "known_at": at(MON, 2), "mode": "PAPER"}
    log.append("commission", later)
    with pytest.raises(LedgerRefused, match="already recorded"):
        log.append("commission", later)
    with pytest.raises(LedgerRefused, match="no recorded fill"):
        log.append("commission", {**later, "exec_id": "0000abcd.00000005.01.01"})
    late = Execution(**{**e.__dict__, "exec_id": "0000abcd.00000001.01.00"})  # older than the rows recorded
    log.append("fill", fill_record(late, {"intent_id": "VEL-1"}, mode="PAPER", security_id=SID, supersedes=None))
    assert [f["exec_id"] for f in _counted_fills(log.records("fill"))] == [corrected.exec_id]
    log.close()
    with AppendLog.open(tmp_path / "ledger.jsonl") as again:  # the chain reads back whole
        with pytest.raises(LedgerRefused, match="already recorded"):
            again.append("commission", later)


def _ref() -> BrokerRef:
    return BrokerRef("VEL-1", 9, CLIENT, 5001)


def test_a_foreign_execution_counts_in_the_money_and_is_never_written_as_a_fill(tmp_path: Path) -> None:
    """The account is dedicated to Velocity (S04-P09): a hand-placed trade still moves its money, and reconciliation
    (S14) classes it; the ledger takes only Velocity's own executions."""
    log = ledger(tmp_path)
    account, money, _ = setup(tmp_path, log=log)
    account.fill(working(account, "", Side.BUY, 2, price="250.00"), 2, D("250.00"), at(MON, 1), commission=D("1"))
    assert money.cash(MON, NOTHING) == D("10000") - D("501")
    assert list(log.records("fill")) == []


# --------------------------------------------------------------------------------------------------- live exposure


def test_risks_exposure_still_refuses_an_unreadable_superseded_row() -> None:
    """Code review (S13-P10): every row is checked before the newest is chosen, so a superseded row with an unknown
    side still fails the read (fail closed), as before S13-P10."""
    account = exposure_book()
    good = Execution("0000ab.0001.01.02", "VEL-9", _ref(), 2, "SLD", 10, D("21"), "USD", at(TUE, 5), at(TUE, 5), "API")
    account.executions += [Execution(**{**good.__dict__, "exec_id": "0000ab.0001.01.01", "side": "???"}), good]
    with pytest.raises(ExposureUnreadable, match="neither a buy nor a sale"):
        live(account, Records()).exposure()


def test_risks_exposure_counts_a_corrected_sale_and_a_corrected_fill_once() -> None:
    """S13-P07's exposure read: today's corrected sale counts once, at its newest row; the ledger's superseded fill
    is not added to the intent's filled shares."""
    account = exposure_book()
    rows = [Execution("0000ab.0001.01.01", "VEL-9", _ref(), 2, "SLD", 10, D("21"), "USD", at(TUE, 5), at(TUE, 5),
                      "API", D("1.00"), "USD")]
    rows.append(Execution(**{**rows[0].__dict__, "exec_id": "0000ab.0001.01.02", "price": D("20.50")}))
    account.executions += rows
    ledger_ = Records(
        order_intent=[exposure_intent("VEL-9", purpose="EXIT", type_="MOO", qty=10, order_id=109),
                      exposure_intent("VEL-4", side="BUY", purpose="ENTRY", type_="LMT", qty=8, order_id=102)],
        order_event=[{"intent_id": "VEL-9", "state": "FILLED"}, {"intent_id": "VEL-4", "state": "UNKNOWN"}],
        fill=[{"intent_id": "VEL-4", "exec_id": "0000cd.0001.01.01", "exec_id_base": "0000cd.0001.01",
               "supersedes": None, "quantity": 3, "price": "20", "commission": None,
               "executed_at": "2026-10-13T13:31:00+00:00"},
              {"intent_id": "VEL-4", "exec_id": "0000cd.0001.01.02", "exec_id_base": "0000cd.0001.01",
               "supersedes": "0000cd.0001.01.01", "quantity": 4, "price": "20", "commission": None,
               "executed_at": "2026-10-13T13:31:00+00:00"}])
    e = live(account, ledger_).exposure()
    assert [(s.quantity, s.proceeds) for s in e.sales] == [(10, D("204.00"))]
    (entry,) = e.working[AAA]
    assert (entry.leg, entry.quantity) == ("entry", 4)  # 8 less the 4 the corrected fill shows, never 8 - 7


@pytest.mark.parametrize("on_fill, later, proceeds", [
    (None, "CAD", "97.50"), (None, "USD", "96.63"),  # P3-3 (M16): the commission came later
    ("CAD", None, "97.50"), ("USD", None, "96.63"),  # R2-P3-2: the fill's own commission
    ("?", None, "97.50"),  # the fill's own commission, its currency not named
    ("CAD", "USD", "97.50")])  # both (the ledger refuses this pair): the fill's own decides, never mixed
def test_a_later_commission_in_another_currency_is_never_a_sales_usd_fee(on_fill: str | None, later: str | None,
                                                                         proceeds: str) -> None:
    """Monday's recorded sale (the API no longer shows it). Its commission came later as a ``commission`` record
    (Juno's S13-P10 review, P3-3, M16), or with the fill itself (round 2, R2-P3-2). A USD one is netted; a CAD one, or
    one whose currency is not named, is never converted nor read as USD, so the sale counts gross (more unsettled cash:
    the safe side). ``on_fill`` and ``later`` name each commission's currency (None: no such commission)."""
    exec_id = "0000ab.0008.01.01"
    ledger_ = Records(
        order_intent=[exposure_intent("VEL-8", purpose="EXIT", type_="MOO", qty=5, order_id=108)],
        order_event=[{"intent_id": "VEL-8", "state": "FILLED"}],
        fill=[{"intent_id": "VEL-8", "exec_id": exec_id, "exec_id_base": exec_base(exec_id), "supersedes": None,
               "quantity": 5, "price": "19.50", "commission": None if on_fill is None else "0.87",
               "commission_currency": None if on_fill in (None, "?") else on_fill,
               "executed_at": "2026-10-12T19:00:00+00:00"}],
        commission=[] if later is None else [
            {"intent_id": "VEL-8", "exec_id": exec_id, "exec_id_base": exec_base(exec_id), "commission": "0.87",
             "commission_currency": later, "source": "API", "known_at": "2026-10-12T19:01:00+00:00",
             "mode": "PAPER"}])
    (sale,) = live(exposure_book(), ledger_).exposure().sales
    assert (sale.security_id, sale.session, sale.quantity, sale.proceeds) == (AAA, MON, 5, D(proceeds))


# --------------------------------------------------------------------------------------------------- read only


def test_the_money_source_only_reads() -> None:
    """No agent places, changes or cancels an order: the module has no send path, and the reader it holds has none."""
    for cls in (ExecutionBook, ExecutionMoney):
        assert not any(hasattr(cls, name) for name in ("place", "cancel", "amend", "placeOrder", "cancelOrder"))
    assert not any(hasattr(FakeReader, name) for name in ("place", "cancel", "amend"))
