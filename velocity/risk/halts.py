"""Loss halts and the kill switch (S12-P05; RK-2, RK-3, DE-4, requirements §7, ARCHITECTURE §3.2, D18, D19).

**The table** (``TABLE``) is the single source for ``velocity.risk`` and ARCHITECTURE §3.2: each trigger names its
policy, its scope, how it ends, whether its alert is urgent, and who trips it. RK-3's four policies:
- ``STOP_ENTRIES``: no new entry in its scope (the two loss halts also cancel working entries: ``Row``);
- ``CANCEL_PENDING_ENTRIES``: that, and the engine cancels the scope's working **entry** orders (never a stop);
- ``REDUCE``: no new entry in the name, and the engine proposes one sale of the excess Velocity's own executions
  explain, at the open, which risk reviews like any proposal (never shares nothing explains: ARCHITECTURE §5.3);
- ``FLATTEN``: only on the operator's command (``OPERATOR_KILL``, with the operator's words): no entries, working
  entries cancelled, and an EXIT at the open for every share held in its scope, at each close until flat.
Every policy blocks new entries in its scope. None ever blocks an exit or a protective stop (RK-4): exits are
reviewed as before, and only FLATTEN's own exit takes a stop's place (its OCA group, ADR-018).

**The loss halts** (``HaltBook.observe``, once per close, before any review):
- **The money is the account's, net** (V1 lesson 1: a gross counter read -116 bps while the account was at -236;
  docs/research/V1_SAFETY_CODE_SCOUT_2026-10-12.md). The figure at a close is the account's equity, its cash net of
  every commission and fee plus every holding at that close. In PAPER, LIVE_READ_ONLY and LIVE ``Risk`` values a
  holding only at that session's own close: a bar not yet known at the decision event leaves the figure unknown, a
  halt, so a loss never halts a session late (Juno's S12-P05 review P1-2); a replay uses the closes its limits use.
  No trade's gross P&L is ever summed.
- **The money source is named per mode** (``HaltMoney``; every ``risk_review`` record names it): DEV and BACKTEST
  take the cash from the ``SimExecutor``'s fills and costs (``SimMoney``: risk's own exposure is the simulated
  portfolio, which ``Portfolio.apply`` charges every commission and fee from ``velocity.engine.costs``). PAPER,
  LIVE_READ_ONLY and LIVE take it from IBKR's executions and commission reports: S13-P10's reader
  (``velocity.engine.executions.ExecutionMoney``), built to this interface. Until the wiring takes it (once S17-P02's
  decision delay puts each CLOSE event after the data refresh: Juno's S12-P05 round 2, R2-P3-5), those modes get
  ``AwaitingExecutions``, whose cash is unknown, so every close is a daily halt that cannot be measured: entries
  **fail closed** there (the account snapshot's cash is not used: it does not say whether a commission is still to
  come).
- **Pending results** (V1 lesson 2; Finch's S5 design note and Juno's S12-P08 round 2): an execution whose commission
  and fees are not known yet (no commission report), or an accounting error, is registered with ``pending``: on the
  equity basis that unbooked cost is the only unknown part (Juno's S12-P05 review P2-4). Its halt starts on the
  decision session in progress, so a report seconds after a fill never blocks that day's close (P1-1). Its state is
  ``PENDING``, ``UNRESOLVED`` past its deadline (``PENDING_ALERT_MINUTES``, a knob), and ``KNOWN`` once resolved
  (``result``). It trips ``UNKNOWN_RESULT``: no new entries until ``resolve`` records its real result from one of
  ``RESOLVERS`` (``commissionReport``, then the next day's ``flex``; never a guess, and a manual release is not a
  code path), open positions and their stops still managed. While it is pending, every figure observed counts its
  **worst case** in place of what the money source has booked of it (``counted``), and a rebate counts as 0 (the
  estimate is at most 0): it is never credited early. When the real result arrives it **replaces** the
  estimate in those figures, never added on top, and a result worse than its estimate is checked against the halts
  at once. The registration, with its deadline, is persisted: a restart neither restarts the timer nor forgets the
  result. Past the deadline the operator gets one urgent alert with its key and age.
- **The day is the exchange session** (America/New_York, the XNYS calendar), never a local day. The daily figure of
  session T is the figure at T's close less the figure at the previous session's close. A loss of
  ``daily_halt_usd`` or more (in PAPER also at most 2% of the equity at the previous close: the smaller wins) trips
  ``DAILY_LOSS`` for decision session T, whose entries trade at T+1's open: **a halt from T's losses blocks the
  entries sent for T+1** (Juno's S12-P08 review, M2). It ends by itself after T. So no entry is made on T+1 at any
  size: "no in-day recovery at reduced size" is a PROPOSED team rule inside D18, not D18's words (D18 names no
  duration).
- **A daily figure that cannot be measured is a halt too** (fail closed): an unvalued close (the money source or a
  holding's close unknown), a gap (the previous session's close was never observed), a pending result with no
  bounded worst case, or, in PAPER, LIVE_READ_ONLY and LIVE, a new book's first close on an account that holds shares
  or sold that session. A new book's first known close on a flat, quiet account (or in DEV and BACKTEST) is its
  baseline.
- **The total halt** trips when the figure is ``total_halt_usd`` or more below its peak (in PAPER also at most 10%
  of the peak: the smaller wins). LIVE counts from the peak too, which is never below the start, so D18's "$50
  total" fires no later than a loss of $50 from the start would. It stops entries until the operator releases it;
  the peak then counts again from the session the operator released it in.

**A halt may only tighten, never loosen, during a session** (S12-P05 task 3):
- a halt, a release, a pending result and a resolution are never changed or removed, and a close's mark only
  tightens (a worse figure, lower limits). Every record the process knows binds it, whatever the store says;
- a store that cannot be read or kept is a problem, and while it lasts every entry waits (``HALT_STATE_UNREADABLE``).
  It is not latched: the store is still read at every check, so another writer's halt binds, and the process's own
  record whose write failed (a busy lock, a failed fsync) is written back at the next read, which lifts it. A record
  someone else removed or changed (a mark made to look better included) is never written over: entries wait until
  the operator repairs the file. The operator's kill command and release come from a tool in another process, which
  exits, so they raise ``HaltStateError`` when the store did not keep them: the tool (``scripts/velocity_kill.py``)
  says NOT recorded (Juno's S12-P05 round 2, R2-P2-3), through ``kill`` or ``trip`` alike; a release not kept is
  dropped from the process too, so it is never written later (round 3, R3-P3-2, R3-P3-3);
- a release (or a resolve) applies only from the decision session after the one in progress when it was recorded,
  so every check of that session, the review at the close and the send-time check before the next open, sees it;
- every release is checked against the table at every read, whoever wrote it: it may not end before its halt began,
  nor before the decision session in progress at its own recorded time (round 2, R2-P3-1); and one another writer
  backdated before the newest close this process knows is never adopted: each is a problem (review P2-1). A read
  drops only such releases and keeps every other record binding (round 3, R3-P3-1); a write never writes over them;
- a daily halt is never released; a re-observed close keeps the worse figure (unknown is worst) and the lower limits;
- the limits are frozen at start (ADR-002 rule 3), and the store is read fresh at every check (``state``), so a halt
  recorded by another writer (the operator's command) binds the next check.

**Persistence** is the store's: ``MemoryStore`` for DEV and BACKTEST (the book itself is the memory: nothing is
encoded or read back); PAPER, LIVE_READ_ONLY and LIVE need a persisted one (``velocity.ledger.halt_file.HaltFile``: an atomic, fsynced file with an entry fence, from
``resources/``). This module reads no file and no clock: every time is given to it.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace
from decimal import ROUND_FLOOR, Decimal
from enum import Enum
from types import MappingProxyType
from typing import Any, Callable, Mapping, Protocol

from velocity.data.bars import as_utc
from velocity.orchestrator.types import Reason
from velocity.risk.approval import MODES, SIM_MODES
from velocity.risk.ceiling import SECTION_7_SHARES
from velocity.risk.limits import Limits
from velocity.risk.sources import Exposure

SCHEMA = "velocity.halts.v1"
ZERO = Decimal("0")
CENT = Decimal("0.01")
PENDING_ALERT_MINUTES = 30  # knob pending_result_alert_minutes (S12-P05; Finch's S5 note: PROPOSED, S17 measures it)
PENDING_ALERT_AFTER = dt.timedelta(minutes=PENDING_ALERT_MINUTES)
OPERATOR = "operator"
# The only sources of a pending result's real result, in order (Finch's S5 note, rule 2): the commission report for
# the execution, else the next day's Flex statement. Nothing else, never a guess, and never a manual release.
RESOLVERS = ("commissionReport", "flex")
CONNECTED_MODES = frozenset(MODES) - frozenset(SIM_MODES)
RUNBOOK = "docs/runbooks/KILL_COMMAND.md"
# what the operator does when the command tool says NOT recorded (Juno's S12-P05 round 2, R2-P2-3; round 3, R3-P3-3)
KILL_NOT_KEPT = ("Only this process holds it (it writes it back if it is still running when the store reads whole), "
                 "so an engine in another process does not see it. Stop the engine and act in TWS by hand, then have "
                 f"the halt file repaired ({RUNBOOK})")
RELEASE_NOT_KEPT = ("The halt still binds, and this process has dropped the release, so it is never written later. "
                    "Repair the halt file (restore its last good copy; never delete it), then release again "
                    f"({RUNBOOK})")


def halt_stamp(at: dt.datetime) -> str:
    """The UTC time a ``trip`` puts in its halt's id, to the microsecond (``20260903T190000.000000Z``), so an id is
    unique beyond the file: a halt made after an older copy of the file was put back never takes the id of a lost one
    (Juno's S14-P09 review round 4, P2-1). The dot keeps it from reading as a token to ``velocity.reporting.redact``,
    so the id the tool prints is the id the operator releases."""
    return _utc(at, "at").strftime("%Y%m%dT%H%M%S.%fZ")


class HaltMoney(Protocol):
    """The halts' money source in one mode (S12-P05; S13-P10 builds the PAPER and LIVE one to this interface).
    ``cash`` is the account's cash at ``session``'s close, net of every commission and fee, or None when it is not
    known (the daily result is then unknown: a halt, fail closed); it may raise, which counts as None. ``source``
    names it in every ``risk_review`` record; ``modes`` are the modes it may serve."""

    source: str
    modes: frozenset[str]

    def cash(self, session: dt.date, exposure: Exposure) -> Decimal | None: ...


class SimMoney:
    """DEV and BACKTEST: the ``SimExecutor``'s fills and costs. Risk's exposure there is the simulated portfolio
    (``SimExposure``), whose cash ``Portfolio.apply`` has charged every commission, fee and slippage of
    ``velocity.engine.costs``, so it is the account's net cash at the close (DE-4: the same basis as live)."""

    source = "SimExecutor fills and costs (velocity.engine.portfolio, velocity.engine.costs)"
    modes = frozenset(SIM_MODES)

    def cash(self, session: dt.date, exposure: Exposure) -> Decimal | None:
        return exposure.cash if exposure.session == session else None


class AwaitingExecutions:
    """PAPER, LIVE_READ_ONLY and LIVE until their wiring takes S13-P10's reader (``velocity.engine.executions.
    ExecutionMoney``): it is built, and wired only once S17-P02's ``decision_delay_minutes`` puts each CLOSE event
    after the data refresh (Juno's S12-P05 round 2, R2-P3-5). Until then the cash is unknown and every close is a
    daily halt (fail closed)."""

    source = "IBKR executions and commission reports (S13-P10): not wired yet, so unknown and fail closed"
    modes = CONNECTED_MODES

    def cash(self, session: dt.date, exposure: Exposure) -> Decimal | None:
        return None


def money_for(mode: str) -> HaltMoney:
    """The mode's money source when the wiring names none: the simulator's in DEV and BACKTEST, else the fail-closed
    stand-in until the wiring takes S13-P10's reader (``AwaitingExecutions``)."""
    return SimMoney() if mode in SIM_MODES else AwaitingExecutions()


class ResultState(str, Enum):
    """A registered result's state (Finch's S5 note, rule 1)."""

    KNOWN = "KNOWN"  # resolved: its real result counts
    PENDING = "PENDING"  # no real result yet: its worst case counts, entries are fenced
    UNRESOLVED = "UNRESOLVED"  # still pending past its deadline: one urgent alert; Flex is its next source


class Policy(str, Enum):
    STOP_ENTRIES = "STOP_ENTRIES"
    CANCEL_PENDING_ENTRIES = "CANCEL_PENDING_ENTRIES"
    REDUCE = "REDUCE"
    FLATTEN = "FLATTEN"


class Trigger(str, Enum):
    DAILY_LOSS = "DAILY_LOSS"
    TOTAL_LOSS = "TOTAL_LOSS"
    UNKNOWN_RESULT = "UNKNOWN_RESULT"
    RECONCILIATION_MISMATCH = "RECONCILIATION_MISMATCH"
    UNEXPLAINED_QTY = "UNEXPLAINED_QTY"
    CONNECTION_LOST = "CONNECTION_LOST"
    STALE_INPUT = "STALE_INPUT"
    KNOWN_QTY_DIFF = "KNOWN_QTY_DIFF"
    PRICE_BREACH = "PRICE_BREACH"
    OPERATOR_KILL = "OPERATOR_KILL"


class Ends(str, Enum):
    SESSION = "SESSION"  # by itself, after the decision session it was set for
    OPERATOR = "OPERATOR"  # only by the operator's release, in their words
    RESOLVED = "RESOLVED"  # by an explicit, recorded resolve: its source's evidence, or the operator's words


ACCOUNT, NAME, AS_NAMED = "account", "security", "as named"


@dataclass(frozen=True)
class Row:
    policy: Policy | None  # None: the operator names it
    scope: str  # ACCOUNT, NAME (one security) or AS_NAMED (the operator's choice)
    ends: Ends
    urgent: bool
    owner: str  # who trips it
    source: str  # where the row comes from
    # a STOP_ENTRIES row that also cancels the working entries in its scope: the loss halts, so no GTC entry approved
    # before the halt opens a trade after it (D18 rule 4: it "stops opening new trades"; Juno's S12-P05 review P2-5)
    entries_cancelled: bool = False
    # the one releaser a RESOLVED row allows (Release.by), or None for any recorded evidence: CONNECTION_LOST ends only
    # through the reconciliation after the link is back (S13-P07 task 9; Juno's S13-P05 review P2-2)
    released_by: str | None = None


TABLE: Mapping[Trigger, Row] = MappingProxyType({
    Trigger.DAILY_LOSS: Row(Policy.STOP_ENTRIES, ACCOUNT, Ends.SESSION, False, "velocity.risk at each close (S12-P05)",
                            "requirements §7: -2% of equity in PAPER; D18: $15 in a day in LIVE",
                            entries_cancelled=True),
    Trigger.TOTAL_LOSS: Row(Policy.STOP_ENTRIES, ACCOUNT, Ends.OPERATOR, False, "velocity.risk at each close (S12-P05)",
                            "requirements §7: -10% from the peak in PAPER, the operator reviews; D18: $50 in LIVE",
                            entries_cancelled=True),
    Trigger.UNKNOWN_RESULT: Row(Policy.STOP_ENTRIES, ACCOUNT, Ends.RESOLVED, False,
                                "execution (S13: an execution with no commission report) and reconciliation (S14: an "
                                "accounting error), through HaltBook.pending",
                                "V1 lesson 2 (V1_SAFETY_CODE_SCOUT); Juno's S12-P08 review S5 and round 2"),
    Trigger.RECONCILIATION_MISMATCH: Row(Policy.CANCEL_PENDING_ENTRIES, ACCOUNT, Ends.RESOLVED, False,
                                         "reconciliation (S14)", "ARCHITECTURE §5.3, EX-3"),
    Trigger.UNEXPLAINED_QTY: Row(Policy.CANCEL_PENDING_ENTRIES, ACCOUNT, Ends.RESOLVED, True, "reconciliation (S14)",
                                 "ARCHITECTURE §5.3: a MISMATCH, never REDUCE; Telegram, urgent"),
    Trigger.CONNECTION_LOST: Row(Policy.CANCEL_PENDING_ENTRIES, ACCOUNT, Ends.RESOLVED, False,
                                 "the executor's link watch, once per outage (velocity.engine.link_halt; S13-P07)",
                                 "EX-4, ADR-017 rule 9: no sends meanwhile; working entries cancelled once connected "
                                 "again; resting stops stay at IBKR; ends only through the reconciliation after it",
                                 released_by="reconciliation"),
    Trigger.STALE_INPUT: Row(Policy.STOP_ENTRIES, ACCOUNT, Ends.RESOLVED, False,
                             "an account-wide stale input (not wired yet: S12-P06's stale bars and research are vetoes "
                             "per entry), a broken ledger chain, a missing Telegram or Flex secret, a pending result "
                             "the halt book refused (velocity.engine.executions, S13-P10, R2-P3-6)",
                             "ARCHITECTURE §3.2; ADR-002 rule 7"),
    Trigger.KNOWN_QTY_DIFF: Row(Policy.REDUCE, NAME, Ends.RESOLVED, False, "reconciliation (S14)",
                                "RK-2, EX-2: a duplicate or over-fill Velocity's own executions explain"),
    Trigger.PRICE_BREACH: Row(Policy.STOP_ENTRIES, NAME, Ends.RESOLVED, False,
                              "risk's own sizing at every entry (POSITION_CAP, TOTAL_CAP and INDUSTRY_CAP allow 0 "
                              "shares once price movement fills a limit), or an explicit trip",
                              "RK-2: no adds; never a sale started by risk (OR-3, OR-4)"),
    Trigger.OPERATOR_KILL: Row(None, AS_NAMED, Ends.OPERATOR, True, "the operator's command, in their words",
                               "RK-3: FLATTEN only on the operator's command"),
})
RISK_OWN = frozenset({Trigger.DAILY_LOSS, Trigger.TOTAL_LOSS, Trigger.UNKNOWN_RESULT})  # tripped only by the book
CANCELS = frozenset({Policy.CANCEL_PENDING_ENTRIES, Policy.FLATTEN})  # the policies that cancel working entries


def releasers(trigger: Trigger) -> frozenset[str] | None:
    """Who the table lets release a halt of ``trigger`` (``Release.by``), as ``_refused`` and ``HaltBook.release``
    apply it: nobody for a daily halt (it ends after its session); only the operator for a total halt and a kill
    command; only ``Row.released_by`` where the row names one (a lost connection: the reconciliation); only a resolver
    (``RESOLVERS``) for a pending result, with its resolution. None: any maker with recorded evidence. The ledger keeps
    a copy, so it refuses a release the table forbids (``velocity.ledger.log.HALT_RELEASERS``; a test keeps them equal;
    Juno's S14-P09 round 5, R5-P3-2)."""
    row = TABLE[trigger]
    if row.ends is Ends.SESSION:
        return frozenset()
    if row.ends is Ends.OPERATOR:
        return frozenset({OPERATOR})
    if trigger is Trigger.UNKNOWN_RESULT:
        return frozenset(RESOLVERS)
    return None if row.released_by is None else frozenset({row.released_by})


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _money(value: object, name: str, *, optional: bool = False) -> None:
    if value is None and optional:
        return
    if type(value) is not Decimal or not value.is_finite():
        raise ValueError(f"{name} is a finite Decimal (ADR-007)")


def _utc(value: dt.datetime, name: str) -> dt.datetime:
    return as_utc(value, name).astimezone(dt.timezone.utc)


@dataclass(frozen=True)
class Halt:
    """One halt, as tripped. ``session`` is the first decision session it applies to; ``through`` the last one (a
    daily halt's own session), None until it is released. ``security_id`` None is the whole account."""

    halt_id: str
    trigger: Trigger
    policy: Policy
    session: dt.date
    text: str
    set_at: dt.datetime
    through: dt.date | None = None
    security_id: str | None = None
    quantity: int | None = None  # REDUCE: the explained excess to sell
    words: str | None = None  # OPERATOR_KILL: the operator's own words

    def __post_init__(self) -> None:
        if type(self.trigger) is not Trigger or type(self.policy) is not Policy:
            raise ValueError("a halt's trigger and policy are a Trigger and a Policy")
        row, policy = TABLE[self.trigger], self.policy
        if not (_text(self.halt_id) and _text(self.text)) or type(self.session) is not dt.date:
            raise ValueError("a halt has an id, a text and the decision session it starts on")
        _utc(self.set_at, "set_at")
        if row.policy is None:
            if not _text(self.words):
                raise ValueError("the operator's kill command is recorded in the operator's own words")
        elif policy is not row.policy:
            raise ValueError(f"{self.trigger.value} stops with {row.policy.value} (ARCHITECTURE §3.2), not {policy.value}")
        elif self.words is not None:
            raise ValueError("only the operator's kill command carries the operator's words")
        if row.scope == ACCOUNT and self.security_id is not None:
            raise ValueError(f"{self.trigger.value} stops the whole account")
        if row.scope == NAME and not _text(self.security_id):
            raise ValueError(f"{self.trigger.value} names its security")
        if (policy is Policy.REDUCE) != (self.quantity is not None):
            raise ValueError("a REDUCE names the excess its sale sells, and only a REDUCE does")
        if policy is Policy.REDUCE and not _text(self.security_id):
            raise ValueError("a REDUCE sells one security's excess: it names that security, never the whole account")
        if self.quantity is not None and (type(self.quantity) is not int or self.quantity < 1):
            raise ValueError("a REDUCE sells a whole number of shares, at least one")
        if (row.ends is Ends.SESSION) != (self.through is not None) or (self.through is not None
                                                                         and self.through < self.session):
            raise ValueError("a daily halt ends after its own session, and only a daily halt ends by itself")

    def applies(self, session: dt.date, security_id: str | None = None) -> bool:
        """Whether it binds ``session`` (releases aside) and, with ``security_id``, that security."""
        if session < self.session or (self.through is not None and session > self.through):
            return False
        return security_id is None or self.security_id is None or self.security_id == security_id


@dataclass(frozen=True)
class Release:
    """A halt ended by an explicit, recorded step. ``after``: the decision session in progress when it was recorded;
    the halt still binds it and no longer binds any later one (tighten only during a session)."""

    halt_id: str
    after: dt.date
    by: str  # "operator", or the resolving source ("commissionReport", "flex", "reconciliation", "reconnect")
    words: str  # the operator's words, or the evidence
    at: dt.datetime

    def __post_init__(self) -> None:
        if not (_text(self.halt_id) and _text(self.by) and _text(self.words)) or type(self.after) is not dt.date:
            raise ValueError("a release names its halt, who released it and why, and the session it was made in")
        _utc(self.at, "at")


@dataclass(frozen=True)
class Pending:
    """A result not yet known net (Juno's S12-P08 review S5, round 2; S12-P05 review P2-4). On the equity basis the
    only unknown part of a booked execution is its **commission and fees**: the money source has booked the trade's
    price, so nothing the equity already holds is taken out. ``estimate`` is the worst case of that unbooked part the
    halts count while it is pending, at most 0 (the planned costs, at the $1 minimum each side: Finch's S5 rule 4; a
    rebate is never credited early), None when no worst case can be bounded (an accounting error: the figure is then
    unknown). ``counted`` is what the money source has booked of that part meanwhile, at most 0 (normally 0); the
    real result replaces it, so a mark never counts a commission twice (S13-P10 books a commission exactly when it
    calls ``resolve``). ``session`` is the first close whose figure counts it, the execution's own trading session.
    ``deadline``: after it, an urgent alert; persisted with ``set_at``, so a restart never restarts it."""

    key: str
    security_id: str
    session: dt.date
    estimate: Decimal | None
    counted: Decimal
    why: str
    set_at: dt.datetime
    deadline: dt.datetime

    def __post_init__(self) -> None:
        if not (_text(self.key) and _text(self.security_id) and _text(self.why)) or type(self.session) is not dt.date:
            raise ValueError("a pending result names its key, its security, its session and why it is pending")
        _money(self.estimate, "estimate", optional=True)
        _money(self.counted, "counted")
        if self.estimate is not None and self.estimate > 0:
            raise ValueError("a pending result is never credited early: its estimate is at most 0")
        if self.counted > 0:
            raise ValueError("a pending result is the unbooked commission and fees: what is booked of them is at most "
                             "0, never a trade's gain (S12-P05 review P2-4)")
        if _utc(self.deadline, "deadline") < _utc(self.set_at, "set_at"):
            raise ValueError("a pending result's deadline is after it was registered")


@dataclass(frozen=True)
class Resolution:
    """The real result of a pending one, replacing its estimate in every figure it was in (never added on top), from
    one of ``RESOLVERS``."""

    key: str
    real: Decimal
    by: str
    words: str
    at: dt.datetime

    def __post_init__(self) -> None:
        if not (_text(self.key) and self.by in RESOLVERS and _text(self.words)):
            raise ValueError(f"a resolution names its result, its source ({' or '.join(RESOLVERS)}) and its evidence")
        _money(self.real, "real")
        _utc(self.at, "at")


@dataclass(frozen=True)
class Mark:
    """The account at one close: its equity (None when it could not be valued), the results pending then, and the
    halt limits measured with (the lower kept when a close is observed again)."""

    session: dt.date
    equity: Decimal | None
    pending: tuple[str, ...]
    daily_limit: Decimal
    total_limit: Decimal
    at: dt.datetime
    source: str = "close"  # "close": observed by risk; else an opening figure's source (HaltBook.opening)

    def __post_init__(self) -> None:
        if type(self.session) is not dt.date or not all(_text(k) for k in self.pending) or not _text(self.source):
            raise ValueError("a mark names its session, its source and the keys of the results pending then")
        _money(self.equity, "equity", optional=True)
        _money(self.daily_limit, "daily_limit")
        _money(self.total_limit, "total_limit")
        _utc(self.at, "at")


def halt_limits(limits: Limits, section_7: bool, start: Decimal | None, peak: Decimal | None) -> tuple[Decimal, Decimal]:
    """(daily, total) loss limits: the configured ``daily_halt_usd`` and ``total_halt_usd`` (in LIVE and
    LIVE_READ_ONLY at most D18's $15 and $50: ``limits.check_limits``); under requirements §7 (PAPER, and a
    paper-shaped DEV or BACKTEST run) also at most 2% of the equity at the previous close and 10% of the peak, the
    smaller winning, so a typo in ``total_capital_usd`` cannot scale them (as Juno's S12-P02 review N4 for the planned
    loss). Rounded down to a cent: a limit is never rounded looser."""
    daily, total = limits.daily_halt_usd, limits.total_halt_usd
    if section_7 and start is not None and start > 0:
        daily = min(daily, SECTION_7_SHARES["daily_halt_usd"] * start)
    if section_7 and peak is not None and peak > 0:
        total = min(total, SECTION_7_SHARES["total_halt_usd"] * peak)
    return daily.quantize(CENT, ROUND_FLOOR), total.quantize(CENT, ROUND_FLOOR)


@dataclass(frozen=True)
class HaltState:
    """The halts binding one decision session, read fresh from the store (``HaltBook.state``). ``problem``: the store
    could not be read or kept, so every entry waits (fail closed); exits and stops never do."""

    session: dt.date
    halts: tuple[Halt, ...]
    problem: str | None = None

    def entry_vetoes(self, security_id: str) -> list[Reason]:
        """Every reason this state blocks a new entry in ``security_id``: all four policies do, in their scope."""
        out = [Reason("HALT_STATE_UNREADABLE", f"the halt state could not be read or kept ({self.problem}): no new "
                                               "entry until the operator repairs it (S12-P05)")] if self.problem else []
        for h in self.halts:
            if h.applies(self.session, security_id):
                where = "the whole account" if h.security_id is None else h.security_id
                out.append(Reason(f"HALT_{h.trigger.value}", f"{h.policy.value} on {where} since "
                                                             f"{h.session.isoformat()}: {h.text} ({h.halt_id})"))
        return out

    def cancelling(self, security_id: str) -> tuple[Halt, ...]:
        """The halts that cancel the working entries in ``security_id``: CANCEL_PENDING_ENTRIES, FLATTEN, and the
        loss halts (``Row.entries_cancelled``), in the state's order."""
        return tuple(h for h in self.halts if (h.policy in CANCELS or TABLE[h.trigger].entries_cancelled)
                     and h.applies(self.session, security_id))

    def cancels(self, security_id: str) -> bool:
        """Whether a halt cancels the working entries in ``security_id`` (``cancelling``)."""
        return bool(self.cancelling(security_id))

    def flattening(self, security_id: str) -> tuple[Halt, ...]:
        """The operator's FLATTEN halts that cover ``security_id``, in the state's order."""
        return tuple(h for h in self.halts if h.policy is Policy.FLATTEN and h.applies(self.session, security_id))

    def flattens(self, security_id: str) -> bool:
        """Whether the operator's FLATTEN covers ``security_id``: then a working exit that is not market-on-open is
        cancelled too, so no resting exit that may never fill can hold back the shares FLATTEN sells."""
        return bool(self.flattening(security_id))

    def selling(self) -> tuple[Halt, ...]:
        """The halts that ask for a sale: REDUCE (the explained excess, once) and FLATTEN (everything in scope)."""
        return tuple(h for h in self.halts if h.policy in (Policy.REDUCE, Policy.FLATTEN))

    def as_record(self) -> dict[str, object]:
        """The ``halt_state`` of a ``risk_review`` record (DATA_CONTRACTS §3)."""
        return {"session": self.session, "problem": self.problem, "halts": [_halt_ref(h) for h in self.halts]}


def _halt_ref(h: Halt) -> dict[str, object]:
    """One halt as a record names it: its id, trigger, policy, scope (``security_id``, None for the whole account) and
    the sessions it binds (``since``, ``through``)."""
    return {"halt_id": h.halt_id, "trigger": h.trigger.value, "policy": h.policy.value, "security_id": h.security_id,
            "since": h.session, "through": h.through}


CANCELLED_LEGS = ("entry", "exit")  # the roles a halt cancels: never a protective stop (RK-4, ADR-018 rule 4)


def has_decision(decision_id: object) -> bool:
    """Whether a working order carries a Velocity decision: its decision id is text and not blank (S13-P07 F3). An
    order without one (the operator's own, or one of Velocity's the ledger cannot match) is never cancelled
    (ADR-018 rules 3 and 5): ``Risk.cancels`` keeps it and alerts the operator."""
    return _text(decision_id)


@dataclass(frozen=True)
class HaltCancel:
    """One working order the halts cancel (``Risk.cancels``), with why (S13-P03; Juno's S12-P05 review P3-3: "why
    was this order cancelled" has a decision trace, DE-3): the order, the decision whose approved leg it is, its
    security and role (an entry, or under FLATTEN an exit that is not market-on-open; never a protective stop), the
    decision session whose halt state cancels it, and every halt there that does, with its trigger and policy.

    The order's id, decision and security are the executor's facts (``WorkingOrder``), kept as given; a decision id
    that is not text, or is blank, is recorded as None (none named), so the record shape stays valid. ``Risk.cancels``
    never names such an order (S13-P07 F3, ``has_decision``: kept and alerted, ADR-018 rules 3 and 5). What risk adds
    itself, the role, the session and the halts, is checked."""

    order_id: str
    decision_id: str | None  # None when the executor names no decision (Risk.cancels never names such an order)
    security_id: str
    leg: str
    session: dt.date
    halts: tuple[Halt, ...]

    def __post_init__(self) -> None:
        if not has_decision(self.decision_id):
            object.__setattr__(self, "decision_id", None)
        if self.leg not in CANCELLED_LEGS:
            raise ValueError(f"a halt cancels an entry or an exit, never a {self.leg!r} (RK-4: never a stop)")
        if type(self.session) is not dt.date:
            raise ValueError("a halt's cancel names the decision session whose halts cancel it")
        if not self.halts or not all(type(h) is Halt and h.applies(self.session, self.security_id)
                                     for h in self.halts):
            raise ValueError("a halt's cancel names every halt that cancels it, each binding its session and security")

    def as_record(self) -> dict[str, object]:
        """The halt part of a ``halt_cancel`` record (DATA_CONTRACTS §3; ``velocity.engine.journal.cancel_record``)."""
        return {"order_id": self.order_id, "decision_id": self.decision_id, "security_id": self.security_id,
                "leg": self.leg, "session": self.session, "halts": [_halt_ref(h) for h in self.halts]}


class Sessions(Protocol):
    """The exchange calendar the book counts days on (``velocity.data.calendar.MarketCalendar``, XNYS)."""

    def previous_session(self, day: dt.date) -> dt.date: ...

    def last_closed_session(self, now: dt.datetime) -> dt.date: ...


class HaltStore(Protocol):
    """Where the book keeps its document. ``load`` answers the document, or None before the first write, and raises
    when it cannot be read; ``update`` runs ``change`` on the current document under the writer's lock, keeps the
    result durably (raising when it could not) and returns it."""

    persisted: bool

    def load(self) -> Mapping[str, Any] | None: ...

    def update(self, change: Callable[[Mapping[str, Any] | None], Mapping[str, Any]]) -> Mapping[str, Any]: ...


class MemoryStore:
    """The DEV and BACKTEST store: in memory only (a replay's halts end with it). A ``HaltBook`` given one keeps its
    records itself and never calls it; it stays a complete ``HaltStore`` for anything else."""

    persisted = False

    def __init__(self) -> None:
        self._doc: Mapping[str, Any] | None = None

    def load(self) -> Mapping[str, Any] | None:
        return self._doc

    def update(self, change: Callable[[Mapping[str, Any] | None], Mapping[str, Any]]) -> Mapping[str, Any]:
        self._doc = change(self._doc)
        return self._doc


class HaltStateError(RuntimeError):
    """The stored halt state cannot be read, or lost or changed a record: no entry until the operator repairs it."""


@dataclass(frozen=True)
class _Book:
    marks: tuple[Mark, ...] = ()
    halts: tuple[Halt, ...] = ()
    releases: tuple[Release, ...] = ()
    pending: tuple[Pending, ...] = ()
    resolutions: tuple[Resolution, ...] = ()


# each collection of the book and the field that names its records, once each
FIELDS = (("marks", "session"), ("halts", "halt_id"), ("releases", "halt_id"), ("pending", "key"),
          ("resolutions", "key"))
_Key = tuple[str, Any]


def _day(value: Any) -> dt.date:
    if not isinstance(value, str):
        raise ValueError("a session is an ISO date")
    return dt.date.fromisoformat(value)


def _time(value: Any) -> dt.datetime:
    if not isinstance(value, str):
        raise ValueError("a time is ISO text with its UTC offset")
    return _utc(dt.datetime.fromisoformat(value), "time")


def _dec(value: Any) -> Decimal | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("money is stored as text")
    return Decimal(value)


def _maybe(value: Any, read: Callable[[Any], Any]) -> Any:
    return None if value is None else read(value)


def _encode(book: _Book, mode: str) -> dict[str, Any]:
    def day(d: dt.date | None) -> str | None:
        return None if d is None else d.isoformat()

    def time(t: dt.datetime) -> str:
        return t.astimezone(dt.timezone.utc).isoformat()

    def dec(v: Decimal | None) -> str | None:
        return None if v is None else str(v)

    return {
        "schema": SCHEMA, "mode": mode,
        "marks": [{"session": day(m.session), "equity": dec(m.equity), "pending": list(m.pending),
                   "daily_limit": dec(m.daily_limit), "total_limit": dec(m.total_limit), "at": time(m.at),
                   "source": m.source}
                  for m in book.marks],
        "halts": [{"halt_id": h.halt_id, "trigger": h.trigger.value, "policy": h.policy.value,
                   "session": day(h.session), "through": day(h.through), "text": h.text, "set_at": time(h.set_at),
                   "security_id": h.security_id, "quantity": h.quantity, "words": h.words} for h in book.halts],
        "releases": [{"halt_id": r.halt_id, "after": day(r.after), "by": r.by, "words": r.words, "at": time(r.at)}
                     for r in book.releases],
        "pending": [{"key": p.key, "security_id": p.security_id, "session": day(p.session),
                     "estimate": dec(p.estimate), "counted": dec(p.counted), "why": p.why, "set_at": time(p.set_at),
                     "deadline": time(p.deadline)} for p in book.pending],
        "resolutions": [{"key": r.key, "real": dec(r.real), "by": r.by, "words": r.words, "at": time(r.at)}
                        for r in book.resolutions],
    }


def _decode(doc: Mapping[str, Any] | None, mode: str) -> _Book:
    """The book in a stored document; HaltStateError for anything but a complete document of this mode. Whether its
    releases are ones the table allows is ``_refused``'s question."""
    if doc is None:
        return _Book()
    try:
        if doc.get("schema") != SCHEMA or doc.get("mode") != mode:
            raise ValueError(f"not a {SCHEMA} document of {mode}")
        book = _Book(
            marks=tuple(Mark(_day(m["session"]), _dec(m["equity"]), tuple(m["pending"]), _dec(m["daily_limit"]),
                             _dec(m["total_limit"]), _time(m["at"]), m["source"])  # type: ignore[arg-type]
                       for m in doc["marks"]),
            halts=tuple(Halt(h["halt_id"], Trigger(h["trigger"]), Policy(h["policy"]), _day(h["session"]), h["text"],
                             _time(h["set_at"]), _maybe(h["through"], _day), h["security_id"], h["quantity"],
                             h["words"]) for h in doc["halts"]),
            releases=tuple(Release(r["halt_id"], _day(r["after"]), r["by"], r["words"], _time(r["at"]))
                           for r in doc["releases"]),
            pending=tuple(Pending(p["key"], p["security_id"], _day(p["session"]), _dec(p["estimate"]),
                                  _dec(p["counted"]), p["why"], _time(p["set_at"]), _time(p["deadline"]))  # type: ignore[arg-type]
                          for p in doc["pending"]),
            resolutions=tuple(Resolution(r["key"], _dec(r["real"]), r["by"], r["words"], _time(r["at"]))  # type: ignore[arg-type]
                              for r in doc["resolutions"]))
    except (KeyError, TypeError, ValueError, ArithmeticError, AttributeError) as exc:
        raise HaltStateError(f"the stored halt state is not readable ({type(exc).__name__}: {exc})") from None
    if any(len({getattr(r, key) for r in getattr(book, name)}) != len(getattr(book, name)) for name, key in FIELDS):
        raise HaltStateError("the stored halt state repeats a record")
    return book


def _refused(book: _Book, sessions: Sessions | None) -> tuple[tuple[Release, str], ...]:
    """Every release the table does not allow, whoever wrote it, with why (Juno's S12-P05 review P2-1): it names a
    halt; a daily halt is never released; a total halt and a kill command only by the operator; a lost connection only
    by the reconciliation (``Row.released_by``; S13-P07); a pending result only with its resolution, by the same
    source; it never ends before its halt began; and, with a calendar, never
    before the decision session in progress at its own recorded time (round 2, R2-P3-1: a release ``HaltBook``
    writes never does, so only a writer that skips it can, and it would loosen a check of that session, after a
    restart or before the engine observes the close), nor at a time the calendar cannot place. A read drops only
    these and keeps every other record binding (round 3, R3-P3-1); a write refuses the whole file."""
    halts = {h.halt_id: h for h in book.halts}
    resolved = {f"UNKNOWN_RESULT-{r.key}": r.by for r in book.resolutions}
    out: list[tuple[Release, str]] = []
    for r in book.releases:
        halt = halts.get(r.halt_id)
        if halt is None:
            why = "it names no halt"
        elif TABLE[halt.trigger].ends is Ends.SESSION:
            why = "a daily halt is never released"
        elif TABLE[halt.trigger].ends is Ends.OPERATOR and r.by != OPERATOR:
            why = f"only the operator releases {halt.trigger.value}"
        elif TABLE[halt.trigger].released_by not in (None, r.by):
            why = f"{halt.trigger.value} ends only through the {TABLE[halt.trigger].released_by}"
        elif halt.trigger is Trigger.UNKNOWN_RESULT and resolved.get(r.halt_id) != r.by:
            why = "a pending result is released only with its resolution"
        elif r.after < halt.session:
            why = "it ends before its halt began"
        else:
            try:
                made_in = _recorded_in(r, sessions)
            except HaltStateError as exc:
                out.append((r, str(exc)))
                continue
            if made_in is None or r.after >= made_in:
                continue
            why = f"it ends before {made_in.isoformat()}, the decision session in progress when it was recorded"
        out.append((r, why))
    return tuple(out)


def _refusal(refused: tuple[tuple[Release, str], ...]) -> str:
    return "; ".join(f"holds a release the table does not allow ({r.halt_id}: {why})" for r, why in refused)


def _recorded_in(release: Release, sessions: Sessions | None) -> dt.date | None:
    """The decision session in progress at a release's recorded time, or None without a calendar (DEV, BACKTEST).
    HaltStateError for a time the calendar cannot place: never a release the table can check."""
    if sessions is None:
        return None
    try:
        return sessions.last_closed_session(release.at)
    except Exception as exc:
        raise HaltStateError(f"its time {release.at.isoformat()} is one the calendar cannot place "
                             f"({type(exc).__name__})") from None


def _records(book: _Book) -> dict[_Key, Any]:
    return {(name, getattr(r, key)): r for name, key in FIELDS for r in getattr(book, name)}


def _tighter(mark: Mark, than: Mark) -> bool:
    """Whether ``mark`` is ``than`` observed again elsewhere, tightened only: a figure no better (unknown is the
    worst), limits no looser, no pending key dropped."""
    return (mark.equity is None or (than.equity is not None and mark.equity <= than.equity)) \
        and mark.daily_limit <= than.daily_limit and mark.total_limit <= than.total_limit \
        and set(than.pending) <= set(mark.pending)


def _lost(stored: _Book, known: _Book, ours: set[_Key]) -> int:
    """How many records this process knows the store has lost or changed, leaving out ``ours`` (records this process
    made whose write failed). A mark may come back tightened, by another writer observing the close again."""
    have = _records(stored)
    count = 0
    for k, record in _records(known).items():
        other = have.get(k)
        if other == record or (k[0] == "marks" and other is not None and _tighter(other, record)):
            continue
        if k in ours and (other is None or k[0] == "marks"):  # not written yet (a mark of ours may be the tighter)
            continue
        count += 1  # lost, changed, or another writer's record under the id of one of ours
    return count


def _union(stored: _Book, known: _Book) -> _Book:
    """Every record of both: the store's, and the ones only this process holds. Two versions of one mark give the
    tighter of both; of any other record, this process's own (what it saw first binds)."""
    merged = _records(stored)
    for k, record in _records(known).items():
        other = merged.get(k)
        if other is None or k[0] != "marks":
            merged[k] = record
        elif not _tighter(other, record):
            worse = None if other.equity is None or record.equity is None else min(other.equity, record.equity)
            merged[k] = Mark(other.session, worse, tuple(sorted(set(other.pending) | set(record.pending))),
                             min(other.daily_limit, record.daily_limit), min(other.total_limit, record.total_limit),
                             other.at, other.source)
    out = {name: [r for (n, _), r in merged.items() if n == name] for name, _ in FIELDS}
    return _Book(marks=tuple(sorted(out["marks"], key=lambda m: m.session)), halts=tuple(out["halts"]),
                 releases=tuple(out["releases"]), pending=tuple(out["pending"]),
                 resolutions=tuple(out["resolutions"]))


class HaltBook:
    """The account's halts, their releases, the pending results and the marks at each close (module docstring)."""

    def __init__(self, mode: str, store: HaltStore | None = None, *, sessions: Sessions | None = None) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}: fail closed (SC-8)")
        keeper = store if store is not None else MemoryStore()
        if mode not in SIM_MODES and (not getattr(keeper, "persisted", False) or sessions is None):
            raise ValueError(f"{mode} keeps its halt state durably and counts days on the exchange calendar: give "
                             "the book a persisted store and the XNYS sessions (S12-P05)")
        self._mode = mode
        self._keeper = keeper
        self._sessions = sessions  # None only in DEV and BACKTEST: then the newest earlier mark is the previous close
        self._memory = type(keeper) is MemoryStore  # the book is the memory: no document to read back or write
        self._book = _Book()  # every record this process knows; each binds it, whatever the store says
        self._ours: set[_Key] = set()  # records this process made whose write failed: put back at the next read
        self._problem: str | None = None
        self._loaded = False  # releases on the first read are history; after it, a new one may not be backdated
        self._refresh()
        self._loaded = True

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def persisted(self) -> bool:
        return bool(getattr(self._keeper, "persisted", False))

    @property
    def problem(self) -> str | None:
        """Why the store cannot be trusted at the last read or write, or None. While it lasts every entry waits; it
        ends when the store reads back whole: a failed write of this process's own is put back at the next read, and
        a record someone else removed or changed only by the operator's repair of the file."""
        return self._problem

    # ------------------------------------------------------------------ reading

    def _refresh(self) -> None:
        """Read the store fresh. What it holds that this process did not know (another writer's halt) binds from now
        on; a record this process knows binds whatever the store says. A record the store lost or changed is a
        problem; one of this process's own whose write failed is written back. A release the table does not allow,
        or one backdated, is dropped and never adopted, and every other record of the store still binds, so a
        restarted engine on such a file still sells for an operator's FLATTEN in it (Juno's S12-P05 round 3,
        R3-P3-1): a problem, until the operator repairs the file."""
        if self._memory:
            return
        try:
            stored = _decode(self._keeper.load(), self._mode)
        except Exception as exc:  # unreadable: every entry waits, and what this process knows still binds
            self._problem = f"{type(exc).__name__}: {exc}"
            return
        refused = _refused(stored, self._sessions)
        if refused:
            dropped = {r for r, _ in refused}
            stored = replace(stored, releases=tuple(r for r in stored.releases if r not in dropped))
        backdated = self._backdated(stored)
        if backdated:  # never adopted: it would loosen a check of the session in progress
            stored = replace(stored, releases=tuple(r for r in stored.releases if r not in backdated))
        lost = _lost(stored, self._book, self._ours)
        if refused or lost or backdated:
            found = [_refusal(refused)] if refused else []
            found += [f"lost or changed {lost} of its records"] if lost else []
            found += [f"holds {len(backdated)} backdated releases"] if backdated else []
            self._problem = (f"HaltStateError: the stored halt state {'; '.join(found)}: a halt may only tighten; the "
                             "operator repairs the file (S12-P05)")
            self._book = _union(stored, self._book)
            return
        if self._ours:
            self._write(lambda book: book)  # put this process's unsaved records back; the write sets the problem
            return
        self._book, self._problem = stored, None

    def _backdated(self, stored: _Book) -> list[Release]:
        """Releases another writer recorded since this process last read the store whose ``after`` is before the
        newest close this process knows (Juno's S12-P05 review P2-1). A release written through ``HaltBook`` ends
        after the session in progress, never before the newest close in the file, so only a hand edit or a tool
        that skips the table can make one; adopting it would loosen a check of the session in progress."""
        if not self._loaded:
            return []
        known = {r.halt_id for r in self._book.releases}
        floor = max((m.session for m in self._book.marks if ("marks", m.session) not in self._ours), default=None)
        return [r for r in stored.releases if r.halt_id not in known and floor is not None and r.after < floor]

    def state(self, session: dt.date) -> HaltState:
        """The halts binding decision ``session``, from a fresh read of the store (ARCHITECTURE §3.1 check 2)."""
        if type(session) is not dt.date:
            raise ValueError("a decision session is a date")
        self._refresh()
        book = self._book
        return HaltState(session, tuple(h for h in book.halts if self._binds_in(h, session, book)), self._problem)

    def halts(self) -> tuple[Halt, ...]:
        return self._book.halts

    def releases(self) -> tuple[Release, ...]:
        return self._book.releases

    def marks(self) -> tuple[Mark, ...]:
        return self._book.marks

    def pending_results(self) -> tuple[Pending, ...]:
        """Results registered and not yet resolved."""
        done = {r.key for r in self._book.resolutions}
        return tuple(p for p in self._book.pending if p.key not in done)

    def results(self) -> dict[str, Decimal | None]:
        """Every registered result, from a fresh read of the store: its real result once resolved, None while it is
        pending. The connected money source (``velocity.engine.executions``, S13-P10) books a commission exactly when
        its result's resolution is in the book, never earlier or later (Juno's S12-P05 review P2-4), by reading this."""
        self._refresh()
        real = {r.key: r.real for r in self._book.resolutions}
        return {p.key: real.get(p.key) for p in self._book.pending}

    def overdue(self, now: dt.datetime) -> tuple[Pending, ...]:
        """Pending results past their deadline at ``now``: each alerts the operator as urgent."""
        now = _utc(now, "now")
        return tuple(p for p in self.pending_results() if p.deadline <= now)

    def figure(self, session: dt.date) -> Decimal | None:
        """The account's figure at ``session``'s close: its equity, with each result pending then at its real result
        if resolved since, else at its worst case, in place of what the equity counted for it. None when unknown."""
        mark = next((m for m in self._book.marks if m.session == session), None)
        return None if mark is None else self._figure(mark, self._book)

    @staticmethod
    def _figure(mark: Mark, book: _Book) -> Decimal | None:
        if mark.equity is None or not mark.pending:
            return mark.equity
        pending = {p.key: p for p in book.pending}
        real = {r.key: r.real for r in book.resolutions}
        total = mark.equity
        for key in mark.pending:
            p = pending.get(key)
            if p is None:
                return None
            counts = real.get(key, p.estimate)
            if counts is None:
                return None
            total += counts - p.counted  # replaces what the equity counted, never on top of it
        return total

    def _in_progress(self, at: dt.datetime, book: _Book) -> dt.date | None:
        """The decision session in progress at ``at``: the last closed exchange session, never before the newest
        observed close (without a calendar, DEV and BACKTEST: that close)."""
        newest = max((m.session for m in book.marks), default=None)
        found = self._sessions.last_closed_session(at) if self._sessions is not None else newest
        if found is None:
            return newest
        return found if newest is None else max(found, newest)

    # ------------------------------------------------------------------ writing

    def _write(self, apply: Callable[[_Book], _Book]) -> None:
        """Apply a change to the stored book under the writer's lock, with any record of this process's own whose
        write failed. A change the book refuses raises ValueError and nothing is written. When the store cannot be
        read whole or kept, the change still binds this process (it only tightens), is put back at the next read, and
        the problem blocks every entry meanwhile."""
        if self._memory:
            self._book = apply(self._book)
            return
        changed: list[_Book] = []

        def change(doc: Mapping[str, Any] | None) -> Mapping[str, Any]:
            current = _decode(doc, self._mode)
            refused = _refused(current, self._sessions)
            if refused:  # the evidence stays: a file the table refuses is never written over
                raise HaltStateError(f"the stored halt state {_refusal(refused)}: it is not written over (S12-P05)")
            lost = _lost(current, self._book, self._ours)
            if lost or self._backdated(current):
                raise HaltStateError(f"the stored halt state lost or changed {lost} of its records, or holds a "
                                     "backdated release: it is not written over (S12-P05)")
            changed.append(apply(_union(current, self._book)))
            return _encode(changed[-1], self._mode)

        try:
            self._keeper.update(change)
        except ValueError:
            if not changed:  # refused by the change itself, before anything was written
                raise
            self._problem = "the halt store refused the write"
        except Exception as exc:
            self._problem = f"{type(exc).__name__}: {exc}"
        else:
            self._book, self._ours, self._problem = changed[-1], set(), None
            return
        before = _records(self._book)
        self._book = apply(self._book)
        self._ours |= {k for k, r in _records(self._book).items() if before.get(k) != r}

    def observe(self, session: dt.date, equity: Decimal | None, *, limits: Limits, section_7: bool, quiet: bool,
                at: dt.datetime) -> tuple[Halt, ...]:
        """Record the account at ``session``'s close and trip the loss halts it reaches; returns the halts it tripped.
        ``quiet``: the account holds nothing and sold nothing on the session (a new book's first close may then be
        its baseline in every mode). A close observed again keeps the worse figure and the lower limits."""
        if type(session) is not dt.date or type(limits) is not Limits or type(section_7) is not bool \
                or type(quiet) is not bool:
            raise ValueError("observe takes the session, the risk limits and two flags")
        _money(equity, "equity", optional=True)
        at = _utc(at, "at")
        self._closed_by(session, at)
        tripped: list[Halt] = []

        def apply(book: _Book) -> _Book:
            done = {r.key for r in book.resolutions}
            open_keys = {p.key for p in book.pending if p.session <= session and p.key not in done}
            before, start_mark = self._before(book, session)
            start = self._figure(start_mark, book) if start_mark is not None else None
            daily, total = halt_limits(limits, section_7, start, self._peak(book, session))
            mark = Mark(session, equity, tuple(sorted(open_keys)), daily, total, at)
            old = next((m for m in book.marks if m.session == session), None)
            if old is not None:  # a close observed again: the worse figure, the lower limits (tighten only)
                worse = None if old.equity is None or equity is None else min(old.equity, equity)
                mark = Mark(session, worse, tuple(sorted(set(old.pending) | open_keys)), min(old.daily_limit, daily),
                            min(old.total_limit, total), old.at, old.source)
                if mark == old:
                    tripped[:] = []
                    return book
            marks = tuple(m for m in book.marks if m.session != session) + (mark,)
            book = replace(book, marks=tuple(sorted(marks, key=lambda m: m.session)))
            tripped[:] = self._check(book, mark, at, first_close_halts=not (quiet or self._mode in SIM_MODES))
            return replace(book, halts=book.halts + tuple(tripped))

        self._write(apply)
        return tuple(tripped)

    def _closed_by(self, session: dt.date, at: dt.datetime) -> None:
        """Refuse a figure for a session that has not closed at ``at`` (Juno's S12-P05 review P3-2): its mark would
        move the session in progress forward, and a halt tripped later with no session would skip the real one."""
        if self._sessions is None:
            return
        closed = self._sessions.last_closed_session(at)
        if closed is None or closed < session:
            raise ValueError(f"the {session.isoformat()} session has not closed at {at.isoformat()}: a close is "
                             "recorded only after it happened")

    def _before(self, book: _Book, session: dt.date) -> tuple[Mark | None, Mark | None]:
        """The newest mark before ``session``, and that mark again when it is the previous exchange session's (the
        daily result's start; None for a gap)."""
        earlier = [m for m in book.marks if m.session < session]
        before = max(earlier, key=lambda m: m.session) if earlier else None
        if before is None:
            return None, None
        previous = self._sessions.previous_session(session) if self._sessions is not None else before.session
        return before, before if before.session == previous else None

    def _peak(self, book: _Book, session: dt.date) -> Decimal | None:
        """The highest known figure before ``session``, counted from the session the operator last released a total
        halt in (requirements §7: the operator reviews, and the peak then counts again)."""
        reset = max((r.after for r in book.releases if self._trigger_of(r.halt_id, book) is Trigger.TOTAL_LOSS),
                    default=None)
        return max((f for m in book.marks if m.session < session and (reset is None or m.session >= reset)
                    for f in [self._figure(m, book)] if f is not None), default=None)

    def _check(self, book: _Book, mark: Mark, at: dt.datetime, *, first_close_halts: bool) -> list[Halt]:
        """The loss halts ``mark`` reaches, measured against its own limits (the lower ones kept when a close is
        observed again); a halt already recorded is not tripped twice. ``first_close_halts``: a new book's first close
        is a halt (an account that may have lost unseen), not a baseline."""
        session, daily, total = mark.session, mark.daily_limit, mark.total_limit
        before, start_mark = self._before(book, session)
        start = self._figure(start_mark, book) if start_mark is not None else None
        peak = self._peak(book, session)
        now = self._figure(mark, book)
        loss, why = None, None
        if now is None:  # unknown is the worst: never a baseline either
            why = ("the account could not be valued at this close (its money source or a holding's close is unknown), "
                   "or a pending result has no bounded worst case")
        elif before is None:  # a new book's first close: its baseline, when nothing can have been lost unseen
            if first_close_halts:
                why = ("a new halt book's first close, on an account that holds shares or sold today (give a new book "
                       "its opening figure: HaltBook.opening)")
        elif start_mark is None:
            why = f"the previous close was never observed (newest: {before.session}): this session's result is unknown"
        elif start is None:
            why = f"the previous close's figure ({before.session}) is unknown"
        else:
            loss = start - now
        out: list[Halt] = []
        if why is not None or (loss is not None and loss >= daily):
            text = (f"the daily result cannot be measured ({why}): fail closed" if why is not None else
                    f"lost {loss} USD net on the {session.isoformat()} session (from {start} to {now}), the daily halt "
                    f"is {daily}")
            halt_id = f"DAILY_LOSS-{session.isoformat()}"
            if all(h.halt_id != halt_id for h in book.halts):
                out.append(Halt(halt_id, Trigger.DAILY_LOSS, Policy.STOP_ENTRIES, session,
                                text + ": no new entry is sent for the next session's open (S12-P05)", at,
                                through=session))
        high = max((x for x in (peak, now) if x is not None), default=None)
        active = any(h.trigger is Trigger.TOTAL_LOSS and self._binds_in(h, session, book) for h in book.halts)
        if now is not None and high is not None and high - now >= total and not active:
            out.append(Halt(f"TOTAL_LOSS-{session.isoformat()}", Trigger.TOTAL_LOSS, Policy.STOP_ENTRIES, session,
                            f"{high - now} USD net below the peak of {high} (now {now}), the total halt is {total}: no "
                            "new entry until the operator reviews and releases it (requirements §7)", at))
        return out

    def opening(self, session: dt.date, equity: Decimal, *, limits: Limits, section_7: bool, source: str,
                at: dt.datetime) -> Mark:
        """A new book's opening figure: the account at a close before its first observed one, from a named source
        (S13's wiring: IBKR's net liquidation at that close; or the operator's words), so the first observed close has
        a known daily result. Only on a book with no marks: it never rewrites a figure."""
        _money(equity, "equity")
        if not _text(source) or type(limits) is not Limits:
            raise ValueError("an opening figure names its source and the risk limits")
        at = _utc(at, "at")
        self._closed_by(session, at)
        daily, total = halt_limits(limits, section_7, None, None)
        mark = Mark(session, equity, (), daily, total, at, source)

        def apply(book: _Book) -> _Book:
            if book.marks:
                raise ValueError("the book already has its figures: an opening figure only starts a new book")
            return replace(book, marks=(mark,))

        self._refresh()
        self._write(apply)  # a refused change raises here, before anything is written
        return mark

    @staticmethod
    def _trigger_of(halt_id: str, book: _Book) -> Trigger | None:
        return next((h.trigger for h in book.halts if h.halt_id == halt_id), None)

    @staticmethod
    def _binds_in(halt: Halt, session: dt.date, book: _Book) -> bool:
        released = next((r for r in book.releases if r.halt_id == halt.halt_id), None)
        return halt.applies(session) and (released is None or session <= released.after)

    def trip(self, trigger: Trigger, *, text: str, at: dt.datetime, session: dt.date | None = None,
             security_id: str | None = None, quantity: int | None = None, policy: Policy | None = None,
             words: str | None = None) -> Halt:
        """Record a halt of another owner's trigger (the table's ``owner``), or the operator's kill command
        (``OPERATOR_KILL``, with ``policy`` and ``words``: the only way to FLATTEN). The loss halts and pending results
        are the book's own (``observe``, ``pending``). ``session``: the decision session it starts on, by default the
        one in progress at ``at``. The operator's kill command raises HaltStateError when the store did not keep it,
        whether it comes through ``kill`` or here (``_kept``; Juno's S12-P05 round 3, R3-P3-2).

        Its id is ``<TRIGGER>-<session>-<n>-<time>``: ``n`` counts the file's halts (unique within the file, even for
        two halts made at one instant) and ``time`` is ``at`` (``halt_stamp``), so the id is unique beyond the file
        too: a kill sent after an older copy was put back never takes a lost kill's id (Juno's S14-P09 review round 4,
        P2-1)."""
        trigger = Trigger(trigger)
        if trigger in RISK_OWN:
            raise ValueError(f"{trigger.value} is tripped only by the book itself (observe, pending)")
        row = TABLE[trigger]
        if row.policy is not None and policy not in (None, row.policy):
            raise ValueError(f"{trigger.value} stops with {row.policy.value} (ARCHITECTURE §3.2)")
        at = _utc(at, "at")
        made: list[Halt] = []

        def apply(book: _Book) -> _Book:
            start = session or self._in_progress(at, book)
            if start is None:
                raise ValueError("no close has been observed and no calendar was given: name the session")
            made[:] = [Halt(f"{trigger.value}-{start.isoformat()}-{len(book.halts) + 1}-{halt_stamp(at)}", trigger,
                            policy or row.policy,  # type: ignore[arg-type]  # None only for OPERATOR_KILL: refused
                            start, text, at, security_id=security_id, quantity=quantity, words=words)]
            return replace(book, halts=book.halts + tuple(made))

        self._refresh()
        self._write(apply)  # a refused halt raises here, before anything is written
        if trigger is Trigger.OPERATOR_KILL:
            self._kept(("halts", made[0].halt_id), f"the operator's kill command ({made[0].policy.value}, "
                       f"{made[0].halt_id})")
        return made[0]

    def kill(self, policy: Policy, *, words: str, at: dt.datetime, security_id: str | None = None,
             quantity: int | None = None) -> Halt:
        """The operator's kill command (RK-3): the policy the operator names, recorded in the operator's own words.
        FLATTEN only this way; it ends only by the operator's release. HaltStateError when the store did not keep it
        (``trip``, ``_kept``): the command comes from another process, so the tool must say it is NOT recorded."""
        what = "the whole account" if security_id is None else security_id
        return self.trip(Trigger.OPERATOR_KILL, policy=Policy(policy), words=words, at=at, security_id=security_id,
                         quantity=quantity, text=f"the operator's kill command: {Policy(policy).value} on {what}")

    def _kept(self, key: _Key, what: str) -> None:
        """Raise HaltStateError when this process's kill ``key`` is not in the store (its write failed: a store
        problem, or a file holding a record the table refuses), with the kill's advice (``KILL_NOT_KEPT``). In the
        engine's own process the kill still binds and is written back at the next read; the operator's command comes
        from a tool that then exits, so it would be lost unseen (Juno's S12-P05 round 2, R2-P2-3). The tool reports
        NOT recorded; the runbook (``RUNBOOK``) says what next. A release has its own advice (``release``)."""
        if key in self._ours:
            raise HaltStateError(f"{what} is NOT recorded: the halt store did not keep it ({self._problem}). "
                                 f"{KILL_NOT_KEPT}")

    def release(self, halt_id: str, *, by: str, words: str, at: dt.datetime) -> Release:
        """End a halt by an explicit, recorded step. It still binds the decision session in progress, so the review
        and the send-time check of that session never loosen (tighten only); it ends from the next session on. A daily
        halt is never released (it ends after its session); a total halt and a kill command only by the operator; a
        pending result through ``resolve``, so its real result replaces its estimate. The operator's release raises
        HaltStateError when the store did not keep it, as the kill command does, and is then dropped from
        this process too: a loosening the operator was told is NOT recorded is never written later by a process that
        keeps running (Juno's S12-P05 round 3, R3-P3-3). The halt still binds."""
        at = _utc(at, "at")
        made: list[Release] = []

        def apply(book: _Book) -> _Book:
            halt = next((h for h in book.halts if h.halt_id == halt_id), None)
            if halt is None:
                raise ValueError(f"no halt {halt_id!r}")
            if any(r.halt_id == halt_id for r in book.releases):
                raise ValueError(f"{halt_id} is already released")
            row = TABLE[halt.trigger]
            if row.ends is Ends.SESSION:
                raise ValueError("a daily halt is never released: it ends after its own session")
            if row.ends is Ends.OPERATOR and by != OPERATOR:
                raise ValueError(f"only the operator releases {halt.trigger.value} (requirements §7, RK-3)")
            if row.released_by is not None and by != row.released_by:
                raise ValueError(f"{halt.trigger.value} ends only through the {row.released_by} (ARCHITECTURE §3.2)")
            if halt.trigger is Trigger.UNKNOWN_RESULT:
                raise ValueError("a pending result ends through resolve(), with its real result")
            in_progress = self._in_progress(at, book) or halt.session
            made[:] = [Release(halt_id, max(in_progress, halt.session), by, words, at)]
            return replace(book, releases=book.releases + tuple(made))

        self._refresh()
        self._write(apply)  # a refused change raises here, before anything is written
        key: _Key = ("releases", halt_id)
        if by == OPERATOR and key in self._ours:  # never kept: forget it here as well, so no later read writes it
            self._book = replace(self._book, releases=tuple(r for r in self._book.releases if r != made[0]))
            self._ours.discard(key)
            raise HaltStateError(f"the operator's release of {halt_id} is NOT recorded: the halt store did not keep it "
                                 f"({self._problem}). {RELEASE_NOT_KEPT}")
        return made[0]

    def pending(self, key: str, *, security_id: str, session: dt.date, worst: Decimal | None, counted: Decimal,
                why: str, at: dt.datetime, alert_after: dt.timedelta = PENDING_ALERT_AFTER) -> Halt:
        """Register an execution whose commission and fees are not known yet (``Pending``), and trip its
        UNKNOWN_RESULT halt: no new entries until ``resolve``. ``worst``: the worst case of those costs (None when it
        cannot be bounded); the halts count ``min(worst, 0)``, so a rebate is never credited early. ``counted``: what
        the money source has booked of them (normally 0).

        Two sessions, two meanings (S12-P05 review P1-1): ``session`` is the execution's own trading session, the first
        close whose figure counts the result; the halt starts on the **decision session in progress** at ``at``, the
        one whose entries are being sent. So a fill at T+1's open whose commission report comes seconds later is
        resolved, and released, within decision session T: the BUYs decided at T+1's close never see it. A report that
        comes after T+1's close blocks them, and the send-time check before T+2's open.

        Registering the same key again with the same facts changes nothing, so a restart that replays the execution
        keeps the first registration's time and deadline (Juno's S12-P08 round 2, rule 3).

        ``at`` is the execution's own time (IBKR's), never the clock of a restart that replays it (Juno's S14-P09 round
        5, R5-P3-1): the halt's ``since`` comes from ``at`` and the newest observed close, and its id
        ``UNKNOWN_RESULT-<key>`` names no time. So after an older halt file is put back, a replay registers the facts
        the ledger knows only with that time, and before the book observes a close later than the session then in
        progress (the floor at the newest close moves ``since`` to it). Otherwise its halt has other facts: the halt
        the ledger knows stays lacking (``velocity.risk.halt_history``; every entry waits) until a copy that holds it
        is put back, since ``resolve`` ends only the new one. That fails closed; S13-P10's replay must avoid it."""
        _money(worst, "worst", optional=True)
        at = _utc(at, "at")
        estimate = None if worst is None else min(worst, ZERO)  # a rebate counts as 0 until known (round 2, rule 2)
        halt_id = f"UNKNOWN_RESULT-{key}"
        self._refresh()
        known = next((p for p in self._book.pending if p.key == key), None)
        if known is not None:
            if (known.security_id, known.session, known.estimate, known.counted) != (security_id, session, estimate,
                                                                                      counted):
                raise ValueError(f"result {key!r} is already pending with other facts")
            return next(h for h in self._book.halts if h.halt_id == halt_id)
        record = Pending(key, security_id, session, estimate, counted, why, at, at + alert_after)
        made: list[Halt] = []

        def apply(book: _Book) -> _Book:
            if any(p.key == key for p in book.pending):
                raise ValueError(f"result {key!r} is already pending")
            start = self._in_progress(at, book) or session  # the decision session whose entries are being sent
            made[:] = [Halt(halt_id, Trigger.UNKNOWN_RESULT, Policy.STOP_ENTRIES, start,
                            f"the costs of {security_id}'s execution ({key}) are not known yet: {why}; they count at "
                            f"their worst case ({'unbounded' if estimate is None else estimate} USD) until resolved",
                            at)]
            return replace(book, pending=book.pending + (record,), halts=book.halts + tuple(made))

        self._write(apply)
        return made[0]

    def result(self, key: str, now: dt.datetime) -> ResultState:
        """A registered result's state at ``now`` (Finch's S5 note): KNOWN once resolved, UNRESOLVED when still
        pending at or after its deadline, else PENDING. KeyError for a key never registered."""
        now = _utc(now, "now")
        self._refresh()
        pending = next((p for p in self._book.pending if p.key == key), None)
        if pending is None:
            raise KeyError(f"no result {key!r} was registered")
        if any(r.key == key for r in self._book.resolutions):
            return ResultState.KNOWN
        return ResultState.UNRESOLVED if pending.deadline <= now else ResultState.PENDING

    def resolve(self, key: str, *, real: Decimal, by: str, words: str, at: dt.datetime) -> Release:
        """The real result of a pending one, from one of ``RESOLVERS`` (``words``: the evidence). It replaces the
        estimate in every figure that counted it, never adds to it, and releases the UNKNOWN_RESULT halt from the next
        decision session on (tighten only). A result worse than its estimate is checked against the loss halts at
        once, on the newest close that counted it. Resolving again with the same result returns the first release (a
        replayed commission report counts once); with another result it raises (S13-P10's corrections supersede before
        they reach the book)."""
        if by not in RESOLVERS:
            raise ValueError(f"a pending result is resolved only by {' or '.join(RESOLVERS)} (Finch's S5 note), not "
                             f"{by!r}: never a guess or a manual release")
        at = _utc(at, "at")
        resolution = Resolution(key, real, by, words, at)
        halt_id = f"UNKNOWN_RESULT-{key}"
        self._refresh()
        known = next((r for r in self._book.resolutions if r.key == key), None)
        if known is not None:
            if known.real != real:
                raise ValueError(f"result {key!r} is already resolved at {known.real} USD, not {real}")
            return next(r for r in self._book.releases if r.halt_id == halt_id)
        made: list[Release] = []
        tripped: list[Halt] = []

        def apply(book: _Book) -> _Book:
            pending = next((p for p in book.pending if p.key == key), None)
            if pending is None:
                raise ValueError(f"no pending result {key!r}")
            if any(r.key == key for r in book.resolutions):
                raise ValueError(f"result {key!r} is already resolved")
            halt = next(h for h in book.halts if h.halt_id == halt_id)
            in_progress = self._in_progress(at, book) or halt.session
            made[:] = [Release(halt_id, max(in_progress, halt.session), by, words, at)]
            book = replace(book, resolutions=book.resolutions + (resolution,), releases=book.releases + tuple(made))
            counted = [m for m in book.marks if key in m.pending]
            tripped[:] = []
            if counted and (pending.estimate is None or real < pending.estimate):  # worse, or unbounded and now known
                for mark in counted:  # the loss's own session's daily halt, and the total halt from each close on
                    tripped.extend(self._check(replace(book, halts=book.halts + tuple(tripped)), mark, at,
                                               first_close_halts=False))
                # the decision session in progress at ``at``, whose entries are still to be sent (review P3-1). When
                # the loss's own session already had a daily halt, none is added here: the UNKNOWN_RESULT release
                # below binds the session in progress anyway, so its sends wait either way
                now = self._in_progress(at, book) or book.marks[-1].session
                late = [h for h in tripped if h.trigger is Trigger.DAILY_LOSS and h.session < now]
                late_id = f"DAILY_LOSS-{now.isoformat()}"
                if late and all(h.halt_id != late_id for h in book.halts + tuple(tripped)):
                    tripped.append(Halt(late_id, Trigger.DAILY_LOSS, Policy.STOP_ENTRIES, now,
                                        f"a loss of the {late[0].session.isoformat()} session became known only now "
                                        f"({key}: {real} USD, its estimate was {pending.estimate}): no new entry is "
                                        "sent for the next session's open (S12-P05)", at, through=now))
            return replace(book, halts=book.halts + tuple(tripped))

        self._write(apply)  # a refused resolution raises here, before anything is written
        return made[0]


