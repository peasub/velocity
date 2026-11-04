"""Read-only summary of planning/backlog.json for the operator dashboard (S04-P07).

Standard library only. It never writes: the dashboard is telemetry with no side
effects on decision state (AGENTS.md; V1 dashboard lesson "read-only by contract").
Sprint status and open questions come from scripts/planning_rules.py, the same
rules the Trello board and SPRINT_DASHBOARD.md use.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

ROOT = Path(__file__).resolve().parent.parent
BACKLOG_PATH = ROOT / "planning" / "backlog.json"
STATUSES = ("NOT STARTED", "IN PROGRESS", "REVIEW", "BLOCKED", "DONE", "DEFERRED")

sys.path.insert(0, str(ROOT / "scripts"))
from planning_rules import (  # noqa: E402,F401  (pm_report: app.py; one_line, gate_passed: build_picture.py)
    breakthrough_text, done_sprints, entries, finish_day, gate_passed, newest_first, one_line, open_question,
    pm_report, sprint_status)


@dataclass(frozen=True)
class SprintRow:
    id: str
    name: str
    start: str
    end: str
    status: str  # as on the Trello board, e.g. "IN PROGRESS" or "NOT STARTED (1 blocked)"
    progress: str  # "4/5 done", or "epic" when the sprint is not split into packages yet
    done: int
    total: int  # every package, DEFERRED included (the board's rule); 0 for an epic sprint
    current: bool
    deferred: int = 0  # the DEFERRED packages among total
    blocked: int = 0  # the BLOCKED packages among total
    stage: str = ""  # the sprint's build stage, a key of backlog["stages"] ("1" to "6")
    finish: str = ""  # the day it ended (``finish_day``): what Gate J's GO is dated against

    @property
    def epic(self) -> bool:
        return self.progress == "epic"

    @property
    def counts(self) -> str:
        """The package count in words, as the Sprints list and the build picture's hover text show it: "4/5 done
        (1 deferred)", or "not yet planned" for an epic."""
        if self.epic:
            return "not yet planned"
        return self.progress + (f" ({self.deferred} deferred)" if self.deferred else "")

    @property
    def planned(self) -> int:
        """Packages still in the plan: every package but the DEFERRED ones (the headline's rule; 0 for an epic)."""
        return self.total - self.deferred

    @property
    def percent(self) -> int:
        """How much of the sprint is done, 0-100: its DONE packages out of the planned ones (DEFERRED left out, as in
        the headline and the board's DONE rule), rounded down, so only a sprint the board calls DONE reads 100. A
        sprint with nothing planned (an epic, not split into packages yet) reads 100 when DONE, else 0. The sprint
        bars and the build picture both use this one number (S04-P11)."""
        if self.planned:
            return 100 * self.done // self.planned
        return 100 if self.status == "DONE" else 0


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
    breakthroughs: list[dict[str, str]] = field(default_factory=list)  # newest first: date, name, text (S00-P15)

    @property
    def packages_done(self) -> int:
        return self.packages_by_status.get("DONE", 0)

    @property
    def packages_total(self) -> int:
        return sum(n for s, n in self.packages_by_status.items() if s != "DEFERRED")

    @property
    def sprints_unplanned(self) -> int:
        return sum(s.epic for s in self.sprints)

    @property
    def headline(self) -> str:
        """Build progress without false readiness: split packages only cover the planned sprints."""
        text = f"{self.packages_done}/{self.packages_total} planned packages done"
        if self.sprints_unplanned:
            text += f"; {self.sprints_unplanned} of {len(self.sprints)} sprints not yet planned"
        return text


def load_backlog(path: Path = BACKLOG_PATH) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def by_due(gates: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Gates by due date, the earliest first, as "Next gates" and the build picture's stage columns list them: gates
    due the same day keep their plan order (the sort is stable), and a gate with no date comes last (S04-P11)."""
    return sorted(gates, key=lambda g: str(g.get("due") or "9999"))


def summarize(backlog: dict[str, Any], notes: int = 5, gates: int = 3, breakthroughs: int = 5) -> Progress:
    by_status = {s: 0 for s in STATUSES}
    rows: list[SprintRow] = []
    current = set(backlog.get("current_sprints", []))
    for sprint in backlog.get("sprints", []):
        status, progress = sprint_status(sprint)
        pkgs = [] if progress == "epic" else sprint.get("packages", [])
        for p in pkgs:
            by_status[p["status"]] = by_status.get(p["status"], 0) + 1
        rows.append(SprintRow(sprint["id"], sprint.get("name", ""), sprint.get("start", ""), sprint.get("end", ""),
                              status, progress, sum(p["status"] == "DONE" for p in pkgs), len(pkgs),
                              sprint["id"] in current, deferred=sum(p["status"] == "DEFERRED" for p in pkgs),
                              blocked=sum(p["status"] == "BLOCKED" for p in pkgs), stage=str(sprint.get("stage", "")),
                              finish=finish_day(sprint)))
    done = done_sprints(backlog.get("sprints", []))
    open_gates = by_due(g for g in backlog.get("gates", []) if not gate_passed(g, done))
    waiting = []
    for entry in entries(backlog):
        q = open_question(entry)
        if q:
            waiting.append(Waiting(entry.get("id", ""), entry.get("title") or entry.get("name", ""),
                                   q.get("date", ""), q.get("text", "")))
    names = {m["id"]: m["name"] for m in backlog.get("team", {}).get("members", [])}
    return Progress(by_status, rows,
                    [{"id": g["id"], "title": g.get("title", ""), "due": g.get("due", "")} for g in open_gates[:gates]],
                    waiting, newest_first(backlog.get("session_notes", []))[:notes],
                    [{"date": b["date"], "name": names.get(b["by"], b["by"]), "text": breakthrough_text(b)}
                     for b in newest_first(backlog.get("breakthroughs", []))[:breakthroughs]])
