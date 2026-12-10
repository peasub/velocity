"""S12-P04: portfolio limits and settled cash (requirements §7, RK-2; ADR-007 rule 2; D2's cash account; ARCHITECTURE
§4.3; Juno's S11-P03 review, P1-1).

Every known answer here was worked by hand. Risk's buy costs (``_outlay``): the shares at the price after 10 bps of
slippage (at least half a tick), plus IBKR's commission with the $1.00 minimum always charged, plus the CAT fee (under
a cent at these sizes). The simulator books the same, except that it caps the commission at 1% of the value
(``costs.py``): on an order under $100 it charges less than risk planned, never more (one case below). The
sessions are in September 2026, outside the FINRA fee holiday: 2026-09-04 is a Friday, and the next session is
Tuesday 2026-09-08 (Labor Day). Nothing connects to anything.
"""

from __future__ import annotations

import datetime as dt
import itertools
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from test_risk_engine import (AAA, BBB, CAL, CCC, CLOSES, DAY, LIVE_ACCOUNT, LIVE_LIMITS, LOADED, PAPER_ACCOUNT,
                              PAPER_LIMITS, SESSIONS, SID, US, WHY, Account, Fixed, Runs, backfilled, buy, candidate,
                              checked, clock_at, codes, entry_order, flat, last_review, risk, sell, store)
from velocity.data.bars import make_bar
from velocity.data.store import BarStore
from velocity.engine.clock import SimClock, timeline
from velocity.engine.fills import Kind, Side
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SimExecutor, SimExposure, Unpaid, UnpaidWhy, run
from velocity.engine.view import MarketView, ResearchView
from velocity.ledger import AppendLog
from velocity.orchestrator import Action, DecisionContext, Leg, Proposal
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.ceiling import SECTION_7_INDUSTRY_SHARE
from velocity.risk.engine import Risk
from velocity.risk.limits import Limits, paper_shaped
from velocity.risk.sources import Contract, Exposure, KnownContracts, Sale

FRIDAY, TUESDAY = SESSIONS[3], SESSIONS[4]
assert (FRIDAY, TUESDAY) == (dt.date(2026, 9, 4), dt.date(2026, 9, 8)) and FRIDAY == DAY
_runs = itertools.count(1)


def _cents(x: D) -> D:
    return x.quantize(D("0.01"), ROUND_HALF_UP)


def outlay(q: int, px: str) -> D:
    """My own model of a buy's cash, from IBKR's published Fixed rules (not velocity.engine.costs): the shares at the
    price plus 10 bps (at least half a cent from $1 up), plus max($1.00, $0.005 a share), plus the CAT fee."""
    price = D(px)
    worse = price + max(price * D("0.001"), D("0.005"))
    return q * worse + _cents(max(D("1.00"), D("0.005") * q)) + _cents(D("0.000003") * q)


def live(tmp_path: Path, exposure: Exposure, day: dt.date = DAY) -> Risk:
    return risk(tmp_path, mode="LIVE", limits=LIVE_LIMITS, account=Account(LIVE_ACCOUNT), allow_list=(LIVE_ACCOUNT,),
                exposure=Fixed(exposure), clock=clock_at(day))


# --------------------------------------------------------------------------- settled cash: the T+1 known answer


def test_the_settled_cash_t_plus_1_known_answer(tmp_path: Path) -> None:
    """Acceptance (S12-P04; ADR-007 rule 2, S04-P06 review F4c). The $300 test (LIVE, D18) holds 15 CCC ($150 at the
    $10.00 close) and $150.00 of cash, of which $148.50 came from selling 7 AAA on Friday 2026-09-04.

    - **Friday's close:** the sale settles on the next session, Tuesday, so $1.50 is settled. One BBB at $50 costs
      $50.05 + $1.00 = $51.05: no share fits, a veto. The other limits would allow 3 ($150 cap, $150 of the $300 total
      left, the second slot free; the planned loss 4).
    - **Tuesday's close:** the sale has settled: $150.00. 3 BBB cost 3 x $50.05 + $1.00 = $151.15, over the cash; 2
      cost $101.10. So 2, and the settled cash is the one limit that binds.
    Before S12-P04 risk sized against the total cash ($150) on Friday too, and approved 2: a buy with unsettled
    proceeds, which a cash account at IBKR may not make."""
    sold = (Sale(AAA, FRIDAY, 7, D("148.50")),)
    friday = live(tmp_path, flat("150", day=FRIDAY, holdings={CCC: 15}, sales=sold))
    verdict = friday.review(buy(BBB, qty=10, limit="50", stop="49.50", session=FRIDAY))
    assert type(verdict) is Vetoed and codes(verdict) == {"SETTLED_CASH"}
    cash = checked(friday)["settled_cash"]
    assert (D(cash["cash"]), D(cash["unsettled"]), D(cash["committed"]), D(cash["limit"])) == (D("150"), D("148.50"),
                                                                                               D("0"), D("1.50"))
    assert (cash["allows"], D(cash["outlay"])) == (0, D("0")) and outlay(1, "50") == D("51.05") > D("1.50")
    others = checked(friday)
    assert [others[k]["allows"] for k in ("max_position_usd", "total_capital_usd", "planned_loss_per_trade_usd")] == \
        [3, 3, 4] and others["max_positions"]["allows"] == 10

    tuesday = live(tmp_path, flat("150", day=TUESDAY, holdings={CCC: 15}, sales=sold), day=TUESDAY)
    verdict = tuesday.review(buy(BBB, qty=10, limit="50", stop="49.50", session=TUESDAY))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [2, 2]
    assert codes(verdict) == {"SETTLED_CASH"} and "150 USD, after 0 USD of sales not settled" in verdict.reasons[0].text
    cash = checked(tuesday)["settled_cash"]
    assert (D(cash["unsettled"]), D(cash["limit"]), cash["allows"]) == (D("0"), D("150"), 2)
    assert D(cash["outlay"]) == outlay(2, "50") == D("101.10") and outlay(3, "50") == D("151.15")


