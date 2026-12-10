"""S12-P05: loss halts and the kill switch (RK-3, RK-2, DE-4, ARCHITECTURE §3.2, requirements §7, D18, D19).

Acceptance: every row of the trigger-to-policy table has a test (``test_every_row_of_the_table_does_what_it_names``,
one case per trigger and per policy the operator can name). Then: the thresholds (D18's $15 and $50 in LIVE, 2% and
10% of equity in PAPER), net money (a gross counter would not have halted), the exchange-session day on the backtest
and the paper path, tighten-only, pending results (Juno's S12-P08 review S5 and round 2), the kill switch through the
engine loop, and the operator's alerts (D19; Juno's S12-P02 review N2, S11-P04 review P2-3).

All account ids are obvious fakes. Nothing connects to anything, and no message is sent: notifiers are fakes.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal as D
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest

from seam_scan import ROOT
from test_risk_engine import (AAA, BBB, BIG, CAL, DAY, HASH, LIVE_ACCOUNT, LIVE_LIMITS, LOADED, PAPER_ACCOUNT,
                              PAPER_LIMITS, SESSIONS, SID, US, WHY, Account, ExposureCash, Fixed, Runs, backfilled, buy,
                              candidate, codes, entry_order, flat, last_review, risk, sell)
from velocity.data.bars import make_bar
from velocity.data.store import BarStore
from velocity.engine import clock as clock_module
from velocity.engine.clock import Event, Phase, RealClock, SimClock, timeline
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, SimExposure, run
from velocity.engine.view import MarketView, ResearchView
from velocity.ledger import AppendLog
from velocity.ledger.halt_file import HaltFile
from velocity.orchestrator import exits
from velocity.orchestrator.types import ALERT_CODES, Action, DecisionContext, Leg, Proposal, Reason, WorkingOrder
from velocity.reporting.alerts import Alerts, deliver
from velocity.reporting.notify import NotifyError
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.engine import Risk
from velocity.risk.halts import (NAME, PENDING_ALERT_AFTER, PENDING_ALERT_MINUTES, RESOLVERS, TABLE, AwaitingExecutions,
                                  Ends, Halt, HaltBook, HaltStateError, MemoryStore, Pending, Policy, ResultState,
                                  SimMoney, Trigger, halt_limits)
from velocity.risk.limits import Limits
from velocity.risk.sources import Exposure

PREV = CAL.previous_session(DAY)
NEXT = CAL.next_session(DAY)
S = SESSIONS  # September 2026, outside the FINRA fee holiday
DAILY_15 = Limits(D("100000"), D("10000"), D("0.10"), D("500"), D("15"), D("50"), 8)  # paper-shaped, $15 a day


def close(day: dt.date) -> dt.datetime:
    return CAL.close_utc(day)


def sim_book() -> HaltBook:
    return HaltBook("BACKTEST", sessions=CAL)


def file_book(tmp_path: Path, mode: str = "LIVE", name: str = "halts.json") -> HaltBook:
    return HaltBook(mode, HaltFile(tmp_path / name), sessions=CAL)


def observe(book: HaltBook, day: dt.date, equity: str | None, *, limits: Limits = LIVE_LIMITS,
            section_7: bool = False, quiet: bool = False) -> list[Trigger]:
    tripped = book.observe(day, None if equity is None else D(equity), limits=limits, section_7=section_7,
                           quiet=quiet, at=close(day))
    return [h.trigger for h in tripped]


def opening(book: HaltBook, day: dt.date, equity: str, limits: Limits = LIVE_LIMITS) -> None:
    book.opening(day, D(equity), limits=limits, section_7=limits is PAPER_LIMITS, source="test", at=close(day))


def stop_order(sid: str, qty: int, stop: str) -> WorkingOrder:
    return WorkingOrder(f"P-{sid}", "d0", sid, "protective", Side.SELL, Kind.STOP, qty, None, D(stop), None,
                        TimeInForce.GTC)


def triggers(r: Risk, session: dt.date = DAY) -> list[Trigger]:
    return [h.trigger for h in r.halt_state(session).halts]


# --------------------------------------------------------------------------- the table (ARCHITECTURE §3.2)

EXPECTED_POLICY = {
    Trigger.DAILY_LOSS: Policy.STOP_ENTRIES, Trigger.TOTAL_LOSS: Policy.STOP_ENTRIES,
    Trigger.UNKNOWN_RESULT: Policy.STOP_ENTRIES, Trigger.RECONCILIATION_MISMATCH: Policy.CANCEL_PENDING_ENTRIES,
    Trigger.UNEXPLAINED_QTY: Policy.CANCEL_PENDING_ENTRIES, Trigger.CONNECTION_LOST: Policy.CANCEL_PENDING_ENTRIES,
    Trigger.STALE_INPUT: Policy.STOP_ENTRIES, Trigger.KNOWN_QTY_DIFF: Policy.REDUCE,
    Trigger.PRICE_BREACH: Policy.STOP_ENTRIES, Trigger.OPERATOR_KILL: None,
}


def test_the_table_names_one_policy_for_every_trigger_and_flatten_only_for_the_operator() -> None:
    assert set(TABLE) == set(Trigger) and {t: r.policy for t, r in TABLE.items()} == EXPECTED_POLICY
    assert all(r.policy is not Policy.FLATTEN for r in TABLE.values())  # FLATTEN: only the operator's command names it
    assert [t for t, r in TABLE.items() if r.policy is None] == [Trigger.OPERATOR_KILL]
    assert {t for t, r in TABLE.items() if r.urgent} == {Trigger.UNEXPLAINED_QTY, Trigger.OPERATOR_KILL}
    assert {t for t, r in TABLE.items() if r.ends is Ends.SESSION} == {Trigger.DAILY_LOSS}
    assert {t for t, r in TABLE.items() if r.ends is Ends.OPERATOR} == {Trigger.TOTAL_LOSS, Trigger.OPERATOR_KILL}
    assert {t for t, r in TABLE.items() if r.scope == NAME} == {Trigger.KNOWN_QTY_DIFF, Trigger.PRICE_BREACH}
    assert {t for t, r in TABLE.items() if r.entries_cancelled} == {Trigger.DAILY_LOSS, Trigger.TOTAL_LOSS}


def test_architecture_names_every_trigger_of_the_table_with_its_policy() -> None:
    section = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8").split("### 3.2")[1].split("## 4.")[0]
    rows = [line for line in section.splitlines() if line.startswith("|")]
    for trigger, row in TABLE.items():
        line = next((x for x in rows if f"`{trigger.value}`" in x), None)
        assert line is not None, trigger
        assert row.policy is None or row.policy.value in line, trigger


CASES = [t.value for t in Trigger if t is not Trigger.OPERATOR_KILL] + [f"OPERATOR_KILL:{p.value}" for p in Policy]
EXPOSED = flat(holdings={AAA: 12}, working={SID: (entry_order(SID, 5, "100"),), AAA: (stop_order(AAA, 12, "18"),)})
EQUITY = D("100240")  # 100,000 cash and 12 AAA at 20


def _trip(book: HaltBook, case: str) -> tuple[Trigger, Policy, str | None]:
    """Trip one row of the table on the book, the way its owner does; (trigger, policy, the security it names)."""
    at = close(DAY) - dt.timedelta(hours=1)
    if case == "DAILY_LOSS":
        opening(book, PREV, str(EQUITY + 5000), BIG)  # 5,000 lost on DAY, the daily halt is 2,000
    elif case == "TOTAL_LOSS":
        opening(book, S[1], str(EQUITY + 20000), BIG)
        observe(book, PREV, str(EQUITY), limits=BIG)  # 20,000 below the peak, the total halt is 10,000
    elif case == "UNKNOWN_RESULT":
        book.pending("exec-1", security_id=AAA, session=DAY, worst=D("-1"), counted=D("0"),
                     why="the commission report has not arrived", at=at)
    elif case.startswith("OPERATOR_KILL"):
        policy = Policy(case.split(":")[1])
        reduce = policy is Policy.REDUCE
        book.kill(policy, words="the operator: stop it", at=at, security_id=AAA if reduce else None,
                  quantity=2 if reduce else None)
        return Trigger.OPERATOR_KILL, policy, AAA if reduce else None
    else:
        row = TABLE[Trigger(case)]
        named = row.scope == NAME
        book.trip(Trigger(case), text=f"the owner's {case}", at=at, security_id=AAA if named else None,
                  quantity=2 if row.policy is Policy.REDUCE else None)
    trigger = Trigger(case)
    return trigger, TABLE[trigger].policy, AAA if TABLE[trigger].scope == NAME else None  # type: ignore[return-value]


@pytest.mark.parametrize("case", CASES)
def test_every_row_of_the_table_does_what_it_names(tmp_path: Path, case: str) -> None:
    """The acceptance test: each trigger's policy vetoes new entries in its scope and nothing else, never an exit;
    CANCEL_PENDING_ENTRIES and FLATTEN name the working entries to cancel, never the stop; REDUCE proposes one sale
    of the explained excess and FLATTEN a sale of every share, both at the open; the review records the halt."""
    book = sim_book()
    r = risk(tmp_path, exposure=Fixed(EXPOSED), halts=book)
    trigger, policy, named = _trip(book, case)
    r.observe_close(DAY)  # as the engine loop does at every close, before anything is decided
    assert triggers(r) == [trigger]
    sales = [(p.action, p.security_id, p.legs[0].quantity, p.legs[0].kind) for p in r.kill_sales(DAY)]
    assert sales == {Policy.REDUCE: [(Action.TRIM, AAA, 2, Kind.MARKET_ON_OPEN)],
                     Policy.FLATTEN: [(Action.EXIT, AAA, 12, Kind.MARKET_ON_OPEN)]}.get(policy, [])
    # the loss halts cancel working entries too (Juno's S12-P05 review P2-5)
    cancelling = policy in (Policy.CANCEL_PENDING_ENTRIES, Policy.FLATTEN) or trigger in (Trigger.DAILY_LOSS,
                                                                                           Trigger.TOTAL_LOSS)
    # an entry, never the protective stop P-AAA, named with the halt and the policy that cancel it (S13-P03)
    assert [(c.order_id, c.leg, [(h.trigger, h.policy) for h in c.halts]) for c in r.cancels()] == (
        [("S-" + SID, "entry", [(trigger, policy)])] if cancelling else [])
    code = f"HALT_{trigger.value}"
    in_scope = buy(AAA, qty=5, limit="20", stop="19") if named else buy(BBB, qty=5, limit="50", stop="48")
    vetoed = r.review(in_scope)
    assert type(vetoed) is Vetoed and code in codes(vetoed)
    if named:  # a halt on one name leaves the others
        other = r.review(buy(BBB, qty=5, limit="50", stop="48"))
        assert type(other) is Approval, codes(other)
    exit_ = r.review(sell(AAA, 5))
    assert type(exit_) is Approval  # no halt ever blocks an exit (RK-4)
    recorded = last_review(r)["halt_state"]
    assert [h["trigger"] for h in recorded["halts"]] == [trigger.value] and recorded["problem"] is None


def test_flatten_and_the_operators_policies_come_only_from_the_operator(tmp_path: Path) -> None:
    book = sim_book()
    at = close(DAY)
    with pytest.raises(ValueError, match="stops with STOP_ENTRIES"):
        book.trip(Trigger.STALE_INPUT, policy=Policy.FLATTEN, text="no", at=at)
    with pytest.raises(ValueError, match="stops with CANCEL_PENDING_ENTRIES"):
        book.trip(Trigger.UNEXPLAINED_QTY, policy=Policy.REDUCE, text="never REDUCE an unexplained quantity", at=at)
    with pytest.raises(ValueError, match="operator's own words"):
        book.kill(Policy.FLATTEN, words="  ", at=at)
    for own in (Trigger.DAILY_LOSS, Trigger.TOTAL_LOSS, Trigger.UNKNOWN_RESULT):
        with pytest.raises(ValueError, match="tripped only by the book itself"):
            book.trip(own, text="no", at=at)
    with pytest.raises(ValueError, match="names its security"):
        book.trip(Trigger.PRICE_BREACH, text="no", at=at)
    with pytest.raises(ValueError, match="names the excess"):
        book.trip(Trigger.KNOWN_QTY_DIFF, text="no", at=at, security_id=AAA)
    assert book.halts() == ()
    kill = book.kill(Policy.FLATTEN, words="the operator: flatten", at=at)
    with pytest.raises(ValueError, match="only the operator releases"):
        book.release(kill.halt_id, by="reconciliation", words="all clear", at=at)
    assert book.release(kill.halt_id, by="operator", words="the operator: resume", at=at).after == DAY


def test_a_price_breach_in_one_name_is_risks_own_sizing_with_no_sale(tmp_path: Path) -> None:
    """RK-2's "limit breached by price movement": a holding that grew to its cap allows 0 more shares (POSITION_CAP),
    in that name only, and risk proposes no sale (OR-3, OR-4)."""
    r = risk(tmp_path, exposure=Fixed(flat(holdings={BBB: 200})))  # 200 BBB at 50 = 10,000, BIG's position cap
    grown = r.review(buy(BBB, qty=5, limit="50", stop="48"))
    assert type(grown) is Vetoed and "POSITION_CAP" in codes(grown)
    assert type(r.review(buy(AAA, qty=5, limit="20", stop="19"))) is Approval
    assert r.kill_sales(DAY) == []


# --------------------------------------------------------------------------- thresholds (requirements §7, D18)


def test_halt_limits_known_answers() -> None:
    assert halt_limits(LIVE_LIMITS, False, D("300"), D("300")) == (D("15.00"), D("50.00"))
    assert halt_limits(LIVE_LIMITS, False, D("100"), D("100")) == (D("15.00"), D("50.00"))  # D18 is absolute
    assert halt_limits(PAPER_LIMITS, True, D("200000"), D("250000")) == (D("4000.00"), D("25000.00"))
    assert halt_limits(PAPER_LIMITS, True, D("400000"), D("400000")) == (D("6000.00"), D("30000.00"))
    assert halt_limits(PAPER_LIMITS, True, None, None) == (D("6000.00"), D("30000.00"))
    assert halt_limits(PAPER_LIMITS, True, D("123456.789"), None) == (D("2469.13"), D("30000.00"))  # rounded down


@pytest.mark.parametrize("now, halted", [("285.00", True), ("285.01", False)])
def test_live_halts_at_d18s_15_dollars_lost_in_a_day(tmp_path: Path, now: str, halted: bool) -> None:
    book = file_book(tmp_path)
    opening(book, PREV, "300")
    assert observe(book, DAY, now) == ([Trigger.DAILY_LOSS] if halted else [])


@pytest.mark.parametrize("last, halted", [("270.00", True), ("270.01", False)])
def test_live_halts_at_50_dollars_below_the_peak(tmp_path: Path, last: str, halted: bool) -> None:
    """Steps of $10 a day stay under the $15 daily halt; the drawdown from the $320 peak reaches $50 on the last."""
    book = file_book(tmp_path)
    opening(book, S[0], "300")
    for day, equity in zip(S[1:7], ("320", "310", "300", "290", "280", "275")):
        assert observe(book, day, equity) == []
    assert observe(book, S[7], last) == ([Trigger.TOTAL_LOSS] if halted else [])


@pytest.mark.parametrize("start, loss, halted", [("200000", "3999.99", False), ("200000", "4000.00", True),
                                                 ("400000", "5999.99", False), ("400000", "6000.00", True)])
def test_paper_daily_halt_is_2_percent_of_the_starting_equity_or_the_setting_if_smaller(
        tmp_path: Path, start: str, loss: str, halted: bool) -> None:
    book = file_book(tmp_path, "PAPER")
    opening(book, PREV, start, PAPER_LIMITS)
    found = observe(book, DAY, str(D(start) - D(loss)), limits=PAPER_LIMITS, section_7=True)
    assert found == ([Trigger.DAILY_LOSS] if halted else [])
    assert book.marks()[-1].daily_limit == min(D("6000"), D(start) * D("0.02"))


@pytest.mark.parametrize("last, halted", [("225000.01", False), ("225000.00", True)])
def test_paper_total_halt_is_10_percent_below_the_peak_or_the_setting_if_smaller(
        tmp_path: Path, last: str, halted: bool) -> None:
    book = file_book(tmp_path, "PAPER")
    opening(book, S[0], "250000", PAPER_LIMITS)  # 10% of the 250,000 peak is 25,000, under the 30,000 setting
    for day, equity in zip(S[1:6], ("246000", "242000", "238000", "234000", "230000")):
        observe(book, day, equity, limits=PAPER_LIMITS, section_7=True)
    found = observe(book, S[6], last, limits=PAPER_LIMITS, section_7=True)
    assert (Trigger.TOTAL_LOSS in found) is halted
    assert book.marks()[-1].total_limit == D("25000.00")


# --------------------------------------------------------------------------- net money, and the day (backtest path)


def bars_of(prices: dict[dt.date, str], sid: str = SID) -> BarStore:
    """One security's bars, open = high = low = close each session, loaded before the run (a backtest vintage)."""
    s = BarStore()
    s.add(make_bar(sid, sid.split(":")[1], d, p, p, p, p, 10**6, "test", LOADED) for d, p in prices.items())
    return s


