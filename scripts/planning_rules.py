"""Shared, read-only rules over planning/backlog.json (standard library only).

One owner for the rules that the Trello board, SPRINT_DASHBOARD.md (scripts/trello_sync.py),
the team queue (scripts/team_queue.py) and the operator dashboard (dashboard/build_progress.py)
all show, so that the views cannot drift apart (S04-P07 review, finding 2).
"""
from __future__ import annotations

from typing import Any


def open_question(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Claude's latest note that needs the operator's answer, or None once a later note of theirs answers it."""
    waiting = None
    for note in entry.get("notes", []):
        if note.get("from") == "You":
            waiting = None
        elif note.get("from") == "Claude" and note.get("needs_reply") is True:
            waiting = note
    return waiting


def sprint_status(sprint: dict[str, Any]) -> tuple[str, str]:
    """(status, progress) of a sprint. Every package counts, DEFERRED ones included."""
    if sprint["detail"] == "epic":
        return sprint["status"], "epic"
    statuses = [p["status"] for p in sprint["packages"]]
    done = statuses.count("DONE")
    progress = f"{done}/{len(statuses)} done"
    if done == len(statuses):
        return "DONE", progress
    if any(s in ("IN PROGRESS", "REVIEW", "DONE") for s in statuses):
        return "IN PROGRESS", progress
    if "BLOCKED" in statuses:
        return f"NOT STARTED ({statuses.count('BLOCKED')} blocked)", progress
    return "NOT STARTED", progress
