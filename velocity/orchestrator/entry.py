"""Entry decisions: an SI2601 candidate to BUY, WATCH or NO TRADE (S11-P03; OR-1, OR-2, OR-4, OR-6, OR-8, RI-3, RI-4,
ADR-013 rule 4, ADR-019). Version ``entry.v1``.

Pure decision code. It reads only the clock-bound views in its ``DecisionContext`` (ARCHITECTURE §4.4), returns
``Proposal``s, and holds no broker, risk engine or report requester. No LLM is anywhere in it (OR-8). Risk reviews
every BUY and keeps the final veto (OR-7): nothing here is a permission risk does not check again.

**One decision per security per close**, for every fresh SI2601 run the research view lists. A run Velocity cannot
place on a US listing gets NO TRADE too, so every candidate is explained (OR-6), under an id that stays unique once
the record masks account-shaped text (``unmatched_id``; Juno's S11-P03 round 8, R8-1). A decision collects every
reason that applies. Any NO TRADE reason makes it NO TRADE; otherwise any WATCH reason makes it WATCH; otherwise it is
a BUY.
- **NO TRADE** (not eligible): no US listing; research missing, doubted or on another security; SI2601 says avoid;
  closed bars missing, suspect or too short; below the liquidity floor; no earnings data, or no known release date;
  no cash for one share; no stop can be set.
- **WATCH** (eligible, waiting for permission): provisional research; a newer run of the company was rejected;
  SI2601's verdict is not a buy; the earnings blackout; an order still working.
- **HOLD:** the security is held already. No adds; S11-P04 manages a position against its entry plan.

**A leak stops the run** (master prompt §19; Juno's S12-P06 round 2, R2-P3-3). A research or market read the views
refuse (``LookAheadError``: a run first seen after the decision time, or a bar of a session not yet closed) raises from
``decide``, as it does from risk's reads, and ``run()`` stops. It is never recorded as ``RESEARCH_UNREADABLE`` or
``MARKET_DATA``, so a study on a broken provider or store cannot read as "the rule found nothing". Any other read that
fails is still a NO TRADE that says so. As with risk's refused reads, the close's other proposals, the kill switch's
sales and the exits included, are then not sent: the positions' protective stops keep resting at the broker (ADR-017).

**The BUY** (OR-1): buy at the next open, the study control (OR-4; VH-03 FAILED for a pullback limit), with a 3 x ATR(14)
trailing stop as a risk control (VH-02 INCONCLUSIVE). SI2601's entry zone and stop are kept only as agree or disagree
(RI-3): neither changes the order. The quantity is an upper bound for risk, which sizes it (S12-P02): the whole shares
an even split of the cash over this close's BUYs pays for at the newest close, slippage and fees included (Juno's
S11-P03 review, P1-1). BUYs come first, the newest research run first (no ranking rule has passed a study; the order
only decides which BUY risk reviews first).

**Evidence:** every reason code has its entry in ``EVIDENCE``: a study verdict, the control, or a constraint (a
requirement or an ADR). None claims an edge, and Gate D is not met (docs/studies/VH_VERDICT_READING_2026-10-14.md).
The rule set is PROPOSED until Juno's review of S11-P03; SI2601's verdict as the permission is the one rule with no
study or constraint behind it (it only removes trades), and its vocabulary is UNVERIFIED until the Mac re-run.

**T3 monitoring** (Remy's T3 note of 2026-11-05, asks 1 and 2; neither changes a rule): a ``RESEARCH_AMBIGUOUS``
decision records the runs that keep it there (``research["competing_runs"]``: company key and name, ISIN,
``generated_at``, days until stale) and the security's own runs it doubts (``research["doubted_runs"]``, each by its
file, ``Candidate.file_ref``; Juno's S11-P07 round 8, R8-1), and ``velocity.reporting.collisions`` reads the journal
for a second other-company run that arrives while the first still blocks the name: a ticker collision, fixed at the
source.

**The research lookup** passes the security's ISIN with its IBKR listing name (``ResearchView.listing_name``; Juno's
S06-P11 review, should-fix 4). A provider that keeps no names gives none, and the lookup by the ISIN alone is the
stricter one, so it fails closed. The doubt check stays nameless, as the risk gate's, so a name never lets a BUY
through that the gate would veto, and whenever the ISIN alone reads AMBIGUOUS the decision stays
``RESEARCH_AMBIGUOUS`` with its report request: the name changes only the record (Juno's S11-P03 round 4, R4-1).

**The record** (OR-6; Juno's S11-P03 review, P3-6, round 2, R2-3): ``inputs`` holds the values the rules read (the
listing name, the close and the sessions of history, the 20-session average dollar volume, ATR(14) and the trail, the
earnings answer with its window, and a BUY's cash split), and ``feature_versions`` holds the knob values next to the
rule versions (``knob:<name>`` as in ``config/knobs.toml``: the liquidity floor, the slippage the BUY bound pays, and
the blackout window the earnings answer was counted with). The BUY's reasons say the dollar volume, the ATR and the
window too.

**What this slice leaves out** (S11-P03 backlog): Remy's split-ex-date task, and the bounded form of "buy at the next
open" that PAPER and LIVE need: risk vetoes a market-on-open entry there (``ENTRY_UNBOUNDED``), so this rule's BUYs
reach orders only in DEV and BACKTEST until a bounded entry is pre-registered and checked against the control.

**The exit plan is S11-P04's** (``velocity.orchestrator.exits``): ``TradePlan(EntryRules())`` attaches exit.v1 to
every BUY (the trail, a 20-session time limit and the sale before an expected release) and decides every held name.
**Run alone, entry.v1 sets no exit plan:** its positions hold until the 3 x ATR trail fires, so a backtest of
``EntryRules`` alone holds through any earnings release more than ADR-019's 21-session window after the entry, and its
report must say so (Juno's S11-P03 review, P2-3c).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_FLOOR, Decimal
from typing import Any, Mapping, Sequence

from velocity.data.bars import Bar
from velocity.data.earnings import Blackout
from velocity.data.universe import MIN_DOLLAR_VOLUME_20D, MIN_PRICE, ticker_of
from velocity.data.volume import STORED_LOT, TIER_START, round_lot
from velocity.engine.costs import Schedule, cost, outlay
from velocity.engine.fills import Kind, Side
from velocity.engine.view import LookAheadError
from velocity.features.research import VERSION as RESEARCH_VERSION
from velocity.features.research import research_features
from velocity.features.volatility import VERSION as VOL_VERSION
from velocity.features.volatility import atr
from velocity.orchestrator.types import MAX_LEG_QUANTITY, Action, DecisionContext, Leg, Proposal, Reason
from velocity.reporting.redact import mask_accounts
from velocity.research.provider import (NEWER_RUN_REJECTED, Candidate, competing_runs, competing_text,
                                        possible_replacements)

VERSION = "entry.v1"

# Fixed by the studies these rules come from, not tunable knobs: changing one is a new rule, with its own study.
HISTORY_SESSIONS = 252  # VH_COMMON (2026-10-12 clarification): every VH signal had 252 sessions of history
LIQUIDITY_SESSIONS = 20  # the 20-session average dollar volume of the liquidity floor (DE-2, ADR-009, VH_COMMON)
ATR_SESSIONS = 14  # ATR(14), the simple mean of 14 true ranges, as the VH studies computed it (VH_COMMON Changes)
TRAIL_ATR = Decimal(3)  # VH-02's arm A, 3 x ATR(14), kept as a risk control (VH reading, item 3)
PRICE_PLACES = Decimal("0.000001")  # the store's DECIMAL(18,6); rounding to IBKR's tick is S13's (deferred decisions)
FEED = "RESEARCH:FEED"  # the id of the one NO TRADE an unreadable research feed gives; never a US security id

# Reason codes. Blocking codes decide the action; the BUY's own codes say why it is a BUY.
NOT_US_LISTING = "NOT_US_LISTING"
RESEARCH_NONE = "RESEARCH_NONE"
RESEARCH_AMBIGUOUS = "RESEARCH_AMBIGUOUS"
RESEARCH_ISIN_CONFLICT = "RESEARCH_ISIN_CONFLICT"
RESEARCH_RUN_MISMATCH = "RESEARCH_RUN_MISMATCH"
RESEARCH_UNREADABLE = "RESEARCH_UNREADABLE"
RESEARCH_PROVISIONAL = "RESEARCH_PROVISIONAL"
RESEARCH_NOT_BUY = "RESEARCH_NOT_BUY"
RESEARCH_AVOID = "RESEARCH_AVOID"
MARKET_DATA = "MARKET_DATA"
HISTORY_SHORT = "HISTORY_SHORT"
ILLIQUID = "ILLIQUID"
EARNINGS_BLACKOUT = "EARNINGS_BLACKOUT"
EARNINGS_DATE_UNKNOWN = "EARNINGS_DATE_UNKNOWN"
EARNINGS_NO_DATA = "EARNINGS_NO_DATA"
ALREADY_HELD = "ALREADY_HELD"
ORDER_WORKING = "ORDER_WORKING"
NO_CASH = "NO_CASH"
NO_STOP = "NO_STOP"
RESEARCH_FRESH = "RESEARCH_FRESH"
LIQUID = "LIQUID"
EARNINGS_CLEAR = "EARNINGS_CLEAR"
ENTRY_NEXT_OPEN = "ENTRY_NEXT_OPEN"
STOP_ATR_TRAIL = "STOP_ATR_TRAIL"
SIZE_UPPER_BOUND = "SIZE_UPPER_BOUND"

EVIDENCE: Mapping[str, str] = {
    NOT_US_LISTING: "constraint: SC-2, D1, ADR-009 (US listings only; a run not resolved to one is never guessed)",
    RESEARCH_NONE: "constraint: ADR-013 rule 4, RI-4 (an entry needs a FRESH SI2601 run of the security)",
    RESEARCH_AMBIGUOUS: "constraint: ADR-010 amendment points 3 and 8 (a run another fresh run may have replaced is "
                        "not served; the risk gate vetoes it too)",
    RESEARCH_ISIN_CONFLICT: "constraint: ADR-010 amendment point 8 (two valid ISINs for one security: one is wrong, "
                            "or it changed)",
    RESEARCH_RUN_MISMATCH: "constraint: Juno's S06-P11 round-2 review, should-fix 2 (a BUY only on a served run whose "
                           "security_id matches, named in the proposal)",
    RESEARCH_UNREADABLE: "constraint: ambiguity fails closed (AGENTS.md); research that cannot be read is no evidence",
    RESEARCH_PROVISIONAL: "constraint: RI-4 (provisional evidence never triggers a trade on its own)",
    NEWER_RUN_REJECTED: "constraint: Juno's S06-P02 round-2 review, must-fix 2 (never a BUY while a newer run of the "
                        "company was rejected)",
    RESEARCH_NOT_BUY: "PROPOSED, no study: SI2601's verdict is the permission PRODUCT §6 names for WATCH; it only "
                      "removes trades. VH-05 tests SI2601's picks, not its verdicts; the vocabulary is UNVERIFIED",
    RESEARCH_AVOID: "PROPOSED, no study: SI2601 itself says avoid or sell (as RESEARCH_NOT_BUY)",
    MARKET_DATA: "constraint: DE-1 (decisions read closed bars only); missing or suspect data fails closed",
    HISTORY_SHORT: "the control's population: VH_COMMON (2026-10-12): every VH signal had 252 sessions of history, "
                   "so no study covers a younger stock",
    ILLIQUID: "constraint: DE-2, ADR-009, the VH universe rule (price >= $5 and 20-day average dollar volume >= $5M; "
              "VH_COMMON); knobs liquidity_min_price and liquidity_min_dollar_volume_20d",
    EARNINGS_BLACKOUT: "risk rule: ADR-019, VH-06 INCONCLUSIVE (arm B, window 21, cut 10%+ earnings-gap trades by "
                       "93.2% as registered, which kept date-unknown stocks; 91.8% with them blocked, as here; cost "
                       "not settled); knob earnings_blackout_sessions",
    EARNINGS_DATE_UNKNOWN: "risk rule: ADR-019 (unknown dates stay blocked; VH-06 reading, item 3)",
    EARNINGS_NO_DATA: "risk rule: ADR-019 (no earnings data, no new entry; Juno's S11-P11 review, J8, and round 2, K1)",
    ALREADY_HELD: "constraint: PRODUCT §6 (HOLD, TRIM and EXIT follow the plan made at entry; no adds; S11-P04)",
    ORDER_WORKING: "constraint: ARCHITECTURE §4 (no stacking: one working entry and one working exit per security)",
    NO_CASH: "constraint: a BUY is at least one whole share (Leg), paid for with its slippage and fees (a cash "
             "account cannot borrow: velocity.engine.portfolio); risk may only shrink it (OR-7)",
    NO_STOP: "constraint: risk vetoes a BUY without a protective stop (ARCHITECTURE §4, Risk)",
    RESEARCH_FRESH: "constraint: ADR-013 rule 4, RI-4 (the FRESH run the BUY is built on)",
    LIQUID: "constraint: DE-2, ADR-009, the VH universe rule (passed; as ILLIQUID)",
    EARNINGS_CLEAR: "risk rule: ADR-019, VH-06 (as EARNINGS_BLACKOUT)",
    ENTRY_NEXT_OPEN: "the control: buy at the next open (OR-4); VH-03 FAILED (a limit at close - 1 x ATR minus the next "
                     "open: -0.44% per signal week), so no level rule is used",
    STOP_ATR_TRAIL: "risk control: VH-02 INCONCLUSIVE (3 x ATR trail minus holding 20 sessions: +0.04%); kept as a "
                    "risk control, not an edge (VH reading, item 3); the exit plan is S11-P04's (exits.TradePlan)",
    SIZE_UPPER_BOUND: "constraint: risk sizes every entry (S12-P02); the proposal asks for at most what an even share "
                      "of cash pays for at the close, slippage and fees included (Juno's S11-P03 review, P1-1)",
}
# RESEARCH_PROVISIONAL, RESEARCH_AMBIGUOUS and NEWER_RUN_REJECTED are the seam's ``REQUEST_CODES``
# (``velocity.orchestrator.types``): after them the engine asks for a fresh report (RI-7, never decision code).
_BUY_VERDICTS = frozenset({"BUY", "STRONG BUY"})
_AVOID_VERDICTS = frozenset({"AVOID", "SELL", "STRONG SELL"})


def verdict_word(verdict: object) -> str | None:
    """SI2601's verdict as one upper-case phrase ("strong_buy" -> "STRONG BUY"); None when it gives none."""
    if not isinstance(verdict, str) or not verdict.strip():
        return None
    return " ".join(verdict.replace("_", " ").replace("-", " ").upper().split())