class Script:
    """An orchestrator that proposes what the test scripts for each session, and runs a hook first (to stand for an
    owner tripping a halt during the close); it records what it saw."""

    name = "script"

    def __init__(self, steps: dict[dt.date, Callable[[DecisionContext], list[Proposal]]],
                 hooks: dict[dt.date, Callable[[DecisionContext], None]] | None = None) -> None:
        self.steps, self.hooks, self.seen = steps, hooks or {}, {}  # type: ignore[var-annotated]

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        self.seen[ctx.session] = (ctx.cash, dict(ctx.holdings))
        if ctx.session in self.hooks:
            self.hooks[ctx.session](ctx)
        return self.steps.get(ctx.session, lambda c: [])(ctx)


def bracket(day: dt.date, sid: str, qty: int, limit: str, stop: str, tif: TimeInForce | None = None) -> Proposal:
    return Proposal(f"{day}:{sid}:buy", day, sid, Action.BUY, WHY, legs=(
        Leg("entry", Side.BUY, Kind.LIMIT, qty, limit=D(limit), tif=tif),
        Leg("protective", Side.SELL, Kind.STOP, qty, stop=D(stop))))


def full_exit(day: dt.date, sid: str, qty: int) -> Proposal:
    return Proposal(f"{day}:{sid}:exit", day, sid, Action.EXIT, WHY,
                    legs=(Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, qty, tif=TimeInForce.DAY),))


def backtest(tmp_path: Path, bars: BarStore, limits: Limits, sids: tuple[str, ...] = (SID,)) -> tuple[
        SimClock, MarketView, SimExecutor, Risk]:
    clock = SimClock(CAL)
    bars = backfilled(bars, *sids)  # 21 whole sessions before each BUY (S13-P07 F2, ADR-020)
    view = MarketView(bars, clock, vintage=LOADED)
    executor = SimExecutor(Portfolio(cash=D("100000")), store=bars, mode="BACKTEST")
    r = Risk(mode="BACKTEST", limits=limits, risk_hash=HASH, exposure=SimExposure(executor, clock), market=view,
             research=ResearchView(Runs(*(candidate(s) for s in sids)), clock), contracts=US,
             ledger=AppendLog.open(tmp_path / "ledger.jsonl"), halts=sim_book())
    return clock, view, executor, r


def verdicts(journal: list[dict[str, object]]) -> dict[str, tuple[str, set[str]]]:
    return {str(j["decision_id"]): (str(j["verdict"]), {str(x["code"]) for x in j["reasons"]})  # type: ignore[union-attr]
            for j in journal if j["kind"] == "risk_review"}


def test_the_daily_halt_counts_net_money_and_blocks_the_next_sessions_entry_on_the_backtest_path(
        tmp_path: Path) -> None:
    """V1 lesson 1 and Juno's S12-P08 review M2. Bought 10 at 100 on S1, sold at the S2 open at 98.60: the price fell
    $14.00, under the $15 halt, and a gross counter would not have halted; with the commissions, fees and slippage the
    account lost more than $15 on S2. So the BUY decided at S2's close is vetoed and nothing is bought at S3's open;
    the halt ends after S2, and the BUY decided at S3's close is bought at S4's open (no in-day recovery: PROPOSED)."""
    prices = {S[0]: "100", S[1]: "100", S[2]: "98.60", S[3]: "99", S[4]: "99", S[5]: "99"}
    clock, view, executor, r = backtest(tmp_path, bars_of(prices), DAILY_15)
    script = Script({S[0]: lambda c: [bracket(S[0], SID, 10, "100.50", "90")],
                     S[1]: lambda c: [full_exit(S[1], SID, 10)],
                     S[2]: lambda c: [bracket(S[2], SID, 10, "99.50", "90")],
                     S[3]: lambda c: [bracket(S[3], SID, 10, "99.50", "90")]})
    journal = run(timeline(CAL, S[0], S[5]), clock, view, script, executor, r)
    gross = 10 * (D("100") - D("98.60"))
    net = r.halts.figure(S[1]) - r.halts.figure(S[2])  # type: ignore[operator]
    cash_s1, held_s1 = script.seen[S[1]]
    assert r.halts.figure(S[1]) == cash_s1 + held_s1[SID] * D("100")  # the account's own figure: cash after fees
    assert gross == D("14.00") < D("15") <= net
    assert [h.halt_id for h in r.halts.halts()] == [f"DAILY_LOSS-{S[2]}"] and r.halts.halts()[0].through == S[2]
    seen = verdicts(journal)
    assert seen[f"{S[2]}:{SID}:buy"] == ("VETOED", {"HALT_DAILY_LOSS"})
    assert seen[f"{S[3]}:{SID}:buy"][0] in ("APPROVED", "SHRUNK")
    assert [f.session for f in executor.fills if f.side is Side.BUY] == [S[1], S[4]]


def test_a_close_with_no_proposal_is_still_counted(tmp_path: Path) -> None:
    """The engine loop records every close (``observe_close``): a loss on a session with no proposal still halts."""
    prices = {S[0]: "100", S[1]: "100", S[2]: "97", S[3]: "97", S[4]: "97"}
    clock, view, executor, r = backtest(tmp_path, bars_of(prices), DAILY_15)
    script = Script({S[0]: lambda c: [bracket(S[0], SID, 10, "100.50", "90")]})  # nothing proposed on S2
    run(timeline(CAL, S[0], S[3]), clock, view, script, executor, r)
    assert [m.session for m in r.halts.marks()] == [S[0], S[1], S[2], S[3]]
    assert [h.halt_id for h in r.halts.halts()] == [f"DAILY_LOSS-{S[2]}"]  # 10 x 3 = 30 marked down on S2


# --------------------------------------------------------------------------- the day on the paper path (live)


class PaperDesk:
    """A PAPER (or LIVE) executor that records what it is given and holds nothing (no broker, no order)."""

    view = None

    def __init__(self, mode: str = "PAPER") -> None:
        self.mode = mode
        self.submitted: dict[dt.date, list[Approval]] = {}

    def on_open(self, session: dt.date) -> list[Any]:
        return []

    def submit(self, approvals: list[Approval], session: dt.date) -> None:
        self.submitted[session] = list(approvals)

    def on_close(self, session: dt.date) -> None:
        pass

    def holdings(self) -> dict[str, int]:
        return {}

    def cash(self) -> D:
        return D("293000")

    def working_orders(self) -> dict[str, Any]:
        return {}

    def opened(self) -> dict[str, Any]:
        return {}


