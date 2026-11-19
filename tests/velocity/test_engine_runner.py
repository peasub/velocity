"""The shared daily loop (S07-P05): a strategy run through the runner gives the same trades as an independent
reference loop, decisions are journaled, and the strategy never sees a bar before its close."""

from __future__ import annotations

import datetime as dt
from collections import deque
from decimal import ROUND_FLOOR, Decimal as D

from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.clock import SimClock, timeline
from velocity.engine.costs import Schedule, commission, regulatory
from velocity.engine.fills import Kind, Side
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SimExecutor, run
from velocity.orchestrator import Action, DecisionContext, Leg, Proposal, Reason
from velocity.risk.stub import ApproveAllRisk
from velocity.engine.view import MarketView

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
LOADED = dt.datetime(2026, 10, 12, tzinfo=UTC)
SID = "NYSE:LHX"
WINDOW = 5
NO_SLIP = Schedule(slippage_bps=D("0"), stop_slippage_bps=D("0"), min_slippage_ticks=D("0"))  # no slippage at all
CLOSES = [100, 101, 102, 103, 104, 106, 108, 107, 103, 99, 97, 98, 101, 104, 107, 110, 108, 104, 100, 98]


def market() -> tuple[BarStore, list[dt.date]]:
    days = CAL.sessions(dt.date(2026, 9, 1), dt.date(2026, 10, 30))[:len(CLOSES)]
    store = BarStore()
    store.add(make_bar(SID, "LHX", d, str(c - 1), str(c + 2), str(c - 2), str(c), 1_000_000, "test", LOADED)
              for d, c in zip(days, CLOSES))
    return store, days


class SmaRule:
    """Long when the close is above its 5-day average, flat otherwise; trade at the next open (an Orchestrator)."""

    fees = None  # no cost schedule, named for run()'s fee check (R3-4)

    def __init__(self) -> None:
        self.seen: list[tuple[dt.datetime, dt.date]] = []

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        bars = ctx.market.history(SID, WINDOW)
        self.seen.append((ctx.now, bars[-1].session))
        decision_id = f"{ctx.session.isoformat()}:{SID}"
        if len(bars) < WINDOW:
            return [Proposal(decision_id, ctx.session, SID, Action.NO_TRADE,
                             (Reason("HISTORY_SHORT", f"fewer than {WINDOW} closed sessions"),))]
        close, sma = bars[-1].close, sum(b.close for b in bars) / WINDOW
        held = ctx.holdings.get(SID, 0)
        if close > sma and not held:
            qty = int((D("10000") / close).to_integral_value(rounding=ROUND_FLOOR))
            return [Proposal(decision_id, ctx.session, SID, Action.BUY,
                             (Reason("SMA5_ABOVE", f"close {close} > SMA{WINDOW} {sma}"),),
                             legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, qty),))]
        if close < sma and held:
            return [Proposal(decision_id, ctx.session, SID, Action.EXIT,
                             (Reason("SMA5_BELOW", f"close {close} < SMA{WINDOW} {sma}"),),
                             legs=(Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, held),))]
        return [Proposal(decision_id, ctx.session, SID, Action.HOLD if held else Action.NO_TRADE,
                         (Reason("NO_SIGNAL", f"close {close} vs SMA{WINDOW} {sma}: no change"),))]


def reference(days: list[dt.date]) -> tuple[list[tuple[dt.date, str, int, D]], D]:
    """The same rule written as a plain loop, independent of the engine (like the S07-P06 spike)."""
    cash, held, pending, trades = D("100000"), 0, None, []
    hist: deque[D] = deque(maxlen=WINDOW)
    for day, c in zip(days, CLOSES):
        if pending:
            side, qty = pending
            price = D(c - 1)  # the open
            fee = commission(qty, price, NO_SLIP) + regulatory(Side(side), qty, price, day, NO_SLIP)
            cash += (-1 if side == "BUY" else 1) * qty * price - fee
            held += qty if side == "BUY" else -qty
            trades.append((day, side, qty, price))
            pending = None
        hist.append(D(c))
        if len(hist) == WINDOW:
            sma = sum(hist) / WINDOW
            if D(c) > sma and not held:
                pending = ("BUY", int((D("10000") / D(c)).to_integral_value(rounding=ROUND_FLOOR)))
            elif D(c) < sma and held:
                pending = ("SELL", held)
    return trades, cash


def test_the_runner_matches_an_independent_loop_and_journals_every_decision() -> None:
    store, days = market()
    clock = SimClock(CAL)
    view = MarketView(store, clock, vintage=LOADED)
    executor = SimExecutor(Portfolio(cash=D("100000")), NO_SLIP, store=store, mode="BACKTEST")
    rule = SmaRule()
    journal = run(timeline(CAL, days[0], days[-1]), clock, view, rule, executor, ApproveAllRisk("BACKTEST"))
    expected, cash = reference(days)
    got = [(f.session, f.side.value, f.quantity, f.price) for f in executor.fills]
    assert got == expected and len(got) >= 3
    assert executor.portfolio.cash == cash
    decisions = [line for line in journal if line["kind"] == "decision"]
    trades = [line for line in decisions if line["legs"]]
    reviews = [line for line in journal if line["kind"] == "risk_review"]
    assert len(decisions) == len(days)  # one decision per close, NO_TRADE and HOLD included (OR-6)
    assert len(trades) == len(reviews) == len(expected) and all("SMA5" in t["reasons"][0]["code"] for t in trades)
    assert all(r["verdict"] == "APPROVED" and r["risk_engine"] == "ApproveAllRisk" and r["reasons"][0]["code"] == "STUB"
               for r in reviews)
    # The strategy only ever saw the bar of the session that had just closed.
    assert all(seen == day for (_, seen), day in zip(rule.seen, days))
    assert all(now == CAL.close_utc(day) for (now, _), day in zip(rule.seen, days))
