"""S14-P09: the halt history in the ledger (Juno's S12-P05 review P3-4) and the halt file checked against it at every
read (Vera's S12-P07 finding F1; Juno's S12-P07 review P1-1; ADR-012: ambiguity fails closed).

- **The record** (``halt_event``, ``velocity.halt_event.v1``, DATA_CONTRACTS §3): the ledger refuses a malformed one,
  and risk records each halt and release the halt file holds once, only after the file holds it, never blocking a
  review when the ledger does not take it.
- **The check:** a halt the ledger knows that may still bind and that the file does not hold (a file deleted or put
  back from an older copy) vetoes every entry (``HALT_STATE_UNREADABLE``); exits are still approved. A halt the ledger
  records as released, or a daily halt of an earlier session, does not.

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
from velocity.ledger.log import HALT_POLICIES, HALT_TRIGGERS
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.halt_history import (EVENT_KIND, EVENT_SCHEMA, HaltHistory, event_key, event_record, ref_of)
from velocity.risk.halts import Halt, HaltBook, HaltState, Policy, Release, Trigger

HOUR = dt.timedelta(hours=1)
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
            log.append(EVENT_KIND, event_record(item, mode="LIVE", recorded_by="test"))
        halt, freed = log.records(EVENT_KIND)
    assert FAKE not in str(halt) + str(freed) and "DU*****77" in halt["words"] and "DU*****77" in freed["words"]
    assert {k: halt[k] for k in ("schema", "event", "by", "trigger", "policy", "since", "through", "known_at")} == {
        "schema": EVENT_SCHEMA, "event": "HALT", "by": "operator", "trigger": "OPERATOR_KILL", "policy": "STOP_ENTRIES",
        "since": DAY.isoformat(), "through": None, "known_at": close(DAY).isoformat()}
    assert (freed["event"], freed["after"], freed["by"], freed["recorded_by"]) == ("RELEASE", NEXT.isoformat(),
                                                                                   "operator", "test")
    velocity_own = event_record(daily_of(), mode="LIVE", recorded_by="test")
    assert (velocity_own["by"], velocity_own["words"], velocity_own["through"]) == ("velocity", None, DAY)


_DROP = object()  # a field to leave out


def _valid(**change: Any) -> dict[str, Any]:
    record = event_record(kill_of(), mode="LIVE", recorded_by="test")
    record.update(change)
    return {k: v for k, v in record.items() if v is not _DROP}


REFUSED = [
    ("schema", {"schema": "velocity.halt_event.v0"}, "schema"),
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


RELEASE_REFUSED = [({"after": NEXT.isoformat()}, "after"), ({"words": None}, "words"), ({"after": _DROP}, "missing")]


@pytest.mark.parametrize("change, match", RELEASE_REFUSED)
def test_the_ledger_refuses_a_release_without_its_last_session_or_its_words(tmp_path: Path, change: dict[str, Any],
                                                                            match: str) -> None:
    record = event_record(Release("TOTAL_LOSS-x", NEXT, "operator", "resume", close(NEXT)), mode="LIVE",
                          recorded_by="test")
    record.update(change)
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="LIVE") as log, pytest.raises(LedgerRefused, match=match):
        log.append(EVENT_KIND, {k: v for k, v in record.items() if v is not _DROP})


def test_the_ledger_takes_every_well_formed_shape(tmp_path: Path) -> None:
    """A per-stock REDUCE, a daily halt, and a pending result's release by its resolver, with its evidence."""
    shapes = [kill_of(policy=Policy.REDUCE, security_id=AAA, quantity=3), daily_of(),
              Release("UNKNOWN_RESULT-e1", DAY, "commissionReport", "commission 1.00 USD", close(DAY) + HOUR)]
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="PAPER") as log:
        for item in shapes:
            log.append(EVENT_KIND, event_record(item, mode="PAPER", recorded_by="test"))
        assert len(list(log.records(EVENT_KIND))) == 3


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


def test_a_release_of_an_id_two_known_halts_share_ends_neither() -> None:
    lost, reused = kill_of(PREV, policy=Policy.FLATTEN), kill_of(PREV)
    freed = plain(event_record(Release(reused.halt_id, DAY, "operator", "go", close(DAY)), mode="LIVE",
                               recorded_by="test"))
    history = HaltHistory.read([plain(review_with(lost)), plain(review_with(reused))], [freed])
    assert history.released == {} and history.lacking([reused], NEXT) == (lost.halt_id,)


def test_lacking_names_only_halts_that_may_still_bind_and_that_the_file_does_not_hold() -> None:
    kill, daily = kill_of(PREV), daily_of(DAY)
    released = kill_of(PREV, halt_id="OPERATOR_KILL-r")
    history = HaltHistory.read([plain(review_with(kill, daily, released))],
                               [plain(event_record(Release(released.halt_id, DAY, "operator", "go", close(DAY)),
                                                   mode="LIVE", recorded_by="test"))])
    assert history.lacking([kill, daily, released], DAY) == ()
    assert history.lacking([kill, daily], DAY) == (released.halt_id,)  # its release lets it bind DAY too
    assert history.lacking([], DAY) == (kill.halt_id, daily.halt_id, released.halt_id)
    assert history.lacking([], NEXT) == (kill.halt_id,)  # the daily halt and the released kill end before NEXT
    other = kill_of(PREV, policy=Policy.FLATTEN)  # the same id, other facts: no stand-in
    assert other.halt_id == kill.halt_id and history.lacking([other], NEXT) == (kill.halt_id,)
    elsewhere = kill_of(PREV, security_id=AAA)
    assert history.lacking([elsewhere], NEXT) == (kill.halt_id,)


