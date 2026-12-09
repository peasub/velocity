"""S14-P09: the halt history in the ledger (Juno's S12-P05 review P3-4) and the halt file checked against it at every
read (Vera's S12-P07 finding F1; Juno's S12-P07 review P1-1; ADR-012: ambiguity fails closed).

- **The record** (``halt_event``, ``velocity.halt_event.v2``, DATA_CONTRACTS §3): the ledger refuses a malformed one,
  and risk records each halt and release the halt file holds once, only after the file holds it, never blocking a
  review when the ledger does not take it.
- **The check:** a halt the ledger knows that may still bind and that the file does not hold (a file deleted or put
  back from an older copy) vetoes every entry (``HALT_STATE_UNREADABLE``); exits are still approved. A halt the ledger
  records as released, or a daily halt of an earlier session, does not.
- **Juno's round 4** (``docs/reviews/S14-P09_REVIEW_2026-12-04.md``): ids unique beyond the file and releases that
  name their halt's facts (P2-1), the problem naming each lacking halt and the TWS steps (P2-2), halts known only from
  ``halt_event``s (P2-4), the history alert urgent (P3-2), trigger and policy values append-only (P3-3).
- **Juno's round 5** (``docs/reviews/S14-P09_REVIEW_2026-12-05.md``): a pending result registered again has the
  ledger's facts only with the execution's own time (R5-P3-1); a release by a maker the halt table forbids is refused
  by the ledger and ends nothing in the history (R5-P3-2); a REDUCE sells once (R5-P3-3 (c)); a ``v1`` and a ``v2``
  release of one halt keep the longer bind (R5-P3-4, mutant N9).

The command tool's half (it writes the record after the file) is in ``test_kill_command_s14p09.py``. All account ids
are obvious fakes. Nothing connects to anything, and no order is placed, changed or cancelled.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from pathlib import Path
from typing import Any, Iterator, Mapping

import pytest

from test_halts_s12p05 import NEXT, PREV, FlakyFile, close, stop_order
from test_risk_engine import (AAA, BBB, CAL, DAY, LIVE_LIMITS, PAPER_ACCOUNT, PAPER_LIMITS, Account, Fixed,
                              MemoryOutbox, buy, clock_at, codes, flat, risk, sell)
from test_risk_s12p07 import approved_reviews, exit_of, live
from velocity.ledger import AppendLog, LedgerRefused, stored
from velocity.ledger.halt_file import HaltFile
from velocity.ledger.log import HALT_POLICIES, HALT_RELEASERS, HALT_TRIGGERS
from velocity.reporting.redact import redact
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.halt_history import (EVENT_KIND, EVENT_SCHEMA, V1_SCHEMA, HaltHistory, event_key, event_record,
                                        ref_of)
from velocity.risk.halts import (NAME, RESOLVERS, TABLE, Ends, Halt, HaltBook, HaltState, Policy, Release, Resolution,
                                 Trigger, _Book, _refused, halt_stamp, releasers)

HOUR = dt.timedelta(hours=1)
AFTER = CAL.next_session(NEXT)  # the session after NEXT
FAKE = "DU0000077"  # an obvious fake paper account id, typed into the operator's words


def kill_of(session: dt.date = DAY, *, policy: Policy = Policy.STOP_ENTRIES, words: str = "the operator: stop",
            halt_id: str | None = None, security_id: str | None = None, quantity: int | None = None) -> Halt:
    return Halt(halt_id or f"OPERATOR_KILL-{session}-1", Trigger.OPERATOR_KILL, policy, session,
                "the operator's kill command", close(session), security_id=security_id, quantity=quantity,
                words=words)


def daily_of(session: dt.date = DAY) -> Halt:
    return Halt(f"DAILY_LOSS-{session}", Trigger.DAILY_LOSS, Policy.STOP_ENTRIES, session, "lost 16 USD",
                close(session), through=session)


def events(log: Any) -> list[tuple[str, str]]:
    return [(e["event"], e["halt_id"]) for e in log.records(EVENT_KIND)]


# =========================================================================== the record and the ledger's contract


def test_the_ledgers_trigger_and_policy_names_are_the_tables() -> None:
    assert HALT_TRIGGERS == tuple(t.value for t in Trigger) and HALT_POLICIES == tuple(p.value for p in Policy)


def test_a_halt_and_a_release_are_recorded_and_read_back_with_who_the_words_and_when(tmp_path: Path) -> None:
    """One HALT and one RELEASE, as the halt file holds them: who (the operator), the operator's words with the fake
    account id masked by ``velocity.reporting.redact``, and when (``known_at``, UTC); sessions stored as dates."""
    kill = kill_of(words=f"stop now, account {FAKE}")
    release = Release(kill.halt_id, NEXT, "operator", f"resume {FAKE}", close(NEXT) + HOUR)
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="LIVE") as log:
        for item in (kill, release):
            log.append(EVENT_KIND, event_record(item, mode="LIVE", recorded_by="test", halt=kill))
        halt, freed = log.records(EVENT_KIND)
    assert FAKE not in str(halt) + str(freed) and "DU*****77" in halt["words"] and "DU*****77" in freed["words"]
    assert {k: halt[k] for k in ("schema", "event", "by", "trigger", "policy", "since", "through", "known_at")} == {
        "schema": EVENT_SCHEMA, "event": "HALT", "by": "operator", "trigger": "OPERATOR_KILL", "policy": "STOP_ENTRIES",
        "since": DAY.isoformat(), "through": None, "known_at": close(DAY).isoformat()}
    assert (freed["event"], freed["after"], freed["by"], freed["recorded_by"]) == ("RELEASE", NEXT.isoformat(),
                                                                                   "operator", "test")
    # round 4, P2-1: a release names the facts of the halt it ends, so it ends exactly that one
    assert {k: freed[k] for k in ("trigger", "policy", "security_id", "since")} == {
        "trigger": "OPERATOR_KILL", "policy": "STOP_ENTRIES", "security_id": None, "since": DAY.isoformat()}


def test_a_release_is_recorded_only_with_the_halt_it_ends() -> None:
    """Round 4, P2-1: no release record without its halt's facts, and never with another halt's."""
    kill = kill_of()
    release = Release(kill.halt_id, NEXT, "operator", "resume", close(NEXT))
    for halt in (None, kill_of(halt_id="OPERATOR_KILL-other")):
        with pytest.raises(ValueError, match="facts of the halt it ends"):
            event_record(release, mode="LIVE", recorded_by="test", halt=halt)
        with pytest.raises(ValueError, match="facts of the halt it ends"):
            event_key(release, halt)
    velocity_own = event_record(daily_of(), mode="LIVE", recorded_by="test")
    assert (velocity_own["by"], velocity_own["words"], velocity_own["through"]) == ("velocity", None, DAY)


_DROP = object()  # a field to leave out


def _valid(**change: Any) -> dict[str, Any]:
    record = event_record(kill_of(), mode="LIVE", recorded_by="test")
    record.update(change)
    return {k: v for k, v in record.items() if v is not _DROP}


REFUSED = [
    ("schema", {"schema": "velocity.halt_event.v0"}, "schema"),
    ("v1, whose release named no facts", {"schema": V1_SCHEMA}, "schema"),
    ("an event that is neither", {"event": "PAUSE"}, "HALT or a RELEASE"),
    ("no halt id", {"halt_id": " "}, "non-blank"),
    ("no maker", {"by": ""}, "non-blank"),
    ("no writer", {"recorded_by": None}, "non-blank"),
    ("blank words", {"words": "  "}, "words"),
    ("a trigger no table knows", {"trigger": "PANIC"}, "trigger"),
    ("a policy no table knows", {"policy": "SELL_ALL"}, "policy"),
    ("a session as text", {"since": DAY.isoformat()}, "since"),
    ("a daily halt ending before it begins", {"through": PREV}, "since"),
    ("a time as text", {"known_at": close(DAY).isoformat()}, "known_at"),
    ("a time with no zone", {"known_at": close(DAY).replace(tzinfo=None)}, "timezone"),
    ("a blank security", {"security_id": " "}, "security_id"),
    ("a kill's quantity without a REDUCE", {"quantity": 3}, "REDUCE"),
    ("a REDUCE without its quantity", {"policy": "REDUCE", "security_id": AAA}, "REDUCE"),
    ("a REDUCE of no share", {"policy": "REDUCE", "security_id": AAA, "quantity": 0}, "REDUCE"),
    ("no text", {"text": ""}, "text"),
    ("a missing field", {"text": _DROP}, "missing text"),
    ("the operator's kill as Velocity's", {"by": "velocity"}, "operator"),
    ("the operator's kill without words", {"words": None}, "operator"),
    ("Velocity's halt as the operator's", {"trigger": "DAILY_LOSS", "words": None, "through": DAY}, "operator"),
    ("Velocity's halt with words", {"trigger": "DAILY_LOSS", "by": "velocity", "through": DAY}, "operator"),
    ("an account id in clear", {"words": f"stop {FAKE}"}, "account number"),
    ("another mode", {"mode": "PAPER"}, "LIVE ledger"),
]


@pytest.mark.parametrize("change, match", [(c, m) for _, c, m in REFUSED], ids=[i for i, _, _ in REFUSED])
def test_the_ledger_refuses_a_malformed_halt_event(tmp_path: Path, change: dict[str, Any], match: str) -> None:
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="LIVE") as log:
        log.append(EVENT_KIND, _valid())  # the record the mutation starts from is taken
        with pytest.raises(LedgerRefused, match=match):
            log.append(EVENT_KIND, _valid(**change))
        assert len(list(log.records(EVENT_KIND))) == 1


TOTAL = Halt("TOTAL_LOSS-x", Trigger.TOTAL_LOSS, Policy.STOP_ENTRIES, DAY, "lost 51 USD", close(DAY))
RELEASE_REFUSED = [({"after": NEXT.isoformat()}, "after"), ({"words": None}, "words"), ({"after": _DROP}, "missing"),
                   ({"after": PREV}, "no earlier than its since"),
                   # round 4, P2-1: a new release names its halt's facts, each well formed
                   ({"trigger": _DROP}, "missing trigger"), ({"since": _DROP}, "missing since"),
                   ({"security_id": _DROP}, "missing security_id"), ({"policy": "SELL_ALL"}, "policy"),
                   ({"trigger": "PANIC"}, "trigger"), ({"since": DAY.isoformat()}, "since"),
                   ({"security_id": " "}, "security_id")]


@pytest.mark.parametrize("change, match", RELEASE_REFUSED)
def test_the_ledger_refuses_a_release_without_its_last_session_its_words_or_its_halts_facts(
        tmp_path: Path, change: dict[str, Any], match: str) -> None:
    record = event_record(Release(TOTAL.halt_id, NEXT, "operator", "resume", close(NEXT)), mode="LIVE",
                          recorded_by="test", halt=TOTAL)
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="LIVE") as log:
        log.append(EVENT_KIND, record)  # the record the mutation starts from is taken
        record.update(change)
        with pytest.raises(LedgerRefused, match=match):
            log.append(EVENT_KIND, {k: v for k, v in record.items() if v is not _DROP})


def test_the_ledger_takes_every_well_formed_shape(tmp_path: Path) -> None:
    """A per-stock REDUCE, a daily halt, and a pending result's release by its resolver, with its evidence."""
    pending = Halt("UNKNOWN_RESULT-e1", Trigger.UNKNOWN_RESULT, Policy.STOP_ENTRIES, DAY, "costs unknown", close(DAY))
    shapes = [kill_of(policy=Policy.REDUCE, security_id=AAA, quantity=3), daily_of(),
              Release(pending.halt_id, DAY, "commissionReport", "commission 1.00 USD", close(DAY) + HOUR)]
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="PAPER") as log:
        for item in shapes:
            log.append(EVENT_KIND, event_record(item, mode="PAPER", recorded_by="test", halt=pending))
        assert len(list(log.records(EVENT_KIND))) == 3