def test_a_sale_settles_on_the_next_session_through_the_engine_loop(tmp_path: Path) -> None:
    """The same rule in a backtest (one engine; ADR-007: "the backtest recycles cash on the same day as the live
    account"). $300 in the simulator; limits looser than the cash, so only cash binds.
    - Wed 09-02 close: BUY 29 CCC at the open (valued at the $10.00 close): 29 x $10.01 + $1.00 = $291.29 fits $300
      (30 would cost $301.30). Thu 09-03 open: bought; $8.71 left.
    - Thu close: EXIT all 29. Fri 09-04 open: sold at $9.99 (10 bps): $289.71 less $1.00 and $0.01 of fees, $288.70;
      cash $297.41.
    - Fri close: BUY 5 BBB at a $50 limit. Settled cash is $297.41 - $288.70 = $8.71: one share costs $51.05, a veto.
    - Tue 09-08 close: the sale settled: 5 BBB cost 5 x $50.05 + $1.00 = $251.25, approved as proposed.
    - Wed 09-09 open: bought; $46.16 left."""
    script = {
        SESSIONS[1]: Proposal("w-ccc", SESSIONS[1], CCC, Action.BUY, WHY, legs=(
            Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 29), Leg("protective", Side.SELL, Kind.STOP, 29,
                                                                stop=D("9")))),
        SESSIONS[2]: Proposal("t-ccc", SESSIONS[2], CCC, Action.EXIT, WHY, legs=(
            Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 29),)),
        FRIDAY: _bbb("f-bbb", FRIDAY),
        TUESDAY: _bbb("t-bbb", TUESDAY),
    }
    limits = Limits(D("300"), D("300"), D("1"), D("300"), D("300"), D("300"), 2)
    assert not paper_shaped(limits)
    ex, ledger, journal = _replay(tmp_path, Scripted(script), D("300"), limits, store(), SESSIONS[1], SESSIONS[5],
                                  research=(CCC, BBB))
    assert [j["verdict"] for j in journal if j["kind"] == "risk_review"] == ["APPROVED", "APPROVED", "VETOED",
                                                                              "APPROVED"]
    assert [(f.session, f.side, f.quantity, f.price) for f in ex.fills] == [
        (SESSIONS[2], Side.BUY, 29, D("10")), (FRIDAY, Side.SELL, 29, D("10")), (SESSIONS[5], Side.BUY, 5, D("50"))]
    assert ex.portfolio.realised[0].proceeds == D("288.70") and ex.cash() == D("46.16")
    reviews = list(ledger.records("risk_review"))
    friday = {c["check"]: c for c in reviews[2]["checks"]}["settled_cash"]
    assert (D(friday["cash"]), D(friday["unsettled"]), D(friday["limit"]), friday["allows"]) == (
        D("297.41"), D("288.70"), D("8.71"), 0)
    assert {r["code"] for r in reviews[2]["reasons"]} == {"SETTLED_CASH"}
    tuesday = {c["check"]: c for c in reviews[3]["checks"]}["settled_cash"]
    assert (D(tuesday["unsettled"]), D(tuesday["limit"]), tuesday["allows"], D(tuesday["outlay"])) == (
        D("0"), D("297.41"), 5, D("251.25"))


def _bbb(decision: str, session: dt.date) -> Proposal:
    return Proposal(decision, session, BBB, Action.BUY, WHY, legs=(
        Leg("entry", Side.BUY, Kind.LIMIT, 5, limit=D("50")), Leg("protective", Side.SELL, Kind.STOP, 5, stop=D("45"))))


class Scripted:
    """Proposes what its script names for each session, and nothing otherwise."""

    name = "scripted"

    def __init__(self, script: dict[dt.date, Proposal | list[Proposal]]) -> None:
        self.script = script

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        found = self.script.get(ctx.session, [])
        return list(found) if isinstance(found, list) else [found]


def _replay(tmp_path: Path, orchestrator: Any, cash: D, limits: Limits, bars: BarStore, start: dt.date, end: dt.date,
            research: tuple[str, ...]) -> tuple[SimExecutor, AppendLog, list[dict[str, object]]]:
    clock = SimClock(CAL)
    view = MarketView(bars, clock, vintage=LOADED)
    ex = SimExecutor(Portfolio(cash=cash), store=bars, mode="BACKTEST")
    ledger = AppendLog.open(tmp_path / f"replay-{next(_runs)}.jsonl")
    r = Risk(mode="BACKTEST", limits=limits, risk_hash="d" * 64, exposure=SimExposure(ex, clock), market=view,
             research=ResearchView(Runs(*(candidate(s) for s in research)), clock), contracts=US, ledger=ledger)
    return ex, ledger, run(timeline(CAL, start, end), clock, view, orchestrator, ex, r)


@pytest.mark.parametrize("today, earlier", [("0", "0"), ("100", "0"), ("0", "100"), ("149.99", "0"), ("150", "0"),
                                           ("120", "60"), ("300", "0")])
