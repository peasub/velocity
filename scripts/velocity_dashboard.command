#!/bin/bash
# Velocity dashboard: double-click to open it in your browser (read-only; it never trades,
# never changes the repo and serves on this Mac only). Close the Terminal window to stop it.
# A Desktop shortcut should be this one line, so it never goes stale:
#   exec "$HOME/Documents/velocity/scripts/velocity_dashboard.command"
REPO="${VELOCITY_REPO:-$HOME/Documents/velocity}"

fail() {
    echo
    echo "Velocity dashboard cannot start: $1"
    echo "To fix it: $2"
    echo
    printf "Press Return to close this window. "
    read -r _
    exit 1
}

[ -d "$REPO" ] || fail "the Velocity folder is missing ($REPO)." \
    "clone the repo there: git clone https://github.com/peasub/velocity.git \"$REPO\""
cd "$REPO" || fail "the Velocity folder cannot be opened ($REPO)." "check the folder's permissions."
[ -x .venv/bin/streamlit ] || fail "the Python environment (.venv) or Streamlit is missing." \
    "in Terminal run: cd \"$REPO\" && python3 -m venv .venv && .venv/bin/pip install -e \"resources[dev]\""

# Port 8502 already taken (2026-10-28: another tool started the old bot's dashboard there). If Velocity's own
# dashboard holds it (a second double-click), open the page; if another program does, say which and stop, so that
# page is never shown as Velocity's (Juno's S04-P12 review, round 2, R2-1).
PORT="${VELOCITY_DASHBOARD_PORT:-8502}"
URL="http://localhost:$PORT"
PID="$(lsof -nP -t -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null | head -n 1)"
if [ -n "$PID" ]; then
    WHERE="$(lsof -a -p "$PID" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')"
    WHAT="$(ps -o command= -p "$PID" 2>/dev/null)"
    case "$WHAT" in
        *dashboard/app.py*)
            if [ "$WHERE" = "$(pwd -P)" ]; then
                echo "The Velocity dashboard is already running: opening $URL"
                "${VELOCITY_OPEN:-open}" "$URL"
                exit 0
            fi ;;
    esac
    fail "port $PORT is in use by another program, not Velocity's dashboard: ${WHAT:-unknown} (in ${WHERE:-?})." \
        "close that program or its Terminal window, then double-click this again."
fi

exec .venv/bin/streamlit run dashboard/app.py \
    --server.headless false \
    --server.showEmailPrompt false \
    --server.address 127.0.0.1 \
    --server.port "$PORT" \
    --browser.gatherUsageStats false
