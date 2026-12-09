"""The halt history in the mode's ledger, and the halt file checked against it (S14-P09; Juno's S12-P05 review P3-4;
Vera's S12-P07 finding F1, Juno's S12-P07 review P1-1; ADR-012: ambiguity fails closed).

**The record** (``halt_event``, ``velocity.halt_event.v2``, DATA_CONTRACTS §3): one per halt and one per release, as
the halt file holds it: the halt's id, trigger, policy, scope and sessions (``since``, ``through``), or the release's
last bound session (``after``) with the facts of the halt it ends (its ``trigger``, ``policy``, ``security_id`` and
``since``: Juno's S14-P09 review round 4, P2-1), so a release ends exactly one halt (a ``v1`` release, written before
then, names only its halt's id; it is still read); who made it (``by``:
``operator`` for the operator's kill command and release, ``velocity`` for Velocity's own halts, a resolver's name for
a resolved pending result); the operator's words or the evidence, passed through ``velocity.reporting.redact``; and
when the halt file recorded it (``known_at``). Two writers, each only after the halt file holds the record, so the
ledger never claims more than the file had:
- the operator's command tool (``scripts/velocity_kill.py``) after a fresh read of the file shows the command. The
  file is written first, and a ledger that cannot be written (the running engine holds it: one writer per file) never
  undoes or blocks it;
- risk (``velocity.risk.engine.Risk``) in PAPER, LIVE_READ_ONLY and LIVE, at each read of the halt state that reads
  the file whole, for every halt and release in it that the ledger does not hold yet: Velocity's own halts, the
  resolvers' releases, and a command the tool could not record while the engine ran (and, once, a release whose
  ``v1`` record names only its id: the ``v2`` record names its halt). A record the ledger refuses is tried again at the
  next read and alerts the operator once; it never stops a review (the halt file still binds). A write that fails
  breaks the ledger, and the run stops at its next ledger write, as for any ledger failure.

**The check** (F1): a halt file deleted, or put back from a copy older than a halt, reads as a new or older book, and
a restarted engine would forget the operator's kill and the total loss halt, which only the operator ends. At its
start risk reads what its ledger knows (``HaltHistory.read``): the halts named in every review's ``halt_state``, every
HALT ``halt_event`` and the halt every ``v2`` RELEASE names. A ``v2`` release ends the one halt whose facts it names;
a ``v1`` release names only an id, and counts only when one halt the ledger knows has that id. At every read of the halt
state, a halt the ledger knows that may still bind (its own last session, ``through``, is not past, and no recorded
release ended it before the session read) and that the file does not hold, by its id, trigger, policy, scope and
sessions, is a problem: every entry waits (``HALT_STATE_UNREADABLE``), exits and protective stops never do, until the
file holds it again (``docs/runbooks/KILL_COMMAND.md``). The problem names each such halt's trigger, policy and scope,
and, for one not yet released that cancels or sells, says that its own cancels and sales do not act meanwhile: the
operator cancels and sells in TWS by hand. A released one is named as such, with the last session it binds. A ledger
whose halt history cannot be read is a problem too, and so is one holding a release by a maker the halt table does not
allow for its halt (``releasers``; the ledger refuses to append one: Juno's S14-P09 round 5, R5-P3-2). DEV and
BACKTEST keep their halts in memory: no history, no check.

The trigger and policy values a ledger names are append-only (DATA_CONTRACTS §3 ``halt_event``): one removed or
renamed would make every older ledger's history unreadable, and every entry would wait for good.

This module reads no file and no clock: the records and the times are given to it.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any, Iterable, Mapping

from velocity.reporting.redact import redact
from velocity.risk.halts import (CANCELS, OPERATOR, RUNBOOK, TABLE, Halt, HaltState, Policy, Release, Trigger,
                                 _halt_ref, releasers)

EVENT_KIND = "halt_event"
EVENT_SCHEMA = "velocity.halt_event.v2"  # written; a v2 RELEASE names its halt's facts (round 4, P2-1)
V1_SCHEMA = "velocity.halt_event.v1"  # read only: its RELEASE names only the halt's id
HALT, RELEASE = "HALT", "RELEASE"
VELOCITY = "velocity"  # who made every halt but the operator's kill command
UTC = dt.timezone.utc
# a halt as the ledger names it: halt_id, trigger, policy, security_id (None: the whole account), since, through
Ref = tuple[str, str, str, str | None, str, str | None]


def ref_of(halt: Halt) -> Ref:
    """``halt`` as a review's ``halt_state`` names it (``velocity.risk.halts._halt_ref``), normalized as ``_ref``
    reads the ledger's, so the two compare field for field."""
    return _ref(_halt_ref(halt))


def _released(halt: Halt) -> Ref:
    """The halt a release of ``halt`` names: its id, ``trigger``, ``policy``, ``security_id`` and ``since``
    (``through`` None: only a halt with none is ever released, a daily halt never)."""
    return ref_of(halt)[:5] + (None,)


