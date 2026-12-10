"""An append-only, hash-chained, fsynced JSON Lines log: the decision ledger (S11-P02, S11-P07; ADR-001,
ARCHITECTURE §§4-5, DATA_CONTRACTS §§3-4).

**Each line** carries:
- ``seq`` (1, 2, 3 …);
- ``prev_hash`` (the previous line's ``hash``, or 64 zeros for the first);
- ``hash`` (the SHA-256 of the line's canonical JSON without ``hash``).

**What it detects:** an edited, deleted-from-the-middle, inserted or reordered line and a torn last line (the chain);
and, through the head anchor ``<name>.head`` written atomically after each append (review F4), a cut-off, emptied or
deleted log, or a log restored without its ``.head``. **What it cannot detect:** a folder restored or lost as a
whole, log and ``.head`` together (an older backup, or a wrong ``ledger_path``): the anchor lives beside the log, so
it goes back with it. The guard there is start-up reconciliation with IBKR (S14); the intent allocator's own
high-water mark (ARCHITECTURE §5.1 rule 4) is S13's and not built, and it guards this case only if it is kept apart
from the ledger folder, since a restore of both rolls both back (Juno's S11-P07 review, must-fix 3; round 2, R2-3).
The hash is unkeyed SHA-256, so it catches accidents and partial edits, not a deliberate rewrite of every line
together with the anchor.

**Rules:**
- **One writer per file:** ``open`` resolves the path (a symlink is the same file) and takes an exclusive ``flock``
  on a sibling ``<name>.lock``, held until ``close``; a second opener (another process, or a second ``open`` in this
  one) gets ``LedgerRefused``. Each append first checks that the locked file is still the one at the lock's path,
  so a ``.lock`` deleted under a writer breaks that writer instead of letting two append (should-fix 10).
- **Durable before acting:** ``append`` opens with ``O_APPEND``, writes one whole line and syncs it before it
  returns (``fsync``; on macOS ``F_FULLFSYNC``, should-fix 7); when it creates the file (or ``open`` creates its
  folder), the parent folder is synced too. A caller acts (sends an order, returns an approval) only after
  ``append`` has returned. After any failed write or sync the object is broken and refuses every later append:
  reopen to verify the file.
- **Fail closed at startup:** ``open`` checks the whole chain and the anchor. A torn last line (a crash mid-write), a
  bad hash, a gap in ``seq``, a broken ``prev_hash``, a log behind its anchor, or a non-empty log without one raises
  ``LedgerCorrupt``, and the caller halts new orders. The log is never truncated or repaired silently; repair is an
  operator step (``docs/runbooks/LEDGER_REPAIR.md``). Adopting a log that never had an anchor takes an ``Adoption``
  (the reason and the operator's words), which the ledger records as its next line.
- **One file per mode:** the first record that names a ``mode`` binds the file; another mode's record is refused.
- **Every intent is bound to its exact approval** (should-fix 5): recorded by risk for the same decision, security
  and mode, never the stub's outside DEV and BACKTEST; its leg one of the approval's, on the same side, of the same
  order type (``type`` is the leg's ``kind``), with the purpose of the leg's role, the leg's time in force when the
  intent names one, and within the approved quantity (Juno's S11-P07 review round 2, R2-2).
- **Legs are counted per decision** (rounds 2 and 3, R2-1, R3-2): a decision may hold several approvals (a send-time
  CONFIRM, or two risk objects on one ledger), and they may list its legs in any order, or only some of them. So
  each approval's leg backs one intent, and a decision's entry intents, and its exit intents, total no more shares
  than the most that any one of its approvals that could back the intent approved for that role. An approved leg is
  its role's side (an entry a BUY, an exit and a stop a SELL) and a stop a STP or TRAIL. A position has one
  protective stop, its BUY decision's: the first stop takes any approval's protective leg; after it, a stop intent
  names the working stop it amends (``amends``) or, as a new order, the stop it replaces (``replaces``: one in a
  final state, or in doubt on a fresh read, below; replaced once), under an approval recorded after that stop's and
  after the latest event or amend that changed or ended it (round 4, R4-4: risk's check then saw a corporate
  action's adjusted price and share count). Both name a stop order, never an amend (round 4, R4-2). A stop's shares
  are risk's to size (``velocity.risk.sellers.stop_quantity`` for ``risk.confirm``: an amend, a re-place or a first
  stop sent on its own is sized to the shares held, 0 when flat; the bracket's STP child to its entry's quantity;
  R4-3, R6-1).
- **A re-place beside a stop in doubt** (S13-P07, the gating item; Juno's S11-P07 review round 4, R4-1; ADR-018
  rules 1 and 4): while the old stop is ``UNKNOWN``, ``CANCEL_PENDING`` or ``ERROR`` a re-place is taken only on a
  fresh ``open_orders_read`` (``velocity.ledger.reads``) named in ``read_id`` that lifts the one-seller guard: the
  intent's mode, security and ``con_id``, no Velocity sell intent or event there after it, no other intent naming
  it, recorded before the re-place's approval, link ``CONNECTED`` and the settle period passed, no sell order
  Velocity can match open or pending, and the re-place within Invariant S (a) from that read.
- **A veto is final for its decision's entries and exits, never for its protection** (round 3, R3-1; ADR-018 rule
  4): a VETOED review, at either stage, revokes the approval it names and every approval of its decision recorded
  before it. A later approving review of that decision is refused unless every leg it approves is protective; such an
  approval backs the position's stop (the first one, once the decision has its entry intent; an amend; a re-place),
  and nothing else.
- **Not checked here yet** (S13's executor): that the approval is valid for today's session, the intent's prices
  against the approved ones, the time in force of an intent that names none, and that the intent uses the
  decision's newest approval (a send-time CONFIRM that shrank or re-priced the REVIEW); that every SELL outside DEV
  and BACKTEST names its read (Park 9: an intent that names one is checked, above, but none is required yet).
- **Never twice:** a ``decision_id`` already recorded, an ``order_intent`` with an ``intent_id`` already used, an
  ``exec_id`` seen before, a ``fill`` that ``supersedes`` anything but the newest recorded row of its execution (or
  whose id is not its ``exec_id_base`` and a suffix), a second ``commission`` of one ``exec_id`` or one for a fill
  that has its commission (S13-P10), a leg used twice by one approval, more shares of a role than a decision's approvals
  allow, a second first stop, a stop replaced twice, a ``read_id`` recorded twice or named by two intents, or a second
  ``outcome`` (measured or censored) of a decision at
  one horizon that does not name the current one in ``supersedes`` raises ``LedgerRefused`` before anything is written.
  One-time ids are non-empty ``str``s and a leg is a ``str`` or an ``int`` (exact types: no Enum, Decimal or
  subclass), and every comparison runs on the plain values stored (review F8; S11-P07 must-fix 1).
- **Complete records:** each kind's required fields are checked (DATA_CONTRACTS §3); a ``decision`` must carry
  the master prompt §46 fields, with model fields written explicitly as none until S10, and its legs, plan and action are read as its
  readers read them (``_check_decision_orders``: ``Proposal.from_record``, the outcome reader's own reader; S14-P02,
  Juno's review P3-1): each leg as ``Leg`` builds one, the plan exactly as ``journal.decision_record`` writes it, and
  how both fit the action (no leg on a HOLD, one entry on a BUY, exit legs only on a TRIM or EXIT, a plan on a BUY
  only; the ``schema`` and a BUY's ``plan`` key are not checked here: DATA_CONTRACTS §3). A restart rebuilds a held position's exit plan from its BUY's record here (``velocity.engine.plans``,
  S14-P02). Reopening a ledger does not run these checks again. An ``outcome`` must hold
  together with itself, the exchange calendar and its recorded decision (``velocity.ledger.outcome``, DE-3): measured
  or censored after its horizon's close, a measured one's returns priced again from its own fills and costs, which
  outside DEV and BACKTEST are no cheaper than the run's schedule (its ``config_loaded`` records). Floats, bool
  quantities, non-finite Decimals, naive or non-UTC times, time text without a UTC offset (any shape
  ``fromisoformat`` reads, and IBKR's local forms) and unknown types are refused, and the contracts' time fields
  (``TIME_FIELDS``) must be UTC ``datetime``s (ADR-007, ADR-008; S11-P07 should-fix 9). A ``halt_event`` (one halt or
  release of the halt file, S14-P09) must hold together with itself (``_check_halt_event``; DATA_CONTRACTS §3).
- **No account number in clear** in any key or value, by the one rule ``velocity.reporting.redact`` masks them
  with; a value under an ``account…`` or ``acct…`` key must be masked (review F9; S11-P07 must-fix 4).
- **Readers get copies:** ``append`` and ``records`` return deep copies, so a reader cannot change ledger state.
"""

from __future__ import annotations

import copy
import datetime as dt
import fcntl
import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Iterator, Mapping

from velocity.ledger.outcome import FIELDS as OUTCOME_FIELDS
from velocity.ledger.outcome import OutcomeInvalid, check_outcome, run_schedule
from velocity.ledger.reads import IN_DOUBT, READ_FIELDS, READ_KIND, ReadInvalid, check_read, lift_refusal, parse_time
from velocity.orchestrator.types import Proposal  # a decision, read as its readers read it (S14-P02)
from velocity.reporting.redact import ACCOUNT_PATTERN as ACCOUNT_IN_CLEAR  # the pattern, for readers and tests
from velocity.reporting.redact import account_numbers
from velocity_resources.persistence.durable_json import full_fsync  # F_FULLFSYNC on macOS (should-fix 7)