@pytest.mark.parametrize("price", ["5", "10", "20", "49.99"])
def test_a_300_account_never_spends_unsettled_cash(tmp_path: Path, today: str, earlier: str, price: str) -> None:
    """LIVE, flat, $300 of cash: ``today`` of it came from sales on the decision session (unsettled), ``earlier`` from
    a sale the session before (settled). Every approval's cash, by my own cost model, fits the settled $300 - today,
    and it is the largest such size the other limits leave: one more share breaks a limit or the cash."""
    sales = tuple(s for s in (Sale(AAA, DAY, 1, D(today)), Sale(BBB, SESSIONS[2], 1, D(earlier))) if s.proceeds)
    r = live(tmp_path, flat("300", sales=sales))
    verdict = r.review(buy(CCC, qty=1000, limit=price, stop=str(D(price) * D("0.9"))))
    q = verdict.legs[0].quantity if isinstance(verdict, Approval) else 0
    settled = D("300") - D(today)
    assert q == 0 or outlay(q, price) <= settled, (today, earlier, price)
    others = {k: v["allows"] for k, v in checked(r).items() if k not in ("settled_cash", "spread")}  # spread: no limit
    assert outlay(q + 1, price) > settled or q + 1 > min(others.values()), (today, earlier, price)
    assert D(checked(r)["settled_cash"]["limit"]) == settled


def test_an_exit_is_never_blocked_by_cash(tmp_path: Path) -> None:
    """Settled cash limits what a buy may spend; a sale spends nothing. No cash at all, and today's sale unsettled:
    the exit of the shares held is approved as proposed."""
    r = live(tmp_path, flat("0", holdings={CCC: 15}, sales=(Sale(AAA, DAY, 1, D("1")),)))
    verdict = r.review(sell(CCC, qty=15))
    assert type(verdict) is Approval and verdict.verdict == "APPROVED"
    assert codes(r.review(buy(BBB, qty=1, limit="50", stop="49.50"))) == {"SETTLED_CASH"}


def test_working_entries_and_this_closes_approvals_take_their_cash_and_costs_first(tmp_path: Path) -> None:
    """Juno's S11-P03 review, P1-1 rest (risk's half). BACKTEST, $10,000, limits looser than the cash. A working
    limit entry for 10 AAA at $20 takes 10 x $20.02 + $1.00 = $201.20. The first BUY, 1,000 LHX at the open (valued at
    the $100 close), gets what is left: 97 x $100.10 + $1.00 = $9,710.70 (98 would cost $9,810.80, over the $9,798.80).
    The second, 1,000 BBB at the $50 close, gets the $88.10 left: 1 share, $51.05."""
    working = {AAA: (entry_order(AAA, 10, "20"),)}
    r = risk(tmp_path, limits=LOOSE, exposure=Fixed(flat("10000", working=working)))
    first = r.review(buy(SID, qty=1000, limit=None, stop="90"))
    assert type(first) is Approval and first.legs[0].quantity == 97 and codes(first) == {"SETTLED_CASH"}
    assert D(checked(r)["settled_cash"]["committed"]) == outlay(10, "20") == D("201.20")
    second = r.review(buy(BBB, qty=1000, limit=None, stop="45"))
    assert type(second) is Approval and second.legs[0].quantity == 1
    cash = checked(r)["settled_cash"]
    assert (D(cash["committed"]), D(cash["limit"])) == (D("201.20") + outlay(97, "100"), D("88.10"))
    assert codes(r.review(buy(CCC, qty=10, limit="10", stop="9"))) == {"SETTLED_CASH"}  # $37.05 left: 3 x $10.01 + $1


LOOSE = Limits(D("100000"), D("20000"), D("1"), D("20000"), D("20000"), D("20000"), 8)  # cash binds, not risk


def test_two_buys_bound_by_cash_at_one_close_both_fill(tmp_path: Path) -> None:
    """P1-1's test: a BUY limited by cash in run() finishes. Two BUYs at one close, each for the whole $10,000: LHX
    gets 99 ($9,910.90), AAA the $89.10 left, 4 shares ($81.08 with the $1.00 minimum). Both fill at the next open.
    The simulator charges AAA's $80.08 order 1% ($0.80), not the $1.00 risk planned, so $8.22 is left, not $8.02."""
    both = [Proposal("w-lhx", SESSIONS[1], SID, Action.BUY, WHY, legs=(
                Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1000), Leg("protective", Side.SELL, Kind.STOP, 1000,
                                                                      stop=D("90")))),
            Proposal("w-aaa", SESSIONS[1], AAA, Action.BUY, WHY, legs=(
                Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1000), Leg("protective", Side.SELL, Kind.STOP, 1000,
                                                                      stop=D("18"))))]
    ex, _, journal = _replay(tmp_path, Scripted({SESSIONS[1]: both}), D("10000"), LOOSE, store(), SESSIONS[1],
                             SESSIONS[2], research=(SID, AAA))
    assert [j["legs"][0]["approved"] for j in journal if j["kind"] == "risk_review"] == [99, 4]  # type: ignore[index]
    assert ex.holdings() == {SID: 99, AAA: 4} and ex.cash() == D("8.22") and ex.unpaid == []
    assert D("10000") - outlay(99, "100") - outlay(4, "20") == D("8.02")  # what risk planned: $0.20 more


# --------------------------------------------------------------------------- the simulator: an entry it cannot pay


