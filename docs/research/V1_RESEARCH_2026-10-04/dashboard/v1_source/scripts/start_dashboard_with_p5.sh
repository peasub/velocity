#!/usr/bin/env bash
# [DASH-RELIABLE 2026-06-01] Self-healing dashboard-only launcher.
#
# Why this exists: launching the dashboard a second time used to fail with
# "Port 8501 is not available" because a previous Streamlit (or an orphaned P5
# loop from a prior launch) was still alive holding the port. This launcher now
# SWEEPS the port + any stale managed children BEFORE starting, so a re-run is
# always clean — exactly what main.py's managed supervisor does on its own
# launch (see sidecar/process_supervisor.py).
#
# Two reliable ways to run the desk:
#   1. Full bot + dashboard + P5 (managed, version-aligned, auto-restarting):
#        ./scripts/start_live_desk.sh         # execs main.py; it owns them
#   2. Dashboard + P5 ONLY (no live trading) — this script. Re-runnable anytime.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PORT="${DASHBOARD_PORT:-8501}"

if [[ -d ".venv-1" ]]; then
  # shellcheck disable=SC1091
  source ".venv-1/bin/activate"
elif [[ -d ".venv" ]]; then
  # shellcheck disable=SC1091
  source ".venv/bin/activate"
fi

mkdir -p run_logs

# --- pre-launch sweep: free the port + kill stale managed children ----------
# 1) Anything LISTENing on the dashboard port (a stale Streamlit).
sweep_port() {
  local pids
  pids="$(lsof -nP -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true)"
  if [[ -n "$pids" ]]; then
    echo "Sweeping stale process(es) on port $PORT: $pids"
    # shellcheck disable=SC2086
    kill $pids 2>/dev/null || true
    sleep 1
    pids="$(lsof -nP -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true)"
    if [[ -n "$pids" ]]; then
      # shellcheck disable=SC2086
      kill -9 $pids 2>/dev/null || true
      sleep 1
    fi
  fi
}

# 2) Orphaned dashboard / P5 loops that were never reaped (match the same
#    cmdline markers the managed supervisor sweeps).
sweep_orphans() {
  local pids
  pids="$(pgrep -f "dashboard/dashboard.py|sidecar.macro_news.run_context" 2>/dev/null || true)"
  if [[ -n "$pids" ]]; then
    echo "Sweeping orphaned dashboard/P5 loop(s): $pids"
    # shellcheck disable=SC2086
    kill $pids 2>/dev/null || true
    sleep 1
  fi
}

sweep_port
sweep_orphans

# --- start fresh P5 sidecar + dashboard -------------------------------------
python3 -m sidecar.macro_news.run_context \
  --feeds free \
  --version-dir latest \
  --loop-sec 60 \
  >> run_logs/p5_sidecar.log 2>&1 &
P5_PID=$!

cleanup() {
  kill "$P5_PID" >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM

echo "Dashboard: http://localhost:$PORT"
echo "P5 log:    run_logs/p5_sidecar.log"
echo "Starting dashboard with P5 sidecar. Press Ctrl-C to stop both."

exec streamlit run dashboard/dashboard.py \
  --server.port "$PORT" \
  --server.headless true