def _ends(item: Release, halt: Halt | None) -> Halt:
    if type(halt) is not Halt or halt.halt_id != item.halt_id:
        raise ValueError(f"a release is recorded with the facts of the halt it ends ({item.halt_id})")
    return halt


def event_key(item: Halt | Release, halt: Halt | None = None) -> tuple[Any, ...]:
    """What tells one ``halt_event`` from another: a halt by its ``Ref``; a release by the halt it ends (``halt``,
    the file's halt of its id, required), its last session and its maker. Two records with one key are the same halt
    or release."""
    if type(item) is Halt:
        return (HALT,) + ref_of(item)
    if type(item) is Release:
        return (RELEASE,) + _released(_ends(item, halt)) + (item.after.isoformat(), item.by)
    raise TypeError("a halt_event records a Halt or a Release")


def event_record(item: Halt | Release, *, mode: str, recorded_by: str, halt: Halt | None = None) -> dict[str, object]:
    """The ``halt_event`` record of one halt or release (DATA_CONTRACTS §3), its free text (the operator's words, the
    evidence and the halt's text) passed through ``velocity.reporting.redact``. ``recorded_by`` names the writer. A
    release names the facts of ``halt``, the halt it ends (the file's halt of its id; required), so it ends exactly
    that one (Juno's S14-P09 review round 4, P2-1)."""
    if type(item) is Halt:
        kill = item.trigger is Trigger.OPERATOR_KILL
        return {"schema": EVENT_SCHEMA, "event": HALT, "halt_id": item.halt_id, "mode": mode,
                "by": OPERATOR if kill else VELOCITY, "words": None if item.words is None else redact(item.words),
                "known_at": item.set_at.astimezone(UTC), "recorded_by": recorded_by, "trigger": item.trigger.value,
                "policy": item.policy.value, "security_id": item.security_id, "since": item.session,
                "through": item.through, "quantity": item.quantity, "text": redact(item.text)}
    if type(item) is Release:
        ended = _ends(item, halt)
        return {"schema": EVENT_SCHEMA, "event": RELEASE, "halt_id": item.halt_id, "mode": mode, "by": item.by,
                "words": redact(item.words), "known_at": item.at.astimezone(UTC), "recorded_by": recorded_by,
                "after": item.after, "trigger": ended.trigger.value, "policy": ended.policy.value,
                "security_id": ended.security_id, "since": ended.session}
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


def _scope(ref: Ref) -> str:
    return "the whole account" if ref[3] is None else ref[3]


def _described(ref: Ref, after: dt.date | None) -> str:
    """One lacking halt as the problem names it: its id, trigger, policy, scope and first session (P2-2), and, when a
    recorded release ends it (``after``), the last session it binds."""
    released = "" if after is None else f"; released, it binds through {after.isoformat()}"
    return f"{ref[0]} ({ref[1]}, {ref[2]} on {_scope(ref)} since {ref[4]}{released})"


def _acts(ref: Ref) -> bool:
    """Whether the halt cancels working entries or sells (``HaltState.cancelling``, ``selling``): a lacking one does
    neither until the file holds it again."""
    trigger, policy = Trigger(ref[1]), Policy(ref[2])
    return policy in CANCELS or TABLE[trigger].entries_cancelled or policy in (Policy.REDUCE, Policy.FLATTEN)


def _allowed(ref: Ref, by: str) -> None:
    """ValueError when the table does not let ``by`` release the halt ``ref`` names (``releasers``): such a release
    ends nothing, and the history it is in cannot be read (fail closed; Juno's S14-P09 round 5, R5-P3-2). The ledger
    refuses to append one; this guards a ledger written before it refused them."""
    allowed = releasers(Trigger(ref[1]))
    if allowed is not None and by not in allowed:
        raise ValueError(f"{ref[0]} is released by {by!r}, which the halt table does not allow for {ref[1]}")