def _gapped(open_: str) -> BarStore:
    """Every security trades flat at its ``CLOSES`` price, but LHX (closing at $100.00) opens at ``open_`` on
    SESSIONS[2]."""
    def bar(sid: str, close: str, d: dt.date) -> Any:
        gap = sid == SID and d == SESSIONS[2]
        return make_bar(sid, sid.split(":")[1], d, open_ if gap else close, max(D(open_), D(close)) if gap else close,
                        close, close, 10**6, "test", LOADED)

    s = BarStore()
    for sid, close in CLOSES.items():
        s.add(bar(sid, close, d) for d in SESSIONS)
    return backfilled(s, *CLOSES)  # 21 whole sessions before each BUY (S13-P07 F2, ADR-020)


def test_an_entry_the_cash_cannot_pay_at_the_open_is_left_unfilled(tmp_path: Path) -> None:
    """Juno's S11-P03 review, P1-1 rest (the simulator's half): risk sizes a market-on-open BUY at the $100 close, 99
    shares for $9,910.90 of the $10,000. The stock opens 10% higher: 99 x $110.11 + $1.00 = $10,901.89, more than the
    cash. IBKR would reject the order; the simulator now leaves it unfilled and records it, where the portfolio's
    AccountingError used to stop the replay. The run goes on: the next close buys again, at the new price."""
    buy_at = {d: Proposal(f"{d}:lhx", d, SID, Action.BUY, WHY, legs=(
        Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1000), Leg("protective", Side.SELL, Kind.STOP, 1000,
                                                              stop=D("90")))) for d in (SESSIONS[1], SESSIONS[2])}
    ex, _, journal = _replay(tmp_path, Scripted(buy_at), D("10000"), LOOSE, _gapped("110"), SESSIONS[1], SESSIONS[3],
                             research=(SID,))
    assert ex.unpaid == [Unpaid("S000001", f"{SESSIONS[1]}:lhx", SID, SESSIONS[2], 99, D("110"), D("10901.89"),
                                D("10000"), UnpaidWhy.GAP)]
    assert [j["legs"][0]["approved"] for j in journal if j["kind"] == "risk_review"] == [99, 99]  # type: ignore[index]
    assert [(f.session, f.quantity, f.price) for f in ex.fills] == [(SESSIONS[3], 99, D("100"))]  # bought the next day
    assert ex.holdings() == {SID: 99} and ex.cash() == D("10000") - outlay(99, "100")


def test_an_unpaid_entry_leaves_the_book_with_its_stop_and_spends_nothing() -> None:
    """The bracket's stop never starts for an entry that never filled, and the cash is untouched."""
    from velocity.risk.stub import ApproveAllRisk

    ex = SimExecutor(Portfolio(cash=D("5000")), store=store(), mode="BACKTEST")
    p = Proposal("over", SESSIONS[1], SID, Action.BUY, WHY, legs=(
        Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 100), Leg("protective", Side.SELL, Kind.STOP, 100, stop=D("90"))))
    ex.submit([ApproveAllRisk("BACKTEST").review(p)], SESSIONS[1])
    assert ex.on_open(SESSIONS[2]) == [] and ex.working == [] and ex.working_orders() == {}
    assert ex.cash() == D("5000") and ex.holdings() == {} and ex.fills == []
    assert [(u.quantity, u.outlay, u.cash) for u in ex.unpaid] == [(100, D("10011.00"), D("5000"))]
    assert ex.on_open(SESSIONS[3]) == []  # nothing is left to work


@pytest.mark.parametrize("entry, sized_at", [
    (Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 49), "100"),
    (Leg("entry", Side.BUY, Kind.STOP, 49, stop=D("101")), "101"),
], ids=["market-on-open", "buy-stop"])
def test_a_limit_entry_after_a_gapped_entry_on_the_same_bar_is_left_unpaid(tmp_path: Path, entry: Leg,
                                                                            sized_at: str) -> None:
    """Juno's S12-P04 review, MF-1 (R1). BACKTEST, $10,000, limits looser than the cash. At one close risk approves an
    unbounded BUY of 49 LHX, then a LIMIT BUY of 100 BBB at $50, 100 x $50.05 + $1.00 = $5,006.00, within what is
    left. A market-on-open entry is valued at the $100 close, 49 x $100.10 + $1.00 = $4,905.90; a buy stop at its
    $101 trigger, 49 x $101.101 + $1.00 = $4,954.949. LHX opens at $110: either fills there for 49 x $110.11 + $1.00
    = $5,396.39, leaving $4,603.61, so BBB's LIMIT cannot be paid at its $50 limit. It is left unpaid
    (``GAPPED_BEFORE_IT``), where the portfolio's AccountingError used to stop the replay, and the run goes on with
    the 49 LHX held. Without the gap (an open at the price risk valued it at) both fill."""
    both = [Proposal("u-lhx", SESSIONS[1], SID, Action.BUY, WHY, legs=(
                entry, Leg("protective", Side.SELL, Kind.STOP, 49, stop=D("90")))),
            buy(BBB, qty=100, limit="50", stop="45", decision="l-bbb", session=SESSIONS[1])]
    ex, _, journal = _replay(tmp_path, Scripted({SESSIONS[1]: both}), D("10000"), LOOSE, _gapped("110"), SESSIONS[1],
                             SESSIONS[3], research=(SID, BBB))
    assert [j["verdict"] for j in journal if j["kind"] == "risk_review"] == ["APPROVED", "APPROVED"]
    assert (outlay(49, "100"), outlay(49, "101"), outlay(100, "50"), outlay(49, "110")) == (
        D("4905.90"), D("4954.949"), D("5006.00"), D("5396.39"))
    assert outlay(49, sized_at) + outlay(100, "50") <= D("10000")  # risk's sizing fitted the cash
    assert ex.unpaid == [Unpaid("S000003", "l-bbb", BBB, SESSIONS[2], 100, D("50"), D("5006.00"), D("4603.61"),
                                UnpaidWhy.GAPPED_BEFORE_IT)]
    assert [(f.security_id, f.session, f.quantity, f.price) for f in ex.fills] == [(SID, SESSIONS[2], 49, D("110"))]
    assert ex.holdings() == {SID: 49} and ex.cash() == D("4603.61")
    assert [o.security_id for o in ex.working] == [SID]  # LHX's stop works; BBB's never started

    quiet, _, _ = _replay(tmp_path, Scripted({SESSIONS[1]: both}), D("10000"), LOOSE, _gapped(sized_at), SESSIONS[1],
                          SESSIONS[3], research=(SID, BBB))
    assert quiet.holdings() == {SID: 49, BBB: 100} and quiet.unpaid == []
    assert quiet.cash() == D("10000") - outlay(49, sized_at) - outlay(100, "50")


