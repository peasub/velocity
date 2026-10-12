#!/usr/bin/env python3
"""Download daily prices for the pre-registered delisted sample from Tiingo's free plan (S05-P08). Resumable.

    nohup .venv/bin/python scripts/fetch_delisted_tiingo.py > ~/velocity-data/logs/tiingo.log 2>&1 &

The key comes from the macOS Keychain (velocity-tiingo-key), sent only in the Authorization header and never printed.
Pacing: one request every 75 seconds (Tiingo's free plan allows 50 an hour). Each stock is saved as its own JSON file
under ~/velocity-data/survivorship/tiingo/ (outside git); stocks already saved are skipped.
"""

from __future__ import annotations

import csv
import json
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "docs" / "studies" / "SURVIVORSHIP_SAMPLE_2026-10-12.csv"
OUT = Path.home() / "velocity-data" / "survivorship" / "tiingo"
PAUSE = 75.0


def key() -> str:
    return subprocess.run(["security", "find-generic-password", "-a", "velocity", "-s", "velocity-tiingo-key", "-w"],
                          capture_output=True, text=True, check=True).stdout.strip()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    token = key()
    ctx = ssl.create_default_context(cafile="/etc/ssl/cert.pem") if Path("/etc/ssl/cert.pem").exists() else None
    rows = list(csv.DictReader(SAMPLE.open()))
    todo = [r for r in rows if not (OUT / f"{r['symbol']}.json").exists()]
    print(f"{len(todo)} of {len(rows)} left to fetch", flush=True)
    for n, r in enumerate(todo, 1):
        url = (f"https://api.tiingo.com/tiingo/daily/{r['symbol'].lower()}/prices"
               f"?startDate={r['tiingo_start']}&endDate={r['tiingo_end']}")
        req = urllib.request.Request(url, headers={"Authorization": f"Token {token}"})
        try:
            with urllib.request.urlopen(req, timeout=60, context=ctx) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            print(f"{r['symbol']}: HTTP {exc.code}", flush=True)
            if exc.code == 429:  # over the hourly limit: wait and try this one again next run
                time.sleep(3600)
            time.sleep(PAUSE)
            continue
        except (urllib.error.URLError, TimeoutError) as exc:
            print(f"{r['symbol']}: {type(exc).__name__}", flush=True)
            time.sleep(PAUSE)
            continue
        (OUT / f"{r['symbol']}.json").write_text(json.dumps({"sample": r, "prices": data}), encoding="utf-8")
        print(f"{n}/{len(todo)} {r['symbol']}: {len(data)} days", flush=True)
        time.sleep(PAUSE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
