"""The one daily loop shared by backtest, paper and live (S07-P05, S11-P01; ADR-006, ADR-016, docs/PARITY.md).

The loop is the only coordinator (ARCHITECTURE §2.2):
- at each **OPEN** the executor works what risk approved at the previous close;
- at each **CLOSE**: ``orchestrator.decide(ctx)`` -> ``risk.review(proposal)`` for every proposal with legs ->
  the journal records the decision and the review -> ``executor.submit(approvals)`` -> report requests (telemetry,
  last, and never able to stop the run).

The Orchestrator sees only the clock-bound views in its ``DecisionContext``. Execution accepts only risk-issued
approvals. The risk engine is ``velocity.risk.engine.Risk`` (S12-P02), wired with its own exposure (``SimExposure``
in a backtest), and it records each review in its ledger before it returns it; ``ApproveAllRisk`` stays as the
explicit DEV and BACKTEST stand-in, named in the journal. The journal's ``risk_review`` lines come from
``velocity.risk.record``: nothing outside ``velocity.risk`` builds one. The backtest uses ``SimExecutor`` (fills.py,
costs.py, portfolio.py); paper and live plug in an IBKR executor with the same methods (S13, S17).

The seam fails closed (Juno's S11-P01 review, findings 2, 3, 5 and 7):
- the views must read on the run's own clock;
- the rules' cost schedule must be the simulator's (Juno's S11-P03 round-2 review, R2-1);
- each close's proposals are listed before any review;
- a repeated decision_id is refused;
- every verdict must answer its own proposal: same ids and session, the same legs, and no larger quantity;
- the executor verifies each approval, refuses another mode, uses each (approval_id, leg) once, and never stacks a
  second working entry for a security.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Iterable, Protocol

from velocity.data.bars import Bar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.costs import Schedule, cost
from velocity.engine.fills import Fill, Kind, Side, SimOrder, TimeInForce, match, trail_after_close
from velocity.engine.portfolio import Portfolio
from velocity.engine.view import EventsView, MarketView, ResearchView
from velocity.engine.wiring import ask_for_reports
from velocity.orchestrator.types import DecisionContext, Orchestrator, Proposal, WorkingOrder
from velocity.research.requests import NoRequests, ReportRequester
from velocity.risk.approval import Approval, RiskEngine, Vetoed, verify
from velocity.risk.record import review_line
from velocity.risk.sources import Exposure

SIM_MODES = ("DEV", "BACKTEST")
log = logging.getLogger(__name__)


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

    Order handling (S11-P01 round 2; S11-P10 and Juno's review of it, R1-R9):
    - **brackets:** a protective leg is a child of the entry in its approval, for the entry's own quantity. It
      waits until the entry fills and works for the shares filled so far, never more than approved (R2). It is
      re-armed for later fills only while its entry is still in the book; when the entry leaves the book, filled or
      not, its bookkeeping goes (R1), and an entry that never filled takes its stop with it. On the bar an entry
      fills inside the bar (a limit or a stop fill), its stop is matched from the entry's fill price, never from
      moments before the entry existed (R3). One protective stop per position, GTC only (R8).
    - **one seller:** on each bar market-on-open orders go first (the opening auction), then sell stops, then the
      rest (R4, R5). A sell is cut to the shares held, a stop is never larger than the shares held (R7), and at FLAT
      every leftover sell is cancelled (ADR-018).
    - **no stacking:** one working entry and one working exit per security until S11-P04 adds cancel and modify;
      an exit may not sell more than is held. An EXIT while its entry still works sells only what is held, and the
      entry may still fill later and reopen the position (accepted until S11-P04).
    - **DAY orders end with their session**, also when the stock has no bar that day.
    - ``submit`` builds every order before it records anything: all or nothing. A trailing stop starts from the
      newest close at or before the decision session (ADR-017's daily-amend stop; docs/PARITY.md; R6)."""

    portfolio: Portfolio
    schedule: Schedule = field(default_factory=Schedule)
    store: BarStore = field(kw_only=True)
    mode: str = field(kw_only=True)  # DEV or BACKTEST: an approval of any other mode is refused (finding 2)
    working: list[SimOrder] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    _count: int = 0
    _consumed: set[tuple[str, int]] = field(default_factory=set)
    _origin: dict[str, tuple[str, str]] = field(default_factory=dict)  # order_id -> (decision_id, leg role)
    _children: dict[str, list[SimOrder]] = field(default_factory=dict)  # entry in the book -> its protective legs
    _filled: dict[str, int] = field(default_factory=dict)  # entry in the book -> shares filled so far
    _parent: dict[str, str] = field(default_factory=dict)  # started protective order -> its entry
    _sold: dict[str, int] = field(default_factory=dict)  # protective order -> shares sold while its entry works
    _same_bar: dict[str, Decimal] = field(default_factory=dict)  # stop started today -> its entry's intrabar fill

    def __post_init__(self) -> None:
        if self.mode not in SIM_MODES:
            raise ValueError("the simulator runs only in DEV and BACKTEST")

    def _bar(self, security_id: str, session: dt.date) -> Bar | None:
        """The simulated market's own bar, read with the newest data known. Only the strategy is limited to
        what existed at the time (MarketView): the simulator plays the market, it does not decide."""
        found = self.store.bars(security_id, session, session, _LATEST)
        return found[0] if found else None

    def _last_close(self, security_id: str, session: dt.date) -> Decimal | None:
        """The newest close at or before ``session``: where a trailing stop starts (R6: a session without a bar
        does not stop the run)."""
        found = self.store.bars(security_id, session - dt.timedelta(days=31), session, _LATEST)
        return found[-1].close if found else None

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
        guarded |= {o.security_id for o in self.working if self._role(o) == "entry" and self._children.get(o.order_id)}
        planned: list[tuple[Approval, int, SimOrder]] = []
        for approval in checked:
            if approval.mode != self.mode:
                raise SeamError(f"approval {approval.approval_id} is for {approval.mode}, the executor is {self.mode}")
            if approval.valid_for_session != session:
                raise SeamError(f"approval {approval.approval_id} is for {approval.valid_for_session}, not {session}")
            sid = approval.security_id
            for index, leg in enumerate(approval.legs):
                if (approval.approval_id, index) in self._consumed or any(
                        a.approval_id == approval.approval_id and i == index for a, i, _ in planned):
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
                    high_water = self._last_close(sid, session)
                    if high_water is None:
                        raise SeamError(f"no close for {sid} in the month before {session}: a trailing stop needs one")
                    entry = next((g for g in approval.legs if g.leg == "entry"), None)
                    if leg.leg == "protective" and entry is not None and entry.kind is Kind.LIMIT \
                            and high_water - leg.trail >= entry.limit:  # S11-P10 review round 2, N4
                        raise SeamError(f"a trailing stop starting at {high_water - leg.trail} would sell at once "
                                        f"below its limit entry at {entry.limit}")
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

    def _entry_filled(self, entry_id: str, fill: Fill, live: list[SimOrder], activated: list[SimOrder]) -> None:
        """Start or resize the entry's protective stop: it covers the shares filled so far, never more than its
        approved quantity (R2), less what it already sold. A stop that already fired is re-armed at the same level
        for shares filled later, while the entry still works."""
        self._filled[entry_id] = self._filled.get(entry_id, 0) + fill.quantity
        for child in self._children.get(entry_id, []):
            want = min(child.quantity, self._filled[entry_id]) - self._sold.get(child.order_id, 0)
            if want <= 0:
                continue
            for book in (activated, live):
                current = next((o for o in book if o.order_id == child.order_id), None)
                if current is not None:
                    book[book.index(current)] = replace(current, quantity=want)
                    break
            else:
                self._parent[child.order_id] = entry_id
                self._origin[child.order_id] = (self._origin[entry_id][0], "protective")  # a re-armed stop keeps its role
                if fill.reason in ("limit", "stop"):  # the entry filled inside the bar: so does its stop (R3)
                    self._same_bar[child.order_id] = fill.price
                activated.append(replace(child, quantity=want))

    def _ended(self, order: SimOrder) -> None:
        """An order left the book. An entry takes its stop bookkeeping with it (R1): a stop it already started
        keeps working, but nothing more is re-armed, and a stop that never started is dropped."""
        role = self._role(order)
        if role == "entry":
            for child in self._children.pop(order.order_id, []):
                self._sold.pop(child.order_id, None)
            self._filled.pop(order.order_id, None)
        elif role == "protective":
            self._parent.pop(order.order_id, None)
        self._origin.pop(order.order_id, None)

    def on_open(self, session: dt.date) -> list[Fill]:
        """Work every order on today's bar: market-on-open orders first (the auction), then sell stops, then the
        rest (R4). An entry's stop starts on the bar its entry fills. The bar is read for matching only."""
        today: list[Fill] = []
        still: list[SimOrder] = []
        activated: list[SimOrder] = []

        def first(o: SimOrder) -> int:
            if o.kind is Kind.MARKET_ON_OPEN:
                return 0
            return 1 if o.side is Side.SELL and o.kind in (Kind.STOP, Kind.TRAILING_STOP) else 2

        for order in sorted(self.working, key=first):
            self._work(order, session, today, still, activated)
        done = 0
        while done < len(activated):  # stops started today, worked on the same bar after their entries
            self._work(activated[done], session, today, still, activated)
            done += 1
        self._same_bar.clear()
        kept = []
        for order in still:  # at FLAT every leftover sell is cancelled; a stop never exceeds the shares held (R7)
            held = self._held(order.security_id)
            if order.side is Side.SELL and held <= 0:
                self._ended(order)
                continue
            if self._role(order) == "protective" and order.quantity > held:
                order = replace(order, quantity=held)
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
        if order.order_id in self._same_bar:  # a stop started by an intrabar entry fill is matched from that fill
            bar = replace(bar, open=self._same_bar.pop(order.order_id))
        if order.side is Side.SELL:  # never sell more than is held
            held = self._held(order.security_id)
            if held <= 0:
                self._ended(order)
                return
            if order.quantity > held:
                order = replace(order, quantity=held)
        role = self._role(order)
        fill, left = match(order, bar)
        if fill is not None:
            c = cost(fill.side, fill.quantity, fill.price, session, self.schedule)
            self.portfolio.apply(fill, c)
            today.append(fill)
            if role == "entry":
                self._entry_filled(order.order_id, fill, still, activated)
            elif role == "protective" and self._parent.get(order.order_id) in self._children:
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