# --------------------------------------------------------------------------- the exposure carries the sales


def test_the_sim_exposure_carries_the_sessions_sale_executions() -> None:
    """Risk counts settled cash from the executions, never from a figure a caller gives (ARCHITECTURE §4.3): the
    simulator's sale of 10 LHX at the $100 open (10 bps: $99.90, $999.00; the $1.00 commission and $0.02 of fees: SEC
    $0.0206, TAF $0.00166, CAT $0.00003) is in the exposure of that session with its $997.98, and a later session's
    exposure starts its sales from that session."""
    from velocity.risk.stub import ApproveAllRisk

    ex = SimExecutor(Portfolio(cash=D("10000")), store=store(), mode="BACKTEST")
    stub = ApproveAllRisk("BACKTEST")
    ex.submit([stub.review(Proposal("b", SESSIONS[0], SID, Action.BUY, WHY, legs=(
        Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10), Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("90")))))],
              SESSIONS[0])
    ex.on_open(SESSIONS[1])
    ex.submit([stub.review(Proposal("s", SESSIONS[1], SID, Action.EXIT, WHY, legs=(
        Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 10),)))], SESSIONS[1])
    ex.on_open(SESSIONS[2])
    sold = Sale(SID, SESSIONS[2], 10, D("997.98"))
    assert ex.sales(SESSIONS[2]) == (sold,) and ex.sales(SESSIONS[0]) == (sold,) and ex.sales(SESSIONS[3]) == ()
    assert SimExposure(ex, clock_at(SESSIONS[2])).exposure().sales == (sold,)
    assert SimExposure(ex, clock_at(SESSIONS[3])).exposure().sales == ()


@pytest.mark.parametrize("bad, words", [
    (dict(quantity=0), "at least one"),
    (dict(quantity=1.0), "whole number"),
    (dict(proceeds=1.5), "finite Decimal"),
    (dict(proceeds=D("NaN")), "finite Decimal"),
    (dict(session=dt.datetime(2026, 9, 4, tzinfo=dt.timezone.utc)), "as a date"),
])
def test_a_sale_is_whole_shares_and_decimal_cash(bad: dict[str, Any], words: str) -> None:
    values: dict[str, Any] = dict(security_id=SID, session=DAY, quantity=1, proceeds=D("1"))
    with pytest.raises(ValueError, match=words):
        Sale(**{**values, **bad})


def test_a_sale_whose_fees_exceed_its_value_is_read_and_brings_no_unsettled_cash(tmp_path: Path) -> None:
    """A stop that gapped to nothing sells at $0 (``with_slippage`` floors a sale there), and its fees take cash out:
    proceeds below zero. Such a sale is a fact of the account, so the exposure takes it (the exits it must let through
    stay reviewable), and it brings no cash to settle: its fees left at once. $300 of cash with today's -$1.00 sale
    and a $100.00 one: $200.00 is settled, never $201.00."""
    sold = (Sale(CCC, DAY, 2000, D("-1.00")), Sale(AAA, DAY, 5, D("100")))
    r = live(tmp_path, flat("300", holdings={CCC: 1}, sales=sold))
    assert type(r.review(sell(CCC, qty=1))) is Approval
    r.review(buy(BBB, qty=10, limit="50", stop="49.50"))
    cash = checked(r)["settled_cash"]
    assert (D(cash["unsettled"]), D(cash["limit"])) == (D("100"), D("200"))