@dataclass(frozen=True)
class _Check:
    action: Action  # NO_TRADE or WATCH: what this reason forces
    reason: Reason


@dataclass(frozen=True)
class _Plan:
    """A BUY waiting for its size (the cash is split once every BUY of the close is known)."""

    security_id: str
    con_id: int | None
    close: Decimal
    trail: Decimal
    generated_at: dt.datetime
    reasons: tuple[Reason, ...]
    research: Mapping[str, object]
    versions: Mapping[str, str]
    inputs: Mapping[str, object]


def _no(code: str, text: str) -> _Check:
    return _Check(Action.NO_TRADE, Reason(code, text))


def _wait(code: str, text: str) -> _Check:
    return _Check(Action.WATCH, Reason(code, text))


def decision_id(session: dt.date, security_id: str, key: str = "") -> str:
    """One decision per security per close (and per company key for a run with no US listing)."""
    return f"{session.isoformat()}/{security_id}{'/' + key if key else ''}/{VERSION}"


def unmatched_id(session: dt.date, security_id: str, key: str, group: Sequence[Candidate]) -> str:
    """The decision id of the NO TRADE for runs with no US listing (``UNRESOLVED:<ticker>`` and a company key): the
    plain ``decision_id`` unless it holds account-shaped text. Then it is built from the masked parts, as the record
    keeps it (``redact.mask_accounts``), with the first run's file hash (``sha256[:12]``) after the key, so two keys
    that differ only in masked digits ("F1234567 Holdings", "F1299967 Holdings"; an Australian ISIN, "AU0000012345")
    keep two ids in the ledger. The hash is the file's, never a hash of the clear text, which trying every 8-digit
    account would undo (Juno's S11-P03 round 8, R8-1)."""
    clear = decision_id(session, security_id, key)
    if mask_accounts(clear) == clear:
        return clear
    first = min(group, key=lambda c: (c.run_id, c.sha256))
    return decision_id(session, mask_accounts(security_id), f"{mask_accounts(key)}#{first.sha256[:12]}")


