"""The one daily loop shared by backtest, paper and live (S07-P05, S11-P01; ADR-006, ADR-016, docs/PARITY.md).

The loop is the only coordinator (ARCHITECTURE §2.2):
- at each **OPEN** the executor works what risk approved at the previous close;
- at each **CLOSE**: ``orchestrator.decide(ctx)`` -> the decision writer records each decision (``DecisionWriter``;
  in PAPER, LIVE_READ_ONLY and LIVE in the mode's ledger, before its review: S13-P03) -> ``risk.review(proposal)``
  for every proposal with legs, which risk records in that same ledger -> ``executor.submit(approvals)`` -> report
  requests (telemetry, last, and never able to stop the run).
- **the kill switch** (S12-P05, ARCHITECTURE §3.2), with a risk engine that has a halt book (``Risk.halts``; the stub
  and a test double that says ``halts = None`` have none, and any other engine without all three hooks is refused):
  at every event the working orders a halt cancels are cancelled first (``risk.cancels()``, never a stop), each with a
  ``halt_cancel`` line naming the order, its halts and their policies (S13-P03); at each
  close risk records the account in its halt book before anything is decided (``risk.observe_close``), and the sales
  REDUCE and FLATTEN ask for (``risk.kill_sales``) are proposed before the Orchestrator's, journaled and reviewed by
  risk like any proposal. In PAPER and LIVE a HOLD whose reasons carry an ``ALERT_CODES`` code goes to the alert
  outbox after the orders (telemetry, like the report requests).
- **a close already recorded** (S13-P14): in PAPER, LIVE_READ_ONLY and LIVE, a close an earlier process recorded in the
  mode's ledger is resumed, never decided again: the Orchestrator is not asked and nothing recorded is recorded,
  reviewed or sent again; its cancels, ``observe_close``, the kill switch's sales not yet recorded and the executor's
  ratchet run, and an alert names the approvals not sent and the decisions not reviewed, and what happens next to
  each (``_resume``; ``velocity.engine.resume``).

The clock is ``SimClock`` or ``RealClock``: on both, now is the current event's time, so every view reads what was
known at the decision event (Juno's S11-P01 review, F11). The journal's lines are the ledger's records in its stored
form (``velocity.engine.journal``; F9): a ``decision`` line per proposal (``velocity.decision.v1``), a
``risk_review`` line per review (``velocity.risk.record.review_line``) and a ``halt_cancel`` line per kill-switch
cancel (``velocity.halt_cancel.v1``). DEV and BACKTEST keep the journal in memory; PAPER, LIVE_READ_ONLY and LIVE also
write the decision and cancel lines' records to the mode's ledger, the one risk writes its reviews to (S13-P03).

The Orchestrator sees only the clock-bound views in its ``DecisionContext``. Execution accepts only risk-issued
approvals. The risk engine is ``velocity.risk.engine.Risk`` (S12-P02), wired with its own exposure (``SimExposure``
in a backtest), and it records each review in its ledger before it returns it; ``ApproveAllRisk`` stays as the
explicit DEV and BACKTEST stand-in, named in the journal. The journal's ``risk_review`` lines come from
``velocity.risk.record``: nothing outside ``velocity.risk`` builds one. The backtest uses ``SimExecutor`` (fills.py,
costs.py, portfolio.py); paper and live plug in an IBKR executor with the same methods (S13, S17).

The seam fails closed (Juno's S11-P01 review, findings 2, 3, 5 and 7):
- the views must read on the run's own clock;
- the rules' cost schedule must be the simulator's (Juno's S11-P03 round-2 review, R2-1), and risk's no cheaper than
  it in any field (Juno's S12-P03 review, P2-1);
- each close's proposals are listed before any review;
- a repeated decision_id is refused;
- every verdict must answer its own proposal: same ids and session, the same legs, and no larger quantity;
- the executor verifies each approval, refuses another mode, uses each (approval_id, leg) once, and never stacks a
  second working entry for a security.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import Enum
from typing import Any, Iterable, Mapping, Protocol

from velocity.data.bars import Bar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, EventClock, Phase, RealClock, SimClock
from velocity.engine.costs import Schedule, cheaper_fields, cost, outlay
from velocity.engine.fills import Fill, Kind, Side, SimOrder, TimeInForce, at_open, match, trail_after_close
from velocity.engine.journal import (DecisionLedger, DecisionWriter, DuplicateDecision, RunStamp, portfolio_state_ref,
                                     position_of)
from velocity.engine.plans import EarlierDecisions, PlanUnreadable
from velocity.engine.portfolio import Portfolio
from velocity.engine.resume import RecordedClose, recorded_close
from velocity.engine.view import EventsView, MarketView, ResearchView
from velocity.engine.wiring import ask_for_reports
from velocity.ledger.log import stored
from velocity.orchestrator.types import (ALERT_CODES, Action, DecisionContext, ExitPlan, Held, Orchestrator, Proposal,
                                         WorkingOrder)
from velocity.reporting.redact import mask_accounts
from velocity.research.requests import NoRequests, ReportRequester
from velocity.risk.approval import MODES, Approval, RiskEngine, Vetoed, verify
from velocity.risk.halts import RUNBOOK, HaltCancel
from velocity.risk.record import review_line
from velocity.risk.sources import Exposure, Sale
from velocity.risk.stub import ApproveAllRisk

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

    def sales(self, since: dt.date) -> tuple[Sale, ...]: ...

    def working_orders(self) -> dict[str, tuple[WorkingOrder, ...]]: ...

    def opened(self) -> dict[str, tuple[str, dt.date]]: ...

    def cancel(self, order_id: str) -> bool:
        """Cancel a working entry or exit by Velocity's own text id (in PAPER and LIVE the intent id, IBKR's
        ``orderRef``; never IBKR's numeric ``orderId``). True only when a cancel request left, an answer unseen
        (IBKR's ``Unknown``) or refused by IBKR included; False when nothing was sent: no such order works, or its
        cancel is still pending (IBKR's ``PendingCancel``), which is never sent again (Juno's S13-P03 review, P3-5;
        ``velocity.broker.writer.cancel_sent``). The loop writes one ``halt_cancel`` line per True."""
        ...

    def modify(self, order_id: str, *, quantity: int | None = None, stop: Decimal | None = None) -> None: ...


class UnpaidWhy(str, Enum):
    """Which rule left an entry unpaid (Juno's S12-P04 review, MF-1). It names the case, not a measured cause."""

    GAP = "GAP"  # the entry has no price bound (market-on-open, buy stop): never paid past the cash, never raised
    GAPPED_BEFORE_IT = "GAPPED_BEFORE_IT"  # a LIMIT entry on a bar where an unbounded BUY filled before it


@dataclass(frozen=True)
class Unpaid:
    """An entry the simulator left unfilled because the cash could not pay for its fill (S12-P04): what it needed,
    after slippage and fees, the cash there was, and which rule left it (``UnpaidWhy``)."""

    order_id: str
    decision_id: str
    security_id: str
    session: dt.date
    quantity: int
    price: Decimal  # the fill price before slippage
    outlay: Decimal
    cash: Decimal
    why: UnpaidWhy


@dataclass
class SimExecutor:
    """Backtest executor: works orders on the next session's bars, books costs in the portfolio. It reads the
    simulated market from its own ``store``; it holds no decision view (Juno's S11-P01 review, F6; round 2, F7).

    Order handling (S11-P01 round 2; S11-P10 and Juno's review of it, R1-R9; S11-P04, ADR-018, ARCHITECTURE §5.2):
    - **brackets:** a protective leg is a child of the entry in its approval, for the entry's own quantity. It
      waits until the entry fills and works for the shares filled so far, never more than approved (R2). It is
      re-armed for later fills only while its entry is still in the book; when the entry leaves the book, filled or
      not, its bookkeeping goes (R1), and an entry that never filled takes its stop with it. On the bar an entry
      fills inside the bar (a limit or a stop fill), its stop is matched from the entry's fill price, never from
      moments before the entry existed (R3). One protective stop per position, GTC only (R8).
    - **one seller (Invariant S):** each position has one OCA group, named per position (``<security>#<n>``, n
      counting the positions opened in the security). Its protective stop and a **full exit** (an exit of every share
      held) are in it, and a fill of either (a partial one too) cancels the other, as IBKR's ``ocaType=1`` does
      (UNVERIFIED for a partial fill until the S17 paper runs). A full exit also cancels the security's working entry,
      so an EXIT leaves the position flat. A stop an exit's partial fill cancelled is re-placed at once for the
      shares still held, at the same level, in the same group (§5.2 "re-place the stop at held").
    - **TRIM:** an exit of part of the position is a TRIM, and it must be market-on-open (ADR-018 rule 3; Juno's
      S11-P10 review round 2, N2): the stop is amended down by its size when it is submitted, so the stop plus the
      TRIM never exceed the shares held, and at the end of the opening auction the stop is amended back to the shares
      then held (``min`` of its size before and the shares held).
    - **the bar:** market-on-open orders go first (the opening auction), then the auction's amends, then the sells the
      open fills (a stop it gapped through, then a target it reached: Juno's S11-P08 review, should-fix 4; a stop
      their fill cancelled is re-placed and works in the same session), then the other sell stops, then the rest
      (R4, R5). A sell is cut to the shares held, a stop is never larger than the shares held (R7), and at FLAT every
      leftover sell is cancelled (ADR-018).
    - **no stacking:** one working entry and one working exit per security; an exit may not sell more than is held.
    - **cancel and modify** (the seam S13's executor implements too): ``cancel`` takes a working entry or exit out
      of the book, never a stop while shares are held; ``modify`` amends a working protective stop in place: its
      price only up (a stop is never lowered), its size at most the shares held less any working TRIM (0 cancels it).
      The daily trail ratchet at ``on_close`` is that amend (``fills.trail_after_close``: closes only, never lower).
    - **DAY orders end with their session**, also when the stock has no bar that day.
    - ``submit`` builds every order before it records anything: all or nothing. A trailing stop starts from the
      newest close at or before the decision session (ADR-017's daily-amend stop; docs/PARITY.md; R6).
    - ``opened()`` names, for each held security, the decision whose entry opened the position and the session of
      that first fill: the engine reads the position's exit plan and age from it (S11-P04).
    - **an entry the cash cannot pay for** at the open, a market-on-open or buy-stop entry that gapped up past what
      risk sized at the close, is left unfilled and leaves the book, recorded in ``unpaid`` (``GAP``) and logged; it
      no longer stops the replay with the portfolio's ``AccountingError`` (Juno's S11-P03 review, P1-1; S12-P04).
      IBKR's cash-account check would refuse it (UNVERIFIED whether at the fill or before: S17). A LIMIT entry never
      pays more than the limit risk sized it at, but an unbounded buy that filled earlier on the same bar may have
      taken the cash risk left for it: such a LIMIT is left unpaid too (``GAPPED_BEFORE_IT``; Juno's S12-P04 review,
      MF-1). The rule is a per-bar flag, not a measure of how much that buy overspent, so on such a bar a LIMIT short
      for another reason is left unpaid too. With no unbounded buy filled before it on the bar (one left unpaid does
      not count), a LIMIT the cash cannot pay still raises, fail loud: risk sized it inside the settled cash, so the
      shortfall comes from something risk did not plan, such as a sizing that ignored the cash (the approve-all
      stub's) or a sale on that bar whose fees exceeded its value. A sale never is left unpaid.
    - ``sales(since)`` gives the sale executions from that session on, with the cash each brought in after its fees:
      risk's exposure counts settled cash from them (ADR-007 rule 2; S12-P04)."""

    portfolio: Portfolio
    schedule: Schedule = field(default_factory=Schedule)
    store: BarStore = field(kw_only=True)
    mode: str = field(kw_only=True)  # DEV or BACKTEST: an approval of any other mode is refused (finding 2)
    working: list[SimOrder] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    unpaid: list[Unpaid] = field(default_factory=list)  # entries left unfilled for want of cash (S12-P04)
    _count: int = 0
    _consumed: set[tuple[str, int]] = field(default_factory=set)
    _origin: dict[str, tuple[str, str]] = field(default_factory=dict)  # order_id -> (decision_id, leg role)
    _children: dict[str, list[SimOrder]] = field(default_factory=dict)  # entry in the book -> its protective legs
    _filled: dict[str, int] = field(default_factory=dict)  # entry in the book -> shares filled so far
    _parent: dict[str, str] = field(default_factory=dict)  # started protective order -> its entry
    _sold: dict[str, int] = field(default_factory=dict)  # protective order -> shares sold while its entry works
    _same_bar: dict[str, Decimal] = field(default_factory=dict)  # stop started today -> its entry's intrabar fill
    _group: dict[str, str] = field(default_factory=dict)  # stop or full exit -> its position's OCA group
    _trims: set[str] = field(default_factory=set)  # working exits of part of a position (market-on-open only)
    _trimmed: dict[str, int] = field(default_factory=dict)  # stop amended down for a TRIM -> its size before
    _positions: dict[str, int] = field(default_factory=dict)  # security -> positions opened in it so far
    _opened: dict[str, tuple[str, dt.date]] = field(default_factory=dict)  # held security -> (decision_id, session)
    _dead: set[str] = field(default_factory=set)  # orders an OCA fill cancelled during this open
    _oca_cancelled: list[tuple[SimOrder, str]] = field(default_factory=list)  # (stop, its decision_id) this open
    _books: tuple[list[SimOrder], ...] = ()  # during on_open: every list an order of this bar may sit in
    _unbounded_bought: bool = False  # during on_open: a market-on-open or buy-stop BUY filled on this bar (MF-1)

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

    def _group_of(self, security_id: str) -> str:
        """The OCA group of the security's current position (fixed per position, ARCHITECTURE §5.2 (a))."""
        return f"{security_id}#{self._positions.get(security_id, 0)}"

    def _next_id(self) -> str:
        self._count += 1
        return f"S{self._count:06d}"

    def submit(self, approvals: list[Approval], session: dt.date) -> None:
        """Queue every approved leg, all or nothing (round 2, N3): each approval must pass ``verify``, match this
        executor's mode and session and be unused; every ``SimOrder`` is built, starting high-water included,
        before anything is recorded. Then a full exit joins its position's OCA group and cancels the security's
        working entry, and a TRIM amends the stop down by its size (Invariant S)."""
        checked = [verify(a) for a in approvals]
        entries = {o.security_id for o in self.working if self._role(o) == "entry"}
        exits = {o.security_id for o in self.working if self._role(o) == "exit"}
        selling_all = {o.security_id for o in self.working  # a working full exit (in an OCA group, not a TRIM)
                       if self._role(o) == "exit" and o.order_id in self._group}
        guarded = {o.security_id for o in self.working if self._role(o) == "protective"}
        guarded |= {o.security_id for o in self.working if self._role(o) == "entry" and self._children.get(o.order_id)}
        new_entries: set[str] = set()
        full_exits: set[str] = set()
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
                        raise SeamError(f"{sid} already has a working entry: one at a time")
                    if sid in selling_all:  # Juno's S11-P04 review, P3-3: the exit would no longer be full
                        raise SeamError(f"{sid} has a working full exit: no entry beside it")
                    entries.add(sid)
                    new_entries.add(sid)
                elif leg.leg == "exit":
                    held = self._held(sid)
                    if sid in exits:
                        raise SeamError(f"{sid} already has a working exit: one at a time")
                    if leg.quantity > held:
                        raise SeamError(f"an exit of {leg.quantity} {sid} sells more than the {held} held")
                    if leg.quantity < held and leg.kind is not Kind.MARKET_ON_OPEN:
                        raise SeamError(f"an exit of {leg.quantity} of the {held} {sid} held is a TRIM, and a TRIM is "
                                        "a market-on-open order (ADR-018 rule 3; S11-P10 review round 2, N2)")
                    if leg.quantity == held:
                        full_exits.add(sid)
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
        both = sorted(new_entries & full_exits)
        if both:  # which would win would depend on the approvals' order: refuse it
            raise SeamError(f"{', '.join(both)}: an entry and a full exit at one close")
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
        for approval, index, order in planned:  # the one-seller amends (ADR-018 rule 3), after every order is in
            if approval.legs[index].leg == "exit":
                self._place_exit(order)

    def _place_exit(self, order: SimOrder) -> None:
        sid = order.security_id
        held = self._held(sid)
        if order.quantity == held:  # a full exit: in the position's OCA group; the working entry goes
            self._group[order.order_id] = self._group_of(sid)
            for entry in [o for o in self.working if o.security_id == sid and self._role(o) == "entry"]:
                self._cancel(entry)
            return
        self._trims.add(order.order_id)  # a TRIM: the stop is amended down by its size before the open
        for stop in [o for o in self.working if o.security_id == sid and self._role(o) == "protective"]:
            if stop.quantity > held - order.quantity:
                self._trimmed.setdefault(stop.order_id, stop.quantity)
                self.modify(stop.order_id, quantity=held - order.quantity)

    def working_orders(self) -> dict[str, tuple[WorkingOrder, ...]]:
        """Orders still working, by security, for the next decision's context (finding 5). Protective legs waiting
        for their entry's fill are not working yet. A stop's ``level`` is where it rests now (``SimOrder.stop_level``),
        so at a close it is the level before that close's ratchet (``on_close``; DE3-2 (b))."""
        out: dict[str, list[WorkingOrder]] = {}
        for o in self.working:
            decision_id, role = self._origin.get(o.order_id, ("", ""))
            out.setdefault(o.security_id, []).append(WorkingOrder(
                o.order_id, decision_id, o.security_id, role, o.side, o.kind, o.quantity, o.limit, o.stop,
                o.trail, o.tif, level=o.stop_level))
        return {sid: tuple(orders) for sid, orders in out.items()}

    def opened(self) -> dict[str, tuple[str, dt.date]]:
        """For each held security: the decision whose entry opened the position, and the session of that first fill."""
        return dict(self._opened)

    # ------------------------------------------------------------------ cancel and modify (ADR-017 rule 6, ADR-018)

    def cancel(self, order_id: str) -> bool:
        """Take a working entry or exit out of the book; False when no such order works. A protective stop is never
        cancelled this way while shares are held: it is amended, or cancelled by its OCA group or at FLAT (ADR-017
        rule 6; ADR-018 rule 4: protection is never removed by a cancel)."""
        order = next((o for o in self.working if o.order_id == order_id), None)
        if order is None:
            return False
        if self._role(order) == "protective" and self._held(order.security_id) > 0:
            raise SeamError(f"{order_id} is the protective stop of {self._held(order.security_id)} "
                            f"{order.security_id} held: it is amended, never cancelled (ADR-018 rule 4)")
        self._cancel(order)
        return True

    def modify(self, order_id: str, *, quantity: int | None = None, stop: Decimal | None = None) -> None:
        """Amend a working protective stop in place, as ``BrokerWriter.amend`` does (same order, never cancelled
        first): ``stop`` only up (a STP's price, or a trailing stop's level, which raises its high-water mark; the same
        level is accepted and changes nothing; ``WOULD_LOOSEN`` otherwise); ``quantity`` exactly Invariant S (a), the
        shares held less any working TRIM, and 0 (which cancels the stop) only when that is 0. A smaller stop would
        leave shares unprotected: it waits for S13, which also knows the sell orders Velocity cannot match (ARCHITECTURE
        §5.2; Juno's S11-P04 review, P1-1). Any other order is refused: an entry or exit is cancelled and decided anew.
        There is no compare-and-set here: the simulator has one writer; S13's ``BrokerWriter.amend`` has it
        (``from_stop``, ``from_quantity``, ``AMEND_STALE``)."""
        index = next((i for i, o in enumerate(self.working) if o.order_id == order_id), None)
        if index is None:
            raise SeamError(f"no working order {order_id} to amend")
        order = self.working[index]
        if self._role(order) != "protective":
            raise SeamError(f"{order_id} is not a protective stop: only a stop is amended (ADR-017 rule 6)")
        new = order
        if stop is not None:
            if type(stop) is not Decimal or not stop.is_finite() or stop <= 0:
                raise SeamError("a stop price is a finite Decimal above zero")
            level = order.stop_level
            assert level is not None  # a protective order is a STP or a trailing stop (Leg)
            if stop < level:
                raise SeamError(f"amending {order_id} from {level} to {stop} would lower the stop (WOULD_LOOSEN)")
            new = replace(new, stop=stop) if order.kind is Kind.STOP else replace(new, high_water=stop + order.trail)
        if quantity is not None:
            if type(quantity) is not int or quantity < 0:
                raise SeamError("a stop's quantity is a whole number of shares, 0 or more")
            sid = order.security_id
            cap = self._held(sid) - sum(o.quantity for o in self.working if o.order_id in self._trims
                                        and o.security_id == sid)
            if quantity != cap:
                raise SeamError(f"a stop of {quantity} on {sid} must cover exactly the {cap} shares held less any "
                                "working TRIM (Invariant S a, ADR-018 rule 3): never more, and never fewer while "
                                "shares are held")
            if quantity == 0:
                self._cancel(order)
                return
            new = replace(new, quantity=quantity)
        self.working[index] = new

    def _cancel(self, order: SimOrder) -> None:
        """Take ``order`` out of the book (outside ``on_open``). A TRIM that leaves early gives its stop back at once:
        ``min`` of the stop's size before the TRIM and the shares held (§5.2 c "amended back at once"; Juno's S11-P04
        review, P1-1 b)."""
        trim = order.order_id in self._trims
        self.working = [o for o in self.working if o.order_id != order.order_id]
        self._ended(order)
        if not trim:
            return
        held = self._held(order.security_id)
        for i, stop in enumerate(self.working):
            before = self._trimmed.get(stop.order_id)
            if stop.security_id == order.security_id and before is not None:
                del self._trimmed[stop.order_id]
                if 0 < held and stop.quantity < min(before, held):
                    self.working[i] = replace(stop, quantity=min(before, held))

    # ------------------------------------------------------------------ the bar

    def _entry_filled(self, entry_id: str, fill: Fill, live: list[SimOrder], activated: list[SimOrder]) -> None:
        """Start or resize the entry's protective stop: it covers the shares filled so far, never more than its
        approved quantity (R2), less what it already sold. A stop that already fired is re-armed at the same level
        for shares filled later, while the entry still works. A started stop joins its position's OCA group."""
        self._filled[entry_id] = self._filled.get(entry_id, 0) + fill.quantity
        for child in self._children.get(entry_id, []):
            want = min(child.quantity, self._filled[entry_id]) - self._sold.get(child.order_id, 0)
            if want <= 0:
                continue
            self._group[child.order_id] = self._group_of(child.security_id)
            for book in (activated, live):
                current = next((o for o in book if o.order_id == child.order_id), None)
                if current is not None:
                    book[book.index(current)] = replace(current, quantity=want)
                    break
            else:
                self._parent[child.order_id] = entry_id
                self._origin[child.order_id] = (self._origin[entry_id][0], "protective")  # a re-armed stop keeps its role
                self._dead.discard(child.order_id)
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
        self._group.pop(order.order_id, None)
        self._trims.discard(order.order_id)

    def _oca_fill(self, order: SimOrder) -> None:
        """``order`` filled (wholly or in part): every other order of its OCA group is cancelled (``ocaType=1``)."""
        group = self._group.get(order.order_id)
        if group is None:
            return
        for book in self._books:
            for o in book:
                if o.order_id == order.order_id or o.order_id in self._dead or self._group.get(o.order_id) != group:
                    continue
                self._dead.add(o.order_id)
                if self._role(o) == "protective":
                    self._oca_cancelled.append((o, self._origin[o.order_id][0]))
                self._ended(o)

    def _replace_stops(self, book: list[SimOrder]) -> None:
        """A stop an exit's fill cancelled is re-placed for the shares still held, at the same level and in the same
        group, unless another stop works on the position (§5.2: "re-place the stop at held")."""
        for stop, decision_id in self._oca_cancelled:
            sid = stop.security_id
            held = self._held(sid)
            if held <= 0 or any(o.security_id == sid and self._role(o) == "protective" and o.order_id not in self._dead
                                for b in self._books for o in b):
                continue
            again = replace(stop, order_id=self._next_id(), quantity=held)
            self._origin[again.order_id] = (decision_id, "protective")
            self._group[again.order_id] = self._group_of(sid)
            book.append(again)
        self._oca_cancelled.clear()

    def on_open(self, session: dt.date) -> list[Fill]:
        """Work every order on today's bar: market-on-open orders first (the auction); then the auction's amends (a
        TRIM's stop back to the shares held, a stop an exit cancelled re-placed); then the sells the open fills, a
        stop it gapped through before a target it reached, and a stop their fill cancelled is re-placed to work in
        this session as after the auction; then the other sell stops, then the rest (R4). So a target the bar opens at
        or above sells at the open even if the low reaches the stop later, as ``fills.match_bracket`` (Juno's S11-P08
        review, should-fix 4). An entry's stop starts on the bar its entry fills. The bar is read for matching only."""
        today: list[Fill] = []
        still: list[SimOrder] = []
        activated: list[SimOrder] = []
        bars: dict[str, Bar | None] = {}

        def first(o: SimOrder) -> int:
            """0: a sell stop the open gapped through; 1: a target the open reached; 2: the other sell stops; 3: the
            rest. 0 and 1 are the opening print."""
            if o.side is not Side.SELL:
                return 3
            if o.security_id not in bars:
                bars[o.security_id] = self._bar(o.security_id, session)
            bar = bars[o.security_id]
            opens = bar is not None and at_open(o, bar)
            if o.kind is Kind.LIMIT:  # a target: first only when the open reaches it
                return 1 if opens else 3
            return 0 if opens else 2  # a sell stop or trailing stop (a MOO is in the auction)

        auction = [o for o in self.working if o.kind is Kind.MARKET_ON_OPEN]
        later = [o for o in self.working if o.kind is not Kind.MARKET_ON_OPEN]
        self._dead.clear()
        self._oca_cancelled.clear()
        self._books = (auction, later, still, activated)
        try:
            for order in auction:
                self._work(order, session, today, still, activated)
            for stop_id, before in self._trimmed.items():  # the end of the auction: a TRIM's stop is amended back
                for book in (later, still, activated):
                    found = next((o for o in book if o.order_id == stop_id), None)
                    if found is not None:
                        held = self._held(found.security_id)
                        if 0 < held and found.quantity < min(before, held):
                            book[book.index(found)] = replace(found, quantity=min(before, held))
                        break
            self._trimmed.clear()
            self._replace_stops(later)
            later.sort(key=first)  # in place: ``_books`` holds this list
            opening = 0
            while opening < len(later) and first(later[opening]) < 2:  # the opening print
                self._work(later[opening], session, today, still, activated)
                opening += 1
            self._replace_stops(later)  # a stop the opening print's sale cancelled works again in this session
            later[opening:] = sorted(later[opening:], key=first)
            for order in later[opening:]:
                self._work(order, session, today, still, activated)
            done = 0
            while done < len(activated):  # stops started today, worked on the same bar after their entries
                self._work(activated[done], session, today, still, activated)
                done += 1
            self._same_bar.clear()
            self._replace_stops(still)  # cancelled by a fill after the auction: re-placed, worked from tomorrow
        finally:
            self._books = ()
            self._unbounded_bought = False
        kept = []
        for order in still:  # at FLAT every leftover sell is cancelled; a stop never exceeds the shares held (R7)
            if order.order_id in self._dead:
                continue
            held = self._held(order.security_id)
            if order.side is Side.SELL and held <= 0:
                self._ended(order)
                continue
            if self._role(order) == "protective" and order.quantity > held:
                order = replace(order, quantity=held)
            kept.append(order)
        self.working = kept
        self._dead.clear()
        self.fills.extend(today)
        return today

    def _work(self, order: SimOrder, session: dt.date, today: list[Fill], still: list[SimOrder],
              activated: list[SimOrder]) -> None:
        if order.order_id in self._dead:  # cancelled by its OCA group earlier on this bar
            return
        bar = self._bar(order.security_id, session)
        if bar is None:  # no trading in it today (halt, missing data): GTC orders wait, DAY and MOO orders end (N2)
            if order.tif is TimeInForce.GTC and order.kind is not Kind.MARKET_ON_OPEN:
                still.append(order)
            else:
                self._ended(order)
            return
        if order.order_id in self._same_bar:  # a stop started by an intrabar entry fill is matched from that fill
            bar = replace(bar, open=self._same_bar.pop(order.order_id))
        held = self._held(order.security_id)
        if order.side is Side.SELL:  # never sell more than is held
            if held <= 0:
                self._ended(order)
                return
            if order.quantity > held:
                order = replace(order, quantity=held)
        role = self._role(order)
        fill, left = match(order, bar)
        if fill is not None:  # a stop's fill pays the stop slippage (costs.py; S12-P03, S11-P08 finding 3)
            c = cost(fill.side, fill.quantity, fill.price, session, self.schedule,
                     stop=order.kind in (Kind.STOP, Kind.TRAILING_STOP))
            unbounded = order.kind is not Kind.LIMIT  # no price bound: a gap up can pass the cash
            if fill.side is Side.BUY and (unbounded or self._unbounded_bought):
                needed = outlay(fill.quantity, c)
                if needed > self.portfolio.cash:  # P1-1: never the AccountingError below
                    self._leave_unpaid(order, fill, needed,
                                       UnpaidWhy.GAP if unbounded else UnpaidWhy.GAPPED_BEFORE_IT)
                    return
            self.portfolio.apply(fill, c)  # any other LIMIT the cash cannot pay still raises (MF-1): fail loud
            if fill.side is Side.BUY and unbounded:
                self._unbounded_bought = True
            today.append(fill)
            sid = order.security_id
            if fill.side is Side.BUY and held == 0:  # a new position: its own OCA group, and who opened it when
                self._positions[sid] = self._positions.get(sid, 0) + 1
                self._opened[sid] = (self._origin.get(order.order_id, ("", ""))[0], session)
            elif fill.side is Side.SELL and self._held(sid) == 0:
                self._opened.pop(sid, None)
            if role == "entry":
                self._entry_filled(order.order_id, fill, still, activated)
            elif role == "protective" and self._parent.get(order.order_id) in self._children:
                self._sold[order.order_id] = self._sold.get(order.order_id, 0) + fill.quantity
            self._oca_fill(order)
        if left is not None:
            still.append(left)
        else:
            self._ended(order)

    def _leave_unpaid(self, order: SimOrder, fill: Fill, needed: Decimal, why: UnpaidWhy) -> None:
        """A cash account never borrows: the entry is not filled and leaves the book, its stop bookkeeping with it
        (``_ended``; a stop already started for earlier fills keeps working), as IBKR's cash-account check would
        refuse it (Juno's S11-P03 review, P1-1; UNVERIFIED whether IBKR refuses such an order at the fill or fills it
        into a deficit: S17's paper runs). Recorded and logged, so the replay states how many entries it lost to cash.
        """
        decision_id = self._origin.get(order.order_id, ("", ""))[0]
        self.unpaid.append(Unpaid(order.order_id, decision_id, order.security_id, fill.session, fill.quantity,
                                  fill.price, needed, self.portfolio.cash, why))
        log.warning("%s: entry %s of %s shares of %s needs %s with %s cash: left unfilled, %s (a cash account never "
                    "borrows)", fill.session, order.order_id, fill.quantity, order.security_id, needed,
                    self.portfolio.cash, why.value)
        self._ended(order)

    def sales(self, since: dt.date) -> tuple[Sale, ...]:
        """The sale executions from ``since`` on, in the order they were booked, each with the cash it brought in after
        its fees (the portfolio's realised records; all of them are read, so no order is assumed)."""
        return tuple(Sale(r.security_id, r.session, r.quantity, r.proceeds) for r in self.portfolio.realised
                     if r.session >= since)

    def on_close(self, session: dt.date) -> None:
        """The daily ratchet (ADR-017 rule 6's amend): a trailing stop's high-water mark rises with the close, never
        with an intraday high, and never falls; the new level applies from the next session (``fills``)."""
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
    and cash, and its sale executions of the session (risk counts settled cash from them: ADR-007 rule 2, S12-P04),
    stamped with the clock's newest closed session. Wired into ``Risk`` at start; no caller passes it."""

    executor: Executor
    clock: SimClock

    def exposure(self) -> Exposure:
        session = self.clock.last_closed_session()
        if session is None:
            raise LookupError("no session has closed yet: there is no exposure to review against")
        return Exposure(session, dict(self.executor.holdings()), self.executor.working_orders(), self.executor.cash(),
                        self.executor.sales(session))


def _positions(opened: dict[str, tuple[str, dt.date]], holdings: dict[str, int], plans: dict[str, ExitPlan | None],
               clock: EventClock, session: dt.date) -> dict[str, Held]:
    """Each held position with the BUY that opened it, its age in sessions and that BUY's exit plan (S11-P04). The
    executor names the opening decision and the first fill's session (``opened``); the plan is the one the BUY carried
    when risk approved it, or the one rebuilt from its record after a restart (``_rebuild_plans``). A position the
    executor cannot place gets no entry here, and the exit rules hold it under its stop and say so."""
    out: dict[str, Held] = {}
    for sid, quantity in holdings.items():
        if quantity <= 0 or sid not in opened:
            continue
        decision_id, first = opened[sid]
        sessions = len(clock.calendar.sessions(first, session))
        out[sid] = Held(sid, quantity, decision_id, first, sessions, plans.get(decision_id))
    return out


def _rebuild_plans(plans: dict[str, ExitPlan | None], earlier: EarlierDecisions,
                   opened: dict[str, tuple[str, dt.date]], holdings: dict[str, int], alerts: object | None,
                   at: dt.datetime) -> None:
    """Exit plans across a restart (S14-P02; DATA_CONTRACTS §3 ``plan``): each held position opened by a BUY this run
    did not approve (``plans`` holds every BUY it approved, None for one with no plan) gets the plan rebuilt from that
    BUY's decision record in an earlier run's records (``EarlierDecisions.plan``), once, before its first decision of
    this run: at the run's first close for a position held when it started, or at the close after the first fill of an
    entry that was working across the restart. Nothing here touches an order: a working stop stays where it rests.

    A record that cannot be found or read leaves the position with no plan (``NO_EXIT_PLAN``: the exit rules hold it
    under its protective stop and say so at each close, which in PAPER and LIVE alerts at each close, ``_alert_holds``)
    and is logged as an error, with one urgent alert per lost plan (``plan:<decision id>``) in the run's outbox when it
    has one. Fail closed: never a guessed plan. The alert is telemetry: it never stops the run."""
    for sid, (decision_id, first) in sorted(opened.items()):
        if holdings.get(sid, 0) <= 0 or decision_id in plans:
            continue
        try:
            plans[decision_id] = earlier.plan(decision_id, sid, first)
        except PlanUnreadable as exc:
            plans[decision_id] = None  # held under its stop with NO_EXIT_PLAN, and never looked up again in this run
            _plan_lost(sid, decision_id, str(exc), alerts, at)


def _plan_lost(sid: str, decision_id: str, why: str, alerts: object | None, at: dt.datetime) -> None:
    """The error log and the operator's urgent alert for a plan the restart could not rebuild (``_rebuild_plans``).
    The advice comes before ``why``, whose length varies: the outbox keeps an alert's first ``TEXT_CHARS`` characters,
    so a cut only shortens the reason, never the one-seller caution (Juno's S14-P02 review, P2-1)."""
    text = mask_accounts(f"{sid} is held without its exit plan after a restart (NO_EXIT_PLAN): held under its stop, "
                         "it is not sold at its time limit or before an earnings release. To sell it yourself, follow "
                         f"{RUNBOOK} §2: stop the engine, then turn the stop into the sale, one seller at a time; a "
                         f"hand sale beside the resting stop could sell the shares twice. Check the ledger: {why}")
    log.error("%s", text)
    try:
        if alerts is not None:
            alerts.add(f"plan:{mask_accounts(decision_id)}", text, urgent=True, at=at)  # type: ignore[attr-defined]
    except Exception as exc:  # telemetry never stops the run
        log.error("the lost-plan alert for %s failed: %s: %s", sid, type(exc).__name__, exc)


def _same_order(proposed: object, approved: object) -> bool:
    """An approved leg answers a proposed one: same role, side, kind, prices and time in force."""
    names = ("leg", "side", "kind", "limit", "stop", "trail", "tif")
    return all(getattr(proposed, n) == getattr(approved, n) for n in names)


def _check_verdict(p: Proposal, verdict: object, mode: str) -> None:
    """Fail closed unless the verdict answers this proposal in the run's mode: risk may shrink a leg, never grow, add or
    change one (Juno's S11-P01 review, finding 3), and an approval is the run's one mode, which its journal line
    names (Juno's S11-P09 review round 2, K1)."""
    if type(verdict) is Vetoed:
        if verdict.decision_id != p.decision_id:
            raise SeamError(f"a veto for {verdict.decision_id} answered {p.decision_id}")
        return
    approval = verify(verdict)
    if approval.mode != mode:
        raise SeamError(f"approval {approval.approval_id} is for {approval.mode}, and the run is {mode}")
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


_HEX64 = re.compile(r"[0-9a-f]{64}")


def _stamp(orchestrator: Orchestrator, executor: Executor, risk: RiskEngine, clock: EventClock, view: MarketView,
           engine_version: str | None, config_hash: str | None) -> RunStamp:
    """What every decision line names about the run: the executor's mode, the rule set's ``name``, the code and the
    settings; and the run's own checks of them (S11-P09, F9 and F11; Juno's S11-P09 review, J1, J3, J5). The run
    does not start unless:
    - the executor names a known mode, and risk reviews in that same mode (the stub too): a review in another mode
      skips that mode's checks (an account read, the D18 limits) and its approvals are another mode's;
    - outside DEV and BACKTEST, it runs on ``RealClock`` (never ahead of the wall time, never on a stale event); it
      names its code and settings; the risk engine names its ``risk_hash`` (the settings' SHA-256), so a veto's line
      carries it; and no decision or executor view has a vintage, which would let a decision see data versions that
      arrived after its event (``Risk`` refuses one on its own view)."""
    mode = getattr(executor, "mode", None)
    if mode not in MODES:
        raise SeamError(f"the executor names no known mode ({mode!r}): every decision records its run's mode")
    risk_mode = getattr(risk, "mode", None)
    if risk_mode != mode:
        raise SeamError(f"risk reviews in {risk_mode!r} and the executor is {mode}: one mode per run (J3)")
    if mode not in SIM_MODES:
        if type(clock) is not RealClock:
            raise SeamError(f"a {mode} run runs on RealClock: a simulated clock could decide ahead of the wall time")
        if engine_version is None or config_hash is None:
            raise SeamError(f"a {mode} run names its engine_version and config_hash: every decision says which code "
                            "and settings made it (DATA_CONTRACTS §3)")
        risk_hash = getattr(risk, "risk_hash", None)
        if not (isinstance(risk_hash, str) and _HEX64.fullmatch(risk_hash)):
            raise SeamError(f"a {mode} run's risk engine names its risk_hash, the settings' SHA-256 (J5)")
        executor_view = getattr(executor, "view", None)
        if view.vintage is not None or getattr(executor_view, "vintage", None) is not None:
            raise SeamError(f"a {mode} run reads bars known at each decision event, so no view takes a vintage: one "
                            "would show versions that arrived after the event (ARCHITECTURE §4.4; J1)")
    try:
        return RunStamp(mode, getattr(orchestrator, "name", type(orchestrator).__name__), engine_version, config_hash)
    except ValueError as exc:
        raise SeamError(str(exc)) from None


KILL_SWITCH = ("observe_close", "kill_sales", "cancels")  # what a risk engine with a halt book drives (S12-P05)


def _cancel_halted(risk: RiskEngine, executor: Executor, writer: DecisionWriter,
                   at: dt.datetime) -> list[dict[str, object]]:
    """The kill switch's cancels (S12-P05): the working orders risk names from its own exposure, the entries under a
    CANCEL_PENDING_ENTRIES or FLATTEN halt or a daily or total loss halt (``Row.entries_cancelled``), and the exits a
    FLATTEN replaces; never a protective stop. The loop calls it at every event, and again at a close right after the
    figure is recorded, so a loss halt's cancel leaves before the next open (Juno's S12-P05 round 2, R2-P2-1).

    Each cancel made gets its ``halt_cancel`` line (``DecisionWriter.cancel``): the order, the halts that cancel it and
    their policies, so "why was this order cancelled" has a decision trace (Juno's S12-P05 review, P3-3; DE-3). Risk
    names them (``HaltCancel``). Every cancel goes out before any line is written, so a record that cannot be written
    never holds a cancel up (it stops the run after them); an order no longer working (``cancel`` False) gets no line.
    Each cancel made gets its own line, a repeated one too; the executor's ``cancel`` says whether a request left, and
    sends none again while the order's cancel is pending (``Executor.cancel``; Juno's S13-P03 review, P3-5). Anything
    else risk names (a bare id, S12-P05's old contract) stops the run, but only after the cancels and their lines: a
    bare text id is cancelled too, after every ``HaltCancel``, so no valid cancel waits on a malformed one (P3-2).

    A cancel that raises (an executor that breaks its contract, or S13-P08's map of a text id to its ``BrokerRef``)
    never holds another up: each cancel, a ``HaltCancel``'s or a bare id's, is tried on its own, and the first failure
    is kept until every other cancel has gone out and each cancel made has its line. Then the run stops with a
    ``SeamError`` that names the order ids whose cancel raised, raised from that first failure (Juno's S13-P14 review,
    P2-1; round 2 of S13-P03, R2-P3-2, for a bare id). A ``HaltCancel`` whose cancel raised gets no line: whether its
    request left is unknown, and the error names it."""
    cancels = tuple(risk.cancels())  # type: ignore[attr-defined]
    odd = [cancel for cancel in cancels if type(cancel) is not HaltCancel]
    made: list[HaltCancel] = []
    raised: list[str] = []  # the order ids whose cancel raised, in the order tried
    failed: Exception | None = None  # the first of those failures

    def attempt(order_id: str) -> bool:
        nonlocal failed
        try:
            return bool(executor.cancel(order_id))
        except Exception as exc:  # the run stops below, after every other cancel and the lines (P2-1, R2-P3-2)
            log.error("cancelling working order %s raised %s: %s; the other cancels go out first, then the run stops",
                      order_id, type(exc).__name__, exc)
            raised.append(order_id)
            failed = failed or exc
            return False

    for cancel in cancels:
        if type(cancel) is HaltCancel and attempt(cancel.order_id):
            made.append(cancel)
            log.warning("cancelled working order %s: %s (ARCHITECTURE §3.2)", cancel.order_id,
                        ", ".join(f"{h.halt_id} {h.policy.value}" for h in cancel.halts))
    for bare in odd:
        if type(bare) is str and bare.strip():
            log.warning("cancelling working order %s, named by the kill switch without its halts", bare)
            attempt(bare)
    lines = [writer.cancel(cancel, created_at=at) for cancel in made]
    if odd or raised:
        why = [f"the kill switch named a {type(odd[0]).__name__} to cancel, not a HaltCancel: every cancel names its "
               "order, its halts and their policies (S13-P03)"] if odd else []
        if raised:
            why.append(f"cancelling {', '.join(raised)} raised {type(failed).__name__}")
        raise SeamError(f"{'; '.join(why)}. Every other cancel went out first, and each cancel made has its "
                        "halt_cancel line; the run stops here") from failed
    return lines


def _writer(stamp: RunStamp, risk: RiskEngine, ledger: DecisionLedger | None) -> DecisionWriter:
    """The run's decision writer (S13-P03; ``journal.DecisionWriter``), checked before the first event: DEV and
    BACKTEST keep the journal in memory and refuse a ledger; PAPER, LIVE_READ_ONLY and LIVE need the mode's ledger,
    and risk must record its reviews in that same ledger (``risk.ledger``), so a decision and its review are one
    chain that an intent is checked against (DATA_CONTRACTS §3). A wrapper must forward ``ledger``."""
    try:
        writer = DecisionWriter(stamp, ledger)
    except ValueError as exc:
        raise SeamError(str(exc)) from None
    if ledger is not None and getattr(risk, "ledger", None) is not ledger:
        raise SeamError(f"a {stamp.mode} run's risk engine records its reviews in the run's ledger (risk.ledger): a "
                        "decision, its review and its intents are checked against one another in one file per mode")
    return writer


def _decided_earlier(ledger: DecisionLedger | None, earlier: Iterable[Mapping[str, Any]] | None,
                     mode: str) -> list[Mapping[str, Any]]:
    """The decision records of earlier runs, read once before the first event: in PAPER, LIVE_READ_ONLY and LIVE the
    mode's ledger's (S13-P14: a close among their sessions is resumed, never decided again; S14-P02: a held
    position's exit plan is rebuilt from its BUY's); in DEV and BACKTEST the lines of ``earlier``, the journals of
    every earlier run of this replay, in order, each once (none: no earlier run; a replay stopped twice gives both
    earlier journals, since the BUY of a position held across both stops is in the first only: Juno's S14-P02
    review, P3-3). A connected run reads only its ledger, so a journal given beside it is refused, and a ledger that
    cannot be read stops the run before anything is decided."""
    if ledger is None:
        if earlier is None:
            return []
        if isinstance(earlier, (str, bytes, Mapping)):
            raise SeamError("earlier is the journals of every earlier run of this replay, in order, each once: their "
                            "lines, as run() returned them")
        return [line for line in earlier if isinstance(line, Mapping) and line.get("kind") == "decision"]
    if earlier is not None:
        raise SeamError(f"a {mode} run reads its earlier runs' decisions from its mode's ledger only, never from a "
                        "journal given beside it (S14-P02)")
    if not callable(getattr(ledger, "records", None)):
        raise SeamError("a connected run reads its mode's ledger (records) before the first event, so a close an "
                        "earlier process recorded is resumed, never decided twice (S13-P14)")
    return list(ledger.records("decision"))


def _resume(ledger: DecisionLedger, alerts: object | None, event: Event) -> RecordedClose:
    """A close an earlier process recorded (Juno's S13-P03 review, P2-2; DATA_CONTRACTS §3 "Resuming a close"): what
    the ledger holds of it (``resume.recorded_close``), and the operator's alert when anything of it waits: approvals
    no intent names and decisions never reviewed. They are not sent: an earlier process's approval cannot be, since
    only risk issues one in its own process, until S17-P03 sends it through risk's send-time confirm (S13-P07) after
    S14-P07's startup reconciliation. The alert says what happens next to each (``RecordedClose.alert_text``; Juno's
    S13-P14 review, P2-2): a FLATTEN's sale is proposed again at the next close, a REDUCE's approved sale is not (risk
    counts it as sold), and the Orchestrator decides again. The loop then runs the close without the Orchestrator and
    without any decision already recorded: the kill switch's cancels, ``observe_close``, the sales the halts ask for
    that the ledger does not hold yet, and the executor's ratchet (a stop only rises, from the session's close, so a
    second ratchet changes nothing the first made). The alert is telemetry: it never stops the run."""
    found = recorded_close(ledger.records(), event.session)
    if found is None:
        raise SeamError(f"the ledger no longer shows the close of {event.session}, which it held at the start")
    text = found.alert_text()
    if found.waiting:
        log.error("%s", text)
        try:
            if alerts is not None:
                alerts.add(f"resume:{event.session.isoformat()}", text,  # type: ignore[attr-defined]
                           urgent=True, at=event.at)
        except Exception as exc:  # telemetry never stops the run
            log.error("the resume alert for the %s close failed: %s: %s", event.session, type(exc).__name__, exc)
    else:
        log.warning("%s", text)
    return found


def _alert_holds(proposals: list[Proposal], alerts: object, at: dt.datetime) -> None:
    """Juno's S11-P04 review, P2-3: in PAPER and LIVE a HOLD kept for unreadable earnings data or a missing exit plan
    tells the operator (D19), so neither is only a reason code. Telemetry: it never stops the run."""
    for p in proposals:
        if p.action is not Action.HOLD:
            continue
        for reason in p.reasons:
            if reason.code in ALERT_CODES:
                alerts.add(f"hold:{p.decision_id}:{reason.code}",  # type: ignore[attr-defined]
                           f"{p.security_id} is held without a full plan on {p.session.isoformat()}: {reason.text} "
                           f"({reason.code})", urgent=False, at=at)


def run(events: Iterable[Event], clock: EventClock, view: MarketView, orchestrator: Orchestrator,
        executor: Executor, risk: RiskEngine, research: ResearchView | None = None,
        earnings: EventsView | None = None, requests: ReportRequester | None = None, *,
        engine_version: str | None = None, config_hash: str | None = None,
        alerts: object | None = None, ledger: DecisionLedger | None = None,
        earlier: Iterable[Mapping[str, Any]] | None = None) -> list[dict[str, object]]:
    """Drive one Orchestrator through the events, every proposal through risk, and only approvals to the executor.
    Returns the journal: one ``decision`` line per proposal (NO_TRADE included), one ``risk_review`` line per proposal
    with legs and one ``halt_cancel`` line per kill-switch cancel, in the order they happened, each in the ledger's
    stored form (``velocity.engine.journal``):
    ``json.dumps`` takes it, and a line the ledger would refuse stops the run before any order (F9). So does a second
    decision with an id already decided in the run, compared as the record keeps it (account-shaped text masked), so a
    clash the ledger would refuse stops at the seam (``SeamError``; Juno's S11-P03 round 8, R8-1).

    ``clock`` is ``SimClock`` (DEV, BACKTEST) or ``RealClock`` (PAPER, LIVE): either is moved to each event, and its
    now is that event's time, so the views read what was known at the event (F11). ``RealClock`` also refuses an
    event the wall time has not reached, or whose window has passed (J2). ``engine_version`` (the release or git
    commit) and ``config_hash`` (the settings' hash) go on every decision line; a PAPER, LIVE_READ_ONLY or LIVE run
    must give both, and the other checks before the first event are ``_stamp``'s (one mode per run, a risk_hash, no
    vintage outside DEV and BACKTEST).

    ``requests`` (S11-P03; RI-7): after each close's approvals are submitted (and ``on_close``), the engine asks it for
    a fresh SI2601 report wherever a decision's reasons say one may help (``wiring.ask_for_reports``). A failed
    request, whatever it raises, is logged and the run goes on, so telemetry can never drop an approved order (Juno's
    S11-P03 review, P2-1). Only a PAPER or LIVE executor may get one that records anything: any other is refused unless
    it is ``NoRequests``, so a replay never writes into the live request list (Juno's S06-P02 review, should-fix 6).

    An orchestrator that prices its BUYs with a cost schedule (``fees``, as ``EntryRules``) must use the one the
    executor books (``schedule``, as ``SimExecutor``), or the run stops before its first event (Juno's S11-P03 round-2
    review, R2-1). Risk's schedule (``fees``, as ``Risk``) must be no cheaper than the executor's in any field (it may
    be costlier: ``costs.minimum_always``), or the run stops there too, so a sensitivity run cannot book wider
    slippage than risk plans for (Juno's S12-P03 review, P2-1). An executor without a schedule (paper and live: IBKR
    books the real costs) is not compared. Against one with a schedule, every risk engine must have ``fees``, as it
    must have ``bound_to`` and ``halts``, so a wrapper cannot hide the check; ``None`` says it plans no costs (the
    approve-all stub, a test fake). No risk engine is exempt from these by its ``stub`` label, the stub included: it
    answers ``bound_to`` True (it reads nothing), and the label only refuses a non-simulated executor (Juno's S12-P02
    round 2, N-R2-1).

    ``alerts`` (S12-P05): the operator's alert outbox of the run's own mode (``velocity.reporting.alerts.Alerts``),
    by default the risk engine's (``Risk.alerts``); in PAPER and LIVE the loop records there each HOLD the operator
    must hear about (``ALERT_CODES``; Juno's S11-P04 review, P2-3), and a PAPER or LIVE run without one stops before
    its first event, so such a HOLD is never only a reason code.

    ``ledger`` (S13-P03): the mode's decision ledger (``velocity.ledger.AppendLog``, opened for the run's mode). In
    PAPER, LIVE_READ_ONLY and LIVE each decision's record (``journal.decision_record``) is appended to it before risk
    reviews the decision, and each kill-switch cancel's record after the cancel (``journal.DecisionWriter``); a failed
    append raises, so that decision is never reviewed and nothing of its close is sent. Such a run stops before its
    first event without the ledger, with one of another mode, or when risk does not record its reviews in that same
    ledger (``risk.ledger``): a decision, its review and its intents are checked against one another in one file.
    DEV and BACKTEST keep the journal in memory and refuse a ledger.

    **Resuming a close** (S13-P14; Juno's S13-P03 review, P2-2): a close whose decisions the ledger already holds when
    the run starts (an earlier process recorded them and died inside the close; ``RealClock`` lets a CLOSE run until
    the next session's open) is resumed, not decided again: the Orchestrator is not asked, and only the kill switch's
    sales the ledger does not hold yet (a FLATTEN ordered since the crash) are recorded, reviewed and submitted, beside
    the cancels, ``observe_close`` and the executor's ratchet; the operator is told what happens next to each approval
    not sent and each decision not reviewed (``_resume``).
    Nothing recorded is recorded, reviewed or submitted twice. A second event of a close this run already met is
    decided as usual, so the writer refuses it; a decision id recorded at an earlier close and proposed again stops
    the run at the ledger.

    **Exit plans across a restart** (S14-P02; DATA_CONTRACTS §3 ``plan``): a position opened by a BUY this run did not
    approve (the executor's ``opened()`` names it) gets the plan that BUY carried, rebuilt from its decision record as
    ``journal.decision_record`` wrote it (``velocity.engine.plans``), never recomputed; the rebuild sends nothing, so a
    working stop stays where it rests. The records are the mode's ledger's in PAPER, LIVE_READ_ONLY and LIVE, and in
    DEV and BACKTEST ``earlier``: the journals of every earlier run of this replay, in order, each once (refused
    beside a ledger). A record that cannot be found or read, or one found twice, leaves the position ``NO_EXIT_PLAN``
    with an urgent alert (``_rebuild_plans``). So a replay stopped and run on from the same executor, once or more,
    with every earlier journal as ``earlier`` decides and exits as the run without the stops (ADR-006)."""
    if alerts is None:
        alerts = getattr(risk, "alerts", None)
    if alerts is not None and getattr(alerts, "mode", None) != getattr(executor, "mode", None):
        raise SeamError("the alert outbox is the run's own mode's: a replay never writes the live outbox")
    if requests is not None and type(requests) is not NoRequests and getattr(executor, "mode", None) not in ("PAPER",
                                                                                                             "LIVE"):
        raise SeamError("only a PAPER or LIVE run may write the report request list; give any other NoRequests")
    executor_view = getattr(executor, "view", None)  # an executor that reads through a view must share the clock
    risk_bound = getattr(risk, "bound_to", None)  # so must risk's own views (Risk.bound_to; S12-P02 review S1)
    # Juno's S12-P02 round 2, N-R2-1: no check is skipped on a label. Every risk engine answers bound_to, fees and
    # halts, the approve-all stub too (True, None, None); the stub label, or the stub's type, only ever refuses.
    stub = type(risk) is ApproveAllRisk or bool(getattr(risk, "stub", False))
    if not callable(risk_bound):  # fail closed: a wrapper must forward it
        raise SeamError("a risk engine must say whether its views read on the run's clock (bound_to), the approve-all "
                        "stub too: a label exempts nothing (N-R2-1)")
    if not view.bound_to(clock) or (research is not None and not research.bound_to(clock)) \
            or (earnings is not None and not earnings.bound_to(clock)) \
            or (executor_view is not None and not executor_view.bound_to(clock)) \
            or risk_bound(clock) is not True:
        raise SeamError("the views must read on the run's own clock, or the backtest would see the future")
    if stub and getattr(executor, "mode", None) not in SIM_MODES:
        raise SeamError("the approve-all stub may drive only a DEV or BACKTEST executor")
    fees, booked = getattr(orchestrator, "fees", None), getattr(executor, "schedule", None)
    if fees is not None and booked is not None and fees != booked:  # Juno's S11-P03 round-2 review, R2-1
        raise SeamError(f"the rules price a BUY's bound with {fees}, the simulator books {booked}: a cash-bound BUY "
                        "would cost more than the cash. Build both from one settings call (EntryRules.from_settings, "
                        "Schedule.from_settings)")
    if booked is not None and not hasattr(risk, "fees"):  # fail closed: a wrapper must forward it
        raise SeamError("a risk engine must name the cost schedule it plans losses with (fees; None for one that "
                        "plans none, such as the approve-all stub or a test fake)")
    priced = getattr(risk, "fees", None)  # Juno's S12-P03 review, P2-1: never cheaper, so not equality
    cheaper = cheaper_fields(priced, booked) if priced is not None and booked is not None else []
    if cheaper:
        raise SeamError(f"risk plans losses with {priced}, cheaper in {', '.join(cheaper)} than the simulator books "
                        f"{booked}: a stop-out would lose more than risk planned. Build both from one settings call "
                        "(Risk.from_settings, Schedule.from_settings)")
    stamp = _stamp(orchestrator, executor, risk, clock, view, engine_version, config_hash)
    if not hasattr(risk, "halts"):  # fail closed: a wrapper must forward the kill switch (S12-P05)
        raise SeamError("a risk engine must name its halt book (halts; None for one that keeps none, such as the "
                        "approve-all stub or a test double)")
    kill_switch = getattr(risk, "halts", None) is not None
    if kill_switch and not all(callable(getattr(risk, hook, None)) for hook in KILL_SWITCH):
        raise SeamError(f"a risk engine with a halt book drives the kill switch ({', '.join(KILL_SWITCH)}): a wrapper "
                        "must forward all three, or the halts' cancels and sales would never happen")
    if alerts is None and stamp.mode in ("PAPER", "LIVE"):
        raise SeamError(f"a {stamp.mode} run tells the operator about a HOLD without earnings data or an exit plan "
                        "(D19; Juno's S11-P04 review, P2-3): give it the alert outbox, or a risk engine that has one")
    writer = _writer(stamp, risk, ledger)
    decided = _decided_earlier(ledger, earlier, stamp.mode)
    # closes an earlier process recorded: resumed, never decided again (S13-P14); a replay resumes none
    recorded = frozenset(str(r.get("as_of")) for r in decided) if ledger is not None else frozenset()
    before = EarlierDecisions.of(decided, stamp.mode)  # the BUYs a held position's plan is rebuilt from (S14-P02)
    handled: set[dt.date] = set()  # closes this run met: a second event of one is never a resume
    risk_hash_of_run = getattr(risk, "risk_hash", None)  # 64 hex outside DEV and BACKTEST (_stamp); a veto names it
    journal: list[dict[str, object]] = []
    # decision_id -> the exit plan of a BUY risk approved in this run (S11-P04), None for one that carried none; or the
    # plan rebuilt from an earlier run's record of the BUY (S14-P02), None when it could not be
    plans: dict[str, ExitPlan | None] = {}
    for event in events:
        clock.advance(event)
        if kill_switch:  # before anything works or is decided (ARCHITECTURE §3.2); at a close also before the figure,
            # so a halt already set cancels even if recording the figure fails
            journal += _cancel_halted(risk, executor, writer, event.at)
        if event.phase is Phase.OPEN:
            executor.on_open(event.session)
            continue
        if kill_switch:
            risk.observe_close(event.session)  # type: ignore[attr-defined]  # every close, a quiet one included
            # a loss halt this close just tripped cancels the working entries now, hours before the next open: on the
            # live path the OPEN event comes only at 09:30, after a resting GTC entry has met the opening auction
            # (Juno's S12-P05 round 2, R2-P2-1)
            journal += _cancel_halted(risk, executor, writer, event.at)
        # an earlier process recorded this close and died inside it (Juno's S13-P03 review, P2-2): resumed, never
        # decided again; a second event of a close this run met is decided as usual, so the writer refuses it
        resume = event.session.isoformat() in recorded and event.session not in handled
        resumed = _resume(ledger, alerts, event) if resume else None  # type: ignore[arg-type]  # only with a ledger
        handled.add(event.session)
        holdings = executor.holdings()
        positions: dict[str, Held] = {}
        if any(q > 0 for q in holdings.values()):
            opened = executor.opened()
            _rebuild_plans(plans, before, opened, holdings, alerts, event.at)  # S14-P02: before any decision reads one
            positions = _positions(opened, holdings, plans, clock, event.session)
        ctx = DecisionContext(event.session, event.at, view, research, holdings, executor.cash(),
                              executor.working_orders(), earnings, positions=positions)
        state = portfolio_state_ref(ctx)  # what this close's decisions saw of the portfolio
        # every proposal fixed before any review (finding 3); the kill switch's sales first, so risk reviews them first
        sales = risk.kill_sales(event.session) if kill_switch else []  # type: ignore[attr-defined]
        if resumed is None:
            proposals = list(sales) + list(orchestrator.decide(ctx))
        else:  # only the kill switch's sales not yet recorded (a FLATTEN ordered since): nothing recorded twice
            proposals = [p for p in sales if type(p) is not Proposal or mask_accounts(p.decision_id)
                         not in resumed.decisions]
        approvals: list[Approval] = []
        for proposal in proposals:
            if type(proposal) is not Proposal:
                raise SeamError(f"decide() returned a {type(proposal).__name__}, not a Proposal")
            if proposal.session != event.session:
                raise SeamError(f"{proposal.decision_id} is for {proposal.session}, decided on {event.session}")
            # in PAPER, LIVE_READ_ONLY and LIVE the record is in the mode's ledger when this returns, before its
            # review; a failed append raises here (S13-P03). An id already decided in the run, compared as the record
            # keeps it (account-shaped text masked), stops the run before any append (Juno's S11-P03 round 8, R8-1)
            try:
                line = writer.decision(proposal, created_at=ctx.now, portfolio_state_ref=state,
                                       position=position_of(ctx, proposal.security_id))  # never raises (P2-3)
            except DuplicateDecision as exc:
                raise SeamError(str(exc)) from None
            journal.append(line)
            if not proposal.legs:
                continue
            verdict = risk.review(proposal)
            _check_verdict(proposal, verdict, stamp.mode)
            # the run's one mode (risk's and the executor's, _stamp) and the reviewing engine's hash, as it records them
            risk_hash = verdict.risk_hash if type(verdict) is Approval else risk_hash_of_run
            journal.append(stored(review_line(proposal, verdict, engine=getattr(risk, "name", type(risk).__name__),
                                              mode=stamp.mode, risk_hash=risk_hash, created_at=ctx.now)))
            if type(verdict) is Approval:
                approvals.append(verdict)
                if proposal.action is Action.BUY:  # the plan made at entry, followed until the position is flat (OR-3);
                    plans[proposal.decision_id] = proposal.plan  # None kept too: decided here, nothing to rebuild
        executor.submit(approvals, event.session)
        executor.on_close(event.session)
        if stamp.mode in ("PAPER", "LIVE"):
            try:
                _alert_holds(proposals, alerts, ctx.now)
            except Exception as exc:  # telemetry never stops the run
                log.error("hold alerts after the %s close failed, the run goes on: %s: %s", event.session,
                          type(exc).__name__, exc, exc_info=True)
        if requests is not None:  # telemetry, after the orders: it reads the proposals and changes none of them
            try:
                ask_for_reports(proposals, requests)
            except Exception as exc:  # no request error may stop the run (Juno's S11-P03 review, P2-1)
                # wiring logs the expected failures (REQUEST_ERRORS) itself; anything here is unexpected, so an
                # ERROR with its traceback, never a quiet line
                log.error("report requests after the %s close failed, the run goes on: %s: %s", event.session,
                          type(exc).__name__, exc, exc_info=True)
    return journal
