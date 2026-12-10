"""S12-P03: position sizing at the stop, net of costs (requirements §7, RK-2; D18 in LIVE; ADR-012 rule 4).

Every known answer here was worked by hand under IBKR Pro Fixed ($0.005 a share, at least $1.00 an order; SEC and
CAT fees on sales, FINRA's TAF outside its fee holiday) with 10 bps slippage a side and the S12-P03 floor of half a
tick. Risk charges the $1 minimum always, never capped at 1% of the value: which of the two wins under $100 of value
is UNVERIFIED, and risk plans with the costlier reading (Juno's S12-P03 review, P1-1; ``costs.minimum_always``). The
sessions are in September 2026, outside the TAF holiday. With the costs counted per share at the answer, the size is

    shares = floor(risk budget / (entry - stop + costs per share)),

then the smallest of that, the position cap, the total and the count wins (``Risk._size``; risk computes it exactly,
with a search over quantities, because the $1 minimum makes the costs per share fall as the size grows).

Also here: PAPER's planned loss against 0.5% of the account's equity (Juno's S12-P02 review, N4), the cost share and
the gap loss reported beside the planned loss (Remy's S11-P08 finding 2; S12-P03 task 3), and the half-tick floor and
the stop slippage of the cost model (S11-P08 finding 3). Nothing connects to anything.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import itertools
import shutil
from dataclasses import fields, replace
from decimal import ROUND_DOWN, ROUND_HALF_UP
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from test_risk_engine import (AAA, BBB, CCC, DAY, HISTORY, LIVE_LIMITS, LOADED, PAPER_LIMITS, SESSIONS, SID, US,
                              Account, Fixed, buy as buy_with, checked, clock_at, codes, flat, risk, store)
from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.costs import Schedule, cost, minimum_always, tick, with_slippage
from velocity.engine.fills import Kind, Side
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SimExecutor
from velocity.orchestrator import Action, Leg, Proposal, Reason
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.ceiling import D18
from velocity.risk.limits import Limits
from velocity.risk.stub import ApproveAllRisk

ROOT = Path(__file__).resolve().parents[2]


def limit_buy(sid: str, limit: str, stop: str, qty: int = 1000) -> Proposal:
    return Proposal(f"s{sid}-{limit}-{stop}-{qty}", DAY, sid, Action.BUY, (Reason("TEST", "test"),), legs=(
        Leg("entry", Side.BUY, Kind.LIMIT, qty, limit=D(limit)),
        Leg("protective", Side.SELL, Kind.STOP, qty, stop=D(stop))))


def live(tmp_path: Path, **kw: Any) -> Any:
    """Risk in LIVE at the D18 ceiling with $300 flat (connected-mode wiring of test_risk_engine)."""
    return risk(tmp_path, mode="LIVE", limits=LIVE_LIMITS, account=Account("U0000001"), allow_list=("U0000001",),
                exposure=Fixed(flat("300")), **kw)


# --------------------------------------------------------------------------- the formula, worked by hand (D18)


@pytest.mark.parametrize("sid, limit, stop, formula, shares, planned, costs, share, binding", [
    # $20, stop $19.50: 5 shares cost $1.10 to buy (commission $1.00, slippage $0.10) and $1.10 to sell (the $1.00
    # minimum, not 1% of $97.40; slippage $0.10): $2.20, $0.44 a share. 5 / (0.50 + 0.44) = 5.32 -> 5. (Under the
    # 1% reading the sale paid $0.97: $4.67 planned. 2026-11-12, Juno's S12-P03 review, P1-1.)
    (AAA, "20", "19.50", 5, 5, "4.70", "2.20", "0.4681", {"PLANNED_LOSS"}),
    # $50, stop $49: the $1 minimum on both sides. 2 shares: buy $1.00 + $0.10, sell $1.00 + $0.10: $2.20, $1.10 a
    # share. 5 / (1.00 + 1.10) = 2.38 -> 2 ($100). 3 shares would plan $5.30. (Was $4.18, the sale at $0.98.)
    (BBB, "50", "49", 2, 2, "4.20", "2.20", "0.5238", {"PLANNED_LOSS"}),
    # $10, stop $9.50 (Juno's P1-1 case): 5 shares: buy $1.00 + $0.05, sell $1.00 + $0.05 = $2.10, $0.42 a share.
    # 5 / (0.50 + 0.42) = 5.43 -> 5; 6 would plan $5.12. Under the 1% reading 7 shares planned exactly $5.00, and
    # lose $5.64 if IBKR charges the minimum.
    (CCC, "10", "9.50", 5, 5, "4.60", "2.10", "0.4565", {"PLANNED_LOSS"}),
    # $10, stop $9.83 (Juno's S12-P02 M1 case): 15 shares cost $1.15 + $1.16 = $2.31, $0.154 a share.
    # 5 / (0.17 + 0.154) = 15.43 -> 15, and the $150 cap allows 15 too: both bind. 16 would plan $5.05.
    (CCC, "10", "9.83", 15, 15, "4.86", "2.31", "0.4753", {"POSITION_CAP", "PLANNED_LOSS"}),
    # $10, stop $9.95: 5 / (0.05 + 0.154) = 24.5 -> 24, but the $150 cap allows 15: the smaller wins. The costs are
    # then 75% of the $3.06 planned loss (Remy's finding 2).
    (CCC, "10", "9.95", 24, 15, "3.06", "2.31", "0.7549", {"POSITION_CAP"}),
])
def test_the_sizing_formula_known_answers_at_d18(tmp_path: Path, sid: str, limit: str, stop: str, formula: int,
                                                 shares: int, planned: str, costs: str, share: str,
                                                 binding: set[str]) -> None:
    per_share = D(costs) / shares
    assert int(D(5) / (D(limit) - D(stop) + per_share)) == formula  # the formula, at the answer's costs
    assert min(formula, int(D(150) / D(limit))) == shares  # then the smaller of it and the $150 cap
    r = live(tmp_path)
    verdict = r.review(limit_buy(sid, limit, stop))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [shares, shares]
    assert codes(verdict) == binding
    loss = checked(r)["planned_loss_per_trade_usd"]
    assert (D(loss["planned_loss"]), D(loss["costs"]), D(loss["cost_share"])) == (D(planned), D(costs), D(share))
    if "PLANNED_LOSS" in binding:
        assert loss["allows"] == shares
    assert D(loss["limit"]) == D(loss["configured"]) == D("5") and loss["equity_limit"] is None  # LIVE: no equity share


def test_risk_plans_with_the_1_dollar_minimum_always_charged(tmp_path: Path) -> None:
    """Juno's S12-P03 review, P1-1: which of IBKR's "at least USD 1.00" and "at most 1% of the trade value" wins
    under $100 of value is UNVERIFIED, and the cap is enforced in code, so ambiguity fails closed. LIVE, $300 flat,
    $10.00 limit, $9.50 stop: 7 shares planned exactly $5.00 under the 1% reading (buy $0.70 + $0.07, sell $0.66 +
    $0.07), and lose $5.64 if IBKR charges the minimum. Risk now gives 5 ($4.60). The simulator keeps the 1% reading,
    so risk is only ever stricter than the fills it plans for."""
    r = live(tmp_path)
    verdict = r.review(limit_buy(CCC, "10", "9.50"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [5, 5]
    assert D(checked(r)["planned_loss_per_trade_usd"]["planned_loss"]) == D("4.60")
    assert r.fees == replace(Schedule(), maximum_share_of_value=D("1"), minimum_floor=True)
    assert Schedule().maximum_share_of_value == D("0.01") and not Schedule().minimum_floor  # the simulator's reading
    seven = [cost(side, 7, px, DAY, schedule).total for schedule in (Schedule(), r.fees)
             for side, px in ((Side.BUY, D("10")), (Side.SELL, D("9.50")))]
    assert 7 * D("0.50") + sum(seven[:2]) == D("5.00") and 7 * D("0.50") + sum(seven[2:]) == D("5.64")
    assert minimum_always(Schedule(maximum_share_of_value=D("2"))).maximum_share_of_value == D("2")  # never cheaper


@pytest.mark.parametrize("sid, limit, stop, trail, shares, planned", [
    # $3.33, stop $0.33: 1 share buys for $1.01 (the $1.00 minimum; half a tick, $0.005, rounds up to a cent) and the
    # stop sells at $0.32967 (10 bps). Its commission was its value, $0.33, so 1 share planned $3.00 + $1.01 + $0.33 =
    # $4.34 and was approved; with the $1 minimum it is $5.01, and no share fits: a veto.
    (AAA, "3.33", "0.33", None, 0, "0"),
    # $0.50, stop $0.10: 8 shares planned $3.20 + $1.00 + $0.80 (100% of the sale's $0.7992) = $5.00 and were
    # approved, and lose $5.20 with the $1 minimum. 7 plan $2.80 + $1.00 + $1.00 = $4.80.
    (AAA, "0.50", "0.10", None, 7, "4.80"),
    # A trailing stop of $10 started at CCC's $10 close sells at $0: a commission of 100% of nothing. 1 share planned
    # $3.33 + $1.01 = $4.34; with the $1 minimum it is $5.34, a veto. (A cap of 1,000,000x the value would miss this.)
    (CCC, "3.33", None, "10", 0, "0"),
])
def test_risk_charges_the_1_dollar_minimum_on_an_order_worth_under_1_dollar(tmp_path: Path, sid: str, limit: str,
                                                                            stop: str | None, trail: str | None,
                                                                            shares: int, planned: str) -> None:
    """Juno's S12-P03 round-2 review, R2-1: under ``minimum_always`` the commission was capped at 100% of the value, so
    a stop's sale worth under $1 paid its value, not the $1 minimum, and risk planned up to $5.88 in LIVE's $5. The
    minimum now floors the commission after the cap. The simulator's reading is unchanged (the 1% maximum wins)."""
    sales = [cost(Side.SELL, 1, px, DAY, schedule, stop=True).commission
             for schedule in (minimum_always(Schedule()), Schedule()) for px in (D("0.33"), D("0"))]
    assert sales == [D("1.00"), D("1.00"), D("0.00"), D("0.00")]  # risk's reading, then the simulator's
    r = live(tmp_path)
    verdict = r.review(buy_with(sid, 1000, limit=limit, stop=stop, trail=trail))
    q = verdict.legs[0].quantity if isinstance(verdict, Approval) else 0
    assert q == shares and codes(verdict) == {"PLANNED_LOSS"}
    assert D(checked(r)["planned_loss_per_trade_usd"]["planned_loss"]) == D(planned)


