#!/usr/bin/env python3
"""Claude Code Stop hook: no Velocity work ends without updated notes and a pushed plan.

If this session changed project files after the plan was last updated, Claude
is asked (once per stop) to run the board-keeper routine: update
planning/backlog.json and its session notes, SESSION_HANDOFF.md and
PROJECT_STATE.json, then commit, so that the push updates the Trello board.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLAN = ("planning/backlog.json", "SESSION_HANDOFF.md")
BOOKKEEPING = set(PLAN) | {"PROJECT_STATE.json", "SPRINT_DASHBOARD.md"}


def git(*args: str) -> str:
    out = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=10)
    return out.stdout


def mtime(path: str) -> float:
    try:
        return (ROOT / path).stat().st_mtime
    except OSError:
        return 0.0


def block(reason: str) -> None:
    print(json.dumps({"decision": "block", "reason": reason}))


def main() -> None:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = {}
    if payload.get("stop_hook_active"):
        return
    try:
        start = json.loads((ROOT / ".git" / "velocity-sessions" / f"{payload.get('session_id')}.json").read_text())
    except (OSError, ValueError):
        return
    baseline = set(start.get("dirty", []))
    changed = set(filter(None, git("diff", "--name-only", "-z", start.get("head", "HEAD")).split("\0")))
    changed |= set(filter(None, git("ls-files", "--others", "--exclude-standard", "-z").split("\0")))
    work = sorted(p for p in changed - BOOKKEEPING - baseline if mtime(p))
    if not work:
        return
    newest_work = max(mtime(p) for p in work)
    stale = [p for p in PLAN if mtime(p) < newest_work]
    if stale:
        shown = ", ".join(work[:8]) + (" …" if len(work) > 8 else "")
        block(
            f"This session changed {len(work)} file(s) ({shown}) after the plan was last updated "
            f"({', '.join(stale)} not updated since). Before finishing, run the velocity-board-keeper "
            "routine: update planning/backlog.json (statuses, ticks, notes, a session_notes entry "
            "in plain English for the operator), SESSION_HANDOFF.md 'Where things stand' and "
            "PROJECT_STATE.json; run scripts/trello_sync.py --dashboard and --check; then commit "
            "so that the push updates the Trello board. If the work is mid-task and the operator "
            "is answering a question, say so in one line instead."
        )
        return
    dirty = [entry[3:] for entry in git("status", "--porcelain", "-z").split("\0")
             if len(entry) > 3 and entry[3:] not in baseline]
    if dirty:
        block(f"The plan is updated but {len(dirty)} file(s) are not committed. Commit now "
              "(the post-commit hook pushes, and the push updates the Trello board), "
              "or say in one line why the work must stay uncommitted.")


if __name__ == "__main__":
    try:
        main()
    except Exception:  # a broken hook must never trap the session
        pass
