"""S12-P03: position sizing at the stop, net of costs (requirements §7, RK-2; D18 in LIVE; ADR-012 rule 4).

Every known answer here was worked by hand under IBKR Pro Fixed ($0.005 a share, at least $1.00 and at most 1% of
the value an order; SEC and CAT fees on sales, FINRA's TAF outside its fee holiday) with 10 bps slippage a side and
the S12-P03 floor of half a tick. The sessions are in September 2026, outside the TAF holiday. With the costs counted
per share at the answer, the size is

    shares = floor(risk budget / (entry - stop + costs per share)),

then the smallest of that, the position cap, the total and the count wins (``Risk._size``; risk computes it exactly,
with a search over quantities, because the $1 minimum makes the costs per share fall as the size grows).

Also here: PAPER's planned loss against 0.5% of the account's equity (Juno's S12-P02 review, N4), the cost share and
the gap loss reported beside the planned loss (Remy's S11-P08 finding 2; S12-P03 task 3), and the half-tick floor and
the stop slippage of the cost model (S11-P08 finding 3). Nothing connects to anything.
"""

from __future__ import annotations

import datetime as dt
import shutil
from decimal import ROUND_DOWN, ROUND_HALF_UP
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from test_risk_engine import (AAA, BBB, CCC, DAY, LIVE_LIMITS, LOADED, PAPER_LIMITS, SESSIONS, SID, US, Account,
                              Fixed, checked, clock_at, codes, flat, risk, store)
from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.costs import Schedule, cost, tick, with_slippage
from velocity.engine.fills import Kind, Side
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SimExecutor
from velocity.orchestrator import Action, Leg, Proposal, Reason
from velocity.risk.approval import Approval, Vetoed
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
    # $20, stop $19.50: 5 shares cost $1.10 to buy (commission $1.00, slippage $0.10) and $1.07 to sell (commission
    # capped at 1% of $97.40, $0.97; slippage $0.10): $2.17, $0.434 a share. 5 / (0.50 + 0.434) = 5.35 -> 5.
    (AAA, "20", "19.50", 5, 5, "4.67", "2.17", "0.4647", {"PLANNED_LOSS"}),
    # $50, stop $49: the $1 minimum on both sides. 2 shares: buy $1.00 + $0.10, sell $0.98 (1% of $97.90) + $0.10:
    # $2.18, $1.09 a share. 5 / (1.00 + 1.09) = 2.39 -> 2 ($100). 3 shares would plan $5.30.
    (BBB, "50", "49", 2, 2, "4.18", "2.18", "0.5215", {"PLANNED_LOSS"}),
    # $10, stop $9.50: under $100 of value the 1% maximum sets both commissions. 7 shares: buy $0.70 + $0.07, sell
    # $0.66 + $0.07 = $1.50, $0.2143 a share. 5 / (0.50 + 0.2143) = 7.00 -> 7, a planned loss of exactly $5.00,
    # which is allowed ("at most"); 8 would plan $5.72.
    (CCC, "10", "9.50", 7, 7, "5.00", "1.50", "0.3000", {"PLANNED_LOSS"}),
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
    """My own IBKR Fixed model from the published rules (not velocity.engine.costs): one side's costs, September."""
    shift = max(px * D("0.001"), (D("0.01") if px >= 1 else D("0.0001")) / 2)
    worse = px + shift if buy else px - shift
    commission = _cents(min(max(D("1.00"), D("0.005") * q), D("0.01") * q * worse))
    fees = D("0.000003") * q + (D(0) if buy else D("0.0000206") * q * worse + min(D("0.000166") * q, D("8.30")))
    return commission + _cents(fees) + _cents(shift * q)


def _planned(q: int, px: D, stop: D) -> D:
    return q * (px - stop) + _side(True, q, px) + _side(False, q, stop)


