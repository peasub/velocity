"""Tests for scripts/ibkr_check.py: read-only by construction, fails closed on an account/mode mismatch."""

from __future__ import annotations

import importlib.util
import socket
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("ibkr_check", ROOT / "scripts" / "ibkr_check.py")
ic = importlib.util.module_from_spec(_spec)
sys.modules["ibkr_check"] = ic
_spec.loader.exec_module(ic)


class FakeIB:
    """The read-only calls the check makes; every order method raises."""

    def __init__(self, accounts: list[str], price: float = 671.25) -> None:
        self.accounts = accounts
        self.price = price
        self.calls: list[str] = []

    def managedAccounts(self) -> list[str]:
        self.calls.append("managedAccounts")
        return self.accounts

    def accountSummary(self, account: str = "") -> list[Any]:
        self.calls.append("accountSummary")
        return [SimpleNamespace(tag="NetLiquidation", value="300.00", currency="USD"),
                SimpleNamespace(tag="Leverage", value="0", currency="")]

    def accountValues(self, account: str = "") -> list[Any]:
        return [SimpleNamespace(tag="$LEDGER-CashBalance", value="214000.00", currency="USD"),
                SimpleNamespace(tag="$LEDGER-CashBalance", value="300000.00", currency="BASE"),
                SimpleNamespace(tag="SettledCash", value="1", currency="USD")]

    def positions(self, account: str = "") -> list[Any]:
        self.calls.append("positions")
        return []

    def reqMarketDataType(self, kind: int) -> None:
        self.calls.append(f"reqMarketDataType({kind})")

    def qualifyContracts(self, *contracts: Any) -> list[Any]:
        return list(contracts)

    def reqMktData(self, contract: Any, *args: Any) -> Any:
        return SimpleNamespace(last=float("nan"), close=self.price, marketDataType=3, marketPrice=lambda: float("nan"))

    def sleep(self, secs: float) -> None:
        pass

    def cancelMktData(self, contract: Any) -> None:
        self.calls.append("cancelMktData")

    def placeOrder(self, *args: Any) -> None:
        raise AssertionError("the check must never place an order")

    cancelOrder = reqGlobalCancel = placeOrder


STOCK = SimpleNamespace(symbol="SPY")


def test_paper_check_passes_and_never_orders() -> None:
    ib = FakeIB(["DU1234567"])
    report = ic.run_check(ib, "paper", STOCK, wait=0)
    assert report.code == 0, report.lines
    text = "\n".join(report.lines)
    assert "DU*****67 (paper)" in text and "DU1234567" not in text
    assert "NetLiquidation 300.00 USD" in text and "Leverage" not in text
    assert "SPY price 671.25" in text and "reqMarketDataType(3)" in ib.calls
    assert "cash: USD 214000.00" in text and "BASE" not in text


def test_account_and_mode_mismatch_stops_before_reading_anything() -> None:
    ib = FakeIB(["U7654321"])
    report = ic.run_check(ib, "paper", STOCK, wait=0)
    assert report.code == 2 and "do not match mode 'paper'" in report.lines[-1]
    assert ib.calls == ["managedAccounts"]
    mixed = FakeIB(["DU1234567", "U7654321"])
    assert ic.run_check(mixed, "live", STOCK, wait=0).code == 2


def test_unknown_account_types_and_missing_prices_fail() -> None:
    assert ic.run_check(FakeIB(["F1234567"]), "live", STOCK, wait=0).code == 2
    no_price = ic.run_check(FakeIB(["U7654321"], price=float("nan")), "live", STOCK, wait=0)
    assert no_price.code == 3 and "no price for SPY" in no_price.lines[-1]


def test_mask_hides_most_of_the_account_number() -> None:
    assert ic.mask("DU1234567") == "DU*****67"
    assert ic.mask("U7654321") == "U*****21"
    assert ic.mask("U12") == "***"


def test_main_reports_a_missing_gateway_cleanly(capsys: Any) -> None:
    with socket.socket() as s:  # a port nothing listens on
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]
    assert ic.main(["--port", str(free_port)]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_live_refuses_a_remote_gateway(capsys: Any) -> None:
    assert ic.main(["--live", "--host", "192.168.1.20"]) == 2
    assert "paper only" in capsys.readouterr().out


def test_a_silent_gateway_fails_the_step_instead_of_hanging() -> None:
    class Silent(FakeIB):
        def accountSummary(self, account: str = "") -> list[Any]:
            raise TimeoutError
    report = ic.run_check(Silent(["DU1234567"]), "paper", STOCK, wait=0)
    assert report.code == 3 and any("account summary: no answer (TimeoutError)" in line for line in report.lines)
    assert any(line.startswith("OK    SPY price") for line in report.lines), "later steps still run"