class AccountAtClose:
    """The paper account as risk's exposure source reads it: cash by the session the clock has closed."""

    def __init__(self, clock: RealClock, cash: dict[dt.date, str]) -> None:
        self.clock, self.cash = clock, cash

    def exposure(self) -> Exposure:
        session = self.clock.last_closed_session()
        assert session is not None
        return Exposure(session, {}, {}, D(self.cash[session]), ())


def bars_at_close() -> BarStore:
    s = BarStore()
    s.add(make_bar(SID, "LHX", d, "100", "100", "100", "100", 10**6, "test", close(d)) for d in S)
    return backfilled(s, SID)  # 21 whole sessions before each BUY (S13-P07 F2, ADR-020)


# (mode, limits, account, the account's cash at T-1, T and T+1, the BUY's shares and stop): PAPER loses 7,000 on T
# (2% of 300,000 is 6,000); LIVE loses $16 (D18's halt is $15 in a day)
LIVE_PATHS = {"PAPER": (PAPER_LIMITS, PAPER_ACCOUNT, ("300000", "293000", "293000"), 10, "95"),
              "LIVE": (LIVE_LIMITS, LIVE_ACCOUNT, ("300", "284", "284"), 1, "98")}


@pytest.mark.parametrize("mode", sorted(LIVE_PATHS))
def test_a_loss_on_session_t_blocks_the_entries_sent_for_t_plus_1_on_the_live_path(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mode: str) -> None:
    """Juno's S12-P08 review M2, the live path: PAPER and LIVE, the real clock, a persisted book. The account lost
    more than its daily halt on T, so the BUY decided at T's close, sent before T+1's open, is vetoed. Before T+1's
    open, the send-time check (``Risk.halt_state()``, the session it reads chosen by the clock) and a fresh read of the
    book's file by another reader both still see the halt: nothing that starts T+1 clears it. At T+1's close, with no
    loss on T+1, the BUY is approved."""
    limits, account, cash, shares, stop = LIVE_PATHS[mode]
    t, t1 = S[2], S[3]
    wall = [close(t)]
    monkeypatch.setattr(clock_module, "utc_now", lambda: wall[0])
    real = RealClock(CAL)
    book = file_book(tmp_path, mode)
    opening(book, S[1], cash[0], limits)
    alerts = Alerts(mode, tmp_path / "alerts.jsonl")
    ledger = AppendLog.open(tmp_path / f"{mode}.jsonl", mode=mode)  # decisions and reviews in one file (S13-P03)
    r = Risk(mode=mode, limits=limits, risk_hash=HASH, exposure=AccountAtClose(real, {t: cash[1], t1: cash[2]}),
             market=MarketView(bars_at_close(), real), research=ResearchView(Runs(candidate(SID)), real), contracts=US,
             ledger=ledger, account=Account(account),
             allow_list=(account,) if mode == "LIVE" else (), halts=book, alerts=alerts, money=ExposureCash())
    at_send: list[tuple[list[Trigger], list[Trigger]]] = []

    def events() -> Iterator[Event]:
        for day in (t, t1):
            if day == t1:  # T+1 before the open: the send-time check reads the file fresh (ARCHITECTURE §3.1 check 2)
                wall[0] = CAL.open_utc(t1) - dt.timedelta(minutes=30)
                at_send.append(([h.trigger for h in r.halt_state().halts],
                                [h.trigger for h in file_book(tmp_path, mode).state(t).halts]))
            wall[0] = close(day) + dt.timedelta(hours=1)
            yield Event(close(day) + dt.timedelta(minutes=5), Phase.CLOSE, day)

    desk = PaperDesk(mode)
    every_close = Script({d: (lambda c: [bracket(c.session, SID, shares, "100", stop)]) for d in (t, t1)})
    journal = run(events(), real, MarketView(bars_at_close(), real), every_close, desk, r,
                  engine_version=f"v0.9-{mode.lower()}", config_hash="c" * 64, ledger=ledger)  # the outbox: risk's
    assert at_send == [([Trigger.DAILY_LOSS], [Trigger.DAILY_LOSS])]
    assert verdicts(journal)[f"{t}:{SID}:buy"] == ("VETOED", {"HALT_DAILY_LOSS"})
    assert desk.submitted[t] == [] and [a.decision_id for a in desk.submitted[t1]] == [f"{t1}:{SID}:buy"]
    assert f"halt:DAILY_LOSS-{t}" in {a.alert_id for a in alerts.pending()}  # D19: the operator hears of it
    assert last_review(r)["halt_state"]["money"] == ExposureCash.source  # the money source is named


def test_the_day_is_the_exchange_session_not_the_utc_or_local_day(tmp_path: Path) -> None:
    """23:30 in New York on DAY is already the next day in UTC: a halt and its release then belong to DAY's session."""
    book = file_book(tmp_path)
    late = close(DAY) + dt.timedelta(hours=7, minutes=30)
    assert late.date() == DAY + dt.timedelta(days=1)
    halt = book.trip(Trigger.STALE_INPUT, text="the newest bar is late", at=late)
    assert halt.session == DAY
    release = book.release(halt.halt_id, by="S12-P06", words="the bar arrived", at=late + dt.timedelta(minutes=5))
    assert release.after == DAY and book.state(DAY).halts == (halt,) and book.state(NEXT).halts == ()


# --------------------------------------------------------------------------- a halt may only tighten


def test_a_release_binds_the_session_in_progress_and_ends_from_the_next(tmp_path: Path) -> None:
    book = file_book(tmp_path)
    opening(book, S[0], "300")
    for day, equity in zip(S[1:6], ("290", "280", "270", "260", "245")):  # S5 loses 15: a daily and a total halt
        observe(book, day, equity)
    total = next(h for h in book.halts() if h.trigger is Trigger.TOTAL_LOSS)
    assert total.session == S[5] and book.state(S[5]).halts and book.state(S[6]).halts
    with pytest.raises(ValueError, match="only the operator releases"):
        book.release(total.halt_id, by="velocity", words="recovered", at=close(S[5]))
    before_open = CAL.open_utc(S[6]) - dt.timedelta(hours=1)  # S5's send window: its decisions are still being sent
    release = book.release(total.halt_id, by="operator", words="the operator: reviewed, resume", at=before_open)
    assert release.after == S[5]
    assert total in book.state(S[5]).halts and total not in book.state(S[6]).halts  # S5's checks never loosen
    daily = next(h for h in book.halts() if h.trigger is Trigger.DAILY_LOSS)
    with pytest.raises(ValueError, match="never released"):
        book.release(daily.halt_id, by="operator", words="no", at=before_open)
    with pytest.raises(ValueError, match="already released"):
        book.release(total.halt_id, by="operator", words="again", at=before_open)


def test_the_peak_restarts_only_from_the_session_the_operator_released_the_total_halt_in(tmp_path: Path) -> None:
    book = file_book(tmp_path)
    opening(book, S[0], "300")
    for day, equity in zip(S[1:6], ("290", "280", "270", "260", "250")):
        observe(book, day, equity)
    total = next(h for h in book.halts() if h.trigger is Trigger.TOTAL_LOSS)
    assert observe(book, S[6], "250") == []  # still bound: no second total halt
    book.release(total.halt_id, by="operator", words="the operator: resume", at=close(S[6]))
    assert observe(book, S[7], "245") == []  # counted from S6's 250, not from 300
    assert observe(book, S[8], "235") == [] and observe(book, S[9], "225") == []
    assert observe(book, S[10], "200") == [Trigger.DAILY_LOSS, Trigger.TOTAL_LOSS]  # 50 below S6's 250


def test_a_close_observed_again_keeps_the_worse_figure_and_the_lower_limits(tmp_path: Path) -> None:
    book = file_book(tmp_path)
    opening(book, PREV, "300")
    tight = Limits(D("300"), D("150"), D("0.5"), D("5"), D("12"), D("50"), 2)
    observe(book, DAY, "295", limits=tight)
    observe(book, DAY, "299")  # better, with looser limits: neither is taken
    mark = book.marks()[-1]
    assert (mark.equity, mark.daily_limit) == (D("295"), D("12.00"))
    assert observe(book, DAY, "288") == [Trigger.DAILY_LOSS]  # worse: 12 lost, the kept limit is 12
    observe(book, DAY, None)
    assert book.marks()[-1].equity is None and book.figure(DAY) is None  # unknown is the worst
    assert len(book.halts()) == 1


def test_a_store_that_lost_a_halt_blocks_every_entry_and_never_loosens(tmp_path: Path) -> None:
    path = tmp_path / "paper-halts.json"
    book = HaltBook("PAPER", HaltFile(path), sessions=CAL)
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), halts=book,
             exposure=Fixed(flat("300000", holdings={AAA: 12})))
    book.trip(Trigger.STALE_INPUT, text="stale bars", at=close(DAY))
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["halts"] = []  # someone deletes the halt from the file
    path.write_text(json.dumps(doc), encoding="utf-8")
    state = r.halt_state(DAY)
    assert state.problem and "lost or changed 1 of its records" in state.problem
    vetoed = r.review(buy(BBB, qty=5, limit="50", stop="48"))
    assert type(vetoed) is Vetoed and "HALT_STATE_UNREADABLE" in codes(vetoed)
    assert type(r.review(sell(AAA, 5))) is Approval  # exits are never blocked
    assert [a.alert_id for a in r._alerts.pending() if a.urgent] == [f"halt-state:{DAY}"]  # type: ignore[union-attr]


def test_an_unreadable_halt_file_blocks_entries_and_is_never_written_over(tmp_path: Path) -> None:
    path = tmp_path / "halts.json"
    path.write_text("{not json", encoding="utf-8")
    book = HaltBook("LIVE", HaltFile(path), sessions=CAL)
    assert book.problem and "cannot be read" in book.problem
    with pytest.raises(HaltStateError, match="NOT recorded"):  # the tool must say so (round 2, R2-P2-3)
        book.kill(Policy.STOP_ENTRIES, words="the operator: stop", at=close(DAY))
    state = book.state(DAY)
    assert state.problem and [h.trigger for h in state.halts] == [Trigger.OPERATOR_KILL]  # it still binds this process
    assert path.read_text(encoding="utf-8") == "{not json"  # the evidence is kept


def test_a_write_that_fails_still_binds_the_process(tmp_path: Path) -> None:
    class Failing(MemoryStore):
        persisted = True

        def update(self, change: Any) -> Any:
            raise OSError("disk full")

    book = HaltBook("LIVE", Failing(), sessions=CAL)
    halt = book.trip(Trigger.CONNECTION_LOST, text="the Gateway went away", at=close(DAY))
    state = book.state(DAY)
    assert halt in state.halts and state.problem == "OSError: disk full"
    assert state.entry_vetoes(SID)[0].code == "HALT_STATE_UNREADABLE"


def test_a_halt_recorded_by_another_writer_binds_the_next_review(tmp_path: Path) -> None:
    """Read fresh at every check: the operator's command, written by another process to the same file, binds the
    running engine's next review."""
    path = tmp_path / "paper-halts.json"
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT),
             halts=HaltBook("PAPER", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300000")))
    assert type(r.review(buy(BBB, qty=5, limit="50", stop="48"))) is Approval
    HaltBook("PAPER", HaltFile(path), sessions=CAL).kill(Policy.STOP_ENTRIES, words="the operator: pause",
                                                         at=close(DAY))
    later = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    assert type(later) is Vetoed and codes(later) == {"HALT_OPERATOR_KILL"}


def test_a_connected_mode_needs_a_persisted_book_and_its_alerts(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="persisted store and the XNYS sessions"):
        HaltBook("LIVE")
    with pytest.raises(ValueError, match="persisted store and the XNYS sessions"):
        HaltBook("PAPER", HaltFile(tmp_path / "h.json"))
    with pytest.raises(ValueError, match="persisted outside DEV and BACKTEST"):
        risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), halts=sim_book())
    with pytest.raises(ValueError, match="alert outbox"):
        risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), alerts=None)
    with pytest.raises(ValueError, match="alert outbox"):
        risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), alerts=Alerts("BACKTEST"))