def test_the_trigger_and_policy_values_a_ledger_names_are_append_only() -> None:
    """Round 4, P3-3: every value an older ledger may name stays readable. One removed or renamed would make every
    older ledger's halt history unreadable (``HaltHistory.read``), and every entry would wait for good. Add values;
    never remove or rename these."""
    v1_triggers = {"DAILY_LOSS", "TOTAL_LOSS", "UNKNOWN_RESULT", "RECONCILIATION_MISMATCH", "UNEXPLAINED_QTY",
                   "CONNECTION_LOST", "STALE_INPUT", "KNOWN_QTY_DIFF", "PRICE_BREACH", "OPERATOR_KILL"}
    v1_policies = {"STOP_ENTRIES", "CANCEL_PENDING_ENTRIES", "REDUCE", "FLATTEN"}
    assert v1_triggers <= {t.value for t in Trigger} and v1_policies <= {p.value for p in Policy}


MAKERS = ("operator", "velocity", "reconciliation", "reconnect", "commissionReport", "flex")


def halt_for(trigger: Trigger) -> Halt:
    """One well-formed halt of ``trigger``, as the table shapes it."""
    row = TABLE[trigger]
    policy = row.policy or Policy.STOP_ENTRIES
    reduce = policy is Policy.REDUCE
    return Halt(f"{trigger.value}-x", trigger, policy, DAY, "a test halt", close(DAY),
                through=DAY if row.ends is Ends.SESSION else None,
                security_id=AAA if row.scope == NAME or reduce else None, quantity=3 if reduce else None,
                words="the operator: stop" if row.policy is None else None)


def test_who_may_release_each_halt_is_the_tables_rule_and_the_ledger_keeps_a_copy() -> None:
    """Round 5, R5-P3-2: a daily halt never; a total halt and a kill only the operator; a lost connection only the
    reconciliation; a pending result only a resolver; the rest any maker with evidence. ``releasers`` agrees with what
    the halt file refuses (``_refused``) for every trigger and maker, and the ledger's copy equals it (the ledger does
    not import the risk engine, as ``HALT_TRIGGERS`` is kept)."""
    expected = {"DAILY_LOSS": frozenset(), "TOTAL_LOSS": {"operator"}, "OPERATOR_KILL": {"operator"},
                "CONNECTION_LOST": {"reconciliation"}, "UNKNOWN_RESULT": set(RESOLVERS)}
    assert {t.value: releasers(t) for t in Trigger} == {t.value: expected.get(t.value) for t in Trigger}
    assert dict(HALT_RELEASERS) == {t.value: releasers(t) for t in Trigger}
    for trigger in Trigger:
        halt, allowed = halt_for(trigger), releasers(trigger)
        for by in MAKERS:
            resolved = (Resolution("x", D("-1"), by, "commission 1.00 USD", close(DAY)),) if (
                trigger is Trigger.UNKNOWN_RESULT and by in RESOLVERS) else ()
            book = _Book(halts=(halt,), releases=(Release(halt.halt_id, NEXT, by, "evidence", close(NEXT)),),
                         resolutions=resolved)
            assert bool(_refused(book, None)) == (allowed is not None and by not in allowed), (trigger, by)


def test_the_ledger_refuses_a_release_by_a_maker_the_halt_table_forbids(tmp_path: Path) -> None:
    """Round 5, R5-P3-2 (Juno's X1): the ledger took a TOTAL_LOSS release by ``velocity``, a DAILY_LOSS release and a
    CONNECTION_LOST release by ``operator``, which the history then read as ends. Now it refuses every release whose
    maker the table forbids for the trigger it names, and takes every other."""
    taken = 0
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="LIVE") as log:
        for trigger in Trigger:
            halt, allowed = halt_for(trigger), releasers(trigger)
            for by in MAKERS:
                record = event_record(Release(halt.halt_id, NEXT, by, "evidence", close(NEXT)), mode="LIVE",
                                      recorded_by="test", halt=halt)
                if allowed is not None and by not in allowed:
                    named = " or ".join(sorted(allowed)) or "nobody"
                    with pytest.raises(LedgerRefused, match=f"{trigger.value} halt is released only by {named}"):
                        log.append(EVENT_KIND, record)
                else:
                    log.append(EVENT_KIND, record)
                    taken += 1
        # five rows any maker may release; one maker each for TOTAL_LOSS, OPERATOR_KILL and CONNECTION_LOST; the
        # resolvers for UNKNOWN_RESULT; nobody for DAILY_LOSS
        assert len(list(log.records(EVENT_KIND))) == taken == 5 * len(MAKERS) + 3 + len(RESOLVERS)