def test_a_limit_entry_the_cash_cannot_pay_still_raises() -> None:
    """A LIMIT entry never pays more than its limit, which risk sized it at with costs and settled cash. So when no
    market-on-open or buy-stop BUY filled before it on the bar (MF-1's case), a LIMIT the cash cannot pay comes from
    something risk did not plan, here the approve-all stub's 100 LHX for $10,011.00 with under $5,000, and it still
    stops the replay, fail loud. Only an unbounded BUY filled on the same bar counts: not the market-on-open BUY of 10
    CCC on the bar before, nor CCC's market-on-open sale in this bar's auction, nor the market-on-open BUY of 1,000
    BBB ($50,055.00) left unpaid in that auction, nor the LIMIT BUY of 10 AAA filled just before LHX's."""
    from velocity.engine.portfolio import AccountingError
    from velocity.risk.stub import ApproveAllRisk

    stub = ApproveAllRisk("BACKTEST")
    ex = SimExecutor(Portfolio(cash=D("5000")), store=store(), mode="BACKTEST")
    ex.submit([stub.review(buy(CCC, qty=10, limit=None, stop="9", session=SESSIONS[0]))], SESSIONS[0])
    assert [f.security_id for f in ex.on_open(SESSIONS[1])] == [CCC] and ex.cash() == D("5000") - outlay(10, "10")
    exit_ccc = Proposal("exit-ccc", SESSIONS[1], CCC, Action.EXIT, WHY, legs=(
        Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 10),))
    later = (exit_ccc, buy(BBB, qty=1000, limit=None, stop="45", session=SESSIONS[1]),
             buy(AAA, qty=10, limit="20", stop="18", session=SESSIONS[1]),
             buy(SID, qty=100, limit="100", stop="90", session=SESSIONS[1]))
    ex.submit([stub.review(p) for p in later], SESSIONS[1])
    with pytest.raises(AccountingError, match="NYSE:LHX: a buy of 10011.000000 .* a cash account cannot borrow"):
        ex.on_open(SESSIONS[2])
    assert [(u.security_id, u.outlay, u.why) for u in ex.unpaid] == [(BBB, D("50055.00"), UnpaidWhy.GAP)]
    assert ex.portfolio.held(CCC) == 0 and ex.portfolio.held(AAA) == 10  # all before LHX's LIMIT


def test_the_simulators_sales_are_read_whatever_their_order() -> None:
    """``sales(since)`` reads every realised sale, so a portfolio whose records are not in session order (seeded, or
    restored) cannot hide today's sale behind an older one and have its cash read as settled."""
    from velocity.engine.portfolio import Realised

    portfolio = Portfolio(cash=D("300"), realised=[Realised(AAA, FRIDAY, 1, D("20"), D("19"), D("1")),
                                                    Realised(BBB, SESSIONS[2], 1, D("50"), D("49"), D("1"))])
    ex = SimExecutor(portfolio, store=store(), mode="BACKTEST")
    assert ex.sales(FRIDAY) == (Sale(AAA, FRIDAY, 1, D("20")),)
    assert ex.sales(SESSIONS[2]) == (Sale(AAA, FRIDAY, 1, D("20")), Sale(BBB, SESSIONS[2], 1, D("50")))


def test_an_exposure_names_its_sales_and_none_after_its_session(tmp_path: Path) -> None:
    """``sales`` has no default, so a source cannot leave it out and have unsettled cash read as settled. A sale after
    the session the exposure reflects is refused; a source that builds one is unreadable, and risk vetoes."""
    with pytest.raises(TypeError):
        Exposure(DAY, {}, {}, D("300"))  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="Sale values"):
        Exposure(DAY, {}, {}, D("300"), ("not a sale",))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="cannot have happened yet"):
        Exposure(DAY, {}, {}, D("300"), (Sale(SID, TUESDAY, 1, D("1")),))

    class Later:
        def exposure(self) -> Exposure:
            return Exposure(DAY, {}, {}, D("300"), (Sale(SID, TUESDAY, 1, D("1")),))

    verdict = risk(tmp_path, exposure=Later()).review(buy())
    # an unreadable exposure leaves the account unvalued at the close: a daily halt too (S12-P05, fail closed)
    assert type(verdict) is Vetoed and codes(verdict) == {"EXPOSURE_UNREADABLE", "HALT_DAILY_LOSS"}


# --------------------------------------------------------------------------- one SI2601 industry at most 30% (PAPER)


def industries(labels: dict[str, str | None]) -> KnownContracts:
    return KnownContracts.of(Contract(sid, "STK", "USD", sid.split(":")[0], n, industry=labels.get(sid))
                             for n, sid in enumerate((SID, AAA, BBB, CCC), 1))


DEFENSE = {SID: "Aerospace/Defense", AAA: "Aerospace/Defense", BBB: "Aerospace/Defense", CCC: "Aerospace/Defense"}


def paper(tmp_path: Path, exposure: Exposure, labels: dict[str, str | None], mode: str = "PAPER",
          limits: Limits = PAPER_LIMITS) -> Risk:
    account = Account(PAPER_ACCOUNT) if mode == "PAPER" else None
    return risk(tmp_path, mode=mode, limits=limits, account=account, exposure=Fixed(exposure),
                contracts=industries(labels))


@pytest.mark.parametrize("mode", ["PAPER", "BACKTEST"])
def test_one_industry_fills_at_three_full_positions(tmp_path: Path, mode: str) -> None:
    """Requirements §7 (PAPER, $300,000): one position at most 10% of equity, one SI2601 industry at most 30%. Four
    BUYs in one industry at one close, each for a full $30,000 position: the first three are approved as proposed
    ($90,000, the 30%), and the fourth is vetoed by the industry cap. A backtest of the same paper-shaped limits gives
    the same verdicts (the replay of a paper day; Juno's S12-P03 review, P2-2)."""
    r = paper(tmp_path, flat("300000"), DEFENSE, mode)
    for sid, limit, stop, qty in ((SID, "100", "99", 300), (BBB, "50", "49.50", 600), (CCC, "10", "9.90", 3000)):
        verdict = r.review(buy(sid, qty=qty, limit=limit, stop=stop))
        assert type(verdict) is Approval and verdict.verdict == "APPROVED", sid
    verdict = r.review(buy(AAA, qty=1500, limit="20", stop="19.80"))
    assert type(verdict) is Vetoed and codes(verdict) == {"INDUSTRY_CAP"}
    assert "one SI2601 industry (Aerospace/Defense) may hold at most 90000.00 USD" in verdict.reasons[0].text
    cap = checked(r)["industry_share"]
    assert (D(cap["limit"]), D(cap["in_industry"]), cap["industry"], cap["allows"]) == (
        D("90000"), D("90000"), "Aerospace/Defense", 0)
    assert SECTION_7_INDUSTRY_SHARE == D("0.30")