@dataclass(frozen=True)
class HaltHistory:
    """What the mode's ledger knows of the halts at risk's start (module docstring): every halt it names (``halts``),
    the last session a recorded release lets each bind (``released``, by the halt's ``Ref``), the ``halt_event`` keys
    it holds (``recorded``), and ``problem`` when it cannot be read (fail closed: every entry waits)."""

    halts: tuple[Ref, ...] = ()
    released: Mapping[Ref, dt.date] = field(default_factory=lambda: MappingProxyType({}))
    recorded: frozenset[tuple[Any, ...]] = frozenset()
    problem: str | None = None

    @classmethod
    def read(cls, reviews: Iterable[Mapping[str, Any]], events: Iterable[Mapping[str, Any]]) -> "HaltHistory":
        """The history in ``reviews`` (``risk_review`` records: every ``halt_state`` counts, not only the newest, since
        a review made while the file lacked a halt no longer names it) and ``events`` (``halt_event`` records). A
        RELEASE that names its halt's facts ends that halt; one written before releases named them (an id only) is
        still read, and ends a halt only when one halt the ledger knows has its id. A release by a maker the table does
        not allow for the halt it ends (``releasers``) makes the history unreadable (round 5, R5-P3-2)."""
        refs: list[Ref] = []
        by_facts: dict[Ref, dt.date] = {}
        by_id: dict[str, dt.date] = {}
        v1_makers: dict[str, set[str]] = {}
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
                kind, schema = event.get("event"), event.get("schema")
                if schema not in (EVENT_SCHEMA, V1_SCHEMA):
                    raise ValueError(f"a halt_event's schema is {EVENT_SCHEMA} or {V1_SCHEMA}, not {schema!r}")
                if kind == HALT:
                    ref = _ref(event)
                    refs.append(ref)
                    recorded.add((HALT,) + ref)
                elif kind == RELEASE:
                    halt_id, after, by = event["halt_id"], _day(event["after"]), event["by"]
                    if not (isinstance(halt_id, str) and halt_id.strip() and isinstance(by, str)):
                        raise ValueError("a release names its halt and who made it")
                    if schema == EVENT_SCHEMA:  # it names the one halt it ends (P2-1); a fact missing raises
                        ref = _ref({**event, "through": None})
                        _allowed(ref, by)
                        refs.append(ref)  # the halt it ends is known, even if its own HALT record is missing
                        by_facts[ref] = max(after, by_facts.get(ref, after))  # the longer bind (tighter)
                        recorded.add((RELEASE,) + ref + (after.isoformat(), by))
                    else:  # v1: an id only (before P2-1)
                        by_id[halt_id] = max(after, by_id.get(halt_id, after))
                        v1_makers.setdefault(halt_id, set()).add(by)
                        recorded.add((RELEASE, halt_id, after.isoformat(), by))
                else:
                    raise ValueError(f"a halt_event is a {HALT} or a {RELEASE}, not {kind!r}")
            halts = tuple(dict.fromkeys(refs))
            ids = Counter(ref[0] for ref in halts)
            released: dict[Ref, dt.date] = {}
            for ref in halts:
                afters = [by_facts[ref]] if ref in by_facts else []
                # a release that names only an id: when two halts the ledger knows share it (an id an older file made
                # again after an older copy was put back), which one it ended is ambiguous, so it ends neither (fail
                # closed)
                if ref[0] in by_id and ids[ref[0]] == 1:
                    for by in sorted(v1_makers[ref[0]]):
                        _allowed(ref, by)
                    afters.append(by_id[ref[0]])
                if afters:
                    released[ref] = max(afters)  # two releases of one halt: the longer bind (tighter)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            return cls(problem=f"the ledger's halt history cannot be read ({type(exc).__name__}: {exc})")
        return cls(halts, MappingProxyType(released), frozenset(recorded))

    def missing(self, held: Iterable[Halt], session: dt.date) -> tuple[Ref, ...]:
        """The halts the ledger knows that may still bind ``session`` and that ``held`` (the halt file's halts) does
        not hold, by id, trigger, policy, scope and sessions: a halt under the same id with other facts is lacking
        too."""
        have = {ref_of(h) for h in held}
        out: list[Ref] = []
        for ref in self.halts:
            through = ref[5]
            if through is not None and dt.date.fromisoformat(through) < session:
                continue  # a daily halt of an earlier session: it binds no longer
            after = self.released.get(ref)
            if after is not None and after < session:
                continue  # a recorded release ended it before this session
            if ref not in have:
                out.append(ref)
        return tuple(out)

    def lacking(self, held: Iterable[Halt], session: dt.date) -> tuple[str, ...]:
        """The ids of ``missing``'s halts."""
        return tuple(ref[0] for ref in self.missing(held, session))

    def check(self, state: HaltState, held: Iterable[Halt]) -> HaltState:
        """``state`` with this history's problem, if any: a history that cannot be read, or halts the file lacks
        (``missing``), each named with its trigger, policy and scope. Every entry then waits
        (``HaltState.entry_vetoes``); exits and stops never do. A lacking halt's own cancels and sales do not act
        until the file holds it again, so for one not yet released that cancels or sells the problem tells the
        operator to act in TWS (Juno's S14-P09 review round 4, P2-2)."""
        found = [self.problem] if self.problem else []
        missing = self.missing(held, state.session)
        if missing:
            text = (f"the halt file lacks {len(missing)} halt(s) the ledger records as binding: "
                    f"{'; '.join(_described(ref, self.released.get(ref)) for ref in missing)}. It was deleted or put "
                    "back from an older copy")
            # a halt the operator or its resolver already released asks for no hand step (a released FLATTEN sells
            # nothing more): the advice is for one not yet released that cancels or sells
            if any(_acts(ref) and ref not in self.released for ref in missing):
                # a REDUCE sells once: its sale may have gone before the file lost it (round 5, R5-P3-3 (c))
                text += (". Their cancels and sales do not act until the file holds them: cancel Velocity's working "
                         "entries in TWS by hand now, and sell there what a FLATTEN or REDUCE among them would sell; "
                         f"a REDUCE sells once, so first check in TWS whether its sale already went ({RUNBOOK} §2)")
            found.append(f"{text}. Put back a copy that holds them ({RUNBOOK} §4)")
        if not found:
            return state
        return replace(state, problem="; ".join(([state.problem] if state.problem else []) + found))
