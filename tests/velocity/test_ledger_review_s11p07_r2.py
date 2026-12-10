"""Juno's S11-P07 review, round 2 (docs/reviews/S11-P07_REVIEW_2026-11-06.md): tests that pin guards no other test
pins. On the reviewed code (HEAD ``05dfb7e``), 4 of Juno's 78 mutants of ``velocity/ledger/log.py``,
``velocity/reporting/redact.py`` and ``durable_json.py`` survive both suites. The first four tests here catch them:

- the intent's security is checked against its decision as well as its approval (mutant B3b);
- a negative leg index is refused, so one leg cannot be used once as ``1`` and again as ``-1`` (B13);
- on macOS the ledger's folder sync tries ``F_FULLFSYNC`` too, not only the line and the anchor (F3);
- an account number beside an upper-case hex digest, not inside it, is still refused and masked (C7).

The last test is finding R2-1 (P1, latent): two approvals of one decision back two entry intents. It was a strict
xfail until the fix landed.

Juno wrote this file, so Vera or Kai checks it: Juno does not approve her own changes.

Changes (Kai, 2026-11-06, with the R2-1 fix; checked, each test keeps its purpose):
- the strict xfail marker is removed: the ledger now counts a decision's legs across all its approvals, so the
  second entry intent is refused and the test passes.
"""

from __future__ import annotations

import datetime as dt
import os
import stat
from decimal import Decimal
from pathlib import Path

import pytest

from velocity.ledger import AppendLog, LedgerRefused
from velocity.reporting.redact import redact

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 11, 6, 20, 0, tzinfo=UTC)
DECISION = {"decision_id": "d1", "as_of": dt.date(2026, 11, 6), "security_id": "NYSE:LHX", "action": "BUY",
            "reasons": [{"code": "ENTRY", "text": "a fresh SI2601 buy run"}], "inputs": {"run_id": None},
            "mode": "PAPER", "engine_version": "0.1", "config_hash": "c" * 64, "research_engine_key": None,
            "feature_versions": {}, "feature_snapshot_ref": "f" * 64, "strategy_version": "control", "regime": None,
            "portfolio_state_ref": "p", "risk_state_ref": "r", "model_id": None, "model_version": None,
            "prediction": None, "calibration": None,
            # the decision's own entry: the ledger reads the whole decision on append (S14-P02, Juno's P3-1)
            "legs": [{"leg": "entry", "side": "BUY", "kind": "LMT", "quantity": 10, "limit": Decimal("100"),
                      "stop": None, "trail": None, "tif": "DAY"}]}
LEGS = [{"leg": "entry", "side": "BUY", "kind": "LMT", "proposed": 10, "approved": 10},
        {"leg": "protective", "side": "SELL", "kind": "STP", "proposed": 10, "approved": 10}]
INTENT = {"intent_id": "VEL-1", "approval_id": "a1", "decision_id": "d1", "leg": "entry", "purpose": "ENTRY",
          "security_id": "NYSE:LHX", "side": "BUY", "type": "LMT", "quantity": 10, "limit": Decimal("250.10"),
          "mode": "PAPER"}


def review(approval_id: str = "a1", **change: object) -> dict:
    """A risk_review shaped as velocity.risk.record.review_record writes it (the fields the ledger checks)."""
    return {"decision_id": "d1", "approval_id": approval_id, "security_id": "NYSE:LHX", "stage": "REVIEW",
            "verdict": "APPROVED", "mode": "PAPER", "risk_hash": "r" * 64, "valid_for_session": dt.date(2026, 11, 6),
            "legs": LEGS, "reasons": [{"code": "WITHIN_LIMITS", "text": "every risk check passed"}], **change}


