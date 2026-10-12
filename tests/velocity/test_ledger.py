"""The append-only, hash-chained, fsynced ledger (S11-P02): torn writes, edits, a second writer and second uses
fail closed. Truncating the tail is not detected yet (review F4)."""

from __future__ import annotations

import datetime as dt
import json
import os
import stat
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from velocity.ledger import AppendLog, LedgerCorrupt, LedgerRefused
from velocity.ledger.log import _digest, canonical

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 10, 12, 20, 0, tzinfo=UTC)
DECISION = {"decision_id": "d1", "as_of": dt.date(2026, 10, 12), "security_id": "NYSE:LHX", "con_id": 371886040,
            "action": "NO_TRADE", "reasons": [{"code": "RESEARCH_STALE", "text": "report older than 14 days"}],
            "inputs": {"run_id": None}, "mode": "BACKTEST", "engine_version": "0.1", "config_hash": "c" * 64,
            "research_engine_key": None, "feature_versions": {"trend": "trend.v1"}, "feature_snapshot_ref": "f" * 64,
            "strategy_version": "control", "regime": None, "portfolio_state_ref": "p", "risk_state_ref": "r",
            "model_id": None, "model_version": None, "prediction": None, "calibration": None}
INTENT = {"intent_id": "VEL-1", "approval_id": "a1", "decision_id": "d1", "leg": "entry", "purpose": "ENTRY",
          "security_id": "NYSE:LHX", "side": "BUY", "type": "LMT", "quantity": 10, "limit": Decimal("250.10"),
          "mode": "PAPER"}


def approve(log: AppendLog, *approval_ids: str) -> None:
    """Record risk approvals, as velocity.risk will before any intent (review F8)."""
    for aid in approval_ids:
        log.append("risk_review", {"decision_id": "d1", "approval_id": aid, "stage": "REVIEW", "verdict": "APPROVED",
                                   "mode": "PAPER", "risk_hash": "r" * 64}, now=NOW)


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
    path.write_text(path.read_text().replace('"NO_TRADE"', '"BUY"', 1))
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
    monkeypatch.setattr(os, "fsync", spy)
    path = tmp_path / "new" / "deeper" / "ledger.jsonl"
    with AppendLog.open(path) as log:
        assert synced == ["dir", "dir"]  # the parents of the two folders open() created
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
    AppendLog.open(path, adopt=True).close()
    AppendLog.open(path).close()


def test_intents_need_their_decision_and_approval_and_fills_their_intent(tmp_path: Path) -> None:
    with AppendLog.open(tmp_path / "l.jsonl") as log:
        with pytest.raises(LedgerRefused, match="unknown decision"):
            log.append("order_intent", INTENT, now=NOW)
        log.append("decision", DECISION, now=NOW)
        with pytest.raises(LedgerRefused, match="only risk approves"):
            log.append("order_intent", INTENT, now=NOW)
        log.append("risk_review", {"decision_id": "d1", "approval_id": "a1", "stage": "REVIEW", "verdict": "VETOED",
                                   "mode": "PAPER", "risk_hash": "r" * 64}, now=NOW)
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