# --------------------------------------------------------------------------- pending results (V1 lesson 2; Juno S5, round 2)


def test_a_pending_result_blocks_entries_until_resolved_and_positions_stay_managed(tmp_path: Path) -> None:
    book = sim_book()
    r = risk(tmp_path, exposure=Fixed(EXPOSED), halts=book)
    book.pending("exec-7", security_id=AAA, session=DAY, worst=D("-2"), counted=D("0"),
                 why="no commission report", at=close(DAY) - dt.timedelta(hours=5))
    assert "HALT_UNKNOWN_RESULT" in codes(r.review(buy(BBB, qty=5, limit="50", stop="48")))
    assert type(r.review(sell(AAA, 5))) is Approval and r.cancels() == ()  # the stop and the exit stay managed
    with pytest.raises(ValueError, match="through resolve"):
        book.release("UNKNOWN_RESULT-exec-7", by="operator", words="no", at=close(DAY))
    release = book.resolve("exec-7", real=D("-1.02"), by="commissionReport", words="commission 1.02 USD",
                           at=close(DAY) + dt.timedelta(minutes=10))
    assert (release.after, release.by) == (DAY, "commissionReport") and release in book.releases()  # recorded
    assert triggers(r, DAY) == [Trigger.UNKNOWN_RESULT] and triggers(r, NEXT) == []  # lifted from the next session
    with pytest.raises(ValueError, match="already resolved"):
        book.resolve("exec-7", real=D("-1"), by="flex", words="again", at=close(DAY))


def test_while_pending_the_halts_count_the_worst_case(tmp_path: Path) -> None:
    """Juno's S12-P08 round 2, rule 1: the equity reads 300 (the commission not booked), the worst case is -20, so the
    figure is 280 and the $15 daily halt trips. Without the pending result it does not."""
    control = file_book(tmp_path, name="control.json")
    opening(control, PREV, "300")
    assert observe(control, DAY, "300") == []
    book = file_book(tmp_path)
    opening(book, PREV, "300")
    book.pending("x1", security_id=AAA, session=DAY, worst=D("-20"), counted=D("0"), why="no report",
                 at=close(DAY) - dt.timedelta(hours=1))
    assert observe(book, DAY, "300") == [Trigger.DAILY_LOSS] and book.figure(DAY) == D("280")


def test_the_real_result_replaces_the_estimate_and_is_never_added_on_top(tmp_path: Path) -> None:
    """Rule 1, the second half: once the real result (-3) arrives it replaces the -20 estimate in DAY's figure (297,
    never 277), and the next close, whose equity has booked it, shows no loss and no gain from it."""
    book = file_book(tmp_path)
    opening(book, PREV, "300")
    book.pending("x1", security_id=AAA, session=DAY, worst=D("-20"), counted=D("0"), why="no report",
                 at=close(DAY) - dt.timedelta(hours=1))
    observe(book, DAY, "300")
    book.resolve("x1", real=D("-3"), by="flex", words="the Flex statement: -3.00 USD net", at=close(DAY))
    assert book.figure(DAY) == D("297")
    assert observe(book, NEXT, "297") == [] and book.figure(NEXT) - book.figure(DAY) == 0  # type: ignore[operator]


def test_a_result_still_pending_counts_its_worst_case_once_in_every_later_close(tmp_path: Path) -> None:
    book = file_book(tmp_path)
    opening(book, PREV, "300")
    book.pending("x1", security_id=AAA, session=DAY, worst=D("-10"), counted=D("0"), why="no report",
                 at=close(DAY) - dt.timedelta(hours=1))
    assert observe(book, DAY, "300") == [] and observe(book, NEXT, "300") == []  # -10 once, not -10 more each day
    assert book.figure(DAY) == book.figure(NEXT) == D("290")


def test_a_pending_commission_never_credits_a_rebate_and_never_takes_out_a_gain(tmp_path: Path) -> None:
    """Juno's S12-P05 review P2-4, on the equity basis: the pending part is the unbooked commission and fees only. A
    sale's gain is already in the equity, so selling a winner reads like holding it (no phantom loss). A claimed rebate
    (+0.35) counts as 0 until known; known, it counts. A trade's gain passed as ``counted`` is refused."""
    held = file_book(tmp_path, name="held.json")  # the position that rose 30, still held: equity 330
    opening(held, PREV, "300")
    assert observe(held, DAY, "330") == []
    sold = file_book(tmp_path)  # the same position sold at the close's price, its commission pending
    opening(sold, PREV, "300")
    sold.pending("w1", security_id=AAA, session=DAY, worst=D("-1"), counted=D("0"), why="no report",
                 at=close(DAY) - dt.timedelta(hours=1))
    assert observe(sold, DAY, "330") == [] and sold.figure(DAY) == D("329")  # the worst case, never the gain
    rebate = file_book(tmp_path, name="rebate.json")
    opening(rebate, PREV, "300")
    rebate.pending("r1", security_id=AAA, session=DAY, worst=D("0.35"), counted=D("0"), why="no report",
                   at=close(DAY) - dt.timedelta(hours=1))
    assert rebate.pending_results()[0].estimate == 0
    observe(rebate, DAY, "300")
    assert rebate.figure(DAY) == D("300")
    rebate.resolve("r1", real=D("0.35"), by="commissionReport", words="a rebate of 0.35 USD", at=close(DAY))
    assert rebate.figure(DAY) == D("300.35")
    with pytest.raises(ValueError, match="never a trade's gain"):
        sold.pending("w2", security_id=AAA, session=DAY, worst=D("30"), counted=D("30"), why="the old reading",
                     at=close(DAY))


def test_an_unbounded_result_leaves_the_daily_figure_unknown(tmp_path: Path) -> None:
    book = file_book(tmp_path)
    opening(book, PREV, "300")
    book.pending("e1", security_id=AAA, session=DAY, worst=None, counted=D("0"), why="an accounting error",
                 at=close(DAY) - dt.timedelta(hours=1))
    assert observe(book, DAY, "300") == [Trigger.DAILY_LOSS] and book.figure(DAY) is None
    assert "cannot be measured" in book.halts()[-1].text


def test_a_pending_result_and_its_deadline_survive_a_restart(tmp_path: Path) -> None:
    """Rule 3: persisted with its time and deadline. A restarted book has it, re-registering the replayed execution
    keeps the first deadline, and past it the operator gets an urgent alert."""
    at = close(DAY) - dt.timedelta(hours=3)
    file_book(tmp_path, "PAPER").pending("x9", security_id=AAA, session=DAY, worst=D("-5"), counted=D("0"),
                                         why="no commission report", at=at)
    restarted = file_book(tmp_path, "PAPER")
    [p] = restarted.pending_results()
    assert (p.set_at, p.deadline) == (at, at + PENDING_ALERT_AFTER) and PENDING_ALERT_AFTER == dt.timedelta(minutes=30)
    again = restarted.pending("x9", security_id=AAA, session=DAY, worst=D("-5"), counted=D("0"),
                              why="replayed after the restart", at=at + dt.timedelta(minutes=20))
    assert again.set_at == at and restarted.pending_results()[0].deadline == at + PENDING_ALERT_AFTER
    with pytest.raises(ValueError, match="other facts"):
        restarted.pending("x9", security_id=AAA, session=DAY, worst=D("-9"), counted=D("0"), why="x", at=at)
    assert restarted.overdue(at + dt.timedelta(minutes=29)) == () and restarted.overdue(at + dt.timedelta(minutes=30))
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), halts=restarted,
             exposure=Fixed(flat("300000")))
    r.halt_state(DAY)  # the clock stands at DAY's close, two and a half hours past the deadline
    r.halt_state(DAY)
    overdue = [a for a in r._alerts.pending() if a.alert_id == "overdue:x9"]  # type: ignore[union-attr]
    assert len(overdue) == 1 and overdue[0].urgent and "x9" in overdue[0].text and "180 minutes" in overdue[0].text


# --------------------------------------------------------------------------- the kill switch through the engine loop


def test_cancel_pending_entries_cancels_working_entries_and_never_the_stop(tmp_path: Path) -> None:
    """A reconciliation mismatch tripped during S2's close: the BUY reviewed after it is vetoed, and at S3's open the
    working GTC entry in BBB is cancelled before it can fill, while the stop of the SID position keeps working."""
    sid_prices = {d: "100" for d in S[:6]}
    bars = bars_of(sid_prices)
    bars.add(make_bar(BBB, "BBB", d, "50", "50", "50", "50", 10**6, "test", LOADED) for d in S[:6])
    clock, view, executor, r = backtest(tmp_path, bars, BIG, (SID, BBB))
    trip = (lambda c: r.halts.trip(Trigger.RECONCILIATION_MISMATCH, text="held 10, expected 12", at=c.now))
    script = Script({S[0]: lambda c: [bracket(S[0], SID, 10, "100.50", "90")],
                     S[1]: lambda c: [bracket(S[1], BBB, 10, "40", "35", tif=TimeInForce.GTC)],
                     S[2]: lambda c: [bracket(S[2], SID, 5, "100.50", "90")]}, hooks={S[2]: trip})
    journal = run(timeline(CAL, S[0], S[4]), clock, view, script, executor, r)
    # 2026-11-18 (Juno's S12-P06 review, P1-1): a BUY of the held SID, beside its working stop, is also ALREADY_HELD
    # and DUPLICATE_ORDER (no adds)
    assert verdicts(journal)[f"{S[2]}:{SID}:buy"] == ("VETOED", {"HALT_RECONCILIATION_MISMATCH", "ALREADY_HELD",
                                                                 "DUPLICATE_ORDER"})
    working = executor.working_orders()
    assert BBB not in working and [o.leg for o in working[SID]] == ["protective"]
    assert executor.portfolio.held(SID) == 10


def test_flatten_on_the_operators_command_sells_every_share_at_the_open_once(tmp_path: Path) -> None:
    prices = {d: "100" for d in S[:6]}
    clock, view, executor, r = backtest(tmp_path, bars_of(prices), BIG)
    kill = (lambda c: r.halts.kill(Policy.FLATTEN, words="the operator: flatten everything", at=c.now))
    script = Script({S[0]: lambda c: [bracket(S[0], SID, 10, "100.50", "90")],
                     S[2]: lambda c: [bracket(S[2], SID, 5, "100.50", "90")]}, hooks={S[1]: kill})
    journal = run(timeline(CAL, S[0], S[5]), clock, view, script, executor, r)
    sold = [(f.session, f.quantity) for f in executor.fills if f.side is Side.SELL]
    assert sold == [(S[3], 10)] and executor.portfolio.held(SID) == 0 and executor.working_orders() == {}
    kills = {k: v for k, v in verdicts(journal).items() if k.startswith("kill/")}
    assert list(kills.values()) == [("APPROVED", {"WITHIN_LIMITS"})]  # once: flat afterwards, nothing more to sell
    # 2026-11-18 (Juno's S12-P06 review, P1-1): a BUY of the held SID, beside its stop and the FLATTEN sale approved
    # at this close, is also ALREADY_HELD and DUPLICATE_ORDER (no adds)
    assert verdicts(journal)[f"{S[2]}:{SID}:buy"] == ("VETOED", {"HALT_OPERATOR_KILL", "ALREADY_HELD",
                                                                 "DUPLICATE_ORDER"})