_LOG = logging.getLogger(__name__)
GENESIS = "0" * 64
REQUIRED: dict[str, tuple[str, ...]] = {
    "decision": ("decision_id", "as_of", "security_id", "action", "reasons", "inputs", "mode", "engine_version",
                 "config_hash", "research_engine_key", "feature_versions", "feature_snapshot_ref", "strategy_version",
                 "regime", "portfolio_state_ref", "risk_state_ref", "model_id", "model_version", "prediction",
                 "calibration"),
    "risk_review": ("decision_id", "stage", "verdict", "mode", "risk_hash"),
    "order_intent": ("intent_id", "approval_id", "decision_id", "leg", "purpose", "security_id", "side", "type",
                     "quantity", "mode"),
    "order_event": ("intent_id", "state", "known_at"),
    "fill": ("intent_id", "exec_id", "quantity", "price", "commission", "executed_at", "known_at"),
    # velocity.commission.v1 (S13-P10; DATA_CONTRACTS §4): a commission that came after its fill was recorded without
    # one (never booked as zero), once per exec_id
    "commission": ("intent_id", "exec_id", "commission", "commission_currency", "source", "known_at"),
    "config_loaded": ("mode", "config_hash", "git_commit"),
    "config_changed": ("config_hash", "previous_config_hash", "changed_keys"),
    "outcome": OUTCOME_FIELDS,  # velocity.outcome.v1 (S11-P07, DE-3)
    "ledger_adopted": ("reason", "operator_words", "adopted_seq", "adopted_hash"),
    # velocity.halt_cancel.v1 (S13-P03; Juno's S12-P05 review P3-3): a working order the kill switch cancelled, and why
    "halt_cancel": ("schema", "order_id", "decision_id", "security_id", "leg", "session", "halts", "mode",
                    "created_at"),
    # velocity.halt_event.v2 (S14-P09; Juno's S12-P05 review P3-4, round 4 P2-1): one halt or one release, who made it
    # and when
    "halt_event": ("schema", "event", "halt_id", "mode", "by", "words", "known_at", "recorded_by"),
    # velocity.open_orders_read.v1 (S13-P07; DATA_CONTRACTS §4): the read before a Velocity sell, and the read that
    # lifts ADR-018 rule 4's one-seller guard beside a stop in doubt (velocity.ledger.reads)
    READ_KIND: READ_FIELDS,
}
HALT_EVENT_SCHEMA = "velocity.halt_event.v2"  # appended; a v1 record (its RELEASE names only an id) is still read
HALT_EVENT_FIELDS = {"HALT": ("trigger", "policy", "security_id", "since", "through", "quantity", "text"),
                     # a RELEASE names the facts of the halt it ends, so it ends exactly one (Juno's S14-P09 review
                     # round 4, P2-1); a v1 one, appended before that, names only its id and is still read
                     "RELEASE": ("after", "trigger", "policy", "security_id", "since")}
# velocity.risk.halts.Trigger and Policy (a test keeps them equal; the ledger does not import the risk engine). Both
# are append-only: a value removed or renamed makes every older ledger's halt history unreadable (DATA_CONTRACTS §3)
HALT_TRIGGERS = ("DAILY_LOSS", "TOTAL_LOSS", "UNKNOWN_RESULT", "RECONCILIATION_MISMATCH", "UNEXPLAINED_QTY",
                 "CONNECTION_LOST", "STALE_INPUT", "KNOWN_QTY_DIFF", "PRICE_BREACH", "OPERATOR_KILL")
HALT_POLICIES = ("STOP_ENTRIES", "CANCEL_PENDING_ENTRIES", "REDUCE", "FLATTEN")
# who may release a halt of each trigger (velocity.risk.halts.releasers; a test keeps them equal): () nobody, None any
# maker with recorded evidence, so a RELEASE the halt table forbids is refused (Juno's S14-P09 round 5, R5-P3-2)
HALT_RELEASERS: Mapping[str, frozenset[str] | None] = MappingProxyType({
    "DAILY_LOSS": frozenset(),  # it ends after its own session
    "TOTAL_LOSS": frozenset({"operator"}),
    "UNKNOWN_RESULT": frozenset({"commissionReport", "flex"}),  # its resolvers, with its resolution
    "RECONCILIATION_MISMATCH": None,
    "UNEXPLAINED_QTY": None,
    "CONNECTION_LOST": frozenset({"reconciliation"}),
    "STALE_INPUT": None,
    "KNOWN_QTY_DIFF": None,
    "PRICE_BREACH": None,
    "OPERATOR_KILL": frozenset({"operator"}),
})
ACTIONS = frozenset({"NO_TRADE", "WATCH", "BUY", "HOLD", "TRIM", "EXIT"})
ORDER_ACTIONS = frozenset({"BUY", "TRIM", "EXIT"})  # the actions whose proposals carry order legs
VERDICTS = frozenset({"APPROVED", "SHRUNK", "VETOED"})
APPROVING = ("APPROVED", "SHRUNK")
APPROVAL_REQUIRED = ("approval_id", "security_id", "valid_for_session", "legs")  # on APPROVED and SHRUNK
STAGES = frozenset({"REVIEW", "CONFIRM"})
SIDES = ("BUY", "SELL")  # long or flat (SC-1)
PURPOSE_OF = {"entry": "ENTRY", "protective": "PROTECTIVE", "exit": "EXIT"}  # a leg's role -> its intent's purpose
SIDE_OF = {"entry": "BUY", "protective": "SELL", "exit": "SELL"}  # long or flat (SC-1; velocity.orchestrator.Leg)
ORDER_TYPES = ("MOO", "LMT", "STP", "TRAIL")  # velocity.engine.fills.Kind (a test keeps them equal)
STOP_TYPES = ("STP", "TRAIL")  # a protective leg's order types (velocity.orchestrator.Leg)
# FILLED stays re-placeable on purpose: a stop smaller than the position (Invariant S) can fill with shares left to
# protect, so dropping it would block protection; risk sizes the re-place to the shares held (round 4, R4-3).
TERMINAL = ("FILLED", "CANCELLED", "REJECTED", "EXPIRED", "ABANDONED")  # ARCHITECTURE §5.1's terminal order states
# the states that say IBKR acknowledged an order (a cancel is sent only from ACKNOWLEDGED or PARTIALLY_FILLED): such
# a Velocity sell, not terminal, is pending in a read that neither shows it open nor completed nor ended (Park 10)
ACKNOWLEDGED_STATES = ("SUBMITTED", "ACKNOWLEDGED", "PARTIALLY_FILLED", "CANCEL_PENDING")
MODES = ("DEV", "BACKTEST", "PAPER", "LIVE_READ_ONLY", "LIVE")  # velocity.risk.approval.MODES (a test keeps them equal)
SIM_MODES = ("DEV", "BACKTEST")

NAIVE_ISO_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$")  # a backstop; _time_text reads more
IBKR_TIME = re.compile(r"\d{8}[ \-]+\d{2}:\d{2}(:\d{2})?(\s+[A-Za-z][\w/+\-]*)?")  # "20261015  14:30:00 US/Eastern"
TIME_FIELDS = ("known_at", "executed_at", "broker_time", "measured_at", "created_at")  # DATA_CONTRACTS §§3-4
HEX64 = re.compile(r"[0-9a-f]{64}")
MASKED_ACCOUNT = re.compile(r"[A-Za-z0-9]{0,2}\*+[A-Za-z0-9]{0,3}")  # "DU*****67" (redact.mask_account), "U****567"


class LedgerCorrupt(RuntimeError):
    """The log on disk fails its checks: halt new orders; the operator decides how to repair it."""


class LedgerRefused(ValueError):
    """A record that must never be written (incomplete, or a second use of a one-time id). Nothing was written."""


@dataclass(frozen=True)
class Adoption:
    """An operator's adoption of a log that never had a head anchor (docs/runbooks/LEDGER_REPAIR.md step 4). Both
    texts go into the ``ledger_adopted`` record, so the chain itself shows who adopted it and why (must-fix 2)."""

    reason: str
    operator_words: str

    def __post_init__(self) -> None:
        if not all(isinstance(t, str) and t.strip() for t in (self.reason, self.operator_words)):
            raise LedgerRefused("an adoption names its reason and the operator's own words")


def _account_key(key: str) -> bool:
    return key.lower().lstrip("_").startswith(("account", "acct"))


def _text(value: str, what: str = "text") -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate, e.g. from badly decoded PDF text (review note 12)
        raise LedgerRefused(f"{what} that is not valid Unicode (a lone surrogate): decode it first") from None
    if account_numbers(value):
        raise LedgerRefused("an account number in clear: mask it first (velocity.reporting.redact; review F9)")


def _time_text(text: str) -> str | None:
    """Why ``text`` is refused as a time, or None. Any text Python's ``fromisoformat`` reads as a time without an
    offset, or with one other than UTC, and IBKR's local-time forms (Juno's S11-P07 review, should-fix 9). A date
    alone ("2026-10-15") is a session, not a time, and is kept."""
    s = text.strip()
    if not (8 <= len(s) <= 40 and s[:4].isdigit()):
        return None
    if IBKR_TIME.fullmatch(s) or NAIVE_ISO_TIME.match(s):
        return "a time without an offset"
    try:
        dt.date.fromisoformat(s)
        return None
    except ValueError:
        pass
    try:
        offset = dt.datetime.fromisoformat(s).utcoffset()
    except ValueError:
        return None
    if offset is None:
        return "a time without an offset"
    return None if offset == dt.timedelta(0) else "a time with a non-UTC offset"


def _masked(key: str, value: Any) -> None:
    """A value under an account key is masked text, None or a bool; never a number or clear text (F9; must-fix 4)."""
    if isinstance(value, Mapping):
        return  # its own keys are checked as they come
    for v in value if isinstance(value, (list, tuple)) else (value,):
        if not (v is None or isinstance(v, (bool, Mapping)) or (isinstance(v, str) and MASKED_ACCOUNT.fullmatch(v))):
            raise LedgerRefused(f"{key}: account numbers are masked before they reach the ledger "
                                "(velocity.reporting.redact.mask_account; review F9)")


