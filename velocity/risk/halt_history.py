"""The halt history in the mode's ledger, and the halt file checked against it (S14-P09; Juno's S12-P05 review P3-4;
Vera's S12-P07 finding F1, Juno's S12-P07 review P1-1; ADR-012: ambiguity fails closed).

**The record** (``halt_event``, ``velocity.halt_event.v1``, DATA_CONTRACTS §3): one per halt and one per release, as
the halt file holds it: the halt's id, trigger, policy, scope and sessions (``since``, ``through``), or the release's
last bound session (``after``); who made it (``by``: ``operator`` for the operator's kill command and release,
``velocity`` for Velocity's own halts, a resolver's name for a resolved pending result); the operator's words or the
evidence, passed through ``velocity.reporting.redact``; and when the halt file recorded it (``known_at``). Two writers,
each only after the halt file holds the record, so the ledger never claims more than the file had:
- the operator's command tool (``scripts/velocity_kill.py``) after a fresh read of the file shows the command. The
  file is written first, and a ledger that cannot be written (the running engine holds it: one writer per file) never
  undoes or blocks it;
- risk (``velocity.risk.engine.Risk``) in PAPER, LIVE_READ_ONLY and LIVE, at each read of the halt state that reads
  the file whole, for every halt and release in it that the ledger does not hold yet: Velocity's own halts, the
  resolvers' releases, and a command the tool could not record while the engine ran. A write that fails is retried at
  the next read and alerts the operator once; it never blocks a review (the halt file still binds).

**The check** (F1): a halt file deleted, or put back from a copy older than a halt, reads as a new or older book, and
a restarted engine would forget the operator's kill and the total loss halt, which only the operator ends. At its
start risk reads what its ledger knows (``HaltHistory.read``): the halts named in every review's ``halt_state`` and
every ``halt_event``; a release counts only when one halt the ledger knows has its id. At every read of the halt
state, a halt the ledger knows that may still bind (its own last session, ``through``, is not past, and no recorded
release ended it before the session read) and that the file does not hold, by its id, trigger, policy, scope and
sessions, is a problem: every entry waits (``HALT_STATE_UNREADABLE``), exits and protective stops never do, until the
file holds it again (``docs/runbooks/KILL_COMMAND.md``). A ledger whose halt history cannot be read is a problem too.
DEV and BACKTEST keep their halts in memory: no history, no check.

This module reads no file and no clock: the records and the times are given to it.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any, Iterable, Mapping

from velocity.reporting.redact import redact
from velocity.risk.halts import OPERATOR, RUNBOOK, Halt, HaltState, Policy, Release, Trigger, _halt_ref

EVENT_KIND = "halt_event"
EVENT_SCHEMA = "velocity.halt_event.v1"
HALT, RELEASE = "HALT", "RELEASE"
VELOCITY = "velocity"  # who made every halt but the operator's kill command
UTC = dt.timezone.utc
# a halt as the ledger names it: halt_id, trigger, policy, security_id (None: the whole account), since, through
Ref = tuple[str, str, str, str | None, str, str | None]


def ref_of(halt: Halt) -> Ref:
    """``halt`` as a review's ``halt_state`` names it (``velocity.risk.halts._halt_ref``), normalized as ``_ref``
    reads the ledger's, so the two compare field for field."""
    return _ref(_halt_ref(halt))


def event_key(item: Halt | Release) -> tuple[Any, ...]:
    """What tells one ``halt_event`` from another: a halt by its ``Ref``, a release by its halt, last session and
    maker. Two records with one key are the same halt or release."""
    if type(item) is Halt:
        return (HALT,) + ref_of(item)
    if type(item) is Release:
        return (RELEASE, item.halt_id, item.after.isoformat(), item.by)
    raise TypeError("a halt_event records a Halt or a Release")


def event_record(item: Halt | Release, *, mode: str, recorded_by: str) -> dict[str, object]:
    """The ``halt_event`` record of one halt or release (DATA_CONTRACTS §3), its free text (the operator's words, the
    evidence and the halt's text) passed through ``velocity.reporting.redact``. ``recorded_by`` names the writer."""
    if type(item) is Halt:
        kill = item.trigger is Trigger.OPERATOR_KILL
        return {"schema": EVENT_SCHEMA, "event": HALT, "halt_id": item.halt_id, "mode": mode,
                "by": OPERATOR if kill else VELOCITY, "words": None if item.words is None else redact(item.words),
                "known_at": item.set_at.astimezone(UTC), "recorded_by": recorded_by, "trigger": item.trigger.value,
                "policy": item.policy.value, "security_id": item.security_id, "since": item.session,
                "through": item.through, "quantity": item.quantity, "text": redact(item.text)}
    if type(item) is Release:
        return {"schema": EVENT_SCHEMA, "event": RELEASE, "halt_id": item.halt_id, "mode": mode, "by": item.by,
                "words": redact(item.words), "known_at": item.at.astimezone(UTC), "recorded_by": recorded_by,
                "after": item.after}
    raise TypeError("a halt_event records a Halt or a Release")


def _day(value: Any) -> dt.date:
    """A session as the ledger stores it (ISO text), or as a ledger double keeps it (a date)."""
    if type(value) is dt.date:
        return value
    if not isinstance(value, str):
        raise ValueError(f"a session is an ISO date, not {type(value).__name__}")
    return dt.date.fromisoformat(value)


