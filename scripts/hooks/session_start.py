#!/usr/bin/env python3
"""Claude Code SessionStart hook: give every Velocity session the operator's notes.

Prints (into the session's context) where things stand, the latest session
notes, and what the operator added on the Trello board since the last session.
It also records the starting commit so the Stop hook can tell what this session
changed. It never fails the session: every problem becomes a one-line note.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def git(*args: str) -> str:
    out = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=10)
    return out.stdout  # unstripped: porcelain lines start with a meaningful space


def section(text: str, heading: str) -> str:
    lines, keep = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            keep = line.strip() == heading
            continue
        if keep:
            lines.append(line)
    return "\n".join(lines).strip()


def main() -> None:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = {}
    session = str(payload.get("session_id") or "unknown")
    try:
        state_dir = ROOT / ".git" / "velocity-sessions"
        state_dir.mkdir(exist_ok=True)
        for old in state_dir.glob("*.json"):  # keep a month of session records
            if old.stat().st_mtime < time.time() - 30 * 86400:
                old.unlink()
        (state_dir / f"{session}.json").write_text(json.dumps({
            "head": git("rev-parse", "HEAD").strip(),
            "dirty": [e[3:] for e in git("status", "--porcelain", "-z").split("\0") if len(e) > 3],
        }))
    except (OSError, subprocess.SubprocessError):
        pass

    print("VELOCITY SESSION START NOTES (automatic; written for the operator and this session)")
    try:
        handoff = (ROOT / "SESSION_HANDOFF.md").read_text(encoding="utf-8")
        print("\n## Where things stand (SESSION_HANDOFF.md)\n" + section(handoff, "## Where things stand"))
    except OSError:
        print("\nSESSION_HANDOFF.md is missing.")
    try:
        backlog = json.loads((ROOT / "planning" / "backlog.json").read_text(encoding="utf-8"))
        indexed = list(enumerate(backlog.get("session_notes", [])))
        notes = [n for _, n in sorted(indexed, key=lambda pair: (pair[1]["date"], pair[0]), reverse=True)][:2]
        if notes:
            print("\n## Latest session notes")
            for note in notes:
                print(f"- {note['date']}: {note['text']}")
    except (OSError, ValueError, KeyError):
        print("\nplanning/backlog.json could not be read.")
    try:
        report = subprocess.run([sys.executable, str(ROOT / "scripts" / "trello_sync.py"), "--report"],
                                capture_output=True, text=True, timeout=30)
        print("\n" + (report.stdout.strip() or "Board report failed: " + report.stderr.strip()[:300]))
    except subprocess.TimeoutExpired:
        print("\nBoard report timed out; run scripts/trello_sync.py --report later.")
    print("\nFIRST: give the operator a short brief from these notes (new comments and ideas, "
          "what changed, what is next). Record any comment as a note in planning/backlog.json, "
          "with the operator's own words, and move comments_read_through forward. "
          "LAST: before you finish, update the plan and leave notes (velocity-board-keeper routine).")


if __name__ == "__main__":
    main()
