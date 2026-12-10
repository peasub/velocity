"""S11-P07: Juno's independent checks of the ledger's head anchor and cross-record checks (review 2026-10-15).

These pin paths that ``test_ledger.py`` leaves open (each one survived a mutant of ``velocity/ledger/log.py``): the
anchor catching up after a crash, another history of the same length, the atomic anchor rename, approvals after a
reopen (a veto never becomes one; SHRUNK does), string-only ids, a failed anchor write, the F/DF prefixes and
space-separated times, ``adopt`` never overriding an anchor, and a deleted log beside its anchor. Each test passes on
the reviewed code. The open defects of the review (docs/reviews/S11-P07_REVIEW_2026-10-15.md) are not pinned here.

Changes (Kai, 2026-11-06, while fixing the review; each test keeps its purpose):
- a new ledger now gets a seq-0 anchor when it is opened (should-fix 6), so the atomic-rename test expects that
  rename too;
- an approving review names its security, session and approved legs, and a later veto of a decision revokes its
  approvals (should-fix 5): ``REVIEW`` carries those fields, and the reopen test gives each review its own decision.

Changes (Kai, 2026-11-06, round 2; each test keeps its purpose):
- an approved leg names its order type, and the intent's ``type`` must be it (round 2, R2-2): ``REVIEW``'s entry leg
  carries ``kind`` ``LMT``, the type of ``INTENT``.
"""

from __future__ import annotations

import datetime as dt
import errno
import json
import os
from decimal import Decimal
from pathlib import Path

import pytest

from velocity.ledger import AppendLog, LedgerCorrupt, LedgerRefused

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 10, 15, 20, 0, tzinfo=UTC)
DECISION = {"decision_id": "d1", "as_of": dt.date(2026, 10, 15), "security_id": "NYSE:LHX", "action": "BUY",
            "reasons": [{"code": "X", "text": "probe"}], "inputs": {}, "mode": "PAPER", "engine_version": "0.1",
            "config_hash": "c" * 64, "research_engine_key": None, "feature_versions": {}, "feature_snapshot_ref": "f",
            "strategy_version": "s", "regime": None, "portfolio_state_ref": "p", "risk_state_ref": "r",
            "model_id": None, "model_version": None, "prediction": None, "calibration": None,
            # the decision's own entry: the ledger reads the whole decision on append (S14-P02, Juno's P3-1)
            "legs": [{"leg": "entry", "side": "BUY", "kind": "LMT", "quantity": 10, "limit": Decimal("100"),
                      "stop": None, "trail": None, "tif": "DAY"}]}
REVIEW = {"decision_id": "d1", "approval_id": "a1", "stage": "REVIEW", "verdict": "APPROVED", "mode": "PAPER",
          "risk_hash": "r" * 64, "security_id": "NYSE:LHX", "valid_for_session": dt.date(2026, 10, 15),
          "legs": [{"leg": "entry", "side": "BUY", "kind": "LMT", "approved": 10}]}
INTENT = {"intent_id": "VEL-1", "approval_id": "a1", "decision_id": "d1", "leg": "entry", "purpose": "ENTRY",
          "security_id": "NYSE:LHX", "side": "BUY", "type": "LMT", "quantity": 10, "limit": Decimal("250.10"),
          "mode": "PAPER"}
FILL = {"intent_id": "VEL-1", "exec_id": "e1", "quantity": 10, "price": Decimal("250"), "commission": Decimal("1"),
        "executed_at": NOW, "known_at": NOW}


class Crash(BaseException):
    """The process dies here: nothing after this point runs."""


def _anchor_seq(path: Path) -> int:
    return json.loads(path.with_name(path.name + ".head").read_text())["seq"]


def _approved(path: Path, *approval_ids: str) -> None:
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
        for aid in approval_ids:
            log.append("risk_review", {**REVIEW, "approval_id": aid}, now=NOW)


def test_a_crash_between_a_durable_line_and_its_anchor_catches_up_on_reopen(tmp_path: Path,
                                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "ledger.jsonl"
    _approved(path, "a1")
    real_replace = os.replace

    def crash(src: object, dst: object) -> None:
        raise Crash("power cut before the anchor rename")

    log = AppendLog.open(path)
    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(Crash):
        log.append("order_intent", INTENT, now=NOW)
    monkeypatch.setattr(os, "replace", real_replace)
    log.close()
    assert len(path.read_bytes().splitlines()) == 3 and _anchor_seq(path) == 2  # the line is durable, the anchor is not
    with AppendLog.open(path) as again:  # a later line ahead of its anchor: catch up, never refuse
        assert again.intent_used("VEL-1")
    assert _anchor_seq(path) == 3
    path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[:2]))
    with pytest.raises(LedgerCorrupt, match="behind its anchor"):  # once caught up, losing that line is detected
        AppendLog.open(path)


@pytest.mark.parametrize("lines", [3, 4])
def test_another_history_as_long_or_longer_refuses(tmp_path: Path, lines: int) -> None:
    path, other = tmp_path / "ledger.jsonl", tmp_path / "other" / "ledger.jsonl"
    with AppendLog.open(path) as log:
        for n in (1, 2, 3):
            log.append("decision", {**DECISION, "decision_id": f"d{n}"}, now=NOW)
    with AppendLog.open(other) as log:
        for n in range(1, lines + 1):
            log.append("decision", {**DECISION, "decision_id": f"x{n}"}, now=NOW)
    path.write_bytes(other.read_bytes())  # e.g. another mode's ledger copied over this one
    with pytest.raises(LedgerCorrupt, match="different history"):
        AppendLog.open(path)


