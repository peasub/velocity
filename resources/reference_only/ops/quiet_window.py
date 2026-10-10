"""Quiet-window pre-check for a managed cutover (runs ON THE iMac; read-only).

The strict preflight (`cutover_preflight.py`) stays the authority; this only avoids
interrupting activity: the live version must have logged at least 5 heartbeats in the
last `window` seconds, all `mode=FLAT`, and no ENTRY_/EXIT_/ACCOUNTING lines.

Run from the MacBook:
  ssh -i ~/.ssh/<ssh-key-name> <runtime-user>@<runtime-host> 'python3 -' < scripts/ops/quiet_window.py
Prints QUIET (exit 0) or BUSY ... (exit 1).
"""
import datetime
import glob
import json
import sys
import time

RUNTIME = "/Users/<runtime-user>/Desktop/kucoin_bot_project"
BUSY_MARKERS = (",ENTRY_", ",EXIT_", "ACCOUNTING")


def quiet_verdict(lines, now, window=600.0, min_beats=5):
    """(is_quiet, summary) for log lines `ts,level,code,detail`."""
    recent = []
    for line in lines:
        try:
            ts = datetime.datetime.fromisoformat(line.split(",", 1)[0]).timestamp()
        except (ValueError, IndexError):
            continue
        if now - ts <= window:
            recent.append(line)
    beats = [l for l in recent if ",HB," in l]
    busy = [l for l in recent if any(k in l for k in BUSY_MARKERS)]
    flat = bool(beats) and all("mode=FLAT" in l for l in beats) and len(beats) >= min_beats
    ok = flat and not busy
    return ok, ("QUIET" if ok else f"BUSY hb={len(beats)} flat={flat} busy={len(busy)}")


def main() -> int:
    version = json.load(open(f"{RUNTIME}/P5/runtime_applied_config.json"))["bot_version"]
    files = sorted(glob.glob(f"{RUNTIME}/PRL/{version}/{version}_2026-*.csv"))
    if not files:
        print(f"BUSY no log for {version}")
        return 1
    lines = open(files[-1], errors="ignore").read().splitlines()[-4000:]
    ok, summary = quiet_verdict(lines, time.time())
    print(summary)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
