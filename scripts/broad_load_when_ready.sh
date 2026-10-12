#!/bin/sh
# S08-P08: wait until the paper IB Gateway answers, then build the broad universe and load its history.
# Read-only and paper-only (both scripts refuse a live account). Both steps resume where they stopped, and the
# whole job retries until it completes, so a Gateway logout or restart only pauses it.
#   nohup sh scripts/broad_load_when_ready.sh > ~/velocity-data/logs/broad_universe.log 2>&1 &
cd "$(dirname "$0")/.."
HOST=10.0.0.238
while true; do
  until .venv/bin/python scripts/ibkr_check.py --host "$HOST" > /dev/null 2>&1; do
    echo "$(date -u +%FT%TZ) gateway not answering; next try in 5 minutes"
    sleep 300
  done
  echo "$(date -u +%FT%TZ) gateway answers: building the universe"
  if .venv/bin/python scripts/build_broad_universe.py --host "$HOST" --out docs/research/BROAD_UNIVERSE_2026-10-12.csv &&
     echo "$(date -u +%FT%TZ) loading 20 years of daily bars" &&
     .venv/bin/python scripts/load_history.py --host "$HOST" --universe docs/research/BROAD_UNIVERSE_2026-10-12.csv \
       --years 20 --db "$HOME/velocity-data/broad.duckdb" --pace 300 --skip-loaded \
       --report "$HOME/velocity-data/logs/broad_coverage.csv"; then
    echo "$(date -u +%FT%TZ) done"
    break
  fi
  echo "$(date -u +%FT%TZ) a step failed; waiting for the gateway again"
  sleep 300
done