def test_the_anchor_is_replaced_atomically(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path, renames, real_replace = tmp_path / "ledger.jsonl", [], os.replace

    def spy(src: object, dst: object) -> None:
        renames.append((Path(str(src)).name, Path(str(dst)).name))
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", spy)
    with AppendLog.open(path) as log:
        log.append("decision", DECISION, now=NOW)
    assert renames == [("ledger.jsonl.head.tmp", "ledger.jsonl.head")] * 2  # the seq-0 anchor, then the line's
    assert not (tmp_path / "ledger.jsonl.head.tmp").exists()


def test_approvals_survive_a_reopen_a_veto_never_becomes_one_and_shrunk_is_one(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    with AppendLog.open(path) as log:
        for n in (1, 2, 3, 4):  # one decision per review: a veto of a decision revokes its approvals (should-fix 5)
            log.append("decision", {**DECISION, "decision_id": f"d{n}"}, now=NOW)
        log.append("risk_review", REVIEW, now=NOW)
        log.append("risk_review", {**REVIEW, "decision_id": "d2", "approval_id": "a2", "verdict": "VETOED"}, now=NOW)
        log.append("risk_review", {**REVIEW, "decision_id": "d3", "approval_id": "a3", "verdict": "SHRUNK"}, now=NOW)
        log.append("risk_review", {**REVIEW, "decision_id": "d4", "approval_id": "a4", "verdict": "SHRUNK"}, now=NOW)
        log.append("order_intent", {**INTENT, "intent_id": "VEL-4", "approval_id": "a4", "decision_id": "d4"}, now=NOW)
    with AppendLog.open(path) as log:
        with pytest.raises(LedgerRefused, match="only risk approves"):
            log.append("order_intent", {**INTENT, "intent_id": "VEL-2", "approval_id": "a2", "decision_id": "d2"},
                       now=NOW)
        log.append("order_intent", INTENT, now=NOW)
        log.append("order_intent", {**INTENT, "intent_id": "VEL-3", "approval_id": "a3", "decision_id": "d3"},
                   now=NOW)


@pytest.mark.parametrize("kind, field, value", [
    ("decision", "decision_id", None), ("decision", "decision_id", ""), ("decision", "decision_id", 7),
    ("fill", "exec_id", None), ("fill", "exec_id", ""), ("fill", "exec_id", 7),
])
def test_decision_and_exec_ids_are_non_empty_strings(tmp_path: Path, kind: str, field: str, value: object) -> None:
    path = tmp_path / "ledger.jsonl"
    _approved(path, "a1")
    with AppendLog.open(path) as log:
        log.append("order_intent", INTENT, now=NOW)
        record = {**(DECISION if kind == "decision" else FILL), field: value}
        with pytest.raises(LedgerRefused, match="non-empty string"):
            log.append(kind, record, now=NOW)


def test_a_failed_anchor_write_breaks_the_object_and_the_durable_line_counts(tmp_path: Path,
                                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "ledger.jsonl"
    _approved(path, "a1", "a2")
    real_open = os.open

    def enospc(name: object, *args: object, **kwargs: object) -> int:
        if str(name).endswith(".head.tmp"):
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_open(name, *args, **kwargs)  # type: ignore[arg-type]

    log = AppendLog.open(path)
    monkeypatch.setattr(os, "open", enospc)
    with pytest.raises(OSError):
        log.append("order_intent", INTENT, now=NOW)
    monkeypatch.setattr(os, "open", real_open)
    with pytest.raises(LedgerCorrupt, match="earlier write failed"):  # never a second VEL-1 from this object
        log.append("order_intent", INTENT, now=NOW)
    log.close()
    with AppendLog.open(path) as again:
        with pytest.raises(LedgerRefused, match="never reused"):
            again.append("order_intent", {**INTENT, "approval_id": "a2"}, now=NOW)
    assert _anchor_seq(path) == 4


@pytest.mark.parametrize("value, words", [
    ("DF1234567", "account number in clear"),
    ("F1234567", "account number in clear"),
    ("2026-10-15 20:00:00", "without an offset"),
])
def test_fa_account_prefixes_and_space_separated_times_are_refused(tmp_path: Path, value: str, words: str) -> None:
    with AppendLog.open(tmp_path / "ledger.jsonl") as log, pytest.raises(LedgerRefused, match=words):
        log.append("decision", {**DECISION, "inputs": {"seen": value}}, now=NOW)


def test_adopt_never_overrides_an_anchor_and_a_deleted_log_beside_its_anchor_refuses(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    _approved(path, "a1")
    with AppendLog.open(path) as log:
        log.append("order_intent", INTENT, now=NOW)
    path.write_bytes(b"".join(path.read_bytes().splitlines(keepends=True)[:2]))  # the intent line is gone
    with pytest.raises(LedgerCorrupt, match="behind its anchor"):
        AppendLog.open(path, adopt=True)
    path.unlink()
    for adopt in (False, True):
        with pytest.raises(LedgerCorrupt, match="behind its anchor"):
            AppendLog.open(path, adopt=adopt)
