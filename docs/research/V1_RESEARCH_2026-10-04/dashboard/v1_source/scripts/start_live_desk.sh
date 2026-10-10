#!/usr/bin/env bash
# [V7.14.10 SIDECAR-COUPLE 2026-05-30] main.py now OWNS the external sidecars.
# The P5 macro/news context loop and the Streamlit dashboard are launched and
# torn down by main.py itself (see sidecar/process_supervisor.py +
# managed_sidecars_enable in config.py), so they restart version-aligned with a
# single `python3 main.py` restart. This launcher therefore only starts main.py;
# it no longer spawns the P5 sidecar / dashboard separately (that would double-
# launch them). To revert to launcher-owned children, set
# managed_sidecars_enable=False (or env KUCOIN_MANAGED_SIDECARS_ENABLE=0) and
# restore the previous launcher from git history.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT"

# [DAILY AUDIT FIX] A managed release carries only source.  Its mutable/secret
# surfaces remain under the host-local runtime root and its bytecode goes to a
# release-specific runtime cache.  A normal legacy checkout has neither marker
# and keeps the historical behavior unchanged.
MANAGED_RELEASE=0
if [[ "$(basename "$(dirname "$ROOT")")" == "releases" || -f ".release_commit" || -f ".release_bot_version" || -f ".runtime_root" ]]; then
  MANAGED_RELEASE=1
  if [[ ! -f ".release_commit" || ! -f ".release_bot_version" || ! -f ".runtime_root" ]]; then
    echo "Release markers are incomplete; refusing live startup." >&2
    exit 2
  fi
  IFS= read -r RELEASE_COMMIT < ".release_commit"
  IFS= read -r RELEASE_BOT_VERSION < ".release_bot_version"
  IFS= read -r RUNTIME_ROOT < ".runtime_root"
  if [[ ! "$RELEASE_COMMIT" =~ ^[0-9a-f]{40}$ ]]; then
    echo "Release commit marker is invalid; refusing live startup." >&2
    exit 2
  fi
  if [[ ! "$RELEASE_BOT_VERSION" =~ ^kucoin_bot_V[0-9]+(\.[0-9]+)*$ ]]; then
    echo "Release BOT_VERSION marker is invalid; refusing live startup." >&2
    exit 2
  fi
  if [[ "$(basename "$ROOT")" != "$RELEASE_COMMIT" || "$(basename "$(dirname "$ROOT")")" != "releases" ]]; then
    echo "Release path does not match its commit marker; refusing live startup." >&2
    exit 2
  fi
  DEPLOY_ROOT="$(cd "$ROOT/../.." && pwd -P)"
  if [[ ! -L "$DEPLOY_ROOT/current" ]]; then
    echo "Managed release is not selected by current; refusing live startup." >&2
    exit 2
  fi
  ACTIVE_ROOT="$(cd "$DEPLOY_ROOT/current" && pwd -P)"
  if [[ "$ACTIVE_ROOT" != "$ROOT" ]]; then
    echo "Managed release is not the active commit; refusing live startup." >&2
    exit 2
  fi
  if [[ "$RUNTIME_ROOT" != /* || ! -f "$RUNTIME_ROOT/.env" || ! -d "$RUNTIME_ROOT/PRL" || ! -d "$RUNTIME_ROOT/P5" || ! -d "$RUNTIME_ROOT/run_logs" ]]; then
    echo "Release runtime root is incomplete; refusing live startup." >&2
    exit 2
  fi
  if [[ ! -x ".venv-1/bin/python3" ]]; then
    echo "Managed release virtualenv is unusable; refusing live startup." >&2
    exit 2
  fi
  export KUCOIN_RELEASE_COMMIT="$RELEASE_COMMIT"
  export KUCOIN_RUNTIME_ROOT="$RUNTIME_ROOT"
  export BOT_VERSION="$RELEASE_BOT_VERSION"
  export PYTHONPYCACHEPREFIX="$RUNTIME_ROOT/run_logs/pycache/$RELEASE_COMMIT"
  mkdir -p "$PYTHONPYCACHEPREFIX"
fi

PYTHON_BIN="python3"
if [[ "$MANAGED_RELEASE" == "1" ]]; then
  PYTHON_BIN="$ROOT/.venv-1/bin/python3"
elif [[ -d ".venv-1" ]]; then
  # shellcheck disable=SC1091
  source ".venv-1/bin/activate"
elif [[ -d ".venv" ]]; then
  # shellcheck disable=SC1091
  source ".venv/bin/activate"
fi

mkdir -p run_logs

echo "main.py owns the P5 sidecar + dashboard (managed_sidecars_enable=True)."
echo "Dashboard:  http://localhost:8501"
echo "P5 log:     run_logs/p5_sidecar.log"
echo "Dash log:   run_logs/dashboard.log"
echo "Starting live bot in foreground. Press Ctrl-C to stop bot + all sidecars."

if [[ "$MANAGED_RELEASE" == "1" ]]; then
  CONTROL_PYTHON="/usr/bin/python3"
  if [[ ! -x "$CONTROL_PYTHON" ]]; then
    echo "Trusted macOS control interpreter is unavailable; refusing live startup." >&2
    exit 2
  fi
  exec env -u PYTHONPATH -u PYTHONHOME -u PYTHONSTARTUP -u PYTHONINSPECT \
    "$CONTROL_PYTHON" -I -S "$ROOT/scripts/release_manager.py" run-live --release-root "$ROOT"
fi
exec "$PYTHON_BIN" main.py
