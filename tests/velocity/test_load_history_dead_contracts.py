"""scripts/load_history.py skips a conId IBKR no longer knows (2026-11-15 broad rebuild): no history request and no
10-minute pacing pause for it, while a live contract's empty answers still count toward the pause. Both answers are
kept in the store with their times (``pull_log``; S08-P06, Juno's R4-1)."""
from __future__ import annotations

import csv
import datetime as dt
import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
_spec = importlib.util.spec_from_file_location("load_history_under_test", ROOT / "scripts" / "load_history.py")
lh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lh)

DEAD = {101, 102, 103, 104}  # conIds IBKR answers "No security definition" for


class FakeIB:
    """Offline stand-in for ib_async.IB: a paper account, no network."""
    sleeps: list[float] = []

    def __init__(self) -> None:
        self.RequestTimeout = 0

    def connect(self, *args, **kwargs) -> None:
        assert kwargs.get("readonly") is True

    def managedAccounts(self) -> list[str]:
        return ["DU0000001"]  # an obvious fake paper id

    def qualifyContracts(self, *contracts):
        return [None if c.conId in DEAD else c for c in contracts]

    def sleep(self, seconds: float) -> None:
        FakeIB.sleeps.append(seconds)

    def disconnect(self) -> None:
        pass


class FakeContract:
    def __init__(self, conId: int, exchange: str) -> None:
        self.conId, self.exchange = conId, exchange


FETCHED_AT = dt.datetime(2027, 1, 18, 2, 0, tzinfo=dt.timezone.utc)  # when the fake IBKR answers a history request


def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, con_ids: list[int],
        answers: list[tuple] | None = None) -> tuple[list[int], str]:
    universe = tmp_path / "universe.csv"
    with universe.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["security_id", "con_id", "status"])
        w.writeheader()
        w.writerows({"security_id": f"NASDAQ:T{c}", "con_id": str(c), "status": "US"} for c in con_ids)
    fetched: list[int] = []
    monkeypatch.setitem(sys.modules, "ib_async", types.SimpleNamespace(IB=FakeIB, Contract=FakeContract))
    monkeypatch.setattr(lh, "fetch", lambda ib, contract, *a, **k: fetched.append(contract.conId)
                        or types.SimpleNamespace(bars=(), sha256="", fetched_at=FETCHED_AT))
    FakeIB.sleeps = []
    db = tmp_path / "data" / "bars.duckdb"  # outside the repo; the store itself is replaced below
    log = answers if answers is not None else []
    monkeypatch.setattr(lh, "BarStore", lambda path: types.SimpleNamespace(
        loaded_ids=lambda: set(), add=lambda bars: 0, duplicates_dropped=(), close=lambda: None,
        add_answer=lambda *row: log.append(row)))
    report = tmp_path / "report.csv"
    rc = lh.main(["--universe", str(universe), "--db", str(db), "--report", str(report)])
    assert rc in (0, None)
    return fetched, report.read_text()


def test_dead_contracts_get_no_request_and_no_pause(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                    capsys: pytest.CaptureFixture[str]) -> None:
    before = dt.datetime.now(dt.timezone.utc)
    answers: list[tuple] = []
    fetched, report = run(tmp_path, monkeypatch, [101, 102, 103, 104, 500], answers)
    assert fetched == [500, 500]  # only the live contract is requested (an empty answer is retried once)
    assert FakeIB.sleeps == []  # four dead conIds in a row never trigger the 10-minute pause
    assert report.count("unknown_contract") == 4
    assert "unknown contract (skipped)" in capsys.readouterr().out
    # S08-P06, Juno's R4-1: the store keeps each answer without bars and its time, the refusals at the time asked
    assert [row[:3] for row in answers] == [*((f"NASDAQ:T{c}", c, "unknown_contract") for c in sorted(DEAD)),
                                            ("NASDAQ:T500", 500, "empty")]
    assert all(before <= row[3] <= dt.datetime.now(dt.timezone.utc) for row in answers[:4])
    assert answers[4][3] == FETCHED_AT  # an empty answer at the time its (retried) request came back


def test_empty_answers_for_live_contracts_still_pause(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[tuple] = []
    fetched, _ = run(tmp_path, monkeypatch, [500, 501, 502], answers)
    assert fetched == [500, 500, 501, 501, 502, 502]
    assert FakeIB.sleeps == [600]  # three empty answers for real contracts still look like pacing
    assert answers == [(f"NASDAQ:T{c}", c, "empty", FETCHED_AT) for c in (500, 501, 502)]  # one each, after the retry