def test_two_releases_recorded_for_one_id_keep_the_longer_bind() -> None:
    """An id reused after an older copy was put back can be released twice in the ledger: the later last session
    counts (tighter), so the halt is still required on NEXT."""
    kill = kill_of(PREV)
    freed = [plain(event_record(Release(kill.halt_id, day, "operator", "go", close(day)), mode="LIVE",
                                recorded_by="test")) for day in (NEXT, DAY)]
    history = HaltHistory.read([plain(review_with(kill))], freed)
    assert history.released[kill.halt_id] == NEXT and history.lacking([], NEXT) == (kill.halt_id,)


@pytest.mark.parametrize("reviews, recorded", [
    ([{"halt_state": {"halts": "OPERATOR_KILL-1"}}], []),
    ([{"halt_state": {"halts": [{"halt_id": "X-1", "trigger": "PANIC", "policy": "STOP_ENTRIES",
                                  "security_id": None, "since": "2026-09-04", "through": None}]}}], []),
    ([{"halt_state": {"halts": [{"halt_id": "X-1", "trigger": "STALE_INPUT", "policy": "STOP_ENTRIES",
                                  "security_id": None, "since": "4 Sept", "through": None}]}}], []),
    ([], [{"event": "PAUSE", "halt_id": "X-1"}]),
    ([], [{"event": "RELEASE", "halt_id": "X-1", "by": "operator"}]),
], ids=["halts not a list", "an unknown trigger", "a session not a date", "an unknown event", "a release, no after"])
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


def test_an_event_key_tells_halts_and_releases_apart() -> None:
    kill = kill_of()
    assert event_key(kill) == ("HALT",) + ref_of(kill)
    assert event_key(Release(kill.halt_id, DAY, "operator", "go", close(DAY))) != event_key(
        Release(kill.halt_id, NEXT, "operator", "go", close(DAY)))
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
        assert f"lacks 1 halt(s) the ledger records as binding ({total.halt_id})" in verdict.reasons[0].text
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


def test_a_new_kill_under_a_lost_kills_id_does_not_stand_in_for_it(tmp_path: Path) -> None:
    """The file is put back from a copy older than the operator's FLATTEN, and the operator sends a STOP_ENTRIES that
    gets the lost FLATTEN's id (ids count the file's halts). The check compares the facts, not the id: every entry
    still waits until the file holds the FLATTEN."""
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
    (runbook step 6) takes its id, and the operator releases it after DAY. Risk records that release. At NEXT the
    release ends neither halt of that id: the lost FLATTEN still keeps every entry waiting."""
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
        assert ("RELEASE", lost.halt_id) in events(log)
    with AppendLog.open(ledger) as log:
        later = live(tmp_path, clock=clock_at(NEXT), halts=HaltBook("LIVE", HaltFile(path), sessions=CAL),
                     exposure=Fixed(flat("300", day=NEXT)), ledger=log)
        verdict = later.review(buy(AAA, qty=1, limit="20", stop="19.80", session=NEXT))
        assert codes(verdict) == {"HALT_STATE_UNREADABLE"} and lost.halt_id in verdict.reasons[0].text


def test_the_file_lacking_a_halt_has_its_own_alert_even_after_a_store_problem_that_session(tmp_path: Path) -> None:
    """/code-review nit: the store problem's alert is once per session; the history's has its own id, so a busy lock
    earlier in the session never hides that the file lacks a halt."""
    path, ledger = tmp_path / "live.json", tmp_path / "ledger.jsonl"
    with AppendLog.open(ledger) as log:
        first = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=log)
        first.halts.kill(Policy.STOP_ENTRIES, words="the operator: stop", at=close(DAY) - HOUR)
        first.review(buy(BBB, qty=1, limit="50", stop="49.50"))
    path.unlink()
    outbox = MemoryOutbox("LIVE")
    with AppendLog.open(ledger) as log:
        again = live(tmp_path, halts=HaltBook("LIVE", HaltFile(path), sessions=CAL), exposure=Fixed(flat("300")),
                     ledger=log, alerts=outbox)
        again.review(buy(AAA, qty=1, limit="20", stop="19.80"))
    assert f"halt-history:{DAY.isoformat()}" in outbox.added and f"halt-state:{DAY.isoformat()}" in outbox.added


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
    with AppendLog.open(ledger) as log:
        again = live(tmp_path, clock=clock_at(NEXT), halts=HaltBook("LIVE", HaltFile(path), sessions=CAL),
                     exposure=held, ledger=log)
        again.halt_state(NEXT)
        assert len(list(log.records(EVENT_KIND))) == 4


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