def test_the_industry_cap_counts_holdings_working_entries_and_this_closes_approvals(tmp_path: Path) -> None:
    """PAPER, $300,000 of equity ($240,000 cash, 300 LHX at $100 and 600 BBB at $50, both Aerospace/Defense) and a
    working entry for 1,000 CCC at a $10 limit in the industry too: $70,000 of the $90,000. A BUY of 1,500 AAA at a $20
    limit gets the $20,000 left: 1,000 shares, the industry cap binding (the position cap would allow 1,500 and the
    planned loss more). Another industry is not counted: as Semiconductors, AAA gets its 1,500."""
    exposure = flat("240000", holdings={SID: 300, BBB: 600}, working={CCC: (entry_order(CCC, 1000, "10"),)})
    r = paper(tmp_path, exposure, DEFENSE)
    verdict = r.review(buy(AAA, qty=1500, limit="20", stop="19.90"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [1000, 1000]
    assert codes(verdict) == {"INDUSTRY_CAP"}
    cap = checked(r)["industry_share"]
    assert (D(cap["in_industry"]), D(cap["equity"]), cap["unknown"], cap["allows"]) == (D("70000"), D("300000"), [],
                                                                                          1000)
    assert checked(r)["max_position_usd"]["allows"] == 1500
    other = paper(tmp_path, exposure, {**DEFENSE, AAA: "Semiconductors"})
    verdict = other.review(buy(AAA, qty=1500, limit="20", stop="19.90"))
    assert type(verdict) is Approval and verdict.verdict == "APPROVED"
    assert D(checked(other)["industry_share"]["in_industry"]) == D("0")
    approved = paper(tmp_path, flat("300000"), DEFENSE)  # an approval at this close counts as if filled
    assert type(approved.review(buy(SID, qty=300, limit="100", stop="99"))) is Approval
    approved.review(buy(AAA, qty=1500, limit="20", stop="19.90"))
    assert D(checked(approved)["industry_share"]["in_industry"]) == D("30000")


def test_the_industry_cap_is_a_share_of_equity_not_of_configured_capital(tmp_path: Path) -> None:
    """Juno's S12-P04 review, MF-4 (M11). Requirements §7 says "of equity": after a drawdown the cap shrinks, as the
    position cap's does. PAPER at $250,000 of equity, not the configured $300,000: $190,000 of cash, 600 BBB at $50 and
    3,000 CCC at $10, $60,000 in Aerospace/Defense. The cap is 30% of $250,000, $75,000, so a BUY of 5,000 AAA at $20
    gets the $15,000 left: 750 shares, the industry cap binding. The position cap allows 1,250 (10% of the equity);
    a cap on the configured capital ($90,000) would have left that to bind."""
    r = paper(tmp_path, flat("190000", holdings={BBB: 600, CCC: 3000}), DEFENSE)
    verdict = r.review(buy(AAA, qty=5000, limit="20", stop="19.95"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [750, 750]
    assert codes(verdict) == {"INDUSTRY_CAP"}
    cap = checked(r)["industry_share"]
    assert (D(cap["equity"]), D(cap["limit"]), D(cap["in_industry"]), cap["allows"]) == (
        D("250000"), D("75000"), D("60000"), 750)
    assert checked(r)["max_position_usd"]["allows"] == 1250


def test_the_entrys_own_holding_counts_in_its_industry(tmp_path: Path) -> None:
    """Juno's S12-P04 review, MF-4 (M12). PAPER, $300,000 of equity: $215,000 of cash, 150 LHX ($15,000) and $70,000
    more in its industry (600 BBB, 4,000 CCC). A BUY of 300 more LHX at $100 has $5,000 of the $90,000 left: 50
    shares, the industry cap binding. The position cap allows 150 ($15,000 of LHX's $30,000 left); leaving LHX's own
    holding out of its industry would have approved those and ended the industry at $100,000.
    2026-11-18 (Juno's S12-P06 review, P1-1): a BUY of a held security is now ALREADY_HELD (no adds), added after
    sizing, so the record still shows the industry check counting LHX's own holding."""
    r = paper(tmp_path, flat("215000", holdings={SID: 150, BBB: 600, CCC: 4000}), DEFENSE)
    verdict = r.review(buy(SID, qty=300, limit="100", stop="99"))
    assert type(verdict) is Vetoed and codes(verdict) == {"ALREADY_HELD"}
    cap = checked(r)["industry_share"]
    assert (D(cap["limit"]), D(cap["in_industry"]), cap["allows"]) == (D("90000"), D("85000"), 50)
    assert checked(r)["max_position_usd"]["allows"] == 150


def test_a_holding_of_unknown_industry_counts_toward_the_entrys(tmp_path: Path) -> None:
    """Ambiguity fails closed: a holding whose contract names no industry may be in the entry's own, so it is counted
    there (the worst case) and named in the record. With 600 BBB ($30,000) of unknown industry and 300 LHX in the
    entry's, AAA gets $30,000 of the $90,000: the industry cap allows 1,500."""
    exposure = flat("240000", holdings={SID: 300, BBB: 600})
    r = paper(tmp_path, exposure, {**DEFENSE, BBB: None})
    r.review(buy(AAA, qty=3000, limit="20", stop="19.95"))
    cap = checked(r)["industry_share"]
    assert (D(cap["in_industry"]), cap["unknown"], cap["allows"]) == (D("60000"), [BBB], 1500)
    broken = paper(tmp_path, exposure, {**DEFENSE, BBB: "  "})  # a blank label is unknown too
    broken.review(buy(AAA, qty=3000, limit="20", stop="19.95"))
    assert checked(broken)["industry_share"]["unknown"] == [BBB]


def test_a_holding_whose_contract_cannot_be_read_counts_as_unknown(tmp_path: Path) -> None:
    class Flaky:
        """Answers the entry's contract, and fails for the holding's."""

        def contract(self, security_id: str) -> Contract | None:
            if security_id == BBB:
                raise ConnectionError("no gateway")
            return industries(DEFENSE).contract(security_id)

    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), contracts=Flaky(),
             exposure=Fixed(flat("270000", holdings={BBB: 600})))
    r.review(buy(AAA, qty=5000, limit="20", stop="19.95"))
    cap = checked(r)["industry_share"]
    assert (D(cap["in_industry"]), cap["unknown"], cap["allows"]) == (D("30000"), [BBB], 3000)


def test_an_entry_of_unknown_industry_is_vetoed_in_paper_only(tmp_path: Path) -> None:
    """PAPER cannot check the cap for an entry whose contract names no industry: a veto. A paper-shaped backtest
    vetoes it too. LIVE (D18 has no industry limit, "n/a (2 positions)") and a backtest of the $300 test read no
    industry and approve it."""
    for mode in ("PAPER", "BACKTEST"):
        r = paper(tmp_path, flat("300000"), {**DEFENSE, AAA: None}, mode)
        verdict = r.review(buy(AAA, qty=10, limit="20", stop="19.50"))
        assert type(verdict) is Vetoed and codes(verdict) == {"INDUSTRY_UNKNOWN"}, mode
        assert last_review(r)["checks"] == []
    unlabelled = KnownContracts.of(Contract(s, "STK", "USD", s.split(":")[0], n) for n, s in enumerate((AAA,), 1))
    d18 = risk(tmp_path, mode="LIVE", limits=LIVE_LIMITS, account=Account(LIVE_ACCOUNT), allow_list=(LIVE_ACCOUNT,),
               exposure=Fixed(flat("300")), contracts=unlabelled)
    verdict = d18.review(buy(AAA, qty=10, limit="20", stop="19.50"))
    assert type(verdict) is Approval and "industry_share" not in checked(d18)
    model = risk(tmp_path, limits=LIVE_LIMITS, exposure=Fixed(flat("300")), contracts=unlabelled)
    assert type(model.review(buy(AAA, qty=10, limit="20", stop="19.50"))) is Approval
    assert "industry_share" not in checked(model)


def test_industries_are_read_once_per_close(tmp_path: Path) -> None:
    """The contract source is read for the entry on every review (the contract vetoes) and for a holding once per
    close; a new close reads again."""
    reads: list[str] = []

    class Counting:
        def contract(self, security_id: str) -> Contract | None:
            reads.append(security_id)
            return industries(DEFENSE).contract(security_id)

    clock = clock_at(FRIDAY)
    exposure = Fixed(flat("270000", holdings={BBB: 600}))
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), contracts=Counting(),
             exposure=exposure, clock=clock)
    r.review(buy(AAA, qty=10, limit="20", stop="19.50"))
    r.review(buy(CCC, qty=10, limit="10", stop="9.50"))
    assert reads == [AAA, BBB, CCC]


