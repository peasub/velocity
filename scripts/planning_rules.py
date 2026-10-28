"""Shared, read-only rules over planning/backlog.json (standard library only).

One owner for the rules that the Trello board, SPRINT_DASHBOARD.md (scripts/trello_sync.py),
the team queue (scripts/team_queue.py) and the operator dashboard (dashboard/build_progress.py)
all show, so that the views cannot drift apart (S04-P07 review, finding 2).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Collection, Iterable

NOT_MEMBERS = ("Operator", "AI dev")  # owners outside the team roster
OWNER_PART = re.compile(r"^\s*(?P<name>[^()]+?)\s*(?:\([^()]*\))?\s*$")  # "Name" or "Name (role)"


def one_line(text: str) -> str:
    """Text with every run of whitespace, line breaks included, made one space: a team.log ``did`` stays one table
    row on the dashboard and one bullet on the Trello card (S00-P12 review, must fix 3)."""
    return " ".join(str(text).split())


def newest_first(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Dated entries, newest first; of the entries from the same day, the one added last comes first."""
    indexed = list(enumerate(entries))
    return [e for _, e in sorted(indexed, key=lambda pair: (pair[1].get("date", ""), pair[0]), reverse=True)]


def breakthrough_text(entry: dict[str, Any]) -> str:
    """One breakthrough on one line: the board's card and comment, SPRINT_DASHBOARD.md and the operator dashboard all
    show this text (S00-P14; S00-P15). The label and what it means in plain words come first, then the finding and the
    source (operator, 2026-10-14: "good we need to oconver this to a meaning simple meaning"; S00-P17). The evidence
    label leads, one word ahead of the meaning, so an INFERRED meaning never reads as fact (Juno's S00-P17 review, F3)."""
    return (f"{entry['label']}: {one_line(entry['meaning'])} ({one_line(entry['finding'])} "
            f"Source: `{entry['source'].strip()}`)")


def notes_of(entry: dict[str, Any]) -> list[Any]:
    """An entry's notes; a ``notes`` that is not a list (null, say) reads as none, so ``open_question`` and
    ``operator_go_problem`` do not crash on it, and --check's ``check_notes`` reports it (Juno's S00-P25 review, round
    2, R2-5). The elements are returned as they are: each caller checks a note's own shape."""
    notes = entry.get("notes")
    return notes if isinstance(notes, list) else []