class EntryRules:
    """The Orchestrator's entry rules (S11-P03). ``decide`` is pure: the same context gives the same proposals.

    ``fees`` is the cost schedule the executor books (``SimExecutor.schedule``): the BUY's upper bound pays for its
    slippage and fees from it (P1-1). A session builds the rules with ``from_settings``, which reads the schedule
    with ``Schedule.from_settings`` as ``Risk.from_settings`` does, and gives the executor the same ``fees``."""

    name = VERSION

    def __init__(self, fees: Schedule = Schedule()) -> None:
        if type(fees) is not Schedule:
            raise ValueError("fees is the executor's cost Schedule (velocity.engine.costs)")
        self._fees = fees

    @classmethod
    def from_settings(cls, settings: Any) -> "EntryRules":
        """The rules for the loaded settings: the fee schedule of ``Schedule.from_settings`` (``velocity.config``)."""
        return cls(fees=Schedule.from_settings(settings))

    @property
    def fees(self) -> Schedule:
        """The cost schedule the BUY bound is priced with: the executor's must be the same."""
        return self._fees

    def _knobs(self) -> dict[str, str]:
        """The knob values these rules read themselves, by their names in ``config/knobs.toml`` (OR-6; Juno's S11-P03
        review, P3-6): the liquidity floor and the slippage the BUY bound pays, with its half-tick floor. The blackout
        window is added from the earnings answer it was counted with (``Blackout.window``), so the record is the
        window used, not a default."""
        return {"knob:liquidity_min_price": str(MIN_PRICE),
                "knob:liquidity_min_dollar_volume_20d": str(MIN_DOLLAR_VOLUME_20D),
                "knob:slippage_bps": str(self._fees.slippage_bps),
                "knob:min_slippage_ticks": str(self._fees.min_slippage_ticks)}  # the BUY bound's floor (S12-P03)

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        if ctx.research is None:
            return []  # no research view: no candidate to decide on (risk vetoes any entry without one too)
        try:
            runs = list(ctx.research.candidates())
        except LookAheadError:  # a leak, never an unreadable feed: it stops the run (§19; S12-P06 round 2, R2-P3-3)
            raise
        except Exception as exc:  # an unreadable feed gives no entry, and says so in the journal (OR-6)
            return [Proposal(decision_id(ctx.session, FEED), ctx.session, FEED, Action.NO_TRADE,
                             (Reason(RESEARCH_UNREADABLE, f"the research feed could not be read ({type(exc).__name__}): "
                                                          "no entry this close"),), feature_versions={"entry": VERSION})]
        by_security: dict[str, list[Candidate]] = {}
        unplaced: dict[tuple[str, str], list[Candidate]] = {}
        for c in runs:
            if c.security_id is None:
                unplaced.setdefault((c.ticker, c.company_key), []).append(c)
            else:
                by_security.setdefault(c.security_id, []).append(c)
        plans: list[_Plan] = []
        others: list[Proposal] = []
        for sid in sorted(by_security):
            outcome = self._security(ctx, sid, by_security[sid], runs)
            (plans if isinstance(outcome, _Plan) else others).append(outcome)  # type: ignore[arg-type]
        for (ticker, key), group in sorted(unplaced.items()):
            names = ", ".join(sorted(c.run_id for c in group))
            others.append(Proposal(
                unmatched_id(ctx.session, f"UNRESOLVED:{ticker}", key, group), ctx.session, f"UNRESOLVED:{ticker}",
                Action.NO_TRADE, (Reason(NOT_US_LISTING, f"{ticker}: SI2601 run(s) {names} not matched to a US listing "
                                                          "(SC-2, D1, ADR-009)"),),
                research={"runs": tuple(c.file_ref() for c in sorted(group, key=lambda c: c.run_id)),  # O3
                          "company_key": key},
                feature_versions={"entry": VERSION}))
        return self._sized(ctx, plans) + others

    # ------------------------------------------------------------------ one security

    def _security(self, ctx: DecisionContext, sid: str, own: list[Candidate], runs: list[Candidate]) -> Proposal | _Plan:
        versions = {"entry": VERSION, "research": RESEARCH_VERSION, "vol": VOL_VERSION, **self._knobs()}
        try:
            ticker = ticker_of(sid)
        except ValueError:
            return Proposal(decision_id(ctx.session, sid), ctx.session, sid, Action.NO_TRADE,
                            (Reason(NOT_US_LISTING, f"{sid} is not a US listing id (SC-2, D1)"),),
                            feature_versions=versions)
        if ctx.holdings.get(sid, 0) > 0:
            return Proposal(decision_id(ctx.session, sid), ctx.session, sid, Action.HOLD,
                            (Reason(ALREADY_HELD, f"{ctx.holdings[sid]} shares held: no adds; the position follows its "
                                                  "entry plan (S11-P04)"),), feature_versions=versions)
        checks: list[_Check] = []
        inputs: dict[str, object] = {}  # what the rules read, for the record (OR-6); never read back by a rule
        served, research = self._research(ctx, sid, ticker, own, runs, checks, inputs)
        bars = self._bars(ctx, sid, checks)
        if bars:
            inputs.update(close=bars[-1].close, history_sessions=len(bars))
        close = self._liquidity(bars, checks, inputs) if bars else None
        trail = self._trail(bars, checks, inputs) if bars else None
        answer = self._earnings(ctx, sid, checks, inputs)
        if answer is not None and answer.window is not None:
            versions["knob:earnings_blackout_sessions"] = str(answer.window)
        working = ctx.working.get(sid, ())
        if working:
            legs = ", ".join(sorted({f"{o.leg} {o.kind.value}" for o in working}))
            checks.append(_wait(ORDER_WORKING, f"an order is still working ({legs}): nothing is stacked on it"))
        if close is not None and trail is not None and served is not None:
            research = {**research, **_levels(served, close, close - trail)}
        if checks:
            action = Action.NO_TRADE if any(c.action is Action.NO_TRADE for c in checks) else Action.WATCH
            return Proposal(decision_id(ctx.session, sid), ctx.session, sid, action, tuple(c.reason for c in checks),
                            con_id=bars[-1].con_id if bars else None, research=research or None,
                            feature_versions=versions, inputs=inputs)
        assert served is not None and close is not None and trail is not None and bars  # no check failed
        dollar, value = inputs["dollar_volume_20d"], inputs["atr_14"]
        assert isinstance(dollar, Decimal) and isinstance(value, Decimal)  # set by the checks that passed
        reasons = (
            Reason(RESEARCH_FRESH, f"FRESH SI2601 run {served.run_id} ({served.framework}, verdict "
                                   f"{verdict_word(served.verdict)}), carrying {sid}"),
            Reason(LIQUID, f"close {close} >= ${MIN_PRICE}; 20-session average dollar volume "
                           f"{dollar.quantize(Decimal(1), rounding=ROUND_FLOOR)} >= ${MIN_DOLLAR_VOLUME_20D}"),
            Reason(EARNINGS_CLEAR, _clear_text(answer)),
            Reason(ENTRY_NEXT_OPEN, "buy at the next open: the control; VH-03 failed for a pullback limit (OR-4)"),
            Reason(STOP_ATR_TRAIL, f"protective trailing stop {trail} = 3 x ATR(14) "
                                   f"{value.quantize(PRICE_PLACES, rounding=ROUND_DOWN)}: a risk control (VH-02)"),
        )
        return _Plan(sid, bars[-1].con_id, close, trail, served.generated_at, reasons, research, versions, inputs)

    def _research(self, ctx: DecisionContext, sid: str, ticker: str, own: list[Candidate], runs: list[Candidate],
                  checks: list[_Check], inputs: dict[str, object]) -> tuple[Candidate | None, dict[str, object]]:
        """The run a BUY would be built on: the research features' served run (``research.v6``), looked up by the
        security's ISIN and its IBKR listing name when its runs carry an ISIN, else by ticker (Juno's S06-P11 review,
        should-fix 4). With a name, the lookup may serve a run where the ISIN alone reads AMBIGUOUS: the security's own
        run under another company's own ISIN run on the ticker (T3), or the company's run on another framework with no
        listing. So the decision reads the lookup by the ISIN alone too: whenever that reads AMBIGUOUS, the decision is
        ``RESEARCH_AMBIGUOUS``, with its competing runs and its report request, and no other code from the lookup, as
        with no name; the named lookup's run goes into the record only (Juno's S11-P03 round 4, R4-1). The doubt check
        stays nameless, as the risk gate's (``possible_replacements`` with no name). A name changes the record, never
        a reason code or a request, and never a NO TRADE into a BUY. ``research["research_state"]`` is then the named
        lookup's ("FRESH" under ``RESEARCH_AMBIGUOUS`` names the run it served): the decision is in the codes."""
        isins = sorted({c.isin for c in own if c.isin is not None})
        if len(isins) > 1:
            checks.append(_no(RESEARCH_ISIN_CONFLICT, f"the fresh runs of {sid} carry {len(isins)} valid ISINs "
                                                      f"({', '.join(isins)}): one is wrong, or it changed (ADR-010)"))
        isin = isins[0] if len(isins) == 1 else None
        try:
            name = ctx.research.listing_name(sid)  # type: ignore[union-attr]  # set: decide() checks
            replaced = [(c, possible_replacements(c, runs)) for c in own]
            doubted = sorted((c for c, found in replaced if found), key=lambda c: c.run_id)
            alone = research_features(ctx.research, ticker, isin=isin, company_name=None)  # type: ignore[arg-type]
            features = alone if name is None else research_features(
                ctx.research, ticker, isin=isin, company_name=name)  # type: ignore[arg-type]
        except LookAheadError:  # a leak is no unreadable research: it stops the run (R2-P3-3)
            raise
        except Exception as exc:
            checks.append(_no(RESEARCH_UNREADABLE, f"the research could not be read ({type(exc).__name__})"))
            return None, {}
        inputs["listing_name"] = name
        state = features.get("research_state")
        ambiguous = "AMBIGUOUS" in (state, alone.get("research_state"))  # the decision's reading (R4-1)
        doubt: dict[str, object] = {}
        named = ""
        if doubted or ambiguous:  # Remy's T3 note, ask 1: a record only, never a cause of the decision
            try:
                competing = _competing(ctx, sid, ticker, [r for _, found in replaced for r in found], runs)
                doubt, named = ({"competing_runs": competing} if competing else {}), competing_text(competing)
            except Exception as exc:
                doubt = {"competing_runs_error": type(exc).__name__}
                named = f"; the competing runs could not be recorded ({type(exc).__name__})"
        if doubted:  # the own runs the text names, each with its file too (O3; Juno's S11-P07 round 8, R8-1)
            doubt["doubted_runs"] = tuple(c.file_ref() for c in doubted)
            checks.append(_no(RESEARCH_AMBIGUOUS, f"run(s) {', '.join(c.run_id for c in doubted)} of {sid} may have "
                                                  "been replaced by another fresh run on the ticker Velocity cannot "
                                                  "tell apart (ADR-010)" + named))
        elif ambiguous:
            checks.append(_no(RESEARCH_AMBIGUOUS, f"the research lookup for {ticker} is ambiguous (ADR-010)" + named))
        if state not in ("FRESH", "PROVISIONAL"):  # AMBIGUOUS or NONE
            if not ambiguous:
                checks.append(_no(RESEARCH_NONE, f"no FRESH SI2601 run found for {ticker} (ADR-013 rule 4)"))
            return None, {"research_state": state, **doubt}
        served = next((c for c in runs if c.run_id == features.get("run_id")), None)
        if served is None or served.security_id != sid:
            if not ambiguous:
                where = "none" if served is None else str(served.security_id)
                checks.append(_no(RESEARCH_RUN_MISMATCH, f"the served run {features.get('run_id')} carries {where}, "
                                                         f"not {sid}: no BUY on another security's run"))
            # The run with its file (O3). A run the close's read does not list, which only a clock whose now moves
            # between that read and the lookup gives (ResearchView.candidates; no engine clock since S11-P09, F11), is
            # named by run_id alone: that read has no file
            ref = {"run_id": features.get("run_id")} if served is None else served.file_ref()
            return None, {"research_state": state, **ref, **doubt}
        record: dict[str, object] = {
            "research_state": state, "match": features.get("match"), **served.file_ref(),
            "framework": served.framework, "engine_key": served.engine_key, "security_id": served.security_id,
            "generated_at": served.generated_at.isoformat(), "file_name": served.file_name,
            "verdict": served.verdict, **doubt,
        }
        if ambiguous:  # the name served the security's own run (T3): the record names it; no BUY is built on it
            return None, record
        if state == "PROVISIONAL":
            checks.append(_wait(RESEARCH_PROVISIONAL, f"run {served.run_id} is provisional ({served.status}): it never "
                                                      "trades alone (RI-4); a full report is asked for"))
        rejected = sorted({f for c in own if NEWER_RUN_REJECTED in c.warnings for f in c.newer_rejected})
        if any(NEWER_RUN_REJECTED in c.warnings for c in own):
            checks.append(_wait(NEWER_RUN_REJECTED, f"a newer run of the company was rejected "
                                                    f"({', '.join(rejected) or 'file not named'}): no BUY on the older "
                                                    "one; a fresh report is asked for"))
        word = verdict_word(served.verdict)
        if word in _AVOID_VERDICTS:
            checks.append(_no(RESEARCH_AVOID, f"SI2601's verdict is {word}"))
        elif word not in _BUY_VERDICTS:
            checks.append(_wait(RESEARCH_NOT_BUY, f"SI2601's verdict is {word or 'not given'}, not a buy"))
        return served, record

    @staticmethod
    def _bars(ctx: DecisionContext, sid: str, checks: list[_Check]) -> list[Bar]:
        try:
            bars = ctx.market.history(sid, HISTORY_SESSIONS)
        except LookAheadError:  # a refused read is a broken clock or store, never missing data (R2-P3-3)
            raise
        except Exception as exc:  # a read that fails is no data (fails closed)
            checks.append(_no(MARKET_DATA, f"the bars of {sid} could not be read ({type(exc).__name__})"))
            return []
        if not bars or bars[-1].session != ctx.session:
            last = bars[-1].session.isoformat() if bars else "none"
            checks.append(_no(MARKET_DATA, f"no bar for the session decided ({ctx.session}); the newest is {last}"))
            return []
        if len(bars) < HISTORY_SESSIONS:
            checks.append(_no(HISTORY_SHORT, f"{len(bars)} sessions of history, fewer than {HISTORY_SESSIONS}: no "
                                             "study covers it (VH_COMMON)"))
        used = bars[-(max(LIQUIDITY_SESSIONS, ATR_SESSIONS + 1)):]
        suspect = [b.session.isoformat() for b in used if b.quality != "OK"]
        if suspect:
            checks.append(_no(MARKET_DATA, f"bars not OK in the window used: {', '.join(suspect)}"))
            return []
        return bars

    @staticmethod
    def _liquidity(bars: Sequence[Bar], checks: list[_Check], inputs: dict[str, object]) -> Decimal | None:
        """The DE-2 floor on the newest close and the 20-session average dollar volume (the VH universe rule). Stored
        volume is IBKR's round-lot count x 100; since 2025-11-03 a stock above $250 trades in smaller lots, so its
        shares are the stored number x lot / 100 (``velocity.data.volume``), for each bar pulled since then. The lot
        here comes from the highest close in the bars read, the smallest lot it can be: never more volume than the study
        panel's reading when the pull's evaluation month is among them (it is, for a pull at the decision; a backtest
        on a later pull can differ, S11-P06's parity task)."""
        close = bars[-1].close
        window = bars[-LIQUIDITY_SESSIONS:]
        if len(window) < LIQUIDITY_SESSIONS:
            checks.append(_no(ILLIQUID, f"{len(window)} sessions, fewer than the {LIQUIDITY_SESSIONS} the floor reads"))
            return None
        tiered = Decimal(round_lot(float(max(b.close for b in bars)))) / Decimal(STORED_LOT)
        dollar = sum((b.close * b.volume * (tiered if b.known_at.date() >= TIER_START else Decimal(1))  # per pull
                      for b in window), Decimal(0)) / Decimal(LIQUIDITY_SESSIONS)
        inputs["dollar_volume_20d"] = dollar  # as compared with the floor, unrounded (OR-6)
        if close < MIN_PRICE:
            checks.append(_no(ILLIQUID, f"close {close} below ${MIN_PRICE} (DE-2)"))
        if dollar < MIN_DOLLAR_VOLUME_20D:
            checks.append(_no(ILLIQUID, f"20-session average dollar volume {dollar.quantize(Decimal(1))} below "
                                        f"${MIN_DOLLAR_VOLUME_20D} (DE-2)"))
        return close

    @staticmethod
    def _trail(bars: Sequence[Bar], checks: list[_Check], inputs: dict[str, object]) -> Decimal | None:
        value = atr(list(bars[-(ATR_SESSIONS + 1):]), ATR_SESSIONS, method="sma")
        inputs["atr_14"] = value  # OR-6: the ATR the trail is 3 x of
        trail = (TRAIL_ATR * value).quantize(PRICE_PLACES, rounding=ROUND_DOWN) if value is not None else None
        if trail is None or not trail.is_finite() or trail <= 0 or trail >= bars[-1].close:
            checks.append(_no(NO_STOP, f"no protective stop can be set (3 x ATR(14) = {trail})"))
            return None
        inputs["trail"] = trail
        return trail

    @staticmethod
    def _earnings(ctx: DecisionContext, sid: str, checks: list[_Check], inputs: dict[str, object]) -> Blackout | None:
        """ADR-019 through ``ctx.events`` (never a time of its own). A source that cannot map the security raises, and
        that is no data, never "no release" (Juno's S11-P11 review, round 2, K1). The answer, with the window it was
        counted with, goes into ``inputs`` (OR-6); None when there is none."""
        try:
            answer: Blackout = ctx.events.blackout(sid)  # type: ignore[union-attr]
        except Exception as exc:
            checks.append(_no(EARNINGS_NO_DATA, f"no earnings data for {sid} ({type(exc).__name__}): no new entry"))
            inputs["earnings"] = {"error": type(exc).__name__}
            return None
        release = answer.release
        inputs["earnings"] = {
            "state": answer.state, "reason": answer.reason, "window": answer.window,
            "release": None if release is None else {"day": release.day.isoformat(), "source": release.source,
                                                     "reaction": release.reaction.isoformat()},
        }
        if answer.state == "CLEAR":
            return answer
        if answer.state == "UNKNOWN":
            checks.append(_no(EARNINGS_DATE_UNKNOWN, "date unknown: no known or estimated release, so no new entry "
                                                     "(ADR-019)"))
        elif answer.reason == "NO_DATA" or answer.release is None:
            checks.append(_no(EARNINGS_NO_DATA, "this run has no earnings data: no new entry (ADR-019)"))
        else:
            release = answer.release
            checks.append(_wait(EARNINGS_BLACKOUT, f"earnings {release.source.lower()} for {release.day.isoformat()}, "
                                                   f"reacting {release.reaction.isoformat()}, within the blackout "
                                                   f"window{_sessions(answer.window)} (ADR-019)"))
        return answer

    # ------------------------------------------------------------------ sizing and order

    def _sized(self, ctx: DecisionContext, plans: list[_Plan]) -> list[Proposal]:
        """Newest research first. Each BUY asks for at most the whole shares an even share of the cash pays for at the
        close, with the slippage and fees the executor books (``fees``; ``velocity.engine.costs``), so the close's BUYs
        together never cost more than the cash when they fill at that price (Juno's S11-P03 review, P1-1); the
        approve-all stub fills it as proposed. ``ctx.cash`` is total cash: since S12-P04 risk also shrinks each BUY to
        the settled cash its own exposure shows, after the close's earlier approvals and with costs, so after a sale
        the BUYs reviewed first take the settled cash. A gap up at the open can still cost more than the cash; the
        simulator then leaves the entry unfilled (``SimExecutor.unpaid``) rather than stopping the replay."""
        plans = sorted(plans, key=lambda p: (-p.generated_at.timestamp(), p.security_id))
        out = []
        budget = ctx.cash / Decimal(len(plans)) if plans else Decimal(0)
        for p in plans:
            research, versions = dict(p.research), dict(p.versions)
            qty = _affordable(budget, p.close, ctx.session, self._fees)
            inputs = {**p.inputs, "cash": ctx.cash, "buys_this_close": len(plans), "budget": budget,
                      "affordable_shares": qty}  # the cash split the bound was priced on (OR-6)
            if qty < 1:
                out.append(Proposal(decision_id(ctx.session, p.security_id), ctx.session, p.security_id,
                                    Action.NO_TRADE, (Reason(NO_CASH, f"{budget.quantize(Decimal('0.01'))} of cash for "
                                                                      f"this BUY pays for no share at {p.close} with "
                                                                      "slippage and fees"),),
                                    con_id=p.con_id, research=research, feature_versions=versions, inputs=inputs))
                continue
            legs = (Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, qty),
                    Leg("protective", Side.SELL, Kind.TRAILING_STOP, qty, trail=p.trail))
            why = p.reasons + (Reason(SIZE_UPPER_BOUND, f"{qty} shares: the most an even share of cash pays for at the "
                                                        f"close {p.close}, slippage and fees included; risk sizes the "
                                                        "entry (S12-P02)"),)
            out.append(Proposal(decision_id(ctx.session, p.security_id), ctx.session, p.security_id, Action.BUY, why,
                                legs=legs, con_id=p.con_id, research=research, feature_versions=versions,
                                inputs=inputs))
        return out