def test_reduce_sells_the_explained_excess_once(tmp_path: Path) -> None:
    prices = {d: "100" for d in S[:7]}
    clock, view, executor, r = backtest(tmp_path, bars_of(prices), BIG)
    excess = (lambda c: r.halts.trip(Trigger.KNOWN_QTY_DIFF, text="a duplicate fill of 3", at=c.now,
                                     security_id=SID, quantity=3))
    script = Script({S[0]: lambda c: [bracket(S[0], SID, 10, "100.50", "90")]}, hooks={S[1]: excess})
    run(timeline(CAL, S[0], S[6]), clock, view, script, executor, r)
    assert [(f.session, f.quantity) for f in executor.fills if f.side is Side.SELL] == [(S[3], 3)]
    assert executor.portfolio.held(SID) == 7
    assert [o.quantity for o in executor.working_orders()[SID] if o.leg == "protective"] == [7]  # Invariant S


# --------------------------------------------------------------------------- alerts (D19)


class FakeNotifier:
    channel = "telegram"

    def __init__(self, fail: bool = False) -> None:
        self.fail, self.sent = fail, []  # type: ignore[var-annotated]

    def send(self, text: str) -> None:
        if self.fail:
            raise NotifyError("Telegram did not take the message (URLError)")
        self.sent.append(text)


def test_every_halt_reaches_the_operator_once_and_a_replay_never_sends(tmp_path: Path) -> None:
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT),
             exposure=Fixed(flat("300000")))
    r.halts.trip(Trigger.UNEXPLAINED_QTY, text="held 12, expected 10, no execution explains it", at=close(DAY))
    for _ in range(3):
        r.review(buy(BBB, qty=5, limit="50", stop="48"))
    outbox = r._alerts  # type: ignore[attr-defined]
    [alert] = outbox.pending()
    assert alert.urgent and alert.alert_id.startswith("halt:UNEXPLAINED_QTY")
    failed = deliver(outbox, FakeNotifier(fail=True), at=close(DAY))
    assert failed.sent == () and failed.pending == (alert.alert_id,) and outbox.pending() == [alert]
    notifier = FakeNotifier()
    done = deliver(outbox, notifier, at=close(DAY))
    assert done.sent == (alert.alert_id,) and outbox.pending() == [] and "URGENT" in notifier.sent[0]
    replay = Alerts("BACKTEST")
    replay.add("halt:x", "a replay's halt", at=close(DAY))
    silent = FakeNotifier()
    with pytest.raises(ValueError, match="never sends"):
        deliver(replay, silent, at=close(DAY))
    assert silent.sent == []
    with pytest.raises(ValueError, match="keep their alerts in a file"):
        Alerts("PAPER")


def test_an_exit_vetoed_on_a_held_position_alerts_the_operator(tmp_path: Path) -> None:
    """Juno's S12-P02 review N2: a held stock whose contract stops resolving is not stuck silently."""
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT),
             exposure=Fixed(flat("300000", holdings={AAA: 12, "NYSE:ZZZ": 3})))
    unknown = r.review(Proposal("exit-zzz", DAY, "NYSE:ZZZ", Action.EXIT, WHY,
                                legs=(Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 3),)))
    assert type(unknown) is Vetoed and "CONTRACT_UNKNOWN" in codes(unknown)
    short = r.review(sell(AAA, 20, decision="exit-too-many"))
    assert codes(short) == {"SHORT_SALE"}
    ids = {a.alert_id for a in r._alerts.pending()}  # type: ignore[attr-defined]
    assert "exit-vetoed:exit-zzz" in ids and "exit-vetoed:exit-too-many" not in ids
    blind = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT),
                 exposure=Fixed(OSError("the account cannot be read")))
    assert "EXPOSURE_UNREADABLE" in codes(blind.review(sell(AAA, 1, decision="exit-blind")))
    assert "exit-vetoed:exit-blind" in {a.alert_id for a in blind._alerts.pending()}  # type: ignore[attr-defined]


class Holds:
    """exit.v1's HOLDs as the engine loop gets them."""

    name = "holds"

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        def hold(sid: str, code: str) -> Proposal:
            return Proposal(f"{ctx.session}/{sid}/exit.v1", ctx.session, sid, Action.HOLD, (Reason(code, "test"),))
        return [hold(SID, exits.EARNINGS_NO_DATA_HELD), hold(AAA, exits.NO_EXIT_PLAN), hold(BBB, exits.PLAN_HOLD)]


class NoReviews:
    name = "NoReviews"
    fees = None
    halts = None  # keeps no halt book (a test double): run() drives no kill switch for it (S12-P05)
    risk_hash = HASH

    def __init__(self, mode: str, ledger: AppendLog | None = None) -> None:
        self.mode, self.ledger = mode, ledger  # a connected run's ledger, the one its decisions go to (S13-P03)

    @staticmethod
    def bound_to(clock: object) -> bool:
        return True

    def review(self, proposal: Proposal) -> Any:
        raise AssertionError("a HOLD has no legs: nothing is reviewed")


def test_a_hold_without_earnings_data_or_an_exit_plan_alerts_the_operator_in_paper(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Juno's S11-P04 review P2-3: in PAPER and LIVE neither is only a reason code; a replay records no alert."""
    assert ALERT_CODES == {exits.EARNINGS_NO_DATA_HELD, exits.NO_EXIT_PLAN}
    monkeypatch.setattr(clock_module, "utc_now", lambda: close(DAY) + dt.timedelta(hours=1))
    real = RealClock(CAL)
    outbox = Alerts("PAPER", tmp_path / "alerts.jsonl")
    ledger = AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER")
    run(iter([Event(close(DAY) + dt.timedelta(minutes=5), Phase.CLOSE, DAY)]), real,
        MarketView(bars_at_close(), real), Holds(), PaperDesk(), NoReviews("PAPER", ledger),
        engine_version="v0.9-paper", config_hash="c" * 64, alerts=outbox, ledger=ledger)
    assert {a.alert_id for a in outbox.pending()} == {f"hold:{DAY}/{SID}/exit.v1:EARNINGS_NO_DATA_HELD",
                                                     f"hold:{DAY}/{AAA}/exit.v1:NO_EXIT_PLAN"}
    with pytest.raises(SeamError, match="own mode's"):
        run(iter([]), real, MarketView(bars_at_close(), real), Holds(), PaperDesk(), NoReviews("PAPER"),
            engine_version="v", config_hash="c" * 64, alerts=Alerts("BACKTEST"))
    bars = bars_at_close()
    sim = SimClock(CAL)
    replay = Alerts("BACKTEST")
    run(timeline(CAL, DAY, DAY), sim, MarketView(bars, sim), Holds(),
        SimExecutor(Portfolio(cash=D("1000")), store=bars, mode="BACKTEST"), NoReviews("BACKTEST"), alerts=replay)
    assert replay.all() == []


def test_halt_records_are_typed_and_refuse_what_the_table_does_not_allow() -> None:
    at = close(DAY)
    with pytest.raises(ValueError, match="Trigger and a Policy"):
        Halt("h", "STALE_INPUT", Policy.STOP_ENTRIES, DAY, "t", at)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="ends after its own session"):
        Halt("h", Trigger.DAILY_LOSS, Policy.STOP_ENTRIES, DAY, "t", at)
    with pytest.raises(ValueError, match="stops the whole account"):
        Halt("h", Trigger.STALE_INPUT, Policy.STOP_ENTRIES, DAY, "t", at, security_id=SID)
    with pytest.raises(ValueError, match="never credited early"):
        Pending("k", SID, DAY, D("1"), D("0"), "x", at, at + PENDING_ALERT_AFTER)
    with pytest.raises(ValueError, match="deadline is after"):
        HaltBook("BACKTEST").pending("k", security_id=SID, session=DAY, worst=D("1"), counted=D("0"), why="x",
                                     at=at, alert_after=dt.timedelta(hours=-2))


# --------------------------------------------------------------------------- the money source, per mode (S13-P10's interface)


def test_the_backtest_counts_the_simulators_fills_and_costs_and_names_it(tmp_path: Path) -> None:
    """BACKTEST's money source is the SimExecutor's fills and costs: risk's figure at a close is the simulated
    portfolio's cash, which paid every commission and fee, plus its holdings at the close; every review names it."""
    prices = {S[0]: "100", S[1]: "100", S[2]: "100"}
    clock, view, executor, r = backtest(tmp_path, bars_of(prices), BIG)
    assert type(r.money) is SimMoney and r.money.modes == {"DEV", "BACKTEST"}
    script = Script({S[0]: lambda c: [bracket(S[0], SID, 10, "100.50", "90")]})
    run(timeline(CAL, S[0], S[2]), clock, view, script, executor, r)
    cash, held = script.seen[S[2]]
    assert cash < D("100000") - 10 * D("100")  # the BUY's commission and fees were charged
    assert r.halts.figure(S[2]) == cash + held[SID] * D("100") == r.halts.figure(S[1])  # the price did not move
    assert last_review(r)["halt_state"]["money"] == SimMoney.source


@pytest.mark.parametrize("mode", ["PAPER", "LIVE"])
def test_paper_and_live_fail_closed_until_s13_p10s_reader_gives_their_money(tmp_path: Path, mode: str) -> None:
    """PAPER and LIVE count IBKR's executions and commission reports (S13-P10). Until that reader exists the figure is
    unknown, so every entry is vetoed by a daily halt that cannot be measured; exits are still reviewed as before."""
    limits, account, cash = (PAPER_LIMITS, PAPER_ACCOUNT, "300000") if mode == "PAPER" else \
        (LIVE_LIMITS, LIVE_ACCOUNT, "300")
    r = risk(tmp_path, mode=mode, limits=limits, account=Account(account), allow_list=(account,) * (mode == "LIVE"),
             exposure=Fixed(flat(cash, holdings={AAA: 2})), money=None)
    assert type(r.money) is AwaitingExecutions
    vetoed = r.review(buy(BBB, qty=1, limit="50", stop="48"))
    assert type(vetoed) is Vetoed and codes(vetoed) == {"HALT_DAILY_LOSS"}
    assert "cannot be measured" in vetoed.reasons[0].text
    assert type(r.review(sell(AAA, 2))) is Approval  # exits never wait for the money source
    assert last_review(r)["halt_state"]["money"] == AwaitingExecutions.source
    with pytest.raises(ValueError, match="its own money source"):
        risk(tmp_path, mode=mode, limits=limits, account=Account(account), allow_list=(account,) * (mode == "LIVE"),
             money=SimMoney())  # the simulator's money is never a connected account's
    with pytest.raises(ValueError, match="its own money source"):
        risk(tmp_path, money=ExposureCash())  # nor is a connected source a replay's


def test_a_money_source_that_raises_or_answers_nonsense_is_unknown(tmp_path: Path) -> None:
    class Broken:
        source, modes = "test: broken", frozenset({"BACKTEST"})

        def __init__(self, answer: Any) -> None:
            self.answer = answer

        def cash(self, session: dt.date, exposure: Exposure) -> Any:
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

    for answer in (OSError("the reader is down"), 300.0, D("NaN"), None):
        r = risk(tmp_path, money=Broken(answer))
        assert "HALT_DAILY_LOSS" in codes(r.review(buy(BBB, qty=5, limit="50", stop="48"))), answer


# --------------------------------------------------------------------------- Finch's S5 note: KNOWN, PENDING, UNRESOLVED


def test_a_results_state_is_pending_then_unresolved_then_known(tmp_path: Path) -> None:
    book = file_book(tmp_path, "PAPER")
    at = close(DAY) - dt.timedelta(hours=2)
    book.pending("x1", security_id=AAA, session=DAY, worst=D("-2"), counted=D("0"), why="no report", at=at)
    assert book.result("x1", at + dt.timedelta(minutes=PENDING_ALERT_MINUTES - 1)) is ResultState.PENDING
    assert book.result("x1", at + PENDING_ALERT_AFTER) is ResultState.UNRESOLVED
    book.resolve("x1", real=D("-1.05"), by="flex", words="the Flex statement: commission 1.05 USD", at=close(DAY))
    assert book.result("x1", close(DAY)) is ResultState.KNOWN
    with pytest.raises(KeyError):
        book.result("never", close(DAY))