# =========================================================================== the history and its check (pure)


def review_with(*halts: Halt, session: dt.date = DAY) -> dict[str, Any]:
    state = HaltState(session, tuple(halts))
    return {"kind": "risk_review", "halt_state": {**state.as_record(), "money": "test"}}


def plain(record: Mapping[str, Any]) -> dict[str, Any]:
    """A record as the ledger reads it back (dates and times as ISO text)."""
    return stored(record)


def test_every_reviews_halt_state_counts_not_only_the_newest() -> None:
    """A review made while the file lacked a halt names only the file's halts (here none): the halt an older review
    named is still known (Juno-style probe in /code-review: a second restart must not forget it)."""
    old, new = kill_of(halt_id="OPERATOR_KILL-a"), kill_of(halt_id="OPERATOR_KILL-b")
    reviews = [plain(review_with(old)), plain(review_with(new)), plain(review_with()),
               {"kind": "risk_review", "halt_state": None}]
    history = HaltHistory.read(reviews, [])
    assert history.problem is None and [r[0] for r in history.halts] == ["OPERATOR_KILL-a", "OPERATOR_KILL-b"]


def as_v1(record: Mapping[str, Any]) -> dict[str, Any]:
    """A RELEASE record as ``v1`` wrote it, before round 4's P2-1: by its halt's id only."""
    return {**{k: v for k, v in record.items() if k not in ("trigger", "policy", "security_id", "since")},
            "schema": V1_SCHEMA}


def released_by(halt: Halt, after: dt.date, *, facts: bool = True) -> dict[str, Any]:
    """The RELEASE ``halt_event`` of ``halt`` as the ledger reads it back: naming the halt's facts (``v2``; round 4,
    P2-1), or with ``facts=False`` as a ``v1`` release, appended before then, named it: by its id only."""
    record = plain(event_record(Release(halt.halt_id, after, "operator", "go", close(after)), mode="LIVE",
                                recorded_by="test", halt=halt))
    return record if facts else as_v1(record)


def test_an_older_release_naming_only_an_id_two_known_halts_share_ends_neither() -> None:
    """A ledger written before round 4's P2-1 stays readable: its release names only an id, so it ends a halt only
    when one halt the ledger knows has that id."""
    lost, reused = kill_of(PREV, policy=Policy.FLATTEN), kill_of(PREV)
    history = HaltHistory.read([plain(review_with(lost)), plain(review_with(reused))],
                               [released_by(reused, DAY, facts=False)])
    assert history.problem is None and history.released == {} and history.lacking([reused], NEXT) == (lost.halt_id,)
    alone = HaltHistory.read([plain(review_with(reused))], [released_by(reused, DAY, facts=False)])
    assert alone.released == {ref_of(reused): DAY} and alone.lacking([], NEXT) == ()


def test_a_release_naming_its_halts_facts_ends_that_halt_only_even_under_a_shared_id() -> None:
    """Round 4, P2-1: the operator releases runbook step 6's kill, which (made at the lost FLATTEN's instant) shares its
    id. The release ends step 6's kill only: the FLATTEN is still required, and once a copy that holds it is back,
    nothing lacks, so its own release can end it (before, every file lacked one of them for ever: Juno's probe A)."""
    lost, step6 = kill_of(PREV, policy=Policy.FLATTEN), kill_of(PREV, policy=Policy.CANCEL_PENDING_ENTRIES)
    assert lost.halt_id == step6.halt_id
    history = HaltHistory.read([plain(review_with(lost)), plain(review_with(step6))], [released_by(step6, DAY)])
    assert history.released == {ref_of(step6): DAY}
    assert history.lacking([step6], NEXT) == (lost.halt_id,) and history.lacking([lost], NEXT) == ()
    assert history.lacking([lost], DAY) == (step6.halt_id,)  # step 6's kill binds DAY, the session it was released in
    ended = HaltHistory.read([plain(review_with(lost)), plain(review_with(step6))],
                             [released_by(step6, DAY), released_by(lost, NEXT)])
    assert ended.lacking([], AFTER) == ()


def test_a_release_names_its_halt_so_the_halt_is_known_even_without_its_own_record() -> None:
    """A release proves its halt bound through ``after``: a file that lacks it before then is a problem (tighter)."""
    kill = kill_of(PREV)
    history = HaltHistory.read([], [released_by(kill, DAY)])
    assert history.lacking([], DAY) == (kill.halt_id,) and history.lacking([], NEXT) == ()


def test_lacking_names_only_halts_that_may_still_bind_and_that_the_file_does_not_hold() -> None:
    kill, daily = kill_of(PREV), daily_of(DAY)
    released = kill_of(PREV, halt_id="OPERATOR_KILL-r")
    history = HaltHistory.read([plain(review_with(kill, daily, released))], [released_by(released, DAY)])
    assert history.lacking([kill, daily, released], DAY) == ()
    assert history.lacking([kill, daily], DAY) == (released.halt_id,)  # its release lets it bind DAY too
    assert history.lacking([], DAY) == (kill.halt_id, daily.halt_id, released.halt_id)
    assert history.lacking([], NEXT) == (kill.halt_id,)  # the daily halt and the released kill end before NEXT
    other = kill_of(PREV, policy=Policy.FLATTEN)  # the same id, other facts: no stand-in
    assert other.halt_id == kill.halt_id and history.lacking([other], NEXT) == (kill.halt_id,)
    elsewhere = kill_of(PREV, security_id=AAA)
    assert history.lacking([elsewhere], NEXT) == (kill.halt_id,)


@pytest.mark.parametrize("facts", [True, False], ids=["naming its facts", "an id only (before P2-1)"])
def test_two_releases_recorded_for_one_halt_keep_the_longer_bind(facts: bool) -> None:
    """One halt released twice in the ledger: the later last session counts (tighter), so the halt is still required
    on NEXT."""
    kill = kill_of(PREV)
    history = HaltHistory.read([plain(review_with(kill))], [released_by(kill, day, facts=facts) for day in (NEXT, DAY)])
    assert history.released[ref_of(kill)] == NEXT and history.lacking([], NEXT) == (kill.halt_id,)


@pytest.mark.parametrize("v2_after, v1_after", [(DAY, NEXT), (NEXT, DAY)], ids=["the v1 later", "the v2 later"])
def test_a_v1_and_a_v2_release_of_one_halt_keep_the_longer_bind(v2_after: dt.date, v1_after: dt.date) -> None:
    """Round 5, R5-P3-4 (mutant N9, ``max`` to ``min``): one halt released once by a ``v1`` record (its id only, the
    one halt the ledger knows under it) and once by a ``v2`` record naming its facts, with different last sessions.
    Whichever is later counts, so the halt is still required on NEXT and ends before AFTER."""
    kill = kill_of(PREV)
    history = HaltHistory.read([plain(review_with(kill))],
                               [released_by(kill, v2_after), released_by(kill, v1_after, facts=False)])
    assert history.problem is None and history.released == {ref_of(kill): NEXT}
    assert history.lacking([], NEXT) == (kill.halt_id,) and history.lacking([], AFTER) == ()


def released_as(halt: Halt, by: str, *, facts: bool = True) -> dict[str, Any]:
    """``halt``'s RELEASE record, ending NEXT, by ``by``, as the ledger would read it back if it had taken it."""
    record = plain(event_record(Release(halt.halt_id, NEXT, by, "evidence", close(NEXT)), mode="LIVE",
                                recorded_by="test", halt=halt))
    return record if facts else as_v1(record)