def _affordable(budget: Decimal, close: Decimal, day: dt.date, fees: Schedule) -> int:
    """The most whole shares, at most ``MAX_LEG_QUANTITY``, whose buy at ``close`` costs no more than ``budget`` as the
    portfolio books it: shares x the price after slippage, plus commission and regulatory fees (``costs.outlay``). The
    cost never falls as shares grow, so a binary search finds it. It is priced on the decision day, while the buy fills
    at the next open: a buy's fees do not depend on the day today (only a sale's TAF does, ``costs.regulatory``)."""
    shares = (budget / close).to_integral_value(rounding=ROUND_FLOOR)  # before costs: never fewer than the answer
    low, high = 0, int(min(max(shares, Decimal(0)), Decimal(MAX_LEG_QUANTITY)))
    while low < high:
        mid = (low + high + 1) // 2
        if outlay(mid, cost(Side.BUY, mid, close, day, fees)) <= budget:
            low = mid
        else:
            high = mid - 1
    return low


def _competing(ctx: DecisionContext, sid: str, ticker: str, replacing: Sequence[Candidate],
               runs: Sequence[Candidate]) -> tuple[dict[str, object], ...]:
    """The runs a ``RESEARCH_AMBIGUOUS`` decision names (Remy's T3 note, ask 1), as ``provider.competing_runs`` records
    them at the decision time:
    - ``replacing``: the runs that may have replaced a run of the security (``possible_replacements``, compared without
      a name as the risk gate compares: every run of another company key on its ticker and framework, as new or newer);
    - when there are none and the lookup still reads AMBIGUOUS, the fresh runs on its ticker that do not carry the
      security's id: the runs the lookup cannot tell from the security's own."""
    found = replacing or [r for r in runs if r.ticker == ticker and r.security_id != sid]
    return competing_runs(found, ctx.now, ctx.research.stale_days)  # type: ignore[union-attr]  # set: decide() checks