def test_a_result_is_resolved_only_from_its_commission_report_or_flex_and_counted_once(tmp_path: Path) -> None:
    """Finch's S5 note, rules 2 and 3: commissionReport, then Flex; never a guess, never a manual release. A replayed
    commission report with the same result changes nothing; another result for a known one is refused."""
    assert RESOLVERS == ("commissionReport", "flex")
    book = file_book(tmp_path, "PAPER")
    opening(book, PREV, "300000", PAPER_LIMITS)
    book.pending("x1", security_id=AAA, session=DAY, worst=D("-3"), counted=D("0"), why="no report",
                 at=close(DAY) - dt.timedelta(hours=1))
    for who in ("operator", "reconciliation", "guess"):
        with pytest.raises(ValueError, match="resolved only by commissionReport or flex"):
            book.resolve("x1", real=D("-1"), by=who, words="looks fine", at=close(DAY))
    observe(book, DAY, "300000", limits=PAPER_LIMITS, section_7=True)
    first = book.resolve("x1", real=D("-1.10"), by="commissionReport", words="commission 1.10 USD", at=close(DAY))
    again = book.resolve("x1", real=D("-1.10"), by="commissionReport", words="replayed", at=close(DAY))
    assert again == first and len(book.releases()) == 1 and book.figure(DAY) == D("299998.90")
    with pytest.raises(ValueError, match="already resolved at -1.10"):
        book.resolve("x1", real=D("-9"), by="flex", words="another figure", at=close(DAY))


def test_a_real_result_worse_than_its_estimate_is_checked_against_the_halts_at_once(tmp_path: Path) -> None:
    """The estimate should be the worst case; if the real result is worse, the halt does not wait for the next close:
    resolving it trips the daily halt of the session that counted it (tighten only)."""
    book = file_book(tmp_path)
    opening(book, PREV, "300")
    book.pending("x1", security_id=AAA, session=DAY, worst=D("-2"), counted=D("0"), why="no report",
                 at=close(DAY) - dt.timedelta(hours=1))
    assert observe(book, DAY, "300") == []  # 2 at worst: under the $15 halt
    book.resolve("x1", real=D("-16"), by="flex", words="the Flex statement: -16.00 USD", at=close(DAY))
    assert [h.halt_id for h in book.halts() if h.trigger is Trigger.DAILY_LOSS] == [f"DAILY_LOSS-{DAY}"]
    assert Trigger.DAILY_LOSS in [h.trigger for h in book.state(DAY).halts]


def test_an_unbounded_result_once_known_is_checked_against_the_total_halt(tmp_path: Path) -> None:
    book = file_book(tmp_path)
    opening(book, PREV, "300")
    book.pending("e1", security_id=AAA, session=DAY, worst=None, counted=D("0"), why="an accounting error",
                 at=close(DAY) - dt.timedelta(hours=1))
    assert observe(book, DAY, "300") == [Trigger.DAILY_LOSS]  # unknown: fail closed
    book.resolve("e1", real=D("-60"), by="flex", words="the Flex statement: -60.00 USD", at=close(DAY))
    assert book.figure(DAY) == D("240") and Trigger.TOTAL_LOSS in [h.trigger for h in book.halts()]