@pytest.mark.parametrize("facts", [True, False], ids=["naming its facts", "an id only (before P2-1)"])
def test_a_release_by_a_maker_the_halt_table_forbids_ends_nothing_and_the_history_is_a_problem(facts: bool) -> None:
    """Round 5, R5-P3-2 (Juno's X2): a TOTAL_LOSS release by ``velocity`` in the ledger (one written before the ledger
    refused it) no longer ends the total halt once NEXT has passed: the history cannot be read, so every entry waits
    (fail closed; exits never wait on the halt state)."""
    total = halt_for(Trigger.TOTAL_LOSS)
    history = HaltHistory.read([plain(review_with(total))], [released_as(total, "velocity", facts=facts)])
    assert history.problem and "cannot be read" in history.problem and "does not allow for TOTAL_LOSS" in \
        history.problem and history.released == {}
    state = history.check(HaltState(AFTER, ()), [])
    assert [r.code for r in state.entry_vetoes(AAA)] == ["HALT_STATE_UNREADABLE"]
    fine = HaltHistory.read([plain(review_with(total))], [released_as(total, "operator", facts=facts)])
    assert fine.problem is None and fine.lacking([], AFTER) == ()


def test_an_id_only_release_two_known_halts_share_ends_neither_whoever_made_it() -> None:
    """A ``v1`` release of an id two known halts share ends neither (it is ambiguous), so its maker is not checked
    against either: the lost one stays lacking, which already fails closed."""
    lost, reused = kill_of(PREV, policy=Policy.FLATTEN), kill_of(PREV)
    history = HaltHistory.read([plain(review_with(lost)), plain(review_with(reused))],
                               [released_as(reused, "velocity", facts=False)])
    assert history.problem is None and history.released == {} and history.lacking([reused], NEXT) == (lost.halt_id,)


V2 = {"schema": EVENT_SCHEMA}


@pytest.mark.parametrize("reviews, recorded", [
    ([{"halt_state": {"halts": "OPERATOR_KILL-1"}}], []),
    ([{"halt_state": {"halts": [{"halt_id": "X-1", "trigger": "PANIC", "policy": "STOP_ENTRIES",
                                  "security_id": None, "since": "2026-09-04", "through": None}]}}], []),
    ([{"halt_state": {"halts": [{"halt_id": "X-1", "trigger": "STALE_INPUT", "policy": "STOP_ENTRIES",
                                  "security_id": None, "since": "4 Sept", "through": None}]}}], []),
    ([], [{**V2, "event": "PAUSE", "halt_id": "X-1"}]),
    ([], [{**V2, "event": "RELEASE", "halt_id": "X-1", "by": "operator"}]),
    ([], [{**V2, "event": "RELEASE", "halt_id": "X-1", "by": "operator", "after": "2026-09-04"}]),
    ([], [{**V2, "event": "RELEASE", "halt_id": "X-1", "by": "operator", "after": "2026-09-04",
           "since": "2026-09-04"}]),
    ([], [{**V2, "event": "RELEASE", "halt_id": "X-1", "by": "operator", "after": "2026-09-04", "since": "2026-09-04",
           "trigger": "OPERATOR_KILL", "policy": "SELL_ALL", "security_id": None}]),
    ([], [{"schema": "velocity.halt_event.v0", "event": "RELEASE", "halt_id": "X-1", "by": "operator",
           "after": "2026-09-04"}]),
    ([], [{"event": "RELEASE", "halt_id": "X-1", "by": "operator", "after": "2026-09-04"}]),
], ids=["halts not a list", "an unknown trigger", "a session not a date", "an unknown event", "a release, no after",
        "a v2 release naming none of its halt's facts", "a v2 release with part of its halt's facts",
        "a release naming a policy no table knows", "a schema no reader knows", "no schema"])
def test_a_history_that_cannot_be_read_is_a_problem(reviews: list[Any], recorded: list[Any]) -> None:
    history = HaltHistory.read(reviews, recorded)
    assert history.problem and "cannot be read" in history.problem
    state = history.check(HaltState(DAY, ()), [])
    assert [r.code for r in state.entry_vetoes(AAA)] == ["HALT_STATE_UNREADABLE"]


def test_the_check_keeps_the_books_own_problem_and_adds_its_own() -> None:
    history = HaltHistory.read([plain(review_with(kill_of()))], [])
    state = history.check(HaltState(DAY, (), "the file cannot be read"), [])
    assert state.problem.startswith("the file cannot be read; the halt file lacks 1 halt(s)")
    untouched = HaltState(DAY, (kill_of(),))
    assert history.check(untouched, [kill_of()]) is untouched


def test_the_problem_names_each_lacking_halts_trigger_policy_and_scope_and_says_to_act_in_tws() -> None:
    """Round 4, P2-2: a lacking CANCEL_PENDING_ENTRIES, FLATTEN or loss halt blocks entries but cancels and sells
    nothing until the file holds it again. The problem (the veto's text and the alert's) names each one's trigger,
    policy and scope, and tells the operator to cancel the working entries and sell in TWS (runbook §2)."""
    flatten = kill_of(PREV, policy=Policy.FLATTEN, security_id=AAA, halt_id="OPERATOR_KILL-f")
    total = Halt("TOTAL_LOSS-t", Trigger.TOTAL_LOSS, Policy.STOP_ENTRIES, PREV, "lost 51 USD", close(PREV))
    problem = HaltHistory.read([plain(review_with(flatten, total))], []).check(HaltState(NEXT, ()), []).problem
    assert (f"lacks 2 halt(s) the ledger records as binding: OPERATOR_KILL-f (OPERATOR_KILL, FLATTEN on {AAA} since "
            f"{PREV}); TOTAL_LOSS-t (TOTAL_LOSS, STOP_ENTRIES on the whole account since {PREV})") in problem
    assert ("Their cancels and sales do not act until the file holds them: cancel Velocity's working entries in TWS "
            "by hand now, and sell there what a FLATTEN or REDUCE among them would sell; a REDUCE sells once, so "
            "first check in TWS whether its sale already went (docs/runbooks/KILL_COMMAND.md §2)") in problem
    for acts in (Policy.CANCEL_PENDING_ENTRIES, Policy.REDUCE):
        one = kill_of(PREV, policy=acts, security_id=AAA, quantity=3 if acts is Policy.REDUCE else None)
        assert "in TWS by hand" in HaltHistory.read([plain(review_with(one))], []).check(HaltState(NEXT, ()), []).problem
    pause = HaltHistory.read([plain(review_with(kill_of(PREV)))], []).check(HaltState(NEXT, ()), []).problem
    assert "STOP_ENTRIES on the whole account" in pause and "TWS" not in pause  # it cancels and sells nothing anyway


def test_a_lacking_halt_already_released_is_named_as_such_and_asks_for_no_hand_step() -> None:
    """/code-review of round 4: the operator released a FLATTEN after DAY's close (it still binds DAY), and that
    evening an older copy is put back. The problem names it as released through DAY and does not tell the operator to
    sell in TWS what it would sell: released, it sells nothing more."""
    flatten = kill_of(PREV, policy=Policy.FLATTEN, halt_id="OPERATOR_KILL-f")
    problem = HaltHistory.read([plain(review_with(flatten))], [released_by(flatten, DAY)]).check(
        HaltState(DAY, ()), []).problem
    assert f"OPERATOR_KILL-f (OPERATOR_KILL, FLATTEN on the whole account since {PREV}; released, it binds through " \
           f"{DAY})" in problem and "TWS" not in problem
    open_cancel = kill_of(PREV, policy=Policy.CANCEL_PENDING_ENTRIES, halt_id="OPERATOR_KILL-c")  # not released
    both = HaltHistory.read([plain(review_with(flatten, open_cancel))], [released_by(flatten, DAY)]).check(
        HaltState(DAY, ()), []).problem
    assert "in TWS by hand" in both