def test_one_close_groups_a_security_one_way(tmp_path: Path) -> None:
    """A label that changes between two reads at one close (a source that answers differently) never groups the
    security two ways at that close: the first read wins until the next close. BBB is held ($15,000) and read as
    Aerospace/Defense for AAA's review; a BUY of BBB itself reads it as Semiconductors, and CCC's review still counts
    BBB, with this close's approval of 10 AAA ($200), in Aerospace/Defense. 2026-11-18 (Juno's S12-P06 review, P1-1):
    the BUY of the held BBB is ALREADY_HELD (no adds), after its review read the label and sized it, so it adds no
    approval of its own ($500 before)."""
    answers = {BBB: iter(["Aerospace/Defense", "Semiconductors", "Semiconductors"])}

    class Shifting:
        def contract(self, security_id: str) -> Contract | None:
            label = next(answers[security_id]) if security_id in answers else DEFENSE[security_id]
            return Contract(security_id, "STK", "USD", security_id.split(":")[0], industry=label)

    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), contracts=Shifting(),
             exposure=Fixed(flat("285000", holdings={BBB: 300})))
    assert type(r.review(buy(AAA, qty=10, limit="20", stop="19.50"))) is Approval
    assert D(checked(r)["industry_share"]["in_industry"]) == D("15000")
    assert codes(r.review(buy(BBB, qty=10, limit="50", stop="49.50"))) == {"ALREADY_HELD"}
    assert checked(r)["industry_share"]["industry"] == "Aerospace/Defense"
    r.review(buy(CCC, qty=10, limit="10", stop="9.50"))
    assert D(checked(r)["industry_share"]["in_industry"]) == D("15000") + 10 * D("20")
