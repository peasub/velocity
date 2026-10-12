#!/bin/sh
# Velocity dashboard: double-click to open it in your browser (read-only; it never trades).
# Close the Terminal window to stop it.
cd "$HOME/Documents/velocity" || exit 1
git pull -q 2>/dev/null
exec .venv/bin/streamlit run dashboard/app.py --server.headless false --browser.gatherUsageStats false