def test_an_event_key_tells_halts_and_releases_apart() -> None:
    kill = kill_of()
    assert event_key(kill) == ("HALT",) + ref_of(kill)
    assert event_key(Release(kill.halt_id, DAY, "operator", "go", close(DAY)), kill) != event_key(
        Release(kill.halt_id, NEXT, "operator", "go", close(DAY)), kill)
    other = kill_of(policy=Policy.FLATTEN)  # the same id, another halt: another release
    assert event_key(Release(kill.halt_id, DAY, "operator", "go", close(DAY)), kill) != event_key(
        Release(kill.halt_id, DAY, "operator", "go", close(DAY)), other)
    with pytest.raises(TypeError):
        event_key(object())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        event_record(object(), mode="LIVE", recorded_by="test")  # type: ignore[arg-type]


# =========================================================================== risk: the check at a restart (F1)


def test_a_total_loss_halt_the_ledger_names_binds_after_the_halt_file_is_lost_until_a_good_copy_is_back(
        tmp_path: Path) -> None:
    """LIVE: $51 lost from the $300 peak on DAY trips D18's $50 total halt (and DAY's daily halt). At NEXT's close risk
    reviews an entry (vetoed: the total halt), so the ledger names it. The halt file is then deleted: the restarted
    engine counts from a fresh peak, yet every entry waits, naming only the total halt (the daily halt of DAY no
    longer binds NEXT), and the exit is approved. Once the operator puts back a copy that holds it, the check passes
    and the total halt itself vetoes."""
    path, ledger = tmp_path / "live.json", tmp_path / "ledger.jsonl"
    book = HaltBook("LIVE", HaltFile(path), sessions=CAL)
    book.opening(PREV, D("300"), limits=LIVE_LIMITS, section_7=False, source="test", at=close(PREV))
    total = next(h for h in book.observe(DAY, D("249"), limits=LIVE_LIMITS, section_7=False, quiet=False,
                                         at=close(DAY)) if h.trigger is Trigger.TOTAL_LOSS)
    good = path.read_bytes()
    held = Fixed(flat("209", day=NEXT, holdings={AAA: 2}, working={AAA: (stop_order(AAA, 2, "18"),)}))

    def restart(log: AppendLog) -> Any:
        return live(tmp_path, clock=clock_at(NEXT), halts=HaltBook("LIVE", HaltFile(path), sessions=CAL),
                    exposure=held, ledger=log)

    with AppendLog.open(ledger) as log:
        assert codes(restart(log).review(buy(BBB, qty=1, limit="50", stop="49.50", session=NEXT))) == {
            "HALT_TOTAL_LOSS"}
    path.unlink()
    with AppendLog.open(ledger) as log:
        again = restart(log)
        verdict = again.review(buy(BBB, qty=1, limit="50", stop="49.50", session=NEXT))
        assert type(verdict) is Vetoed and codes(verdict) == {"HALT_STATE_UNREADABLE"}
        assert (f"lacks 1 halt(s) the ledger records as binding: {total.halt_id} (TOTAL_LOSS, STOP_ENTRIES on the "
                f"whole account since {DAY})") in verdict.reasons[0].text
        assert "cancel Velocity's working entries in TWS by hand now" in verdict.reasons[0].text  # it cancels them
        assert type(again.review(exit_of(AAA, 2, NEXT))) is Approval
    path.write_bytes(good)  # the operator's repair: a copy that holds the total halt
    with AppendLog.open(ledger) as log:
        fixed = restart(log)
        assert codes(fixed.review(buy(BBB, qty=1, limit="50", stop="49.50", session=NEXT))) == {"HALT_TOTAL_LOSS"}


def test_a_halt_the_ledger_records_as_released_stops_binding_after_its_release(tmp_path: Path) -> None:
    """The operator kills at DAY and releases it after DAY's close (it still binds DAY); risk records both in the
    ledger. The halt file is then lost. A restart within DAY still vetoes every entry (the release lets the kill bind
    DAY, and the file does not hold it); a restart at NEXT does not, since the ledger records that it ended."""
    path, ledger = tmp_path / "live.json", tmp_path / "ledger.jsonl"
    with AppendLog.open(ledger) as log:
        first = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=log)
        kill = first.halts.kill(Policy.STOP_ENTRIES, words="the operator: stop", at=close(DAY) - HOUR)
        assert "HALT_OPERATOR_KILL" in codes(first.review(buy(BBB, qty=1, limit="50", stop="49.50")))
        first.halts.release(kill.halt_id, by="operator", words="the operator: resume", at=close(DAY) + HOUR)
        first.halt_state(DAY)  # risk reads the release and records it
        assert events(log) == [("HALT", kill.halt_id), ("RELEASE", kill.halt_id)]
    path.unlink()
    with AppendLog.open(ledger) as log:
        same = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                    ledger=log)
        assert codes(same.review(buy(AAA, qty=1, limit="20", stop="19.80"))) == {"HALT_STATE_UNREADABLE"}
    path.unlink()
    with AppendLog.open(ledger) as log:
        later = live(tmp_path, clock=clock_at(NEXT), halts=HaltBook("LIVE", HaltFile(path), sessions=CAL),
                     exposure=Fixed(flat("300", day=NEXT)), ledger=log)
        assert type(later.review(buy(AAA, qty=1, limit="20", stop="19.80", session=NEXT))) is Approval


def test_a_kill_sent_after_an_older_copy_is_put_back_never_takes_a_lost_kills_id(tmp_path: Path) -> None:
    """Round 4, P2-1: an id names the time it was made (``halt_stamp``) as well as the file's count, so runbook step
    6's kill on a restored older copy gets an id of its own, never the lost FLATTEN's (before: both
    ``OPERATOR_KILL-<session>-1``). The id survives the redaction rule the tool prints it through."""
    path = tmp_path / "live.json"
    book = HaltBook("LIVE", HaltFile(path), sessions=CAL)
    book.opening(PREV, D("300"), limits=LIVE_LIMITS, section_7=False, source="test", at=close(PREV))
    older = path.read_bytes()
    lost = book.kill(Policy.FLATTEN, words="the operator: flatten", at=close(DAY) - 2 * HOUR)
    path.write_bytes(older)
    step6 = HaltBook("LIVE", HaltFile(path), sessions=CAL).kill(Policy.CANCEL_PENDING_ENTRIES,
                                                                 words="restored; review", at=close(DAY) - HOUR)
    assert step6.halt_id != lost.halt_id and lost.session == step6.session
    assert lost.halt_id == f"OPERATOR_KILL-{PREV}-1-{halt_stamp(lost.set_at)}" and lost.halt_id.endswith(".000000Z")
    assert step6.halt_id.startswith(f"OPERATOR_KILL-{PREV}-1-") and redact(step6.halt_id) == step6.halt_id


def test_a_pending_result_registered_again_has_the_ledgers_facts_only_with_the_executions_own_time(
        tmp_path: Path) -> None:
    """Round 5, R5-P3-1 (Juno's U1, U2): a fill in DAY's session has no commission report yet, so its result is pending
    and its halt starts on PREV, the decision session in progress; the ledger knows that halt. An older copy of the file
    is put back, and S13-P10's restart registers the execution again.
    - With the execution's own time, its halt has the same facts: nothing lacks, and once resolved and past its
      release, nothing binds (U1).
    - With the restart's clock after DAY's close, or with its own time once the book has observed DAY's close (the
      floor at the newest close), its halt starts on DAY: the halt the ledger knows lacks, and still lacks after the
      resolve (U2), since the resolve ends only the new one (fail closed: every entry waits until a copy that holds
      it is back). The contract for S13-P10: replay with IBKR's execution time, before observing a newer close."""
    path = tmp_path / "live.json"
    book = HaltBook("LIVE", HaltFile(path), sessions=CAL)
    book.opening(PREV, D("300"), limits=LIVE_LIMITS, section_7=False, source="test", at=close(PREV))
    older = path.read_bytes()
    executed = close(DAY) - 2 * HOUR
    facts: dict[str, Any] = {"security_id": AAA, "session": DAY, "worst": D("-1"), "counted": D("0"),
                             "why": "no commission report yet"}
    lost = book.pending("e1", **facts, at=executed)
    assert lost.session == PREV
    known = [plain(event_record(lost, mode="LIVE", recorded_by="velocity.risk"))]

    def again(at: dt.datetime, *, observed: bool = False) -> tuple[HaltBook, Halt]:
        path.write_bytes(older)  # the older copy, which lacks the pending result
        restored = HaltBook("LIVE", HaltFile(path), sessions=CAL)
        if observed:
            restored.observe(DAY, D("300"), limits=LIVE_LIMITS, section_7=False, quiet=False, at=close(DAY))
        return restored, restored.pending("e1", **facts, at=at)

    def resolved(restored: HaltBook, halt: Halt) -> HaltHistory:
        release = restored.resolve("e1", real=D("-1.00"), by="commissionReport", words="commission 1.00 USD",
                                   at=close(DAY) + 2 * HOUR)
        assert release.after == DAY
        return HaltHistory.read([], known + [plain(event_record(release, mode="LIVE", recorded_by="velocity.risk",
                                                                halt=halt))])

    restored, same = again(executed)  # U1
    assert ref_of(same) == ref_of(lost) and HaltHistory.read([], known).lacking([same], DAY) == ()
    assert resolved(restored, same).lacking([], NEXT) == ()
    for at, observed in ((close(DAY) + HOUR, False), (executed, True)):  # U2; the floor
        restored, other = again(at, observed=observed)
        assert other.halt_id == lost.halt_id and other.session == DAY
        assert HaltHistory.read([], known).lacking([other], DAY) == (lost.halt_id,)
        assert resolved(restored, other).lacking([other], NEXT) == (lost.halt_id,)


