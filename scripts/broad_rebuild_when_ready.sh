#!/bin/bash
# S08-P08 rebuild (2026-11-13). The operator deleted ~/velocity-data/broad.duckdb while cleaning the Mac (2026-11-11)
# and asked, on the S08-P06 card: "sorry its deleted we need to do it again".
#
# Reloads the SAME universe file the studies use (docs/research/BROAD_UNIVERSE_2026-10-12.csv, their vintage) into
# ~/velocity-data/broad.duckdb. It never rebuilds or overwrites that dated file (broad_load_when_ready.sh would).
# Read-only and paper-only: ibkr_check.py and load_history.py connect with the read-only flag and refuse a live
# account; nothing here can place, change or cancel an order.
# It resumes where it stopped (--skip-loaded), so closing the window or a Gateway logout only pauses it: start it again.
#
#   Double-click "Velocity Rebuild Prices.command" on the Desktop, or run: scripts/broad_rebuild_when_ready.sh
set -o pipefail
cd "$(dirname "$0")/.." || exit 1
HOST="${VELOCITY_GATEWAY_HOST:-10.0.0.238}"
DATA="$HOME/velocity-data"
LOG="$DATA/logs/broad_rebuild_$(date -u +%Y-%m-%d).log"
mkdir -p "$DATA/logs"
say() { echo "$(date -u +%FT%TZ) $*" | tee -a "$LOG"; }

# One copy at a time: a second double-click would fight the first for the database's write lock.
LOCK="$DATA/logs/.broad_rebuild.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  OTHER="$(cat "$LOCK/pid" 2>/dev/null)"
  if [ -n "$OTHER" ] && kill -0 "$OTHER" 2>/dev/null; then
    echo "The rebuild is already running (process $OTHER); this window can be closed. Log: $DATA/logs/"
    exit 0
  fi
  rm -rf "$LOCK" && mkdir "$LOCK" || exit 1  # a stale lock from a closed window
fi
echo $$ > "$LOCK/pid"
trap 'rm -rf "$LOCK"' EXIT

say "Velocity: rebuilding the broad price database (about 9 hours). Keep this window open. Log: $LOG"
while true; do
  until .venv/bin/python scripts/ibkr_check.py --host "$HOST" >> "$LOG" 2>&1; do
    say "IB Gateway (Paper) is not answering at $HOST. Please log it in; next try in 5 minutes."
    sleep 300
  done
  say "The Gateway answers: loading 20 years of daily bars."
  if .venv/bin/python scripts/load_history.py --host "$HOST" --universe docs/research/BROAD_UNIVERSE_2026-10-12.csv \
       --years 20 --db "$DATA/broad.duckdb" --pace 300 --skip-loaded \
       --report "$DATA/logs/broad_coverage_rebuild.csv" 2>&1 | tee -a "$LOG"; then
    say "Done: broad.duckdb is rebuilt. You can close this window."
    break
  fi
  say "A step stopped (Gateway logout or restart?). Waiting for the Gateway again."
  sleep 300
done
