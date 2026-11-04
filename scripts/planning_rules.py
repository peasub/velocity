"""Shared, read-only rules over planning/backlog.json (standard library only).

One owner for the rules that the Trello board, SPRINT_DASHBOARD.md (scripts/trello_sync.py),
the team queue (scripts/team_queue.py) and the operator dashboard (dashboard/build_progress.py)
all show, so that the views cannot drift apart (S04-P07 review, finding 2).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Any, Collection, Iterable, Mapping

NOT_MEMBERS = ("Operator", "AI dev")  # owners outside the team roster
OWNER_PART = re.compile(r"^\s*(?P<name>[^()]+?)\s*(?:\([^()]*\))?\s*$")  # "Name" or "Name (role)"
DAY = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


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


def real_day(value: Any) -> str:
    """``value`` when it is a string spelling a real day, ``YYYY-MM-DD`` and nothing else (no trailing line break,
    no other form); otherwise "". Such days compare as text, so the gate rules compare nothing else."""
    if isinstance(value, str) and DAY.fullmatch(value):
        try:
            dt.date.fromisoformat(value)
        except ValueError:
            return ""
        return value
    return ""


def has_words(note: dict[str, Any]) -> bool:
    """A note whose text is a string with something in it after stripping: a blank note says nothing (Juno's S00-P25
    review, round 3, R3-3)."""
    return isinstance(note.get("text"), str) and bool(note["text"].strip())


def notes_of(entry: dict[str, Any]) -> list[Any]:
    """An entry's notes; a ``notes`` that is not a list (null, say) reads as none, so ``operator_go_problem`` does not
    crash on it, and --check's ``check_notes`` reports it (Juno's S00-P25 review, round 2, R2-5). The elements are
    returned as they are: each caller checks a note's own shape. ``open_question`` does not use this: it holds such an
    entry (round 3, R3-1)."""
    notes = entry.get("notes")
    return notes if isinstance(notes, list) else []


UNREADABLE_NOTES = {"from": "Claude", "needs_reply": True, "date": "?",
                    "text": "This entry's notes are not a list, so its conversation cannot be read: fix the plan "
                            "(`python scripts/trello_sync.py --check` names the entry)."}


def open_question(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Claude's latest note that needs the operator's answer, or None once a later note of theirs answers it.

    An entry whose ``notes`` is present but not a list cannot be read, so it is held: a stand-in question stops the
    queue from offering it and shows it under "Waiting on you" until the plan is fixed. A note that is not an object
    cannot carry ``needs_reply`` and is skipped (Juno's S00-P25 review, round 3, R3-1 and R3-3)."""
    if "notes" in entry and not isinstance(entry["notes"], list):
        return dict(UNREADABLE_NOTES)
    waiting = None
    for note in notes_of(entry):
        if not isinstance(note, dict):
            continue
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
AFTER_SPRINT = {"GATE-J": "S16"}  # ADR-012 rule 5: the GO is given after this sprint's results
VERDICT_FIELDS = ("result", "date", "by", "source")


def finish_day(sprint: dict[str, Any]) -> str:
    """The day a sprint ended: its recorded ``finished`` day; "" when none is recorded or it is not a real day. There
    is no fallback to the planned ``end``: a sprint that runs late would let a GO predate its results. The day Gate J's
    GO must not come before (Juno's S00-P25 review, round 2, R2-1c; S08-P11 review, F2)."""
    return real_day(sprint.get("finished"))


def done_sprints(sprints: Iterable[dict[str, Any]]) -> Mapping[str, str]:
    """The sprints that are DONE by ``sprint_status``: each id with its ``finish_day``. A mapping is a collection of
    its ids, so ``in`` and iteration read ids as they did when this was a set of them."""
    return {s["id"]: finish_day(s) for s in sprints if sprint_status(s)[0] == "DONE"}


def operator_go_problem(gate: dict[str, Any], done: Collection[str]) -> str:
    """What a GO on Gate D or Gate J still lacks, or "" (Juno's S00-P25 review, F1; round 2, R2-1 and R2-4; round 3,
    R3-3 and R3-4). The code checks only this:
    - a verdict by "operator", with a real day;
    - every note on the gate comes from exactly "Claude" or "You";
    - every note marked as the operator's (``"from": "You"``) on the gate has words in it and a real day, so none is
      skipped as unreadable (a skipped retraction would pass a GO that was taken back);
    - the latest of them is dated on the verdict's day: a later word from the operator forces a re-read and a
      re-dated verdict;
    - that note answers a question: a Claude note with ``needs_reply`` true stands open before it in the gate's notes,
      as ``open_question`` reads them, and is dated on or before it;
    - for Gate J, sprint S16 is DONE (``done``, from ``done_sprints``), its ``finished`` day is recorded, and the
      verdict is dated on or after it; a ``done`` that does not carry that day fails closed.
    It cannot tell what the words say or who wrote them: Juno reads them in her review of any commit that records a GO
    on Gate D or J."""
    verdict = gate.get("verdict") if isinstance(gate.get("verdict"), dict) else {}
    if verdict.get("by") != "operator":
        return "a verdict by 'operator', never a team member"
    day = real_day(verdict.get("date"))
    notes = [n for n in notes_of(gate) if isinstance(n, dict)]
    if any(n.get("from") not in ("Claude", "You") for n in notes):  # "you" or "Operator" would hide a retraction
        return "every note on the gate to come from exactly 'Claude' or 'You' (--check names the note)"
    spoken = [(real_day(n.get("date")), i) for i, n in enumerate(notes) if n.get("from") == "You"]
    if any(not when or not has_words(notes[i]) for when, i in spoken):
        return ("every note marked as the operator's ('from': 'You') on the gate to have words in it and a real day, "
                "YYYY-MM-DD (--check names the note)")
    if not spoken:
        return ("a note marked as the operator's ('from': 'You', with words in it) on the gate, dated the verdict's "
                "day (Juno's review reads the words)")
    latest, at = max(spoken)  # the latest day; of notes from the same day, the one added last
    if not day or latest != day:
        return (f"the operator's latest note on the gate to be dated {verdict.get('date')}, the verdict's day (it is "
                f"dated {latest}; a later word forces a re-dated verdict)")
    asked = open_question({"notes": notes[:at]})
    if asked is None or not real_day(asked.get("date")) or asked["date"] > latest:
        return ("the operator's latest note to answer a Claude note on the gate that has needs_reply true, comes "
                "before it in the notes and is dated on or before it, the team's question (Juno's review reads the "
                "words)")
    sprint = AFTER_SPRINT.get(gate.get("id", ""))
    if sprint and sprint not in done:
        return f"sprint {sprint} DONE (ADR-012 rule 5)"
    if sprint:
        finished = real_day(done.get(sprint)) if isinstance(done, Mapping) else ""
        if not finished:
            return (f"sprint {sprint} to record the day it ended (finished), because the GO is given after its "
                    "results (ADR-012 rule 5)")
        if day < finished:
            return (f"a verdict dated on or after the day sprint {sprint} ended, {finished} (ADR-012 rule 5: given "
                    "after its results)")
    return ""


def gate_passed(gate: dict[str, Any], done: Collection[str]) -> bool:
    """A gate is passed only when DONE with a complete GO verdict, on Gates D and J the operator's own. ``done``:
    the DONE sprints, as ``done_sprints`` returns them. Every reader of a gate's status uses this one rule (Juno's
    S00-P25 review, F4)."""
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