@pytest.mark.parametrize("price", ["4.80", "5", "9.99", "10", "20", "49.99", "50", "100", "149.99", "151"])
def test_a_300_live_account_never_gets_a_position_above_150_or_a_planned_loss_above_5(tmp_path: Path,
                                                                                         price: str) -> None:
    """Acceptance (S12-P03): LIVE, $300 flat, limit entries, 7 stop distances and 3 proposed sizes per price. Each
    approval holds at most $150 and plans to lose at most $5 by my own cost model, and is the largest such size: one
    more share would break one of the two (or the proposal)."""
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
    $500.92. The position cap (10% of $100,000) would allow 100, which BACKTEST, with no account, still gives."""
    paper = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account("DU0000001"),
                 exposure=Fixed(flat("100000")))
    verdict = paper.review(limit_buy(SID, "100", "95"))
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [95, 95]
    assert codes(verdict) == {"PLANNED_LOSS"} and "0.5% of the account's equity 100000" in verdict.reasons[0].text
    loss = checked(paper)["planned_loss_per_trade_usd"]
    assert (D(loss["limit"]), D(loss["configured"]), D(loss["equity_limit"])) == (D("500"), D("1500"), D("500"))
    assert (D(loss["planned_loss"]), loss["allows"]) == (D("495.73"), 95)
    backtest = risk(tmp_path, mode="BACKTEST", limits=PAPER_LIMITS, exposure=Fixed(flat("100000")))
    verdict = backtest.review(limit_buy(SID, "100", "95"))
    assert [g.quantity for g in verdict.legs] == [100, 100] and codes(verdict) == {"POSITION_CAP"}
    assert checked(backtest)["planned_loss_per_trade_usd"]["equity_limit"] is None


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


# --------------------------------------------------------------------------- the gap loss, reported (task 3)


def gapped_store() -> BarStore:
    """AAA closes at $20.00 every session but opens 10% lower, at $18.00, on the second one."""
    s = BarStore()
    s.add(make_bar(AAA, "AAA", d, "18" if d == SESSIONS[1] else "20", "20", "18" if d == SESSIONS[1] else "20", "20",
                   10**6, "test", LOADED) for d in SESSIONS)
    return s


def test_the_gap_loss_is_reported_next_to_the_planned_loss(tmp_path: Path) -> None:
    """Task 3: a gap through the stop is not capped. AAA's worst fall from a close to the next open in the year to
    the decision is -10%. Opening that far below the $19.50 stop fills at $17.55: 5 shares lose 5 x $2.45 = $12.25,
    plus $1.10 to buy and $0.97 to sell (commission 1% of $87.66, $0.88; slippage $0.09): $14.32, beside the $4.67
    planned. It is a report: the verdict is the same as without the gap."""
    gapped = live(tmp_path, bars=gapped_store())
    verdict = gapped.review(limit_buy(AAA, "20", "19.50"))
    loss = checked(gapped)["planned_loss_per_trade_usd"]
    assert (D(loss["planned_loss"]), D(loss["worst_gap"]), loss["gaps_read"]) == (D("4.67"), D("-0.1"), 3)
    assert (D(loss["gap_fill"]), D(loss["gap_loss"])) == (D("17.55"), D("14.32"))
    plain = live(tmp_path)
    assert plain.review(limit_buy(AAA, "20", "19.50")).legs == verdict.legs  # unchanged by the report
    loss = checked(plain)["planned_loss_per_trade_usd"]
    assert (D(loss["worst_gap"]), D(loss["gap_fill"]), D(loss["gap_loss"])) == (D("0"), D("19.50"), D("4.67"))


def test_a_veto_still_records_the_gap_and_no_history_reports_none(tmp_path: Path) -> None:
    gapped = live(tmp_path, bars=gapped_store())
    assert type(gapped.review(limit_buy(AAA, "151", "150"))) is Vetoed
    loss = checked(gapped)["planned_loss_per_trade_usd"]
    assert (D(loss["worst_gap"]), D(loss["gap_loss"])) == (D("-0.1"), D("0"))  # no shares, the stock's gap kept
    single = BarStore()
    single.add([make_bar(AAA, "AAA", DAY, "20", "20", "20", "20", 10**6, "test", LOADED)])
    alone = live(tmp_path, bars=single)
    assert type(alone.review(limit_buy(AAA, "20", "19.50"))) is Approval
    loss = checked(alone)["planned_loss_per_trade_usd"]
    assert (loss["worst_gap"], loss["gaps_read"], loss["gap_fill"], loss["gap_loss"]) == (None, 0, None, None)


def test_a_market_that_cannot_be_read_for_the_gap_changes_no_verdict(tmp_path: Path) -> None:
    """A LIMIT entry with its stop needs no close, so an unreadable market still sizes it (5 shares); the gap report
    then says it has nothing, rather than failing the review."""
    class Down:
        def bars(self, *args: Any, **kwargs: Any) -> list[Any]:
            raise OSError("the bar store is unreadable")

    r = live(tmp_path, bars=Down())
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
    """$20, stop $19.50, stop slippage 50 bps: selling 5 at the stop pays $0.0975 a share ($0.49) and a commission of
    $0.97, so 5 shares plan $5.06. 4 shares plan $2.00 + $0.88 to buy + $1.17 to sell = $4.05: 4, not 5."""
    r = live(tmp_path, fees=Schedule(stop_slippage_bps=D("50")))
    verdict = r.review(limit_buy(AAA, "20", "19.50"))
    assert [g.quantity for g in verdict.legs] == [4, 4]
    assert D(checked(r)["planned_loss_per_trade_usd"]["planned_loss"]) == D("4.05")


def test_the_simulator_books_a_stop_fill_at_the_stop_slippage() -> None:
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
            Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 15), Leg("protective", Side.SELL, Kind.STOP, 15,
                                                                   stop=D("9.83"))))
        ex.submit([ApproveAllRisk("BACKTEST").review(buy)], days[0])
        ex.on_open(days[1])
        ex.on_close(days[1])
        sold = ex.on_open(days[2])
        assert [(f.side, f.quantity, f.price, f.reason) for f in sold] == [(Side.SELL, 15, D("9.83"), "stop")]
        paid[name] = ex.portfolio.slippage_paid
    assert paid == {"default": D("0.30"), "wide": D("0.89")}


def test_risk_and_the_rules_read_the_stop_slippage_from_the_settings(tmp_path: Path) -> None:
    """The knob ``stop_slippage_bps`` is ``execution.stop_slippage_bps``: set only in knobs.toml (it may not differ by
    mode), read by ``Schedule.from_settings`` for risk and the entry rules alike."""
    from velocity.config import load
    from velocity.config.loader import RECEIPT_KEY, ConfigError
    from velocity.engine.view import MarketView
    from velocity.ledger import AppendLog
    from velocity.orchestrator.entry import EntryRules
    from velocity.risk.engine import Risk

    cfg = tmp_path / "config"
    shutil.copytree(ROOT / "config", cfg)
    knobs = (cfg / "knobs.toml").read_text(encoding="utf-8")
    block = knobs.index("[knobs.stop_slippage_bps]")
    (cfg / "knobs.toml").write_text(knobs[:block] + knobs[block:].replace('value = "10"', 'value = "25"', 1),
                                    encoding="utf-8")
    secrets = (lambda name: "fake-receipt-key-for-tests-only-0123456789" if name == RECEIPT_KEY else "fake-token")
    settings = load("BACKTEST", config_dir=cfg, local_path=tmp_path / "absent.toml", secrets=secrets)
    assert settings.get("execution", "stop_slippage_bps") == D("25")
    r = Risk.from_settings(settings, exposure=Fixed(flat()), market=MarketView(store(), clock_at(), vintage=LOADED),
                           contracts=US, ledger=AppendLog.open(tmp_path / "bt.jsonl"))
    assert r._fees == EntryRules.from_settings(settings).fees == Schedule(stop_slippage_bps=D("25"))
    mode_file = cfg / "backtest.toml"
    mode_file.write_text(mode_file.read_text(encoding="utf-8") + '\n[execution]\nstop_slippage_bps = "0"\n',
                         encoding="utf-8")
    with pytest.raises(ConfigError, match="execution.stop_slippage_bps may not differ by mode"):
        load("BACKTEST", config_dir=cfg, local_path=tmp_path / "absent.toml", secrets=secrets)