def test_a_paper_or_live_run_without_an_alert_outbox_stops_before_its_first_event(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Juno's S11-P04 review P2-3: a HOLD for missing earnings data or a missing exit plan is never only a reason code
    in PAPER and LIVE. The loop takes the risk engine's outbox when it is given none; with neither it does not start."""
    monkeypatch.setattr(clock_module, "utc_now", lambda: close(DAY) + dt.timedelta(hours=1))
    real = RealClock(CAL)
    with pytest.raises(SeamError, match="give it the alert outbox"):
        run(iter([Event(close(DAY) + dt.timedelta(minutes=5), Phase.CLOSE, DAY)]), real,
            MarketView(bars_at_close(), real), Holds(), PaperDesk(), NoReviews("PAPER"),
            engine_version="v0.9-paper", config_hash="c" * 64)
    with_outbox = NoReviews("PAPER", AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER"))
    with_outbox.alerts = Alerts("PAPER", tmp_path / "risk-alerts.jsonl")  # type: ignore[attr-defined]
    run(iter([Event(close(DAY) + dt.timedelta(minutes=5), Phase.CLOSE, DAY)]), real,
        MarketView(bars_at_close(), real), Holds(), PaperDesk(), with_outbox,
        engine_version="v0.9-paper", config_hash="c" * 64, ledger=with_outbox.ledger)
    assert len(with_outbox.alerts.pending()) == 2  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- self-review fixes (Kai, before Juno's review)


class FlakyFile(HaltFile):
    """A halt file whose next ``fails`` writes fail before writing anything (a busy lock, a failed fsync)."""

    def __init__(self, path: Path, fails: int) -> None:
        super().__init__(path)
        self.fails = fails

    def update(self, change: Any) -> Any:
        if self.fails:
            self.fails -= 1
            raise RuntimeError("the lock stayed busy (LockBusy)")
        return super().update(change)


def test_a_failed_write_blocks_entries_only_until_it_is_written_back(tmp_path: Path) -> None:
    """A store error is not latched for the process: the halt binds meanwhile, every entry waits, and the next read
    writes the halt back and lifts the problem."""
    store = FlakyFile(tmp_path / "halts.json", fails=1)
    book = HaltBook("PAPER", store, sessions=CAL)
    halt = book.trip(Trigger.STALE_INPUT, text="stale bars", at=close(DAY))
    assert book.problem and "LockBusy" in book.problem and halt in book.halts()
    state = book.state(DAY)  # the next check: the write goes through
    assert state.problem is None and state.halts == (halt,)
    assert file_book(tmp_path, "PAPER", "halts.json").halts() == (halt,)  # durable now


def test_a_book_with_a_problem_still_reads_what_other_writers_record(tmp_path: Path) -> None:
    """While the file cannot be read, the book's own halts bind; once the operator repairs it, a kill command written
    there by another process binds the next check, and the problem lifts."""
    path = tmp_path / "halts.json"
    path.write_text("{not json", encoding="utf-8")
    book = file_book(tmp_path, "LIVE")
    assert book.state(DAY).problem
    path.unlink()  # the operator's repair: a new book
    kill = file_book(tmp_path, "LIVE").kill(Policy.FLATTEN, words="the operator: flatten", at=close(DAY))
    state = book.state(DAY)
    assert state.problem is None and state.halts == (kill,)


def test_a_close_observed_again_by_another_book_is_not_a_lost_record(tmp_path: Path) -> None:
    """A tighter mark (a worse figure, lower limits) written by another book on the same file is tightening, not a
    change that blocks every entry; a looser one is."""
    a, b = file_book(tmp_path), file_book(tmp_path)
    opening(a, PREV, "300")
    observe(a, DAY, "300")
    assert b.state(DAY).problem is None
    observe(file_book(tmp_path), DAY, "290")  # a restarted engine sees the close again, worse
    assert b.state(DAY).problem is None and b.figure(DAY) == D("290")
    path = tmp_path / "halts.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["marks"][-1]["equity"] = "310"  # someone makes the close look better
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert "lost or changed 1 of its records" in str(b.state(DAY).problem) and b.figure(DAY) == D("290")


def test_a_file_that_resolves_one_result_twice_is_unreadable(tmp_path: Path) -> None:
    book = file_book(tmp_path)
    book.pending("x1", security_id=AAA, session=DAY, worst=D("-5"), counted=D("0"), why="no report",
                 at=close(DAY) - dt.timedelta(hours=1))
    book.resolve("x1", real=D("-1"), by="commissionReport", words="commission 1.00 USD", at=close(DAY))
    path = tmp_path / "halts.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["resolutions"].append(dict(doc["resolutions"][0], real="5"))  # a second, better result for the same trade
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert "repeats a record" in str(file_book(tmp_path).problem)


def test_a_reduce_names_one_security_even_on_the_operators_command(tmp_path: Path) -> None:
    book = sim_book()
    with pytest.raises(ValueError, match="names that security"):
        book.kill(Policy.REDUCE, words="the operator: sell 5", quantity=5, at=close(DAY))
    assert book.halts() == ()


def test_flatten_cancels_a_resting_exit_that_would_hold_its_shares_back(tmp_path: Path) -> None:
    """A working exit that may never fill (a limit far above the market) is cancelled under FLATTEN, never the stop
    and never a market-on-open exit, which sells at the next open anyway; then FLATTEN sells every share."""
    far = WorkingOrder("X-far", "d1", AAA, "exit", Side.SELL, Kind.LIMIT, 12, D("40"), None, None, TimeInForce.GTC)
    moo = WorkingOrder("X-moo", "d2", BBB, "exit", Side.SELL, Kind.MARKET_ON_OPEN, 3, None, None, None,
                       TimeInForce.DAY)
    exposure = flat(holdings={AAA: 12, BBB: 3}, working={AAA: (stop_order(AAA, 12, "18"), far), BBB: (moo,)})
    book = sim_book()
    r = risk(tmp_path, exposure=Fixed(exposure), halts=book)
    assert r.cancels() == ()
    book.kill(Policy.FLATTEN, words="the operator: flatten", at=close(DAY))
    assert [(c.order_id, c.leg, [h.policy for h in c.halts]) for c in r.cancels()] == [
        ("X-far", "exit", [Policy.FLATTEN])]
    r2 = risk(tmp_path, exposure=Fixed(flat(holdings={AAA: 12, BBB: 3}, working={AAA: (stop_order(AAA, 12, "18"),),
                                                                             BBB: (moo,)})), halts=book)
    assert [(p.security_id, p.legs[0].quantity) for p in r2.kill_sales(DAY)] == [(AAA, 12)]  # BBB is being sold


def test_a_wrapper_that_hides_the_kill_switch_is_refused(tmp_path: Path) -> None:
    """A risk engine wrapped so that only review is forwarded would silently drop the cancels and the sales: the loop
    refuses it, as it refuses one that hides its fees or its clock."""
    prices = {d: "100" for d in S[:3]}
    clock, view, executor, r = backtest(tmp_path, bars_of(prices), BIG)

    class Wrapper:
        name, mode, risk_hash, fees = "Wrapper", "BACKTEST", HASH, None
        halts = r.halts

        def __init__(self, inner: Risk) -> None:
            self.inner = inner

        def bound_to(self, c: object) -> bool:
            return self.inner.bound_to(c)

        def review(self, proposal: Proposal) -> Any:
            return self.inner.review(proposal)

    with pytest.raises(SeamError, match="drives the kill switch"):
        run(timeline(CAL, S[0], S[2]), clock, view, Script({}), executor, Wrapper(r))
    del Wrapper.halts
    with pytest.raises(SeamError, match="must name its halt book"):
        run(timeline(CAL, S[0], S[2]), clock, view, Script({}), executor, Wrapper(r))


def test_a_loss_known_only_after_the_next_close_halts_the_session_in_progress(tmp_path: Path) -> None:
    """The estimate was not the worst case: a result pending since T is resolved after T+1's close at -60 against a
    -2 estimate. T's own daily halt is recorded, and since T's entries are already sent, the session in progress gets
    a daily halt too, so the next entries wait."""
    book = file_book(tmp_path)
    opening(book, PREV, "300")
    book.pending("x1", security_id=AAA, session=DAY, worst=D("-2"), counted=D("0"), why="no report",
                 at=close(DAY) - dt.timedelta(hours=1))
    assert observe(book, DAY, "300") == [] and observe(book, NEXT, "300") == []
    book.resolve("x1", real=D("-60"), by="flex", words="the Flex statement: -60.00 USD", at=close(NEXT))
    ids = {h.halt_id for h in book.halts()}
    assert {f"DAILY_LOSS-{DAY}", f"DAILY_LOSS-{NEXT}", f"TOTAL_LOSS-{DAY}"} <= ids
    assert "known only now" in next(h.text for h in book.halts() if h.halt_id == f"DAILY_LOSS-{NEXT}")
    assert Trigger.DAILY_LOSS in [h.trigger for h in book.state(NEXT).halts]


def test_a_close_whose_observation_failed_is_observed_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    book = sim_book()
    r = risk(tmp_path, halts=book)
    real_observe, calls = book.observe, []

    def once_broken(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("the calendar could not answer")
        return real_observe(*args, **kwargs)

    monkeypatch.setattr(book, "observe", once_broken)
    with pytest.raises(ValueError):
        r.observe_close(DAY)
    r.observe_close(DAY)
    assert [m.session for m in book.marks()] == [DAY] and len(calls) == 2


# --------------------------------------------------------------------------- Juno's review, round 1 (2026-11-16)


def test_a_commission_report_seconds_after_the_fill_never_blocks_that_days_close(tmp_path: Path) -> None:
    """P1-1: a fill at DAY's open (DAY is T+1) whose commission report comes 5 seconds later is resolved within
    decision session T, so the BUY decided at DAY's close is approved. A report that comes only after DAY's close
    blocks that close's BUY, and the send-time check before the next open."""
    book = file_book(tmp_path, "PAPER")
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), halts=book,
             exposure=Fixed(flat("300000")))
    fill = CAL.open_utc(DAY) + dt.timedelta(seconds=1)
    halt = book.pending("e1", security_id=AAA, session=DAY, worst=D("-1"), counted=D("0"), why="no report yet",
                        at=fill)
    assert halt.session == PREV  # the decision session in progress at the fill, not the fill's own session
    book.resolve("e1", real=D("-1.00"), by="commissionReport", words="commission 1.00 USD",
                 at=fill + dt.timedelta(seconds=5))
    assert type(r.review(buy(BBB, qty=5, limit="50", stop="48"))) is Approval
    book.pending("e2", security_id=AAA, session=DAY, worst=D("-1"), counted=D("0"), why="no report yet", at=fill)
    late = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    assert type(late) is Vetoed and codes(late) == {"HALT_UNKNOWN_RESULT"}
    book.resolve("e2", real=D("-1.00"), by="flex", words="the Flex statement", at=close(DAY) + dt.timedelta(hours=1))
    assert [h.trigger for h in book.state(DAY).halts] == [Trigger.UNKNOWN_RESULT]  # the send window still waits
    assert book.state(NEXT).halts == ()


@pytest.mark.parametrize("late", [True, False])
def test_a_holding_whose_bar_is_late_leaves_the_close_unknown_on_the_live_path(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path, late: bool) -> None:
    """P1-2: LIVE, one share held, falling from 100 to 84 on T ($16 lost, D18's halt is $15). When T's bar arrives an
    hour after the close, the holding is never valued at T-1's close (no loss seen, the BUY approved, the halt a
    session late): the figure is unknown, so the BUY decided at T's close is vetoed. On time, the real loss halts."""
    t = S[2]
    bars = BarStore()
    bars.add(make_bar(SID, "LHX", d, "100", "100", "100", "100", 10**6, "test", close(d)) for d in S[:2])
    known = close(t) + (dt.timedelta(hours=1) if late else dt.timedelta(0))
    bars.add([make_bar(SID, "LHX", t, "84", "84", "84", "84", 10**6, "test", known)])
    monkeypatch.setattr(clock_module, "utc_now", lambda: close(t) + dt.timedelta(minutes=10))
    real = RealClock(CAL)
    real.advance(Event(close(t) + dt.timedelta(minutes=5), Phase.CLOSE, t))
    book = file_book(tmp_path, "LIVE")
    opening(book, S[1], "300")  # 200 cash and one share at 100
    r = Risk(mode="LIVE", limits=LIVE_LIMITS, risk_hash=HASH, exposure=Fixed(Exposure(t, {SID: 1}, {}, D("200"), ())),
             market=MarketView(bars, real), research=ResearchView(Runs(candidate(SID)), real), contracts=US,
             ledger=AppendLog.open(tmp_path / "live.jsonl"), account=Account(LIVE_ACCOUNT), allow_list=(LIVE_ACCOUNT,),
             halts=book, alerts=Alerts("LIVE", tmp_path / "alerts.jsonl"), money=ExposureCash())
    verdict = r.review(bracket(t, SID, 1, "100", "98"))
    assert type(verdict) is Vetoed and "HALT_DAILY_LOSS" in codes(verdict)
    [halt] = [h for h in book.halts() if h.trigger is Trigger.DAILY_LOSS]
    if late:
        assert book.figure(t) is None and "cannot be measured" in halt.text
    else:
        assert book.figure(t) == D("284") and "lost 16" in halt.text


def _losing_book(tmp_path: Path) -> HaltBook:
    """S5 loses 15 (a daily halt) and ends 55 below the 300 peak (a total halt); S6 and S7 are observed after it."""
    book = file_book(tmp_path)
    opening(book, S[0], "300")
    for day, equity in zip(S[1:8], ("290", "280", "270", "260", "245", "245", "245")):
        observe(book, day, equity)
    return book


def _append_release(tmp_path: Path, **release: str) -> None:
    """Append a release to the halt file by hand, as a writer that skips HaltBook would: its words "by hand" and its
    time S7's close unless given."""
    path = tmp_path / "halts.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["releases"].append({"words": "by hand", "at": close(S[7]).isoformat(), **release})
    path.write_text(json.dumps(doc), encoding="utf-8")


RELEASES = {  # what another writer appends, and the rule it breaks (Juno's S12-P05 review P2-1); recorded at S7's close
    "no halt": {"halt_id": "TOTAL_LOSS-1999-01-04", "after": str(S[7]), "by": "operator"},
    "daily": {"halt_id": f"DAILY_LOSS-{S[5]}", "after": str(S[7]), "by": "operator"},
    "total without the operator": {"halt_id": f"TOTAL_LOSS-{S[5]}", "after": str(S[7]), "by": "script"},
    "pending without its resolution": {"halt_id": "UNKNOWN_RESULT-x1", "after": str(S[7]), "by": "flex"},
    "before its halt": {"halt_id": f"TOTAL_LOSS-{S[5]}", "after": str(S[4]), "by": "operator"},
    # its time faked to S5's close as well, so only the backdating check (the newest close the engine knows) catches
    # it, not the session in progress at its recorded time (round 2, R2-P3-1)
    "backdated": {"halt_id": f"TOTAL_LOSS-{S[5]}", "after": str(S[5]), "by": "operator",
                  "at": (close(S[5]) + dt.timedelta(minutes=5)).isoformat()},
    # allowed by every other rule: only the calendar-error branch of _recorded_in refuses it (S14-P09; Juno's S12-P05
    # round 3, R3-P3-4, mutant M10: returning None there would adopt it)
    "at a time the calendar cannot place": {"halt_id": f"TOTAL_LOSS-{S[5]}", "after": str(S[7]), "by": "operator",
                                            "at": dt.datetime(2099, 1, 5, 21, tzinfo=dt.timezone.utc).isoformat()},
}


@pytest.mark.parametrize("case", sorted(RELEASES))
def test_a_release_written_by_another_hand_is_checked_against_the_table(tmp_path: Path, case: str) -> None:
    """P2-1: a release the table does not allow, or one backdated before the newest close the engine knows (it would
    free the session in progress), is never adopted: every entry waits and the halts still bind."""
    book = _losing_book(tmp_path)
    book.pending("x1", security_id=AAA, session=S[7], worst=D("-1"), counted=D("0"), why="no report",
                 at=close(S[7]) - dt.timedelta(hours=1))
    binding = {h.trigger for h in book.state(S[7]).halts}
    assert binding == {Trigger.TOTAL_LOSS, Trigger.UNKNOWN_RESULT}
    _append_release(tmp_path, **RELEASES[case])
    state = book.state(S[7])
    assert state.problem and ("does not allow" in state.problem or "backdated" in state.problem)
    assert {h.trigger for h in state.halts} == binding
    assert "HALT_STATE_UNREADABLE" in {r.code for r in state.entry_vetoes(BBB)}


def test_the_operators_release_by_another_process_is_adopted(tmp_path: Path) -> None:
    """The control: the operator's release through a HaltBook in another process binds the engine's next check."""
    book = _losing_book(tmp_path)
    total = next(h for h in book.halts() if h.trigger is Trigger.TOTAL_LOSS)
    file_book(tmp_path).release(total.halt_id, by="operator", words="the operator: reviewed, resume",
                                at=close(S[7]) + dt.timedelta(minutes=5))
    assert book.state(S[7]).problem is None and total in book.state(S[7]).halts and book.state(S[8]).halts == ()


@pytest.mark.parametrize("last", [2, 4])
def test_a_loss_halt_cancels_a_working_gtc_entry_before_it_can_open_a_trade(tmp_path: Path, last: int) -> None:
    """P2-5, option (b): a GTC BBB entry (limit 40) approved at S1 keeps working; S2 loses $30, a daily halt. BBB opens
    at 39 on S3, which would fill it: the halt cancels it first, so no trade is opened after the halt. The SID
    position's stop keeps working. Round 2, R2-P2-1 (Juno's probe): the cancel goes out at S2's own CLOSE event, right
    after the halt trips, so a run stopped there already shows the entry gone, not only one that reaches S3's open."""
    sid = {S[0]: "100", S[1]: "100", S[2]: "97", S[3]: "97", S[4]: "97"}
    bars = bars_of(sid)
    bars.add(make_bar(BBB, "BBB", d, p, p, p, p, 10**6, "test", LOADED)
             for d, p in zip(S[:5], ("50", "50", "50", "39", "39")))
    clock, view, executor, r = backtest(tmp_path, bars, DAILY_15, (SID, BBB))
    script = Script({S[0]: lambda c: [bracket(S[0], SID, 10, "100.50", "90")],
                     S[1]: lambda c: [bracket(S[1], BBB, 10, "40", "35", tif=TimeInForce.GTC)]})
    journal = run(timeline(CAL, S[0], S[last]), clock, view, script, executor, r)
    assert verdicts(journal)[f"{S[1]}:{BBB}:buy"][0] in ("APPROVED", "SHRUNK")
    assert [h.halt_id for h in r.halts.halts()] == [f"DAILY_LOSS-{S[2]}"]
    assert executor.portfolio.held(BBB) == 0 and BBB not in executor.working_orders()
    assert [o.leg for o in executor.working_orders()[SID]] == ["protective"]


@pytest.mark.parametrize("quiet", [False, True])
def test_a_new_connected_books_first_close_is_a_halt_unless_the_account_was_quiet(tmp_path: Path, quiet: bool) -> None:
    """P2-6: a PAPER book with no opening figure cannot know what an account holding shares (or that sold today) lost
    on its first close, so that close is a halt; a flat, quiet account's first close is its baseline."""
    book = file_book(tmp_path, "PAPER")
    found = observe(book, DAY, "300000", limits=PAPER_LIMITS, section_7=True, quiet=quiet)
    assert found == ([] if quiet else [Trigger.DAILY_LOSS])
    if not quiet:
        assert "first close" in book.halts()[0].text
    assert observe(book, NEXT, "300000", limits=PAPER_LIMITS, section_7=True) == []  # measured from it next


def test_a_gap_in_the_observed_closes_is_a_halt(tmp_path: Path) -> None:
    """P2-6: a close observed after a skipped session cannot say what the skipped one lost, so it halts, never
    counting two sessions' change as one."""
    book = file_book(tmp_path)
    opening(book, S[0], "300")
    assert observe(book, S[1], "300") == []
    assert observe(book, S[3], "300") == [Trigger.DAILY_LOSS]  # S[2] was never observed
    assert "never observed" in book.halts()[0].text


def test_a_session_that_has_not_closed_is_never_recorded(tmp_path: Path) -> None:
    """P3-2: a figure for a session still open would move the session in progress forward, so a halt tripped later
    with no session named would skip the session whose entries are being sent."""
    book = file_book(tmp_path)
    opening(book, PREV, "300")
    with pytest.raises(ValueError, match="has not closed"):
        book.observe(NEXT, D("300"), limits=LIVE_LIMITS, section_7=False, quiet=False, at=close(DAY))
    with pytest.raises(ValueError, match="has not closed"):
        file_book(tmp_path, name="other.json").opening(NEXT, D("300"), limits=LIVE_LIMITS, section_7=False,
                                                       source="test", at=close(DAY))
    halt = book.trip(Trigger.STALE_INPUT, text="stale bars", at=close(DAY) + dt.timedelta(hours=1))
    assert halt.session == DAY and halt in book.state(DAY).halts


def test_flatten_and_an_unexplained_quantity_alert_the_operator_as_urgent(tmp_path: Path) -> None:
    """P3-11: the urgency of the alerts is part of the table (an unexplained quantity, the operator's kill command)
    and of FLATTEN, whichever trigger names it; stale data is not urgent (the baseline). Round 2, R2-P3-7: the
    unexplained quantity is tripped too, so the name says what the test does."""
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT),
             exposure=Fixed(flat("300000")))
    kill = r.halts.kill(Policy.FLATTEN, words="the operator: flatten", at=close(DAY))
    unexplained = r.halts.trip(Trigger.UNEXPLAINED_QTY, text="held 12, expected 10, no execution explains it",
                               at=close(DAY))
    stale = r.halts.trip(Trigger.STALE_INPUT, text="stale bars", at=close(DAY))
    r.halt_state(DAY)
    urgency = {a.alert_id: a.urgent for a in r._alerts.pending()}  # type: ignore[union-attr]
    assert urgency[f"halt:{kill.halt_id}"] is True and urgency[f"halt:{unexplained.halt_id}"] is True
    assert urgency[f"halt:{stale.halt_id}"] is False