def sale_id(halt: Halt, session: dt.date) -> str:
    """The decision id of a selling halt's proposal at ``session``'s close, ``kill/<halt_id>/<session>``: a FLATTEN
    sells at each close until flat; a REDUCE sells once (``Risk.kill_sales`` skips it once any sale of it was reviewed,
    ``is_sale_of``; reconciliation trips a new one if any excess is left). The session is in REDUCE's id too, so a close
    that dies after the writer appends the sale's decision and before risk records its review proposes it again at the
    next close under a new id, never the recorded one the ledger refuses (Juno's S13-P03 review, P1-1)."""
    return f"kill/{halt.halt_id}/{session.isoformat()}"


def is_sale_of(halt: Halt, decision_id: object) -> bool:
    """Whether ``decision_id`` is one of ``halt``'s sales (``sale_id``, at any close, for any security), never one of a
    halt whose id only extends this one's (``...-1`` and ``...-10``; Juno's S14-P09 round 2, R2-P3-3). The bare
    ``kill/<halt_id>`` REDUCE had before S13-P03 still counts."""
    own = f"kill/{halt.halt_id}"
    return isinstance(decision_id, str) and (decision_id == own or decision_id.startswith(own + "/"))


# --------------------------------------------------------------------------- the operator's alerts (D19; S18-P06)

