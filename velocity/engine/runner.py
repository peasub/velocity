"""The one daily loop shared by backtest, paper and live (S07-P05, S11-P01; ADR-006, ADR-016, docs/PARITY.md).

The loop is the only coordinator (ARCHITECTURE §2.2):
- at each **OPEN** the executor works what risk approved at the previous close;
- at each **CLOSE**: ``orchestrator.decide(ctx)`` -> ``risk.review(proposal)`` for every proposal with legs ->
  the journal records the decision and the review -> ``executor.submit(approvals)``.

The Orchestrator sees only the clock-bound views in its ``DecisionContext``. Execution accepts only risk-issued
approvals. Until the risk engine exists (S12-P02) callers pass ``ApproveAllRisk`` explicitly, and the journal names
it. The backtest uses ``SimExecutor`` (fills.py, costs.py, portfolio.py); paper and live plug in an IBKR executor
with the same methods (S13, S17).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterable, Protocol

from velocity.data.bars import Bar
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.costs import Schedule, cost
from velocity.engine.fills import Fill, Kind, SimOrder, match, trail_after_close
from velocity.engine.portfolio import Portfolio
from velocity.engine.view import MarketView, ResearchView
from velocity.orchestrator.types import DecisionContext, Orchestrator, Proposal
from velocity.risk.approval import Approval, RiskEngine, Vetoed

_LATEST = dt.datetime(9999, 1, 1, tzinfo=dt.timezone.utc)


class Executor(Protocol):
    def on_open(self, session: dt.date) -> list[Fill]: ...

    def submit(self, approvals: list[Approval], session: dt.date) -> None: ...

    def on_close(self, session: dt.date) -> None: ...

    def holdings(self) -> dict[str, int]: ...

    def cash(self) -> Decimal: ...


@dataclass
class SimExecutor:
    """Backtest executor: works orders on the next session's bars, books costs in the portfolio."""

    view: MarketView
    portfolio: Portfolio
    schedule: Schedule = field(default_factory=Schedule)
    working: list[SimOrder] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    _count: int = 0

    def _bar(self, security_id: str, session: dt.date) -> Bar | None:
        """The simulated market's own bar, read with the newest data known. Only the strategy is limited to
        what existed at the time (MarketView): the simulator plays the market, it does not decide."""
        found = self.view.store.bars(security_id, session, session, _LATEST)
        return found[0] if found else None

    def submit(self, approvals: list[Approval], session: dt.date) -> None:
        """Queue every approved leg. Anything that is not a risk-issued approval is refused (ADR-016)."""
        for approval in approvals:
            if not isinstance(approval, Approval):
                raise TypeError("the executor accepts only risk-issued approvals (ADR-016)")
            if approval.valid_for_session != session:
                raise ValueError(f"approval {approval.approval_id} is for {approval.valid_for_session}, not {session}")
            for leg in approval.legs:
                self._count += 1
                high_water = None
                if leg.kind is Kind.TRAILING_STOP:
                    last = self.view.history(approval.security_id, 1)
                    high_water = last[-1].close if last else None
                self.working.append(SimOrder(f"S{self._count:06d}", approval.security_id, leg.side, leg.kind,
                                             leg.quantity, limit=leg.limit, stop=leg.stop, trail=leg.trail,
                                             high_water=high_water, tif=leg.tif))

    def on_open(self, session: dt.date) -> list[Fill]:
        """Work every order on today's bar. The bar is read for matching only; the strategy cannot see it."""
        today: list[Fill] = []
        still: list[SimOrder] = []
        for order in self.working:
            bar = self._bar(order.security_id, session)
            if bar is None:  # no trading in it today (halt, missing data): keep GTC orders, drop the rest
                if order.kind is not Kind.MARKET_ON_OPEN:
                    still.append(order)
                continue
            fill, left = match(order, bar)
            if fill is not None:
                c = cost(fill.side, fill.quantity, fill.price, session, self.schedule)
                self.portfolio.apply(fill, c)
                today.append(fill)
            if left is not None:
                still.append(left)
        self.working = still
        self.fills.extend(today)
        return today

    def on_close(self, session: dt.date) -> None:
        updated = []
        for order in self.working:
            bar = self._bar(order.security_id, session)
            updated.append(trail_after_close(order, bar) if bar is not None else order)
        self.working = updated

    def holdings(self) -> dict[str, int]:
        return {s: p.quantity for s, p in self.portfolio.positions.items()}

    def cash(self) -> Decimal:
        return self.portfolio.cash


def _decision_line(p: Proposal) -> dict[str, object]:
    return {"kind": "decision", "session": p.session.isoformat(), "decision_id": p.decision_id,
            "security_id": p.security_id, "action": p.action.value,
            "reasons": [{"code": r.code, "text": r.text} for r in p.reasons],
            "legs": [{"leg": g.leg, "side": g.side.value, "kind": g.kind.value, "quantity": g.quantity,
                      "limit": g.limit, "stop": g.stop, "trail": g.trail} for g in p.legs],
            "feature_versions": dict(p.feature_versions)}


def _review_line(p: Proposal, verdict: Approval | Vetoed, risk: RiskEngine) -> dict[str, object]:
    line: dict[str, object] = {"kind": "risk_review", "decision_id": p.decision_id,
                               "risk_engine": getattr(risk, "name", type(risk).__name__),
                               "reasons": [{"code": r.code, "text": r.text} for r in verdict.reasons]}
    if isinstance(verdict, Approval):
        line.update(verdict=verdict.verdict, approval_id=verdict.approval_id, risk_hash=verdict.risk_hash,
                    mode=verdict.mode, approved=[{"leg": g.leg, "quantity": g.quantity} for g in verdict.legs])
    else:
        line.update(verdict="VETOED")
    return line


def run(events: Iterable[Event], clock: SimClock, view: MarketView, orchestrator: Orchestrator,
        executor: Executor, risk: RiskEngine, research: ResearchView | None = None) -> list[dict[str, object]]:
    """Drive one Orchestrator through the events, every proposal through risk, and only approvals to the executor.
    Returns the journal: one ``decision`` line per proposal (NO_TRADE included) and one ``risk_review`` line per
    proposal with legs, in the order they happened."""
    journal: list[dict[str, object]] = []
    for event in events:
        clock.advance(event)
        if event.phase is Phase.OPEN:
            executor.on_open(event.session)
            continue
        ctx = DecisionContext(event.session, event.at, view, research, executor.holdings(), executor.cash())
        approvals: list[Approval] = []
        for proposal in orchestrator.decide(ctx):
            if proposal.session != event.session:
                raise ValueError(f"{proposal.decision_id} is for {proposal.session}, decided on {event.session}")
            journal.append(_decision_line(proposal))
            if not proposal.legs:
                continue
            verdict = risk.review(proposal)
            journal.append(_review_line(proposal, verdict, risk))
            if isinstance(verdict, Approval):
                approvals.append(verdict)
        executor.submit(approvals, event.session)
        executor.on_close(event.session)
    return journal
