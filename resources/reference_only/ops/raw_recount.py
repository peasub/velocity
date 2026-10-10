#!/usr/bin/env python3
"""Independent raw recount for an Audit+ raw-verification receipt (MacBook; read-only).

Imports no producer module: own CSV parsing of `trade_quality_ledger.csv` per version folder in
an immutable mirror snapshot (or a managed workspace). A trade = one ENTRY_TAKEN identity; legs =
TP_FILL partials + the terminal exit (EXIT_DONE, or the TP fill that brings filled qty to >= 90%
of entry qty); gross = qty-weighted leg gross; net = gross - fee. Also lists every settlement-
wait streak over the threshold (the T006 stall class).

  python3 scripts/ops/raw_recount.py ~/kucoin-runtime-mirror/imac/CURRENT/runtime --since 9.35 --fee 16
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from datetime import datetime
from decimal import Decimal as D
from pathlib import Path


def qty(notes: str) -> D:
    m = re.search(r"(?:^|[| ;])(?:qty|deal)=([0-9.]+)", notes or "")
    return D(m.group(1)) if m else D(0)


def vkey(name: str) -> tuple:
    m = re.search(r"V(\d+)\.(\d+)", name)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def trades(prl: Path, since: tuple, fee: D) -> tuple:
    out, open_ids = [], []
    for vd in sorted(prl.glob("kucoin_bot_V*"), key=lambda p: vkey(p.name)):
        led = vd / "trade_quality_ledger.csv"
        if vkey(vd.name) < since or not led.exists():
            continue
        by = defaultdict(list)
        for r in csv.DictReader(open(led, newline="")):
            if r.get("trade_id"):
                by[r["trade_id"]].append(r)
        for tid, rows in by.items():
            rows.sort(key=lambda r: float(r["ts"]))
            entry = next((r for r in rows if r["event"] == "ENTRY_TAKEN"), None)
            if entry is None:
                continue
            eq, legs, term, filled = qty(entry["notes"]), [], None, D(0)
            for r in rows:
                if term is not None:
                    break
                if r["event"] == "TP_FILL":
                    legs.append(r)
                    filled += qty(r["notes"])
                    if eq > 0 and filled >= eq * D("0.90"):
                        term = dict(r, exit_reason="TP_COMPLETE")
                elif r["event"] == "EXIT_DONE":
                    legs.append(r)
                    term = r
            if term is None:
                open_ids.append(tid)
                continue
            w = sum(qty(l["notes"]) for l in legs)
            g = (sum(qty(l["notes"]) * D(l["realized_pnl_bps"]) for l in legs) / w) if w > 0 else D(term["realized_pnl_bps"])
            out.append({"version": vd.name, "trade_id": tid, "gross": g, "net": g - fee,
                        "exit": term["exit_reason"], "exit_ts": float(term["ts"])})
    out.sort(key=lambda t: t["exit_ts"])
    return out, open_ids


def stalls(prl: Path, threshold_s: float) -> list:
    ends = ("EXIT_DONE", "RECOVER_FLAT_EXCHANGE_CONFIRMED", "GHOST_EXIT_PARTIAL_REMAINDER", "POSITION_TRUTH_REBUILD")
    found = []
    for vd in sorted(prl.glob("kucoin_bot_V*"), key=lambda p: vkey(p.name)):
        first = last = None
        n = 0
        for f in sorted(vd.glob(f"{vd.name}_2026-*.csv")):
            for line in open(f, errors="ignore"):
                p = line.rstrip("\n").split(",", 3)
                if len(p) < 4:
                    continue
                try:
                    t = datetime.fromisoformat(p[0]).timestamp()
                except ValueError:
                    continue
                if p[2] in ("EXIT_ACCOUNTING_WAIT", "EXIT_ACCOUNTING_PENDING"):   # [S193] a latch is a stall too
                    first = t if first is None else first
                    last, n = t, n + 1
                elif p[2].startswith(ends) and first is not None:
                    if last - first > threshold_s:
                        found.append({"version": vd.name, "minutes": round((last - first) / 60, 1), "waits": n, "ended_by": p[2]})
                    first = last = None
                    n = 0
        if first is not None and last - first > threshold_s:
            found.append({"version": vd.name, "minutes": round((last - first) / 60, 1), "waits": n, "ended_by": "STILL_WAITING"})
    return found


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runtime", help="snapshot runtime dir (contains PRL/)")
    ap.add_argument("--since", default="9.35", help="first version, e.g. 9.35")
    ap.add_argument("--fee", default="16", help="round-trip fee in bps (real fee with KCS: 16)")
    ap.add_argument("--stall-seconds", type=float, default=120.0)
    ns = ap.parse_args(argv)
    major, minor = (int(x) for x in ns.since.split("."))
    prl = Path(ns.runtime) / "PRL"
    ts, open_ids = trades(prl, (major, minor), D(ns.fee))
    n = len(ts)
    by_exit, by_version = defaultdict(list), defaultdict(int)
    for t in ts:
        by_exit[t["exit"]].append(t["net"])
        by_version[t["version"]] += 1
    out = {"n": n, "fee_bps": float(D(ns.fee)),
           "net_mean": round(float(sum(t["net"] for t in ts) / n), 1) if n else None,
           "gross_mean": round(float(sum(t["gross"] for t in ts) / n), 1) if n else None,
           "net_total": round(float(sum(t["net"] for t in ts)), 1), "fees_total": float(D(ns.fee) * n),
           "open_trades": open_ids, "by_version": dict(by_version),
           "by_exit": {k: [len(v), round(float(sum(v)), 1)] for k, v in sorted(by_exit.items())},
           "nets_in_order": [round(float(t["net"]), 2) for t in ts],
           "stalls_over_threshold": stalls(prl, ns.stall_seconds)}
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