# What the operator does about each trigger, in plain words (S18-P06: every message says what happened and what to do).
# It comes before the halt's own text in the alert, so the outbox's cut (``alerts.TEXT_CHARS``) only shortens the reason.
ADVICE: Mapping[Trigger, str] = MappingProxyType({
    Trigger.DAILY_LOSS: "No new buys until the next session; open positions keep their stops. Nothing to do.",
    Trigger.TOTAL_LOSS: "No new buys until you release it (docs/runbooks/KILL_COMMAND.md), after a look at the "
                        "losses. Open positions keep their stops.",
    Trigger.UNKNOWN_RESULT: "No new buys until IBKR's commission report or the next Flex statement gives the trade's "
                            "real cost; it ends by itself. Open positions keep their stops.",
    Trigger.RECONCILIATION_MISMATCH: "Velocity's records and IBKR differ: working buy orders are cancelled and no new "
                                     "ones go out. Compare TWS with the reconciliation report; buys resume after a "
                                     "clean reconciliation.",
    Trigger.UNEXPLAINED_QTY: "IBKR holds shares Velocity's own trades do not explain: no new buys, and Velocity never "
                             "sells those shares. Check the position in TWS (a corporate action, or a trade outside "
                             "Velocity?) and record your answer.",
    Trigger.CONNECTION_LOST: "Nothing is sent while IB Gateway is not linked; resting stops stay at IBKR. Check the "
                             "Gateway on the iMac (docs/runbooks/IBKR_WEEKLY_LOGIN.md); buys resume after the "
                             "reconnect's clean reconciliation.",
    Trigger.STALE_INPUT: "An input Velocity needs is missing or stale for the whole account: no new buys; open "
                         "positions keep their stops. Fix the cause the reason names (a late data refresh, the ledger, "
                         "a Keychain item); buys resume once its resolve is recorded.",
    Trigger.KNOWN_QTY_DIFF: "Velocity holds more shares than risk approved, from its own fills, and sells the extra at "
                            "the next open. Nothing to do.",
    Trigger.PRICE_BREACH: "A limit is full after a price move: no more buys of that stock. Nothing to do.",
    Trigger.OPERATOR_KILL: "Your kill command is in force. To end it: scripts/velocity_kill.py release "
                           "(docs/runbooks/KILL_COMMAND.md).",
})