@dataclass(frozen=True)
class SimExposure:
    """Risk's own view of a simulated account (ARCHITECTURE §4.3; S12-P02): the executor's holdings, working orders
    and cash, stamped with the clock's newest closed session. Wired into ``Risk`` at start; no caller passes it."""

    executor: Executor
    clock: SimClock

    def exposure(self) -> Exposure:
        session = self.clock.last_closed_session()
        if session is None:
            raise LookupError("no session has closed yet: there is no exposure to review against")
        return Exposure(session, dict(self.executor.holdings()), self.executor.working_orders(), self.executor.cash())


def _decision_line(p: Proposal) -> dict[str, object]:
    return {"kind": "decision", "session": p.session.isoformat(), "decision_id": p.decision_id,
            "security_id": p.security_id, "action": p.action.value,
            "reasons": [{"code": r.code, "text": r.text} for r in p.reasons],
            "legs": [{"leg": g.leg, "side": g.side.value, "kind": g.kind.value, "quantity": g.quantity,
                      "limit": g.limit, "stop": g.stop, "trail": g.trail, "tif": g.tif.value} for g in p.legs],
            "feature_versions": dict(p.feature_versions),
            "research": dict(p.research) if p.research is not None else None}  # the run named (RI-3; S11-P03)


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
    if any(g.quantity != entry for g in approval.legs if g.leg == "protective"):
        raise SeamError(f"approval {approval.approval_id}: a protective stop covers exactly its entry (shrink both "
                        "together; ADR-017 rule 4)")


