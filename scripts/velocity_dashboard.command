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

exec .venv/bin/streamlit run dashboard/app.py \
    --server.headless false \
    --server.showEmailPrompt false \
    --server.address 127.0.0.1 \
    --server.port 8502 \
    --browser.gatherUsageStats false
