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
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Iterable, Protocol

from velocity.data.bars import Bar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.costs import Schedule, cost
from velocity.engine.fills import Fill, Kind, Side, SimOrder, TimeInForce, match, trail_after_close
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
    simulated market from its own ``store``; it holds no decision view (Juno's S11-P01 review, F6; round 2, F7).

    Order handling (round 2, N1 to N3 and the F5 remainder):
    - **brackets:** a protective leg is a child of the entry in the same approval. It waits until the entry fills,
      works for the shares filled so far, and is dropped when the entry ends unfilled. One protective stop per
      position. A partial fill gives a stop for the filled shares, raised as later fills arrive (conservative until
      V13-05 is answered at IBKR);
    - **sells never exceed the shares held:** on each bar stops are worked first (the worse outcome, as in
      ``fills.match_bracket``), a sell is cut to the shares still held, and when a position is flat every leftover
      sell is cancelled (ADR-018's one-seller rule);
    - **no stacking:** one working entry and one working exit per security until S11-P04 adds cancel and modify;
      an exit may not sell more than is held;
    - **DAY orders end with their session**, also when the stock has no bar that day;
    - ``submit`` builds every order before it records anything: all or nothing."""

    portfolio: Portfolio
    schedule: Schedule = field(default_factory=Schedule)
    store: BarStore = field(kw_only=True)
    mode: str = field(kw_only=True)  # DEV or BACKTEST: an approval of any other mode is refused (finding 2)
    working: list[SimOrder] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    _count: int = 0
    _consumed: set[tuple[str, int]] = field(default_factory=set)
    _origin: dict[str, tuple[str, str]] = field(default_factory=dict)  # order_id -> (decision_id, leg role)
    _children: dict[str, list[SimOrder]] = field(default_factory=dict)  # entry order_id -> protective legs waiting
    _filled: dict[str, int] = field(default_factory=dict)  # entry order_id -> shares filled so far
    _child_of: dict[str, str] = field(default_factory=dict)  # protective order_id -> its entry's order_id
    _sold: dict[str, int] = field(default_factory=dict)  # protective order_id -> shares it has sold

    def __post_init__(self) -> None:
        if self.mode not in SIM_MODES:
            raise ValueError("the simulator runs only in DEV and BACKTEST")

    def _bar(self, security_id: str, session: dt.date) -> Bar | None:
        """The simulated market's own bar, read with the newest data known. Only the strategy is limited to
        what existed at the time (MarketView): the simulator plays the market, it does not decide."""
        found = self.store.bars(security_id, session, session, _LATEST)
        return found[0] if found else None

    def _role(self, order: SimOrder) -> str:
        return self._origin.get(order.order_id, ("", ""))[1]

    def _held(self, security_id: str) -> int:
        position = self.portfolio.positions.get(security_id)
        return position.quantity if position is not None else 0

    def submit(self, approvals: list[Approval], session: dt.date) -> None:
        """Queue every approved leg, all or nothing (round 2, N3): each approval must pass ``verify``, match this
        executor's mode and session and be unused; every ``SimOrder`` is built, starting high-water included,
        before anything is recorded."""
        checked = [verify(a) for a in approvals]
        entries = {o.security_id for o in self.working if self._role(o) == "entry"}
        exits = {o.security_id for o in self.working if self._role(o) == "exit"}
        guarded = {o.security_id for o in self.working if self._role(o) == "protective"}
        guarded |= {c.security_id for waiting in self._children.values() for c in waiting}
        planned: list[tuple[Approval, int, SimOrder]] = []
        for approval in checked:
            if approval.mode != self.mode:
                raise SeamError(f"approval {approval.approval_id} is for {approval.mode}, the executor is {self.mode}")
            if approval.valid_for_session != session:
                raise SeamError(f"approval {approval.approval_id} is for {approval.valid_for_session}, not {session}")
            sid = approval.security_id
            for index, leg in enumerate(approval.legs):
                if (approval.approval_id, index) in self._consumed or any(
                        a is approval and i == index for a, i, _ in planned):
                    raise SeamError(f"approval {approval.approval_id} leg {index} was already used")
                if leg.leg == "entry":
                    if sid in entries:
                        raise SeamError(f"{sid} already has a working entry; cancel it first (S11-P04)")
                    entries.add(sid)
                elif leg.leg == "exit":
                    if sid in exits:
                        raise SeamError(f"{sid} already has a working exit; cancel it first (S11-P04)")
                    if leg.quantity > self._held(sid):
                        raise SeamError(f"an exit of {leg.quantity} {sid} sells more than the {self._held(sid)} held")
                    exits.add(sid)
                else:  # protective: a bracket child of this approval's entry
                    if not any(g.leg == "entry" for g in approval.legs):
                        raise SeamError("a protective leg needs its entry in the same approval (a bracket)")
                    if sid in guarded:
                        raise SeamError(f"{sid} already has a protective stop: one per position")
                    guarded.add(sid)
                high_water = None
                if leg.kind is Kind.TRAILING_STOP:
                    bar = self._bar(sid, session)
                    if bar is None:
                        raise SeamError(f"no {session} bar for {sid}: a trailing stop needs its starting close")
                    high_water = bar.close
                order = SimOrder(f"S{self._count + len(planned) + 1:06d}", sid, leg.side, leg.kind, leg.quantity,
                                 limit=leg.limit, stop=leg.stop, trail=leg.trail, high_water=high_water, tif=leg.tif)
                planned.append((approval, index, order))
        for approval, index, order in planned:  # every check passed and every order is built: record them all
            leg = approval.legs[index]
            self._consumed.add((approval.approval_id, index))
            self._origin[order.order_id] = (approval.decision_id, leg.leg)
            if leg.leg == "protective":
                parent = next(o for a, i, o in planned if a is approval and a.legs[i].leg == "entry")
                self._children.setdefault(parent.order_id, []).append(order)
            else:
                self.working.append(order)
        self._count += len(planned)

    def working_orders(self) -> dict[str, tuple[WorkingOrder, ...]]:
        """Orders still working, by security, for the next decision's context (finding 5). Protective legs waiting
        for their entry's fill are not working yet."""
        out: dict[str, list[WorkingOrder]] = {}
        for o in self.working:
            decision_id, role = self._origin.get(o.order_id, ("", ""))
            out.setdefault(o.security_id, []).append(WorkingOrder(
                o.order_id, decision_id, o.security_id, role, o.side, o.kind, o.quantity, o.limit, o.stop,
                o.trail, o.tif))
        return {sid: tuple(orders) for sid, orders in out.items()}

    def _entry_filled(self, entry_id: str, shares: int, live: list[SimOrder], activated: list[SimOrder]) -> None:
        """Start or resize the entry's protective stop: it covers the entry's filled shares, less what the stop
        itself already sold. A stop that already fired is re-armed, at the same level, for shares filled later."""
        self._filled[entry_id] = self._filled.get(entry_id, 0) + shares
        for child in self._children.get(entry_id, []):
            want = self._filled[entry_id] - self._sold.get(child.order_id, 0)
            for book in (activated, live):
                current = next((o for o in book if o.order_id == child.order_id), None)
                if current is not None:
                    book[book.index(current)] = replace(current, quantity=want)
                    break
            else:
                if want > 0:
                    self._child_of[child.order_id] = entry_id
                    activated.append(replace(child, quantity=want))

    def _ended(self, order: SimOrder) -> None:
        """An order left the book: an entry that never filled takes its waiting protective legs with it."""
        if self._role(order) == "entry" and not self._filled.get(order.order_id):
            self._children.pop(order.order_id, None)

    def on_open(self, session: dt.date) -> list[Fill]:
        """Work every order on today's bar, stops first (the worse outcome when one bar reaches several). An entry's
        protective stop starts working on the bar its entry fills. The bar is read for matching only."""
        today: list[Fill] = []
        still: list[SimOrder] = []
        activated: list[SimOrder] = []
        for order in sorted(self.working, key=lambda o: 0 if o.kind in (Kind.STOP, Kind.TRAILING_STOP) else 1):
            self._work(order, session, today, still, activated)
        done = 0
        while done < len(activated):  # stops started today, worked on the same bar after their entries
            self._work(activated[done], session, today, still, activated)
            done += 1
        kept = []
        for order in still:  # at FLAT every leftover sell is cancelled (ADR-018's one-seller rule)
            if order.side is Side.SELL and self._held(order.security_id) <= 0:
                self._ended(order)
                continue
            kept.append(order)
        self.working = kept
        self.fills.extend(today)
        return today

    def _work(self, order: SimOrder, session: dt.date, today: list[Fill], still: list[SimOrder],
              activated: list[SimOrder]) -> None:
        bar = self._bar(order.security_id, session)
        if bar is None:  # no trading in it today (halt, missing data): GTC orders wait, DAY and MOO orders end (N2)
            if order.tif is TimeInForce.GTC and order.kind is not Kind.MARKET_ON_OPEN:
                still.append(order)
            else:
                self._ended(order)
            return
        if order.side is Side.SELL:  # never sell more than is held
            held = self._held(order.security_id)
            if held <= 0:
                self._ended(order)
                return
            if order.quantity > held:
                order = replace(order, quantity=held)
        fill, left = match(order, bar)
        if fill is not None:
            c = cost(fill.side, fill.quantity, fill.price, session, self.schedule)
            self.portfolio.apply(fill, c)
            today.append(fill)
            role = self._role(order)
            if role == "entry":
                self._entry_filled(order.order_id, fill.quantity, still, activated)
            elif role == "protective":
                self._sold[order.order_id] = self._sold.get(order.order_id, 0) + fill.quantity
        if left is not None:
            still.append(left)
        else:
            self._ended(order)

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
    entry = sum(g.quantity for g in approval.legs if g.leg == "entry")
    if any(g.quantity > entry for g in approval.legs if g.leg == "protective"):
        raise SeamError(f"approval {approval.approval_id} protects more shares than it buys (round 2, N1)")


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
    executor_view = getattr(executor, "view", None)  # an executor that reads through a view must share the clock
    if not view.bound_to(clock) or (research is not None and not research.bound_to(clock)) \
            or (executor_view is not None and not executor_view.bound_to(clock)):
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
