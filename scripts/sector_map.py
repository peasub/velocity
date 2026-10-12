#!/usr/bin/env python3
"""Map stocks to SPDR sector ETFs from IBKR's industry and category (S09-P03). Read-only, paper-only.

    .venv/bin/python scripts/sector_map.py --host 10.0.0.238 --universe docs/research/UNIVERSE_CHECK_2026-10-12.csv \
        --out docs/research/SECTOR_MAP_SI2601.csv
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from velocity.features.strength import sector_etf  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=4002)
    ap.add_argument("--universe", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    from ib_async import IB, Contract
    import ibkr_check
    rows = [r for r in csv.DictReader(args.universe.open()) if r["status"] == "US"]
    ib = IB()
    ib.RequestTimeout = 20
    ib.connect(args.host, args.port, clientId=28, readonly=True, timeout=15)
    out = []
    try:
        if {ibkr_check.account_kind(a) for a in ib.managedAccounts()} != {"paper"}:
            print("FAIL  not a paper account: stopping")
            return 2
        for r in rows:
            try:
                details = ib.reqContractDetails(Contract(conId=int(r["con_id"])))
            except Exception as exc:  # one failure never stops the run
                print(f"  {r['security_id']}: {type(exc).__name__}")
                continue
            if not details:
                continue
            d = details[0]
            out.append({"security_id": r["security_id"], "industry": d.industry, "category": d.category,
                        "subcategory": d.subcategory, "sector_etf": sector_etf(d.industry, d.category) or ""})
    finally:
        ib.disconnect()
    with args.out.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["security_id", "industry", "category", "subcategory", "sector_etf"])
        w.writeheader()
        w.writerows(out)
    print(f"wrote {args.out}: {len(out)} rows, {sum(1 for o in out if not o['sector_etf'])} without a sector ETF")
    return 0


if __name__ == "__main__":
    sys.exit(main())