def test_an_approval_naming_another_security_than_its_decision_never_backs_an_intent(tmp_path: Path) -> None:
    """Mutant B3b: compare the intent's security with its approval's only. The decision is for LHX and the approval
    names BBB, so an intent for BBB matches the approval but not the decision, and must be refused."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        log.append("risk_review", review(security_id="NYSE:BBB"), now=NOW)
        with pytest.raises(LedgerRefused, match="not the one its decision and approval name"):
            log.append("order_intent", {**INTENT, "security_id": "NYSE:BBB"}, now=NOW)
        assert not list(log.records("order_intent"))


@pytest.mark.parametrize("leg", [-1, -2])
def test_a_negative_leg_index_is_refused(tmp_path: Path, leg: int) -> None:
    """Mutant B13: accept ``leg < len(legs)``. Python reads ``legs[-1]`` as the last leg, but it is consumed under
    the key -1, not 1, so the protective leg could be used once as 1 and again as -1."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        log.append("risk_review", review(), now=NOW)
        stop = {**INTENT, "purpose": "PROTECTIVE", "side": "SELL", "type": "STP", "limit": None,
                "stop": Decimal("240")}
        log.append("order_intent", {**stop, "leg": 1}, now=NOW)
        with pytest.raises(LedgerRefused, match=f"has no single leg {leg}"):
            log.append("order_intent", {**stop, "intent_id": "VEL-2", "leg": leg}, now=NOW)


def test_on_macos_the_ledgers_folder_sync_is_a_full_fsync_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mutant F3: ``_fsync_dir`` calls plain ``os.fsync``. Kai's test makes every folder's F_FULLFSYNC fail as
    unsupported, so a folder synced with plain fsync looks the same there. Here F_FULLFSYNC works on every fd, so a
    plain fsync of anything is a miss (Juno's S11-P07 review, should-fix 7)."""
    import fcntl as fcntl_module

    from velocity_resources.persistence import durable_json

    full: list[str] = []
    plain: list[str] = []
    real_fsync = os.fsync

    def kind(fd: int) -> str:
        return "dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file"

    def fake_fcntl(fd: int, cmd: int, *args: object) -> int:
        assert cmd == 51
        full.append(kind(fd))
        return 0

    monkeypatch.setattr(durable_json, "_FULLFSYNC", 51)  # F_FULLFSYNC's value on macOS
    monkeypatch.setattr(fcntl_module, "fcntl", fake_fcntl)
    monkeypatch.setattr(os, "fsync", lambda fd: (plain.append(kind(fd)), real_fsync(fd))[1])
    with AppendLog.open(tmp_path / "new" / "ledger.jsonl") as log:  # a new folder, the seq-0 anchor and its folder
        assert "dir" in full and "file" in full
        full.clear()
        log.append("decision", DECISION, now=NOW)  # the line, the new file's folder, the anchor and its folder
    assert full == ["file", "dir", "file", "dir"]
    assert plain == []


@pytest.mark.parametrize("text", [
    "sha=0123456789ABCDEF0123456789ABCDEF account DU1234567",
    "DU1234567 0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF",
])
def test_an_account_beside_a_hex_digest_is_still_refused_and_masked(tmp_path: Path, text: str) -> None:
    """Mutant C7: exempt every match once the text holds any 32+ character hex run. Only an account inside the run
    is exempt (redact's module doc), never one beside it."""
    assert "DU1234567" not in redact(text) and "DU*****67" in redact(text)
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        with pytest.raises(LedgerRefused, match="account number in clear"):
            log.append("decision", {**DECISION, "inputs": {"note": text}}, now=NOW)


def test_two_approvals_of_one_decision_never_back_two_entry_intents(tmp_path: Path) -> None:
    """R2-1. A decision may get a second approving review: a CONFIRM at send time (ARCHITECTURE §3.1, S13), or a
    second risk object on the same ledger, which does not know the first review (PROVEN, round-2 probe). Each
    approval's entry leg is then unused, so one BUY decision gets two entry orders. Each is within its own approval,
    and together they are twice the size risk approved. Any fix passes this test: refusing the second approval, or
    the second entry intent."""
    with AppendLog.open(tmp_path / "ledger.jsonl") as log:
        log.append("decision", DECISION, now=NOW)
        log.append("risk_review", review("a1"), now=NOW)
        try:
            log.append("risk_review", review("a2", stage="CONFIRM"), now=NOW)
        except LedgerRefused:
            pass
        for intent_id, approval_id in (("VEL-1", "a1"), ("VEL-2", "a2")):
            try:
                log.append("order_intent", {**INTENT, "intent_id": intent_id, "approval_id": approval_id}, now=NOW)
            except LedgerRefused:
                pass
        entries = [r for r in log.records("order_intent") if r["decision_id"] == "d1" and r["side"] == "BUY"]
        assert sum(r["quantity"] for r in entries) <= 10, "one decision's entries exceed the 10 shares risk approved"
