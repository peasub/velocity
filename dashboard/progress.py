"""Read-only summary of planning/backlog.json for the operator dashboard.

Standard library only. It never writes: the dashboard is telemetry with no side
effects on decision state (AGENTS.md; V1 dashboard lesson "read-only by contract").
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BACKLOG_PATH = ROOT / "planning" / "backlog.json"
STATUSES = ("NOT STARTED", "IN PROGRESS", "REVIEW", "BLOCKED", "DONE", "DEFERRED")


@dataclass(frozen=True)
class SprintRow:
    id: str
    name: str
    start: str
    end: str
    status: str
    done: int
    total: int  # 0 for an epic sprint (packages not split out yet)
    current: bool


@dataclass(frozen=True)
class Waiting:
    id: str
    title: str
    asked: str
    text: str


@dataclass(frozen=True)
class Progress:
    packages_by_status: dict[str, int]
    sprints: list[SprintRow]
    next_gates: list[dict[str, str]]
    waiting: list[Waiting]
    notes: list[dict[str, str]] = field(default_factory=list)

    @property
    def packages_done(self) -> int:
        return self.packages_by_status.get("DONE", 0)

    @property
    def packages_total(self) -> int:
        return sum(n for s, n in self.packages_by_status.items() if s != "DEFERRED")


def load_backlog(path: Path = BACKLOG_PATH) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def open_question(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Claude's latest needs_reply note, unless a later note from the operator answers it."""
    waiting = None
    for note in entry.get("notes", []):
        if note.get("from") == "You":
            waiting = None
        elif note.get("from") == "Claude" and note.get("needs_reply") is True:
            waiting = note
    return waiting


def _entries(backlog: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for sprint in backlog.get("sprints", []):
        out.append(sprint)
        out += [p for p in sprint.get("packages", []) if isinstance(p, dict)]
    return out + list(backlog.get("gates", [])) + list(backlog.get("decisions", []))


def summarize(backlog: dict[str, Any], notes: int = 5, gates: int = 3) -> Progress:
    by_status = {s: 0 for s in STATUSES}
    rows: list[SprintRow] = []
    current = set(backlog.get("current_sprints", []))
    for sprint in backlog.get("sprints", []):
        pkgs = [p for p in sprint.get("packages", []) if isinstance(p, dict)]
        for p in pkgs:
            by_status[p.get("status", "NOT STARTED")] = by_status.get(p.get("status", "NOT STARTED"), 0) + 1
        counted = [p for p in pkgs if p.get("status") != "DEFERRED"]
        done = sum(p.get("status") == "DONE" for p in counted)
        if sprint.get("detail") == "epic":
            status = sprint.get("status", "NOT STARTED")
        elif counted and done == len(counted):
            status = "DONE"
        elif any(p.get("status") in ("IN PROGRESS", "REVIEW", "DONE") for p in counted):
            status = "IN PROGRESS"
        else:
            status = "NOT STARTED"
        rows.append(SprintRow(sprint["id"], sprint.get("name", ""), sprint.get("start", ""), sprint.get("end", ""),
                              status, done, 0 if sprint.get("detail") == "epic" else len(counted),
                              sprint["id"] in current))
    open_gates = sorted((g for g in backlog.get("gates", []) if g.get("status") != "DONE"),
                        key=lambda g: g.get("due", ""))
    waiting = []
    for entry in _entries(backlog):
        q = open_question(entry)
        if q:
            waiting.append(Waiting(entry.get("id", ""), entry.get("title") or entry.get("name", ""),
                                   q.get("date", ""), q.get("text", "")))
    indexed = list(enumerate(backlog.get("session_notes", [])))
    latest = [n for _, n in sorted(indexed, key=lambda pair: (pair[1].get("date", ""), pair[0]), reverse=True)]
    return Progress(by_status, rows,
                    [{"id": g["id"], "title": g.get("title", ""), "due": g.get("due", "")} for g in open_gates[:gates]],
                    waiting, latest[:notes])
