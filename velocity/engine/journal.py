"""The engine loop's journal lines, in the ledger's own form, and the decision writer (S11-P09, S13-P03; Juno's
S11-P01 review, F9; her S11-P09 review, J7 and round 2, K3; DATA_CONTRACTS §3).

``run()`` returns a journal: one ``decision`` line per proposal, one ``risk_review`` line per proposal with legs, and
one ``halt_cancel`` line per working order the kill switch cancels. Each is a ledger record, serialized by the
ledger's one serializer (``velocity.ledger.stored``: Decimals as text, dates and times as ISO text), so:
- ``json.dumps(journal)`` works, and nothing in a line is a float;
- a ``decision`` line is ``decision_record(...)`` (``velocity.decision.v1``) with ``kind``: exactly what the ledger
  stores for it, less the ledger's own fields (``LEDGER_OWN``);
- a ``risk_review`` line is ``velocity.risk.record.review_line``: the risk engine's ledger record less the two fields
  only risk sees (``RISK_ONLY``);
- a ``halt_cancel`` line is ``cancel_record(...)`` (``velocity.halt_cancel.v1``) with ``kind``: the order, the halts
  that cancelled it and their policies (Juno's S12-P05 review, P3-3; DE-3).
``from_ledger`` turns a ledger record into the journal line it answers, which is what PARITY test 2 (S17) compares.

**The decision writer** (``DecisionWriter``, S13-P03) is the one place that turns a proposal into its record: it builds
``decision_record`` once, appends exactly that record to the mode's ledger, and returns the journal line made from the
same record, so the ledger and the journal cannot drift apart (no other module builds a decision record:
``tests/velocity/seam_scan.py``, ``scan_decision_records``). In PAPER, LIVE_READ_ONLY and LIVE the engine loop gives it
the mode's ledger, and the append returns before the decision's review: a failed append raises, so that decision is
never reviewed and nothing of its close is sent (fail closed, ARCHITECTURE §5.1 rule 1). DEV and BACKTEST keep the
journal in memory and write no ledger.

A line the ledger would refuse (a float, a naive time, an account number in clear, which a decision line masks:
``decision_record``) stops the run before any order (``LedgerRefused``): a decision line before its review, a review
line after ``risk.review`` (and after the risk engine's own ledger append), but before ``submit``. The backtest refuses
what paper and live could not record.

**The position snapshot** (S11-P12, DE3-2 (b); DATA_CONTRACTS §3 ``velocity.decision.v1``, amended 2026-11-25): each
decision line carries ``position``, what the decision saw of its security's position at the close (``position_of``),
so a HOLD's, TRIM's or EXIT's outcome is measured on the shares and the resting stop it was about, known at
``created_at``, never rebuilt later. The snapshot never stops a run (Juno's DE3-2 (b) review, P2-3): it is a pure copy
of ``ctx`` that never raises, and what it cannot read becomes null and is named in ``unreadable``, so the outcome is a
named defect later (round 2, P3-R2-1). The ledger never refuses a decision over it.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import logging
import re
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Any, Iterator, Mapping, Protocol

from velocity.data.bars import as_utc
from velocity.engine.fills import Kind, Side
from velocity.ledger.log import canonical, stored
from velocity.orchestrator.types import DecisionContext, ExitPlan, Held, Proposal
from velocity.reporting.redact import mask_accounts
from velocity.risk.approval import MODES, SIM_MODES
from velocity.risk.halts import HaltCancel
from velocity.risk.record import RISK_ONLY

SCHEMA = "velocity.decision.v1"
KIND = "decision"
CANCEL_SCHEMA = "velocity.halt_cancel.v1"
CANCEL_KIND = "halt_cancel"
LEDGER_OWN = ("seq", "prev_hash", "hash", "written_at")  # the ledger adds these to every record it writes
SELL_LEGS = ("protective", "exit", "stop_fired")  # a working sell's role in the snapshot (ARCHITECTURE §5.2 rule P)
_PRICES = {Kind.STOP: ("level",), Kind.TRAILING_STOP: ("level", "trail"), Kind.LIMIT: ("limit",)}  # each kind's prices
_HEX64 = re.compile(r"[0-9a-f]{64}")
log = logging.getLogger(__name__)


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


@dataclass(frozen=True)
class RunStamp:
    """What every decision of one run names about the run (``velocity.decision.v1``), fixed when the run starts:
    its mode (the executor's), the rule set's name (``strategy_version``), the code (``engine_version``: the release
    or git commit the wiring names) and the settings (``config_hash``, as in ``config_loaded``). A run wired in code
    (tests, studies) may leave the last two None; ``run()`` refuses that outside DEV and BACKTEST."""

    mode: str
    strategy_version: str
    engine_version: str | None = None
    config_hash: str | None = None

    def __post_init__(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"unknown mode {self.mode!r}")
        if not _text(self.strategy_version):
            raise ValueError("a run names its rule set (strategy_version)")
        if self.engine_version is not None and not _text(self.engine_version):
            raise ValueError("engine_version is text: the release or git commit")
        if self.config_hash is not None and not (isinstance(self.config_hash, str)
                                                 and _HEX64.fullmatch(self.config_hash)):
            raise ValueError("config_hash is the settings' SHA-256 (64 lower-case hex digits, ADR-002 rule 5)")


def state_ref(value: object) -> str:
    """The SHA-256 of ``value``'s canonical JSON, after the ledger's value checks: what a decision's ``*_ref`` field
    names, so a replay that rebuilds the same state finds the same hash. For a decision's inputs that holds through
    ``decision_record``, which hashes them masked: ``state_ref`` on the clear inputs refuses account-shaped text
    (``LedgerRefused``) or, with none, gives the same hash (Juno's S11-P03 round 8, R8-4)."""
    return hashlib.sha256(canonical({"state": value}).encode("utf-8")).hexdigest()


def portfolio_state_ref(ctx: DecisionContext) -> str:
    """The portfolio as the decision saw it: the session, holdings, cash, working orders and held positions (with the
    plan each BUY carried) of ``ctx``, hashed (``state_ref``)."""
    return state_ref({
        "session": ctx.session, "holdings": dict(ctx.holdings), "cash": ctx.cash,
        "working": {sid: [dataclasses.asdict(o) for o in orders] for sid, orders in ctx.working.items()},
        "positions": {sid: dataclasses.asdict(held) for sid, held in ctx.positions.items()},
    })


def _masked(value: Any) -> Any:
    """``value`` with account-shaped text masked in every text it holds (``redact.mask_accounts``): mappings become
    dicts, lists and tuples stay lists and tuples, and keys, enums and every other value are kept as they are."""
    if isinstance(value, str) and not isinstance(value, Enum):
        return mask_accounts(value)
    if isinstance(value, Mapping):
        return {k: _masked(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_masked(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_masked(v) for v in value)
    return value


def _storable(value: object) -> bool:
    """Whether the ledger stores ``value`` as it is (``canonical``'s checks: no float, no NaN, no time-like or
    account-shaped text), so a snapshot never makes ``decision_line`` refuse its line."""
    try:
        canonical({"value": value})
    except ValueError:  # LedgerRefused
        return False
    return True


class _Reader:
    """One snapshot's copy of what it can read; each value it cannot read becomes None and its name is listed."""

    def __init__(self) -> None:
        self.unreadable: list[str] = []

    def keep(self, name: str, value: object, ok: bool) -> Any:
        if ok and _storable(value):
            return value
        self.unreadable.append(name)
        return None

    def plan(self, plan: object) -> dict[str, Any] | None:
        """``Held.plan`` copied; None only when the BUY carried none (``NO_EXIT_PLAN``). A plan it cannot copy is
        unreadable, never "no plan", so the outcome cannot price a HOLD with no time limit silently (P3-R2-1)."""
        if plan is None:
            return None
        if type(plan) is ExitPlan:
            copied = {"version": plan.version, "hold_sessions": plan.hold_sessions,
                      "exit_before_release": plan.exit_before_release}
            if type(plan.hold_sessions) is int and type(plan.exit_before_release) is bool and _storable(copied):
                return copied
        self.unreadable.append("plan")
        return None

    def sell(self, order: object, name: str) -> dict[str, Any]:
        """A working sell, always as a whole entry (never a null one): ``kind`` is the stop's rule (``TRAIL``: raised
        at each close to the highest close less ``trail``; ``STP``: fixed) or the order type; each price its kind uses
        is read, and the others are None. A role or kind it does not know, or a price the executor did not give
        (``WorkingOrder.level`` None), is unreadable."""
        leg, kind, quantity = (getattr(order, k, None) for k in ("leg", "kind", "quantity"))
        known = isinstance(kind, Kind)
        entry = {"leg": self.keep(f"{name}.leg", leg, leg in SELL_LEGS),
                 "kind": self.keep(f"{name}.kind", kind.value if known else None, known),
                 "quantity": self.keep(f"{name}.quantity", quantity, type(quantity) is int and quantity > 0)}
        for price in ("level", "limit", "trail"):
            value = getattr(order, price, None)
            uses = known and price in _PRICES.get(kind, ())
            entry[price] = self.keep(f"{name}.{price}", value, type(value) is Decimal and value.is_finite()
                                     and value > 0) if uses else None
        return entry


_ALL_UNREADABLE = ("quantity", "opened_by", "opened", "sessions", "plan", "sells")


def _snapshot(ctx: DecisionContext, security_id: str, quantity: object) -> dict[str, Any]:
    """The snapshot of a security held at the close (``position_of``), ``quantity`` as ``ctx.holdings`` gives it."""
    read = _Reader()
    snapshot: dict[str, Any] = {"quantity": read.keep("quantity", quantity, type(quantity) is int)}
    held = ctx.positions.get(security_id)
    if type(held) is Held:
        snapshot["opened_by"] = read.keep("opened_by", held.decision_id, type(held.decision_id) is str)
        snapshot["opened"] = read.keep("opened", held.opened, type(held.opened) is dt.date)
        snapshot["sessions"] = read.keep("sessions", held.sessions, type(held.sessions) is int and held.sessions > 0)
        snapshot["plan"] = read.plan(held.plan)
    else:  # the executor cannot place the position: its opening BUY, age and plan are not known, never "no plan"
        snapshot.update(opened_by=None, opened=None, sessions=None, plan=None)
        read.unreadable += ["opened_by", "opened", "sessions", "plan"]
    orders = [o for o in ctx.working.get(security_id, ()) if getattr(o, "side", None) != Side.BUY]
    snapshot["sells"] = [read.sell(o, f"sells[{i}]") for i, o in enumerate(orders)]
    snapshot["unreadable"] = read.unreadable
    return snapshot


def position_of(ctx: DecisionContext, security_id: str) -> dict[str, Any] | None:
    """The ``position`` snapshot of a decision on ``security_id`` at ``ctx``'s close (DATA_CONTRACTS §3
    ``velocity.decision.v1``; S11-P12, DE3-2 (b)): None when it is not held. Otherwise ``quantity`` (the shares held,
    ``ctx.holdings``); ``opened_by``, ``opened`` and ``sessions`` (``Held``: the opening BUY, the session of its first
    fill, the sessions held); ``plan`` (``Held.plan`` as the BUY carried it, None when it carried none); ``sells``,
    every working sell in the security (``leg``: protective, exit or stop_fired; ``kind``; ``quantity``; ``level``, a
    stop's trigger price resting at the close, before that close's ratchet; ``limit``; ``trail``); and
    ``unreadable``, the names of the fields it could not read, each None (P3-R2-1).

    It never raises, so it never stops a close's decision lines or the kill switch's sales after them (Juno's DE3-2
    (b) review, P2-3): it reads only the frozen fields of ``ctx.holdings``, ``ctx.positions`` and ``ctx.working``,
    never the executor or a view, and every value it writes is one the ledger stores. A held security with no
    ``Held`` entry has its opening BUY, age and plan unreadable; a working order of a role or kind it does not know, or
    a stop with no ``level``, has those fields unreadable. A snapshot it cannot build at all names ``position`` (once
    the security is known to be held, or when even its holding cannot be read)."""
    try:
        quantity = ctx.holdings.get(security_id)
        if quantity is None or (type(quantity) is int and quantity <= 0):
            return None  # not held at the close
        return _snapshot(ctx, security_id, quantity)
    except Exception as exc:  # P2-3: never stops a run; the outcome names the defect later
        log.warning("the position snapshot of %s could not be read (%s: %s): its held outcome is a defect",
                    security_id, type(exc).__name__, exc)
        return {**dict.fromkeys(_ALL_UNREADABLE), "unreadable": ["position"]}


def decision_record(p: Proposal, stamp: RunStamp, *, created_at: dt.datetime,
                    portfolio_state_ref: str | None, position: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The ``velocity.decision.v1`` record of one proposal (DATA_CONTRACTS §3): every field the ledger requires, and
    the proposal's own. How the contract's names map:
    - ``as_of`` is the session decided on; ``created_at`` the decision time (the close event's);
    - the contract's levels and proposed size are the ``legs`` (each with its quantity, its kind's price and its time in
      force: Velocity's own levels) and ``research`` (SI2601's levels, each with Velocity's agree or disagree, RI-3);
    - ``research_engine_key`` is the served run's engine key, when the research record names one (RI-6);
    - ``feature_snapshot_ref`` hashes ``inputs``, the values the rules read (OR-6), as the record keeps them (masked);
    - ``position`` is the snapshot ``position_of`` took at the decision's close (None when the security is not held;
      DE3-2 (b)): what a held decision's outcome is measured on;
    - ``regime``, ``risk_state_ref`` and the model fields are None: no market condition, halt state or model exists yet
      (S09, S12-P05, S10).

    Every text in the record has its account-shaped text masked, and nothing else changed (``_masked``; S11-P03, the
    masking task; Juno's S11-P03 round 4, R4-4, and round 5's note). Report and listing free text reaches it: run ids,
    the framework, the IBKR listing name, company keys, file names and the reason texts that name them. The ledger
    refuses an account number in clear, and a refused decision line would stop the run. ``feature_snapshot_ref``
    hashes the masked inputs, the record's own. An id masked here stays in clear in its risk review, whose line the
    ledger refuses, so a proposal with legs still fails closed before any order."""
    research = dict(p.research) if p.research is not None else None
    engine_key = research.get("engine_key") if research is not None else None
    return _masked({
        "schema": SCHEMA, "decision_id": p.decision_id, "as_of": p.session, "security_id": p.security_id,
        "con_id": p.con_id, "action": p.action.value,
        "reasons": [{"code": r.code, "text": r.text} for r in p.reasons],
        "legs": [{"leg": g.leg, "side": g.side.value, "kind": g.kind.value, "quantity": g.quantity, "limit": g.limit,
                  "stop": g.stop, "trail": g.trail, "tif": g.tif.value} for g in p.legs],
        "inputs": dict(p.inputs),  # the values the rules read (OR-6; Juno's S11-P03 review, P3-6)
        "research": research,  # the runs named (RI-3; S11-P03, O3) and SI2601's levels with agree or disagree
        "plan": None if p.plan is None else {"version": p.plan.version, "hold_sessions": p.plan.hold_sessions,
                                             "exit_before_release": p.plan.exit_before_release},  # OR-1 (S11-P04)
        "position": None if position is None else dict(position),  # DE3-2 (b): what a held outcome is measured on
        "feature_versions": dict(p.feature_versions),
        "mode": stamp.mode, "engine_version": stamp.engine_version, "config_hash": stamp.config_hash,
        "strategy_version": stamp.strategy_version,
        "research_engine_key": engine_key if isinstance(engine_key, str) else None,
        "feature_snapshot_ref": state_ref(_masked(dict(p.inputs))),
        "regime": None, "portfolio_state_ref": portfolio_state_ref, "risk_state_ref": None,
        "model_id": None, "model_version": None, "prediction": None, "calibration": None,
        "created_at": as_utc(created_at, "created_at"),
    })


def _line(kind: str, record: Mapping[str, Any]) -> dict[str, Any]:
    """A journal line: ``record`` as the ledger stores it (its value checks first), with ``kind``."""
    return {"kind": kind, **stored(record)}


def decision_line(p: Proposal, stamp: RunStamp, *, created_at: dt.datetime,
                  portfolio_state_ref: str | None, position: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The journal's ``decision`` line: ``decision_record`` as the ledger stores it, with ``kind``."""
    return _line(KIND, decision_record(p, stamp, created_at=created_at, portfolio_state_ref=portfolio_state_ref,
                                       position=position))


def cancel_record(cancel: HaltCancel, mode: str, *, created_at: dt.datetime) -> dict[str, Any]:
    """The ``velocity.halt_cancel.v1`` record of one working order the kill switch cancelled (S13-P03; Juno's S12-P05
    review, P3-3; DATA_CONTRACTS §3): ``order_id``; ``decision_id``, the decision whose approved leg the order is (null
    when the executor names none); ``security_id``; ``leg`` (``entry``, or under FLATTEN an ``exit``); ``session``, the
    decision session whose halt state cancelled it; ``halts``, each halt that did (``halt_id``, ``trigger``,
    ``policy``, ``security_id``: null for the whole account, ``since``, ``through``); ``mode``; and ``created_at``, the
    engine event at which it was cancelled. Its text has account-shaped text masked, as a decision record's has."""
    if type(cancel) is not HaltCancel:
        raise TypeError(f"a halt's cancel is a HaltCancel (Risk.cancels), not a {type(cancel).__name__}")
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    return _masked({"schema": CANCEL_SCHEMA, **cancel.as_record(), "mode": mode,
                    "created_at": as_utc(created_at, "created_at")})


class DecisionLedger(Protocol):
    """What the decision writer needs of the mode's ledger (``velocity.ledger.AppendLog``): its mode, and an append
    that returns only once the record is durable and raises when it is not; and what the engine loop reads of it, its
    records, to resume a close an earlier process recorded (S13-P14)."""

    @property
    def mode(self) -> str | None: ...

    def append(self, kind: str, record: Mapping[str, Any], *, now: dt.datetime | None = None) -> Any: ...

    def records(self, kind: str | None = None) -> Iterator[dict[str, Any]]: ...


class DuplicateDecision(ValueError):
    """A second decision with an id already decided in the run, compared as the record keeps it (masked)."""


class DecisionWriter:
    """The decision writer of one run (S13-P03; DATA_CONTRACTS §3; Juno's S11-P09 review J7, round 2 K3): every
    decision line and every ``halt_cancel`` line of the journal, and in PAPER, LIVE_READ_ONLY and LIVE the same
    records in the mode's ledger.

    - ``decision`` builds ``decision_record`` once, refuses an id already decided in the run (as the record keeps it,
      account-shaped text masked: Juno's S11-P03 round 8, R8-1), appends **exactly that record** to the ledger, never
      a shape of its own, and returns the journal line made from it (its stored form with ``kind``). The engine loop
      reviews the decision only after this returns, so a decision is in the ledger before its review. An append that
      fails raises (``LedgerRefused``, ``LedgerCorrupt``, an ``OSError``): that decision is never reviewed and nothing
      of its close is sent (fail closed, ARCHITECTURE §5.1 rule 1). After a failed write or sync the ledger refuses
      every later append until it is reopened and verified; a record it refused leaves it usable, and the run stops
      either way.
    - ``cancel`` does the same for a working order the kill switch cancelled (``cancel_record``). The cancel itself is
      never held up by its record: a halt's cancel only lowers risk, so the loop makes every cancel first and writes
      the lines after them.
    - DEV and BACKTEST keep the journal in memory: no ledger, and one given is refused (a replay never writes a
      ledger by mistake). PAPER, LIVE_READ_ONLY and LIVE refuse to start without the mode's ledger: one opened for the
      run's mode (``AppendLog.open(path, mode=...)``), never another mode's."""

    def __init__(self, stamp: RunStamp, ledger: DecisionLedger | None = None) -> None:
        if type(stamp) is not RunStamp:
            raise TypeError("a decision writer writes one run's decisions: give it the run's RunStamp")
        if stamp.mode in SIM_MODES:
            if ledger is not None:
                raise ValueError(f"a {stamp.mode} run keeps its journal in memory and writes no ledger (S13-P03)")
        elif ledger is None:
            raise ValueError(f"a {stamp.mode} run writes each decision to its mode's ledger before risk reviews it "
                             "(S13-P03): give it the ledger")
        elif (found := getattr(ledger, "mode", None)) != stamp.mode:
            raise ValueError(f"a {stamp.mode} run writes to the {stamp.mode} ledger, opened for that mode "
                             f"(AppendLog.open(path, mode={stamp.mode!r})), not one of mode {found!r}: one file per "
                             "mode")
        self.stamp, self.ledger = stamp, ledger
        self._seen: set[str] = set()

    def decision(self, p: Proposal, *, created_at: dt.datetime, portfolio_state_ref: str | None,
                 position: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Record one proposal's decision (see the class) and return its journal line."""
        record = decision_record(p, self.stamp, created_at=created_at, portfolio_state_ref=portfolio_state_ref,
                                 position=position)
        line = _line(KIND, record)  # the ledger's value checks first: a refused line stops the run here
        recorded = str(line["decision_id"])  # the message names the masked id only
        if recorded in self._seen:
            raise DuplicateDecision(f"decision_id {recorded} was already decided in this run (ids compared as "
                                    "recorded, account-shaped text masked)")
        self._seen.add(recorded)
        if self.ledger is not None:
            self.ledger.append(KIND, record)
        return line

    def cancel(self, cancel: HaltCancel, *, created_at: dt.datetime) -> dict[str, Any]:
        """Record one working order the kill switch cancelled (see the class) and return its journal line."""
        record = cancel_record(cancel, self.stamp.mode, created_at=created_at)
        line = _line(CANCEL_KIND, record)
        if self.ledger is not None:
            self.ledger.append(CANCEL_KIND, record)
        return line


def from_ledger(record: Mapping[str, Any]) -> dict[str, Any]:
    """The journal line a ledger record answers: the record less the ledger's own fields, and for a ``risk_review``
    less the fields only risk sees. A decision's and a halt cancel's record equal their journal lines; a review's
    equals it here."""
    drop = LEDGER_OWN + (RISK_ONLY if record.get("kind") == "risk_review" else ())  # a read: velocity.risk writes
    return {k: v for k, v in record.items() if k not in drop}
