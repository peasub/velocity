#!/usr/bin/env python3
"""Resolve SI2601 symbols to IBKR US listings, read-only (S05-P02). Never places orders.

    .venv/bin/python scripts/resolve_universe.py --host 10.0.0.238 "LHX" "TLX=Telix Pharmaceuticals Limited" --csv out.csv

Connects to the PAPER Gateway only (it checks that the account is a paper account), asks IBKR for each
symbol's stock listings, and applies velocity.data.universe.resolve: US listings are tradable; Canadian-only
and other non-US names are flagged (D1); shared tickers are matched by company name.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from velocity.data.universe import listings_from_ib, resolve  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("symbols", nargs="+", help='SYMBOL or "SYMBOL=Company name"')
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=4002)
    ap.add_argument("--csv", type=Path)
    args = ap.parse_args(argv)
    from ib_async import IB, Stock
    import ibkr_check
    ib = IB()
    ib.RequestTimeout = 20
    ib.connect(args.host, args.port, clientId=22, readonly=True, timeout=10)
    try:
        if {ibkr_check.account_kind(a) for a in ib.managedAccounts()} != {"paper"}:
            print("FAIL  not a paper account: stopping")
            return 2
        rows = []
        for item in args.symbols:
            symbol, _, name = item.partition("=")
            listings = listings_from_ib(ib.reqContractDetails(Stock(symbol, "SMART")))
            r = resolve(symbol, listings, name=name or None)
            x = r.listing
            rows.append({"symbol": symbol, "status": r.status, "security_id": x.security_id if x else "",
                         "con_id": x.con_id if x else "", "type": x.stock_type if x else "",
                         "ibkr_name": x.long_name if x else "", "reason": r.reason})
            print(f"{symbol:6} {r.status:14} {rows[-1]['security_id']:14} {r.reason}")
    finally:
        ib.disconnect()
    if args.csv:
        with args.csv.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
