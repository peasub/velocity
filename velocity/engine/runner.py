"""The one daily loop shared by backtest, paper and live (S07-P05, S11-P01; ADR-006, ADR-016, docs/PARITY.md).

The loop is the only coordinator (ARCHITECTURE §2.2):
- at each **OPEN** the executor works what risk approved at the previous close;
- at each **CLOSE**: ``orchestrator.decide(ctx)`` -> ``risk.review(proposal)`` for every proposal with legs ->
  the journal records the decision and the review -> ``executor.submit(approvals)``.

The Orchestrator sees only the clock-bound views in its ``DecisionContext``. Execution accepts only risk-issued
approvals. Until the risk engine exists (S12-P02) callers pass ``ApproveAllRisk`` explicitly, and the journal names
it. The backtest uses ``SimExecutor`` (fills.py, costs.py, portfolio.py); paper and live plug in an IBKR executor
with the same methods (S13, S17).

The seam fails closed (Juno's S11-P01 review, findings 2, 3, 5 and 7):
- the views must read on the run's own clock;
- each close's proposals are listed before any review;
- a repeated decision_id is refused;
- every verdict must answer its own proposal: same ids and session, the same legs, and no larger quantity;
- the executor verifies each approval, refuses another mode, uses each (approval_id, leg) once, and never stacks a
  second working entry for a security.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterable, Protocol

from velocity.data.bars import Bar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.costs import Schedule, cost
from velocity.engine.fills import Fill, Kind, SimOrder, match, trail_after_close
from velocity.engine.portfolio import Portfolio
from velocity.engine.view import MarketView, ResearchView
from velocity.orchestrator.types import DecisionContext, Orchestrator, Proposal, WorkingOrder
from velocity.risk.approval import Approval, RiskEngine, Vetoed, verify

SIM_MODES = ("DEV", "BACKTEST")


class SeamError(ValueError):
    """The decision seam was used in a way that could execute something risk did not approve: the run stops."""

_LATEST = dt.datetime(9999, 1, 1, tzinfo=dt.timezone.utc)


class Executor(Protocol):
    def on_open(self, session: dt.date) -> list[Fill]: ...

    def submit(self, approvals: list[Approval], session: dt.date) -> None: ...

    def on_close(self, session: dt.date) -> None: ...

    def holdings(self) -> dict[str, int]: ...

    def cash(self) -> Decimal: ...

    def working_orders(self) -> dict[str, tuple[WorkingOrder, ...]]: ...


@dataclass
class SimExecutor:
    """Backtest executor: works orders on the next session's bars, books costs in the portfolio. It reads the
    simulated market from its own ``store``; decision code never sees that store (Juno's S11-P01 review, F6)."""

    view: MarketView
    portfolio: Portfolio
    schedule: Schedule = field(default_factory=Schedule)
    store: BarStore = field(kw_only=True)
    mode: str = field(kw_only=True)  # DEV or BACKTEST: an approval of any other mode is refused (finding 2)
    working: list[SimOrder] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    _count: int = 0
    _consumed: set[tuple[str, int]] = field(default_factory=set)
    _origin: dict[str, tuple[str, str]] = field(default_factory=dict)  # order_id -> (decision_id, leg role)

    def __post_init__(self) -> None:
        if self.mode not in SIM_MODES:
            raise ValueError("the simulator runs only in DEV and BACKTEST")

    def _bar(self, security_id: str, session: dt.date) -> Bar | None:
        """The simulated market's own bar, read with the newest data known. Only the strategy is limited to
        what existed at the time (MarketView): the simulator plays the market, it does not decide."""
        found = self.store.bars(security_id, session, session, _LATEST)
        return found[0] if found else None

    def submit(self, approvals: list[Approval], session: dt.date) -> None:
        """Queue every approved leg, all or nothing. An approval must pass ``verify`` (issued by risk, unchanged),
        be of this executor's mode, be for this session and not used before. A second working entry for a security
        is refused until S11-P04 adds cancel and modify (Juno's S11-P01 review, findings 1, 2 and 5)."""
        checked = [verify(a) for a in approvals]
        entries = {o.security_id for o in self.working if self._origin.get(o.order_id, ("", ""))[1] == "entry"}
        planned: list[tuple[Approval, int]] = []
        for approval in checked:
            if approval.mode != self.mode:
                raise SeamError(f"approval {approval.approval_id} is for {approval.mode}, the executor is {self.mode}")
            if approval.valid_for_session != session:
                raise SeamError(f"approval {approval.approval_id} is for {approval.valid_for_session}, not {session}")
            for index, leg in enumerate(approval.legs):
                key = (approval.approval_id, index)
                if key in self._consumed or (approval, index) in planned:
                    raise SeamError(f"approval {approval.approval_id} leg {index} was already used")
                if leg.leg == "entry":
                    if approval.security_id in entries:
                        raise SeamError(f"{approval.security_id} already has a working entry; cancel it first (S11-P04)")
                    entries.add(approval.security_id)
                planned.append((approval, index))
        for approval, index in planned:  # every check passed: queue them all
            leg = approval.legs[index]
            self._consumed.add((approval.approval_id, index))
            self._count += 1
            high_water = None
            if leg.kind is Kind.TRAILING_STOP:
                last = self.view.history(approval.security_id, 1)
                high_water = last[-1].close if last else None
            order_id = f"S{self._count:06d}"
            self._origin[order_id] = (approval.decision_id, leg.leg)
            self.working.append(SimOrder(order_id, approval.security_id, leg.side, leg.kind, leg.quantity,
                                         limit=leg.limit, stop=leg.stop, trail=leg.trail, high_water=high_water,
                                         tif=leg.tif))

    def working_orders(self) -> dict[str, tuple[WorkingOrder, ...]]:
        """Orders still working, by security, for the next decision's context (finding 5)."""
        out: dict[str, list[WorkingOrder]] = {}
        for o in self.working:
            decision_id, role = self._origin.get(o.order_id, ("", ""))
            out.setdefault(o.security_id, []).append(WorkingOrder(
                o.order_id, decision_id, o.security_id, role, o.side, o.kind, o.quantity, o.limit, o.stop,
                o.trail, o.tif))
        return {sid: tuple(orders) for sid, orders in out.items()}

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
                      "limit": g.limit, "stop": g.stop, "trail": g.trail, "tif": g.tif.value} for g in p.legs],
            "feature_versions": dict(p.feature_versions)}