def test_after_a_restore_and_step_6_releasing_step_6_and_putting_back_the_copy_that_holds_the_lost_halt_frees_entries(
        tmp_path: Path) -> None:
    """Round 4, P2-1 (Juno's probe A): a FLATTEN; an older copy put back; runbook step 6's CANCEL_PENDING_ENTRIES in
    the same session. Entries wait (the file lacks the FLATTEN). The operator releases step 6's kill after DAY's close
    and puts back the copy that holds the FLATTEN (which lacks step 6's kill, released). At NEXT nothing lacks: the
    FLATTEN binds as itself. Once the operator releases it too, entries are free from the session after (before: every
    entry waited for good, ``HALT_STATE_UNREADABLE``)."""
    path, ledger = tmp_path / "live.json", tmp_path / "ledger.jsonl"
    with AppendLog.open(ledger) as log:
        first = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=log)
        older = path.read_bytes()
        lost = first.halts.kill(Policy.FLATTEN, words="the operator: flatten", at=close(DAY) - 2 * HOUR)
        first.review(buy(BBB, qty=1, limit="50", stop="49.50"))
        holding = path.read_bytes()  # the newer copy, which holds the FLATTEN
    path.write_bytes(older)  # runbook step 3: an older copy put back
    step6 = HaltBook("LIVE", HaltFile(path), sessions=CAL).kill(Policy.CANCEL_PENDING_ENTRIES,
                                                                 words="restored; review", at=close(DAY) - HOUR)
    assert step6.halt_id != lost.halt_id
    with AppendLog.open(ledger) as log:
        again = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=log)
        verdict = again.review(buy(AAA, qty=1, limit="20", stop="19.80"))
        assert codes(verdict) == {"HALT_STATE_UNREADABLE", "HALT_OPERATOR_KILL"} and lost.halt_id in str(verdict)
        again.halts.release(step6.halt_id, by="operator", words="the operator: end step 6", at=close(DAY) + HOUR)
        again.halt_state(DAY)  # the release recorded, naming step 6's kill
        freed = [e for e in log.records(EVENT_KIND) if e["event"] == "RELEASE"]
        assert [(e["halt_id"], e["policy"], e["after"]) for e in freed] == [
            (step6.halt_id, "CANCEL_PENDING_ENTRIES", DAY.isoformat())]
    path.write_bytes(holding)  # the copy that holds the lost FLATTEN, put back
    with AppendLog.open(ledger) as log:
        later = live(tmp_path, clock=clock_at(NEXT), halts=HaltBook("LIVE", HaltFile(path), sessions=CAL),
                     exposure=Fixed(flat("300", day=NEXT)), ledger=log)
        assert codes(later.review(buy(AAA, qty=1, limit="20", stop="19.80", session=NEXT))) == {"HALT_OPERATOR_KILL"}
        later.halts.release(lost.halt_id, by="operator", words="the operator: resume", at=close(NEXT) + HOUR)
        later.halt_state(NEXT)
    with AppendLog.open(ledger) as log:
        free = live(tmp_path, clock=clock_at(AFTER), halts=HaltBook("LIVE", HaltFile(path), sessions=CAL),
                    exposure=Fixed(flat("300", day=AFTER)), ledger=log)
        assert type(free.review(buy(AAA, qty=1, limit="20", stop="19.80", session=AFTER))) is Approval


def test_a_new_kill_under_a_lost_kills_id_does_not_stand_in_for_it(tmp_path: Path) -> None:
    """The file is put back from a copy older than the operator's FLATTEN, and the operator sends a STOP_ENTRIES that
    gets the lost FLATTEN's id (made at the same instant, the only way since round 4's P2-1: the id names the count
    and the time). The check compares the facts, not the id: every entry still waits until the file holds the
    FLATTEN."""
    path, ledger = tmp_path / "live.json", tmp_path / "ledger.jsonl"
    with AppendLog.open(ledger) as log:
        first = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=log)
        older = path.read_bytes()
        lost = first.halts.kill(Policy.FLATTEN, words="the operator: flatten", at=close(DAY) - HOUR)
        first.review(buy(BBB, qty=1, limit="50", stop="49.50"))
    path.write_bytes(older)
    new = HaltBook("LIVE", HaltFile(path), sessions=CAL).kill(Policy.STOP_ENTRIES, words="the operator: restored",
                                                               at=close(DAY) - HOUR)
    assert new.halt_id == lost.halt_id and new.policy is not lost.policy
    with AppendLog.open(ledger) as log:
        again = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=log)
        verdict = again.review(buy(AAA, qty=1, limit="20", stop="19.80"))
        assert codes(verdict) == {"HALT_STATE_UNREADABLE", "HALT_OPERATOR_KILL"} and lost.halt_id in str(verdict)


def test_a_second_restart_still_knows_a_lost_kill_whose_halt_event_was_never_written(tmp_path: Path) -> None:
    """/code-review probe 1: the kill's ``halt_event`` is never written (the ledger refused it), so only the first
    run's review names the kill. The file is deleted. The second run vetoes, and its own review names no halt (the file
    holds none). A third run still vetoes every entry: every review's ``halt_state`` counts."""
    path, ledger = tmp_path / "live.json", tmp_path / "ledger.jsonl"
    with AppendLog.open(ledger) as log:
        first = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=Refusing(log))
        kill = first.halts.kill(Policy.STOP_ENTRIES, words="the operator: stop", at=close(DAY) - HOUR)
        first.review(buy(BBB, qty=1, limit="50", stop="49.50"))
        assert events(log) == []
    path.unlink()
    for _ in range(2):  # the second and the third run
        with AppendLog.open(ledger) as log:
            again = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                         ledger=log)
            verdict = again.review(buy(AAA, qty=1, limit="20", stop="19.80"))
            assert codes(verdict) == {"HALT_STATE_UNREADABLE"} and kill.halt_id in verdict.reasons[0].text