def open_question(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Claude's latest note that needs the operator's answer, or None once a later note of theirs answers it."""
    waiting = None
    for note in notes_of(entry):
        if note.get("from") == "You":
            waiting = None
        elif note.get("from") == "Claude" and note.get("needs_reply") is True:
            waiting = note
    return waiting


def sprint_status(sprint: dict[str, Any]) -> tuple[str, str]:
    """(status, progress) of a sprint. Progress counts every package, DEFERRED ones included; the sprint is DONE
    once every package that is not DEFERRED is DONE, the same rule as the packages-done total (S00-P11 review)."""
    if sprint["detail"] == "epic":
        return sprint["status"], "epic"
    statuses = [p["status"] for p in sprint["packages"]]
    done = statuses.count("DONE")
    progress = f"{done}/{len(statuses)} done"
    if done and done + statuses.count("DEFERRED") == len(statuses):
        return "DONE", progress
    if statuses and statuses.count("DEFERRED") == len(statuses):
        return "DEFERRED", progress
    if any(s in ("IN PROGRESS", "REVIEW", "DONE") for s in statuses):
        return "IN PROGRESS", progress
    if "BLOCKED" in statuses:
        return f"NOT STARTED ({statuses.count('BLOCKED')} blocked)", progress
    return "NOT STARTED", progress


OPERATOR_GATES = ("GATE-D", "GATE-J")  # the operator's own decisions (PROTOCOL.md §4; ADR-012 rule 5)
AFTER_SPRINT = {"GATE-J": "S16"}  # ADR-012 rule 5; the code checks only that S16 is DONE, Juno's review the timing
VERDICT_FIELDS = ("result", "date", "by", "source")


def done_sprints(sprints: Iterable[dict[str, Any]]) -> frozenset[str]:
    """Ids of the sprints that are DONE by ``sprint_status``."""
    return frozenset(s["id"] for s in sprints if sprint_status(s)[0] == "DONE")


def operator_go_problem(gate: dict[str, Any], done: Collection[str]) -> str:
    """What a GO on Gate D or Gate J still lacks, or "" (Juno's S00-P25 review, F1). The code checks only this: a
    verdict by "operator"; a {"from": "You"} note on the gate dated on the verdict's day; for Gate J, sprint S16
    DONE. It cannot tell what the words say, whether they are the operator's latest, or whether Gate J's came after
    S16's results: Juno reads them in her review of any commit that records a GO on Gate D or J (round 2, R2-4)."""
    verdict = gate.get("verdict") if isinstance(gate.get("verdict"), dict) else {}
    if verdict.get("by") != "operator":
        return "a verdict by 'operator', never a team member"
    if not any(isinstance(n, dict) and n.get("from") == "You" and n.get("date") == verdict.get("date")
               for n in notes_of(gate)):
        return (f"a note from the operator ('from': 'You') on the gate dated {verdict.get('date')}, the verdict's day "
                "(Juno's review reads the words)")
    sprint = AFTER_SPRINT.get(gate.get("id", ""))
    if sprint and sprint not in done:
        return f"sprint {sprint} DONE (ADR-012 rule 5; Juno's review checks that the words came after its results)"
    return ""


def gate_passed(gate: dict[str, Any], done: Collection[str]) -> bool:
    """A gate is passed only when DONE with a complete GO verdict, on Gates D and J the operator's own. ``done``:
    the DONE sprint ids. Every reader of a gate's status uses this one rule (Juno's S00-P25 review, F4)."""
    verdict = gate.get("verdict")
    return (gate.get("status") == "DONE" and isinstance(verdict, dict) and verdict.get("result") == "GO"
            and all(isinstance(verdict.get(k), str) and verdict[k].strip() for k in VERDICT_FIELDS)
            and (gate.get("id") not in OPERATOR_GATES or not operator_go_problem(gate, done)))


def member_ids(owner: str, members: list[dict[str, Any]]) -> list[str]:
    """Team member ids named in a free-text owner, e.g. "Quinn (quant) + Operator" -> ["quinn"].
    The operator and names outside the roster ("AI dev") are left out."""
    by_name = {m["name"].casefold(): m["id"] for m in members}
    found = []
    for part in owner.split("+"):
        name = part.split("(")[0].strip().casefold()
        if name in by_name and by_name[name] not in found:
            found.append(by_name[name])
    return found


def unknown_owner_parts(owner: str, members: list[dict[str, Any]]) -> list[str]:
    """The parts of an owner, split on "+", that are not "Name" or "Name (role)" with a roster name, "Operator" or
    "AI dev". ``member_ids`` would miss a builder in them: "Rowan and Kai", "Rowan (architect), Kai (senior
    developer)" (S00-P15; Juno's S00-P13 review, F5)."""
    known = {m["name"].casefold() for m in members} | {name.casefold() for name in NOT_MEMBERS}
    bad = []
    for part in owner.split("+"):
        match = OWNER_PART.match(part)
        if not match or match["name"].casefold() not in known:
            bad.append(part.strip())
    return bad


def entries(backlog: dict[str, Any]) -> list[dict[str, Any]]:
    """Every entry that can carry notes, in board order: each sprint then its packages, then gates and decisions."""
    out: list[dict[str, Any]] = []
    for sprint in backlog.get("sprints", []):
        out.append(sprint)
        out += [p for p in sprint.get("packages", []) if isinstance(p, dict)]
    return out + list(backlog.get("gates", [])) + list(backlog.get("decisions", []))


@dataclass(frozen=True)
class Item:
    """One blocked or waiting entry: what it is, who owns the next step, and why it is stuck."""
    id: str
    title: str
    owner: str
    why: str


@dataclass(frozen=True)
class PMReport:
    """The project manager's one-minute report (S00-P11; operator, Inbox, 2026-10-12)."""
    sprints_done: int
    sprints_total: int
    packages_done: int
    packages_total: int  # planned packages, DEFERRED left out (the dashboard's headline rule)
    activity: tuple[tuple[str, int], ...]  # (member name, team.log lines), in roster order
    blocked: tuple[Item, ...]
    waiting: tuple[Item, ...]  # Claude asked, no answer from the operator recorded yet


def pm_report(backlog: dict[str, Any]) -> PMReport:
    """Counts and stuck items from the plan alone: read-only, the same numbers on the board and the dashboard."""
    sprints = backlog.get("sprints", [])
    packages = [p for s in sprints if s.get("detail") == "package" for p in s.get("packages", [])]
    team = backlog.get("team", {})
    log = team.get("log", [])
    activity = tuple((m["name"], sum(e.get("by") == m["id"] for e in log)) for m in team.get("members", []))
    blocked, waiting = [], []
    for e in entries(backlog):
        title = e.get("title") or e.get("name", "")
        if e.get("status") == "BLOCKED" and e.get("detail") != "package":  # a planned sprint's packages speak for it
            blocked.append(Item(e["id"], title, e.get("owner", "no owner yet"),
                                e.get("blocked_reason", "no reason recorded").rstrip(".")))
        asked = open_question(e)
        if asked:
            waiting.append(Item(e["id"], title, "the operator", f"asked {asked.get('date', '?')}"))
    return PMReport(
        sprints_done=sum(sprint_status(s)[0] == "DONE" for s in sprints), sprints_total=len(sprints),
        packages_done=sum(p["status"] == "DONE" for p in packages),
        packages_total=sum(p["status"] != "DEFERRED" for p in packages),
        activity=activity, blocked=tuple(blocked), waiting=tuple(waiting))


def pm_report_lines(r: PMReport) -> list[str]:
    """The report as a few plain-English markdown bullets."""
    unplanned = "" if r.packages_total else " (no sprint split into packages yet)"
    lines = [f"- **Done:** {r.sprints_done} of {r.sprints_total} sprints · "
             f"{r.packages_done} of {r.packages_total} planned packages{unplanned}",
             "- **Activity** (finished steps in team.log): "
             + (" · ".join(f"{name} {n}" for name, n in r.activity) or "no team yet")]
    lines.append(f"- **Blocked ({len(r.blocked)}):** "
                 + ("; ".join(f"{i.id} ({i.owner}): {i.why}" for i in r.blocked) or "nothing"))
    lines.append(f"- **Waiting on you ({len(r.waiting)}):** "
                 + (", ".join(f"{i.id} ({i.why})" for i in r.waiting) or "nothing"))
    return lines
