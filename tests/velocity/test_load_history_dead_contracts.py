"""scripts/load_history.py skips a conId IBKR no longer knows (2026-11-15 broad rebuild): no history request and no
10-minute pacing pause for it, while a live contract's empty answers still count toward the pause."""
from __future__ import annotations

import csv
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


def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, con_ids: list[int]) -> tuple[list[int], str]:
    universe = tmp_path / "universe.csv"
    with universe.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["security_id", "con_id", "status"])
        w.writeheader()
        w.writerows({"security_id": f"NASDAQ:T{c}", "con_id": str(c), "status": "US"} for c in con_ids)
    fetched: list[int] = []
    monkeypatch.setitem(sys.modules, "ib_async", types.SimpleNamespace(IB=FakeIB, Contract=FakeContract))
    monkeypatch.setattr(lh, "fetch", lambda ib, contract, *a, **k: fetched.append(contract.conId)
                        or types.SimpleNamespace(bars=(), sha256=""))
    FakeIB.sleeps = []
    db = tmp_path / "data" / "bars.duckdb"  # outside the repo; the store itself is replaced below
    monkeypatch.setattr(lh, "BarStore", lambda path: types.SimpleNamespace(
        loaded_ids=lambda: set(), add=lambda bars: 0, duplicates_dropped=(), close=lambda: None))
    report = tmp_path / "report.csv"
    rc = lh.main(["--universe", str(universe), "--db", str(db), "--report", str(report)])
    assert rc in (0, None)
    return fetched, report.read_text()


def test_dead_contracts_get_no_request_and_no_pause(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                    capsys: pytest.CaptureFixture[str]) -> None:
    fetched, report = run(tmp_path, monkeypatch, [101, 102, 103, 104, 500])
    assert fetched == [500, 500]  # only the live contract is requested (an empty answer is retried once)
    assert FakeIB.sleeps == []  # four dead conIds in a row never trigger the 10-minute pause
    assert report.count("unknown_contract") == 4
    assert "unknown contract (skipped)" in capsys.readouterr().out


def test_empty_answers_for_live_contracts_still_pause(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fetched, _ = run(tmp_path, monkeypatch, [500, 501, 502])
    assert fetched == [500, 500, 501, 501, 502, 502]
    assert FakeIB.sleeps == [600]  # three empty answers for real contracts still look like pacing