def test_releasing_a_new_kill_under_a_lost_kills_id_does_not_release_the_lost_one(tmp_path: Path) -> None:
    """/code-review probe 2: a FLATTEN is lost when an older copy is put back; the operator's CANCEL_PENDING_ENTRIES
    (runbook step 6), sent at the FLATTEN's instant, takes its id, and the operator releases it after DAY. Risk records
    that release with step 6's facts (round 4, P2-1), so at NEXT it ends step 6's kill only: the lost FLATTEN still
    keeps every entry waiting."""
    path, ledger = tmp_path / "live.json", tmp_path / "ledger.jsonl"
    with AppendLog.open(ledger) as log:
        first = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=log)
        older = path.read_bytes()
        lost = first.halts.kill(Policy.FLATTEN, words="the operator: flatten", at=close(DAY) - HOUR)
        first.review(buy(BBB, qty=1, limit="50", stop="49.50"))
    path.write_bytes(older)
    with AppendLog.open(ledger) as log:
        again = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=log)
        step6 = again.halts.kill(Policy.CANCEL_PENDING_ENTRIES, words="restored; review", at=close(DAY) - HOUR)
        assert step6.halt_id == lost.halt_id
        again.halts.release(step6.halt_id, by="operator", words="the operator: resume", at=close(DAY) + HOUR)
        again.review(buy(BBB, qty=1, limit="50", stop="49.50"))  # DAY's close observed; the release recorded
        freed = [e for e in log.records(EVENT_KIND) if e["event"] == "RELEASE"]
        assert [(e["halt_id"], e["policy"]) for e in freed] == [(lost.halt_id, "CANCEL_PENDING_ENTRIES")]
    with AppendLog.open(ledger) as log:
        later = live(tmp_path, clock=clock_at(NEXT), halts=HaltBook("LIVE", HaltFile(path), sessions=CAL),
                     exposure=Fixed(flat("300", day=NEXT)), ledger=log)
        verdict = later.review(buy(AAA, qty=1, limit="20", stop="19.80", session=NEXT))
        assert codes(verdict) == {"HALT_STATE_UNREADABLE"} and lost.halt_id in verdict.reasons[0].text


class Told(MemoryOutbox):
    """The alert outbox, keeping each alert's text and whether it is urgent."""

    def __init__(self, mode: str) -> None:
        super().__init__(mode)
        self.told: dict[str, tuple[str, bool]] = {}

    def add(self, alert_id: str, text: str, *, urgent: bool = False, at: dt.datetime) -> bool:
        self.told.setdefault(alert_id, (text, urgent))
        return super().add(alert_id, text, urgent=urgent, at=at)


def test_the_file_lacking_a_halt_has_its_own_urgent_alert_even_after_a_store_problem_that_session(
        tmp_path: Path) -> None:
    """/code-review nit: the store problem's alert is once per session; the history's has its own id, so a busy lock
    earlier in the session never hides that the file lacks a halt. Round 4: it is urgent (P3-2), and it names the lost
    FLATTEN's policy and scope and says to act in TWS, since its cancels and sales do not act meanwhile (P2-2)."""
    path, ledger = tmp_path / "live.json", tmp_path / "ledger.jsonl"
    with AppendLog.open(ledger) as log:
        first = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=log)
        kill = first.halts.kill(Policy.FLATTEN, words="the operator: flatten", at=close(DAY) - HOUR)
        first.review(buy(BBB, qty=1, limit="50", stop="49.50"))
    path.unlink()
    outbox = Told("LIVE")
    with AppendLog.open(ledger) as log:
        again = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=log, alerts=outbox)
        again.review(buy(AAA, qty=1, limit="20", stop="19.80"))
    assert f"halt-history:{DAY.isoformat()}" in outbox.added and f"halt-state:{DAY.isoformat()}" in outbox.added
    text, urgent = outbox.told[f"halt-history:{DAY.isoformat()}"]
    assert urgent and f"{kill.halt_id} (OPERATOR_KILL, FLATTEN on the whole account since {kill.session})" in text
    assert "cancel Velocity's working entries in TWS by hand now" in text and "§2" in text


def test_daily_and_total_halts_known_only_from_risks_halt_events_bind_after_the_file_is_lost(tmp_path: Path) -> None:
    """Round 4, P2-4 (Juno's probe E): DAY's daily and total halts are recorded by risk as ``halt_event``s, and no
    review names them. The file is deleted. A restart within DAY vetoes every entry, naming both; one at NEXT names the
    total halt only (the daily one ended with DAY). A HALT event is a known halt by itself."""
    path, ledger = tmp_path / "live.json", tmp_path / "ledger.jsonl"
    book = HaltBook("LIVE", HaltFile(path), sessions=CAL)
    book.opening(PREV, D("300"), limits=LIVE_LIMITS, section_7=False, source="test", at=close(PREV))
    daily, total = book.observe(DAY, D("249"), limits=LIVE_LIMITS, section_7=False, quiet=False, at=close(DAY))
    with AppendLog.open(ledger) as log:
        live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("249")),
             ledger=log).halt_state(DAY)
        assert events(log) == [("HALT", daily.halt_id), ("HALT", total.halt_id)]
        assert list(log.records("risk_review")) == []
    for day, named, gone in ((DAY, (daily, total), ()), (NEXT, (total,), (daily,))):
        path.unlink()
        with AppendLog.open(ledger) as log:
            again = live(tmp_path, clock=clock_at(day), halts=HaltBook("LIVE", HaltFile(path), sessions=CAL),
                         exposure=Fixed(flat("249", day=day)), ledger=log)
            verdict = again.review(buy(BBB, qty=1, limit="50", stop="49.50", session=day))
            assert codes(verdict) == {"HALT_STATE_UNREADABLE"}
            assert all(h.halt_id in verdict.reasons[0].text for h in named)
            assert not any(h.halt_id in verdict.reasons[0].text for h in gone)