def _sessions(window: int | None) -> str:
    """" of 21 sessions" for a window the earnings answer was counted with; "" when it gives none."""
    return "" if window is None else f" of {window} sessions"


def _clear_text(answer: Blackout | None) -> str:
    """EARNINGS_CLEAR's text: the window it was counted with and the next release (OR-6)."""
    window, release = (None, None) if answer is None else (answer.window, answer.release)
    text = f"no earnings release reacts within the blackout window{_sessions(window)} (ADR-019)"
    if release is not None:
        text += (f"; the next, {release.source.lower()} for {release.day.isoformat()}, reacts "
                 f"{release.reaction.isoformat()}")
    return text


def _levels(served: Candidate, close: Decimal, stop: Decimal) -> dict[str, object]:
    """SI2601's entry zone and stop against Velocity's own (RI-3), recorded only: neither changes the order. Velocity's
    entry is the next open, unknown at the decision, so the zone is compared with the decision's close. An uncertain
    level (text naming several prices) is never read as a number (``features.research``)."""
    entry = next((x for x in served.levels if x.name == "preferred_entry"), None)
    stop_level = next((x for x in served.levels if x.name == "invalidation_stop"), None)
    if entry is None or entry.low is None:
        entry_check: str = "NO_LEVEL"
    elif not entry.certain:
        entry_check = "UNCERTAIN"
    else:
        high = entry.high if entry.high is not None else entry.low
        entry_check = "IN_ZONE" if entry.low <= close <= high else ("ABOVE_ZONE" if close > high else "BELOW_ZONE")
    if stop_level is None or stop_level.low is None:
        stop_check: str = "NO_LEVEL"
    elif not stop_level.certain:
        stop_check = "UNCERTAIN"
    else:
        stop_check = "SAME" if stop_level.low == stop else ("VELOCITY_HIGHER" if stop > stop_level.low
                                                            else "VELOCITY_LOWER")
    return {
        "reference_close": close, "velocity_entry": "NEXT_OPEN", "velocity_stop_start": stop,
        "si2601_entry": None if entry is None else {"text": entry.text, "low": entry.low, "high": entry.high,
                                                    "certain": entry.certain},
        "si2601_stop": None if stop_level is None else {"text": stop_level.text, "low": stop_level.low,
                                                        "certain": stop_level.certain},
        "entry_check": entry_check, "stop_check": stop_check,
        "entry_agrees": {"IN_ZONE": True, "ABOVE_ZONE": False, "BELOW_ZONE": False}.get(entry_check),
    }
