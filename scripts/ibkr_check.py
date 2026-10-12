#!/usr/bin/env python3
"""Read-only IBKR connection check (S00-P09). It never places, changes or cancels an order.

    .venv/bin/python scripts/ibkr_check.py           # paper account: IB Gateway in Paper mode, port 4002
    .venv/bin/python scripts/ibkr_check.py --live    # live account: port 4001, Read-Only API switch on

IB Gateway accepts connections from its own machine only, so run this where the
Gateway runs (the iMac). For PAPER only, --host can name another machine whose
Gateway trusts this computer's address. LIVE stays on the Gateway's own machine.
It needs ib_async, installed from requirements/ibkr.txt.

It checks, in order:
1. the connection, made with ib_async's read-only flag;
2. that every visible account matches the mode; it stops on a mismatch;
3. the account summary;
4. positions;
5. one delayed US stock price (delayed data is free).

Account IDs are masked in the output, and nothing is written to disk.
Exit codes: 0 pass, 1 cannot connect, 2 account and mode differ, 3 a check failed.
"""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass, field
from typing import Any

PAPER_PORT, LIVE_PORT = 4002, 4001
CLIENT_ID = 17  # reserved for read-only checks; never the order client
SUMMARY_TAGS = ("NetLiquidation", "TotalCashValue", "AvailableFunds")
DELAYED = 3  # IBKR market data type 3: delayed, free
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


def mask(account: str) -> str:
    """'DU1234567' -> 'DU*****67': enough to tell accounts apart, not enough to identify one."""
    if len(account) <= 4:
        return "*" * len(account)
    head = 2 if account[:2].isalpha() else 1
    return account[:head] + "*" * (len(account) - head - 2) + account[-2:]


def account_kind(account: str) -> str:
    """Paper accounts start with 'DU' and live individual accounts with 'U'. This is
    UNVERIFIED for every account type, so anything else counts as unknown and stops the check."""
    if account.startswith("DU"):
        return "paper"
    if account.startswith("U"):
        return "live"
    return "unknown"


def number(value: Any) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) or x <= 0 else x


@dataclass
class Report:
    lines: list[str] = field(default_factory=list)
    code: int = 0

    def ok(self, text: str) -> None:
        self.lines.append(f"OK    {text}")

    def fail(self, text: str, code: int = 3) -> None:
        self.lines.append(f"FAIL  {text}")
        self.code = self.code or code


def run_check(ib: Any, mode: str, contract: Any, wait: float = 4.0) -> Report:
    """Read-only checks on a connected ib_async.IB (or a test double). It calls no order method."""
    report = Report()
    accounts = list(ib.managedAccounts())
    if not accounts:
        report.fail("no account is visible on this connection")
        return report
    shown = ", ".join(f"{mask(a)} ({account_kind(a)})" for a in accounts)
    if {account_kind(a) for a in accounts} != {mode}:
        report.fail(f"account(s) {shown} do not match mode '{mode}'; stopping", code=2)
        return report
    report.ok(f"connected read-only to {len(accounts)} {mode} account(s): {shown}")

    values = {(v.tag, v.currency): v.value for v in ib.accountSummary() if v.tag in SUMMARY_TAGS}
    if values:
        report.ok("account summary: " + ", ".join(f"{tag} {value} {cur}" for (tag, cur), value in sorted(values.items())))
    else:
        report.fail("the account summary came back empty")

    positions = list(ib.positions())
    held = ", ".join(f"{p.contract.symbol} {p.position}" for p in positions[:10])
    report.ok(f"positions: {len(positions)}" + (f" ({held})" if held else ""))

    symbol = getattr(contract, "symbol", "?")
    ib.reqMarketDataType(DELAYED)
    if not ib.qualifyContracts(contract):
        report.fail(f"IBKR did not recognise the US stock {symbol}")
        return report
    ticker = ib.reqMktData(contract, "", False, False)
    ib.sleep(wait)
    price = number(ticker.last) or number(ticker.close) or number(ticker.marketPrice())
    ib.cancelMktData(contract)
    if price:
        report.ok(f"{symbol} price {price} (market data type {ticker.marketDataType}; 3 or 4 = delayed)")
    else:
        report.fail(f"no price for {symbol} within {wait:.0f} s (data permission, or no trading yet today)")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--live", action="store_true", help="check the live account (port 4001); Read-Only API must be on")
    parser.add_argument("--port", type=int, help="override the port (paper 4002, live 4001)")
    parser.add_argument("--host", default="127.0.0.1", help="Gateway address; another machine is allowed for paper only")
    parser.add_argument("--symbol", default="SPY", help="US stock for the delayed-price check")
    args = parser.parse_args(argv)
    mode = "live" if args.live else "paper"
    port = args.port or (LIVE_PORT if args.live else PAPER_PORT)
    if args.live and args.host not in LOCAL_HOSTS:
        print("FAIL  live checks run only on the Gateway's own machine (127.0.0.1); --host is for paper only")
        return 2
    try:
        from ib_async import IB, Stock
    except ImportError:
        print("FAIL  ib_async is missing: .venv/bin/python -m pip install --require-hashes -r requirements/ibkr.txt")
        return 1
    ib = IB()
    try:
        ib.connect(args.host, port, clientId=CLIENT_ID, readonly=True, timeout=10)
    except Exception as exc:  # refused, timed out, API disabled …
        print(f"FAIL  cannot reach IB Gateway on {args.host}:{port} ({type(exc).__name__}). Is it running, logged in "
              f"to the {mode} account, with the API enabled on that port (and this computer trusted, if remote)?")
        return 1
    try:
        report = run_check(ib, mode, Stock(args.symbol, "SMART", "USD"))
    finally:
        ib.disconnect()
    print("\n".join(report.lines))
    print("PASS  the read-only connection works" if report.code == 0 else f"result: exit code {report.code}")
    return report.code


if __name__ == "__main__":
    sys.exit(main())
