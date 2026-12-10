"""The append-only, hash-chained, fsynced ledger (S11-P02, S11-P07): torn writes, edits, a second writer and second
uses fail closed. A cut-off, emptied or deleted log, or one restored without its ``.head``, refuses to open (the head
anchor, review F4); a folder restored or lost as a whole, log and ``.head`` together, is not detected (Juno's
S11-P07 review, must-fix 3): reconciliation with IBKR and the intent allocator guard that case."""

from __future__ import annotations

import datetime as dt
import errno
import json
import os
import stat
import subprocess
import sys
from decimal import Decimal
from enum import Enum
from pathlib import Path

import pytest

from velocity.ledger import Adoption, AppendLog, LedgerCorrupt, LedgerRefused
from velocity.ledger.log import PURPOSE_OF, _digest, canonical
from velocity_resources.persistence import durable_json

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 10, 12, 20, 0, tzinfo=UTC)
# a decision's own legs, as journal.decision_record writes them: the ledger reads the whole decision on append
# (Proposal.from_record; S14-P02, Juno's review P3-1), so a BUY carries its entry and stop and an EXIT its exit leg
DECISION_LEGS = {
    "BUY": [{"leg": "entry", "side": "BUY", "kind": "LMT", "quantity": 10, "limit": Decimal("250"), "stop": None,
             "trail": None, "tif": "DAY"},
            {"leg": "protective", "side": "SELL", "kind": "TRAIL", "quantity": 10, "limit": None, "stop": None,
             "trail": Decimal("5"), "tif": "GTC"}],
    "EXIT": [{"leg": "exit", "side": "SELL", "kind": "MOO", "quantity": 10, "limit": None, "stop": None, "trail": None,
              "tif": "DAY"}],
}
DECISION = {"decision_id": "d1", "as_of": dt.date(2026, 10, 12), "security_id": "NYSE:LHX", "con_id": 371886040,
            "action": "BUY", "reasons": [{"code": "ENTRY", "text": "a fresh SI2601 buy run"}],
            "legs": DECISION_LEGS["BUY"],
            "inputs": {"run_id": None}, "mode": "PAPER", "engine_version": "0.1", "config_hash": "c" * 64,
            "research_engine_key": None, "feature_versions": {"trend": "trend.v1"}, "feature_snapshot_ref": "f" * 64,
            "strategy_version": "control", "regime": None, "portfolio_state_ref": "p", "risk_state_ref": "r",
            "model_id": None, "model_version": None, "prediction": None, "calibration": None}


def decided(action: str) -> dict:
    """``DECISION`` as another action, with that action's legs (none for a HOLD, WATCH or NO_TRADE)."""
    return {**DECISION, "action": action, "legs": DECISION_LEGS.get(action, [])}


INTENT = {"intent_id": "VEL-1", "approval_id": "a1", "decision_id": "d1", "leg": "entry", "purpose": "ENTRY",
          "security_id": "NYSE:LHX", "side": "BUY", "type": "LMT", "quantity": 10, "limit": Decimal("250.10"),
          "mode": "PAPER"}


LEGS = [{"leg": "entry", "side": "BUY", "kind": "LMT", "proposed": 10, "approved": 10},
        {"leg": "protective", "side": "SELL", "kind": "TRAIL", "proposed": 10, "approved": 10}]


def review(approval_id: str | None = "a1", **change: object) -> dict:
    """A risk_review shaped as velocity.risk.record.review_record writes it (the fields the ledger checks)."""
    return {"decision_id": "d1", "approval_id": approval_id, "security_id": "NYSE:LHX", "stage": "REVIEW",
            "verdict": "APPROVED", "mode": "PAPER", "risk_hash": "r" * 64, "valid_for_session": dt.date(2026, 10, 12),
            "legs": LEGS, "reasons": [{"code": "WITHIN_LIMITS", "text": "every risk check passed"}], **change}


def approve(log: AppendLog, *approval_ids: str, **change: object) -> None:
    """Record risk approvals, as velocity.risk will before any intent (review F8)."""
    for aid in approval_ids:
        log.append("risk_review", review(aid, **change), now=NOW)