def _same_order(proposed: object, approved: object) -> bool:
    """An approved leg answers a proposed one: same role, side, kind, prices and time in force."""
    names = ("leg", "side", "kind", "limit", "stop", "trail", "tif")
    return all(getattr(proposed, n) == getattr(approved, n) for n in names)


def _check_verdict(p: Proposal, verdict: object) -> None:
    """Fail closed unless the verdict answers this proposal: risk may shrink a leg, never grow, add or change one
    (Juno's S11-P01 review, finding 3)."""
    if type(verdict) is Vetoed:
        if verdict.decision_id != p.decision_id:
            raise SeamError(f"a veto for {verdict.decision_id} answered {p.decision_id}")
        return
    approval = verify(verdict)
    if (approval.decision_id, approval.security_id, approval.valid_for_session) != (p.decision_id, p.security_id,
                                                                                     p.session):
        raise SeamError(f"approval {approval.approval_id} does not answer {p.decision_id}")
    if len(approval.legs) != len(p.legs) or not all(_same_order(a, b) for a, b in zip(p.legs, approval.legs)):
        raise SeamError(f"approval {approval.approval_id} changes the proposed legs")
    sizes = [(a.quantity, b.quantity) for a, b in zip(p.legs, approval.legs)]
    if any(approved > proposed for proposed, approved in sizes):
        raise SeamError(f"approval {approval.approval_id} approves more than was proposed")
    if (approval.verdict == "APPROVED") != all(proposed == approved for proposed, approved in sizes):
        raise SeamError(f"approval {approval.approval_id} says {approval.verdict} but the sizes say otherwise")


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
    if not view.bound_to(clock) or (research is not None and not research.bound_to(clock)):
        raise SeamError("the views must read on the run's own clock, or the backtest would see the future")
    if getattr(risk, "stub", False) and getattr(executor, "mode", None) not in SIM_MODES:
        raise SeamError("the approve-all stub may drive only a DEV or BACKTEST executor")
    journal: list[dict[str, object]] = []
    seen: set[str] = set()
    for event in events:
        clock.advance(event)
        if event.phase is Phase.OPEN:
            executor.on_open(event.session)
            continue
        ctx = DecisionContext(event.session, event.at, view, research, executor.holdings(), executor.cash(),
                              executor.working_orders())
        proposals = list(orchestrator.decide(ctx))  # every proposal fixed before any review (finding 3)
        approvals: list[Approval] = []
        for proposal in proposals:
            if type(proposal) is not Proposal:
                raise SeamError(f"decide() returned a {type(proposal).__name__}, not a Proposal")
            if proposal.session != event.session:
                raise SeamError(f"{proposal.decision_id} is for {proposal.session}, decided on {event.session}")
            if proposal.decision_id in seen:
                raise SeamError(f"decision_id {proposal.decision_id} was already decided in this run")
            seen.add(proposal.decision_id)
            journal.append(_decision_line(proposal))
            if not proposal.legs:
                continue
            verdict = risk.review(proposal)
            _check_verdict(proposal, verdict)
            journal.append(_review_line(proposal, verdict, risk))
            if type(verdict) is Approval:
                approvals.append(verdict)
        executor.submit(approvals, event.session)
        executor.on_close(event.session)
    return journal