def test_no_production_code_gives_risk_a_money_source_until_s13_p10() -> None:
    """P3-9: PAPER and LIVE fail closed only while nothing passes ``money=`` (``Risk`` then takes
    ``AwaitingExecutions``). S13-P10 changes this test when its reader lands, on purpose and under review."""
    import ast

    found = []
    for folder in ("velocity", "scripts"):
        for path in (ROOT / folder).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and any(k.arg == "money" for k in node.keywords):
                    found.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert found == []


# --------------------------------------------------------------------------- Juno's review, round 2 (2026-11-16)


class RestingDesk(PaperDesk):
    """A LIVE desk whose orders rest at the broker overnight; it records each cancel risk names (no broker)."""

    def __init__(self, mode: str, resting: tuple[WorkingOrder, ...]) -> None:
        super().__init__(mode)
        self.resting, self.cancelled = list(resting), []  # type: ignore[var-annotated]

    def working_orders(self) -> dict[str, Any]:
        out: dict[str, list[WorkingOrder]] = {}
        for o in self.resting:
            out.setdefault(o.security_id, []).append(o)
        return {s: tuple(orders) for s, orders in out.items()}

    def cancel(self, order_id: str) -> bool:
        self.cancelled.append(order_id)
        found = any(o.order_id == order_id for o in self.resting)
        self.resting = [o for o in self.resting if o.order_id != order_id]
        return found


class DeskAccount:
    """The account as risk's exposure source reads it at the clock's last close: one SID share, the desk's resting
    orders, and the cash the test gives for that session."""

    def __init__(self, clock: RealClock, desk: RestingDesk, cash: dict[dt.date, str]) -> None:
        self.clock, self.desk, self.cash = clock, desk, cash

    def exposure(self) -> Exposure:
        session = self.clock.last_closed_session()
        assert session is not None
        return Exposure(session, {SID: 1}, self.desk.working_orders(), D(self.cash[session]), ())


def test_a_loss_halt_cancels_a_resting_gtc_entry_at_the_close_on_the_live_path(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """R2-P2-1: LIVE, one SID share with its stop, and a GTC BBB entry resting at IBKR overnight. T loses $16 (D18's
    halt is $15), so the daily halt trips at T's CLOSE event, and its cancel goes out at that same event, hours before
    T+1's opening auction: the next OPEN event comes only at 09:30, when the entry may already have filled. The
    protective stop keeps resting."""
    t = S[2]
    monkeypatch.setattr(clock_module, "utc_now", lambda: close(t) + dt.timedelta(hours=1))
    real = RealClock(CAL)
    book = file_book(tmp_path, "LIVE")
    opening(book, S[1], "300")  # 200 cash and one SID share at 100
    gtc = WorkingOrder("S-BBB", "d-gtc", BBB, "entry", Side.BUY, Kind.LIMIT, 1, D("40"), None, None, TimeInForce.GTC)
    desk = RestingDesk("LIVE", (gtc, stop_order(SID, 1, "90")))
    r = Risk(mode="LIVE", limits=LIVE_LIMITS, risk_hash=HASH, exposure=DeskAccount(real, desk, {t: "184"}),
             market=MarketView(bars_at_close(), real), research=ResearchView(Runs(candidate(SID)), real), contracts=US,
             ledger=AppendLog.open(tmp_path / "live.jsonl", mode="LIVE"), account=Account(LIVE_ACCOUNT),
             allow_list=(LIVE_ACCOUNT,), halts=book, alerts=Alerts("LIVE", tmp_path / "alerts.jsonl"),
             money=ExposureCash())
    run([Event(close(t) + dt.timedelta(minutes=5), Phase.CLOSE, t)], real, MarketView(bars_at_close(), real),
        Script({}), desk, r, engine_version="v0.95-live", config_hash="c" * 64, ledger=r.ledger)
    assert [h.halt_id for h in book.halts()] == [f"DAILY_LOSS-{t}"] and book.figure(t) == D("284")
    assert desk.cancelled == ["S-BBB"] and [o.order_id for o in desk.resting] == [f"P-{SID}"]


def test_the_operators_kill_and_release_raise_when_the_halt_file_does_not_keep_them(tmp_path: Path) -> None:
    """R2-P2-3, Juno's probe file: an older tool appended a release the table refuses (a daily halt's), so the file
    no longer reads back whole. The operator's FLATTEN, sent through the command tool (another process, which exits),
    raises NOT recorded instead of returning as if it had worked: the file is unchanged and the engine's book shows
    no kill, only its problem. After the repair, an operator's release whose write fails (a busy lock) raises too."""
    engine = _losing_book(tmp_path)
    total = next(h for h in engine.halts() if h.trigger is Trigger.TOTAL_LOSS)
    path = tmp_path / "halts.json"
    good = path.read_text(encoding="utf-8")
    _append_release(tmp_path, halt_id=f"DAILY_LOSS-{S[5]}", after=str(S[7]), by="operator", words="an older tool")
    stray = path.read_text(encoding="utf-8")
    tool = file_book(tmp_path)  # the operator's command tool, on the same file
    with pytest.raises(HaltStateError, match="NOT recorded"):
        tool.kill(Policy.FLATTEN, words="the operator: flatten everything", at=close(S[7]) + dt.timedelta(minutes=5))
    assert path.read_text(encoding="utf-8") == stray
    state = engine.state(S[7])
    assert state.problem and Trigger.OPERATOR_KILL not in {h.trigger for h in state.halts}
    path.write_text(good, encoding="utf-8")  # the operator's repair: the last good copy
    busy = HaltBook("LIVE", FlakyFile(path, fails=1), sessions=CAL)
    with pytest.raises(HaltStateError, match="NOT recorded"):
        busy.release(total.halt_id, by="operator", words="the operator: reviewed, resume",
                     at=close(S[7]) + dt.timedelta(minutes=10))
    assert path.read_text(encoding="utf-8") == good
    assert engine.state(S[8]).problem is None and total in engine.state(S[8]).halts  # the release never reached it


@pytest.mark.parametrize("when", ["after a restart", "before the close is observed"])
def test_a_release_may_not_end_before_the_session_in_progress_when_it_was_recorded(tmp_path: Path, when: str) -> None:
    """R2-P3-1, Juno's probe: an operator's release of the total halt written by a tool that skips HaltBook. After a
    restart, one ending after S5 but recorded after S7's close would free S7, whose checks already saw the halt bind;
    before the engine observes S8, one ending after S7 but recorded after S8's close would free S8. Both are refused:
    a problem that blocks every entry, and the running book's halt still binds."""
    book = _losing_book(tmp_path)  # the newest close is S7
    total = next(h for h in book.halts() if h.trigger is Trigger.TOTAL_LOSS)
    after, made, session = (S[5], S[7], S[7]) if when == "after a restart" else (S[7], S[8], S[8])
    _append_release(tmp_path, halt_id=total.halt_id, after=str(after), by="operator",
                    at=(close(made) + dt.timedelta(minutes=5)).isoformat())
    reader = file_book(tmp_path) if when == "after a restart" else book
    state = reader.state(session)
    assert state.problem and "the decision session in progress when it was recorded" in state.problem
    assert "HALT_STATE_UNREADABLE" in {r.code for r in state.entry_vetoes(BBB)}
    assert reader is not book or total in state.halts


def test_a_release_that_ends_before_its_halt_began_is_refused_on_a_restarts_first_read(tmp_path: Path) -> None:
    """R2-P3-2 (mutant R3d): a restart's first read checks nothing for backdating, and a hand-written release recorded
    at S4's close, ending after S4, passes the session-in-progress rule; only "never before its halt began" keeps it
    from voiding the S5 total halt for good."""
    book = _losing_book(tmp_path)
    total = next(h for h in book.halts() if h.trigger is Trigger.TOTAL_LOSS)
    assert total.session == S[5]
    _append_release(tmp_path, halt_id=total.halt_id, after=str(S[4]), by="operator",
                    at=(close(S[4]) + dt.timedelta(minutes=5)).isoformat())
    restarted = file_book(tmp_path)
    assert restarted.problem and "it ends before its halt began" in restarted.problem
    assert "HALT_STATE_UNREADABLE" in {r.code for r in restarted.state(S[7]).entry_vetoes(BBB)}


def test_a_registration_older_than_the_newest_close_still_binds_the_session_in_progress(tmp_path: Path) -> None:
    """R2-P3-3 (mutant R13): after DAY's close is observed, S13-P10 replays an execution after a restart with the
    execution's own time, two hours before that close. Its halt still starts on DAY, the decision session in progress,
    and its resolve releases it only after DAY, so DAY's send-time check still waits; without the floor at the
    newest close both would land on the session before, and DAY's check would loosen."""
    book = file_book(tmp_path)
    opening(book, PREV, "300")
    observe(book, DAY, "300")
    replayed = close(DAY) - dt.timedelta(hours=2)
    halt = book.pending("x1", security_id=AAA, session=DAY, worst=D("-1"), counted=D("0"), why="replayed after a "
                        "restart", at=replayed)
    release = book.resolve("x1", real=D("-1.00"), by="commissionReport", words="commission 1.00 USD",
                           at=replayed + dt.timedelta(minutes=1))
    assert (halt.session, release.after) == (DAY, DAY)
    assert [h.trigger for h in book.state(DAY).halts] == [Trigger.UNKNOWN_RESULT] and book.state(NEXT).halts == ()