def test_a_veto_records_no_cost_share(tmp_path: Path) -> None:
    """$151 a share is above the $150 cap: no share fits, so there is no planned loss to compare the costs with."""
    r = live(tmp_path)
    verdict = r.review(limit_buy(AAA, "151", "150"))
    assert type(verdict) is Vetoed and codes(verdict) == {"POSITION_CAP"}
    loss = checked(r)["planned_loss_per_trade_usd"]
    assert (D(loss["planned_loss"]), D(loss["costs"]), loss["cost_share"]) == (D("0"), D("0"), None)


# --------------------------------------------------------------------------- acceptance: $150 and $5 in LIVE


def _cents(x: D) -> D:
    return x.quantize(D("0.01"), ROUND_HALF_UP)


def _side(buy: bool, q: int, px: D) -> D:
    """My own IBKR Fixed model from the published rules (not velocity.engine.costs): one side's costs, September,
    under the costlier reading of the minimum, $1.00 or $0.005 a share with no 1% cap (Juno's S12-P03 review, P1-1:
    the 1% reading was this model's own, so it could not see a planned loss above $5 under the other one). A planned
    loss within $5 here is within $5 under either reading."""
    shift = max(px * D("0.001"), (D("0.01") if px >= 1 else D("0.0001")) / 2)
    worse = px + shift if buy else px - shift
    commission = _cents(max(D("1.00"), D("0.005") * q))
    fees = D("0.000003") * q + (D(0) if buy else D("0.0000206") * q * worse + min(D("0.000166") * q, D("8.30")))
    return commission + _cents(fees) + _cents(shift * q)