def test_records_chain_and_survive_a_reopen(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        a = log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        review = list(log.records("risk_review"))[0]
        b = log.append("order_intent", INTENT, now=NOW)
    assert (a["seq"], b["seq"]) == (1, 3) and b["prev_hash"] == review["hash"] and a["prev_hash"] == "0" * 64
    with AppendLog.open(path) as again:
        assert [r["kind"] for r in again.records()] == ["decision", "risk_review", "order_intent"]
        assert again.intent_used("VEL-1") and again.head == b["hash"]
    assert '"limit":"250.10"' in path.read_text()  # Decimals stay exact, as strings


def test_a_torn_last_line_from_a_crash_mid_write_halts_and_is_never_truncated(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
    with path.open("a") as fh:
        fh.write('{"kind":"order_intent","seq":2')  # approximates a crash between write and fsync
    before = path.read_bytes()
    with pytest.raises(LedgerCorrupt, match="torn"):
        AppendLog.open(path)
    assert path.read_bytes() == before


def test_any_edit_breaks_the_chain(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        log.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
    path.write_text(path.read_text().replace('"BUY"', '"EXIT"', 1))
    with pytest.raises(LedgerCorrupt, match="breaks at line 1"):
        AppendLog.open(path)


def test_one_time_ids_are_never_used_twice(tmp_path: Path) -> None:
    log = AppendLog.open(tmp_path / "ledger.jsonl")
    log.append("decision", DECISION, now=NOW)
    approve(log, "a1")
    log.append("order_intent", INTENT, now=NOW)
    with pytest.raises(LedgerRefused, match="never reused"):
        log.append("order_intent", INTENT, now=NOW)
    with pytest.raises(LedgerRefused, match="already used for leg"):
        log.append("order_intent", {**INTENT, "intent_id": "VEL-2"}, now=NOW)
    fill = {"intent_id": "VEL-1", "exec_id": "e1", "quantity": 10, "price": Decimal("250"), "commission": Decimal("1"),
            "executed_at": NOW, "known_at": NOW}
    log.append("fill", fill, now=NOW)
    with pytest.raises(LedgerRefused, match="already recorded"):
        log.append("fill", fill, now=NOW)
    assert len(list(log.records())) == 4  # refused records wrote nothing


@pytest.mark.parametrize("change, words", [
    ({"reasons": []}, "carries its reasons"),
    ({"action": "SHORT"}, "action must be"),
    ({"prediction": 0.7}, "no floats"),
    ({"as_of": dt.datetime(2026, 10, 12, 20, 0)}, "timezone-aware"),
])
def test_incomplete_or_unsafe_decisions_are_refused(tmp_path: Path, change: dict, words: str) -> None:
    with AppendLog.open(tmp_path / "l.jsonl") as log, pytest.raises(LedgerRefused, match=words):
        log.append("decision", {**DECISION, **change}, now=NOW)


def test_a_decision_without_the_section_46_fields_is_refused(tmp_path: Path) -> None:
    short = {k: v for k, v in DECISION.items() if k != "feature_versions"}
    with AppendLog.open(tmp_path / "l.jsonl") as log, pytest.raises(LedgerRefused, match="feature_versions"):
        log.append("decision", short, now=NOW)


REPO = Path(__file__).resolve().parents[2]
ADOPTION = Adoption(reason="a ledger written before the head anchor existed", operator_words="adopt it")
FILL = {"intent_id": "VEL-1", "exec_id": "e1", "quantity": 10, "price": Decimal("250"), "commission": Decimal("1"),
        "executed_at": NOW, "known_at": NOW}


def _three(path: Path) -> list[bytes]:
    with AppendLog.open(path) as log:
        for n in (1, 2, 3):
            log.append("decision", {**DECISION, "decision_id": f"d{n}"}, now=NOW)
    return path.read_bytes().splitlines(keepends=True)


def _rewrite(path: Path, n: int, **change: object) -> None:
    """Change line n and recompute its own hash, so only the seq / prev_hash checks can catch it."""
    lines = path.read_bytes().split(b"\n")[:-1]
    rec = {**json.loads(lines[n - 1]), **change}
    rec["hash"] = _digest(rec)
    lines[n - 1] = canonical(rec).encode()
    path.write_bytes(b"\n".join(lines) + b"\n")


@pytest.mark.parametrize("edit, line", [
    (lambda ls: ls[:1] + ls[2:], 2),          # delete a middle line
    (lambda ls: [ls[1], ls[0], ls[2]], 1),    # reorder
    (lambda ls: ls[:1] + ls[:1] + ls[1:], 2),  # insert a duplicate line
])
def test_deleted_reordered_or_inserted_lines_halt(tmp_path: Path, edit, line: int) -> None:
    path = tmp_path / "ledger.jsonl"
    path.write_bytes(b"".join(edit(_three(path))))
    with pytest.raises(LedgerCorrupt, match=f"breaks at line {line}"):
        AppendLog.open(path)


def test_a_wrong_seq_with_a_valid_hash_halts(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    _three(path)
    _rewrite(path, 1, seq=7)  # prev_hash is still genesis and the line's own hash is valid
    with pytest.raises(LedgerCorrupt, match="breaks at line 1"):
        AppendLog.open(path)


def test_a_wrong_prev_hash_with_a_valid_hash_halts(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    _three(path)
    _rewrite(path, 3, prev_hash="1" * 64)  # seq is still 3 and the line's own hash is valid
    with pytest.raises(LedgerCorrupt, match="breaks at line 3"):
        AppendLog.open(path)


def test_one_time_ids_stay_used_after_a_reopen(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1", "a2")
        log.append("order_intent", INTENT, now=NOW)
        log.append("fill", FILL, now=NOW)
    with AppendLog.open(path) as log:
        with pytest.raises(LedgerRefused, match="never reused"):
            log.append("order_intent", {**INTENT, "approval_id": "a2"}, now=NOW)
        with pytest.raises(LedgerRefused, match="already used for leg"):
            log.append("order_intent", {**INTENT, "intent_id": "VEL-2"}, now=NOW)
        with pytest.raises(LedgerRefused, match="already recorded"):
            log.append("fill", FILL, now=NOW)
        with pytest.raises(LedgerRefused, match="decision_id d1 is already recorded"):
            log.append("decision", DECISION, now=NOW)


_SECOND_WRITER = """
import sys
from velocity.ledger import AppendLog, LedgerRefused
try:
    AppendLog.open(sys.argv[1]).close()
except LedgerRefused:
    sys.exit(3)
"""


def _second_process_opens(path: Path) -> int:
    env = {**os.environ, "PYTHONPATH": str(REPO)}
    return subprocess.run([sys.executable, "-c", _SECOND_WRITER, str(path)], env=env, cwd=REPO,
                          timeout=60).returncode


def test_one_writer_per_file_across_processes(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        log.append("order_intent", INTENT, now=NOW)
        assert _second_process_opens(path) == 3  # refused while this process holds the ledger
        with pytest.raises(LedgerRefused, match="one writer"):
            AppendLog.open(path)  # a second open in the same process is refused too
    assert _second_process_opens(path) == 0  # free once closed
    with pytest.raises(LedgerRefused, match="closed"):
        log.append("decision", {**DECISION, "decision_id": "d9"}, now=NOW)


@pytest.mark.parametrize("char", ["\u2028", "\u2029", "\x85"])
def test_unicode_line_separators_in_text_round_trip(tmp_path: Path, char: str) -> None:
    path = tmp_path / "ledger.jsonl"
    text = f"copied from a PDF{char}second line"
    with AppendLog.open(path) as log:
        log.append("decision", {**DECISION, "reasons": [{"code": "X", "text": text}]}, now=NOW)
        log.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
    with AppendLog.open(path) as log:
        assert [r["reasons"][0]["text"] for r in log.records()][0] == text
        assert log.head == list(log.records())[-1]["hash"]


def test_a_short_write_breaks_the_object(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "ledger.jsonl"
    real_write = os.write
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        monkeypatch.setattr(os, "write", lambda fd, data: real_write(fd, data[:-5]))  # e.g. disk full
        with pytest.raises(LedgerCorrupt, match="short write"):
            log.append("order_intent", INTENT, now=NOW)
        monkeypatch.setattr(os, "write", real_write)
        with pytest.raises(LedgerCorrupt, match="earlier write failed"):
            log.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
    with pytest.raises(LedgerCorrupt, match="torn"):  # the torn line stays last; nothing was written after it
        AppendLog.open(path)


def test_an_fsync_error_breaks_the_object(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "ledger.jsonl"
    real_fsync = os.fsync
    monkeypatch.setattr(durable_json, "_FULLFSYNC", None)  # the fsync path on every OS; macOS's has its own test below
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")

        def eio(fd: int) -> None:
            raise OSError(5, "Input/output error")
        monkeypatch.setattr(os, "fsync", eio)
        with pytest.raises(OSError):
            log.append("order_intent", INTENT, now=NOW)
        monkeypatch.setattr(os, "fsync", real_fsync)
        with pytest.raises(LedgerCorrupt, match="earlier write failed"):
            log.append("order_intent", INTENT, now=NOW)
    assert len(path.read_bytes().splitlines()) == 3  # the unsynced line stays last; no line reuses its seq


def test_records_are_fsynced_and_a_new_file_fsyncs_its_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_fsync, synced = os.fsync, []

    def spy(fd: int) -> None:
        mode = os.fstat(fd).st_mode
        synced.append("dir" if stat.S_ISDIR(mode) else "file" if stat.S_ISREG(mode) else "other")
        real_fsync(fd)
    monkeypatch.setattr(durable_json, "_FULLFSYNC", None)  # the fsync path on every OS; macOS's has its own test below
    monkeypatch.setattr(os, "fsync", spy)
    path = tmp_path / "new" / "deeper" / "ledger.jsonl"
    with AppendLog.open(path) as log:
        assert synced == ["dir", "dir", "file", "dir"]  # the two new folders' parents, then the seq-0 anchor
        synced.clear()
        log.append("decision", DECISION, now=NOW)
        assert synced == ["file", "dir", "file", "dir"]  # the record, its new directory entry, the anchor, its rename
        synced.clear()
        log.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
        assert synced == ["file", "file", "dir"]  # the record, then the anchor (written and renamed)


def test_readers_get_copies(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        out = log.append("decision", DECISION, now=NOW)
        out["hash"] = "x" * 64
        out["reasons"].append("telemetry note")
        for r in log.records():
            r["reasons"].clear()
            r["annotated"] = True
        assert list(log.records())[0]["reasons"] == DECISION["reasons"] and "annotated" not in list(log.records())[0]
        log.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
    with AppendLog.open(path) as log:
        assert len(list(log.records())) == 2


@pytest.mark.parametrize("kind, record, words", [
    ("order_intent", {**INTENT, "intent_id": None}, "non-empty string"),
    ("order_intent", {**INTENT, "intent_id": ""}, "non-empty string"),
    ("order_intent", {**INTENT, "quantity": True}, "not a bool"),
    ("fill", {**FILL, "price": Decimal("NaN")}, "NaN or Infinity"),
    ("fill", {**FILL, "commission": Decimal("Infinity")}, "NaN or Infinity"),
    ("fill", {**FILL, "executed_at": dt.datetime(2026, 10, 12, 13, 0, tzinfo=dt.timezone(dt.timedelta(hours=-7)))},
     "must be UTC"),
    ("decision", {**DECISION, "inputs": {"bar_time": dt.time(16, 0)}}, "cannot store a time"),
])
def test_unsafe_values_are_refused(tmp_path: Path, kind: str, record: dict, words: str) -> None:
    path = tmp_path / "l.jsonl"
    with AppendLog.open(path) as log, pytest.raises(LedgerRefused, match=words):
        log.append(kind, record, now=NOW)
    assert not path.exists()  # nothing written


# --------------------------------------------------------------------------- S11-P07: Juno's F4, F8 (rest), F9


def test_a_cut_off_emptied_or_restored_ledger_refuses_to_open(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        log.append("order_intent", INTENT, now=NOW)
    full = path.read_bytes()
    path.write_bytes(b"".join(full.splitlines(keepends=True)[:2]))  # the intent line is gone
    with pytest.raises(LedgerCorrupt, match="behind its anchor"):
        AppendLog.open(path)
    path.write_bytes(b"")
    with pytest.raises(LedgerCorrupt, match="behind its anchor"):
        AppendLog.open(path)
    path.write_bytes(full)
    with AppendLog.open(path) as log:  # the real file opens again
        with pytest.raises(LedgerRefused, match="never reused"):
            log.append("order_intent", {**INTENT, "approval_id": "a2"}, now=NOW)


def test_a_log_without_an_anchor_needs_an_operator_to_adopt_it(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
    (tmp_path / "ledger.jsonl.head").unlink()
    with pytest.raises(LedgerCorrupt, match="no head anchor"):
        AppendLog.open(path)
    with pytest.raises(LedgerRefused, match="Adoption"):  # a bare adopt=True is retired: who and why are recorded
        AppendLog.open(path, adopt=True)  # type: ignore[arg-type]
    AppendLog.open(path, adopt=ADOPTION).close()
    AppendLog.open(path).close()


def test_intents_need_their_decision_and_approval_and_fills_their_intent(tmp_path: Path) -> None:
    with AppendLog.open(tmp_path / "l.jsonl") as log:
        with pytest.raises(LedgerRefused, match="unknown decision"):
            log.append("order_intent", INTENT, now=NOW)
        log.append("decision", DECISION, now=NOW)
        with pytest.raises(LedgerRefused, match="only risk approves"):
            log.append("order_intent", INTENT, now=NOW)
        log.append("risk_review", review("a1", verdict="VETOED"), now=NOW)
        with pytest.raises(LedgerRefused, match="only risk approves"):
            log.append("order_intent", INTENT, now=NOW)  # a veto is not an approval
        with pytest.raises(LedgerRefused, match="unknown intent"):
            log.append("fill", FILL, now=NOW)


@pytest.mark.parametrize("record, words", [
    ({**DECISION, "inputs": {"account": "U1234567"}}, "masked"),
    ({**DECISION, "reasons": [{"code": "X", "text": "seen on DU7654321"}]}, "account number in clear"),
    ({**DECISION, "inputs": {"bar_known_at": "2026-10-12T20:00:00"}}, "without an offset"),
])
def test_accounts_in_clear_and_offset_less_times_are_refused(tmp_path: Path, record: dict, words: str) -> None:
    with AppendLog.open(tmp_path / "l.jsonl") as log, pytest.raises(LedgerRefused, match=words):
        log.append("decision", record, now=NOW)
    with AppendLog.open(tmp_path / "ok.jsonl") as log:
        log.append("decision", {**DECISION, "inputs": {"account": "U****567", "at": "2026-10-12T20:00:00+00:00"}}, now=NOW)


# --------------------------------------------------------------------------- Juno's S11-P07 review, round 1 fixes


class LegKind(Enum):
    ENTRY = "entry"


class StrLeg(str, Enum):
    ENTRY = "entry"


@pytest.mark.parametrize("leg", [LegKind.ENTRY, StrLeg.ENTRY, Decimal("1"), True, ""])
def test_a_leg_is_a_plain_str_or_int_so_one_approval_leg_is_never_used_twice(tmp_path: Path, leg: object) -> None:
    """Must-fix 1: an Enum or Decimal leg, stored as "entry" or "1", once slipped past the comparison with stored legs
    and gave one approval two orders. Only an exact str or int is taken."""
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        with pytest.raises(LedgerRefused, match="leg is a non-empty str or an int"):
            log.append("order_intent", {**INTENT, "leg": leg}, now=NOW)
        log.append("order_intent", INTENT, now=NOW)
    with AppendLog.open(path) as log:  # the stored "entry" still counts after a reopen
        with pytest.raises(LedgerRefused, match="already used for leg"):
            log.append("order_intent", {**INTENT, "intent_id": "VEL-2"}, now=NOW)


@pytest.mark.parametrize("field", ["intent_id", "decision_id", "approval_id"])
def test_ids_given_as_a_str_enum_are_refused(tmp_path: Path, field: str) -> None:
    """Exact types: a str subclass can compare, hash or print as another value than the one stored."""
    class Ref(str, Enum):
        ONE = "VEL-1" if field == "intent_id" else "d1" if field == "decision_id" else "a1"
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        with pytest.raises(LedgerRefused, match="non-empty string"):
            log.append("order_intent", {**INTENT, field: Ref.ONE}, now=NOW)


def test_an_adoption_is_recorded_in_the_chain_and_never_adopts_a_missing_or_empty_log(tmp_path: Path) -> None:
    """Must-fix 2: adopting writes a ledger_adopted line with the reason and the operator's words; a missing or empty
    log, or one that has its anchor, is never adopted."""
    path = tmp_path / "ledger.jsonl"
    with pytest.raises(LedgerRefused, match="nothing to adopt"):
        AppendLog.open(path, adopt=ADOPTION)  # missing
    path.write_bytes(b"")
    with pytest.raises(LedgerRefused, match="nothing to adopt"):
        AppendLog.open(path, adopt=ADOPTION)  # empty
    path.unlink()
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
    with pytest.raises(LedgerRefused, match="has its head anchor"):
        AppendLog.open(path, adopt=ADOPTION)
    (tmp_path / "ledger.jsonl.head").unlink()
    with AppendLog.open(path, adopt=ADOPTION) as log:
        adopted = list(log.records())[-1]
    assert adopted["kind"] == "ledger_adopted" and adopted["seq"] == 2 and adopted["adopted_seq"] == 1
    assert (adopted["reason"], adopted["operator_words"]) == (ADOPTION.reason, ADOPTION.operator_words)
    with AppendLog.open(path) as log:
        assert [r["kind"] for r in log.records()] == ["decision", "ledger_adopted"]
    with pytest.raises(LedgerRefused, match="reason and the operator's own words"):
        Adoption(reason="", operator_words="adopt it")


def test_a_deleted_head_beside_a_cut_off_log_refuses_and_points_to_a_restore(tmp_path: Path) -> None:
    """Must-fix 2: deleting .head no longer turns "behind its anchor" into an adoption route: the message names the
    restore step, and adopting needs the operator's recorded words."""
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        log.append("order_intent", INTENT, now=NOW)
    path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[:2]))
    (tmp_path / "ledger.jsonl.head").unlink()
    with pytest.raises(LedgerCorrupt, match="treat it as lost lines .*step 3"):
        AppendLog.open(path)


def test_a_home_relative_path_is_expanded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Must-fix 2: the configs write "~/velocity-data/…"; Path alone would make a "./~" folder in the working one."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    with AppendLog.open("~/velocity-data/ledger/paper.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
    assert (tmp_path / "home" / "velocity-data" / "ledger" / "paper.jsonl").exists()
    assert not (tmp_path / "~").exists()


@pytest.mark.parametrize("value", [
    "DU1234567_positions.csv", "acctU1234567", "snap_DU1234567", "DU12345", "F12345 and more",
])
def test_the_account_guard_is_the_redaction_rule(tmp_path: Path, value: str) -> None:
    """Must-fix 4: every form velocity.reporting.redact masks is refused, and what redact leaves is accepted."""
    from velocity.reporting.redact import redact
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        with pytest.raises(LedgerRefused, match="account number in clear"):
            log.append("decision", {**DECISION, "inputs": {"file": value}}, now=NOW)
        log.append("decision", {**DECISION, "inputs": {"file": redact(value)}}, now=NOW)


@pytest.mark.parametrize("inputs, words", [
    ({"DU1234567": "positions"}, "account number in clear"),  # a key, not only a value
    ({"account": 1234567}, "masked"),  # a bare number under an account key
    ({"account": "du1234567"}, "masked"),  # lower case, which the text rule does not catch
    ({"account_id": ["DU*****67", "U7654321"]}, "masked"),
    ({"acct": "1234567"}, "masked"),
    ({"accounts": ["DU*****67", "x1234567"]}, "masked"),
])
def test_account_keys_and_values_are_refused_unless_masked(tmp_path: Path, inputs: dict, words: str) -> None:
    with AppendLog.open(tmp_path / "ledger.jsonl") as log, pytest.raises(LedgerRefused, match=words):
        log.append("decision", {**DECISION, "inputs": inputs}, now=NOW)


def test_masked_accounts_and_upper_case_digests_are_accepted(tmp_path: Path) -> None:
    digest = "ABCDEF0123456789F1234567ABCDEF0123456789ABCDEF0123456789ABCDEF01"  # a hash, as redact leaves it
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", {**DECISION, "inputs": {"account": "DU*****67", "account_kind_known": True,
                                                      "accounts": ["U*****21", None], "digest": digest,
                                                      "account_snapshot": {"cash": Decimal("10")}}}, now=NOW)


def test_a_rule_made_stricter_later_never_stops_an_older_ledger_from_opening(tmp_path: Path) -> None:
    """Opening verifies the chain and the anchor only; the value rules run on new records. A line written under an
    older, weaker account rule still opens (and its hash still matches)."""
    path = tmp_path / "ledger.jsonl"
    rec = {**json.loads(canonical(DECISION)), "inputs": {"file": "snap_DU1234567"}, "kind": "decision", "seq": 1,
           "prev_hash": "0" * 64, "written_at": NOW.isoformat()}
    rec["hash"] = _digest(rec)
    path.write_bytes(json.dumps(rec, sort_keys=True, separators=(",", ":")).encode() + b"\n")
    with AppendLog.open(path, adopt=ADOPTION) as log:
        assert list(log.records())[0]["inputs"] == {"file": "snap_DU1234567"}


@pytest.mark.parametrize("text", ["\ud800", "ok \udfff"])
def test_a_lone_surrogate_is_refused_as_a_record_and_leaves_the_object_usable(tmp_path: Path, text: str) -> None:
    """Review note 12: once a UnicodeEncodeError, now LedgerRefused before anything is written."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        with pytest.raises(LedgerRefused, match="lone surrogate"):
            log.append("decision", {**DECISION, "reasons": [{"code": "X", "text": text}]}, now=NOW)
        with pytest.raises(LedgerRefused, match="lone surrogate"):
            log.append("decision", {**DECISION, "inputs": {text: 1}}, now=NOW)
        log.append("decision", DECISION, now=NOW)


class Crash(BaseException):
    """The process dies here: nothing after this point runs."""


def test_a_crash_during_the_first_append_catches_up_instead_of_refusing(tmp_path: Path,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    """Should-fix 6: the line is fsynced, the anchor's rename never happens. With the seq-0 anchor written at open,
    the reopen catches up as it does for any later line, instead of refusing as "no head anchor"."""
    path = tmp_path / "ledger.jsonl"
    AppendLog.open(path).close()
    assert json.loads((tmp_path / "ledger.jsonl.head").read_text()) == {"seq": 0, "hash": "0" * 64}
    assert not path.exists()  # the log itself appears with its first line
    real_replace = os.replace

    def crash(src: object, dst: object) -> None:
        raise Crash("power cut before the anchor rename")

    log = AppendLog.open(path)
    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(Crash):
        log.append("decision", DECISION, now=NOW)
    monkeypatch.setattr(os, "replace", real_replace)
    log.close()
    with AppendLog.open(path) as again:
        assert [r["decision_id"] for r in again.records()] == ["d1"]
    assert json.loads((tmp_path / "ledger.jsonl.head").read_text())["seq"] == 1


@pytest.mark.parametrize("anchor", [
    {"seq": -1, "hash": "0" * 64}, {"seq": "1", "hash": "a" * 64}, {"seq": 1, "hash": "0" * 64},
    {"seq": 0, "hash": "a" * 64}, {"seq": 1, "hash": "XYZ"}, {"seq": True, "hash": "a" * 64}, [1, 2], 7,
])
def test_a_malformed_anchor_is_unreadable_never_an_index_error(tmp_path: Path, anchor: object) -> None:
    """Review note 11: an anchor with seq -1 beside a one-line log once raised IndexError."""
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
    (tmp_path / "ledger.jsonl.head").write_text(json.dumps(anchor))
    with pytest.raises(LedgerCorrupt, match="unreadable"):
        AppendLog.open(path)


@pytest.mark.parametrize("text, words", [
    ("20261015-14:30:00", "without an offset"), ("20261015T200000", "without an offset"),
    ("2026-10-15T20", "without an offset"), ("2026-10-15T20:00:00,5", "without an offset"),
    ("2026-10-15t20:00:00", "without an offset"), (" 2026-10-15T20:00:00", "without an offset"),
    ("20261015  14:30:00", "without an offset"), ("20261015 14:30:00 US/Eastern", "without an offset"),
    ("2026-10-15 20:00", "without an offset"), ("2026-10-15T13:00:00-07:00", "non-UTC offset"),
    ("2026-10-15T21:00:00+01:00", "non-UTC offset"),
])
def test_naive_and_non_utc_time_text_is_refused_in_any_shape_python_reads(tmp_path: Path, text: str,
                                                                          words: str) -> None:
    """Should-fix 9 (F8): every shape fromisoformat reads without an offset, IBKR's local-time forms, and text
    offsets other than UTC, which a datetime with the same offset was already refused for."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log, pytest.raises(LedgerRefused, match=words):
        log.append("decision", {**DECISION, "inputs": {"seen": [text]}}, now=NOW)


def test_utc_time_text_dates_and_ids_that_look_like_dates_are_kept(tmp_path: Path) -> None:
    kept = ["2026-10-15T20:00:00Z", "2026-10-15T20:00:00+00:00", "2026-10-15", "20261015", "2026-10-15:NYSE:U",
            "RISK-d1-1", "12345678", "2026-W42-4"]
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", {**DECISION, "inputs": {"kept": kept}}, now=NOW)


@pytest.mark.parametrize("field, value", [
    ("executed_at", "2026-10-12T20:00:00+00:00"), ("known_at", None), ("known_at", dt.date(2026, 10, 12)),
])
def test_the_contracts_time_fields_are_utc_datetimes_never_text(tmp_path: Path, field: str, value: object) -> None:
    """Should-fix 9: known_at, executed_at, broker_time, measured_at and created_at must be datetimes."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        log.append("order_intent", INTENT, now=NOW)
        with pytest.raises(LedgerRefused, match=f"{field} must be a UTC datetime"):
            log.append("fill", {**FILL, field: value}, now=NOW)
        with pytest.raises(LedgerRefused, match="now is a UTC datetime"):
            log.append("fill", FILL, now="2026-10-12T20:00:00+00:00")  # type: ignore[arg-type]
        log.append("fill", FILL, now=NOW)


# --------------------------------------------------------------------------- should-fix 5: an intent's exact approval


def _bought(path: Path, *decisions: dict, reviews: tuple[dict, ...] = ()) -> None:
    with AppendLog.open(path) as log:
        for d in decisions or (DECISION,):
            log.append("decision", d, now=NOW)
        for r in reviews or (review(),):
            log.append("risk_review", r, now=NOW)


@pytest.mark.parametrize("decisions, reviews, intent, words", [
    # Juno's probe: an approval for d1 used by an intent for d2, another security
    ((DECISION, {**DECISION, "decision_id": "d2", "security_id": "NYSE:BBB"}), (review(),),
     {**INTENT, "decision_id": "d2", "security_id": "NYSE:BBB"}, "is for decision d1, not d2"),
    # the intent names another security than its decision and approval
    ((DECISION,), (review(),), {**INTENT, "security_id": "NYSE:BBB"}, "not the one its decision and approval"),
    # a PAPER approval used by a LIVE intent in the same file
    ((DECISION,), (review(),), {**INTENT, "mode": "LIVE"}, "is the PAPER ledger"),
    # REVIEW approved, then a send-time CONFIRM veto shaped as DATA_CONTRACTS says (no approval_id)
    ((DECISION,), (review(), review(None, stage="CONFIRM", verdict="VETOED")), INTENT, "revoked by a VETOED review"),
    # the same, with the approval_id on the veto
    ((DECISION,), (review(), review("a1", stage="CONFIRM", verdict="VETOED")), INTENT, "revoked by a VETOED review"),
    # 500 shares under an approval for 10
    ((DECISION,), (review(),), {**INTENT, "quantity": 500}, "more than approval a1 approved"),
    # an approval leg approved at 0 shares
    ((DECISION,), (review(legs=[{**LEGS[0], "approved": 0}]),), {**INTENT, "quantity": 1}, "more than"),
    # an intent for a NO_TRADE decision (or WATCH, HOLD)
    ((decided("NO_TRADE"),), (review(),), INTENT, "no order for a NO_TRADE decision"),
    ((decided("HOLD"),), (review(),), INTENT, "no order for a HOLD decision"),
    # a SELL sent under the entry leg's approval
    ((DECISION,), (review(),), {**INTENT, "side": "SELL"}, "is a BUY, not a SELL"),
    # a leg the approval does not have
    ((DECISION,), (review(),), {**INTENT, "leg": "exit"}, "has no single leg 'exit'"),
    ((DECISION,), (review(),), {**INTENT, "leg": 2}, "has no single leg 2"),
    # zero or fractional shares
    ((DECISION,), (review(),), {**INTENT, "quantity": 0}, "whole number of shares above 0"),
    ((DECISION,), (review(),), {**INTENT, "quantity": Decimal("10")}, "whole number of shares above 0"),
])
def test_an_intent_is_bound_to_its_exact_approval(tmp_path: Path, decisions: tuple, reviews: tuple, intent: dict,
                                                 words: str) -> None:
    """Juno's S11-P07 review, should-fix 5: each case her probe accepted is refused, and nothing is written."""
    path = tmp_path / "ledger.jsonl"
    _bought(path, *decisions, reviews=reviews)
    with AppendLog.open(path) as log:
        before = len(list(log.records()))
        with pytest.raises(LedgerRefused, match=words):
            log.append("order_intent", intent, now=NOW)
        assert len(list(log.records())) == before


def test_a_revocation_and_a_used_leg_hold_after_a_reopen(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    _bought(path, DECISION, {**DECISION, "decision_id": "d2"},
            reviews=(review(), review("a2", decision_id="d2"), review(None, decision_id="d2", verdict="VETOED")))
    with AppendLog.open(path) as log:
        log.append("order_intent", INTENT, now=NOW)
    with AppendLog.open(path) as log:
        with pytest.raises(LedgerRefused, match="revoked"):
            log.append("order_intent", {**INTENT, "intent_id": "VEL-2", "approval_id": "a2", "decision_id": "d2"},
                       now=NOW)
        with pytest.raises(LedgerRefused, match="already used for leg 0"):  # "entry" is leg 0: one leg, one order
            log.append("order_intent", {**INTENT, "intent_id": "VEL-3", "leg": 0}, now=NOW)
        assert log.approval("a2") is None and log.approval("a1")["approval_id"] == "a1"
        copy_ = log.approval("a1")
        copy_["legs"].clear()
        assert log.approval("a1")["legs"] == LEGS  # a copy: a reader never changes ledger state


def test_two_exit_legs_are_named_by_index_and_each_is_used_once(tmp_path: Path) -> None:
    """Review note 14: a TRIM or EXIT may carry several exit legs. Their shared role name is ambiguous, so the leg is
    named by its index (the executor's key), and each index is consumed once."""
    exits = [{"leg": "exit", "side": "SELL", "kind": "MOO", "approved": 4},
             {"leg": "exit", "side": "SELL", "kind": "MOO", "approved": 6}]
    path = tmp_path / "ledger.jsonl"
    _bought(path, decided("EXIT"), reviews=(review(legs=exits),))
    sell = {**INTENT, "purpose": "EXIT", "side": "SELL", "type": "MOO"}
    with AppendLog.open(path) as log:
        with pytest.raises(LedgerRefused, match="by its index when one role appears twice"):
            log.append("order_intent", {**sell, "leg": "exit", "quantity": 4}, now=NOW)
        log.append("order_intent", {**sell, "intent_id": "VEL-1", "leg": 0, "quantity": 4}, now=NOW)
        with pytest.raises(LedgerRefused, match="more than"):
            log.append("order_intent", {**sell, "intent_id": "VEL-2", "leg": 1, "quantity": 7}, now=NOW)
        log.append("order_intent", {**sell, "intent_id": "VEL-2", "leg": 1, "quantity": 6}, now=NOW)
        with pytest.raises(LedgerRefused, match="already used for leg 1"):
            log.append("order_intent", {**sell, "intent_id": "VEL-3", "leg": 1, "quantity": 1}, now=NOW)


@pytest.mark.parametrize("change", [
    {"approval_id": "STUB-d1-1"}, {"risk_hash": "stub"}, {"risk_engine": "ApproveAllRisk"},
    {"reasons": [{"code": "STUB", "text": "approve-all stub"}]},
])
def test_the_approve_all_stub_never_approves_outside_dev_and_backtest(tmp_path: Path, change: dict) -> None:
    """Should-fix 5: each of the stub's marks on its own keeps its approval out of a PAPER ledger; in a BACKTEST
    ledger it is recorded and backs a BACKTEST intent."""
    with AppendLog.open(tmp_path / "paper.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        with pytest.raises(LedgerRefused, match="stub's approval is never recorded outside DEV and BACKTEST"):
            log.append("risk_review", review(**change), now=NOW)
    with AppendLog.open(tmp_path / "backtest.jsonl") as log:
        log.append("decision", {**DECISION, "mode": "BACKTEST"}, now=NOW)
        log.append("risk_review", review(**{"approval_id": "a1", **change}, mode="BACKTEST"), now=NOW)
        log.append("order_intent", {**INTENT, "approval_id": change.get("approval_id", "a1"), "mode": "BACKTEST"},
                   now=NOW)


def test_the_ledgers_stub_marks_and_modes_are_risks(tmp_path: Path) -> None:
    """The ledger keeps its own copy of the modes and the stub's marks (it must not import velocity.risk, which
    depends on it); this pins them to velocity.risk's."""
    from velocity.ledger import log as ledger_log
    from velocity.risk import approval as risk_approval
    from velocity.risk.stub import STUB_REASON, ApproveAllRisk
    assert ledger_log.MODES == risk_approval.MODES and ledger_log.SIM_MODES == risk_approval.SIM_MODES
    assert STUB_REASON.code == "STUB" and ApproveAllRisk.name == "ApproveAllRisk"
    assert risk_approval.new_approval_id("STUB", "d1").startswith("STUB-")


@pytest.mark.parametrize("change, words", [
    ({"legs": []}, "lists its approved legs"),
    ({"legs": [{"leg": "entry", "side": "BUY"}]}, "approved quantity"),
    ({"legs": [{"leg": "entry", "side": "BUY", "approved": True}]}, "approved quantity"),
    ({"legs": [{"leg": "entry", "side": "LONG", "approved": 10}]}, "side"),
    ({"legs": [{"leg": 0, "side": "BUY", "approved": 10}]}, "role"),
    ({"valid_for_session": dt.datetime(2026, 10, 12, tzinfo=UTC)}, "session date"),
    ({"security_id": ""}, "names its security_id"),
    ({"approval_id": None}, "approval_id must be a non-empty string"),
    ({"stage": "LATER"}, "stage must be one of"),
])
def test_an_approving_review_names_its_approval_security_session_and_legs(tmp_path: Path, change: dict,
                                                                          words: str) -> None:
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        with pytest.raises(LedgerRefused, match=words):
            log.append("risk_review", review(**change), now=NOW)
        missing = {k: v for k, v in review().items() if k != "legs"}
        with pytest.raises(LedgerRefused, match="approving risk_review is missing legs"):
            log.append("risk_review", missing, now=NOW)
        log.append("risk_review", review(None, verdict="VETOED", legs=[], security_id=None), now=NOW)  # a veto: free


def test_one_approving_review_per_approval_id(tmp_path: Path) -> None:
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        with pytest.raises(LedgerRefused, match="one approval per approval_id"):
            approve(log, "a1", verdict="SHRUNK")


def test_one_file_per_mode(tmp_path: Path) -> None:
    """Should-fix 5: the first record that names a mode binds the ledger to it, and ``open(mode=)`` checks it."""
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path, mode="PAPER") as log:
        assert log.mode == "PAPER"
        with pytest.raises(LedgerRefused, match="is the PAPER ledger: a LIVE decision"):
            log.append("decision", {**DECISION, "mode": "LIVE"}, now=NOW)
        log.append("decision", DECISION, now=NOW)
    with pytest.raises(LedgerRefused, match="holds PAPER records, not LIVE"):
        AppendLog.open(path, mode="LIVE")
    with pytest.raises(LedgerRefused, match="unknown mode"):
        AppendLog.open(path, mode="paper")
    with AppendLog.open(path) as log:
        assert log.mode == "PAPER"
        with pytest.raises(LedgerRefused, match="is the PAPER ledger"):
            log.append("config_loaded", {"mode": "BACKTEST", "config_hash": "c" * 64, "git_commit": "a" * 40}, now=NOW)
        with pytest.raises(LedgerRefused, match="mode must be one of"):
            log.append("config_loaded", {"mode": "SHADOW", "config_hash": "c" * 64, "git_commit": "a" * 40}, now=NOW)


def test_events_and_outcomes_need_their_intent_and_decision(tmp_path: Path) -> None:
    """Review note 13: an order_event for an unknown intent, or an outcome for an unknown decision, is refused. An
    outcome with its decision must still be a whole velocity.outcome.v1 record (S11-P07, DE-3); the measured ones
    are in tests/velocity/test_outcomes_s11_p07.py and test_outcome_ledger_s11_p07.py."""
    from velocity.ledger.log import REQUIRED

    bare = {"decision_id": "d1", "horizon": 20, "measured_at": NOW}
    whole = {**{name: None for name in REQUIRED["outcome"]}, **bare, "known_at": NOW, "mode": "PAPER"}
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        with pytest.raises(LedgerRefused, match="order_event for unknown intent"):
            log.append("order_event", {"intent_id": "VEL-1", "state": "SUBMITTED", "known_at": NOW}, now=NOW)
        with pytest.raises(LedgerRefused, match="outcome for unknown decision"):
            log.append("outcome", whole, now=NOW)
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        log.append("order_intent", INTENT, now=NOW)
        log.append("order_event", {"intent_id": "VEL-1", "state": "SUBMITTED", "known_at": NOW}, now=NOW)
        with pytest.raises(LedgerRefused, match="outcome is missing schema"):
            log.append("outcome", bare, now=NOW)
        with pytest.raises(LedgerRefused, match="outcome of d1: an outcome is a velocity.outcome.v1 record"):
            log.append("outcome", whole, now=NOW)
        with pytest.raises(LedgerRefused, match="says it is a config_loaded"):
            log.append("config_changed", {"kind": "config_loaded", "config_hash": "c", "previous_config_hash": "b",
                                          "changed_keys": []}, now=NOW)


# --------------------------------------------------------------------------- should-fix 7 and 10, note 11


def test_on_macos_every_sync_is_a_full_fsync_and_an_unsupported_one_falls_back(tmp_path: Path,
                                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """Should-fix 7: on macOS fsync(2) is not a write barrier, so the line, the anchor's temp file and the folder use
    fcntl(F_FULLFSYNC). A volume without it falls back to fsync; any other error is raised and breaks the object."""
    import errno
    import fcntl as fcntl_module

    from velocity_resources.persistence import durable_json
    full, plain, real_fsync = [], [], os.fsync

    def kind(fd: int) -> str:
        return "dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file"

    def fake_fcntl(fd: int, cmd: int, *args: object) -> int:
        assert cmd == 51
        if kind(fd) == "dir":
            raise OSError(errno.ENOTSUP, "not supported here")
        full.append(kind(fd))
        return 0

    monkeypatch.setattr(durable_json, "_FULLFSYNC", 51)  # F_FULLFSYNC's value on macOS (the shared helper)
    monkeypatch.setattr(fcntl_module, "fcntl", fake_fcntl)
    monkeypatch.setattr(os, "fsync", lambda fd: (plain.append(kind(fd)), real_fsync(fd))[1])
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        full.clear(), plain.clear()
        log.append("decision", DECISION, now=NOW)
        assert full == ["file", "file"] and plain == ["dir", "dir"]  # the line and the anchor; the folder falls back

    def eio(fd: int, cmd: int, *args: object) -> int:
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(fcntl_module, "fcntl", eio)
    with AppendLog.open(path) as log:
        with pytest.raises(OSError):
            log.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
        with pytest.raises(LedgerCorrupt, match="earlier write failed"):
            log.append("decision", {**DECISION, "decision_id": "d3"}, now=NOW)


def test_a_deleted_lock_lets_no_second_writer_append_beside_the_first(tmp_path: Path) -> None:
    """Should-fix 10: deleting ledger.jsonl.lock while A holds it lets B take a new lock, so A, which no longer holds
    the file at the lock's path, refuses to append and stays broken. The file never forks."""
    path = tmp_path / "ledger.jsonl"
    a = AppendLog.open(path)
    a.append("decision", DECISION, now=NOW)
    (tmp_path / "ledger.jsonl.lock").unlink()
    with AppendLog.open(path) as b:
        b.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
        with pytest.raises(LedgerCorrupt, match="lock was deleted or replaced"):
            a.append("decision", {**DECISION, "decision_id": "d3"}, now=NOW)
        with pytest.raises(LedgerCorrupt, match="earlier write failed"):
            a.append("decision", {**DECISION, "decision_id": "d3"}, now=NOW)
    a.close()
    with AppendLog.open(path) as again:
        assert [r["decision_id"] for r in again.records()] == ["d1", "d2"]


def test_a_symlink_to_the_ledger_takes_the_same_lock_and_anchor(tmp_path: Path) -> None:
    """Should-fix 10: a second name for the file is resolved, so it is the same writer slot and the same anchor."""
    path, alias = tmp_path / "ledger.jsonl", tmp_path / "alias.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        alias.symlink_to(path)
        with pytest.raises(LedgerRefused, match="already open for writing"):
            AppendLog.open(alias)
    with AppendLog.open(alias) as log:
        assert log.path == path.resolve() and len(list(log.records())) == 1
    assert not (tmp_path / "alias.jsonl.head").exists() and not (tmp_path / "alias.jsonl.lock").exists()


def test_a_lock_file_replaced_while_it_is_taken_refuses(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import fcntl as fcntl_module
    path, real_flock = tmp_path / "ledger.jsonl", fcntl_module.flock

    def flock_then_lose_it(fd: int, op: int) -> None:
        real_flock(fd, op)
        (tmp_path / "ledger.jsonl.lock").unlink()  # another opener replaced it between open() and flock()

    monkeypatch.setattr(fcntl_module, "flock", flock_then_lose_it)
    with pytest.raises(LedgerRefused, match="lock file was replaced"):
        AppendLog.open(path)


def test_a_short_anchor_write_is_never_renamed_into_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review note 11: after a short anchor write, append once returned and the next open refused as unreadable."""
    path, real_write = tmp_path / "ledger.jsonl", os.write
    log = AppendLog.open(path)
    log.append("decision", DECISION, now=NOW)
    monkeypatch.setattr(os, "write", lambda fd, data: real_write(fd, data if data.endswith(b"\n") else data[:-3]))
    with pytest.raises(LedgerCorrupt, match="head: short write"):
        log.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
    monkeypatch.setattr(os, "write", real_write)
    log.close()
    with AppendLog.open(path) as again:  # the old anchor stayed; the durable line catches up
        assert [r["decision_id"] for r in again.records()] == ["d1", "d2"]


def test_a_log_far_ahead_of_its_anchor_opens_and_says_so(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Review note 11: a crash explains one line ahead of the anchor; more opens (nothing is lost) with a warning."""
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
    old_anchor = (tmp_path / "ledger.jsonl.head").read_bytes()
    with AppendLog.open(path) as log:
        log.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
        log.append("decision", {**DECISION, "decision_id": "d3"}, now=NOW)
    (tmp_path / "ledger.jsonl.head").write_bytes(old_anchor)
    with caplog.at_level("WARNING", logger="velocity.ledger.log"), AppendLog.open(path):
        pass
    assert "2 lines ahead of its anchor" in caplog.text
    assert json.loads((tmp_path / "ledger.jsonl.head").read_text())["seq"] == 3


# --------------------------------------------------------------------------- defence in depth (Kai's mutation check)


def _legacy(path: Path, *records: tuple[str, dict]) -> None:
    """A ledger written before this package's rules, chained but never checked by them, and without an anchor."""
    prev, lines = "0" * 64, []
    for seq, (kind, rec) in enumerate(records, 1):
        full = {**json.loads(json.dumps(rec, default=str)), "kind": kind, "seq": seq, "prev_hash": prev,
                "written_at": NOW.isoformat()}
        full["hash"] = prev = _digest(full)
        lines.append(json.dumps(full, sort_keys=True, separators=(",", ":")).encode())
    path.write_bytes(b"\n".join(lines) + b"\n")


@pytest.mark.parametrize("approval, intent, words", [
    (review(mode="BACKTEST"), INTENT, "was issued in BACKTEST, not PAPER"),
    (review(approval_id="STUB-d1-1"), {**INTENT, "approval_id": "STUB-d1-1"}, "stub approval never backs an intent"),
])
def test_an_older_file_cannot_lend_another_modes_or_the_stubs_approval(tmp_path: Path, approval: dict,
                                                                         intent: dict, words: str) -> None:
    """Records written before the rules (one file per mode; no stub approval outside DEV and BACKTEST) are refused
    again at the intent itself."""
    path = tmp_path / "ledger.jsonl"
    _legacy(path, ("decision", DECISION), ("risk_review", approval))
    with AppendLog.open(path, adopt=ADOPTION) as log, pytest.raises(LedgerRefused, match=words):
        log.append("order_intent", intent, now=NOW)


def test_an_older_approvals_legs_keep_their_positions(tmp_path: Path) -> None:
    """An int leg is the executor's index into the approval's legs: a malformed leg written before the rules keeps
    its place, so index 1 is still the entry."""
    path = tmp_path / "ledger.jsonl"
    _legacy(path, ("decision", DECISION), ("risk_review", review(legs=["not a leg", LEGS[0]])))
    with AppendLog.open(path, adopt=ADOPTION) as log:
        log.append("order_intent", {**INTENT, "leg": 1}, now=NOW)


def test_a_veto_that_names_an_approval_revokes_it(tmp_path: Path) -> None:
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        log.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
        approve(log, "a1")
        log.append("risk_review", review("a1", decision_id="d2", verdict="VETOED"), now=NOW)
        with pytest.raises(LedgerRefused, match="revoked"):
            log.append("order_intent", INTENT, now=NOW)


def test_a_negative_anchor_with_any_hash_is_unreadable(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
    (tmp_path / "ledger.jsonl.head").write_text(json.dumps({"seq": -1, "hash": "a" * 64}))
    with pytest.raises(LedgerCorrupt, match="unreadable"):
        AppendLog.open(path)


class Anything(str):
    """A str subclass that says it equals anything: the kind of value plain comparisons must not trust."""

    def __eq__(self, other: object) -> bool:
        return True

    __hash__ = str.__hash__


def test_comparisons_run_on_the_stored_text_not_on_a_str_subclass(tmp_path: Path) -> None:
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        with pytest.raises(LedgerRefused, match="not the one its decision and approval name"):
            log.append("order_intent", {**INTENT, "security_id": Anything("NYSE:BBB")}, now=NOW)


def test_mappings_under_an_account_key_are_checked_by_their_own_keys(tmp_path: Path) -> None:
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", {**DECISION, "inputs": {"accounts": [{"id": "DU*****67"}]}}, now=NOW)
        with pytest.raises(LedgerRefused, match="account number in clear"):
            log.append("decision", {**DECISION, "decision_id": "d2", "inputs": {"accounts": [{"id": "DU1234567"}]}},
                       now=NOW)


# --------------------------------------------------------------------------- Juno's S11-P07 review, round 2 fixes


STOP = {**INTENT, "leg": "protective", "purpose": "PROTECTIVE", "side": "SELL", "type": "TRAIL", "limit": None,
        "trail": Decimal("5")}


def test_a_decisions_entry_backs_one_intent_across_all_its_approvals(tmp_path: Path) -> None:
    """R2-1 (P1): a decision may hold several approvals (a send-time CONFIRM; two risk objects on one ledger). Its
    entry shares are counted per decision (R3-2: by quantity), so the second approval lists its legs in another order
    and still cannot back a second entry, by role name or by index, before or after a reopen."""
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        log.append("risk_review", review("a2", stage="CONFIRM", legs=[LEGS[1], LEGS[0]]), now=NOW)
        log.append("order_intent", INTENT, now=NOW)
        for leg in ("entry", 1):
            with pytest.raises(LedgerRefused, match="decision d1's entry intents would total 20 shares, more than the "
                                                    "10 that any one of its approvals approved"):
                log.append("order_intent", {**INTENT, "intent_id": "VEL-2", "approval_id": "a2", "leg": leg}, now=NOW)
    with AppendLog.open(path) as log:
        with pytest.raises(LedgerRefused, match="decision d1's entry intents would total 20 shares"):
            log.append("order_intent", {**INTENT, "intent_id": "VEL-2", "approval_id": "a2"}, now=NOW)
        assert [r["intent_id"] for r in log.records("order_intent")] == ["VEL-1"]


def test_exit_legs_are_counted_per_decision_by_quantity(tmp_path: Path) -> None:
    """R2-1, R3-2: an EXIT's two exit legs back sells across the decision's approvals for no more shares, together,
    than one approval approved for the role: a second approval adds no shares to sell, before or after a reopen."""
    exits = [{"leg": "exit", "side": "SELL", "kind": "MOO", "approved": 4},
             {"leg": "exit", "side": "SELL", "kind": "MOO", "approved": 6}]
    sell = {**INTENT, "purpose": "EXIT", "side": "SELL", "type": "MOO", "limit": None}
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", decided("EXIT"), now=NOW)
        approve(log, "a1", "a2", legs=exits)
        log.append("order_intent", {**sell, "leg": 0, "quantity": 4}, now=NOW)
        log.append("order_intent", {**sell, "intent_id": "VEL-2", "approval_id": "a2", "leg": 1, "quantity": 6},
                   now=NOW)
        with pytest.raises(LedgerRefused, match="exit intents would total 14 shares, more than the 10"):
            log.append("order_intent", {**sell, "intent_id": "VEL-3", "approval_id": "a2", "leg": 0, "quantity": 4},
                       now=NOW)
    with AppendLog.open(path) as log:
        with pytest.raises(LedgerRefused, match="exit intents would total 11 shares, more than the 10"):
            log.append("order_intent", {**sell, "intent_id": "VEL-3", "leg": 1, "quantity": 1}, now=NOW)
        assert sum(r["quantity"] for r in log.records("order_intent")) == 10


def test_a_stop_uses_a_later_approval_only_to_amend_the_stop_it_names(tmp_path: Path) -> None:
    """R2-1: the decision's first stop uses a protective leg once. A later approval's protective leg (a ratchet's
    fresh approval, ARCHITECTURE §2.2) backs another stop only when ``amends`` names an earlier protective stop of
    the same decision, under an approval recorded before this one."""
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        log.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
        approve(log, "a1", "a2")
        approve(log, "b1", decision_id="d2")
        log.append("order_intent", INTENT, now=NOW)  # VEL-1, the entry under a1
        log.append("order_intent", {**STOP, "intent_id": "VEL-2", "approval_id": "a2"}, now=NOW)  # the first stop
        log.append("order_intent", {**INTENT, "intent_id": "VEL-D2", "approval_id": "b1", "decision_id": "d2"},
                   now=NOW)
        log.append("order_intent", {**STOP, "intent_id": "VEL-S2", "approval_id": "b1", "decision_id": "d2"}, now=NOW)
        approve(log, "a3")
        cases = [
            ({}, "decision d1 already has its protective stop VEL-2: .* names it in amends"),
            ({"amends": "VEL-1"}, "names no protective stop of decision d1"),  # the entry is not a stop
            ({"amends": "VEL-9"}, "names no protective stop of decision d1"),  # no such intent
            ({"amends": "VEL-S2"}, "names no protective stop of decision d1"),  # another decision's stop
            ({"approval_id": "a1", "amends": "VEL-2"}, "a1 is not later than approval a2"),
            ({"amends": ""}, "amends must be a non-empty string"),
        ]
        for change, words in cases:
            with pytest.raises(LedgerRefused, match=words):
                log.append("order_intent", {**STOP, "intent_id": "VEL-3", "approval_id": "a3", **change}, now=NOW)
        with pytest.raises(LedgerRefused, match="only a protective stop names a stop it amends or replaces"):
            log.append("order_intent", {**INTENT, "intent_id": "VEL-3", "approval_id": "a3", "amends": "VEL-2"},
                       now=NOW)
        log.append("order_intent", {**STOP, "intent_id": "VEL-3", "approval_id": "a3", "amends": "VEL-2"}, now=NOW)
    with AppendLog.open(path) as log:  # a3's protective leg is used now, after a reopen too
        with pytest.raises(LedgerRefused, match="approval a3 was already used for leg protective"):
            log.append("order_intent", {**STOP, "intent_id": "VEL-4", "approval_id": "a3", "amends": "VEL-2"},
                       now=NOW)
        with pytest.raises(LedgerRefused, match="decision d1's entry intents would total 20 shares"):
            log.append("order_intent", {**INTENT, "intent_id": "VEL-4", "approval_id": "a3"}, now=NOW)


@pytest.mark.parametrize("stage", ["REVIEW", "CONFIRM"])
def test_a_veto_is_final_for_its_decision(tmp_path: Path, stage: str) -> None:
    """R2-1: an approving review recorded after a VETOED review of the same decision once backed an intent. Now the
    ledger refuses the approval itself, at either stage, and writes nothing."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        log.append("risk_review", review(None, verdict="VETOED", legs=[]), now=NOW)
        before = len(list(log.records()))
        for verdict in ("APPROVED", "SHRUNK"):
            with pytest.raises(LedgerRefused, match="decision d1 has a VETOED review: a veto is final"):
                log.append("risk_review", review("a2", stage=stage, verdict=verdict), now=NOW)
        assert len(list(log.records())) == before and log.approval("a2") is None


def test_an_older_ledgers_approval_after_a_veto_never_backs_an_intent(tmp_path: Path) -> None:
    """R2-1: a ledger written before the rule may hold an approval recorded after a veto of its decision. It is
    refused again at the intent, its stop too, since it is not an approval of the stop alone (R3-1), and the lookup
    does not return it."""
    path = tmp_path / "ledger.jsonl"
    _legacy(path, ("decision", DECISION), ("risk_review", review(None, verdict="VETOED", legs=[])),
            ("risk_review", review("a2")), ("risk_review", review("a3", legs=[])))
    with AppendLog.open(path, adopt=ADOPTION) as log:
        assert log.approval("a2") is None and log.approval("a3") is None  # no legs is not "protective legs only"
        for intent in ({**INTENT, "approval_id": "a2"}, {**STOP, "approval_id": "a2"}):
            with pytest.raises(LedgerRefused, match="decision d1 has a VETOED review: a veto is final for its "
                                                    "entries and exits, and approval a2 is no later approval of its"):
                log.append("order_intent", intent, now=NOW)


@pytest.mark.parametrize("decision_id", [None, "", 7])
def test_a_reviews_decision_id_is_a_non_empty_string(tmp_path: Path, decision_id: object) -> None:
    """A veto's decision_id indexes the decision it ends, so it is a plain, non-empty str like every one-time id."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log, pytest.raises(LedgerRefused, match="non-empty string"):
        log.append("risk_review", review(None, decision_id=decision_id, verdict="VETOED", legs=[]), now=NOW)


TIF_LEGS = [{**LEGS[0], "tif": "DAY"}, {**LEGS[1], "tif": "GTC"}]


@pytest.mark.parametrize("intent, words", [
    # a market-on-open intent under the approved LMT entry: no price bound (ENTRY_UNBOUNDED, ARCHITECTURE §4)
    ({**INTENT, "type": "MOO", "limit": None}, "is a LMT order, not a MOO"),
    ({**STOP, "type": "STP", "trail": None, "stop": Decimal("240")}, "is a TRAIL order, not a STP"),
    # an entry written as a stop would escape the halts, which act on entries only (ARCHITECTURE §3.2)
    ({**INTENT, "purpose": "PROTECTIVE"}, "purpose is ENTRY, not PROTECTIVE"),
    ({**INTENT, "purpose": "EXIT"}, "purpose is ENTRY, not EXIT"),
    ({**STOP, "purpose": "ENTRY"}, "purpose is PROTECTIVE, not ENTRY"),
    ({**STOP, "purpose": "EXIT"}, "purpose is PROTECTIVE, not EXIT"),
    # the time in force, when the intent names one
    ({**INTENT, "tif": "GTC"}, "is DAY, not GTC"),
    ({**STOP, "tif": "DAY"}, "is GTC, not DAY"),
])
def test_the_intents_type_purpose_and_time_in_force_are_the_approved_legs(tmp_path: Path, intent: dict,
                                                                           words: str) -> None:
    """R2-2 (P2): the ledger compared only the side and the quantity. Now the intent's ``type`` is the approved leg's
    ``kind``, its ``purpose`` is the one of the leg's role, and a ``tif`` it names is the leg's."""
    path = tmp_path / "ledger.jsonl"
    _bought(path, reviews=(review(legs=TIF_LEGS),))
    with AppendLog.open(path) as log:
        with pytest.raises(LedgerRefused, match=words):
            log.append("order_intent", intent, now=NOW)
        assert not list(log.records("order_intent"))


def test_matching_type_purpose_and_time_in_force_are_accepted(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    _bought(path, reviews=(review(legs=TIF_LEGS),))
    with AppendLog.open(path) as log:
        log.append("order_intent", {**INTENT, "tif": "DAY"}, now=NOW)
        log.append("order_intent", {**STOP, "intent_id": "VEL-2", "tif": None}, now=NOW)  # no tif named: not compared


@pytest.mark.parametrize("leg", [
    {"leg": "entry", "side": "BUY", "approved": 10},  # no kind
    {"leg": "entry", "side": "BUY", "kind": "MKT", "approved": 10},  # not one of the engine's order types
    {"leg": "bracket", "side": "BUY", "kind": "LMT", "approved": 10},  # not a role an intent's purpose matches
])
def test_an_approved_leg_names_a_known_role_and_order_type(tmp_path: Path, leg: dict) -> None:
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        with pytest.raises(LedgerRefused, match="order type \\(kind: MOO, LMT, STP or TRAIL\\)"):
            log.append("risk_review", review(legs=[leg]), now=NOW)


def test_the_ledgers_order_types_and_purposes_are_the_engines_and_the_brokers() -> None:
    """The ledger keeps its own copies (it imports neither the engine nor the broker); this pins them."""
    from velocity.broker.types import OrderType, Purpose
    from velocity.engine.fills import Kind
    from velocity.ledger import log as ledger_log
    assert ledger_log.ORDER_TYPES == tuple(k.value for k in Kind) == tuple(t.value for t in OrderType)
    assert sorted(ledger_log.PURPOSE_OF.values()) == sorted(p.value for p in Purpose)


def _without(leg: dict, key: str) -> dict:
    return {k: v for k, v in leg.items() if k != key}


@pytest.mark.parametrize("leg, change, words", [
    ({**LEGS[0], "approved": "10"}, {}, "has no approved quantity as a whole number \\('10'\\)"),
    (_without(LEGS[0], "kind"), {}, "is a None order, not a LMT"),
    # a field missing on the older leg never matches the same field given as None on the intent
    (_without(LEGS[0], "kind"), {"type": None}, "is a None order, not a None"),
    (_without(LEGS[0], "side"), {"side": None}, "is a None, not a None"),
    ({**LEGS[0], "leg": ["entry"]}, {"leg": 0, "purpose": None}, "is the None leg, so its intent's purpose is None"),
])
def test_an_older_approval_format_is_refused_never_a_type_error(tmp_path: Path, leg: dict, change: dict,
                                                                words: str) -> None:
    """R2-5: an approval written before the rules, with ``approved`` as text, once raised ``TypeError`` at the
    quantity check. It is now ``LedgerRefused``, like an older leg without an order type, side or known role, and
    nothing is written."""
    path = tmp_path / "ledger.jsonl"
    _legacy(path, ("decision", DECISION), ("risk_review", review(legs=[leg])))
    with AppendLog.open(path, adopt=ADOPTION) as log:
        with pytest.raises(LedgerRefused, match=words):
            log.append("order_intent", {**INTENT, **change}, now=NOW)
        assert not list(log.records("order_intent"))


def test_a_second_protective_leg_in_a_later_approval_is_no_second_stop(tmp_path: Path) -> None:
    """R2-1 (Kai's self-review): a position has one protective stop, so every protective leg counts as the decision's
    one stop. A later approval that lists two protective legs cannot back a second stop beside the first without
    ``amends``, and one approval's second protective leg is not a fresh approval for an amend of its first."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1", "a2", legs=[*LEGS, LEGS[1]])
        log.append("order_intent", {**STOP, "intent_id": "VEL-1", "leg": 1}, now=NOW)
        with pytest.raises(LedgerRefused, match="decision d1 already has its protective stop VEL-1"):
            log.append("order_intent", {**STOP, "intent_id": "VEL-2", "approval_id": "a2", "leg": 2}, now=NOW)
        with pytest.raises(LedgerRefused, match="approval a1 is not later than approval a1"):
            log.append("order_intent", {**STOP, "intent_id": "VEL-2", "leg": 2, "amends": "VEL-1"}, now=NOW)
        log.append("order_intent", {**STOP, "intent_id": "VEL-2", "approval_id": "a2", "leg": 2, "amends": "VEL-1"},
                   now=NOW)


# --------------------------------------------------------------------------- Juno's S11-P07 review, round 3 fixes


STOP_ONLY = [LEGS[1]]  # a send-time CONFIRM of the protective leg alone (ARCHITECTURE §3.1)


def _event(log: AppendLog, intent_id: str, state: str) -> None:
    log.append("order_event", {"intent_id": intent_id, "state": state, "known_at": NOW}, now=NOW)


@pytest.mark.parametrize("stage", ["REVIEW", "CONFIRM"])
def test_after_any_veto_of_its_buy_a_position_still_gets_its_stop(tmp_path: Path, stage: str) -> None:
    """R3-1 (P1): the BUY is approved and its entry written; the process crashes before the stop intent. Then risk
    vetoes the decision: on restart (``ALREADY_REVIEWED``, a REVIEW) or at a send-time check (a CONFIRM). The veto
    stays final for entries and exits, but a later approval of the protective leg alone backs the position's first
    stop, an amend and a re-place, each under a fresh one, before and after a reopen, and after a second veto too
    (ADR-018 rule 4: "Protection is never blocked")."""
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        log.append("order_intent", INTENT, now=NOW)  # VEL-1, the entry; the crash comes before its stop
        log.append("risk_review", review(None, stage=stage, verdict="VETOED", legs=[]), now=NOW)
        with pytest.raises(LedgerRefused, match="approval a1 was revoked by a VETOED review"):
            log.append("order_intent", {**STOP, "intent_id": "VEL-2"}, now=NOW)
        with pytest.raises(LedgerRefused, match="a veto is final for its entries and exits, so a later review"):
            log.append("risk_review", review("a2", stage="CONFIRM"), now=NOW)  # the entry and the stop: refused
        approve(log, "a2", stage="CONFIRM", legs=STOP_ONLY)
        assert log.approval("a1") is None and log.approval("a2")["legs"] == STOP_ONLY
        with pytest.raises(LedgerRefused, match="has no single leg 'entry'"):
            log.append("order_intent", {**INTENT, "intent_id": "VEL-2", "approval_id": "a2"}, now=NOW)
        log.append("order_intent", {**STOP, "intent_id": "VEL-2", "approval_id": "a2"}, now=NOW)  # the first stop
    with AppendLog.open(path) as log:
        approve(log, "a3", "a4", stage="CONFIRM", legs=STOP_ONLY)
        with pytest.raises(LedgerRefused, match="already has its protective stop VEL-2"):
            log.append("order_intent", {**STOP, "intent_id": "VEL-3", "approval_id": "a3"}, now=NOW)
        log.append("order_intent", {**STOP, "intent_id": "VEL-3", "approval_id": "a3", "amends": "VEL-2"}, now=NOW)
        _event(log, "VEL-2", "CANCELLED")  # IBKR cancels the stop on a corporate action
        log.append("risk_review", review(None, stage="CONFIRM", verdict="VETOED", legs=[]), now=NOW)  # its check
        replace = {**STOP, "intent_id": "VEL-4", "approval_id": "a4", "replaces": "VEL-2"}
        with pytest.raises(LedgerRefused, match="approval a4 was revoked by a VETOED review"):
            log.append("order_intent", replace, now=NOW)
        approve(log, "a5", stage="CONFIRM", legs=STOP_ONLY)  # the next check passes: the stop is re-placed
        log.append("order_intent", {**replace, "approval_id": "a5"}, now=NOW)
    with AppendLog.open(path) as log:
        assert log.approval("a5") is not None and log.approval("a4") is None
        with pytest.raises(LedgerRefused, match="approval a1 was revoked"):
            log.append("order_intent", {**INTENT, "intent_id": "VEL-5", "quantity": 1}, now=NOW)
        assert [r["intent_id"] for r in log.records("order_intent")] == ["VEL-1", "VEL-2", "VEL-3", "VEL-4"]


def test_a_stop_in_a_final_state_is_re_placed_once_by_a_new_order_that_names_it(tmp_path: Path) -> None:
    """R3-1, Juno's probe B5: IBKR rejects or cancels the working stop. The re-place is a new order, so it cannot
    name ``amends`` (``place`` refuses it, ``IS_AN_AMEND``): it names the stop it replaces in ``replaces``, under a
    fresh approval, once that stop is in a final state, and each stop is re-placed once, so a position never has
    two stops working (ADR-018 rules 3 and 4)."""
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        log.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
        approve(log, "a1", "a2")
        approve(log, "b1", decision_id="d2")
        log.append("order_intent", INTENT, now=NOW)  # VEL-1, the entry under a1
        log.append("order_intent", {**STOP, "intent_id": "VEL-2", "approval_id": "a2"}, now=NOW)  # the stop
        log.append("order_intent", {**STOP, "intent_id": "VEL-S2", "approval_id": "b1", "decision_id": "d2"}, now=NOW)
        _event(log, "VEL-S2", "CANCELLED")
        approve(log, "a3", "a4", stage="CONFIRM", legs=STOP_ONLY)
        approve(log, "a5")  # an entry and a stop, for the entry case below
        replace = {**STOP, "intent_id": "VEL-3", "approval_id": "a3", "replaces": "VEL-2"}
        with pytest.raises(LedgerRefused, match="stop VEL-2 is not sent, not in a final state"):
            log.append("order_intent", replace, now=NOW)
        for state in ("SUBMISSION_PENDING", "ACKNOWLEDGED", "UNKNOWN", "CANCEL_PENDING"):
            _event(log, "VEL-2", state)
            with pytest.raises(LedgerRefused, match=f"stop VEL-2 is {state}, not in a final state"):
                log.append("order_intent", replace, now=NOW)
        _event(log, "VEL-2", "REJECTED")
        # Juno's round 4, R4-4: a3 was recorded before the REJECTED that ended the stop, so risk's check behind it
        # never saw what ended it (S13-P07); the re-place takes an approval recorded after that event
        with pytest.raises(LedgerRefused, match="approval a3 was recorded before seq .* the latest event or amend of "
                                                "the stop VEL-2 it replaces"):
            log.append("order_intent", replace, now=NOW)
        approve(log, "a3b", "a4b", stage="CONFIRM", legs=STOP_ONLY)
        replace = {**replace, "approval_id": "a3b"}
        cases = [
            ({"replaces": None}, "already has its protective stop VEL-2: .* in replaces once it is in a final state"),
            ({"replaces": "VEL-1"}, "replaces VEL-1 names no protective stop of decision d1"),  # the entry
            ({"replaces": "VEL-S2"}, "replaces VEL-S2 names no protective stop of decision d1"),  # another decision's
            ({"replaces": "VEL-9"}, "replaces VEL-9 names no protective stop"),  # no such intent
            ({"replaces": ""}, "replaces must be a non-empty string"),
            ({"amends": "VEL-2"}, "amends a working stop \\(amends\\) or replaces .* not both"),
            ({"approval_id": "a1"}, "approval a1 is not later than approval a2 of the stop VEL-2 it replaces"),
        ]
        for change, words in cases:
            with pytest.raises(LedgerRefused, match=words):
                log.append("order_intent", {**replace, **change}, now=NOW)
        with pytest.raises(LedgerRefused, match="only a protective stop names a stop it amends or replaces"):
            log.append("order_intent", {**INTENT, "intent_id": "VEL-3", "approval_id": "a5", "replaces": "VEL-2"},
                       now=NOW)
        log.append("order_intent", replace, now=NOW)  # VEL-3, the re-place
        with pytest.raises(LedgerRefused, match="stop VEL-2 was already replaced"):
            log.append("order_intent", {**replace, "intent_id": "VEL-4", "approval_id": "a4b"}, now=NOW)
    with AppendLog.open(path) as log:  # the same after a reopen
        with pytest.raises(LedgerRefused, match="stop VEL-2 was already replaced"):
            log.append("order_intent", {**replace, "intent_id": "VEL-4", "approval_id": "a4b"}, now=NOW)
        with pytest.raises(LedgerRefused, match="stop VEL-3 is not sent, not in a final state"):
            log.append("order_intent", {**replace, "intent_id": "VEL-4", "approval_id": "a4b", "replaces": "VEL-3"},
                       now=NOW)
        _event(log, "VEL-2", "ERROR")  # a late status for it (ARCHITECTURE §5.1): replaced, it is still no stop
        with pytest.raises(LedgerRefused, match="stop VEL-2 is replaced: a stop in a final state is re-placed"):
            log.append("order_intent", {**STOP, "intent_id": "VEL-4", "approval_id": "a4b", "amends": "VEL-2"},
                       now=NOW)
        log.append("order_intent", {**STOP, "intent_id": "VEL-4", "approval_id": "a4b", "amends": "VEL-3"}, now=NOW)
        _event(log, "VEL-3", "CANCELLED")
        _event(log, "VEL-4", "CANCELLED")
        approve(log, "a6", "a7", stage="CONFIRM", legs=STOP_ONLY)
        with pytest.raises(LedgerRefused, match="stop VEL-3 is CANCELLED: a stop in a final state is re-placed"):
            log.append("order_intent", {**STOP, "intent_id": "VEL-5", "approval_id": "a7", "amends": "VEL-3"},
                       now=NOW)
        with pytest.raises(LedgerRefused, match="replaces VEL-4 names an amend: .* a re-place the stop order it"):
            log.append("order_intent", {**replace, "intent_id": "VEL-5", "approval_id": "a6", "replaces": "VEL-4"},
                       now=NOW)
        log.append("order_intent", {**replace, "intent_id": "VEL-5", "approval_id": "a6", "replaces": "VEL-3"},
                   now=NOW)


@pytest.mark.parametrize("states, final", [
    (("ACKNOWLEDGED", "FILLED"), True), (("ACKNOWLEDGED", "CANCELLED"), True),
    (("SUBMISSION_PENDING", "REJECTED"), True), (("EXPIRED",), True), (("UNKNOWN", "ABANDONED"), True),
    (("ACKNOWLEDGED", "CANCELLED", "ERROR"), False),  # a fill or status after a terminal state (ARCHITECTURE §5.1)
    (("SUBMITTED",), False), (("PARTIALLY_FILLED",), False), ((), False),
])
def test_a_re_place_needs_its_stops_latest_state_to_be_final(tmp_path: Path, states: tuple[str, ...],
                                                              final: bool) -> None:
    """R3-1: ARCHITECTURE §5.1's terminal states, read from the stop's latest order_event."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        log.append("order_intent", {**STOP, "intent_id": "VEL-1"}, now=NOW)
        for state in states:
            _event(log, "VEL-1", state)
        approve(log, "a2", stage="CONFIRM", legs=STOP_ONLY)
        replace = {**STOP, "intent_id": "VEL-2", "approval_id": "a2", "replaces": "VEL-1"}
        if final:
            log.append("order_intent", replace, now=NOW)
        else:
            with pytest.raises(LedgerRefused, match="not in a final state"):
                log.append("order_intent", replace, now=NOW)


def _exit(kind: str, approved: int) -> dict:
    return {"leg": "exit", "side": "SELL", "kind": kind, "approved": approved}


SELL = {**INTENT, "purpose": "EXIT", "side": "SELL", "type": "MOO", "limit": None}  # an exit leg's intent


@pytest.mark.parametrize("action, approvals, tries, total", [
    # B1: a2 lists a1's exit legs in another order; the 6-share leg once backed one sell under each (SELL 12 of 10)
    ("EXIT", {"a1": [_exit("MOO", 4), _exit("MOO", 6)], "a2": [_exit("MOO", 6), _exit("MOO", 4)]},
     [("a1", 1, 6, True), ("a2", 0, 6, False), ("a2", 1, 4, True)], 10),
    # B2 and B3: a CONFIRM lists only the MOO; its 6 and a1's LMT 4 are one exit of 10, a second 6 is refused
    ("EXIT", {"a1": [_exit("LMT", 4), _exit("MOO", 6)], "a2": [_exit("MOO", 6)]},
     [("a2", 0, 6, True), ("a1", 1, 6, False), ("a1", 0, 4, True)], 10),
    # B10: equal sizes in another order stay bounded
    ("EXIT", {"a1": [_exit("MOO", 4), _exit("MOO", 4)], "a2": [_exit("MOO", 4), _exit("MOO", 4)]},
     [("a1", 0, 4, True), ("a2", 0, 4, True), ("a2", 1, 4, False), ("a1", 1, 4, False)], 8),
    # a send-time CONFIRM that shrank the exit: one approval's total, not the sum of both
    ("EXIT", {"a1": [_exit("MOO", 10)], "a2": [_exit("MOO", 6)]}, [("a1", 0, 10, True), ("a2", 0, 6, False)], 10),
    # a role's total counts that role's legs only: a protective SELL beside the exit adds nothing to sell
    ("EXIT", {"a1": [_exit("MOO", 10), LEGS[1]], "a2": [_exit("MOO", 10)]},
     [("a1", 0, 10, True), ("a2", 0, 10, False)], 10),
    # B6: a partial first entry may be finished under a second approval, up to the one approval's 10
    ("BUY", {"a1": LEGS, "a2": LEGS}, [("a1", 0, 5, True), ("a2", 0, 6, False), ("a2", 0, 5, True)], 10),
])
def test_a_decisions_entries_and_exits_are_capped_by_quantity_in_any_order_or_subset(
        tmp_path: Path, action: str, approvals: dict, tries: list, total: int) -> None:
    """R3-2 (P2): legs were counted by their place among the role's legs, which is not stable across approvals: two
    approvals listing the same exit legs in another order, or a CONFIRM listing some of them, let one EXIT sell 12 of
    10 held (SC-1). Now a decision's intents of a role total no more than the most one approval approved for it."""
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", decided(action), now=NOW)
        for approval_id, legs in approvals.items():
            approve(log, approval_id, legs=legs)
        role = "entry" if action == "BUY" else "exit"
        cap = max(sum(g["approved"] for g in legs if g["leg"] == role) for legs in approvals.values())
        used = 0
        for n, (approval_id, leg, quantity, accepted) in enumerate(tries, 1):
            approved = approvals[approval_id][leg]
            intent = {**INTENT, "intent_id": f"VEL-{n}", "approval_id": approval_id, "leg": leg,
                      "purpose": PURPOSE_OF[approved["leg"]], "side": approved["side"], "type": approved["kind"],
                      "quantity": quantity}
            if accepted:
                log.append("order_intent", intent, now=NOW)
                used += quantity
            else:
                with pytest.raises(LedgerRefused, match=f"intents would total {used + quantity} shares, more than "
                                                        f"the {cap} that any one of its approvals approved"):
                    log.append("order_intent", intent, now=NOW)
    with AppendLog.open(path) as log:
        assert sum(r["quantity"] for r in log.records("order_intent")) == total


def test_a_revoked_approval_never_widens_a_decisions_cap(tmp_path: Path) -> None:
    """R3-2: the cap is the most one *unrevoked* approval approved. A veto that names an approval revokes it (here
    one recorded for another decision, Juno's B7), so its larger total no longer lets the others sell more."""
    exits = [_exit("MOO", 2), _exit("MOO", 2)]
    sell = {**SELL, "quantity": 2}
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", decided("EXIT"), now=NOW)
        log.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
        approve(log, "a1", legs=[_exit("MOO", 10)])
        approve(log, "a2", "a3", legs=exits)
        log.append("risk_review", review("a1", decision_id="d2", verdict="VETOED", legs=[]), now=NOW)
        log.append("order_intent", {**sell, "approval_id": "a2", "leg": 0}, now=NOW)
        log.append("order_intent", {**sell, "intent_id": "VEL-2", "approval_id": "a2", "leg": 1}, now=NOW)
        with pytest.raises(LedgerRefused, match="exit intents would total 6 shares, more than the 4"):
            log.append("order_intent", {**sell, "intent_id": "VEL-3", "approval_id": "a3", "leg": 0}, now=NOW)


def test_an_older_stop_whose_approval_was_never_recorded_is_never_amended_or_re_placed(tmp_path: Path) -> None:
    """R3-4 (Juno's surviving mutant M22): a ledger written before the rules may hold a stop intent whose approval was
    never recorded. No approval is later than an unknown one, so neither an amend nor a re-place of it is taken, and
    it still counts as the position's stop: the operator repairs that ledger first (docs/runbooks/LEDGER_REPAIR.md)."""
    path = tmp_path / "ledger.jsonl"
    _legacy(path, ("decision", DECISION), ("order_intent", {**STOP, "approval_id": "a0"}),
            ("order_event", {"intent_id": "VEL-1", "state": "CANCELLED", "known_at": NOW}))
    with AppendLog.open(path, adopt=ADOPTION) as log:
        approve(log, "a1", legs=STOP_ONLY)
        for field in ("amends", "replaces"):
            with pytest.raises(LedgerRefused, match=f"approval a1 is not later than approval a0 of the stop VEL-1 it "
                                                    f"{field}"):
                log.append("order_intent", {**STOP, "intent_id": "VEL-2", "approval_id": "a1", field: "VEL-1"},
                           now=NOW)
        with pytest.raises(LedgerRefused, match="already has its protective stop VEL-1"):
            log.append("order_intent", {**STOP, "intent_id": "VEL-2", "approval_id": "a1"}, now=NOW)


def test_an_older_intent_without_a_whole_number_of_shares_ends_its_role(tmp_path: Path) -> None:
    """R3-2: shares that cannot be counted are never treated as none. An older exit intent with its quantity as text
    leaves the decision's exits unbounded, so no later exit intent of that decision is taken."""
    path = tmp_path / "ledger.jsonl"
    exits = [_exit("MOO", 4), _exit("MOO", 6)]
    _legacy(path, ("decision", decided("EXIT")), ("risk_review", review(legs=exits)),
            ("order_intent", {**SELL, "leg": 0, "quantity": "4"}))
    with AppendLog.open(path, adopt=ADOPTION) as log:
        with pytest.raises(LedgerRefused, match="VEL-1, an earlier exit intent of decision d1, has no whole number of "
                                                "shares \\('4'\\)"):
            log.append("order_intent", {**SELL, "intent_id": "VEL-2", "leg": 1, "quantity": 1}, now=NOW)


def test_an_older_approvals_text_quantity_adds_nothing_to_a_cap_and_never_raises(tmp_path: Path) -> None:
    """R3-2 with R2-5: an older approval of the decision with ``approved`` as text counts 0 towards the cap (it can
    only lower it) and is never a TypeError; the decision's newer approval still backs its own exit."""
    path = tmp_path / "ledger.jsonl"
    sell = {**SELL, "approval_id": "a2", "leg": 0}
    _legacy(path, ("decision", decided("EXIT")),
            ("risk_review", review(legs=[{**_exit("MOO", 10), "approved": "10"}])))
    with AppendLog.open(path, adopt=ADOPTION) as log:
        approve(log, "a2", legs=[_exit("MOO", 4)])
        log.append("order_intent", {**sell, "quantity": 4}, now=NOW)
        with pytest.raises(LedgerRefused, match="has no approved quantity as a whole number \\('10'\\)"):
            log.append("order_intent", {**sell, "intent_id": "VEL-2", "approval_id": "a1", "quantity": 1}, now=NOW)


# --------------------------------------------------------------------------- Kai's self-review of the round 3 fixes


@pytest.mark.parametrize("leg", [
    {"leg": "protective", "side": "BUY", "kind": "MOO", "approved": 100},  # an entry labelled as a stop
    {"leg": "protective", "side": "SELL", "kind": "LMT", "approved": 10},  # not a stop order
    {"leg": "entry", "side": "SELL", "kind": "LMT", "approved": 10},  # a short sale (SC-1)
    {"leg": "exit", "side": "BUY", "kind": "MOO", "approved": 10},
])
@pytest.mark.parametrize("vetoed", [False, True])
def test_an_approved_leg_is_long_or_flat_and_a_stop_is_a_sell_stop(tmp_path: Path, leg: dict, vetoed: bool) -> None:
    """After a veto only a protective-only approval is taken (R3-1), so the role alone must not let a BUY through:
    each leg is its role's side, and a protective leg a SELL STP or TRAIL, as ``velocity.orchestrator.Leg`` builds
    them. Refused at the review, and at the intent for an older ledger's approval."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        if vetoed:
            log.append("risk_review", review(None, verdict="VETOED", legs=[]), now=NOW)
        with pytest.raises(LedgerRefused, match="long or flat \\(SC-1\\)"):
            log.append("risk_review", review("a2", legs=[leg]), now=NOW)
    path = tmp_path / "older.jsonl"
    vetoes = (("risk_review", review(None, verdict="VETOED", legs=[])),) if vetoed else ()
    _legacy(path, ("decision", DECISION), *vetoes, ("risk_review", review("a2", legs=[leg])))
    intent = {**INTENT, "approval_id": "a2", "leg": 0, "purpose": PURPOSE_OF[leg["leg"]], "side": leg["side"],
              "type": leg["kind"], "quantity": 10}
    words = "a veto is final" if vetoed and leg["leg"] != "protective" else "long or flat \\(SC-1\\)"
    with AppendLog.open(path, adopt=ADOPTION) as log, pytest.raises(LedgerRefused, match=words):
        log.append("order_intent", intent, now=NOW)


@pytest.mark.parametrize("change", [
    {"security_id": "NYSE:BBB"}, {"mode": "BACKTEST"}, {"approval_id": "STUB-d1-1"},
    {"legs": [{**_exit("MOO", 100), "side": "BUY"}]},  # an exit leg that is a BUY
])
def test_an_approval_that_could_never_back_an_intent_never_widens_the_cap(tmp_path: Path, change: dict) -> None:
    """R3-2: an older approval of the decision for another security, another mode, the stub's in PAPER, or with an
    exit leg on the wrong side, backs no intent, so its larger total does not let the decision's real approvals sell
    more than one of them approved."""
    path = tmp_path / "ledger.jsonl"
    _legacy(path, ("decision", decided("EXIT")),
            ("risk_review", review(**{"legs": [_exit("MOO", 100)], **change})))
    with AppendLog.open(path, adopt=ADOPTION) as log:
        approve(log, "a2", "a3", legs=[_exit("MOO", 10)])
        log.append("order_intent", {**SELL, "approval_id": "a2", "leg": 0}, now=NOW)
        with pytest.raises(LedgerRefused, match="exit intents would total 20 shares, more than the 10"):
            log.append("order_intent", {**SELL, "intent_id": "VEL-2", "approval_id": "a3", "leg": 0}, now=NOW)


def test_after_a_veto_a_stop_needs_the_decisions_entry(tmp_path: Path) -> None:
    """R3-1 opens a stop path after a veto. A BUY vetoed before any entry was written holds no position, so its
    protective-only approval backs no stop (a SELL stop on no shares would short, SC-1)."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        log.append("risk_review", review(None, verdict="VETOED", legs=[]), now=NOW)
        approve(log, "a1", stage="CONFIRM", legs=STOP_ONLY)
        with pytest.raises(LedgerRefused, match="has a VETOED review and no entry intent: there is no position"):
            log.append("order_intent", STOP, now=NOW)


def test_a_stop_belongs_to_the_buy_decision(tmp_path: Path) -> None:
    """One stop per position is counted per decision, so a stop is only ever a BUY decision's: a TRIM or EXIT
    approval that lists a protective leg never places a second stop beside the BUY's (ARCHITECTURE §2.2)."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", decided("EXIT"), now=NOW)
        approve(log, "a1", legs=[_exit("MOO", 10), LEGS[1]])
        with pytest.raises(LedgerRefused, match="no protective stop under a EXIT decision"):
            log.append("order_intent", {**STOP, "leg": 1}, now=NOW)


# --------------------------------------------------------------------------- Juno's S11-P07 review, rounds 4 and 5


def test_an_amend_names_the_stop_order_never_another_amend(tmp_path: Path) -> None:
    """R4-2, Juno's probe C3: an amend is no order of its own (IBKR's ``orderRef`` stays the stop's, ARCHITECTURE
    §4.2), so ``amends``, like ``replaces``, names a stop order and never an amend. Before the cancel a second ratchet
    names the stop, not the first ratchet; after the stop is cancelled and re-placed, an amend of the old stop's
    amend would name an order that no longer works, before and after a reopen."""
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        log.append("order_intent", INTENT, now=NOW)  # VEL-1, the entry
        log.append("order_intent", {**STOP, "intent_id": "VEL-2"}, now=NOW)  # the stop
        approve(log, "a2", stage="CONFIRM", legs=STOP_ONLY)
        log.append("order_intent", {**STOP, "intent_id": "VEL-3", "approval_id": "a2", "amends": "VEL-2"}, now=NOW)
        approve(log, "a3", stage="CONFIRM", legs=STOP_ONLY)  # each approval after what last changed the stop (R4-4)
        ratchet = {**STOP, "intent_id": "VEL-4", "approval_id": "a3"}
        with pytest.raises(LedgerRefused, match="amends VEL-3 names an amend: an amend names the stop order it"):
            log.append("order_intent", {**ratchet, "amends": "VEL-3"}, now=NOW)
        log.append("order_intent", {**ratchet, "amends": "VEL-2"}, now=NOW)  # the second ratchet names the stop
        _event(log, "VEL-2", "CANCELLED")  # IBKR cancels the stop
        approve(log, "a4", stage="CONFIRM", legs=STOP_ONLY)
        log.append("order_intent", {**STOP, "intent_id": "VEL-5", "approval_id": "a4", "replaces": "VEL-2"}, now=NOW)
        approve(log, "a5", stage="CONFIRM", legs=STOP_ONLY)
    with AppendLog.open(path) as log:
        amend = {**STOP, "intent_id": "VEL-6", "approval_id": "a5"}
        for named in ("VEL-3", "VEL-4"):  # probe C3: the amends of the cancelled and replaced VEL-2
            with pytest.raises(LedgerRefused, match=f"amends {named} names an amend"):
                log.append("order_intent", {**amend, "amends": named}, now=NOW)
        with pytest.raises(LedgerRefused, match="replaces VEL-3 names an amend"):  # the control
            log.append("order_intent", {**amend, "replaces": "VEL-3"}, now=NOW)
        log.append("order_intent", {**amend, "amends": "VEL-5"}, now=NOW)  # the working re-placed stop
        assert [r["intent_id"] for r in log.records("order_intent")] == [f"VEL-{n}" for n in range(1, 7)]


def test_an_fsync_error_on_the_ledger_line_alone_leaves_the_anchor_behind(tmp_path: Path,
                                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """R5-2 (round 5, mutant N9): only the log file's own sync fails, a real EIO on that one file, so the anchor's
    sync would pass. The append still raises and breaks the object, and the anchor still names the last synced line
    (seq 2): it never names a line that may not be on disk."""
    path, real_fsync, failed = tmp_path / "ledger.jsonl", os.fsync, []
    anchor = path.with_name(path.name + ".head")
    monkeypatch.setattr(durable_json, "_FULLFSYNC", None)  # the fsync path on every OS
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        approve(log, "a1")
        anchored = json.loads(anchor.read_text())
        assert anchored == {"seq": 2, "hash": log.head}

        def eio_on_the_log(fd: int) -> None:
            if os.path.samestat(os.fstat(fd), os.stat(path)):
                failed.append(fd)
                raise OSError(errno.EIO, "Input/output error")
            real_fsync(fd)
        monkeypatch.setattr(os, "fsync", eio_on_the_log)
        with pytest.raises(OSError, match="Input/output error"):
            log.append("order_intent", INTENT, now=NOW)
        assert len(failed) == 1 and json.loads(anchor.read_text()) == anchored  # still seq 2
        monkeypatch.setattr(os, "fsync", real_fsync)
        with pytest.raises(LedgerCorrupt, match="earlier write failed"):
            log.append("order_intent", INTENT, now=NOW)
    assert len(path.read_bytes().splitlines()) == 3  # the unsynced line stays last; no line reuses its seq