def test_a_paper_engine_checks_its_file_against_its_ledger_too(tmp_path: Path) -> None:
    """PAPER costs no money, but the operator's kill must bind there too (Juno's S12-P07 review P1-1)."""
    path, ledger = tmp_path / "paper.json", tmp_path / "ledger.jsonl"
    with AppendLog.open(ledger) as log:
        first = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), ledger=log,
                     halts=HaltBook("PAPER", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300000")))
        first.halts.kill(Policy.CANCEL_PENDING_ENTRIES, words="the operator: pause", at=close(DAY) - HOUR)
        first.review(buy(BBB, qty=1, limit="50", stop="49.50"))
    path.unlink()
    with AppendLog.open(ledger) as log:
        again = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), ledger=log,
                     halts=HaltBook("PAPER", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300000")))
        assert codes(again.review(buy(AAA, qty=1, limit="20", stop="19.80"))) == {"HALT_STATE_UNREADABLE"}


def test_a_ledger_whose_halt_history_cannot_be_read_vetoes_every_entry_and_never_an_exit(tmp_path: Path) -> None:
    """A review record whose ``halt_state`` names a halt no table knows (a hand edit, a bug): fail closed."""
    class Odd:
        def __init__(self, inner: AppendLog) -> None:
            self.inner = inner

        def append(self, kind: str, record: Mapping[str, Any], *, now: dt.datetime | None = None) -> Any:
            return self.inner.append(kind, record, now=now)

        def records(self, kind: str | None = None) -> Iterator[Mapping[str, Any]]:
            if kind == "risk_review":
                yield {"kind": "risk_review", "halt_state": {"halts": [{"halt_id": "X-1", "trigger": "PANIC"}]}}
            yield from self.inner.records(kind)

    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        r = live(tmp_path, ledger=Odd(log), exposure=Fixed(flat("300", holdings={AAA: 2})))
        verdict = r.review(buy(BBB, qty=1, limit="50", stop="49.50"))
        assert codes(verdict) == {"HALT_STATE_UNREADABLE"} and "cannot be read" in verdict.reasons[0].text
        assert type(r.review(sell(AAA, 2))) is Approval


# =========================================================================== risk records each halt and release


def test_risk_records_each_halt_and_release_once_after_the_file_holds_it(tmp_path: Path) -> None:
    """LIVE: DAY's daily and total halts, the operator's kill (words with a fake account id) and its release are each
    recorded once, by risk, in the order risk read them: two reads write nothing twice, and neither does a restart on
    the same ledger. Who, words (redacted) and when are the file's."""
    path, ledger = tmp_path / "live.json", tmp_path / "ledger.jsonl"
    book = HaltBook("LIVE", HaltFile(path), sessions=CAL)
    book.opening(PREV, D("300"), limits=LIVE_LIMITS, section_7=False, source="test", at=close(PREV))
    daily, total = book.observe(DAY, D("249"), limits=LIVE_LIMITS, section_7=False, quiet=False, at=close(DAY))
    held = Fixed(flat("249", day=NEXT))
    with AppendLog.open(ledger) as log:
        r = live(tmp_path, clock=clock_at(NEXT), halts=HaltBook("LIVE", HaltFile(path), sessions=CAL),
                 exposure=held, ledger=log)
        r.halt_state(NEXT)
        r.halt_state(NEXT)
        kill = r.halts.kill(Policy.FLATTEN, words=f"flatten {FAKE}", at=close(NEXT) + HOUR)
        r.halt_state(NEXT)
        r.halts.release(kill.halt_id, by="operator", words="resume", at=close(NEXT) + 2 * HOUR)
        r.halt_state(NEXT)
        recorded = list(log.records(EVENT_KIND))
    assert events(log) == [("HALT", daily.halt_id), ("HALT", total.halt_id), ("HALT", kill.halt_id),
                           ("RELEASE", kill.halt_id)]
    assert [e["by"] for e in recorded] == ["velocity", "velocity", "operator", "operator"]
    assert {e["recorded_by"] for e in recorded} == {"velocity.risk"} and {e["mode"] for e in recorded} == {"LIVE"}
    assert recorded[2]["words"] == "flatten DU*****77" and recorded[2]["known_at"] == kill.set_at.isoformat()
    assert [e["words"] for e in recorded[:2]] == [None, None]
    assert {k: recorded[3][k] for k in ("trigger", "policy", "security_id", "since")} == {  # round 4, P2-1
        "trigger": "OPERATOR_KILL", "policy": "FLATTEN", "security_id": None, "since": kill.session.isoformat()}
    with AppendLog.open(ledger) as log:
        again = live(tmp_path, clock=clock_at(NEXT), halts=HaltBook("LIVE", HaltFile(path), sessions=CAL),
                     exposure=held, ledger=log)
        again.halt_state(NEXT)
        assert len(list(log.records(EVENT_KIND))) == 4


class WithV1:
    """The mode's ledger as one written before round 4's P2-1 left it: it also holds ``v1`` records (the ledger no
    longer appends them, so the test hands them back on read)."""

    def __init__(self, inner: AppendLog, *older: Mapping[str, Any]) -> None:
        self.inner, self.older = inner, older

    def append(self, kind: str, record: Mapping[str, Any], *, now: dt.datetime | None = None) -> Any:
        return self.inner.append(kind, record, now=now)

    def records(self, kind: str | None = None) -> Iterator[Mapping[str, Any]]:
        if kind == EVENT_KIND:
            yield from self.older
        yield from self.inner.records(kind)


def test_a_release_a_v1_record_names_by_its_id_only_is_recorded_once_more_naming_its_halt(tmp_path: Path) -> None:
    """/code-review of round 4: a ``v1`` RELEASE names only its halt's id. Risk records the file's release once more
    as ``v2``, naming the halt it ends (a one-time upgrade, so a shared id never leaves it ambiguous), and never again;
    a restart reads both shapes with no problem."""
    path, ledger = tmp_path / "live.json", tmp_path / "ledger.jsonl"
    book = HaltBook("LIVE", HaltFile(path), sessions=CAL)
    book.opening(PREV, D("300"), limits=LIVE_LIMITS, section_7=False, source="test", at=close(PREV))
    kill = book.kill(Policy.STOP_ENTRIES, words="the operator: stop", at=close(DAY) - HOUR)
    release = book.release(kill.halt_id, by="operator", words="the operator: resume", at=close(DAY) + HOUR)
    older = [plain(event_record(kill, mode="LIVE", recorded_by="test")),
             as_v1(plain(event_record(release, mode="LIVE", recorded_by="test", halt=kill)))]
    with AppendLog.open(ledger) as log:
        r = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                 ledger=WithV1(log, *older))
        assert r.halt_state(DAY).problem is None
        r.halt_state(DAY)
        upgraded = list(log.records(EVENT_KIND))
        assert [(e["schema"], e["event"], e["policy"]) for e in upgraded] == [(EVENT_SCHEMA, "RELEASE", "STOP_ENTRIES")]
    with AppendLog.open(ledger) as log:
        again = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=WithV1(log, *older))
        assert again.halt_state(DAY).problem is None and len(list(log.records(EVENT_KIND))) == 1


def test_dev_and_backtest_keep_their_halts_in_memory_and_record_no_halt_event(tmp_path: Path) -> None:
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        r = risk(tmp_path, ledger=log)
        assert type(r.review(buy(qty=1))) is Approval  # the close is observed: the kill's session is known
        r.halts.kill(Policy.STOP_ENTRIES, words="the operator: stop", at=close(DAY) + HOUR)
        assert "HALT_OPERATOR_KILL" in codes(r.review(buy(BBB, qty=1, limit="50", stop="49.50")))
        assert events(log) == []


class Refusing:
    """The mode's ledger, refusing every ``halt_event`` while ``down`` (a ledger that does not take it)."""

    def __init__(self, inner: AppendLog) -> None:
        self.inner, self.down = inner, True

    def append(self, kind: str, record: Mapping[str, Any], *, now: dt.datetime | None = None) -> Any:
        if kind == EVENT_KIND and self.down:
            raise LedgerRefused("refused for the test")
        return self.inner.append(kind, record, now=now)

    def records(self, kind: str | None = None) -> Iterator[Mapping[str, Any]]:
        return self.inner.records(kind)


def test_a_halt_event_the_ledger_does_not_take_never_blocks_a_review_and_is_written_at_a_later_read(
        tmp_path: Path) -> None:
    """The halt file binds whatever the ledger does: the kill vetoes the entry by itself (no ``HALT_STATE_UNREADABLE``),
    the exit is approved, the operator is alerted once (urgent), and the next read once the ledger takes it records
    the halt."""
    outbox = MemoryOutbox("LIVE")
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        ledger = Refusing(log)
        r = live(tmp_path, ledger=ledger, alerts=outbox, exposure=Fixed(flat("300", holdings={AAA: 2})))
        kill = r.halts.kill(Policy.STOP_ENTRIES, words="the operator: stop", at=close(DAY) - HOUR)
        assert codes(r.review(buy(BBB, qty=1, limit="50", stop="49.50"))) == {"HALT_OPERATOR_KILL"}
        assert type(r.review(sell(AAA, 2))) is Approval
        assert events(log) == [] and outbox.added.count(f"halt-history:HALT:{kill.halt_id}") >= 1
        ledger.down = False
        r.halt_state(DAY)
        assert events(log) == [("HALT", kill.halt_id)]


def test_risk_records_nothing_the_halt_file_does_not_hold_yet(tmp_path: Path) -> None:
    """A halt whose write failed binds the process (in memory) but is not in the file: risk records it in the ledger
    only at the read that writes it back, never before (the ledger never claims more than the file had)."""
    store = FlakyFile(tmp_path / "live.json", fails=0)
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        r = live(tmp_path, ledger=log, halts=HaltBook("LIVE", store, sessions=CAL), exposure=Fixed(flat("300")))
        store.fails = 2
        halt = r.halts.trip(Trigger.STALE_INPUT, text="stale bars", at=close(DAY))
        state = r.halt_state(DAY)  # the write back fails again
        assert state.problem and halt in r.halts.halts() and events(log) == []
        assert r.halt_state(DAY).problem is None and events(log) == [("HALT", halt.halt_id)]


def test_a_restart_on_an_intact_file_reads_no_problem_from_the_ledger(tmp_path: Path) -> None:
    """The check never blocks a file that holds what the ledger knows: the operator's kill binds as itself."""
    path, ledger = tmp_path / "live.json", tmp_path / "ledger.jsonl"
    with AppendLog.open(ledger) as log:
        first = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=log)
        first.halts.kill(Policy.STOP_ENTRIES, words="the operator: stop", at=close(DAY) - HOUR)
        first.review(buy(BBB, qty=1, limit="50", stop="49.50"))
    with AppendLog.open(ledger) as log:
        again = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=log)
        verdict = again.review(buy(AAA, qty=1, limit="20", stop="19.80"))
        assert codes(verdict) == {"HALT_OPERATOR_KILL"} and approved_reviews(again, verdict.decision_id) == []