def halt_alert(halt: Halt) -> tuple[str, str, bool]:
    """The operator's alert for ``halt``: its id (``halt:<halt_id>``), its text and whether it is urgent (the table's
    urgency, and every FLATTEN). The one source for ``velocity.risk.engine`` and the wall-clock monitor
    (``velocity.reporting.monitor``, S18-P06), so the outbox's id tells the operator once, whoever records it first.
    Pure: no clock, no file."""
    where = "the whole account" if halt.security_id is None else halt.security_id
    urgent = TABLE[halt.trigger].urgent or halt.policy is Policy.FLATTEN
    return (f"halt:{halt.halt_id}", f"{halt.trigger.value} halt, {halt.policy.value} on {where}. "
                                    f"{ADVICE[halt.trigger]} Why: {halt.text}", urgent)


def state_alert(state: HaltState) -> tuple[str, str, bool]:
    """The urgent alert for a halt state that cannot be read or kept (``HaltState.problem``): its id
    (``halt-state:<session>``, once per decision session), text and urgency. Shared as ``halt_alert`` is. Pure."""
    return (f"halt-state:{state.session.isoformat()}", f"the halt state cannot be read or kept ({state.problem}): no "
                                                       "new buys until it is repaired (docs/runbooks/KILL_COMMAND.md); "
                                                       "exits and stops still go.", True)


def overdue_alert(pending: Pending, now: dt.datetime) -> tuple[str, str, bool]:
    """The urgent alert for a result still pending past its deadline at ``now`` (Finch's S5 note, rule 5): its id
    (``overdue:<key>``), text and urgency. The one source for risk at its events and the wall-clock monitor between
    them (Juno's S12-P05 review P2-2), so the operator is told once. Pure."""
    age = int((_utc(now, "now") - pending.set_at).total_seconds() // 60)
    return (f"overdue:{pending.key}", f"the result of {pending.security_id} ({pending.key}) is still unknown {age} "
                                      f"minutes after it was registered (deadline {pending.deadline:%Y-%m-%d %H:%M} "
                                      "UTC): new entries stay blocked until the commission report or the next Flex "
                                      "statement resolves it. Check the execution in TWS; open positions keep their "
                                      "stops.", True)
