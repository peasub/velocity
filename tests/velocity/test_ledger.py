"""The append-only, hash-chained, fsynced ledger (S11-P02): crashes, tampering and second uses fail closed."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from velocity.ledger import AppendLog, LedgerCorrupt, LedgerRefused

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


def test_records_chain_and_survive_a_reopen(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    log = AppendLog.open(path)
    a = log.append("decision", DECISION, now=NOW)
    b = log.append("order_intent", INTENT, now=NOW)
    assert (a["seq"], b["seq"]) == (1, 2) and b["prev_hash"] == a["hash"] and a["prev_hash"] == "0" * 64
    again = AppendLog.open(path)
    assert [r["kind"] for r in again.records()] == ["decision", "order_intent"]
    assert again.intent_used("VEL-1") and again.head == b["hash"]
    assert '"limit":"250.10"' in path.read_text()  # Decimals stay exact, as strings


def test_a_torn_last_line_halts_and_is_never_truncated(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    AppendLog.open(path).append("decision", DECISION, now=NOW)
    with path.open("a") as fh:
        fh.write('{"kind":"order_intent","seq":2')  # a crash between write and fsync
    before = path.read_bytes()
    with pytest.raises(LedgerCorrupt, match="torn"):
        AppendLog.open(path)
    assert path.read_bytes() == before


def test_any_edit_breaks_the_chain(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    log = AppendLog.open(path)
    log.append("decision", DECISION, now=NOW)
    log.append("decision", {**DECISION, "decision_id": "d2"}, now=NOW)
    path.write_text(path.read_text().replace('"NO_TRADE"', '"BUY"', 1))
    with pytest.raises(LedgerCorrupt, match="breaks at line 1"):
        AppendLog.open(path)


def test_one_time_ids_are_never_used_twice(tmp_path: Path) -> None:
    log = AppendLog.open(tmp_path / "ledger.jsonl")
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
    assert len(list(log.records())) == 2  # refused records wrote nothing


@pytest.mark.parametrize("change, words", [
    ({"reasons": []}, "carries its reasons"),
    ({"action": "SHORT"}, "action must be"),
    ({"prediction": 0.7}, "no floats"),
    ({"as_of": dt.datetime(2026, 10, 12, 20, 0)}, "timezone-aware"),
])
def test_incomplete_or_unsafe_decisions_are_refused(tmp_path: Path, change: dict, words: str) -> None:
    with pytest.raises(LedgerRefused, match=words):
        AppendLog.open(tmp_path / "l.jsonl").append("decision", {**DECISION, **change}, now=NOW)


def test_a_decision_without_the_section_46_fields_is_refused(tmp_path: Path) -> None:
    short = {k: v for k, v in DECISION.items() if k != "feature_versions"}
    with pytest.raises(LedgerRefused, match="feature_versions"):
        AppendLog.open(tmp_path / "l.jsonl").append("decision", short, now=NOW)
