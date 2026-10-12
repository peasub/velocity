#!/usr/bin/env python3
"""S08-P08: list every current US-listed common stock and resolve it on IBKR paper. Read-only, paper-only.

    .venv/bin/python scripts/build_broad_universe.py --host 10.0.0.238 --out docs/research/BROAD_UNIVERSE_2026-10-12.csv

Source: the Nasdaq Trader symbol directory (free, HTTPS: nasdaqlisted.txt and otherlisted.txt). Kept: not an
ETF, not a test issue, not a warrant, unit, right, preferred or note, and a plain symbol (no class suffix).
Each symbol is resolved to its IBKR contract; IBKR's stock type must be COMMON, ADR or REIT. The output has
the columns scripts/load_history.py reads. Current listings only: delisted names are missing (S05-P08).
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import ssl
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

DIRECTORY = "https://www.nasdaqtrader.com/dynamic/SymDir/{}.txt"
NOT_COMMON = re.compile(r"\b(warrants?|units?|rights?|preferred|pfd|notes?|debentures?|depositary shares? representing"
                        r"|subordinated|trust preferred|when issued)\b|%", re.IGNORECASE)
KEEP_TYPES = {"COMMON", "ADR", "REIT"}


def fetch(name: str) -> list[dict[str, str]]:
    ctx = ssl.create_default_context(cafile="/etc/ssl/cert.pem") if Path("/etc/ssl/cert.pem").exists() else None
    text = urllib.request.urlopen(DIRECTORY.format(name), context=ctx, timeout=60).read().decode("utf-8")
    rows = list(csv.DictReader(io.StringIO(text), delimiter="|"))
    return [r for r in rows if not str(next(iter(r.values()))).startswith("File Creation Time")]


def candidates() -> list[dict[str, str]]:
    out = []
    for r in fetch("nasdaqlisted"):
        if r["Test Issue"] == "N" and r["ETF"] == "N" and not NOT_COMMON.search(r["Security Name"]):
            out.append({"symbol": r["Symbol"], "listed": "NASDAQ", "name": r["Security Name"]})
    for r in fetch("otherlisted"):
        if r["Test Issue"] == "N" and r["ETF"] == "N" and r["Exchange"] in {"N", "A", "P", "Z"} \
                and not NOT_COMMON.search(r["Security Name"]):
            out.append({"symbol": r["ACT Symbol"], "listed": {"N": "NYSE", "A": "AMEX", "P": "ARCA", "Z": "BATS"}[r["Exchange"]],
                        "name": r["Security Name"]})
    return [c for c in out if re.fullmatch(r"[A-Z]{1,5}", c["symbol"])]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=4002)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--limit", type=int, default=0, help="resolve only the first N (testing)")
    args = ap.parse_args(argv)
    names = candidates()
    print(f"{len(names)} candidate common stocks from the Nasdaq symbol directory")
    if args.limit:
        names = names[:args.limit]
    fields = ["symbol", "status", "security_id", "con_id", "type", "ibkr_name", "reason"]
    done = set()
    if args.out.exists():  # resume: every row is written as soon as it is found
        done = {r["symbol"] for r in csv.DictReader(args.out.open())}
        done |= {line.strip() for line in (args.out.with_suffix(".skipped")).open()} \
            if args.out.with_suffix(".skipped").exists() else set()
    names = [c for c in names if c["symbol"] not in done]
    print(f"{len(names)} left to check ({len(done)} already done)")
    from ib_async import IB, Stock
    import ibkr_check
    ib = IB()
    ib.RequestTimeout = 20
    ib.connect(args.host, args.port, clientId=27, readonly=True, timeout=15)
    rows, dropped = [], {}
    new_file = not args.out.exists()
    out = args.out.open("a", newline="")
    skipped = args.out.with_suffix(".skipped").open("a")
    writer = csv.DictWriter(out, fieldnames=fields)
    if new_file:
        writer.writeheader()
    try:
        if {ibkr_check.account_kind(a) for a in ib.managedAccounts()} != {"paper"}:
            print("FAIL  not a paper account: stopping")
            return 2
        for i, c in enumerate(names, 1):
            try:
                details = ib.reqContractDetails(Stock(c["symbol"], "SMART", "USD"))
            except Exception as exc:  # a timeout on one name never stops the run; it is retried on resume
                dropped["error"] = dropped.get("error", 0) + 1
                print(f"  {c['symbol']}: {type(exc).__name__}")
                continue
            us = [d for d in details if d.contract.currency == "USD" and d.contract.primaryExchange in
                  {"NYSE", "NASDAQ", "AMEX", "ARCA", "BATS"}]
            reason = None
            if len(us) != 1:
                reason = "not found" if not us else "ambiguous"
            elif us[0].stockType not in KEEP_TYPES:
                reason = us[0].stockType or "no type"
            if reason:
                dropped[reason] = dropped.get(reason, 0) + 1
                skipped.write(c["symbol"] + "\n")
                skipped.flush()
                continue
            d = us[0]
            row = {"symbol": c["symbol"], "status": "US", "security_id": f"{d.contract.primaryExchange}:{c['symbol']}",
                   "con_id": d.contract.conId, "type": d.stockType, "ibkr_name": d.longName,
                   "reason": f"Nasdaq directory ({c['listed']}); IBKR {d.stockType}"}
            writer.writerow(row)
            out.flush()
            rows.append(row)
            if i % 250 == 0:
                print(f"  {i}/{len(names)} checked, {len(rows)} kept", flush=True)
    finally:
        ib.disconnect()
        out.close()
        skipped.close()
    print(f"kept {len(rows)} more; dropped {dict(sorted(dropped.items()))}; wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