def _safe(value: Any) -> None:
    """Refuse, before anything is written, what must never reach the ledger (ADR-007, ADR-008; reviews F8, F9)."""
    if isinstance(value, Mapping):
        for k, v in value.items():
            key = str(k)
            _text(key, "a key")
            if _account_key(key):
                _masked(key, v)
            _safe(v)
        return
    if isinstance(value, (list, tuple)):
        for v in value:
            _safe(v)
        return
    if isinstance(value, Enum):
        _safe(value.value)
        return
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise LedgerRefused("no NaN or Infinity in the ledger (ADR-007)")
        return
    if isinstance(value, dt.datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise LedgerRefused("times in the ledger must be timezone-aware (ADR-008)")
        if value.utcoffset() != dt.timedelta(0):
            raise LedgerRefused("times in the ledger must be UTC (ADR-008)")
        return
    if isinstance(value, float):
        raise LedgerRefused("no floats in the ledger: money and quantities are Decimal or int (ADR-007)")
    if isinstance(value, str):
        _text(value)
        why = _time_text(value)
        if why:
            raise LedgerRefused(f"{why} ({value!r}): pass a UTC datetime (ADR-008; review F8, should-fix 9)")
        return
    if value is None or isinstance(value, (int, dt.date)):
        return
    raise LedgerRefused(f"the ledger cannot store a {type(value).__name__}")


def _plain(value: Any) -> Any:
    """The stored form of a value already checked by ``_safe`` (or read back from the file): no checks here, so a
    rule made stricter later never stops an older, valid ledger from opening."""
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, Enum):
        return _plain(value.value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    return value


def _dumps(plain: Any) -> str:
    return json.dumps(plain, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def canonical(record: Mapping[str, Any]) -> str:
    """A record's canonical JSON, after the ledger's value checks (``LedgerRefused`` if it could not be stored)."""
    _safe(record)
    return _dumps(_plain(record))


def stored(record: Mapping[str, Any]) -> dict[str, Any]:
    """The one serializer for the ledger and the engine loop's journal (Juno's S11-P01 review, F9): ``record`` as the
    ledger stores it and a reopen reads it back, after the ledger's value checks (``LedgerRefused`` if it could not be
    stored). Decimals become their text (``Decimal("101.50")`` -> ``"101.50"``, never a float), dates and times ISO
    text, enums their values, tuples lists; only built-in JSON values remain, so ``json.dumps`` of the result works."""
    if not isinstance(record, Mapping):
        raise LedgerRefused("a ledger record is a mapping of fields")
    out: dict[str, Any] = json.loads(canonical(record))
    return out


def _digest(record: Mapping[str, Any]) -> str:
    return hashlib.sha256(_dumps(_plain({k: v for k, v in record.items() if k != "hash"})).encode()).hexdigest()


def _fsync_dir(path: Path) -> None:
    """Make a new directory entry durable: POSIX fsync(2) syncs a file's data, not the folder that names it."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        full_fsync(fd)
    finally:
        os.close(fd)


def anchor_path(path: Path) -> Path:
    return path.with_name(path.name + ".head")


def _write_anchor(path: Path, seq: int, head: str) -> None:
    """Record the newest seq and hash beside the log, atomically (temp file, fsync, rename, folder fsync)."""
    anchor, tmp = anchor_path(path), path.with_name(path.name + ".head.tmp")
    data = json.dumps({"seq": seq, "hash": head}).encode()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        if os.write(fd, data) != len(data):  # review note 11: never rename a short anchor into place
            raise LedgerCorrupt(f"{anchor.name}: short write; new orders halt; reopen to verify")
        full_fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, anchor)
    _fsync_dir(path.parent)


_BEHIND = ("it was cut off, emptied or deleted, or restored without its .head; new orders halt "
           "(docs/runbooks/LEDGER_REPAIR.md step 3)")


def _check_anchor(path: Path, records: list[dict[str, Any]], adopt: Any) -> Adoption | None:
    """A log shorter than its anchor was cut off, emptied or deleted: refuse it (review F4). Returns the operator's
    ``Adoption`` when it is to anchor a log that has none."""
    anchor = anchor_path(path)
    if not anchor.exists():
        if not records:
            if adopt:
                raise LedgerRefused(f"{path.name}: nothing to adopt (the log is missing or empty)")
            # A new ledger is anchored before its first line (should-fix 6): a crash during the first append then
            # catches up like any other, and "no anchor beside a non-empty log" always means something was lost.
            _write_anchor(path, 0, GENESIS)
            return None
        if not adopt:
            raise LedgerCorrupt(f"{path.name}: no head anchor beside a non-empty log; new orders halt. If it had one, "
                                f"treat it as lost lines ({_BEHIND}); only a log that never had one is adopted "
                                "(step 4)")
        if type(adopt) is not Adoption:
            raise LedgerRefused("adopting needs Adoption(reason=..., operator_words=...): the ledger records who "
                                "adopted it and why (docs/runbooks/LEDGER_REPAIR.md step 4)")
        return adopt
    try:
        head = json.loads(anchor.read_text(encoding="utf-8"))
        seq, digest = head["seq"], head["hash"]
        if type(seq) is not int or seq < 0 or type(digest) is not str or not HEX64.fullmatch(digest) or (
                (seq == 0) != (digest == GENESIS)):
            raise ValueError("not an anchor")  # e.g. seq -1 once raised IndexError (review note 11)
    except (OSError, ValueError, KeyError, TypeError):
        raise LedgerCorrupt(f"{anchor.name} is unreadable; new orders halt; treat it as lost lines "
                            "(docs/runbooks/LEDGER_REPAIR.md step 3)") from None
    if len(records) < seq or (seq and records[seq - 1]["hash"] != digest):
        raise LedgerCorrupt(f"{path.name} is behind its anchor (seq {len(records)} < {seq}, or a different history): "
                            + _BEHIND)
    if adopt:
        raise LedgerRefused(f"{path.name} has its head anchor: there is nothing to adopt")
    if len(records) > seq + 1:  # a crash explains one line, not more (review note 11): opened, but said so
        _LOG.warning("%s is %d lines ahead of its anchor (seq %d): a crash explains one; an older .head may have been "
                     "restored beside a newer log (docs/runbooks/LEDGER_REPAIR.md)", path.name, len(records) - seq, seq)
    if len(records) > seq:  # a crash between the line's fsync and the anchor's: the line is durable, catch up
        _write_anchor(path, records[-1]["seq"], records[-1]["hash"])
    return None


def _holds(lock: Any) -> bool:
    """Whether the locked file is still the one at the lock's path: a deleted or replaced ``.lock`` would let a
    second writer take a new one beside this one (Juno's S11-P07 review, should-fix 10)."""
    try:
        at_path = os.stat(lock.name)
    except OSError:
        return False
    held = os.fstat(lock.fileno())
    return (at_path.st_dev, at_path.st_ino) == (held.st_dev, held.st_ino)


def _suffix_of(exec_id: Any, base: str) -> int:
    """The correction suffix of ``exec_id`` under ``base`` (``<base>.<digits>``), or -1 when it is not one of its rows
    (``velocity.broker.types.exec_id_parts``; S13-P10)."""
    if type(exec_id) is not str or not exec_id.startswith(base + "."):
        return -1
    tail = exec_id[len(base) + 1:]
    return int(tail) if tail.isascii() and tail.isdigit() else -1


def _one_time_id(kind: str, field: str, value: Any) -> None:
    if type(value) is not str or not value:
        raise LedgerRefused(f"{kind} {field} must be a non-empty string")


def _leg(value: Any) -> None:
    if type(value) not in (str, int) or value == "":
        raise LedgerRefused("an order_intent leg is a non-empty str or an int, compared as stored (must-fix 1)")


def _stub(review: Mapping[str, Any]) -> bool:
    """Any of the approve-all stub's marks (velocity.risk.stub; ``verify`` checks the same three, S11-P11 J5)."""
    reasons = review.get("reasons")
    return (str(review.get("approval_id", "")).startswith("STUB-") or review.get("risk_hash") == "stub"
            or review.get("risk_engine") == "ApproveAllRisk"
            or (isinstance(reasons, list) and any(isinstance(r, Mapping) and r.get("code") == "STUB" for r in reasons)))


def _legs_of(review: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    legs = review.get("legs")  # positions kept: an intent's int leg is an index into this list
    return [g if isinstance(g, Mapping) else {} for g in legs] if isinstance(legs, list) else []


def _leg_index(review: Mapping[str, Any], leg: Any) -> int | None:
    """The intent's leg as its index in the approval's ``legs``: an int is the index itself (the executor's key), a
    role name ("entry", "protective", "exit") must name exactly one leg. None if it names none, or several."""
    legs = _legs_of(review)
    if type(leg) is int:
        return leg if 0 <= leg < len(legs) else None
    found = [i for i, g in enumerate(legs) if g.get("leg") == leg]
    return found[0] if len(found) == 1 else None


def _protective_only(review: Mapping[str, Any]) -> bool:
    """Whether every leg the approval lists is a protective stop: the one kind of approval a vetoed decision may still
    get, so its position keeps its stop (ADR-018 rule 4; Juno's S11-P07 review round 3, R3-1)."""
    legs = _legs_of(review)
    return bool(legs) and all(g.get("leg") == "protective" for g in legs)


def _approved_total(review: Mapping[str, Any], role: str) -> int:
    """The shares one approval approved for a role, over all its legs of that role (round 3, R3-2). An older leg whose
    ``approved`` is not an int, or whose side is not its role's, backs no intent and adds nothing to a cap."""
    return sum(g["approved"] for g in _legs_of(review)
               if g.get("leg") == role and g.get("side") == SIDE_OF[role] and type(g.get("approved")) is int)


def _check_approval(plain: Mapping[str, Any], record: Mapping[str, Any]) -> None:
    """An APPROVED or SHRUNK review names its approval, security, session and approved legs (should-fix 5)."""
    missing = [k for k in APPROVAL_REQUIRED if k not in record]
    if missing:
        raise LedgerRefused(f"an approving risk_review is missing {', '.join(missing)} (should-fix 5)")
    _one_time_id("an approving review's", "approval_id", record["approval_id"])
    if type(record["security_id"]) is not str or not record["security_id"]:
        raise LedgerRefused("an approving risk_review names its security_id")
    if type(record["valid_for_session"]) is not dt.date:
        raise LedgerRefused("an approving risk_review's valid_for_session is a session date")
    legs = record["legs"]
    if not isinstance(legs, (list, tuple)) or not legs:
        raise LedgerRefused("an approving risk_review lists its approved legs")
    for raw, leg in zip(legs, plain["legs"]):
        if not isinstance(raw, Mapping) or type(raw.get("leg")) is not str or leg.get("leg") not in PURPOSE_OF \
                or leg.get("side") not in SIDES or leg.get("kind") not in ORDER_TYPES \
                or type(raw.get("approved")) is not int or raw["approved"] < 0:
            raise LedgerRefused("each approved leg names its role (leg: entry, protective or exit), its side (BUY or "
                                "SELL), its order type (kind: MOO, LMT, STP or TRAIL) and its approved quantity (an "
                                "int, 0 or more; round 2, R2-2)")
        if leg["side"] != SIDE_OF[leg["leg"]] or (leg["leg"] == "protective" and leg["kind"] not in STOP_TYPES):
            raise LedgerRefused(f"an approved {leg['leg']} leg is not a {leg['side']} {leg['kind']}: long or flat "
                                "(SC-1), an entry is a BUY, an exit a SELL, and a protective leg a SELL STP or TRAIL "
                                "(velocity.orchestrator.Leg)")


def _check_decision_orders(plain: Mapping[str, Any]) -> None:
    """The whole decision, read as its readers read it later (S14-P02; root fix of Juno's S11-P12 build review,
    P3-R2-1, and her S14-P02 review, P3-1): ``Proposal.from_record``, the outcome reader's own reader, builds it as a
    ``Proposal`` is built. So each leg (``Leg.from_record``: role, side, kind, a whole number of shares, exactly the
    price its kind uses, time in force), the plan (``ExitPlan.from_record``: exactly the shape
    ``journal.decision_record`` writes) and how they fit the action (a HOLD with no leg; a BUY with one entry, no exit
    and at most one stop for exactly the entry's shares, below a limit entry; a TRIM or EXIT with exit legs only, a
    TRIM a market-on-open; a plan on a BUY only) are refused at write time, not first by the outcome reader or by the
    restart that rebuilds a held position's plan from its BUY. ``legs`` and ``plan`` are optional: missing or null is
    none."""
    try:
        Proposal.from_record(plain)
    except ValueError as exc:
        raise LedgerRefused(f"decision {plain['decision_id']} is not a decision velocity.orchestrator.Proposal "
                            f"builds: {exc}") from None


def _blank(value: Any) -> bool:
    return type(value) is not str or not value.strip()


def _check_halt_event(record: Mapping[str, Any], plain: Mapping[str, Any]) -> None:
    """S14-P09 (Juno's S12-P05 review P3-4; DATA_CONTRACTS §3 ``halt_event``): one halt or one release, as the halt
    file holds it, so the hash-chained ledger keeps the halt history the file can lose (Vera's S12-P07 finding F1).
    Types are checked on ``record`` as given (a session is a ``date``, never text), values on ``plain``."""
    if plain["schema"] != HALT_EVENT_SCHEMA:
        raise LedgerRefused(f"a halt_event record has the schema {HALT_EVENT_SCHEMA}")
    event = plain["event"]
    if event not in HALT_EVENT_FIELDS:
        raise LedgerRefused("a halt_event is a HALT or a RELEASE")
    missing = [k for k in HALT_EVENT_FIELDS[event] if k not in record]
    if missing:
        raise LedgerRefused(f"a {event} halt_event is missing {', '.join(missing)}")
    if any(_blank(plain[k]) for k in ("halt_id", "by", "recorded_by")):
        raise LedgerRefused("a halt_event names its halt, who made it (by) and what recorded it, each by non-blank "
                            "text")
    words = plain["words"]
    if words is not None and _blank(words):
        raise LedgerRefused("a halt_event's words (the operator's, or a release's evidence) are non-blank text or null")
    if plain["trigger"] not in HALT_TRIGGERS or plain["policy"] not in HALT_POLICIES:
        raise LedgerRefused(f"a {event} halt_event names its halt's trigger ({', '.join(HALT_TRIGGERS)}) and its "
                            f"policy ({', '.join(HALT_POLICIES)})")
    since = record["since"]
    if type(since) is not dt.date:
        raise LedgerRefused(f"a {event} halt_event names the first session its halt binds (since, a date)")
    if plain["security_id"] is not None and _blank(plain["security_id"]):
        raise LedgerRefused(f"a {event} halt_event's security_id is non-blank text, or null for the whole account")
    if event == "RELEASE":
        if type(record["after"]) is not dt.date or record["after"] < since or words is None:
            raise LedgerRefused("a RELEASE halt_event names the last session the halt binds (after, a date no earlier "
                                "than its since) and the operator's words or the evidence")
        allowed = HALT_RELEASERS[plain["trigger"]]
        if allowed is not None and plain["by"] not in allowed:  # round 5, R5-P3-2: the halt table's rule
            raise LedgerRefused(f"a {plain['trigger']} halt is released only by "
                                f"{' or '.join(sorted(allowed)) or 'nobody (it ends after its own session)'}, "
                                f"not by {plain['by']!r}")
        return
    through = record["through"]
    if through is not None and (type(through) is not dt.date or through < since):
        raise LedgerRefused("a HALT halt_event names, for a daily halt, its last session (through, a date no earlier "
                            "than since), else null")
    quantity = record["quantity"]
    if (plain["policy"] == "REDUCE") != (quantity is not None) or (
            quantity is not None and (type(quantity) is not int or quantity < 1)):
        raise LedgerRefused("a REDUCE halt_event names the whole shares it sells (at least 1), and only a REDUCE does")
    if _blank(plain["text"]):
        raise LedgerRefused("a HALT halt_event carries the halt's text")
    kill = plain["trigger"] == "OPERATOR_KILL"
    if kill != (plain["by"] == "operator") or kill != (words is not None):
        raise LedgerRefused("only the operator's kill command is the operator's (by: operator), and it alone carries "
                            "words, the operator's own; Velocity's own halts carry none")


class AppendLog:
    """One ledger file, one writer. Use ``AppendLog.open(path)`` (it locks and verifies the chain before any append)
    and ``close()`` it, or use it as a context manager."""

    def __init__(self, path: Path, records: list[dict[str, Any]], lock: Any = None, mode: str | None = None) -> None:
        self.path = Path(path)
        self._lock = lock
        self._broken = False
        self._records = records
        self._mode = mode  # the ledger's mode: the first record that names one, or the opener's (one file per mode)
        self._decisions: dict[str, Mapping[str, Any]] = {}
        self._approvals: dict[str, Mapping[str, Any]] = {}  # approval_id -> its APPROVED or SHRUNK review
        self._approval_order: dict[str, int] = {}  # approval_id -> its place among approvals, oldest first
        self._approvals_of: dict[str, list[Mapping[str, Any]]] = {}  # decision_id -> its approvals, oldest first
        self._vetoed: set[str] = set()  # decisions with a VETOED review: final for entries and exits (R2-1, R3-1)
        self._revoked: set[str] = set()  # approvals a VETOED review named, or recorded before it for its decision
        self._intents: dict[str, Mapping[str, Any]] = {}  # intent_id -> its record
        self._intents_of: dict[str, list[Mapping[str, Any]]] = {}  # decision_id -> its intents, oldest first
        self._legs: set[tuple[str, Any]] = set()  # (approval_id, leg index) consumed
        self._states: dict[str, Any] = {}  # intent_id -> the state of its latest order_event
        self._replaced: set[str] = set()  # stop intents a re-place named in ``replaces`` (R3-1)
        self._approval_seq: dict[str, int] = {}  # approval_id -> the seq of its review (R4-4)
        self._touched: dict[str, int] = {}  # intent_id -> the seq of its latest order_event or fill (R4-4)
        self._amends_of: dict[str, list[str]] = {}  # stop intent_id -> the intents that amend it, oldest first
        self._reads: dict[str, Mapping[str, Any]] = {}  # read_id -> its open_orders_read (S13-P07)
        self._read_by: dict[str, str] = {}  # read_id -> the intent that names it: one read backs one send
        self._newest_read: dict[Any, str] = {}  # con_id -> the read_id of its newest open_orders_read
        self._execs: set[str] = set()
        self._fills: dict[str, dict[str, Any]] = {}  # exec_id -> its fill (S13-P10)
        self._newest_row: dict[str, str] = {}  # exec_id_base -> the exec_id of its newest recorded row (S13-P10)
        self._commissioned: set[str] = set()  # exec_ids with a later commission record (S13-P10)
        self._outcomes: dict[tuple[str, int], Mapping[str, Any]] = {}  # (decision_id, horizon) -> its current outcome
        self._measured: set[tuple[str, int]] = set()  # (decision_id, horizon) with a MEASURED outcome in its chain
        self._configs: dict[str, list[Mapping[str, Any]]] = {}  # config_hash -> its config_loaded records (DE3-5)
        for rec in records:  # the same indexing as after an append, so a reopen sees exactly what was written
            if mode is not None and isinstance(rec.get("mode"), str) and rec["mode"] != mode:
                raise LedgerRefused(f"{self.path.name} holds {rec['mode']} records, not {mode}: one file per mode")
            self._index(rec)

    def _index(self, rec: Mapping[str, Any]) -> None:
        kind = rec.get("kind")
        seq = rec["seq"] if type(rec.get("seq")) is int else 0  # 0, the oldest, for a record without one (fail closed)
        if kind == "decision":
            self._decisions[rec["decision_id"]] = rec  # stored records are never changed: readers get copies
        elif kind == "risk_review":
            decision_id, approval_id = rec.get("decision_id"), rec.get("approval_id")
            if rec.get("verdict") in APPROVING and type(approval_id) is str and approval_id:
                self._approvals[approval_id] = rec
                self._approval_order[approval_id] = len(self._approval_order)
                self._approval_seq[approval_id] = seq
                if type(decision_id) is str:
                    self._approvals_of.setdefault(decision_id, []).append(rec)
            elif rec.get("verdict") == "VETOED":  # at either stage: revokes its decision's approvals so far, for good
                if type(decision_id) is str:
                    self._vetoed.add(decision_id)
                    self._revoked.update(a["approval_id"] for a in self._approvals_of.get(decision_id, ()))
                if type(approval_id) is str and approval_id:
                    self._revoked.add(approval_id)
        elif kind == "order_intent":
            self._intents[rec["intent_id"]] = rec
            if type(rec.get("decision_id")) is str:
                self._intents_of.setdefault(rec["decision_id"], []).append(rec)
            approval = self._approvals.get(rec["approval_id"])
            index = _leg_index(approval, rec["leg"]) if approval is not None else None
            self._legs.add((rec["approval_id"], index if index is not None else ("as written", rec["leg"])))
            if type(rec.get("replaces")) is str:
                self._replaced.add(rec["replaces"])
            if type(rec.get("amends")) is str:
                self._amends_of.setdefault(rec["amends"], []).append(rec["intent_id"])
            if type(rec.get("read_id")) is str:
                self._read_by[rec["read_id"]] = rec["intent_id"]
        elif kind == "order_event":
            if type(rec.get("intent_id")) is str:
                self._states[rec["intent_id"]] = rec.get("state")
                self._touched[rec["intent_id"]] = seq
        elif kind == "fill":
            self._execs.add(rec["exec_id"])
            self._fills[rec["exec_id"]] = rec
            base = rec.get("exec_id_base")
            if type(base) is str and _suffix_of(rec["exec_id"], base) > _suffix_of(self._newest_row.get(base), base):
                self._newest_row[base] = rec["exec_id"]
            if type(rec.get("intent_id")) is str:
                self._touched[rec["intent_id"]] = seq
        elif kind == "commission":
            if type(rec.get("exec_id")) is str:
                self._commissioned.add(rec["exec_id"])
        elif kind == READ_KIND:
            if type(rec.get("read_id")) is str:
                self._reads[rec["read_id"]] = rec
                self._newest_read[rec.get("con_id")] = rec["read_id"]
        elif kind == "outcome":  # the newest of a decision and horizon is its current one (it superseded the others)
            if type(rec.get("decision_id")) is str and type(rec.get("horizon")) is int:
                self._outcomes[(rec["decision_id"], rec["horizon"])] = rec
                if rec.get("status") == "MEASURED":
                    self._measured.add((rec["decision_id"], rec["horizon"]))
        elif kind == "config_loaded":
            if type(rec.get("config_hash")) is str:
                self._configs.setdefault(rec["config_hash"], []).append(rec)
        if self._mode is None and isinstance(rec.get("mode"), str):
            self._mode = rec["mode"]

    @classmethod
    def open(cls, path: Path | str, *, adopt: Adoption | None = None, mode: str | None = None) -> "AppendLog":
        """Lock, verify the chain and the head anchor. ``mode`` (the run's mode) refuses a ledger that holds another
        mode's records, and binds a new one to it. ``adopt=Adoption(...)`` (an operator step, runbook step 4)
        anchors a log that never had an anchor and records the adoption as its next line."""
        if mode is not None and mode not in MODES:
            raise LedgerRefused(f"unknown mode {mode!r}")
        # "~" expanded (the configs write "~/velocity-data/…", must-fix 2) and links resolved, so a second name for
        # the same file (a symlink) takes the same lock and anchor (should-fix 10).
        path = Path(path).expanduser().resolve()
        missing = [d for d in (path.parent, *path.parent.parents) if not d.exists()]
        path.parent.mkdir(parents=True, exist_ok=True)
        for d in reversed(missing):
            _fsync_dir(d.parent)
        lock = open(path.with_name(path.name + ".lock"), "a")
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            lock.close()
            raise LedgerRefused(f"{path.name} is already open for writing: one writer per file "
                                "(docs/runbooks/LEDGER_REPAIR.md step 5)") from None
        if not _holds(lock):
            lock.close()
            raise LedgerRefused(f"{path.name}: the lock file was replaced while it was being taken; open again")
        try:
            records = cls._verify(path)
            adoption = _check_anchor(path, records, adopt)
            log = cls(path, records, lock, mode)
            if adoption is not None:  # the append writes the anchor after the record, so no adoption goes unrecorded
                last = records[-1]
                log.append("ledger_adopted", {"reason": adoption.reason, "operator_words": adoption.operator_words,
                                              "adopted_seq": last["seq"], "adopted_hash": last["hash"]})
            return log
        except BaseException:
            lock.close()
            raise

    @staticmethod
    def _verify(path: Path) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        if not path.exists():
            return records
        raw = path.read_bytes()
        if raw and not raw.endswith(b"\n"):
            raise LedgerCorrupt(f"{path.name}: the last line is torn (a crash mid-write); new orders halt")
        prev = GENESIS
        # Split on b"\n" only: str.splitlines() also splits on U+2028, U+2029 and U+0085 inside text (review F2).
        for n, line in enumerate(raw.split(b"\n")[:-1], 1):
            try:
                rec = json.loads(line.decode("utf-8"))
            except ValueError:
                raise LedgerCorrupt(f"{path.name}: line {n} is not JSON") from None
            if rec.get("seq") != n or rec.get("prev_hash") != prev or rec.get("hash") != _digest(rec):
                raise LedgerCorrupt(f"{path.name}: the hash chain breaks at line {n}; new orders halt")
            prev = rec["hash"]
            records.append(rec)
        return records

    def close(self) -> None:
        """Release the single-writer lock. The object refuses appends afterwards."""
        if self._lock is not None:
            self._lock.close()
            self._lock = None

    def __enter__(self) -> "AppendLog":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def head(self) -> str:
        return self._records[-1]["hash"] if self._records else GENESIS

    def _check(self, kind: str, record: Mapping[str, Any], plain: Mapping[str, Any], written_at: dt.datetime) -> None:
        """The record rules. Types are checked on ``record`` as given; every comparison with stored state runs on
        ``plain``, the form that is stored and reloaded (must-fix 1)."""
        if kind not in REQUIRED:
            raise LedgerRefused(f"unknown record kind {kind!r}")
        missing = [k for k in REQUIRED[kind] if k not in record]
        if missing:
            raise LedgerRefused(f"{kind} is missing {', '.join(missing)}")
        if "kind" in record and plain["kind"] != kind:
            raise LedgerRefused(f"a record that says it is a {plain['kind']} is not appended as a {kind}")
        if isinstance(record.get("quantity"), bool):
            raise LedgerRefused(f"{kind} quantity must be an int or Decimal, not a bool")
        if "mode" in record:
            if plain["mode"] not in MODES:
                raise LedgerRefused(f"{kind} mode must be one of {list(MODES)}")
            if self._mode is not None and plain["mode"] != self._mode:
                raise LedgerRefused(f"{self.path.name} is the {self._mode} ledger: a {plain['mode']} {kind} belongs in "
                                    "that mode's own file (one file per mode; should-fix 5)")
        if kind == "decision":
            _one_time_id(kind, "decision_id", record["decision_id"])
            if plain["decision_id"] in self._decisions:
                raise LedgerRefused(f"decision_id {plain['decision_id']} is already recorded")
            if plain["action"] not in ACTIONS:
                raise LedgerRefused(f"decision action must be one of {sorted(ACTIONS)}")
            if not record["reasons"]:
                raise LedgerRefused("every decision, NO_TRADE included, carries its reasons (OR-6)")
            _check_decision_orders(plain)
        if kind == "halt_cancel":
            self._check_cancel(record, plain)
        if kind == "halt_event":
            _check_halt_event(record, plain)
        if kind == READ_KIND:
            try:
                check_read(record, plain)
            except ReadInvalid as exc:
                raise LedgerRefused(f"open_orders_read: {exc}") from None
            if plain["read_id"] in self._reads:
                raise LedgerRefused(f"read_id {plain['read_id']} is already recorded: one read backs one send")
        if kind == "risk_review":
            self._check_review(record, plain)
        if kind == "order_intent":
            self._check_intent(record, plain, written_at)
        if kind == "order_event" and plain["intent_id"] not in self._intents:
            raise LedgerRefused(f"order_event for unknown intent {plain['intent_id']} (review note 13)")
        if kind == "outcome":
            self._check_outcome(record, plain, written_at)
        if kind == "fill":
            _one_time_id(kind, "exec_id", record["exec_id"])
            if plain["intent_id"] not in self._intents:
                raise LedgerRefused(f"fill for unknown intent {plain['intent_id']} (review F8)")
            if plain["exec_id"] in self._execs:
                raise LedgerRefused(f"exec_id {plain['exec_id']} is already recorded")
            self._check_row(plain)
        if kind == "commission":
            self._check_commission(plain)

    def _check_row(self, plain: Mapping[str, Any]) -> None:
        """A fill that names its execution's base (``velocity.fill.v1``, S13-P10): its id is that base, a period and
        a suffix; ``supersedes``, when it names a row, names the newest recorded row of the same execution and intent,
        with a lower suffix, so a correction is one chain and never counted twice (DATA_CONTRACTS §4)."""
        base, supersedes = plain.get("exec_id_base"), plain.get("supersedes")
        if base is None:
            if supersedes is not None:
                raise LedgerRefused("a fill that supersedes a row names its exec_id_base")
            return
        if type(base) is not str or not base or _suffix_of(plain["exec_id"], base) < 0:
            raise LedgerRefused(f"fill {plain['exec_id']}: its id is not its exec_id_base {base!r}, a period and "
                                "digits")
        if supersedes is None:
            return
        earlier = self._fills.get(supersedes) if type(supersedes) is str else None
        if earlier is None or earlier.get("exec_id_base") != base or earlier.get("intent_id") != plain["intent_id"]:
            raise LedgerRefused(f"fill {plain['exec_id']} supersedes {supersedes!r}, which is no recorded row of its "
                                "execution and intent")
        if self._newest_row.get(base) != supersedes or _suffix_of(supersedes, base) >= _suffix_of(plain["exec_id"],
                                                                                                base):
            raise LedgerRefused(f"fill {plain['exec_id']} supersedes {supersedes}, which is not the newest recorded "
                                "row of its execution with a lower suffix")

    def _check_commission(self, plain: Mapping[str, Any]) -> None:
        """A later commission (``velocity.commission.v1``, S13-P10) names a recorded fill of its intent that has none,
        once."""
        _one_time_id("commission", "exec_id", plain["exec_id"])
        fill = self._fills.get(plain["exec_id"])
        if fill is None or fill.get("intent_id") != plain["intent_id"]:
            raise LedgerRefused(f"commission for {plain['exec_id']}, which is no recorded fill of intent "
                                f"{plain['intent_id']}")
        if fill.get("commission") is not None or plain["exec_id"] in self._commissioned:
            raise LedgerRefused(f"the commission of {plain['exec_id']} is already recorded")
        if plain["commission"] is None or plain["commission_currency"] is None:
            raise LedgerRefused("a commission record carries the commission and its currency")
        if plain["source"] not in ("API", "FLEX"):
            raise LedgerRefused("a commission's source is API or FLEX")

    def _check_outcome(self, record: Mapping[str, Any], plain: Mapping[str, Any], written_at: dt.datetime) -> None:
        """An outcome needs its recorded decision (review note 13), holds together with it
        (``velocity.ledger.outcome.check_outcome``; DE-3) and is written no earlier than it was measured, so never
        before its horizon's close. Outside DEV and BACKTEST the costs of a measured outcome, or of a censoring that
        keeps its decision's path (round 2, R2-1), are no cheaper than its run's schedule, read from the
        ``config_loaded`` records of the decision's ``config_hash``; with none, or records that disagree, it is refused
        (fail closed; Juno's S11-P07 outcomes review, DE3-5). One per decision and horizon, measured or censored: a
        re-measure (a bar corrected or repaired later) names the current outcome's ``hash`` in ``supersedes`` and is
        measured later; nothing is overwritten (DATA_CONTRACTS, rules for every record). Outside DEV and BACKTEST a
        ``MISSING_BAR`` censoring never follows a measured outcome of its decision and horizon, directly or after
        another censoring: the bars that measure read are still in the append-only store (round 2, R2-4)."""
        decision_id = plain["decision_id"]
        decision = self._decisions.get(decision_id) if type(decision_id) is str else None
        if decision is None:
            raise LedgerRefused(f"outcome for unknown decision {decision_id} (review note 13)")
        sim = decision.get("mode") in SIM_MODES
        try:
            floor = None
            censored = plain["censored"]
            # every outcome that prices a path: a measured one, or a censoring that keeps its decision's (R2-1)
            if not sim and (plain["status"] == "MEASURED"
                            or isinstance(censored, Mapping) and censored.get("decision") is not None):
                config_hash = decision.get("config_hash")
                floor = run_schedule(self._configs.get(config_hash, ()) if type(config_hash) is str else ())
            check_outcome(record, decision, floor=floor)
        except OutcomeInvalid as exc:
            raise LedgerRefused(f"outcome of {decision_id}: {exc}") from None
        if record["measured_at"] > written_at:
            raise LedgerRefused(f"outcome of {decision_id}: written at {written_at.isoformat()}, before it was "
                                f"measured ({record['measured_at'].isoformat()}): an outcome is written after its "
                                "horizon (DE-1)")
        horizon, supersedes = plain["horizon"], plain["supersedes"]
        current = self._outcomes.get((decision_id, horizon))
        if current is None:
            if supersedes is not None:
                raise LedgerRefused(f"decision {decision_id} has no {horizon}-session outcome yet: the first one "
                                    "supersedes nothing (supersedes: None)")
            return
        if supersedes != current.get("hash"):
            raise LedgerRefused(f"decision {decision_id} has its {horizon}-session outcome (seq {current.get('seq')}): "
                                "one per decision and horizon, so a re-measure names that outcome's hash in supersedes")
        try:
            later = record["measured_at"] > dt.datetime.fromisoformat(current["measured_at"])
        except (KeyError, TypeError, ValueError):
            raise LedgerRefused(f"the current {horizon}-session outcome of {decision_id} (seq {current.get('seq')}) "
                                f"has no readable measured_at ({current.get('measured_at')!r}), so no re-measure can be "
                                "shown to be later: repair it first (docs/runbooks/LEDGER_REPAIR.md)") from None
        if not later:
            raise LedgerRefused(f"a re-measure of {decision_id} at {horizon} sessions is measured after the outcome it "
                                f"supersedes ({current.get('measured_at')})")
        if (not sim and (decision_id, horizon) in self._measured and plain["status"] == "CENSORED"
                and plain["censored"]["reason"] == "MISSING_BAR"):
            raise LedgerRefused(f"a MISSING_BAR censoring of {decision_id} at {horizon} sessions cannot follow its "
                                f"measured outcome in {decision.get('mode')}: the bar store is append-only and only "
                                "DEV and BACKTEST read with a vintage, so every bar that measure read is still there "
                                "(another data folder, or a hand-built record). A bar flagged later (BAR_NOT_OK) or a "
                                "corrected decision close (BRACKET_REFUSED) may (Juno's S11-P07 outcomes review round "
                                "2, R2-4)")

    def _ended_by_veto(self, review: Mapping[str, Any]) -> bool:
        """Whether a VETOED review of its decision stops this approval: a veto is final for entries and exits, so
        after one only an approval of the protective stop alone still counts (round 2, R2-1; round 3, R3-1)."""
        decision_id = review.get("decision_id")
        return type(decision_id) is str and decision_id in self._vetoed and not _protective_only(review)

    @staticmethod
    def _check_cancel(record: Mapping[str, Any], plain: Mapping[str, Any]) -> None:
        """Juno's S13-P03 review, P3-3: a ``halt_cancel`` says it is one, names its order by a non-blank text id (so it
        joins the order's ``order_intent`` and ``order_event``), its decision by text or null, and every halt that
        cancelled it, each with its id and policy. The cancel itself has gone out already; a refused line stops the
        run after it (``velocity.engine.runner._cancel_halted``)."""
        if plain["schema"] != "velocity.halt_cancel.v1":
            raise LedgerRefused("a halt_cancel record has the schema velocity.halt_cancel.v1")
        if type(record["order_id"]) is not str or not record["order_id"].strip():
            raise LedgerRefused("a halt_cancel names its order by a non-blank text id")
        if record["decision_id"] is not None:
            _one_time_id("a halt_cancel's", "decision_id", record["decision_id"])
        halts = plain["halts"]
        if not isinstance(halts, list) or not halts or not all(
                isinstance(h, Mapping) and all(type(h.get(f)) is str and h[f] for f in ("halt_id", "policy"))
                for h in halts):
            raise LedgerRefused("a halt_cancel names every halt that cancelled its order, each with its id and policy")

    def _check_review(self, record: Mapping[str, Any], plain: Mapping[str, Any]) -> None:
        if plain["verdict"] not in VERDICTS:
            raise LedgerRefused(f"risk_review verdict must be one of {sorted(VERDICTS)}")
        if plain["stage"] not in STAGES:
            raise LedgerRefused(f"risk_review stage must be one of {sorted(STAGES)}")
        _one_time_id("a risk_review's", "decision_id", record["decision_id"])
        if plain["verdict"] not in APPROVING:
            return
        _check_approval(plain, record)
        if plain["approval_id"] in self._approvals:
            raise LedgerRefused(f"approval {plain['approval_id']} is already recorded: one approval per approval_id")
        if self._ended_by_veto(plain):
            raise LedgerRefused(f"decision {plain['decision_id']} has a VETOED review: a veto is final for its entries "
                                "and exits, so a later review approves only its protective stop, every leg protective "
                                "(ADR-018 rule 4; Juno's S11-P07 review, round 2 R2-1, round 3 R3-1)")
        if plain["mode"] not in SIM_MODES and _stub(plain):
            raise LedgerRefused("the approve-all stub's approval is never recorded outside DEV and BACKTEST")

    def _check_intent(self, record: Mapping[str, Any], plain: Mapping[str, Any], written_at: dt.datetime) -> None:
        """An intent is bound to its exact approval (Juno's S11-P07 review, should-fix 5): an approval risk recorded
        for this decision, security and mode, not revoked, and not the stub's outside DEV and BACKTEST; after a veto
        of the decision, only a protective stop under a protective-only approval (round 3, R3-1); its leg one of the
        approval's and unused by it, with the leg's side, order type, purpose and time in force (round 2, R2-2), for
        no more than approved, and within what the decision's approvals allow together (R2-1, R3-2)."""
        for field in ("intent_id", "approval_id", "decision_id"):
            _one_time_id("order_intent", field, record[field])
        for field in ("amends", "replaces"):
            if plain.get(field) is not None:
                _one_time_id("order_intent", field, record[field])
        _leg(record["leg"])
        if type(record["quantity"]) is not int or record["quantity"] <= 0:
            raise LedgerRefused("an order_intent quantity is a whole number of shares above 0")
        intent_id, approval_id, decision_id = plain["intent_id"], plain["approval_id"], plain["decision_id"]
        if intent_id in self._intents:
            raise LedgerRefused(f"intent_id {intent_id} was already used: it is never reused")
        decision = self._decisions.get(decision_id)
        if decision is None:
            raise LedgerRefused(f"order_intent for unknown decision {decision_id} (review F8)")
        if decision.get("action") not in ORDER_ACTIONS:
            raise LedgerRefused(f"no order for a {decision.get('action')} decision: only BUY, TRIM and EXIT carry legs")
        approval = self._approvals.get(approval_id)
        if approval is None:
            raise LedgerRefused(f"order_intent without a recorded approval {approval_id}: only risk approves")
        if approval.get("decision_id") != decision_id:
            raise LedgerRefused(f"approval {approval_id} is for decision {approval.get('decision_id')}, not "
                                f"{decision_id}")
        if approval_id in self._revoked:
            raise LedgerRefused(f"approval {approval_id} was revoked by a VETOED review of its decision: a veto ends "
                                "every approval recorded before it (round 2, R2-1); a stop after it takes a later "
                                "approval of the protective leg alone (round 3, R3-1)")
        if not plain["security_id"] == approval.get("security_id") == decision.get("security_id"):
            raise LedgerRefused(f"the intent's security {plain['security_id']} is not the one its decision and "
                                f"approval name ({decision.get('security_id')}, {approval.get('security_id')})")
        if approval.get("mode") != plain["mode"]:
            raise LedgerRefused(f"approval {approval_id} was issued in {approval.get('mode')}, not {plain['mode']}")
        if plain["mode"] not in SIM_MODES and _stub(approval):
            raise LedgerRefused("an approve-all stub approval never backs an intent outside DEV and BACKTEST")
        if plain.get("read_id") is not None:
            self._check_read_named(record, plain)
        index = _leg_index(approval, plain["leg"])
        if index is None:
            raise LedgerRefused(f"approval {approval_id} has no single leg {plain['leg']!r}: name a leg it approved, "
                                "by its index when one role appears twice")
        if (approval_id, index) in self._legs:
            raise LedgerRefused(f"approval {approval_id} was already used for leg {plain['leg']}")
        leg = _legs_of(approval)[index]
        role = leg.get("leg") if type(leg.get("leg")) is str else None
        if self._ended_by_veto(approval):  # an older ledger's approval after a veto; a newer one is refused before
            raise LedgerRefused(f"decision {decision_id} has a VETOED review: a veto is final for its entries and "
                                f"exits, and approval {approval_id} is no later approval of its protective stop alone "
                                "(round 2, R2-1; round 3, R3-1)")
        what = f"leg {plain['leg']} of approval {approval_id}"
        # Each value is checked as known before it is compared, so an older leg without it never matches a None.
        if leg.get("side") not in SIDES or leg["side"] != plain["side"]:
            raise LedgerRefused(f"{what} is a {leg.get('side')}, not a {plain['side']}")
        if leg.get("kind") not in ORDER_TYPES or leg["kind"] != plain["type"]:  # a MOO under a LMT has no price bound
            raise LedgerRefused(f"{what} is a {leg.get('kind')} order, not a {plain['type']}: the intent's type is "
                                "the approved leg's kind (round 2, R2-2)")
        if role not in PURPOSE_OF or plain["purpose"] != PURPOSE_OF[role]:  # halts act on entries only (§3.2)
            raise LedgerRefused(f"{what} is the {role} leg, so its intent's purpose is {PURPOSE_OF.get(role)}, not "
                                f"{plain['purpose']} (round 2, R2-2)")
        if leg["side"] != SIDE_OF[role] or (role == "protective" and leg["kind"] not in STOP_TYPES):  # older ledgers
            raise LedgerRefused(f"{what} is a {role} {leg['side']} {leg['kind']}: long or flat (SC-1), an entry is a "
                                "BUY, an exit a SELL, and a protective leg a SELL STP or TRAIL")
        if role == "protective" and decision.get("action") != "BUY":
            raise LedgerRefused(f"no protective stop under a {decision.get('action')} decision: a position's stop "
                                "belongs to the BUY that opened it (ARCHITECTURE §2.2)")
        if plain.get("tif") is not None and plain["tif"] != leg.get("tif"):
            raise LedgerRefused(f"{what} is {leg.get('tif')}, not {plain['tif']}: the intent's time in force is the "
                                "approved leg's (round 2, R2-2)")
        approved = leg.get("approved")
        if type(approved) is not int:  # an older approval format: refused, never a TypeError (round 2, R2-5)
            raise LedgerRefused(f"{what} has no approved quantity as a whole number ({approved!r}): no intent is "
                                "bound to it")
        if not 0 < plain["quantity"] <= approved:
            raise LedgerRefused(f"{plain['quantity']} shares is more than approval {approval_id} approved for leg "
                                f"{plain['leg']} ({approved})")
        if role == "protective":
            self._check_stop(plain, approval_id, written_at)
        elif plain.get("amends") is not None or plain.get("replaces") is not None:
            raise LedgerRefused("only a protective stop names a stop it amends or replaces (amends, replaces; "
                                "DATA_CONTRACTS §4)")
        else:
            self._check_role_total(plain, role)

    def _check_role_total(self, plain: Mapping[str, Any], role: str) -> None:
        """An entry or exit: the decision's intents of the role total no more shares than the most that any one of its
        approvals that could back the intent approved for it (Juno's S11-P07 review round 3, R3-2). Counting by
        quantity, not by a leg's place, holds whatever order or subset of the legs each approval lists: two approvals
        of one EXIT never sell 12 of 10 held (SC-1)."""
        decision_id, purpose = plain["decision_id"], PURPOSE_OF[role]
        used = 0
        for rec in self._intents_of.get(decision_id, ()):
            if rec.get("purpose") == purpose:
                if type(rec.get("quantity")) is not int:  # an older intent: its shares cannot be counted
                    raise LedgerRefused(f"{rec.get('intent_id')}, an earlier {role} intent of decision {decision_id}, "
                                        f"has no whole number of shares ({rec.get('quantity')!r}): nothing more is "
                                        "bound to that role")
                used += rec["quantity"]
        cap = max((_approved_total(a, role) for a in self._approvals_of.get(decision_id, ())
                   if self._could_back(a, plain)), default=0)
        if used + plain["quantity"] > cap:
            raise LedgerRefused(f"decision {decision_id}'s {role} intents would total {used + plain['quantity']} "
                                f"shares, more than the {cap} that any one of its approvals approved for that role: a "
                                "decision's legs back one order's worth across all its approvals (round 2, R2-1; "
                                "round 3, R3-2)")

    def _could_back(self, approval: Mapping[str, Any], plain: Mapping[str, Any]) -> bool:
        """Whether an approval of the intent's decision passes the checks an intent makes before its leg's: not
        revoked, the intent's security and mode, not the stub's outside DEV and BACKTEST. Only such an approval sets
        a decision's cap, so one that could never back an intent never widens it (round 3, R3-2)."""
        return (approval["approval_id"] not in self._revoked and approval.get("security_id") == plain["security_id"]
                and approval.get("mode") == plain["mode"] and (plain["mode"] in SIM_MODES or not _stub(approval)))

    def _check_read_named(self, record: Mapping[str, Any], plain: Mapping[str, Any]) -> None:
        """An intent that names a read in ``read_id`` names one recorded for its mode, security and ``con_id`` (an
        intent that gives one), which no other intent names: one read backs one send (ARCHITECTURE §3.1; Park 9)."""
        _one_time_id("order_intent", "read_id", record["read_id"])
        read_id = plain["read_id"]
        read = self._reads.get(read_id)
        if read is None:
            raise LedgerRefused(f"read_id {read_id} names no recorded open_orders_read")
        if read_id in self._read_by:
            raise LedgerRefused(f"read {read_id} already backs {self._read_by[read_id]}: one read backs one send "
                                "(ARCHITECTURE §3.1)")
        con_id = plain.get("con_id")
        if read.get("mode") != plain["mode"] or read.get("security_id") != plain["security_id"] or (
                con_id is not None and read.get("con_id") != con_id):
            raise LedgerRefused(f"read {read_id} is of {read.get('mode')} {read.get('security_id')} (con_id "
                                f"{read.get('con_id')}), not the intent's {plain['mode']} {plain['security_id']} (con_id "
                                f"{con_id})")

    def _sells_in(self, con_id: Any, security_id: Any) -> list[Mapping[str, Any]]:
        """Velocity's sell intents in a ``con_id``: by the ``con_id`` they name, or by their security (an intent that
        names no ``con_id`` still counts), so none is missed (fail closed)."""
        return [r for r in self._intents.values() if r.get("side") == "SELL"
                and (r.get("con_id") == con_id or r.get("security_id") == security_id)]

    def _velocity_order(self, row: Mapping[str, Any]) -> bool:
        """Whether the ledger can match an order a read lists: its ``orderRef`` is an intent id, or its ``order_id``
        and ``client_id`` are an intent's recorded ones (ARCHITECTURE §5.1 rule 4's second key)."""
        if row.get("order_ref") and row["order_ref"] in self._intents:
            return True
        keys = (row.get("order_id"), row.get("client_id"))
        return None not in keys and any((r.get("order_id"), r.get("client_id")) == keys for r in self._intents.values())

    def _check_in_doubt(self, plain: Mapping[str, Any], named: str, state: Any, approval_id: str,
                        written_at: dt.datetime) -> None:
        """S13-P07, the gating item (Juno's S11-P07 review round 4, R4-1; ADR-018 rules 1 and 4; ARCHITECTURE §2.2 and
        §5.3 ``MISSING_AT_BROKER``): a re-place beside a stop in doubt (``UNKNOWN``, ``CANCEL_PENDING`` or ``ERROR``)
        goes only on a fresh read that lifts the one-seller guard (DATA_CONTRACTS §3). The intent names its ``con_id``
        and, in ``read_id``, an ``open_orders_read`` of its mode, security and ``con_id`` that no other intent names;
        no Velocity sell intent or ``order_event`` in that ``con_id`` came after the read; the approval behind the
        re-place was recorded after it (§3.1: risk's check 2 reads it); it is the newest read of its ``con_id``; a
        Velocity sell order IBKR acknowledged that is not terminal here is shown completed or ended (else it is
        pending, Park 10); and the read itself lifts the guard (``velocity.ledger.reads.lift_refusal``), no older
        than ``READ_MAX_AGE`` when the intent is written, its settle period starting no earlier than the newest
        event of a Velocity sell order there that is not terminal. Anything else is refused: the ledger fails closed,
        as before."""
        why = (f"stop {named} is {state}, not in a final state ({', '.join(TERMINAL)}): a re-place beside a stop in "
               "doubt names, in read_id, a fresh open_orders_read that lifts the one-seller guard (ADR-018 rule 4; "
               "DATA_CONTRACTS §3; round 4, R4-1)")
        read_id, con_id = plain.get("read_id"), plain.get("con_id")
        if read_id is None or type(con_id) is not int:
            raise LedgerRefused(f"{why}; this one names {'no read' if read_id is None else 'no con_id'}")
        read = self._reads[read_id]  # _check_read_named: recorded, unused, of the intent's mode, security and con_id
        read_seq = read["seq"]
        ids = {r["intent_id"] for r in self._sells_in(con_id, plain["security_id"])}
        after = [r for r in self._records[read_seq:] if r.get("kind") in ("order_intent", "order_event", "fill")
                 and r.get("intent_id") in ids]
        if after:
            raise LedgerRefused(f"{why}; read {read_id} is older than {after[0].get('kind')} seq {after[0].get('seq')} "
                                f"of {after[0].get('intent_id')}, a Velocity sell in con_id {con_id}: that order may be "
                                "at IBKR and not in the read (Juno's S13-P02 review, P2-4)")
        if self._approval_seq[approval_id] <= read_seq:
            raise LedgerRefused(f"{why}; approval {approval_id} was recorded before read {read_id}: risk's send-time "
                                "check sizes the re-place from that read, so it comes after it (ARCHITECTURE §3.1)")
        if self._newest_read.get(con_id) != read_id:
            raise LedgerRefused(f"{why}; read {read_id} is not the newest open_orders_read of con_id {con_id} "
                                f"({self._newest_read.get(con_id)} is): a re-place goes on the freshest view of IBKR")
        # an amend is no order of its own (IBKR's orderRef stays the stop's, ARCHITECTURE §4.2): its events count for
        # the stop it amends, never as a second order that IBKR could show
        order_of = {i: a if type(a := self._intents[i].get("amends")) is str else i for i in ids}
        open_orders = {o for o in order_of.values() if self._states.get(o) not in TERMINAL}
        mine = [(order_of[r["intent_id"]], r) for r in self._records[:read_seq] if r.get("kind") in ("order_event", "fill")
                and r.get("intent_id") in ids and order_of[r["intent_id"]] in open_orders]
        # Park 10's pending, checked by the ledger itself: a Velocity sell order IBKR acknowledged, not terminal here,
        # is pending unless the read shows it completed or ended (open, lift_refusal refuses it anyway). A stop already
        # replaced was settled by the read that backed its re-place; should it work again, this read shows it open.
        shown = ({row.get("intent_id") for row in read["completed"]} | {row.get("order_ref") for row in read["completed"]}
                 | {row["intent_id"] for row in read["ended"]})
        unshown = sorted({o for o, r in mine if r.get("state") in ACKNOWLEDGED_STATES and o not in self._replaced}
                         - shown)
        if unshown:
            raise LedgerRefused(f"{why}; read {read_id} does not show what became of {', '.join(unshown)}, which IBKR "
                                "acknowledged: not completed and not ended, so pending, and it may be the stop in doubt "
                                "(Park 10; Juno's S13-P02 review P1-4, round 2, R2-4)")
        events = [parse_time(r.get("known_at")) for _, r in mine]
        floor = [t for t in events if t is not None]
        if len(floor) < len(events):
            raise LedgerRefused(f"{why}; an order_event or fill of a Velocity sell in con_id {con_id} has no readable "
                                "known_at, so the settle period cannot be placed")
        refusal = lift_refusal(read, quantity=plain["quantity"], settle_floor=max(floor) if floor else None,
                               is_velocity=self._velocity_order, at=written_at)
        if refusal is not None:
            raise LedgerRefused(f"{why}; {refusal}")

    def _changed_at(self, stop_id: str) -> int:
        """The seq of the newest record that ended or changed a stop: its latest ``order_event`` or fill, and each
        amend of it with that amend's latest ``order_event`` or fill (Juno's S11-P07 review round 4, R4-4)."""
        seqs = [self._touched.get(stop_id, 0)]
        for amend in self._amends_of.get(stop_id, ()):
            seqs += [self._intents[amend].get("seq", 0), self._touched.get(amend, 0)]
        return max(seqs)

    def _check_stop(self, plain: Mapping[str, Any], approval_id: str, written_at: dt.datetime) -> None:
        """A position has one protective stop (ARCHITECTURE §4). The decision's first stop takes any approval's
        protective leg (after a veto, only once the decision has an entry intent; a stop's shares are risk's to size:
        an approved 0 backs no stop, round 4, R4-3). After it, a stop intent names an earlier stop order of the same
        decision, never an amend (round 4, R4-2), placed under an approval recorded before this one (a fresh check,
        ARCHITECTURE §2.2) and after the latest event or amend that changed or ended it (round 4, R4-4): in
        ``amends`` the working stop it changes, never one replaced or in a final state (round 2, R2-1), or in
        ``replaces`` the stop order it replaces as a new order, only once, once that one is in a final state (ADR-018
        rule 4; round 3, R3-1) or, while it is in doubt, on a fresh read that lifts the one-seller guard
        (``_check_in_doubt``; round 4, R4-1). ``place`` refuses an intent with ``amends``."""
        decision_id, amends, replaces = plain["decision_id"], plain.get("amends"), plain.get("replaces")
        if amends is not None and replaces is not None:
            raise LedgerRefused("a stop intent amends a working stop (amends) or replaces a stop in a final state "
                                "(replaces), not both")
        named, field = (amends, "amends") if amends is not None else (replaces, "replaces")
        mine = self._intents_of.get(decision_id, ())
        if named is None:
            first = next((r.get("intent_id") for r in mine if r.get("purpose") == "PROTECTIVE"), None)
            if first is not None:
                raise LedgerRefused(f"decision {decision_id} already has its protective stop {first}: a position has "
                                    "one, so a later stop intent names it in amends, or in replaces once it is in a "
                                    "final state (rounds 2 and 3, R2-1, R3-1)")
            if decision_id in self._vetoed and not any(r.get("purpose") == "ENTRY" for r in mine):
                raise LedgerRefused(f"decision {decision_id} has a VETOED review and no entry intent: there is no "
                                    "position for its stop to protect (SC-1; round 3, R3-1)")
            return
        stop = self._intents.get(named)
        if stop is None or stop.get("decision_id") != decision_id or stop.get("purpose") != "PROTECTIVE":
            raise LedgerRefused(f"{field} {named} names no protective stop of decision {decision_id}")
        earlier, order = stop.get("approval_id"), self._approval_order[approval_id]
        if not (type(earlier) is str and self._approval_order.get(earlier, order) < order):
            raise LedgerRefused(f"approval {approval_id} is not later than approval {earlier} of the stop {named} "
                                f"it {field}: an amend or a re-place uses a fresh approval (rounds 2 and 3)")
        if stop.get("amends") is not None:  # an amend is no order of its own: IBKR's orderRef stays the stop's (R4-2)
            raise LedgerRefused(f"{field} {named} names an amend: an amend names the stop order it changes, and a "
                                "re-place the stop order it replaces (ARCHITECTURE §4.2; round 4, R4-2)")
        state = self._states.get(named)
        if replaces is None:
            if named in self._replaced or state in TERMINAL:
                raise LedgerRefused(f"stop {named} is {'replaced' if named in self._replaced else state}: a stop in a "
                                    "final state is re-placed (replaces), never amended, so an amend changes the one "
                                    "working stop (ADR-018 rule 3)")
        elif named in self._replaced:
            raise LedgerRefused(f"stop {named} was already replaced: each stop is re-placed once, so a position never "
                                "has two (ADR-018 rule 3)")
        elif state in IN_DOUBT:
            self._check_in_doubt(plain, named, state, approval_id, written_at)
        elif state not in TERMINAL:
            raise LedgerRefused(f"stop {named} is {state or 'not sent'}, not in a final state "
                                f"({', '.join(TERMINAL)}): a working stop is amended, never re-placed beside itself "
                                "(ADR-018 rules 3 and 4)")
        changed = self._changed_at(named)
        if self._approval_seq.get(approval_id, 0) <= changed:
            raise LedgerRefused(f"approval {approval_id} was recorded before seq {changed}, the latest event or amend of "
                                f"the stop {named} it {field}: an amend's or a re-place's approval is later than what "
                                "last changed or ended the stop, so risk's check saw a corporate action's adjusted "
                                "price and share count (ADR-018 rules 3 and 4; Juno's S11-P07 review round 4, R4-4)")

    def append(self, kind: str, record: Mapping[str, Any], *, now: dt.datetime | None = None) -> dict[str, Any]:
        """Write one record durably and return a copy with seq, prev_hash and hash. Act on it only after this
        returns."""
        if self._broken:
            raise LedgerCorrupt(f"{self.path.name}: an earlier write failed; new orders halt; reopen to verify")
        if self._lock is None:
            raise LedgerRefused(f"{self.path.name} is closed")
        if not _holds(self._lock):
            self._broken = True
            raise LedgerCorrupt(f"{self.path.name}: its .lock was deleted or replaced while this writer held it, so "
                                "another writer may be in; new orders halt (docs/runbooks/LEDGER_REPAIR.md step 5)")
        written_at = now or dt.datetime.now(dt.timezone.utc)
        if not isinstance(record, Mapping):
            raise LedgerRefused("a ledger record is a mapping of fields")
        for field in TIME_FIELDS:  # the contracts' own time fields are UTC datetimes, never text (should-fix 9)
            if field in record and not isinstance(record[field], dt.datetime):
                raise LedgerRefused(f"{kind} {field} must be a UTC datetime, not {type(record[field]).__name__}")
        if not isinstance(written_at, dt.datetime):
            raise LedgerRefused("now is a UTC datetime")
        # value safety first (floats, NaN, naive or non-UTC times, accounts in clear), then built-in values only,
        # exactly as a reopen reads them (must-fix 1): the journal's serializer too (F9)
        plain = stored(record)
        _safe(written_at)
        self._check(kind, record, plain, written_at)
        full = dict(plain)
        full.update(kind=kind, seq=len(self._records) + 1, prev_hash=self.head, written_at=_plain(written_at))
        full["hash"] = _digest(full)
        line = (_dumps(full) + "\n").encode("utf-8")
        created = not self.path.exists()
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                written = os.write(fd, line)
                if written != len(line):
                    raise LedgerCorrupt(f"{self.path.name}: short write; new orders halt")
                full_fsync(fd)
            finally:
                os.close(fd)
            if created:
                _fsync_dir(self.path.parent)
            _write_anchor(self.path, full["seq"], full["hash"])
        except BaseException:
            self._broken = True  # disk and memory may differ now: never append after a torn or unsynced line
            raise
        self._records.append(full)
        self._index(full)
        return copy.deepcopy(full)

    def approval(self, approval_id: str) -> dict[str, Any] | None:
        """A copy of the APPROVED or SHRUNK review recorded under ``approval_id``, or None when there is none, a veto
        revoked it, or its decision has a VETOED review and it is not an approval of the protective stop alone (round
        2 R2-1, round 3 R3-1): the lookup execution re-checks an approval with before an intent (review F8)."""
        found = self._approvals.get(approval_id)
        if found is None or approval_id in self._revoked or self._ended_by_veto(found):
            return None
        return copy.deepcopy(found)

    @property
    def mode(self) -> str | None:
        """The ledger's mode: the first record that names one, or the mode it was opened for (one file per mode)."""
        return self._mode

    def records(self, kind: str | None = None) -> Iterator[dict[str, Any]]:
        """Deep copies of the records, oldest first: editing them never changes the ledger (review F7)."""
        return (copy.deepcopy(r) for r in self._records if kind is None or r["kind"] == kind)

    def intent_used(self, intent_id: str) -> bool:
        return intent_id in self._intents