def _planned(q: int, px: D, stop: D) -> D:
    return q * (px - stop) + _side(True, q, px) + _side(False, q, stop)


@pytest.mark.parametrize("price", ["4.80", "5", "9.99", "10", "20", "49.99", "50", "100", "149.99", "151"])
def test_a_300_live_account_never_gets_a_position_above_150_or_a_planned_loss_above_5(tmp_path: Path,
                                                                                         price: str) -> None:
    """Acceptance (S12-P03): LIVE, $300 flat, limit entries, 7 stop distances and 3 proposed sizes per price. Each
    approval holds at most $150 and plans to lose at most $5 by my own cost model with the $1 minimum always charged,
    and is the largest such size: one more share would break one of the two (or the proposal)."""
    px, bars = D(price), store()  # one read-only store; a fresh risk engine (and ledger) per review
    for distance in ("0.005", "0.01", "0.02", "0.03", "0.05", "0.08", "0.15"):
        stop = (px * (1 - D(distance))).quantize(D("0.01"), ROUND_DOWN)
        for proposed in (1, 10, 1000):
            verdict = live(tmp_path, bars=bars).review(limit_buy(AAA, price, str(stop), proposed))
            q = verdict.legs[0].quantity if isinstance(verdict, Approval) else 0
            assert q * px <= 150 and (q == 0 or _planned(q, px, stop) <= 5), (price, distance, proposed)
            more = q + 1
            assert more > proposed or more * px > 150 or _planned(more, px, stop) > 5, (price, distance, proposed)


# --------------------------------------------------------------------------- N4: PAPER's planned loss and equity


