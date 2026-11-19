"""The exit plan: a protective trailing stop, a time limit and the sale before an earnings release (S11-P04; OR-1, OR-3,
OR-6, ADR-018, ADR-019). Version ``exit.v1``.

Pure decision code, like ``entry.py``: it reads only its ``DecisionContext`` and returns ``Proposal``s. Risk reviews
every EXIT and keeps the final veto (OR-7).

**The plan is made at entry and followed until the position is flat** (PRODUCT §6: HOLD, TRIM and EXIT follow the plan
made at entry). Every BUY of the trade plan carries ``PLAN`` (``Proposal.plan``); the engine records it when risk
approves the BUY and hands it back with the position (``ctx.positions``: the BUY, its first fill's session, the
sessions held). The exit rules act on that recorded plan and on nothing else: never on new research, a new SI2601
verdict or a price signal, so no exit is "a new opinion mid-trade". They read ``ctx.holdings``, ``ctx.working``,
``ctx.positions`` and, for the release, ``ctx.events``; never ``ctx.research`` or ``ctx.market``.

**The plan, exit.v1:**
- **Protective stop:** the BUY's 3 x ATR(14) trailing stop (entry.v1's protective leg; VH-02 INCONCLUSIVE, kept as a
  risk control, not an edge). It rests at the broker from the entry's first fill and is ratcheted there: in the
  backtest at each close, never with an intraday high and never lower, applying from the next session
  (``velocity/engine/fills.py``); live by the daily amend (ADR-017 rule 6). Decision code never moves it.
- **Time limit:** sold at the open after ``HOLD_SESSIONS`` (20) sessions held, the session of the first fill counted
  as one: bought at the open of session e, sold at the open of e + 20, as the study control ("buy at the next open,
  sell 20 sessions later": VH_COMMON, VH-02's control, VH-06's hold) does. ADR-019's window is this hold + 1 (21).
- **Before an earnings release:** sold at the open before the expected reaction session (ADR-019's PROPOSED default),
  a risk rule for release dates that move or are learned after entry: a calendar row fetched later or moved earlier,
  or a date turning OVERDUE. A decision at the close sells at the next open, so it sells when the reaction comes
  within ``RELEASE_LEAD`` (2) sessions after the close, or when the release is OVERDUE (it may come at any open).
  **VH-06 did not price it in this form** (Juno's S11-P04 review, P2-2): arm C decided once, at entry, and its 85.8%
  cut and -23.0 bp are for signals with no blackout. Behind entry.v1's 21-session blackout no expected reaction falls
  inside the hold at entry, so for those positions arm C equals the control; in a backtest, which sees SEC estimates
  only (they move only when a release is filed), this leg should not fire at all (INFERRED from the code), and S11-P06's
  report counts the ``EARNINGS_AHEAD`` exits. A stock with no known or estimated date is held, as VH-06's arm C held
  it; one whose earnings data cannot be read (``LookupError``, or the ``ValueError`` of an id that is not a US
  listing) is held too, and the decision says so; any other error stops the run (Juno's S11-P04 review, P2-3).
- **No TRIM:** no study supports a partial exit, so exit.v1 never proposes one. A TRIM of another rule set is
  market-on-open only (ADR-018 rule 3; ``Proposal``).

Every exit is a full EXIT, market-on-open, for every share held. The executor puts it in the position's OCA group with
the stop, so only one of them sells, and it cancels a working entry in the security (ADR-018 rule 3; ``SimExecutor``).

**Evidence:** none of this claims an edge. The trail plus a 20-session limit is not the arm VH-02 tested (trail plus
40 sessions; it did not beat holding 20, and the shorter, priced horizon is kept), so the combination as used is
priced only by the edge test of the rules as traded (S11-P06, Gate D). PROPOSED until Juno's review.

**Re-entry:** after any exit the entry rules decide the stock afresh, and nothing remembers a closed trade. After a
time-limit exit they cannot buy it again on the run they bought it on while ``research_stale_days`` (14 days) is
shorter than the hold (20 sessions, about 28 days), and after a sale before a release the entry blackout holds them
back until the release has passed (INFERRED from the two settings). **After a stop-out they can:** the close after the
trail fires, a run that is still fresh gives a second BUY (PROVEN, Juno's S11-P04 review, P2-1, probe p9). The control
and every VH arm trade a signal once, so that second trade is unpriced; S11-P06's pre-registration decides between one
BUY per SI2601 run and a registered re-entry (backlog task).

**What this leaves out:** the live amend of the stop and the OCA group at IBKR (S13; OCA behaviour on a partial fill
is UNVERIFIED until the S17 paper runs).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from typing import Any, Mapping

from velocity.data.earnings import Blackout
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.orchestrator.types import (Action, DecisionContext, ExitPlan, Held, Leg, Orchestrator, Proposal,
                                         Reason)

VERSION = "exit.v1"

# Fixed by the studies these rules come from, not tunable knobs: changing one is a new rule, with its own study.
HOLD_SESSIONS = 20  # the control's horizon (VH_COMMON; VH-02's control; VH-06's HOLD): ADR-019's window is this + 1
RELEASE_LEAD = 2  # sell at the next open when the reaction is at most this many sessions after the close (arm C)
PLAN = ExitPlan(VERSION, HOLD_SESSIONS, exit_before_release=True)

# Reason codes. EXIT codes decide the action; the others are HOLD's reasons and records.
TIME_LIMIT = "TIME_LIMIT"
EARNINGS_AHEAD = "EARNINGS_AHEAD"
PLAN_HOLD = "PLAN_HOLD"
EXIT_WORKING = "EXIT_WORKING"
NO_EXIT_PLAN = "NO_EXIT_PLAN"
NO_PROTECTIVE_STOP = "NO_PROTECTIVE_STOP"
EARNINGS_DATE_UNKNOWN_HELD = "EARNINGS_DATE_UNKNOWN_HELD"
EARNINGS_NO_DATA_HELD = "EARNINGS_NO_DATA_HELD"
EXIT_PLAN = "EXIT_PLAN"

EVIDENCE: Mapping[str, str] = {
    TIME_LIMIT: "the control's horizon: buy at the next open, sell 20 sessions later (OR-3, OR-4; VH_COMMON, VH-02's "
                "control, VH-06's hold); VH-02's arm A (3 x ATR trail + 40 sessions) did not beat it (INCONCLUSIVE, "
                "+0.04% per signal week), so the priced 20-session horizon is kept; ADR-019's window is it + 1",
    EARNINGS_AHEAD: "risk rule: ADR-019's PROPOSED default for held names (Juno's S11-P03 review, P2-3b), for release "
                    "dates that move or are learned after entry; not priced by VH-06 in this form: arm C (INCONCLUSIVE; "
                    "85.8% fewer 10%+ earnings-gap trades, -23.0 bp) decided once at entry, on signals with no blackout "
                    "(Juno's S11-P04 review, P2-2); S11-P06 counts these exits",
    PLAN_HOLD: "constraint: PRODUCT §6 (HOLD follows the plan made at entry; no new opinion mid-trade)",
    EXIT_WORKING: "constraint: ARCHITECTURE §4 (no stacking: one working exit per security)",
    NO_EXIT_PLAN: "constraint: OR-1 (a BUY comes with its exit plan); a position without one is held under its "
                  "protective stop and flagged, never sold on a new opinion (PRODUCT §6); in PAPER and LIVE it alerts "
                  "the operator (S12-P05 task), and a restart rebuilds the plans from the ledger (S14 task)",
    NO_PROTECTIVE_STOP: "constraint: RK-4, ADR-018 Invariant S (every position has one protective stop); a record for "
                        "the operator and reconciliation, which act on it (ARCHITECTURE §5.2)",
    EARNINGS_DATE_UNKNOWN_HELD: "VH-06's arm C as registered: a signal with no known or estimated date was held to "
                                "the horizon (ADR-019 blocks such entries; this is a held name)",
    EARNINGS_NO_DATA_HELD: "PROPOSED, accepted for DEV and BACKTEST (Juno's S11-P04 review, P2-3): earnings data that "
                           "cannot be read is no reason to sell (a sale no study priced, OR-3, OR-4); the protective "
                           "stop and the time limit still apply, and the decision says so; in PAPER and LIVE it alerts "
                           "the operator (S12-P05 task)",
    EXIT_PLAN: "OR-1, OR-3: every BUY of the trade plan carries exit.v1 (trail, time limit, sale before a release)",
}


def decision_id(session: dt.date, security_id: str) -> str:
    """One exit decision per held security per close."""
    return f"{session.isoformat()}/{security_id}/{VERSION}"


def plan_text(plan: ExitPlan) -> str:
    before = "; sold at the open before an expected earnings release" if plan.exit_before_release else ""
    return (f"exit plan {plan.version}: the protective trailing stop rests from the first fill; sold at the open after "
            f"{plan.hold_sessions} sessions held{before}")


class ExitRules:
    """The exit rules (S11-P04). ``decide`` is pure, and it decides every held security, from the plan recorded at its
    entry: HOLD, or EXIT at the next open. ``plan`` is the plan new BUYs carry (``TradePlan``)."""

    name = VERSION
    fees = None  # prices no BUY: run()'s fee check needs every orchestrator to say so (R3-4)

    def __init__(self, plan: ExitPlan = PLAN) -> None:
        if type(plan) is not ExitPlan:
            raise ValueError("plan is an ExitPlan")
        self._plan = plan

    @property
    def plan(self) -> ExitPlan:
        return self._plan

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return [self._held(ctx, sid, quantity) for sid, quantity in sorted(ctx.holdings.items()) if quantity > 0]

    def _held(self, ctx: DecisionContext, sid: str, quantity: int) -> Proposal:
        position: Held | None = ctx.positions.get(sid)
        plan = position.plan if position is not None else None
        versions = {"exit": VERSION} | ({"plan": plan.version} if plan is not None else {})
        working = ctx.working.get(sid, ())
        notes: list[Reason] = []
        if not any(o.leg == "protective" for o in working):
            notes.append(Reason(NO_PROTECTIVE_STOP, f"no protective stop is working on the {quantity} shares held"))

        def hold(*why: Reason) -> Proposal:
            return Proposal(decision_id(ctx.session, sid), ctx.session, sid, Action.HOLD, why + tuple(notes),
                            feature_versions=versions)

        if any(o.leg == "exit" for o in working):
            return hold(Reason(EXIT_WORKING, "an exit is already working: nothing is stacked on it"))
        if position is None or plan is None:
            opened = "" if position is None else f" (opened by {position.decision_id} on {position.opened})"
            return hold(Reason(NO_EXIT_PLAN, f"no exit plan was recorded at entry{opened}: held under its protective "
                                             "stop, flagged for the operator; never sold on a new opinion"))
        exits: list[Reason] = []
        if position.sessions >= plan.hold_sessions:
            exits.append(Reason(TIME_LIMIT, f"held {position.sessions} sessions since {position.opened.isoformat()}, "
                                            f"the plan's time limit is {plan.hold_sessions}: sold at the next open"))
        if plan.exit_before_release:
            exits += self._release(ctx, sid, notes)
        if exits:
            leg = Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, quantity, tif=TimeInForce.DAY)
            return Proposal(decision_id(ctx.session, sid), ctx.session, sid, Action.EXIT, tuple(exits) + tuple(notes),
                            legs=(leg,), feature_versions=versions)
        return hold(Reason(PLAN_HOLD, f"held {position.sessions} of {plan.hold_sessions} sessions under "
                                      f"{plan.version}: no exit condition of the plan is met"))

    @staticmethod
    def _release(ctx: DecisionContext, sid: str, notes: list[Reason]) -> list[Reason]:
        """ADR-019 for a held name, through ``ctx.events`` (never a time of its own)."""
        try:
            answer: Blackout = ctx.events.reacts_within(sid, RELEASE_LEAD)  # type: ignore[union-attr]
        except (LookupError, ValueError) as exc:  # no earnings view, a security the source cannot map, an id that is
            # not a US listing: held, and said so. Any other error is a defect and stops the run (Juno's S11-P04
            # review, P2-3: a broad catch turned a bug into a silent hold)
            notes.append(Reason(EARNINGS_NO_DATA_HELD, f"the earnings data for {sid} could not be read "
                                                       f"({type(exc).__name__}): held under its stop and time limit"))
            return []
        if answer.state == "UNKNOWN":
            notes.append(Reason(EARNINGS_DATE_UNKNOWN_HELD, "no known or estimated release date: held (VH-06's arm C)"))
            return []
        if answer.state != "BLOCKED":
            return []
        release = answer.release
        if release is None:  # no closed session to count from: no reading
            notes.append(Reason(EARNINGS_NO_DATA_HELD, "the release could not be counted from a closed session: held"))
            return []
        return [Reason(EARNINGS_AHEAD, f"earnings {release.source.lower()} for {release.day.isoformat()}, reacting "
                                       f"{release.reaction.isoformat()}: sold at the open before it (ADR-019, VH-06 "
                                       "arm C)")]


class TradePlan:
    """The rules as traded: an entry rule set (entry.v1's ``EntryRules``) with the exit plan (S11-P04).

    - The exit rules decide every held security; the entry rules' decisions on those securities are dropped (entry.v1
      gives them HOLD, "no adds"), so each security gets one decision per close.
    - Every BUY carries the exit plan (``Proposal.plan``, OR-1) and says so in its reasons.
    - Exits come first in the list, so risk reviews them before any BUY.
    - ``fees`` is the entry rules' cost schedule, which ``run()`` checks against the simulator's. The entry rules must
      name it (``None`` for rules that price no BUY), or the plan is not built: a default here would hide a schedule
      from that check (Juno's S11-P03 round 3, R3-4; ambiguity fails closed).

    Entry rules run alone set no plan: their positions hold until the trail fires, through any earnings release more
    than ADR-019's window after entry (Juno's S11-P03 review, P2-3)."""

    def __init__(self, entries: Orchestrator, exits: ExitRules | None = None) -> None:
        if not hasattr(entries, "fees"):
            raise ValueError("the entry rules must name the cost schedule they price a BUY's bound with (fees; None "
                             "for rules that price none), so run() can check it against the simulator's (R3-4)")
        self._entries = entries
        self._exits = exits if exits is not None else ExitRules()
        self.name = f"{getattr(entries, 'name', type(entries).__name__)}+{self._exits.name}"

    @property
    def fees(self) -> Any:
        """The entry rules' cost schedule (None when they price nothing)."""
        return self._entries.fees  # type: ignore[attr-defined]  # named, checked when the plan was built

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        exits = self._exits.decide(ctx)
        held = {p.security_id for p in exits}
        plan = self._exits.plan
        out = list(exits)
        for p in self._entries.decide(ctx):
            if p.security_id in held:
                continue
            if p.action is Action.BUY:
                p = replace(p, plan=plan, reasons=p.reasons + (Reason(EXIT_PLAN, plan_text(plan)),),
                            feature_versions={**p.feature_versions, "exit": self._exits.name})
            out.append(p)
        return out