def run(events: Iterable[Event], clock: SimClock, view: MarketView, orchestrator: Orchestrator,
        executor: Executor, risk: RiskEngine, research: ResearchView | None = None,
        earnings: EventsView | None = None, requests: ReportRequester | None = None) -> list[dict[str, object]]:
    """Drive one Orchestrator through the events, every proposal through risk, and only approvals to the executor.
    Returns the journal: one ``decision`` line per proposal (NO_TRADE included) and one ``risk_review`` line per
    proposal with legs, in the order they happened.

    ``requests`` (S11-P03; RI-7): after each close's approvals are submitted (and ``on_close``), the engine asks it for
    a fresh SI2601 report wherever a decision's reasons say one may help (``wiring.ask_for_reports``). A failed
    request, whatever it raises, is logged and the run goes on, so telemetry can never drop an approved order (Juno's
    S11-P03 review, P2-1). Only a PAPER or LIVE executor may get one that records anything: any other is refused unless
    it is ``NoRequests``, so a replay never writes into the live request list (Juno's S06-P02 review, should-fix 6).

    An orchestrator that prices its BUYs with a cost schedule (``fees``, as ``EntryRules``) must use the one the
    executor books (``schedule``, as ``SimExecutor``), or the run stops before its first event (Juno's S11-P03 round-2
    review, R2-1). An executor without a schedule (paper and live: IBKR books the real costs) is not compared. Risk's
    own fees are not compared here."""
    if requests is not None and type(requests) is not NoRequests and getattr(executor, "mode", None) not in ("PAPER",
                                                                                                             "LIVE"):
        raise SeamError("only a PAPER or LIVE run may write the report request list; give any other NoRequests")
    executor_view = getattr(executor, "view", None)  # an executor that reads through a view must share the clock
    risk_bound = getattr(risk, "bound_to", None)  # so must risk's own views (Risk.bound_to; S12-P02 review S1)
    stub = getattr(risk, "stub", False)
    if not stub and not callable(risk_bound):  # fail closed: a wrapper must forward it
        raise SeamError("a risk engine must say whether its views read on the run's clock (bound_to); only the "
                        "approve-all stub, which reads nothing, is exempt")
    if not view.bound_to(clock) or (research is not None and not research.bound_to(clock)) \
            or (earnings is not None and not earnings.bound_to(clock)) \
            or (executor_view is not None and not executor_view.bound_to(clock)) \
            or (callable(risk_bound) and not risk_bound(clock)):
        raise SeamError("the views must read on the run's own clock, or the backtest would see the future")
    if stub and getattr(executor, "mode", None) not in SIM_MODES:
        raise SeamError("the approve-all stub may drive only a DEV or BACKTEST executor")
    fees, booked = getattr(orchestrator, "fees", None), getattr(executor, "schedule", None)
    if fees is not None and booked is not None and fees != booked:  # Juno's S11-P03 round-2 review, R2-1
        raise SeamError(f"the rules price a BUY's bound with {fees}, the simulator books {booked}: a cash-bound BUY "
                        "would cost more than the cash. Build both from one settings call (EntryRules.from_settings, "
                        "Schedule at execution.slippage_bps)")
    journal: list[dict[str, object]] = []
    seen: set[str] = set()
    for event in events:
        clock.advance(event)
        if event.phase is Phase.OPEN:
            executor.on_open(event.session)
            continue
        ctx = DecisionContext(event.session, event.at, view, research, executor.holdings(), executor.cash(),
                              executor.working_orders(), earnings)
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
            journal.append(review_line(proposal, verdict, getattr(risk, "name", type(risk).__name__)))
            if type(verdict) is Approval:
                approvals.append(verdict)
        executor.submit(approvals, event.session)
        executor.on_close(event.session)
        if requests is not None:  # telemetry, after the orders: it reads the proposals and changes none of them
            try:
                ask_for_reports(proposals, requests)
            except Exception as exc:  # no request error may stop the run (Juno's S11-P03 review, P2-1)
                # wiring logs the expected failures (REQUEST_ERRORS) itself; anything here is unexpected, so an
                # ERROR with its traceback, never a quiet line
                log.error("report requests after the %s close failed, the run goes on: %s: %s", event.session,
                          type(exc).__name__, exc, exc_info=True)
    return journal
