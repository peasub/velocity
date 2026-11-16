#!/usr/bin/env python3
"""Load free daily history from IBKR into Velocity's point-in-time bar store (S05-P01). Read-only, paper-only.

    .venv/bin/python scripts/load_history.py --host 10.0.0.238 --universe docs/research/UNIVERSE_CHECK_2026-10-12.csv \
        --years 20 --db ~/velocity-data/bars.duckdb --report coverage.csv

Takes the US-tradable rows of a universe check, pulls TRADES daily bars per IBKR conId (paced under IBKR's
limit), runs the quality gates, appends to the DuckDB store (outside the repo: data never goes to git),
and writes a coverage report. It never places orders.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from velocity.data.calendar import MarketCalendar  # noqa: E402
from velocity.data.quality import check_bars, mark, storable  # noqa: E402
from velocity.data.sources.ibkr_history import Pacer, fetch, volume_scale_error  # noqa: E402
from velocity.data.store import EMPTY, UNKNOWN_CONTRACT, BarStore  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=4002)
    ap.add_argument("--universe", type=Path, required=True)
    ap.add_argument("--years", type=int, default=20)
    ap.add_argument("--db", type=Path, default=Path.home() / "velocity-data" / "bars.duckdb")
    ap.add_argument("--report", type=Path)
    ap.add_argument("--pace", type=int, default=50,
                    help="historical requests per 10 minutes (default 50; IBKR's hard limit of 60 is for bars of "
                         "30 seconds or less, so daily bars may go faster)")
    ap.add_argument("--skip-loaded", action="store_true", help="skip securities that already have bars in the store")
    args = ap.parse_args(argv)
    if ROOT in args.db.resolve().parents:
        print("FAIL  the store must live outside the repo (data never goes to git)")
        return 2
    from ib_async import IB, Contract
    import ibkr_check
    rows = [r for r in csv.DictReader(args.universe.open()) if r["status"] == "US"]
    args.db.parent.mkdir(parents=True, exist_ok=True)
    store, cal, pacer = BarStore(str(args.db)), MarketCalendar("XNYS"), Pacer(max_requests=args.pace)
    if args.skip_loaded:
        loaded = store.loaded_ids()
        rows = [r for r in rows if r["security_id"] not in loaded]
        print(f"{len(rows)} securities left to load ({len(loaded)} already in the store)")
    empty_streak = 0
    ib = IB()
    ib.RequestTimeout = 120
    ib.connect(args.host, args.port, clientId=25, readonly=True, timeout=10)
    report = []
    try:
        if {ibkr_check.account_kind(a) for a in ib.managedAccounts()} != {"paper"}:
            print("FAIL  not a paper account: stopping")
            return 2
        expected_last = cal.last_closed_session(dt.datetime.now(dt.timezone.utc))
        for r in rows:
            contract = Contract(conId=int(r["con_id"]), exchange="SMART")
            if not [c for c in ib.qualifyContracts(contract) if c]:
                # IBKR no longer knows this conId (delisted or changed since the universe file): no history request
                # and no pacing pause, which only fits empty answers for live contracts (2026-11-15 rebuild: dead
                # conIds re-tried on every restart cost 10-minute pauses). A later run tries it again. The store keeps
                # the answer and its time (pull_log), so a study can tell a stock IBKR refused from one not pulled since
                # (S08-P06, Juno's R4-1).
                store.add_answer(r["security_id"], int(r["con_id"]), UNKNOWN_CONTRACT, dt.datetime.now(dt.timezone.utc))
                report.append({"security_id": r["security_id"], "bars": 0, "first": None, "last": None,
                               "issues": UNKNOWN_CONTRACT, "sha256": ""})
                print(f"{r['security_id']:14}     0 bars  unknown contract (skipped)", flush=True)
                continue
            batch = fetch(ib, contract, r["security_id"], args.years, cal, pacer)
            if not batch.bars:  # IBKR sometimes times out on the first request for a contract: retry once
                batch = fetch(ib, contract, r["security_id"], args.years, cal, pacer)
            if not batch.bars:  # recorded too (pull_log), though a study never reads an empty answer as "ended"
                store.add_answer(r["security_id"], int(r["con_id"]), EMPTY, batch.fetched_at)
            empty_streak = 0 if batch.bars else empty_streak + 1
            if empty_streak >= 3:  # three empty answers in a row look like pacing: back off for 10 minutes
                print("  three empty answers in a row: pausing 10 minutes", flush=True)
                ib.sleep(600)
                empty_streak = 0
            if batch.bars:  # a changed lots setting on the Gateway stops the load (S08-P10 review, F3)
                before = {b.session: b.volume for b in store.bars(r["security_id"], batch.bars[0].session,
                                                                  batch.bars[-1].session, batch.fetched_at)}
                scale = volume_scale_error(batch.bars, before)
                if scale:
                    print(f"FAIL  {r['security_id']}: {scale}; stopping", flush=True)
                    return 3
            issues = check_bars(batch.bars, cal, expected_last)
            stored = store.add(storable(mark(batch.bars, issues), issues))  # OUT_OF_RANGE bars: counted, not stored
            gates: dict[str, int] = {}
            for i in issues:
                gates[i.gate] = gates.get(i.gate, 0) + 1
            if store.duplicates_dropped:  # a session repeated inside one pull: the first row is kept
                gates["DUPLICATE_DROPPED"] = len(store.duplicates_dropped)
            first = batch.bars[0].session if batch.bars else None
            report.append({"security_id": r["security_id"], "bars": stored, "first": first, "last": batch.bars[-1].session if batch.bars else None,
                           "issues": ";".join(f"{k}={v}" for k, v in sorted(gates.items())) or "none", "sha256": batch.sha256[:16]})
            print(f"{r['security_id']:14} {stored:5} bars  {first} -> {report[-1]['last']}  {report[-1]['issues']}", flush=True)
    finally:
        ib.disconnect()
        store.close()
    if args.report and report:
        with args.report.open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(report[0]))
            w.writeheader()
            w.writerows(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