def _ref(named: Any) -> Ref:
    """A halt the ledger names (a ``halt_state`` entry or a HALT ``halt_event``); ValueError when it is malformed."""
    if not isinstance(named, Mapping):
        raise ValueError("a halt is named by a mapping of its fields")
    halt_id, trigger, policy, security_id = (named["halt_id"], named["trigger"], named["policy"],
                                             named["security_id"])
    if not (isinstance(halt_id, str) and halt_id.strip()):
        raise ValueError("a halt is named by its id")
    if security_id is not None and not (isinstance(security_id, str) and security_id.strip()):
        raise ValueError(f"{halt_id}: its security_id is text, or null for the whole account")
    through = None if named["through"] is None else _day(named["through"]).isoformat()
    # a trigger or a policy the table does not know raises ValueError: the history is unreadable
    return (halt_id, Trigger(trigger).value, Policy(policy).value, security_id, _day(named["since"]).isoformat(),
            through)


@dataclass(frozen=True)
class HaltHistory:
    """What the mode's ledger knows of the halts at risk's start (module docstring): every halt it names (``halts``),
    the last session a recorded release lets each bind (``released``; none for an id two of its halts share), the
    ``halt_event`` keys it holds (``recorded``), and ``problem`` when it cannot be read (fail closed: every entry
    waits)."""

    halts: tuple[Ref, ...] = ()
    released: Mapping[str, dt.date] = field(default_factory=lambda: MappingProxyType({}))
    recorded: frozenset[tuple[Any, ...]] = frozenset()
    problem: str | None = None

    @classmethod
    def read(cls, reviews: Iterable[Mapping[str, Any]], events: Iterable[Mapping[str, Any]]) -> "HaltHistory":
        """The history in ``reviews`` (``risk_review`` records: every ``halt_state`` counts, not only the newest, since
        a review made while the file lacked a halt no longer names it) and ``events`` (``halt_event`` records)."""
        refs: list[Ref] = []
        released: dict[str, dt.date] = {}
        recorded: set[tuple[Any, ...]] = set()
        try:
            for review in reviews:
                state = review.get("halt_state")
                if state is None:
                    continue  # a review decided before any halt state was read (STALE_SESSION)
                if not isinstance(state, Mapping) or not isinstance(state.get("halts"), list):
                    raise ValueError("a review's halt_state names no list of halts")
                refs.extend(_ref(h) for h in state["halts"])
            for event in events:
                kind = event.get("event")
                if kind == HALT:
                    ref = _ref(event)
                    refs.append(ref)
                    recorded.add((HALT,) + ref)
                elif kind == RELEASE:
                    halt_id, after, by = event["halt_id"], _day(event["after"]), event["by"]
                    if not (isinstance(halt_id, str) and halt_id.strip() and isinstance(by, str)):
                        raise ValueError("a release names its halt and who made it")
                    released[halt_id] = max(after, released.get(halt_id, after))  # the longer bind (tighter)
                    recorded.add((RELEASE, halt_id, after.isoformat(), by))
                else:
                    raise ValueError(f"a halt_event is a {HALT} or a {RELEASE}, not {kind!r}")
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            return cls(problem=f"the ledger's halt history cannot be read ({type(exc).__name__}: {exc})")
        halts = tuple(dict.fromkeys(refs))
        ids = [ref[0] for ref in halts]
        # a release names only its halt's id: when two halts the ledger knows share it (an id the file reused after an
        # older copy was put back), which one it ended is ambiguous, so it ends neither (fail closed)
        shared = {halt_id for halt_id in ids if ids.count(halt_id) > 1}
        clear = {halt_id: after for halt_id, after in released.items() if halt_id not in shared}
        return cls(halts, MappingProxyType(clear), frozenset(recorded))

    def lacking(self, held: Iterable[Halt], session: dt.date) -> tuple[str, ...]:
        """The ids of the halts the ledger knows that may still bind ``session`` and that ``held`` (the halt file's
        halts) does not hold, by id, trigger, policy, scope and sessions: a halt under the same id with other facts
        (an id reused after an older copy was put back) is lacking too."""
        have = {ref_of(h) for h in held}
        out: list[str] = []
        for ref in self.halts:
            halt_id, through = ref[0], ref[5]
            if through is not None and dt.date.fromisoformat(through) < session:
                continue  # a daily halt of an earlier session: it binds no longer
            after = self.released.get(halt_id)
            if after is not None and after < session:
                continue  # a recorded release ended it before this session
            if ref not in have:
                out.append(halt_id)
        return tuple(out)

    def check(self, state: HaltState, held: Iterable[Halt]) -> HaltState:
        """``state`` with this history's problem, if any: a history that cannot be read, or halts the file lacks
        (``lacking``). Every entry then waits (``HaltState.entry_vetoes``); exits and stops never do."""
        found = [self.problem] if self.problem else []
        lacking = self.lacking(held, state.session)
        if lacking:
            found.append(f"the halt file lacks {len(lacking)} halt(s) the ledger records as binding "
                         f"({', '.join(lacking)}): it was deleted or put back from an older copy. Put back a copy "
                         f"that holds them ({RUNBOOK})")
        if not found:
            return state
        return replace(state, problem="; ".join(([state.problem] if state.problem else []) + found))