def test_paper_plans_at_most_half_a_percent_of_the_accounts_equity(tmp_path: Path) -> None:
    """Juno's S12-P02 review, N4. PAPER inside §7 on $300,000 ($1,500 a trade), but the account holds $100,000:
    0.5% of it is $500. $100, stop $95: 95 shares plan $495.73 (475 + buy $10.50 + sell $10.23); 96 would plan
    $500.92. The position cap (10% of $100,000) would allow 100. A backtest of the same paper-shaped limits gives 95
    too (Juno's S12-P03 review, P2-2: until 2026-11-12 BACKTEST gave 100, so the replay of a paper day disagreed)."""
    paper = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account("DU0000001"),
                 exposure=Fixed(flat("100000")))
    verdict = paper.review(limit_buy(SID, "100", "95"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [95, 95]
    assert codes(verdict) == {"PLANNED_LOSS"} and "0.5% of the account's equity 100000" in verdict.reasons[0].text
    loss = checked(paper)["planned_loss_per_trade_usd"]
    assert (D(loss["limit"]), D(loss["configured"]), D(loss["equity_limit"])) == (D("500"), D("1500"), D("500"))
    assert (D(loss["planned_loss"]), loss["allows"]) == (D("495.73"), 95)
    for mode in ("DEV", "BACKTEST"):
        simulated = risk(tmp_path, mode=mode, limits=PAPER_LIMITS, exposure=Fixed(flat("100000")))
        replayed = simulated.review(limit_buy(SID, "100", "95"))
        assert replayed.legs == verdict.legs and "0.5% of the simulated equity 100000" in replayed.reasons[0].text
        assert checked(simulated)["planned_loss_per_trade_usd"] == loss


TIGHT_D18 = Limits(D("300"), D("150"), D("0.50"), D("1.50"), D("15"), D("50"), 2)  # a tighter $300 test


@pytest.mark.parametrize("limits, applies", [
    (PAPER_LIMITS, True),  # $1,500 of $300,000: 0.5%, paper-shaped
    (Limits(D("300000"), D("30000"), D("0.10"), D("1501"), D("6000"), D("30000"), 8), False),  # above 0.5%
    (LIVE_LIMITS, False),  # D18: $5 of $300 is 1.67%
    (TIGHT_D18, False),  # inside D18 though under 0.5%: a model of the $300 test, where the $5 (or $1.50) is absolute
])
def test_a_backtest_applies_the_equity_share_only_to_paper_shaped_limits(tmp_path: Path, limits: Limits,
                                                                          applies: bool) -> None:
    """Juno's S12-P03 review, P2-2. After a 20% simulated drawdown (equity at 80% of the capital) a paper-shaped
    backtest plans at most 0.5% of the equity, as PAPER would; a model of the D18 test keeps its absolute limit, as
    LIVE does. ``paper_shaped`` is the rule."""
    from velocity.risk.limits import paper_shaped

    assert paper_shaped(limits) is applies
    equity = limits.total_capital_usd * D("0.8")
    r = risk(tmp_path, mode="BACKTEST", limits=limits, exposure=Fixed(flat(str(equity))))
    r.review(limit_buy(SID, "100", "95", qty=1))
    loss = checked(r)["planned_loss_per_trade_usd"]
    if applies:
        assert (D(loss["equity_limit"]), D(loss["limit"])) == (D("0.004") * limits.total_capital_usd,) * 2
    else:
        assert (loss["equity_limit"], D(loss["limit"])) == (None, limits.planned_loss_per_trade_usd)


def test_a_typo_in_paper_capital_cannot_scale_the_planned_loss(tmp_path: Path) -> None:
    """N4's case: total_capital_usd "3000000" for a $300,000 account passes §7 with a $15,000 planned loss. Risk now
    plans at most 0.5% of the real $300,000, $1,500: $100, stop $90, 146 shares plan $1,490.04 (147: $1,500.23).
    Before, the position cap (10% of equity, $30,000) set 300 shares, up to $3,000 lost at the stop."""
    typo = Limits(D("3000000"), D("300000"), D("0.10"), D("15000"), D("60000"), D("300000"), 8)
    r = risk(tmp_path, mode="PAPER", limits=typo, account=Account("DU0000001"), exposure=Fixed(flat("300000")))
    verdict = r.review(limit_buy(SID, "100", "90"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [146, 146]
    loss = checked(r)["planned_loss_per_trade_usd"]
    assert (D(loss["limit"]), D(loss["planned_loss"])) == (D("1500"), D("1490.04"))


def test_paper_equity_above_the_capital_keeps_the_configured_limit(tmp_path: Path) -> None:
    """The smaller wins: $400,000 of equity would allow $2,000, so the configured $1,500 stays, and the reason and
    record say so."""
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account("DU0000001"), exposure=Fixed(flat("400000")))
    r.review(limit_buy(SID, "100", "90", qty=1000))
    loss = checked(r)["planned_loss_per_trade_usd"]
    assert (D(loss["limit"]), D(loss["equity_limit"])) == (D("1500"), D("2000"))


INSIDE_D18 = Limits(D("300"), D("30"), D("0.10"), D("1.50"), D("6"), D("30"), 2)  # §7 on $300, inside every D18 cap


def test_paper_caps_limits_inside_d18_at_half_a_percent_of_the_accounts_equity(tmp_path: Path) -> None:
    """Juno's S12-P03 round-2 review, R2-2: PAPER gets the equity cap by its mode, not by the limits' shape. A paper
    contract inside requirements §7 on $300 and inside every D18 ceiling is not paper-shaped, yet PAPER still caps its
    planned loss at 0.5% of the account's equity: $200 gives $1.00 of the configured $1.50. A backtest of the same
    contract models the $300 test and keeps the $1.50 (docs/PARITY.md). Both veto: the $1 minimum on each side costs
    more than either limit. $10, stop $9.50: the position cap (10% of $200) would allow 2 shares."""
    from velocity.risk.limits import paper_shaped

    assert not paper_shaped(INSIDE_D18) and all(getattr(INSIDE_D18, k) <= v for k, v in D18.items())
    paper = risk(tmp_path, mode="PAPER", limits=INSIDE_D18, account=Account("DU0000001"), exposure=Fixed(flat("200")))
    verdict = paper.review(limit_buy(CCC, "10", "9.50"))
    assert type(verdict) is Vetoed and codes(verdict) == {"PLANNED_LOSS"}
    assert "at most 1.00 USD, 0.5% of the account's equity 200" in verdict.reasons[0].text
    loss, cap = checked(paper)["planned_loss_per_trade_usd"], checked(paper)["max_position_usd"]
    assert (D(loss["limit"]), D(loss["configured"]), D(loss["equity_limit"])) == (D("1.00"), D("1.50"), D("1.00"))
    assert (D(cap["limit"]), cap["allows"]) == (D("20"), 2)
    replayed = risk(tmp_path, mode="BACKTEST", limits=INSIDE_D18, exposure=Fixed(flat("200")))
    assert type(replayed.review(limit_buy(CCC, "10", "9.50"))) is Vetoed
    loss = checked(replayed)["planned_loss_per_trade_usd"]
    assert (D(loss["limit"]), loss["equity_limit"]) == (D("1.50"), None)


# --------------------------------------------------------------------------- the gap loss, reported (task 3)


def gapped_store() -> BarStore:
    """AAA closes at $20.00 every session but opens 10% lower, at $18.00, on the second one of September. Its history
    starts on 2026-08-03 (``HISTORY``), so the BUY has the 21 whole sessions the spread rule needs (S13-P07 F2): the
    gap report reads one step between each pair of the 25 bars to DAY, 24."""
    s = BarStore()
    s.add(make_bar(AAA, "AAA", d, "18" if d == SESSIONS[1] else "20", "20", "18" if d == SESSIONS[1] else "20", "20",
                   10**6, "test", LOADED) for d in HISTORY)
    return s


def test_the_gap_loss_is_reported_next_to_the_planned_loss(tmp_path: Path) -> None:
    """Task 3: a gap through the stop is not capped. AAA's worst fall from a close to the next open in the year to
    the decision is -10%. Opening that far below the $19.50 stop fills at $17.55: 5 shares lose 5 x $2.45 = $12.25,
    plus $1.10 to buy and $1.09 to sell (the $1.00 minimum; slippage $0.09): $14.44, beside the $4.70 planned (both
    with the minimum always charged, P1-1: they were $14.32 and $4.67 under the 1% reading). It is a report: the
    verdict is the same as without the gap."""
    gapped = live(tmp_path, bars=gapped_store())
    verdict = gapped.review(limit_buy(AAA, "20", "19.50"))
    loss = checked(gapped)["planned_loss_per_trade_usd"]
    assert (D(loss["planned_loss"]), D(loss["worst_gap"]), loss["gaps_read"]) == (D("4.70"), D("-0.1"), 24)
    assert (D(loss["gap_fill"]), D(loss["gap_loss"])) == (D("17.55"), D("14.44"))
    plain = live(tmp_path)
    assert plain.review(limit_buy(AAA, "20", "19.50")).legs == verdict.legs  # unchanged by the report
    loss = checked(plain)["planned_loss_per_trade_usd"]
    assert (D(loss["worst_gap"]), D(loss["gap_fill"]), D(loss["gap_loss"])) == (D("0"), D("19.50"), D("4.70"))


def test_a_veto_still_records_the_gap_and_no_history_reports_none(tmp_path: Path) -> None:
    gapped = live(tmp_path, bars=gapped_store())
    assert type(gapped.review(limit_buy(AAA, "151", "150"))) is Vetoed
    loss = checked(gapped)["planned_loss_per_trade_usd"]
    assert (D(loss["worst_gap"]), D(loss["gap_loss"])) == (D("-0.1"), D("0"))  # no shares, the stock's gap kept
    single = BarStore()
    single.add([make_bar(AAA, "AAA", DAY, "20", "20", "20", "20", 10**6, "test", LOADED)])
    alone = live(tmp_path, bars=single)
    # S13-P07 F2: a single bar is no whole spread window, so such a BUY is SPREAD_UNKNOWN before it is sized and the
    # planned-loss record (with its gap report) is never made; the report's answer for fewer than two bars stands
    assert codes(alone.review(limit_buy(AAA, "20", "19.50"))) == {"SPREAD_UNKNOWN"}
    assert alone._worst_gap(AAA, DAY) == (None, 0)


def test_a_market_that_cannot_be_read_for_the_gap_changes_no_verdict(tmp_path: Path) -> None:
    """A LIMIT entry with its stop is sized (5 shares) when the year of bars the gap report reads cannot be read; the
    report then says it has nothing, rather than failing the review. 2026-11-18 (S12-P06): the entry's own newest
    bar must be read (a market that cannot be read at all is ``STALE_BARS``), so only the long read fails here."""
    class LongReadsDown:
        def __init__(self) -> None:
            self.inner = store()

        def bars(self, security_id: str, start: dt.date, end: dt.date, as_of: Any) -> list[Any]:
            if (end - start).days > 31:  # the gap report's year; the 31-day newest close still reads
                raise OSError("the bar store is unreadable")
            return self.inner.bars(security_id, start, end, as_of)

    r = live(tmp_path, bars=LongReadsDown())
    verdict = r.review(limit_buy(AAA, "20", "19.50"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [5, 5]
    loss = checked(r)["planned_loss_per_trade_usd"]
    assert (loss["worst_gap"], loss["gaps_read"], loss["gap_loss"]) == (None, 0, None)


# --------------------------------------------------------------------------- the cost model: floor, stop slippage


@pytest.mark.parametrize("price, shift", [
    ("2.00", "0.005"),   # 10 bps is $0.002: the half-tick floor lifts it to $0.005
    ("4.99", "0.005"),   # $0.00499 < $0.005
    ("5.00", "0.005"),   # equal: the crossover
    ("5.01", "0.00501"),  # 10 bps wins from here up
    ("100", "0.10"),
    ("0.50", "0.0005"),  # under $1 the tick is $0.0001: half is $0.00005, under 10 bps
    ("0.02", "0.00005"),  # where the sub-dollar half tick binds
])
def test_slippage_is_at_least_half_a_tick_a_side(price: str, shift: str) -> None:
    assert with_slippage(Side.BUY, D(price)) == D(price) + D(shift)
    assert with_slippage(Side.SELL, D(price)) == D(price) - D(shift)


def test_the_tick_follows_rule_612_and_a_sale_never_prices_below_zero() -> None:
    assert (tick(D("1.00")), tick(D("0.9999")), tick(D("250"))) == (D("0.01"), D("0.0001"), D("0.01"))
    assert with_slippage(Side.SELL, D("0")) == D("0")
    free = Schedule(slippage_bps=D("0"), stop_slippage_bps=D("0"), min_slippage_ticks=D("0"))
    assert with_slippage(Side.BUY, D("2"), free) == D("2") == with_slippage(Side.SELL, D("2"), free, stop=True)


def test_a_stop_fill_pays_the_stop_slippage() -> None:
    """Finding 3: a separate stop-slippage setting. 100 shares at $20.00: a stop's fill at 50 bps pays $0.10 a share,
    $10.00; any other fill pays the 10 bps, $2.00. Both default to 10 bps (the knob's value until S17)."""
    wide = Schedule(stop_slippage_bps=D("50"))
    assert cost(Side.SELL, 100, D("20"), DAY, wide, stop=True).slippage == D("10.00")
    assert cost(Side.SELL, 100, D("20"), DAY, wide).slippage == D("2.00")
    assert cost(Side.BUY, 100, D("20"), DAY, wide, stop=True).price == D("20.10")  # a buy stop too
    assert Schedule().stop_slippage_bps == Schedule().slippage_bps == D("10")
    doubled = Schedule(slippage_bps=D("20"))  # a 2x slippage run: a stop never pays less than an ordinary fill
    assert cost(Side.SELL, 100, D("20"), DAY, doubled, stop=True).slippage == D("4.00")


def test_a_leak_in_the_gap_read_stops_the_review_rather_than_reading_as_no_gap(tmp_path: Path) -> None:
    """Master prompt §19: a leak invalidates the run. The view's LookAheadError passes through the gap report, while
    data that cannot be read only empties it (above)."""
    from velocity.engine.view import LookAheadError

    inner = store()

    class Leaky:
        def bars(self, security_id: str, start: dt.date, end: dt.date, as_of: Any) -> list[Any]:
            if end - start > dt.timedelta(days=31):  # only the gap report's year-long read
                raise LookAheadError("the store returned an unclosed session")
            return inner.bars(security_id, start, end, as_of)

    with pytest.raises(LookAheadError):
        live(tmp_path, bars=Leaky()).review(limit_buy(AAA, "20", "19.50"))


def test_the_studies_keep_their_registered_flat_slippage() -> None:
    """The controls price as pre-registered (10 bps a side, no floor; docs/PARITY.md): a re-run of S08-P01 or a VH
    study is unchanged by S12-P03 until its pre-registration records the floor."""
    import inspect

    from velocity.studies import baselines
    assert baselines.REGISTERED == Schedule(min_slippage_ticks=D("0"))
    assert inspect.signature(baselines.control).parameters["schedule"].default is baselines.REGISTERED
    assert with_slippage(Side.BUY, D("2.00"), baselines.REGISTERED) == D("2.002")
    source = (ROOT / "scripts" / "run_vh_studies.py").read_text(encoding="utf-8")
    assert 'Schedule(slippage_bps=slip, min_slippage_ticks=Decimal("0"))' in source


def test_risk_prices_the_stop_at_the_stop_slippage(tmp_path: Path) -> None:
    """$20, stop $19.50, stop slippage 50 bps: selling 5 at the stop pays $0.0975 a share ($0.49) and the $1.00
    minimum, so 5 shares plan $5.09. 4 shares plan $2.00 + $1.08 to buy + $1.39 to sell = $4.47: 4, not 5 (at 10 bps,
    5 plan $4.70). Under the 1% reading these were $5.06 and $4.05 (P1-1, 2026-11-12)."""
    r = live(tmp_path, fees=Schedule(stop_slippage_bps=D("50")))
    verdict = r.review(limit_buy(AAA, "20", "19.50"))
    assert [g.quantity for g in verdict.legs] == [4, 4]
    assert D(checked(r)["planned_loss_per_trade_usd"]["planned_loss"]) == D("4.47")


@pytest.mark.parametrize("guard", [
    Leg("protective", Side.SELL, Kind.STOP, 15, stop=D("9.83")),
    # entry.v1's own protective stop is a trail (3 x ATR), and risk prices every stop's sale at the stop slippage:
    # $0.17 under the $10.00 close is $9.83 too (Juno's S12-P03 review, P3-4, mutant M19)
    Leg("protective", Side.SELL, Kind.TRAILING_STOP, 15, trail=D("0.17")),
], ids=["stop", "trailing stop"])
def test_the_simulator_books_a_stop_fill_at_the_stop_slippage(guard: Leg) -> None:
    """15 shares bought at the $10.00 open (10 bps: $0.15 of slippage) and stopped out at $9.83 the next day, the low
    trading through it. At the default 10 bps the stop's fill pays $0.00983 a share, $0.15: $0.30 in all. At a 50 bps
    stop slippage it pays $0.04915 a share, $0.74: $0.89 in all."""
    days = MarketCalendar("XNYS").sessions(dt.date(2026, 9, 1), dt.date(2026, 9, 30))[:3]
    bars = BarStore()
    rows = [("10", "10.1", "9.9", "10"), ("10", "10.1", "9.9", "10"), ("9.90", "9.95", "9.60", "9.65")]
    bars.add(make_bar(SID, "LHX", d, o, h, lo, c, 10**6, "test", LOADED) for d, (o, h, lo, c) in zip(days, rows))
    paid = {}
    for name, schedule in (("default", Schedule()), ("wide", Schedule(stop_slippage_bps=D("50")))):
        ex = SimExecutor(Portfolio(cash=D("300")), schedule, store=bars, mode="BACKTEST")
        buy = Proposal("b1", days[0], SID, Action.BUY, (Reason("TEST", "test"),), legs=(
            Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 15), guard))
        ex.submit([ApproveAllRisk("BACKTEST").review(buy)], days[0])
        ex.on_open(days[1])
        ex.on_close(days[1])
        sold = ex.on_open(days[2])
        assert [(f.side, f.quantity, f.price, f.reason) for f in sold] == [(Side.SELL, 15, D("9.83"), "stop")]
        paid[name] = ex.portfolio.slippage_paid
    assert paid == {"default": D("0.30"), "wide": D("0.89")}


def test_risk_and_the_rules_read_the_stop_slippage_from_the_settings(tmp_path: Path, knob_constant) -> None:
    """The knob ``stop_slippage_bps`` is ``execution.stop_slippage_bps``: set only in knobs.toml (it may not differ by
    mode), read by ``Schedule.from_settings`` for risk and the entry rules alike."""
    from velocity.config.loader import ConfigError
    from velocity.engine.view import MarketView
    from velocity.ledger import AppendLog
    from velocity.orchestrator.entry import EntryRules
    from velocity.risk.engine import Risk

    knobs = {"stop_slippage_bps": "25"}
    cfg = _config_with(tmp_path, **knobs)
    settings = _load(cfg, tmp_path, knob_constant, **knobs)
    assert settings.get("execution", "stop_slippage_bps") == D("25") and Schedule.stop_slippage_bps == D("10")
    r = Risk.from_settings(settings, exposure=Fixed(flat()), market=MarketView(store(), clock_at(), vintage=LOADED),
                           contracts=US, ledger=AppendLog.open(tmp_path / "bt.jsonl"))
    assert EntryRules.from_settings(settings).fees == Schedule(stop_slippage_bps=D("25"))
    assert r.fees == minimum_always(Schedule(stop_slippage_bps=D("25")))  # risk: the minimum always charged (P1-1)
    mode_file = cfg / "backtest.toml"
    mode_file.write_text(mode_file.read_text(encoding="utf-8") + '\n[execution]\nstop_slippage_bps = "0"\n',
                         encoding="utf-8")
    with pytest.raises(ConfigError, match="execution.stop_slippage_bps may not differ by mode"):
        _load(cfg, tmp_path, knob_constant, **knobs)


# --------------------------------------------------------------------------- Juno's S12-P03 review, round 1


def _config_with(tmp_path: Path, **knobs: str) -> Path:
    """A copy of ``config/`` with knobs.toml values changed (each knob's committed value is "10")."""
    cfg = tmp_path / "config"
    shutil.copytree(ROOT / "config", cfg)
    text = (cfg / "knobs.toml").read_text(encoding="utf-8")
    for name, value in knobs.items():
        block = text.index(f"[knobs.{name}]")
        text = text[:block] + text[block:].replace('value = "10"', f'value = "{value}"', 1)
    (cfg / "knobs.toml").write_text(text, encoding="utf-8")
    return cfg


def _load(cfg: Path, tmp_path: Path, knob_constant: Any, **knobs: str) -> Any:
    """BACKTEST from ``cfg``, with each changed knob's code constant set as ``_config_with`` set the knob, as one
    commit changes both (ADR-002 rule 6, change of 2026-12-10: a start refuses them apart). The constants are set
    only while ``load()`` runs, so they are "10" again when a test builds risk or the rules: a reader of the constant
    fails it, not only a reader of the default bound at import (Juno's S14-P01 K1 review, F2)."""
    from velocity.config import load
    from velocity.config.loader import RECEIPT_KEY

    secrets = (lambda name: "fake-receipt-key-for-tests-only-0123456789" if name == RECEIPT_KEY else "fake-token")
    with contextlib.ExitStack() as constants:
        for name, value in knobs.items():
            constants.enter_context(knob_constant(name, D(value)))
        return load("BACKTEST", config_dir=cfg, local_path=tmp_path / "absent.toml", secrets=secrets)


@pytest.mark.parametrize("knobs, words", [
    # P3-5: a stop slippage below the slippage loaded, and config_loaded recorded 5 while every stop paid 10
    ({"stop_slippage_bps": "5"}, "stop_slippage_bps = 5 is below slippage_bps = 10"),
    ({"slippage_bps": "25"}, "stop_slippage_bps = 10 is below slippage_bps = 25"),
    # P3-4, mutant M22: the knob's 0-100 range
    ({"stop_slippage_bps": "101"}, r"execution.stop_slippage_bps: '101' is out of range \(0-100\)"),
])
def test_the_loader_refuses_a_stop_slippage_below_the_slippage_or_out_of_range(tmp_path: Path, knob_constant: Any,
                                                                                 knobs: dict[str, str],
                                                                                 words: str) -> None:
    from velocity.config.loader import ConfigError

    with pytest.raises(ConfigError, match=words):
        _load(_config_with(tmp_path, **knobs), tmp_path, knob_constant, **knobs)
    equal = {"slippage_bps": "25", "stop_slippage_bps": "25"}
    assert _load(_config_with(tmp_path / "equal", **equal), tmp_path, knob_constant,
                 **equal).get("execution", "stop_slippage_bps") == D("25")  # equal is allowed


class _Hold:
    """Proposes nothing: the run's checks before its first event are under test."""

    name = "hold"

    def decide(self, ctx: Any) -> list[Proposal]:
        return []


_runs = itertools.count(1)


def _run(tmp_path: Path, risk_fees: Schedule, booked: Schedule, wrap: Any = None) -> list[dict[str, object]]:
    from velocity.engine.clock import SimClock, timeline
    from velocity.engine.runner import SimExposure, run
    from velocity.engine.view import MarketView
    from velocity.ledger import AppendLog
    from velocity.risk.engine import Risk

    calendar = MarketCalendar("XNYS")
    bars, clock = store(), SimClock(calendar)
    view = MarketView(bars, clock, vintage=LOADED)
    executor = SimExecutor(Portfolio(cash=D("300")), booked, store=bars, mode="BACKTEST")
    ledger = AppendLog.open(tmp_path / f"run-{next(_runs)}.jsonl")
    risk_engine = Risk(mode="BACKTEST", limits=LIVE_LIMITS, risk_hash="c" * 64, exposure=SimExposure(executor, clock),
                       market=view, contracts=US, ledger=ledger, fees=risk_fees)
    risk_engine = wrap(risk_engine) if wrap else risk_engine
    return run(timeline(calendar, SESSIONS[0], SESSIONS[1]), clock, view, _Hold(), executor, risk_engine)


@pytest.mark.parametrize("name", [f.name for f in fields(Schedule) if not isinstance(f.default, bool)])
def test_run_refuses_a_risk_schedule_cheaper_than_the_simulators_in_any_field(tmp_path: Path, name: str) -> None:
    """Juno's S12-P03 review, P2-1: a sensitivity run that raises a cost on the simulator but builds risk with the
    default schedule sizes for 10 bps while it books 25 or 50, and a stop-out loses more than risk planned. Every
    field of the schedule raises a cost, so run() refuses risk's when any field is lower than the simulator's, here
    each in turn at twice risk's value (maximum_share_of_value at 2, above risk's 1 under minimum_always). The flag
    ``minimum_floor`` cannot be doubled, and a real risk engine always sets it: its direction is checked with
    ``cheaper_fields`` in the next test."""
    from velocity.engine.runner import SeamError

    priced = minimum_always(Schedule())
    booked = replace(Schedule(), **{name: getattr(priced, name) * 2})
    with pytest.raises(SeamError, match=f"cheaper in {name} than the simulator books"):
        _run(tmp_path, Schedule(), booked)


def test_run_takes_a_risk_schedule_equal_to_or_costlier_than_the_simulators(tmp_path: Path) -> None:
    """Never cheaper, not equal: risk's minimum_always reading and a wider stop slippage on risk's side pass, and so
    do both built from one settings call (equal fields)."""
    from velocity.engine.costs import cheaper_fields

    wide = Schedule(slippage_bps=D("25"), stop_slippage_bps=D("50"))
    assert _run(tmp_path, wide, wide) == [] and _run(tmp_path, Schedule(stop_slippage_bps=D("50")), Schedule()) == []
    assert cheaper_fields(minimum_always(Schedule()), Schedule()) == []
    assert cheaper_fields(Schedule(), wide) == ["slippage_bps", "stop_slippage_bps"]
    # R2-1's floor is a cost too: a schedule without it is cheaper than one with it, and a simulator that books the
    # minimum always (a sensitivity run) still runs, because risk always prices with it
    strict = minimum_always(Schedule())
    assert cheaper_fields(replace(strict, minimum_floor=False), strict) == ["minimum_floor"]
    assert _run(tmp_path, Schedule(), strict) == []


class _Forwarding:
    """A wrapper around a risk engine that forwards review, bound_to, its mode and hash, but not ``fees``."""

    name = "Forwarding"

    def __init__(self, inner: Any) -> None:
        self.inner, self.mode, self.risk_hash = inner, inner.mode, inner.risk_hash

    def bound_to(self, clock: Any) -> bool:
        return bool(self.inner.bound_to(clock))

    def review(self, proposal: Proposal) -> Any:
        return self.inner.review(proposal)


def test_run_refuses_a_risk_engine_that_hides_its_schedule(tmp_path: Path) -> None:
    """As with ``bound_to`` (Juno's S12-P02 review, S1), a wrapper cannot hide the schedule check by not forwarding
    ``fees``: against a simulator's schedule, every risk engine but the approve-all stub must name one (None for a
    fake that plans no costs). The stub, which plans nothing, runs."""
    from velocity.engine.clock import SimClock, timeline
    from velocity.engine.runner import SeamError, run
    from velocity.engine.view import MarketView

    with pytest.raises(SeamError, match="must name the cost schedule it plans losses with"):
        _run(tmp_path, Schedule(), Schedule(slippage_bps=D("50"), stop_slippage_bps=D("50")), wrap=_Forwarding)
    calendar = MarketCalendar("XNYS")
    clock = SimClock(calendar)
    executor = SimExecutor(Portfolio(cash=D("300")), Schedule(), store=store(), mode="BACKTEST")
    assert run(timeline(calendar, SESSIONS[0], SESSIONS[1]), clock, MarketView(store(), clock, vintage=LOADED),
               _Hold(), executor, ApproveAllRisk("BACKTEST")) == []


def test_a_leak_in_the_close_read_stops_the_review_too(tmp_path: Path) -> None:
    """Juno's S12-P03 review, P3-3: ``_close`` read a refused read as "no price", while ``_worst_gap`` raised it. A
    LIMIT entry needs no close, so the close's swallowed leak approved it. Now both raise: the review returns nothing
    and records nothing, and run() stops before executor.submit (master prompt §19)."""
    from velocity.engine.view import LookAheadError

    inner = store()

    class Leaky:
        def bars(self, security_id: str, start: dt.date, end: dt.date, as_of: Any) -> list[Any]:
            if end - start <= dt.timedelta(days=31):  # only the close's month-long read
                raise LookAheadError("the store returned an unclosed session")
            return inner.bars(security_id, start, end, as_of)

    r = live(tmp_path, bars=Leaky())
    with pytest.raises(LookAheadError):
        r.review(limit_buy(AAA, "20", "19.50"))
    assert list(r._ledger.records("risk_review")) == []


def test_risk_prices_a_buy_stop_entry_at_the_stop_slippage(tmp_path: Path) -> None:
    """P3-4, mutant M06 (BACKTEST, where buy stops stay after M1): a buy stop fills as a stop order, so risk prices
    the buy at the stop slippage too. $10.20 trigger, $9.50 stop, both sides at 50 bps: 3 shares plan $2.10 + buy
    $1.15 ($1.00 + $0.051 a share) + sell $1.14 ($1.00 + $0.0475 a share) = $4.39; 4 would plan $5.19. At the
    ordinary 10 bps the buy would cost $1.03 and the plan $4.27."""
    r = risk(tmp_path, limits=LIVE_LIMITS, exposure=Fixed(flat("300")), fees=Schedule(stop_slippage_bps=D("50")))
    verdict = r.review(Proposal("bs", DAY, CCC, Action.BUY, (Reason("TEST", "test"),), legs=(
        Leg("entry", Side.BUY, Kind.STOP, 1000, stop=D("10.20")),
        Leg("protective", Side.SELL, Kind.STOP, 1000, stop=D("9.50")))))
    assert [g.quantity for g in verdict.legs] == [3, 3]
    loss = checked(r)["planned_loss_per_trade_usd"]
    assert (D(loss["planned_loss"]), D(loss["costs"])) == (D("4.39"), D("2.29"))


def _gap_store(rows: list[tuple[str, str]]) -> BarStore:
    """AAA's (open, close) for the first sessions of ``HISTORY`` (from 2026-08-03), then $20.00 flat to the decision.
    S13-P07 F2: the rows (at most four) end before the spread window's first session, 2026-08-07, so the BUY's 21
    sessions are whole (a zero close there would be ``SPREAD_UNKNOWN``); the gap report still reads them, in its
    year."""
    assert len(rows) <= 4
    s = BarStore()
    pairs = rows + [("20", "20")] * (len(HISTORY) - len(rows))
    s.add(make_bar(AAA, "AAA", d, o, max(D(o), D(c), D(20)), min(D(o), D(c)), c, 10**6, "test", LOADED)
          for d, (o, c) in zip(HISTORY, pairs))
    return s


def test_a_security_that_only_gapped_up_reports_no_gap(tmp_path: Path) -> None:
    """P3-4, mutant M07: the worst fall is clamped at 0. AAA opened 2.5% above the close before, every session: the
    gap report is 0, the stop's own fill, and the gap loss is the planned loss, never less."""
    r = live(tmp_path, bars=_gap_store([("20", "20")] + [("20.50", "20")] * 3))
    r.review(limit_buy(AAA, "20", "19.50"))
    loss = checked(r)["planned_loss_per_trade_usd"]
    assert (D(loss["worst_gap"]), loss["gaps_read"]) == (D("0"), 24)  # 25 bars from 2026-08-03 to DAY
    assert (D(loss["gap_fill"]), D(loss["gap_loss"])) == (D("19.50"), D(loss["planned_loss"])) == (D("19.50"),
                                                                                                    D("4.70"))


def test_a_gap_between_basis_points_rounds_down_to_the_worse_one(tmp_path: Path) -> None:
    """P3-4, mutant M08: the worst gap is rounded down, never toward zero. $20.00 to a $17.9996 open is -10.002%:
    recorded as -10.01% (-0.1001), not -10.00%. The stop's fill there is $19.50 x 0.8999 = $17.54805, and 5 shares
    lose 5 x $2.45195 + $1.10 to buy + $1.09 to sell = $14.44975, $14.45."""
    r = live(tmp_path, bars=_gap_store([("20", "20"), ("17.9996", "20")]))
    r.review(limit_buy(AAA, "20", "19.50"))
    loss = checked(r)["planned_loss_per_trade_usd"]
    assert (D(loss["worst_gap"]), D(loss["gap_fill"]), D(loss["gap_loss"])) == (D("-0.1001"), D("17.54805"),
                                                                                  D("14.45"))


def test_a_zero_close_in_the_history_is_skipped_not_divided_by(tmp_path: Path) -> None:
    """P3-4, mutant M25: a bad row with a zero close (the store takes one) gives no gap step, rather than a division
    by zero raised from a report. The -10% open after the first close still counts; the step from the zero close
    does not, so 23 steps are read: one between each pair of the 25 bars from 2026-08-03 to DAY, less that one (2
    before S13-P07 F2, when the store held four sessions)."""
    r = live(tmp_path, bars=_gap_store([("20", "20"), ("18", "0"), ("18", "20")]))
    verdict = r.review(limit_buy(AAA, "20", "19.50"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [5, 5]
    loss = checked(r)["planned_loss_per_trade_usd"]
    assert (D(loss["worst_gap"]), loss["gaps_read"]) == (D("-0.1"), 23)
