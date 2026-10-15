#!/usr/bin/env python3
"""Claude Code Stop hook: no Velocity work ends without updated notes and an updated board.

Checked in this order; the first problem is raised, once per stop:
1. Project files changed after the plan was last updated: run the board-keeper
   routine (planning/backlog.json and its session notes, SESSION_HANDOFF.md,
   PROJECT_STATE.json). Committed files are compared by commit time, so work and
   plan committed together pass; uncommitted files by their time on disk.
2. Files this session changed are not committed: commit (the post-commit hook pushes).
3. This session's commits are not pushed: push; the board mirrors only the pushed plan.
4. After the push, the hook runs ``trello_sync.py --verify``: the token reaches the
   board and the board matches the plan. A local session syncs the board itself
   (``--apply``); GitHub's scheduled job syncs cloud pushes every 2 hours (S00-P16:
   the free Actions minutes). A failure is raised once per commit (operator,
   2026-10-11: "make sure update is done at each conversation").
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLAN = ("planning/backlog.json", "SESSION_HANDOFF.md")
BOOKKEEPING = set(PLAN) | {"PROJECT_STATE.json", "SPRINT_DASHBOARD.md", "planning/BOARD_REPORT.md"}
OUT_OF_SYNC = 3  # trello_sync.py --verify: the board does not match the plan yet
NO_CREDENTIALS = 2  # no Trello credentials here (a cloud run): GitHub's scheduled job syncs the board


def git(*args: str) -> str:
    out = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=10)
    return out.stdout


def mtime(path: str) -> float:
    try:
        return (ROOT / path).stat().st_mtime
    except OSError:
        return 0.0


def changed_at(path: str, start: str, dirty: set[str]) -> float:
    """When this session last changed a file: its mtime while uncommitted, else its last commit time."""
    if path in dirty:
        return mtime(path)
    stamp = git("log", "-1", "--format=%ct", f"{start}..HEAD", "--", path).strip()
    return float(stamp) if stamp else 0.0


def block(reason: str) -> None:
    print(json.dumps({"decision": "block", "reason": reason}))


def verify() -> tuple[int, str]:
    try:
        out = subprocess.run([sys.executable, str(ROOT / "scripts" / "trello_sync.py"), "--verify"],
                             capture_output=True, text=True, timeout=40)
    except (OSError, subprocess.SubprocessError):
        return 1, "the Trello check did not finish within 40 seconds."
    return out.returncode, out.stdout.strip() or out.stderr.strip()[:300] or f"exit code {out.returncode}"


def check_board(record_path: Path, record: dict) -> None:
    """After this session's commits are pushed, confirm the board shows them (once per commit)."""
    head = git("rev-parse", "HEAD").strip()
    if not head or head == record.get("head") or head == record.get("board_checked"):
        return
    ahead = subprocess.run(["git", "-C", str(ROOT), "rev-list", "--count", "@{u}..HEAD"],
                           capture_output=True, text=True, timeout=10)
    if ahead.returncode == 0 and ahead.stdout.strip() not in ("", "0"):
        block(f"{ahead.stdout.strip()} commit(s) are not pushed, so the Trello board does not show them. "
              "Run sh scripts/git_push_pending.sh, then finish. If GitHub cannot be reached, tell the "
              "operator in one line.")
        return
    deadline = time.monotonic() + float(os.environ.get("VELOCITY_BOARD_WAIT", "20"))
    while True:
        code, text = verify()
        if code != OUT_OF_SYNC or time.monotonic() >= deadline:
            break
        time.sleep(10)  # a sync the session started may still be finishing
    record["board_checked"] = head
    try:
        record_path.write_text(json.dumps(record))
    except OSError:
        pass
    if code not in (0, NO_CREDENTIALS):
        block("The Trello check after the push did not pass: " + text + " Fix it before finishing: run "
              ".venv/bin/python scripts/trello_sync.py --apply (GitHub syncs only every 2 hours; by hand: gh "
              "workflow run trello-sync.yml), then confirm with --verify. If it cannot be fixed now, tell the "
              "operator in one line.")


def main() -> None:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = {}
    if payload.get("stop_hook_active"):
        return
    record_path = ROOT / ".git" / "velocity-sessions" / f"{payload.get('session_id')}.json"
    try:
        record = json.loads(record_path.read_text())
    except (OSError, ValueError):
        return
    baseline = set(record.get("dirty", []))
    start = record.get("head", "HEAD")
    changed = set(filter(None, git("diff", "--name-only", "-z", start).split("\0")))
    changed |= set(filter(None, git("ls-files", "--others", "--exclude-standard", "-z").split("\0")))
    porcelain = [entry for entry in git("status", "--porcelain", "-z").split("\0") if len(entry) > 3]
    uncommitted = {entry[3:] for entry in porcelain}
    work = sorted(p for p in changed - BOOKKEEPING - baseline if mtime(p))
    if work:
        # The plan must change with the newest work: in the same commit, a later one, or later on disk.
        newest_work = max(changed_at(p, start, uncommitted) for p in work)
        stale = [p for p in PLAN if changed_at(p, start, uncommitted) < newest_work]
        if stale:
            shown = ", ".join(work[:8]) + (" …" if len(work) > 8 else "")
            block(
                f"This session changed {len(work)} file(s) ({shown}) after the plan was last updated "
                f"({', '.join(stale)} not updated since). Before finishing, run the velocity-board-keeper "
                "routine: update planning/backlog.json (statuses, ticks, notes, a session_notes entry "
                "in plain English for the operator), SESSION_HANDOFF.md 'Where things stand' and "
                "PROJECT_STATE.json; run scripts/trello_sync.py --dashboard and --check; then commit "
                "and push, then sync the board (trello_sync.py --apply). If the work is mid-task and the operator "
                "is answering a question, say so in one line instead."
            )
            return
    dirty = [path for path in sorted(uncommitted) if path not in baseline]
    if dirty:
        block(f"{len(dirty)} file(s) changed in this session are not committed. Commit now "
              "(the post-commit hook pushes; then sync the board with trello_sync.py --apply), "
              "or say in one line why the work must stay uncommitted.")
        return
    check_board(record_path, record)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # a broken hook must never trap the session
        pass
