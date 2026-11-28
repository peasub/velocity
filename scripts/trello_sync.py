#!/usr/bin/env python3
"""Mirror planning/backlog.json onto the Velocity Trello board.

The repo is the single source of truth; the board is a view of it. A sync
creates missing lists, labels and cards, corrects cards that drifted, and
archives (never deletes) managed cards whose ID left the backlog. A card is
"managed" when its description ends with a ``velocity-id:`` line. Cards without
one, such as the operator's ideas in the Inbox list, are never touched.

The team: notes, replies and session notes may carry ``"by": "<member id>"``
from the ``team`` roster (the Dream Team). Their comments then open with that
member's emoji, name and role instead of "🤖 Claude", and the "Dream Team" card
shows who is working on what (``planning/claims/``) and each member's activity
(``team.log``).

Board policy for questions: a Claude note marked ``"needs_reply": true`` puts
its card at the top of "Your decisions" with the "Needs you" label, whatever
its status, until a later note from the operator records the answer. Then the
card returns to the list its status gives it. Done holds only finished work.
``--check`` rejects a Claude note that asks something (a question mark, "reply",
"tell me" …) without saying ``needs_reply`` true or false, unless the operator
has answered after it.

Breakthroughs (S00-P14; the operator's Inbox idea of 2026-10-14): the backlog's
``breakthroughs`` list holds special findings and innovations, each
``{"date", "by", "finding", "label", "source"}``. They show, newest first, on
their own "Breakthroughs" card in "Notes from Claude" and in a short dashboard
section. ``--check`` requires a real date that is not in the future (UTC), a
team member, a short finding, an evidence label (PROVEN, INFERRED, PROPOSED or
UNVERIFIED) and a source file that git tracks in the repo (``path``,
``path#anchor`` with an anchor of one of its Markdown headings, or ``path:lines``
with lines that exist, such as ``:26``, ``:27-38`` or ``:21-23,32``); the board
modes skip the source check.

Reviews (S00-P15): a package in REVIEW records the UTC date it moved there
(``review_since``), and only a package in REVIEW has one. Notes, session notes
and ``team.log`` lines may not be dated after today (UTC), and every part of a
package owner is a roster name, "Operator" or "AI dev". What ``--check`` does and
does not check: ``docs/TEAM.md``.

    python scripts/trello_sync.py --check       validate the backlog and dashboard (no network)
    python scripts/trello_sync.py --dashboard   regenerate SPRINT_DASHBOARD.md
    python scripts/trello_sync.py --dry-run     show what a sync would change (writes nothing)
    python scripts/trello_sync.py --apply       sync the board
    python scripts/trello_sync.py --report      read-only: Inbox ideas, comments, moved cards (--whole: uncut)
    python scripts/trello_sync.py --verify      read-only: the connection works and the board matches the plan

Credentials: TRELLO_KEY and TRELLO_TOKEN from the environment, or from the
macOS Keychain items ``velocity-trello-key`` / ``velocity-trello-token``. They
are sent only in the Authorization header and never printed. Without them,
--dry-run and --report read the board's public JSON (while the board is public).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from planning_rules import (  # noqa: E402  (shared with the operator dashboard)
    AFTER_SPRINT, OPERATOR_GATES, VERDICT_FIELDS, breakthrough_text, done_sprints, gate_passed, has_words, member_ids,
    newest_first, one_line, open_question, operator_go_problem, pm_report, pm_report_lines, real_day, sprint_status,
    unknown_owner_parts)

ROOT = Path(__file__).resolve().parent.parent
BACKLOG_PATH = ROOT / "planning" / "backlog.json"
DASHBOARD_PATH = ROOT / "SPRINT_DASHBOARD.md"
BOARD_ID = "tDdOy0Ng"
BOARD_URL = "https://trello.com/b/tDdOy0Ng/velocity-bot"
API = "https://api.trello.com/1"
SCHEMA = "velocity.backlog.v1"

STATUSES = ("NOT STARTED", "IN PROGRESS", "REVIEW", "BLOCKED", "DONE", "DEFERRED")

NOTES = "Notes from Claude"
INBOX = "Inbox (your ideas)"
DECISIONS = "Your decisions"
GATES = "Gates"
BACKLOG = "Backlog"
THIS_SPRINT = "This sprint"
IN_PROGRESS = "In progress"
REVIEW = "Review"
BLOCKED = "Blocked"
DONE = "Done"
LIST_ORDER = (NOTES, INBOX, DECISIONS, GATES, BACKLOG, THIS_SPRINT, IN_PROGRESS, REVIEW, BLOCKED, DONE)

STAGE_COLORS = {"1": "green", "2": "yellow", "3": "orange", "4": "red", "5": "purple", "6": "blue"}
LABEL_GATE = ("Gate", "black")
LABEL_DECISION = ("Your decision", "pink")
LABEL_EPIC = ("Sprint epic", "sky")
LABEL_NEEDS_YOU = ("Needs you", "lime")

CHECKLIST_TASKS = "Tasks"
CHECKLIST_ACCEPTANCE = "Acceptance criteria"
CHECKLIST_PACKAGES = "Packages (split into cards when the sprint starts)"
MANAGED_CHECKLISTS = frozenset({CHECKLIST_TASKS, CHECKLIST_ACCEPTANCE, CHECKLIST_PACKAGES})

NOTES_KEY = "SESSION-NOTES"
CLAUDE_PREFIX = "🤖 Claude"
TEAM_KEY = "DREAM-TEAM"
TEAM_LOG_SHOWN = 30
# The Dream Team's departments, in the order the team card shows them (S00-P12; the operator's 'Pouria Notes' card).
DEPARTMENTS = ("Leadership", "Agent Resources", "Program office", "Engineering", "Research", "Trading desk", "Quality")
CLAIMS_DIR = ROOT / "planning" / "claims"
MEMBER_ID = re.compile(r"^[a-z]+$")
NOTES_SHOWN = 10
CONVERSATION_BUDGET = 5000  # characters of a package card's conversation (newest notes first)
BREAKTHROUGHS_KEY = "BREAKTHROUGHS"
BREAKTHROUGH_FIELDS = ("date", "by", "meaning", "finding", "label", "source")
EVIDENCE_LABELS = ("PROVEN", "INFERRED", "PROPOSED", "UNVERIFIED")  # AGENTS.md: evidence labels on conclusions
MAX_FINDING = 320  # characters: one or two short sentences
MAX_MEANING = 160  # characters: one plain sentence, read first (operator, 2026-10-14; S00-P17)
MAX_SOURCE = 200  # characters; with MAX_FINDING and MAX_MEANING, 20 shown entries stay under Trello's MAX_TEXT (about 7% spare)
BREAKTHROUGHS_SHOWN = 20  # on the card; older ones stay in the backlog
BREAKTHROUGHS_ON_DASHBOARD = 5
# A source is a repo path, optionally with "#anchor" (a Markdown heading's anchor) or ":lines": line numbers from 1,
# ranges and lists, such as ":26", ":27-38" or ":21-23,32".
LINES = r"[1-9]\d*(?:-[1-9]\d*)?"
SOURCE = re.compile(rf"^(?P<path>[^#:]+?)(?:#(?P<anchor>\S+)|:(?P<lines>{LINES}(?:,{LINES})*))?$")
HEADING = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+(?P<text>.*?))?(?:[ \t]+#+)?[ \t]*$")  # an ATX heading
FENCE = re.compile(r"^ {0,3}(?P<marks>`{3,}|~{3,})(?P<info>.*)$")  # a code fence; it closes with no info string
ID_LINE = re.compile(r"^velocity-id:\s*([A-Za-z0-9-]+)\s*$", re.MULTILINE)
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z", re.ASCII)  # \Z: no trailing line break, as `$` would let by
# Wording that asks the operator for something; such a note must say whether it needs a reply.
ASKS = re.compile(r"\?|\b(?:reply|respond|tell me|let me know)\b|\bsay [\"“]?go\b|\byour (?:call|go|ok|okay)\b",
                  re.IGNORECASE)
FOOTER = (
    "---\n"
    "*Managed from `planning/backlog.json` in the Velocity repo. The title, description, "
    "list and checklists are reset on every sync; comments are kept. To change the plan, "
    "tell your AI session or edit the backlog.*"
)
MAX_TEXT = 16384


class TrelloError(RuntimeError):
    """A Trello request failed. Messages never contain credentials."""


# --------------------------------------------------------------------------- backlog


def load_backlog(path: Path = BACKLOG_PATH) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def item(entry: Any) -> tuple[str, bool]:
    """A checklist entry is a string (open) or {"t": text, "done": bool}."""
    if isinstance(entry, dict):
        return str(entry.get("t", "")), bool(entry.get("done", False))
    return str(entry), False


def all_ids(backlog: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    for sprint in backlog.get("sprints", []):
        ids.append(sprint.get("id", ""))
        for pkg in sprint.get("packages", []):
            if isinstance(pkg, dict):
                ids.append(pkg.get("id", ""))
    ids += [g.get("id", "") for g in backlog.get("gates", [])]
    ids += [d.get("id", "") for d in backlog.get("decisions", [])]
    return ids


def check_team(backlog: dict[str, Any], known: set[str], errors: list[str], today: dt.date) -> set[str]:
    """Validate the optional team roster and activity log (no line dated after ``today``); return the member ids."""
    team = backlog.get("team")
    if team is None:
        return set()
    if not isinstance(team, dict) or not team.get("name") or not isinstance(team.get("members"), list) \
            or not team["members"]:
        errors.append("team needs a name and a non-empty members list")
        return set()
    members: set[str] = set()
    for member in team["members"]:
        if not isinstance(member, dict) or not MEMBER_ID.match(str(member.get("id", ""))) \
                or not all(member.get(key) for key in ("name", "role", "emoji", "agent")):
            errors.append("team members need id (lower-case letters), name, role, emoji and agent")
            continue
        if member["id"] in members:
            errors.append(f"team: duplicate member {member['id']!r}")
        members.add(member["id"])
        if "idle_days" in member and not (type(member["idle_days"]) is int and member["idle_days"] >= 1):
            errors.append(f"team: {member['id']}'s idle_days must be a whole number of days, 1 or more")
    if team.get("last_daily") and not DATE.match(str(team["last_daily"])):
        errors.append("team.last_daily must be YYYY-MM-DD")
    if team.get("last_weekly") and not re.match(r"^\d{4}-W\d{2}$", str(team["last_weekly"])):
        errors.append("team.last_weekly must be an ISO week, YYYY-Www")
    for entry in team.get("log", []):
        if not isinstance(entry, dict) or entry.get("by") not in members or not entry.get("did") \
                or not DATE.match(str(entry.get("date", ""))):
            errors.append("team.log entries need date, by (a member id) and did")
        elif entry.get("item") and entry["item"] not in known:
            errors.append(f"team.log names unknown item {entry['item']!r}")
        elif entry["date"] > today.isoformat():
            errors.append(f"team.log: {entry['by']}'s line of {entry['date']} is dated in the future (today is "
                          f"{today.isoformat()}, UTC)")
    return members


def check_day(owner: str, key: str, value: str, errors: list[str]) -> dt.date | None:
    """A YYYY-MM-DD field as a date; on a wrong form or a day that does not exist, an error and None."""
    if not DATE.match(value):
        errors.append(f"{owner}: {key} must be YYYY-MM-DD, got {value!r}")
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        errors.append(f"{owner}: {key} is not a real date: {value!r}")
        return None


def tracked_files(root: Path) -> frozenset[str] | None:
    """The paths git tracks under ``root`` (staged files included), or None when git cannot tell (not a work tree,
    or no git): then --check fails closed."""
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return frozenset(out.stdout.decode("utf-8", "surrogateescape").split("\0")) - {""}


def heading_anchors(text: str) -> set[str]:
    """The anchors GitHub gives a Markdown file's "#" headings: the heading's text (a link counts as its text) in
    lower case, without punctuation, spaces as hyphens; a repeated heading gets "-1", "-2" … Fenced code is skipped.
    Underlined (setext) headings and HTML anchors are not read: cite their lines instead."""
    anchors: set[str] = set()
    fence = ""
    for line in text.splitlines():
        marks = FENCE.match(line)
        if fence:  # only a fence of the same character, at least as long and with no info string, closes it
            if marks and marks["marks"][0] == fence[0] and len(marks["marks"]) >= len(fence) \
                    and not marks["info"].strip():
                fence = ""
            continue
        if marks:
            fence = marks["marks"]
            continue
        heading = HEADING.match(line)
        if not heading:
            continue
        words = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading["text"] or "")
        slug = re.sub(r"[^\w\- ]", "", words.strip().lower()).replace(" ", "-")
        anchor, n = slug, 0
        while anchor in anchors:
            n += 1
            anchor = f"{slug}-{n}"
        anchors.add(anchor)
    return anchors


def check_source(where: str, source: str, root: Path, tracked: frozenset[str] | None, errors: list[str]) -> None:
    """A breakthrough's source: a file git tracks (exact letter case, as CI sees it), optionally with #anchor or
    :lines. Every line must exist in the file, and a range must not run backwards. An anchor must be one of the
    file's Markdown headings (S00-P15; Juno's S00-P14 review, item 4: "#no-such-heading-anywhere" passed)."""
    if len(source) > MAX_SOURCE:
        errors.append(f"{where}: source has {len(source)} characters (at most {MAX_SOURCE})")
        return
    match = SOURCE.match(source)
    if not match:
        errors.append(f"{where}: source {source!r} must be a repo path, optionally with #anchor or :line")
        return
    rel = Path(match["path"].strip())
    if rel.is_absolute() or ".." in rel.parts:
        errors.append(f"{where}: source {source!r} must be a path inside the repo (relative, no '..')")
        return
    target = root / rel
    if not target.is_file() or (tracked is not None and rel.as_posix() not in tracked):
        errors.append(f"{where}: source {rel.as_posix()!r} is not a file tracked in the repo (check the spelling "
                      "and letter case; a new file needs git add)")
        return
    if not (match["anchor"] or match["lines"]):
        return
    text = target.read_text(encoding="utf-8", errors="replace")
    if match["anchor"]:
        if target.suffix.lower() != ".md":
            errors.append(f"{where}: source anchor #{match['anchor']} needs a Markdown file; cite :lines instead")
        elif match["anchor"] not in heading_anchors(text):
            errors.append(f"{where}: source anchor #{match['anchor']} is not a heading in {rel.as_posix()} (GitHub's "
                          "anchor of a '#' heading: its text in lower case, punctuation dropped, spaces as hyphens)")
        return
    lines = text.count("\n") + (1 if text and not text.endswith("\n") else 0)  # as git and editors count
    for span in match["lines"].split(","):
        first, _, last = span.partition("-")
        end = int(last or first)
        if end < int(first):
            errors.append(f"{where}: source lines {span} run backwards")
        elif end > lines:
            errors.append(f"{where}: source line {end} is past the end of {rel.as_posix()} ({lines} lines)")


def check_gate_verdicts(backlog: dict[str, Any], members: set[str], errors: list[str], today: dt.date,
                        root: Path | None) -> None:
    """S00-P25 (Juno's S04-P11 review, round 2): a gate is DONE only with a recorded GO. ``verdict`` is
    ``{"result": "GO" or "NO-GO", "date", "by", "source"}``: ``by`` is a team member id, or "operator" for the
    operator's own words; ``source`` is a file git tracks. GO and DONE go together; NO-GO needs BLOCKED. Gates D and J
    are the operator's: their GO needs what ``operator_go_problem`` names (Juno's S00-P25 review, F1)."""
    gates = [g for g in backlog.get("gates", []) if isinstance(g, dict)]
    tracked = tracked_files(root) if root is not None and any("verdict" in g for g in gates) else None
    if root is not None and tracked is None and any("verdict" in g for g in gates):
        errors.append(f"gates: git could not list the tracked files under {root}, so no verdict source can be "
                      "checked (run --check inside the repo's git work tree)")  # fails closed, as breakthroughs do
    for gate in gates:
        gid, verdict, status = gate.get("id", "?"), gate.get("verdict"), gate.get("status")
        if verdict is None:
            if status == "DONE":
                errors.append(f"{gid}: DONE needs a recorded GO verdict ({', '.join(VERDICT_FIELDS)})")
            continue
        if not isinstance(verdict, dict):
            errors.append(f"{gid}: verdict must be an object with {', '.join(VERDICT_FIELDS)}")
            continue
        missing = [k for k in VERDICT_FIELDS if not (isinstance(verdict.get(k), str) and verdict[k].strip())]
        extra = sorted(set(verdict) - set(VERDICT_FIELDS))
        if missing:
            errors.append(f"{gid}: verdict missing {', '.join(missing)}")
        if extra:
            errors.append(f"{gid}: verdict has unknown field(s) {', '.join(extra)}; allowed: {', '.join(VERDICT_FIELDS)}")
        result = verdict.get("result")
        if result not in ("GO", "NO-GO"):
            errors.append(f"{gid}: verdict result must be GO or NO-GO, got {result!r}")
        if status == "DONE" and result != "GO":
            errors.append(f"{gid}: DONE needs a GO verdict, not {result!r}")
        if result == "GO" and status != "DONE":
            errors.append(f"{gid}: a GO verdict marks the gate DONE, not {status!r}")
        if result == "NO-GO" and status != "BLOCKED":
            errors.append(f"{gid}: a NO-GO verdict keeps the gate BLOCKED (with its blocked_reason), not {status!r}")
        if "date" not in missing:
            when = check_day(gid, "verdict date", verdict["date"], errors)
            if when is not None and when > today:
                errors.append(f"{gid}: verdict date {verdict['date']} is in the future (today is {today.isoformat()}, UTC)")
        if "by" not in missing and verdict["by"] != "operator" and verdict["by"] not in members:
            errors.append(f"{gid}: verdict by {verdict['by']!r} is neither a team member id nor 'operator'")
        if gid in OPERATOR_GATES and result == "GO":
            problem = operator_go_problem(gate, done_sprints(backlog.get("sprints", [])))
            if problem:
                errors.append(f"{gid}: its GO is the operator's own decision: it needs {problem}")
        if "source" not in missing and tracked is not None:
            check_source(f"{gid} verdict", verdict["source"].strip(), root, tracked, errors)


def check_breakthroughs(backlog: dict[str, Any], members: set[str], errors: list[str], today: dt.date,
                        root: Path | None) -> None:
    """S00-P14: special findings, each dated (a real day, not after today in UTC), signed by a team member, short and
    labelled PROVEN, INFERRED, PROPOSED or UNVERIFIED. With a ``root``, each source must also be a file there."""
    entries = backlog.get("breakthroughs", [])
    if not isinstance(entries, list):
        errors.append("breakthroughs must be a list")
        return
    tracked = tracked_files(root) if root is not None and entries else None
    if root is not None and entries and tracked is None:
        errors.append(f"breakthroughs: git could not list the tracked files under {root}, so no source can be "
                      "checked (run --check inside the repo's git work tree)")
        return
    seen: set[str] = set()
    for i, entry in enumerate(entries, 1):
        where = f"breakthrough {i}"
        if not isinstance(entry, dict):
            errors.append(f"{where}: must be an object with {', '.join(BREAKTHROUGH_FIELDS)}")
            continue
        missing = [k for k in BREAKTHROUGH_FIELDS if not (isinstance(entry.get(k), str) and entry[k].strip())]
        if missing:
            errors.append(f"{where}: missing {', '.join(missing)} (each a non-empty text)")
        extra = sorted(set(entry) - set(BREAKTHROUGH_FIELDS))
        if extra:
            errors.append(f"{where}: unknown field(s) {', '.join(extra)}; allowed: {', '.join(BREAKTHROUGH_FIELDS)}")
        if "date" not in missing:
            when = check_day(where, "date", entry["date"], errors)
            if when is not None and when > today:
                errors.append(f"{where}: date {entry['date']} is in the future (today is {today.isoformat()}, UTC)")
        if "by" not in missing and entry["by"] not in members:
            errors.append(f"{where}: by {entry['by']!r} is not a team member id")
        if "label" not in missing and entry["label"] not in EVIDENCE_LABELS:
            errors.append(f"{where}: label {entry['label']!r} is not one of {', '.join(EVIDENCE_LABELS)}")
        if "finding" not in missing:
            finding = one_line(entry["finding"])
            if len(finding) > MAX_FINDING:
                errors.append(f"{where}: finding has {len(finding)} characters; keep it to one or two short "
                              f"sentences (at most {MAX_FINDING})")
            if finding.casefold() in seen:
                errors.append(f"{where}: repeats an earlier finding")
            seen.add(finding.casefold())
        if "meaning" not in missing and len(one_line(entry["meaning"])) > MAX_MEANING:
            errors.append(f"{where}: meaning has {len(one_line(entry['meaning']))} characters; say it in one plain "
                          f"sentence (at most {MAX_MEANING})")
        if "source" not in missing and root is not None:
            check_source(where, entry["source"].strip(), root, tracked, errors)


def validate(backlog: dict[str, Any], *, root: Path | None = ROOT, today: dt.date | None = None) -> list[str]:
    """Return every problem found; an empty list means the backlog is valid.

    ``root``: the repo in which each breakthrough's source must be a tracked file. ``--check`` passes it; the board
    modes pass None, so a renamed or shortened document never stops a sync, a report or ``--verify``.
    ``today`` (default: today in UTC) is the latest date a breakthrough, a note, a session note, a ``team.log`` line
    or a ``review_since`` may carry (S00-P15; Juno's S00-P13 review, F8: a future date hid a review's wait)."""
    errors: list[str] = []
    today = today or dt.datetime.now(dt.timezone.utc).date()
    if backlog.get("schema") != SCHEMA:
        errors.append(f"schema must be {SCHEMA!r}")
    for key in ("updated", "kickoff"):
        if not DATE.match(str(backlog.get(key, ""))):
            errors.append(f"{key} must be YYYY-MM-DD")
    ids = all_ids(backlog)
    known = set(ids)
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        errors.append(f"duplicate id {dup!r}")
    if "" in known:
        errors.append("an entry has no id")
    members = check_team(backlog, known, errors, today)
    check_breakthroughs(backlog, members, errors, today, root)
    check_gate_verdicts(backlog, members, errors, today, root)
    roster = [m for m in backlog["team"]["members"] if isinstance(m, dict) and m.get("id") in members] \
        if members else []
    stages = backlog.get("stages", {})
    sprint_ids = {s.get("id") for s in backlog.get("sprints", [])}
    for current in backlog.get("current_sprints", []):
        if current not in sprint_ids:
            errors.append(f"current_sprints names unknown sprint {current!r}")

    def check_dates(owner: str, entry: dict[str, Any], *keys: str) -> None:
        for key in keys:
            check_day(owner, key, str(entry.get(key, "")), errors)

    def check_status(owner: str, entry: dict[str, Any]) -> None:
        status = entry.get("status")
        if status not in STATUSES:
            errors.append(f"{owner}: status {status!r} is not one of {', '.join(STATUSES)}")
        if status == "BLOCKED" and not entry.get("blocked_reason"):
            errors.append(f"{owner}: BLOCKED needs a blocked_reason")

    def check_checklist(owner: str, name: str, entries: Any) -> None:
        if not isinstance(entries, list) or not entries:
            errors.append(f"{owner}: {name} must be a non-empty list")
            return
        texts = [item(e)[0].strip() for e in entries]
        if any(not t for t in texts):
            errors.append(f"{owner}: {name} has an empty entry")
        for dup in sorted({t for t in texts if texts.count(t) > 1}):
            errors.append(f"{owner}: {name} repeats {dup!r}")
        for text in texts:
            if len(text) > MAX_TEXT:
                errors.append(f"{owner}: {name} entry is too long")

    def check_notes(owner: str, entry: dict[str, Any]) -> None:
        notes = entry.get("notes", [])
        if not isinstance(notes, list):
            errors.append(f"{owner}: notes must be a list")
            return
        for i, note in enumerate(notes):
            if not isinstance(note, dict) or not has_words(note) or note.get("from") not in ("Claude", "You"):
                errors.append(f"{owner}: each note needs from and text")  # text with something in it: not " " (R3-3)
            elif not real_day(note.get("date")):
                errors.append(f"{owner}: note date must be a real day, YYYY-MM-DD")
            elif note["date"] > today.isoformat():
                errors.append(f"{owner}: note of {note['date']} is dated in the future (today is {today.isoformat()}, "
                              "UTC)")
            elif "by" in note and (note.get("from") != "Claude" or note["by"] not in members):
                errors.append(f"{owner}: by must be a team member id, and only on Claude's notes")
            elif "needs_reply" in note:
                if note.get("from") != "Claude" or not isinstance(note["needs_reply"], bool):
                    errors.append(f"{owner}: needs_reply must be true or false, and only on Claude's notes")
            elif note.get("from") == "Claude" and ASKS.search(str(note["text"])) and not any(
                    isinstance(n, dict) and n.get("from") == "You" for n in notes[i + 1:]):
                errors.append(f"{owner}: Claude's note of {note['date']} asks the operator something; set "
                              "needs_reply to true (the card waits in 'Your decisions') or false (no answer needed)")

    def check_finished(owner: str, sprint: dict[str, Any]) -> None:
        """``finished``: the UTC day a DONE sprint really ended, not before it started. Gate J's GO is dated against
        S16's, so S16 needs it once it is DONE: there is no fallback to the planned ``end`` (Juno's S00-P25 review,
        round 2, R2-1c; S08-P11 review, F2 and F3)."""
        try:
            done = sprint_status(sprint)[0] == "DONE"
        except (KeyError, TypeError):  # a sprint the other checks report as malformed
            done = False
        if "finished" not in sprint:
            if done and owner in AFTER_SPRINT.values():
                gates = ", ".join(g for g, after in AFTER_SPRINT.items() if after == owner)
                errors.append(f"{owner}: DONE needs finished, the UTC day it ended (YYYY-MM-DD): {gates}'s GO is dated "
                              "against it (ADR-012 rule 5)")
            return
        finished = sprint["finished"]
        if not real_day(finished):
            errors.append(f"{owner}: finished must be a real day, YYYY-MM-DD, got {finished!r}")
        elif finished > today.isoformat():
            errors.append(f"{owner}: finished {finished} is in the future (today is {today.isoformat()}, UTC)")
        elif real_day(sprint.get("start")) and finished < sprint["start"]:
            errors.append(f"{owner}: finished {finished} is before start {sprint['start']}")
        if not done:
            errors.append(f"{owner}: finished belongs to a DONE sprint only; remove it until the sprint is DONE")

    def check_review_since(owner: str, pkg: dict[str, Any]) -> None:
        """The UTC date of the package's latest move to REVIEW, kept only while it is in REVIEW, so the review wait
        is exact (S00-P15; Juno's S00-P13 review, F1)."""
        since = pkg.get("review_since")
        if pkg.get("status") != "REVIEW":
            if since is not None:
                errors.append(f"{owner}: review_since belongs to a package in REVIEW only; remove it when the package "
                              "leaves REVIEW")
            return
        if since is None:
            errors.append(f"{owner}: a package in REVIEW needs review_since, the UTC date (YYYY-MM-DD) it moved to "
                          "REVIEW")
            return
        day = check_day(owner, "review_since", str(since), errors)
        if day is not None and day > today:
            errors.append(f"{owner}: review_since {since} is in the future (today is {today.isoformat()}, UTC)")

    def check_wait_until(owner: str, pkg: dict[str, Any]) -> None:
        """The UTC date a package is parked until (team_queue offers it from that day on; S00-P28): a real
        YYYY-MM-DD date, on unfinished work only."""
        until = pkg.get("wait_until")
        if until is None:
            return
        check_day(owner, "wait_until", str(until), errors)
        if pkg.get("status") in ("DONE", "DEFERRED"):
            errors.append(f"{owner}: wait_until belongs to unfinished work; remove it when the package is "
                          f"{pkg.get('status')}")

    def check_depends(owner: str, entry: dict[str, Any]) -> None:
        for dep in entry.get("depends", []):
            if dep not in known:
                errors.append(f"{owner}: depends on unknown id {dep!r}")

    for sprint in backlog.get("sprints", []):
        sid = sprint.get("id", "?")
        check_dates(sid, sprint, "start", "end")
        if str(sprint.get("start", "")) > str(sprint.get("end", "")):
            errors.append(f"{sid}: start is after end")
        check_finished(sid, sprint)
        if str(sprint.get("stage")) not in stages:
            errors.append(f"{sid}: unknown stage {sprint.get('stage')!r}")
        check_depends(sid, sprint)
        check_notes(sid, sprint)
        detail = sprint.get("detail")
        if detail == "package":
            for pkg in sprint.get("packages", []):
                if not isinstance(pkg, dict):
                    errors.append(f"{sid}: package entries must be objects")
                    continue
                pid = pkg.get("id", "?")
                for key in ("title", "goal", "owner", "estimate"):
                    if not pkg.get(key):
                        errors.append(f"{pid}: missing {key}")
                check_status(pid, pkg)
                check_review_since(pid, pkg)
                check_wait_until(pid, pkg)
                for part in unknown_owner_parts(str(pkg.get("owner", "")), roster) if roster else []:
                    errors.append(f"{pid}: owner part {part!r} is not a team member's name, Operator or AI dev; "
                                  "write each owner as 'Name' or 'Name (role)' and join them with ' + '")
                check_depends(pid, pkg)
                check_notes(pid, pkg)
                check_checklist(pid, "tasks", pkg.get("tasks"))
                check_checklist(pid, "acceptance", pkg.get("acceptance"))
        elif detail == "epic":
            check_status(sid, sprint)
            if not sprint.get("goal"):
                errors.append(f"{sid}: missing goal")
            entries = sprint.get("packages")
            if isinstance(entries, list) and any(not isinstance(p, str) for p in entries):
                errors.append(f"{sid}: epic packages must be plain strings")
            check_checklist(sid, "packages", entries)
        else:
            errors.append(f"{sid}: detail must be 'package' or 'epic'")
    for gate in backlog.get("gates", []):
        gid = gate.get("id", "?")
        check_dates(gid, gate, "due")
        check_status(gid, gate)
        check_notes(gid, gate)
        if str(gate.get("stage")) not in stages:
            errors.append(f"{gid}: unknown stage {gate.get('stage')!r}")
        for key in ("title", "criteria"):
            if not gate.get(key):
                errors.append(f"{gid}: missing {key}")
    for decision in backlog.get("decisions", []):
        did = decision.get("id", "?")
        check_dates(did, decision, "due")
        check_status(did, decision)
        check_notes(did, decision)
        for key in ("title", "detail"):
            if not decision.get(key):
                errors.append(f"{did}: missing {key}")
        if decision.get("status") == "DONE" and not decision.get("answer"):
            errors.append(f"{did}: a DONE decision needs the operator's answer")
    for note in backlog.get("session_notes", []):
        if not isinstance(note, dict) or not note.get("text") or not DATE.match(str(note.get("date", ""))):
            errors.append("session_notes entries need a YYYY-MM-DD date and text")
        elif note["date"] > today.isoformat():
            errors.append(f"session note of {note['date']} is dated in the future (today is {today.isoformat()}, UTC)")
        elif "by" in note and note["by"] not in members:
            errors.append(f"session note of {note['date']}: by must be a team member id")
    for reply in backlog.get("inbox_replies", []):
        if not isinstance(reply, dict) or not re.match(r"^[A-Za-z0-9]{8}$", str(reply.get("card", ""))) \
                or not reply.get("text") or not DATE.match(str(reply.get("date", ""))):
            errors.append("inbox_replies entries need card (8-character short link), date and text")
        elif "by" in reply and reply["by"] not in members:
            errors.append(f"inbox reply on {reply['card']}: by must be a team member id")
    seen = str(backlog.get("comments_read_through", ""))
    if seen and not re.match(r"^\d{4}-\d{2}-\d{2}(T[0-9:.]+Z)?$", seen):
        errors.append("comments_read_through must be YYYY-MM-DD or an ISO UTC time")
    return errors


# --------------------------------------------------------------------------- desired board


@dataclass
class Card:
    key: str
    name: str
    list_name: str
    desc: str
    labels: list[str]
    due: str
    due_complete: bool
    checklists: dict[str, list[tuple[str, bool]]] = field(default_factory=dict)
    comments: list[str] = field(default_factory=list)


@dataclass
class Desired:
    labels: list[tuple[str, str]]
    cards: list[Card]
    inbox_replies: dict[str, list[str]] = field(default_factory=dict)  # card short link -> comments
    waiting: list[tuple[str, str]] = field(default_factory=list)  # (card name, date asked), in board order
    prefixes: tuple[str, ...] = (CLAUDE_PREFIX,)  # how the team's own comments open


def waiting_block(note: dict[str, Any], home: str) -> str:
    after = "the 'Needs you' label comes off" if home == DECISIONS else f"the card goes back to '{home}'"
    return (f"**⏳ Waiting on you** (asked {note['date']}): see the team's latest comment and answer "
            f"with a comment on this card. Once your answer is recorded, {after}.\n\n")


def latest_notes(backlog: dict[str, Any]) -> list[dict[str, Any]]:
    """Session notes, newest first."""
    return newest_first(backlog.get("session_notes", []))


def breakthrough_bullet(entry: dict[str, Any], team: dict[str, dict[str, Any]]) -> str:
    member = team.get(entry["by"])
    return f"- **{entry['date']}** · {member['name'] if member else entry['by']} · {breakthrough_text(entry)}"


def breakthroughs_card(backlog: dict[str, Any], team: dict[str, dict[str, Any]]) -> Card | None:
    """S00-P14: the special findings on their own card in 'Notes from Claude', newest first. Each one is also posted
    as a comment from the member who made it, like the session notes. Comments are never edited or deleted, so a changed
    entry (its meaning, finding, label or source, or this layout) is posted again as a new comment; the old one stays
    (Juno's S00-P17 review, F5)."""
    found = newest_first(backlog.get("breakthroughs", []))
    if not found:
        return None
    shown = found[:BREAKTHROUGHS_SHOWN]
    older = len(found) - len(shown)
    body = ("Special findings and innovations, newest first. Each starts with its evidence label (PROVEN, INFERRED, "
            "PROPOSED or UNVERIFIED) and what it means in plain words; in brackets come the finding and the file in the "
            "repo that holds the evidence. The list is `breakthroughs` in `planning/backlog.json`.\n\n"
            + "\n".join(breakthrough_bullet(b, team) for b in shown)
            + (f"\n\n… and {older} older in `planning/backlog.json`." if older else ""))
    return Card(
        key=BREAKTHROUGHS_KEY, name=f"Breakthroughs ({found[0]['date']})", list_name=NOTES,
        desc=with_footer(body, BREAKTHROUGHS_KEY), labels=[], due="", due_complete=False,
        comments=[said(team, {"date": b["date"], "by": b["by"], "text": "Breakthrough: " + breakthrough_text(b)})
                  for b in reversed(shown)],
    )


def stage_label(backlog: dict[str, Any], stage: str) -> str:
    return f"Stage {backlog['stages'][str(stage)]}"


def due_iso(day: str) -> str:
    """Noon UTC shows the same calendar day in every North American time zone."""
    return f"{day}T12:00:00.000Z"


def package_list(status: str, current: bool) -> str:
    if status == "DONE":
        return DONE
    if status == "BLOCKED":
        return BLOCKED
    if status == "REVIEW":
        return REVIEW
    if status == "IN PROGRESS":
        return IN_PROGRESS
    return THIS_SPRINT if current and status == "NOT STARTED" else BACKLOG


def with_footer(body: str, key: str) -> str:
    return f"{body.strip()}\n\n{FOOTER}\n\nvelocity-id: {key}"


MENTION = re.compile(r"@[A-Za-z0-9_]+")


def as_stored(text: str) -> str:
    """Text as Trello stores it: it lower-cases @mentions, so compare in that form."""
    return MENTION.sub(lambda m: m.group(0).lower(), text).strip()


def comment_key(text: str) -> str:
    return one_line(as_stored(text)).casefold()


def team_members(backlog: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {m["id"]: m for m in backlog.get("team", {}).get("members", [])}


def speaker(team: dict[str, dict[str, Any]], by: str | None) -> str:
    """How a comment from the team opens: the member's emoji, name and role, or 🤖 Claude."""
    member = team.get(by or "")
    return f"{member['emoji']} {member['name']} · {member['role']}" if member else CLAUDE_PREFIX


def said(team: dict[str, dict[str, Any]], entry: dict[str, Any]) -> str:
    return f"{speaker(team, entry.get('by'))} ({entry['date']}): {entry['text']}"


def claude_comments(notes: list[dict[str, Any]], team: dict[str, dict[str, Any]]) -> list[str]:
    """The team's notes, posted as Trello comments so the operator sees them in the card's activity."""
    return [said(team, n) for n in notes if n.get("from") == "Claude"]


def conversation(entry: dict[str, Any], team: dict[str, dict[str, Any]]) -> str:
    notes = entry.get("notes", [])
    if not notes:
        return ""
    who = {n_id: m["name"] for n_id, m in team.items()}
    lines = [f"- {n['date']} · **{who.get(n.get('by', ''), n['from'])}:** {n['text']}" for n in notes]
    # Trello refuses a card text over MAX_TEXT: keep the newest notes that fit CONVERSATION_BUDGET (at least one);
    # the older ones stay in planning/backlog.json.
    kept, used = [], 0
    for line in reversed(lines):
        if kept and used + len(line) > CONVERSATION_BUDGET:
            break
        kept.append(line)
        used += len(line) + 1
    kept.reverse()
    hidden = len(lines) - len(kept)
    head = f"\n\n**Conversation**" + (f" ({hidden} older note{'s' if hidden != 1 else ''} in planning/backlog.json)" if hidden else "")
    return head + "\n\n" + "\n".join(kept)


def facts(rows: list[tuple[str, str]]) -> str:
    return "\n".join(f"- **{label}:** {value}" for label, value in rows if value)


def load_claims(folder: Path = CLAIMS_DIR) -> list[dict[str, Any]]:
    """Who is working on what right now (``planning/claims/<package>.json``, written by scripts/team_queue.py)."""
    claims = []
    for path in sorted(Path(folder).glob("*.json")):
        try:
            claim = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(claim, dict) and claim.get("package") and claim.get("at"):
            claims.append(claim)
    return claims


def log_text(entry: dict[str, Any]) -> str:
    """One team.log line as shown on the board and the dashboard: "<item>: <did>", always on one line."""
    return one_line((f"{entry['item']}: " if entry.get("item") else "") + entry["did"])


def team_card(backlog: dict[str, Any], team: dict[str, dict[str, Any]], claims: list[dict[str, Any]]) -> Card:
    info = backlog["team"]
    log = info.get("log", [])
    latest = {entry["by"]: entry for entry in log}  # log order is the order added: the last one wins

    departments: dict[str, list[str]] = {}
    for m in info["members"]:
        entry = latest.get(m["id"])
        departments.setdefault(m.get("department", "Team"), []).append(
            f"- {m['emoji']} **{m['name']}**, {m['role']}: "
            + (f"{entry['date']} · {log_text(entry)}" if entry else "no activity yet"))
    members = []
    for name in sorted(departments, key=lambda d: DEPARTMENTS.index(d) if d in DEPARTMENTS else len(DEPARTMENTS)):
        members += ["", f"*{name}*", *departments[name]]
    working = [f"- {c['package']}: {team[c['agent']]['name'] if c.get('agent') in team else 'the team'} "
               f"({c.get('by', '?')} run, since {str(c['at'])[:16].replace('T', ' ')} UTC)" for c in claims]
    report = "\n".join(pm_report_lines(pm_report(backlog)))
    body = ("**Project manager's report** (📅 Atlas, from the plan)\n\n" + report
            + f"\n\nThe {info['name']}: the AI agents that build Velocity. Each member's comments open with their "
            "emoji and name. Details: `docs/TEAM.md`.\n\n"
            "**Working now**\n\n" + ("\n".join(working) or "- nobody (between work cycles)")
            + "\n\n**Members and their latest activity**, by department\n" + "\n".join(members)
            + "\n\n**Daily loop** (first cycle of each day): stand-up, a blocker meeting led by Nova (every blocked or "
            "waiting item gets an owner and a next step), Agent Resources' activation check (every idle member gets a "
            "job), each member updates its skills, the project manager checks the board and assigns the day's "
            f"packages. Last daily loop: {info.get('last_daily') or 'not yet'}."
            + "\n\n**Weekly review** (first cycle of each week): sprint review and retro chaired by the CEO, a "
            "training session run by Agent Resources, minutes by the Secretary (`docs/team/`). Last weekly review: "
            f"{info.get('last_weekly') or 'not yet'}.")
    return Card(
        key=TEAM_KEY, name=f"{info['name']}: who is doing what", list_name=NOTES,
        desc=with_footer(body, TEAM_KEY), labels=[], due="", due_complete=False,
        comments=[f"{speaker(team, e['by'])} ({e['date']}): {log_text(e)}" for e in log[-TEAM_LOG_SHOWN:]],
    )


def desired_board(backlog: dict[str, Any], claims: list[dict[str, Any]] | None = None) -> Desired:
    stage_names = [(stage_label(backlog, s), STAGE_COLORS.get(s, "green")) for s in sorted(backlog["stages"])]
    labels = stage_names + [LABEL_GATE, LABEL_DECISION, LABEL_EPIC, LABEL_NEEDS_YOU]
    current = set(backlog.get("current_sprints", []))
    cards: list[Card] = []
    team = team_members(backlog)

    def signed(n: dict[str, Any]) -> str:
        member = team.get(n.get("by", ""))
        return f"**{n['date']}**" + (f" · {member['name']}" if member else "")

    notes = latest_notes(backlog)
    if notes:
        shown = "\n\n".join(f"{signed(n)}\n\n{n['text']}" for n in notes[:NOTES_SHOWN])
        body = ("What each work session did, newest first. The full history is in "
                "`planning/backlog.json`; `SESSION_HANDOFF.md` has the current state.\n\n" + shown)
        cards.append(Card(
            key=NOTES_KEY, name=f"Latest session notes ({notes[0]['date']})", list_name=NOTES,
            desc=with_footer(body, NOTES_KEY), labels=[], due="", due_complete=False,
            comments=[said(team, n) for n in reversed(notes[:NOTES_SHOWN])],
        ))
    special = breakthroughs_card(backlog, team)
    if special:
        cards.append(special)  # next to the session notes (the operator's Inbox idea, 2026-10-14)
    if team:
        cards.append(team_card(backlog, team, claims or []))

    waiting: dict[str, tuple[str, str]] = {}  # card key -> (card name, date asked)

    def place(key: str, name: str, entry: dict[str, Any], home: str,
              card_labels: list[str]) -> tuple[str, list[str], str]:
        """A card's list, labels and opening text: its home list, or 'Your decisions' with the
        'Needs you' label while one of Claude's questions waits for the operator's answer."""
        asked = open_question(entry)
        if asked is None:
            return home, card_labels, ""
        waiting[key] = (name, asked["date"])
        extra = [] if LABEL_NEEDS_YOU[0] in card_labels else [LABEL_NEEDS_YOU[0]]
        return DECISIONS, card_labels + extra, waiting_block(asked, home)

    decisions = sorted(backlog.get("decisions", []), key=lambda d: (d["due"], int(re.sub(r"\D", "", d["id"]) or 0)))
    for d in decisions:
        name = f"{d['id']} · {d['title']}"
        list_name, card_labels, opening = place(d["id"], name, d, DONE if d["status"] == "DONE" else DECISIONS,
                                                [LABEL_DECISION[0]])
        body = opening + f"{d['detail']}\n\n" + facts([
            ("Decide by", d["due"]),
            ("Blocks", d.get("blocks", "")),
            ("Status", d["status"]),
            ("Your answer", d.get("answer", "")),
        ])
        body += conversation(d, team)
        if d["status"] != "DONE":
            body += "\n\n**How to answer:** write a comment on this card, or tell your AI session. The next session records your answer in the repo and moves this card to Done."
        cards.append(Card(
            key=d["id"], name=name, list_name=list_name,
            desc=with_footer(body, d["id"]), labels=card_labels,
            due=due_iso(d["due"]), due_complete=d["status"] == "DONE",
            comments=claude_comments(d.get("notes", []), team),
        ))

    done = done_sprints(backlog["sprints"])
    for g in backlog.get("gates", []):
        passed = gate_passed(g, done)
        list_name, card_labels, opening = place(g["id"], g["title"], g, DONE if passed else GATES,
                                                [stage_label(backlog, g["stage"]), LABEL_GATE[0]])
        verdict = g.get("verdict") if isinstance(g.get("verdict"), dict) else {}
        body = opening + f"**Pass criteria:** {g['criteria']}\n\n" + facts([
            ("Due", g["due"]), ("Stage", backlog["stages"][str(g["stage"])]), ("Status", g["status"]),
            ("Blocked because", g.get("blocked_reason", "") if g["status"] == "BLOCKED" else ""),
            ("Verdict", (f"{verdict.get('result', '')} on {verdict.get('date', '')} by {verdict.get('by', '')} "
                         f"(source: `{verdict.get('source', '')}`)") if verdict else ""),
            ("Who decides", "the operator (a GO needs the operator's own recorded words)" if g["id"] in OPERATOR_GATES
             else "the team: Atlas records the verdict after Juno's review"),
        ]) + conversation(g, team)
        cards.append(Card(
            key=g["id"], name=g["title"], list_name=list_name,
            desc=with_footer(body, g["id"]), labels=card_labels,
            due=due_iso(g["due"]), due_complete=passed,
            comments=claude_comments(g.get("notes", []), team),
        ))

    for s in backlog["sprints"]:
        sprint_line = f"{s['id']} · {s['name']} ({s['start']} → {s['end']})"
        stage = stage_label(backlog, s["stage"])
        if s["detail"] == "epic":
            name = f"{s['id']} · {s['name']} (sprint)"
            list_name, card_labels, opening = place(s["id"], name, s, package_list(s["status"], s["id"] in current),
                                                    [stage, LABEL_EPIC[0]])
            body = opening + f"**Goal:** {s['goal']}\n\n" + facts([
                ("Sprint", sprint_line), ("Stage", backlog["stages"][str(s["stage"])]),
                ("Status", s["status"]), ("Depends on", ", ".join(s.get("depends", []))),
                ("Blocked because", s.get("blocked_reason", "")),
            ])
            body += "\n\nThis sprint is planned at epic level. Its packages become their own cards when the sprint is next up."
            body += conversation(s, team)
            done = s["status"] == "DONE"
            cards.append(Card(
                key=s["id"], name=name, list_name=list_name,
                desc=with_footer(body, s["id"]), labels=card_labels,
                due=due_iso(s["end"]), due_complete=done,
                checklists={CHECKLIST_PACKAGES: [(p, done) for p in s["packages"]]},
                comments=claude_comments(s.get("notes", []), team),
            ))
            continue
        for p in s["packages"]:
            name = f"{p['id']} · {p['title']}"
            list_name, card_labels, opening = place(
                p["id"], name, p, package_list(p["status"], s["id"] in current),
                [stage] + ([LABEL_NEEDS_YOU[0]] if "operator" in p["owner"].lower() else []))
            body = opening + f"**Goal:** {p['goal']}\n\n" + facts([
                ("Sprint", sprint_line), ("Stage", backlog["stages"][str(s["stage"])]),
                ("Owner", p["owner"]), ("Estimate", p["estimate"]), ("Status", p["status"]),
                ("Depends on", ", ".join(p.get("depends", []))),
                ("Blocked because", p.get("blocked_reason", "")),
            ]) + conversation(p, team)
            done = p["status"] == "DONE"
            cards.append(Card(
                key=p["id"], name=name, list_name=list_name,
                desc=with_footer(body, p["id"]), labels=card_labels,
                due=due_iso(s["end"]), due_complete=done,
                checklists={
                    CHECKLIST_TASKS: [item(t) for t in p["tasks"]],
                    CHECKLIST_ACCEPTANCE: [(text, done or ticked) for text, ticked in map(item, p["acceptance"])],
                },
                comments=claude_comments(p.get("notes", []), team),
            ))

    cards.sort(key=lambda card: card.key not in waiting)  # stable: waiting cards lead 'Your decisions'
    replies: dict[str, list[str]] = {}
    for reply in backlog.get("inbox_replies", []):
        if reply.get("from") == "You":
            continue  # a record of the operator's own words, already on the card; never re-posted as Claude's
        replies.setdefault(reply["card"], []).append(said(team, reply))
    return Desired(labels=labels, cards=cards, inbox_replies=replies,
                   waiting=[waiting[card.key] for card in cards if card.key in waiting],
                   prefixes=(CLAUDE_PREFIX,) + tuple(speaker(team, member) for member in team))


# --------------------------------------------------------------------------- Trello access


Opener = Callable[..., Any]


def ssl_context() -> ssl.SSLContext:
    """Verified TLS. python.org builds for macOS ship without CA certificates, so fall
    back to certifi or the system bundle instead of failing (never to unverified TLS)."""
    try:
        import certifi  # type: ignore[import-not-found]

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        pass
    paths = ssl.get_default_verify_paths()
    if not (paths.cafile or paths.capath) and Path("/etc/ssl/cert.pem").exists():
        return ssl.create_default_context(cafile="/etc/ssl/cert.pem")
    return ssl.create_default_context()


def urlopen(req: urllib.request.Request, timeout: float = 30) -> Any:
    return urllib.request.urlopen(req, timeout=timeout, context=ssl_context())


COMMENT_PAGE = 1000  # the most actions Trello returns for one request


def board_comments(client: Any, board_id: str) -> list[dict[str, Any]]:
    """Every comment on the board, newest first. Trello returns at most ``COMMENT_PAGE`` actions a request, so the
    older pages are read with ``before`` until a page comes back short (Trello's last page). Reading only the first
    page, past 1000 comments the oldest Claude replies fell out of view and were posted again (S00-P27, 2026-10-28:
    7 duplicates on decision cards D11 to D18). A full page that repeats a comment already read stops the sync
    instead of looping forever (Juno's S00-P27 review, F3)."""
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    while True:
        page = client.get(f"/boards/{board_id}/actions", filter="commentCard", limit=COMMENT_PAGE,
                          **({"before": found[-1]["id"]} if found else {}))
        if any(action.get("id") in seen for action in page):
            raise RuntimeError("Trello returned a page of comments already read; the comments cannot be listed")
        seen.update(action.get("id") for action in page)
        found.extend(page)
        if len(page) < COMMENT_PAGE:
            return found


class TrelloClient:
    """Minimal Trello REST client: JSON in and out, throttled, credentials in a header."""

    def __init__(self, key: str, token: str, *, base: str = API, min_interval: float = 0.11,
                 opener: Opener = urlopen, sleep: Callable[[float], None] = time.sleep,
                 attempts: int = 6) -> None:
        self._auth = f'OAuth oauth_consumer_key="{key}", oauth_token="{token}"'
        self._base = base
        self._min_interval = min_interval
        self._opener = opener
        self._sleep = sleep
        self._attempts = attempts
        self._last = 0.0
        self.calls = 0

    def __repr__(self) -> str:
        return "TrelloClient(<credentials hidden>)"

    def request(self, method: str, path: str, params: dict[str, Any] | None = None,
                body: dict[str, Any] | None = None) -> Any:
        url = self._base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Authorization": self._auth, "Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        last = self._attempts - 1
        for attempt in range(self._attempts):
            wait = self._min_interval - (time.monotonic() - self._last)
            if wait > 0:
                self._sleep(wait)
            self._last = time.monotonic()
            self.calls += 1
            req = urllib.request.Request(url, data=data, method=method, headers=headers)
            try:
                with self._opener(req, timeout=30) as resp:
                    raw = resp.read()
                return json.loads(raw) if raw else None
            except urllib.error.HTTPError as exc:
                # 429 means the request was not processed, so any method may retry.
                retry = exc.code == 429 or (method == "GET" and exc.code >= 500)
                if retry and attempt < last:
                    self._sleep(2.0 ** (attempt + 1))
                    continue
                detail = exc.read()[:300].decode("utf-8", "replace") if hasattr(exc, "read") else ""
                raise TrelloError(f"{method} {path} failed with HTTP {exc.code}: {detail}") from None
            except urllib.error.URLError as exc:
                if method == "GET" and attempt < last:
                    self._sleep(2.0 ** (attempt + 1))
                    continue
                raise TrelloError(f"{method} {path} failed: {exc.reason}") from None
        raise TrelloError(f"{method} {path} failed after retries")

    def get(self, path: str, **params: Any) -> Any:
        return self.request("GET", path, params or None)

    def post(self, path: str, body: dict[str, Any]) -> Any:
        return self.request("POST", path, None, body)

    def put(self, path: str, body: dict[str, Any]) -> Any:
        return self.request("PUT", path, None, body)

    def delete(self, path: str) -> Any:
        return self.request("DELETE", path)


def keychain(service: str) -> str:
    if sys.platform != "darwin":
        return ""
    try:
        out = subprocess.run(["security", "find-generic-password", "-s", service, "-w"],
                             capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def credentials() -> tuple[str, str] | None:
    key = os.environ.get("TRELLO_KEY", "").strip() or keychain("velocity-trello-key")
    token = os.environ.get("TRELLO_TOKEN", "").strip() or keychain("velocity-trello-token")
    return (key, token) if key and token else None


@dataclass
class Board:
    id: str
    lists: dict[str, dict[str, Any]]
    labels: list[dict[str, Any]]
    cards: list[dict[str, Any]]
    checklists: dict[str, list[dict[str, Any]]]
    comments: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def build(cls, board_id: str, lists: list[dict[str, Any]], labels: list[dict[str, Any]],
              cards: list[dict[str, Any]], checklists: list[dict[str, Any]],
              actions: list[dict[str, Any]] | None = None) -> "Board":
        by_name: dict[str, dict[str, Any]] = {}
        for lst in sorted((x for x in lists if not x.get("closed")), key=lambda x: x.get("pos", 0)):
            by_name.setdefault(lst["name"], lst)
        by_card: dict[str, list[dict[str, Any]]] = {}
        for checklist in checklists:
            by_card.setdefault(checklist["idCard"], []).append(checklist)
        comments = [a for a in (actions or []) if a.get("type") == "commentCard"]
        return cls(board_id, by_name, list(labels), list(cards), by_card, comments)

    @classmethod
    def from_api(cls, client: TrelloClient, board_id: str, *, with_comments: bool = True) -> "Board":
        info = client.get(f"/boards/{board_id}", fields="name,url")
        full_id = info["id"]
        actions = board_comments(client, full_id) if with_comments else None
        return cls.build(
            full_id,
            client.get(f"/boards/{full_id}/lists", filter="open", fields="name,pos,closed"),
            client.get(f"/boards/{full_id}/labels", fields="name,color", limit=1000),
            client.get(f"/boards/{full_id}/cards/all",
                       fields="name,desc,idList,idLabels,due,dueComplete,closed,pos,shortUrl,dateLastActivity"),
            client.get(f"/boards/{full_id}/checklists", fields="name,idCard,pos",
                       checkItems="all", checkItem_fields="name,state,pos"),
            actions,
        )

    @classmethod
    def from_export(cls, data: dict[str, Any]) -> "Board":
        return cls.build(data["id"], data.get("lists", []), data.get("labels", []),
                         data.get("cards", []), data.get("checklists", []), data.get("actions", []))

    def managed(self) -> dict[str, list[dict[str, Any]]]:
        found: dict[str, list[dict[str, Any]]] = {}
        for card in self.cards:
            match = ID_LINE.search(card.get("desc") or "")
            if match:
                found.setdefault(match.group(1), []).append(card)
        return found


def read_public(board_id: str, opener: Opener = urlopen) -> Board:
    try:
        with opener(urllib.request.Request(f"https://trello.com/b/{board_id}.json"), timeout=30) as resp:
            return Board.from_export(json.loads(resp.read()))
    except (urllib.error.URLError, ValueError, KeyError) as exc:
        raise TrelloError(f"cannot read the public board ({exc}); it may be private, so set the credentials") from None


# --------------------------------------------------------------------------- sync


class Writer:
    """Routes board writes to Trello, or only records them in a dry run.

    The change log goes through ``mask_keys``: some lines quote board text (an item the operator typed into a managed
    checklist, the board's name of a stale card), and ``--verify`` prints the log into every local session's start
    context, ``--apply`` into the Actions log (S00-P20; Juno's S00-P19 review, S1). Only the log is masked, never what
    is sent to the board."""

    def __init__(self, client: TrelloClient | None, dry_run: bool) -> None:
        self.client = client
        self.dry_run = dry_run
        self.log: list[str] = []
        self._fake = 0

    def write(self, note: str, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        self.log.append(mask_keys(note))
        if self.dry_run or self.client is None:
            self._fake += 1
            return {"id": f"dry-run-{self._fake}"}
        return self.client.request(method, path, None, body) or {}


def same_time(left: str | None, right: str | None) -> bool:
    if not left or not right:
        return left == right
    parse = lambda value: dt.datetime.fromisoformat(value.replace("Z", "+00:00"))  # noqa: E731
    return parse(left) == parse(right)


def ensure_lists(board: Board, w: Writer) -> dict[str, str]:
    ids = {name: lst["id"] for name, lst in board.lists.items()}
    for name in LIST_ORDER:
        if name not in ids:
            pos = "top" if name == LIST_ORDER[0] else "bottom"
            ids[name] = w.write(f"create list '{name}'", "POST", "/lists",
                                {"name": name, "idBoard": board.id, "pos": pos})["id"]
    return ids


def ensure_labels(board: Board, desired: Desired, w: Writer) -> dict[str, str]:
    ids: dict[str, str] = {}
    labels = [dict(lbl) for lbl in board.labels]
    for name, color in desired.labels:
        existing = next((lbl for lbl in labels if lbl.get("name") == name), None)
        if existing is not None:
            if existing.get("color") != color:
                w.write(f"recolor label '{name}' to {color}", "PUT", f"/labels/{existing['id']}", {"color": color})
            ids[name] = existing["id"]
            continue
        spare = next((lbl for lbl in labels if not lbl.get("name") and lbl.get("color") == color), None)
        if spare is not None:
            w.write(f"name the {color} label '{name}'", "PUT", f"/labels/{spare['id']}", {"name": name})
            spare["name"] = name
            ids[name] = spare["id"]
            continue
        ids[name] = w.write(f"create label '{name}' ({color})", "POST", "/labels",
                            {"name": name, "color": color, "idBoard": board.id})["id"]
    return ids


STEP = 65536.0


def placements(order: list[str], current: dict[str, float]) -> dict[str, float]:
    """New positions for the items of ``order`` that are missing or out of order.

    ``current`` maps the items already in place to their positions. The longest run
    already in the right relative order stays put; every other item gets the midpoint
    between its neighbours, so a sync writes the fewest positions and never reuses a
    position another item holds (Trello nudges colliding positions, which made an
    absolute numbering scheme drift on every run).
    """
    rank = {key: i for i, key in enumerate(order)}
    present = [key for key in sorted(current, key=lambda k: current[k]) if key in rank]
    best: list[int] = [1] * len(present)
    back: list[int] = [-1] * len(present)
    for i in range(len(present)):
        for j in range(i):
            if rank[present[j]] < rank[present[i]] and best[j] + 1 > best[i]:
                best[i], back[i] = best[j] + 1, j
    keep: set[str] = set()
    i = max(range(len(present)), key=lambda k: best[k], default=-1)
    while i >= 0:
        keep.add(present[i])
        i = back[i]
    placed = {key: current[key] for key in keep}
    moves: dict[str, float] = {}
    for i, key in enumerate(order):
        if key in placed:
            continue
        before = next((placed[order[j]] for j in range(i - 1, -1, -1) if order[j] in placed), None)
        after = next((placed[order[j]] for j in range(i + 1, len(order)) if order[j] in placed), None)
        if before is None and after is None:
            pos = STEP
        elif before is None:
            pos = after / 2
        elif after is None:
            pos = before + STEP
        else:
            pos = (before + after) / 2
        placed[key] = moves[key] = pos
    return moves


def sync_checklists(card: Card, card_id: str, existing: list[dict[str, Any]], w: Writer) -> None:
    by_name: dict[str, dict[str, Any]] = {}
    for checklist in existing:
        by_name.setdefault(checklist["name"], checklist)
    for name, entries in card.checklists.items():
        # Items too, both sides in the form Trello stores: "@BotFather" in S18's item came back "@botfather", so the
        # item was removed and added on every sync (S00-P27).
        entries = [(as_stored(text), checked) for text, checked in entries]
        current = by_name.get(name)
        if current is None:
            checklist_id = w.write(f"{card.key}: add checklist '{name}'", "POST", "/checklists",
                                   {"idCard": card_id, "name": name, "pos": "bottom"})["id"]
            for j, (text, checked) in enumerate(entries):
                w.write(f"{card.key}: add item '{text}'", "POST", f"/checklists/{checklist_id}/checkItems",
                        {"name": text, "checked": checked, "pos": (j + 1) * STEP})
            continue
        items: dict[str, dict[str, Any]] = {}
        for entry in current.get("checkItems", []):
            if as_stored(entry["name"]) in items:
                w.write(f"{card.key}: remove repeated item '{entry['name']}'", "DELETE",
                        f"/checklists/{current['id']}/checkItems/{entry['id']}")
            else:
                items[as_stored(entry["name"])] = entry
        wanted = {text for text, _ in entries}
        for text, entry in items.items():
            if text not in wanted:
                w.write(f"{card.key}: remove item '{text}'", "DELETE",
                        f"/checklists/{current['id']}/checkItems/{entry['id']}")
        moves = placements([text for text, _ in entries],
                           {text: float(entry.get("pos") or 0) for text, entry in items.items() if text in wanted})
        for text, checked in entries:
            entry = items.get(text)
            if entry is None:
                w.write(f"{card.key}: add item '{text}'", "POST", f"/checklists/{current['id']}/checkItems",
                        {"name": text, "checked": checked, "pos": moves[text]})
                continue
            change: dict[str, Any] = {}
            state = "complete" if checked else "incomplete"
            if entry.get("state") != state:
                change["state"] = state
            if text in moves:
                change["pos"] = moves[text]
            if change:
                what = "tick" if change.get("state") == "complete" else "untick" if "state" in change else "reorder"
                w.write(f"{card.key}: {what} '{text}'", "PUT", f"/cards/{card_id}/checkItem/{entry['id']}", change)


def post_comments(card: Card, card_id: str, posted: set[str], w: Writer) -> None:
    """Post each of Claude's notes once. Comments are never edited or deleted."""
    for text in card.comments:
        if comment_key(text) not in posted:
            w.write(f"{card.key}: comment '{text[:60]}'", "POST", f"/cards/{card_id}/actions/comments", {"text": text})


def sync(board: Board, desired: Desired, w: Writer, client: TrelloClient | None = None) -> list[str]:
    """Make the board match the backlog. Returns the change log (empty when already in sync)."""
    list_ids = ensure_lists(board, w)
    label_ids = ensure_labels(board, desired, w)
    managed = board.managed()
    wanted = {card.key for card in desired.cards}
    chosen = {key: sorted(cards, key=lambda c: (bool(c.get("closed")), c.get("id", "")))
              for key, cards in managed.items()}
    moves: dict[str, float] = {}
    for list_name in LIST_ORDER:
        order = [card.key for card in desired.cards if card.list_name == list_name]
        here = {card.key: float(chosen[card.key][0].get("pos") or 0) for card in desired.cards
                if card.list_name == list_name and card.key in chosen
                and not chosen[card.key][0].get("closed")
                and chosen[card.key][0].get("idList") == list_ids[list_name]}
        moves.update(placements(order, here))

    for card in desired.cards:
        fields = {
            "name": card.name, "desc": card.desc, "idList": list_ids[card.list_name],
            "idLabels": ",".join(label_ids[name] for name in card.labels),
            "due": card.due or None, "dueComplete": card.due_complete,
        }
        if card.key in moves:
            fields["pos"] = moves[card.key]
        matches = chosen.get(card.key, [])
        if not matches:
            created = w.write(f"create card '{card.name}' in '{card.list_name}'", "POST", "/cards", fields)
            sync_checklists(card, created["id"], [], w)
            post_comments(card, created["id"], set(), w)
            continue
        current, extras = matches[0], matches[1:]
        for extra in extras:
            if not extra.get("closed"):
                w.write(f"{card.key}: archive a duplicate card", "PUT", f"/cards/{extra['id']}", {"closed": True})
        change: dict[str, Any] = {}
        for key in ("name", "desc", "idList"):
            if as_stored(current.get(key) or "") != as_stored(str(fields[key])):
                change[key] = fields[key]
        if set(current.get("idLabels") or []) != set(filter(None, fields["idLabels"].split(","))):
            change["idLabels"] = fields["idLabels"]
        if not same_time(current.get("due"), card.due or None):
            change["due"] = card.due or None
        if bool(current.get("dueComplete")) != card.due_complete:
            change["dueComplete"] = card.due_complete
        if "pos" in fields:
            change["pos"] = fields["pos"]
        if current.get("closed"):
            change["closed"] = False
        if change:
            moved = f" -> '{card.list_name}'" if "idList" in change else ""
            w.write(f"update '{card.name}'{moved} ({', '.join(sorted(change))})", "PUT",
                    f"/cards/{current['id']}", change)
        checklists = board.checklists.get(current["id"], [])
        if current.get("closed") and client is not None and not w.dry_run:
            checklists = client.get(f"/cards/{current['id']}/checklists")
        sync_checklists(card, current["id"], [c for c in checklists if c["name"] in MANAGED_CHECKLISTS], w)
        posted = {comment_key(str(a.get("data", {}).get("text", ""))) for a in board.comments
                  if a.get("data", {}).get("card", {}).get("id") in {c["id"] for c in matches}}
        post_comments(card, current["id"], posted, w)

    for short, texts in desired.inbox_replies.items():
        target = next((c for c in board.cards if str(c.get("shortUrl", "")).endswith(f"/c/{short}")), None)
        if target is None:
            continue  # the operator archived or deleted it; nothing to answer
        posted = {comment_key(str(a.get("data", {}).get("text", ""))) for a in board.comments
                  if a.get("data", {}).get("card", {}).get("id") == target["id"]}
        post_comments(Card(key=f"inbox {short}", name=target["name"], list_name=INBOX, desc="", labels=[],
                           due="", due_complete=False, comments=texts), target["id"], posted, w)

    for key, cards in sorted(managed.items()):
        if key in wanted:
            continue
        for stale in cards:
            if not stale.get("closed"):
                w.write(f"archive '{stale['name']}' (no longer in the backlog)", "PUT",
                        f"/cards/{stale['id']}", {"closed": True})
    return w.log


# --------------------------------------------------------------------------- report


KEY_MARK = "[key hidden]"  # the one mark the team's rules name (velocity-board-keeper.md, ROUTINE_PROMPT.md step 4)
KEY_LIKE = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{14,}(?![A-Za-z0-9])")
# An IBKR account id: a prefix, then 5 or more digits (S00-P20; Juno's S00-P19 review, S2). U (an individual or client
# account) and DU (paper) are the kinds Velocity's own checks know (scripts/ibkr_check.account_kind, velocity/config);
# F and DF (an advisor's master account, and its paper twin) are in velocity/reporting/redact.py too. I and DI (an
# introducing broker's) are the prefixes Juno's S11-P07 review named as missed there (INFERRED: no prefix was checked
# against IBKR's documentation here). As in redact.py, only a digit stops a match, so an id glued to letters or "_" is
# hidden too. Unlike it, lower case counts: the operator often types in lower case.
ACCOUNT_LIKE = re.compile(r"(?<![0-9])D?[UFI]\d{5,}(?![0-9])", re.IGNORECASE)


def mask_keys(text: str) -> str:
    """Hide anything shaped like an API key or token (14+ letters and digits, mixed), and IBKR account ids such as
    U1234567 or DU1234567 (``ACCOUNT_LIKE``), before board text is printed or committed (planning/BOARD_REPORT.md).
    The operator once pasted keys in a comment (2026-10-12). A "_" ends the run, as a "-" does, so the body of a token
    written as ``ghp_<36 letters and digits>`` is hidden too (S00-P19). Both become "[key hidden]".

    This is a heuristic for keys and account ids, not a check for every secret (S00-P20; Juno's S00-P19 review, S2):
    a username, a password, and a key without digits or cut into short pieces by "-", "_" or "/" pass it. So nobody
    copies one from the board (velocity-board-keeper.md)."""
    return ACCOUNT_LIKE.sub(KEY_MARK, KEY_LIKE.sub(KEY_MARK, text))


CUT_MARK = " … [cut]"
DESC_SHOWN = 300  # characters of an Inbox card's description that the report shows
COMMENT_SHOWN = 500  # characters of a comment that the report shows


def board_text(value: Any, limit: int | None = None) -> str:
    """Text typed on the board, as the report shows it: on one line, keys hidden, then cut to ``limit``. The keys go
    before the cut, so a key that runs across the cut leaves no part of itself behind (S00-P19).

    A cut text ends in " … [cut]", so a cut comment is never taken for the operator's whole words, and a cut never
    splits a "[key hidden]" mark (S00-P20; Juno's S00-P19 review, S3: a 600-character answer, "yes, but only if …",
    would have been recorded cut at 500)."""
    text = mask_keys(" ".join(str(value or "").split()))
    if limit is None or len(text) <= limit:
        return text
    end = next((m.end() for m in re.finditer(re.escape(KEY_MARK), text) if m.start() < limit < m.end()), limit)
    return text if end >= len(text) else text[:end].rstrip() + CUT_MARK


def report(board: Board, desired: Desired, since: str | None = None, *, whole: bool = False) -> str:
    """Read-only summary for an AI session: what the operator added or changed on the board.

    Every line passes through ``mask_keys``, so no key-shaped text and no IBKR account id from the board reaches the
    session or planning/BOARD_REPORT.md, which is committed: not in a comment, an Inbox card's name or description, or
    the name of a card, list or member (S00-P19; Juno's S00-P15 review, R2-3: only comments were masked; account ids
    since S00-P20).

    A comment longer than ``COMMENT_SHOWN`` characters, or an Inbox description longer than ``DESC_SHOWN``, is cut
    and ends in " … [cut]", and its section says how to read it whole. With ``whole`` nothing is cut, keys still
    hidden: a local session reads a cut text so (``--report --whole``), and the committed report is written so
    (``--report-file``, and board-report.yml), because a cloud cycle cannot read a card (S00-P20; Kai's code review)."""
    desc_shown, comment_shown = (None, None) if whole else (DESC_SHOWN, COMMENT_SHOWN)
    list_names = {lst["id"]: name for name, lst in board.lists.items()}
    lines = [f"# Trello board report ({BOARD_URL})", ""]
    lines.append(f"## Waiting on you ({len(desired.waiting)}; Claude asked, no answer recorded yet; "
                 f"these cards lead '{DECISIONS}')")
    lines += [f"- {name} (asked {asked})" for name, asked in desired.waiting] or ["- none"]
    lines.append("")
    inbox_id = board.lists.get(INBOX, {}).get("id")
    managed_ids = {c["id"] for cards in board.managed().values() for c in cards}
    inbox = [c for c in board.cards if not c.get("closed") and c.get("idList") == inbox_id]
    lines.append(f"## Inbox ideas ({len(inbox)})")
    descs = [board_text(card.get("desc"), desc_shown) for card in inbox]
    lines += cut_note(descs, "before you plan or answer it")
    for card, desc in zip(inbox, descs):
        short = str(card.get("shortUrl", "")).rsplit("/", 1)[-1]
        mark = " [answered]" if short in desired.inbox_replies else " [NEW]"
        lines.append(f"- {card['name']} ({card.get('shortUrl', '')}){mark}" + (f": {desc}" if desc else ""))
    if not inbox:
        lines.append("- none")
    loose = [c for c in board.cards if not c.get("closed") and c["id"] not in managed_ids
             and c.get("idList") != inbox_id and c.get("idList") in list_names]
    lines += ["", f"## Cards you added outside the Inbox ({len(loose)})"]
    lines += [f"- {c['name']} in '{list_names[c['idList']]}' ({c.get('shortUrl', '')})" for c in loose] or ["- none"]
    wanted = {card.key: card for card in desired.cards}
    moved = []
    for key, cards in board.managed().items():
        for card in cards:
            if card.get("closed") or key not in wanted:
                continue
            where = list_names.get(card.get("idList"), "?")
            if where != wanted[key].list_name:
                moved.append(f"- {card['name']}: on the board in '{where}', the backlog says '{wanted[key].list_name}'")
    lines += ["", f"## Cards where the board and the backlog differ ({len(moved)}; you moved them, or plan changes are not pushed yet. The next sync applies the backlog)"]
    lines += moved or ["- none"]
    comments = [a for a in board.comments if (not since or str(a.get("date", "")) > since)
                and not str(a.get("data", {}).get("text", "")).startswith(desired.prefixes)]
    lines += ["", f"## New comments ({len(comments)}{' after ' + since if since else ''})"]
    texts = [board_text(action.get("data", {}).get("text"), comment_shown) for action in comments]
    lines += cut_note(texts, "before you record it, and keep comments_read_through before it")
    for action, text in zip(comments, texts):
        data = action.get("data", {})
        who = (action.get("memberCreator") or {}).get("fullName", "someone")
        lines.append(f"- {action.get('date', '')} {who} on '{data.get('card', {}).get('name', '?')}': {text}")
    if not comments:
        lines.append("- none")
    return mask_keys("\n".join(lines) + "\n")


def cut_note(texts: list[str], then: str) -> list[str]:
    """The line under a report section that says how to read its cut texts, or none: the instruction goes with the
    text, whichever rules its reader follows (S00-P20; Kai's code review)."""
    cut = sum(text.endswith(CUT_MARK) for text in texts)
    return [f"Cut here ({cut}): a text that ends in \"{CUT_MARK.strip()}\" is longer. Read it whole on its card in a "
            f"local session (`scripts/trello_sync.py --report --whole`) {then}."] if cut else []


# --------------------------------------------------------------------------- dashboard


def render_dashboard(backlog: dict[str, Any]) -> str:
    current = [s for s in backlog["sprints"] if s["id"] in backlog.get("current_sprints", [])]
    out = [
        "# Velocity sprint dashboard",
        "",
        f"Generated from `planning/backlog.json` (updated {backlog['updated']}) by "
        "`python scripts/trello_sync.py --dashboard`. Do not edit by hand.",
        f"Board: {BOARD_URL}",
        "",
    ]
    notes = latest_notes(backlog)
    if notes:
        out += ["## Latest session notes", ""]
        out += [f"- **{n['date']}:** {n['text']}" for n in notes[:3]]
        out.append("")
    found = newest_first(backlog.get("breakthroughs", []))
    if found:
        members = team_members(backlog)
        shown = found[:BREAKTHROUGHS_ON_DASHBOARD]
        out += ["## Breakthroughs", "",
                f"Special findings, newest first, each with its evidence label and plain meaning first, then the finding and source ({len(shown)} of "
                f"{len(found)}; see the board's 'Breakthroughs' card and `planning/backlog.json`).", ""]
        out += [breakthrough_bullet(b, members) for b in shown]
        out.append("")
    waiting = desired_board(backlog).waiting
    if waiting:
        out += ["## Waiting on you", "",
                f"Claude asked on these cards and needs your answer. They lead the '{DECISIONS}' list on the board.", ""]
        out += [f"- {name} (asked {asked})" for name, asked in waiting]
        out.append("")
    team = backlog.get("team")
    if team:
        out += ["## Project manager's report", ""] + pm_report_lines(pm_report(backlog)) + [""]
        latest = {entry["by"]: entry for entry in team.get("log", [])}
        out += [f"## {team['name']}", "", "| Member | Role | Latest activity |", "|---|---|---|"]
        for m in team["members"]:
            entry = latest.get(m["id"])
            activity = f"{entry['date']} · {log_text(entry)}" if entry else "no activity yet"
            out.append(f"| {m['emoji']} {m['name']} | {m['role']} | {activity.replace('|', '/')} |")
        out.append("")
    for sprint in current:
        status, progress = sprint_status(sprint)
        out += [f"## Current sprint: {sprint['id']} {sprint['name']}",
                f"{sprint['start']} → {sprint['end']} · {status} · {progress}", ""]
        if sprint["detail"] == "package":
            out += ["| Package | Status | Owner |", "|---|---|---|"]
            out += [f"| {p['id']} {p['title']} | {p['status']} | {p['owner']} |" for p in sprint["packages"]]
            out.append("")
    open_decisions = sorted((d for d in backlog.get("decisions", []) if d["status"] != "DONE"),
                            key=lambda d: (d["due"], int(re.sub(r"\D", "", d["id"]) or 0)))
    out += ["## Open decisions (soonest first)", "", "| ID | Decision | Decide by | Blocks |", "|---|---|---|---|"]
    out += [f"| {d['id']} | {d['title']} | {d['due']} | {d.get('blocks', '')} |" for d in open_decisions]
    out += ["", "## Sprints", "", "| Sprint | Dates | Stage | Status | Progress |", "|---|---|---|---|---|"]
    for sprint in backlog["sprints"]:
        status, progress = sprint_status(sprint)
        out.append(f"| {sprint['id']} {sprint['name']} | {sprint['start']} → {sprint['end']} | "
                   f"{backlog['stages'][str(sprint['stage'])]} | {status} | {progress} |")
    out += ["", "## Gates", "", "| Gate | Due | Status |", "|---|---|---|"]
    out += [f"| {g['title']} | {g['due']} | {g['status']} |" for g in backlog.get("gates", [])]
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- command line


def verify_board(board_id: str, desired: Desired, creds: tuple[str, str] | None) -> int:
    """Read-only end-to-end check: the token works and the board already matches the plan.
    Exit codes: 0 in sync, 1 the board cannot be read, 2 no credentials, 3 changes still pending."""
    if not creds:
        print("Trello check FAILED: no credentials. Add the Keychain items velocity-trello-key and "
              "velocity-trello-token, or set TRELLO_KEY and TRELLO_TOKEN (see SESSION_HANDOFF.md).")
        return 2
    try:
        board = Board.from_api(TrelloClient(*creds, attempts=3), board_id)
    except TrelloError as exc:
        print(f"Trello check FAILED: cannot read the board ({exc}).")
        return 1
    pending = sync(board, desired, Writer(None, dry_run=True))
    if pending:
        print(f"Trello connection OK, but the board does not match the plan yet: {len(pending)} change(s) pending.")
        print("\n".join(f"  {line}" for line in pending[:8]))
        if len(pending) > 8:
            print(f"  … and {len(pending) - 8} more")
        return 3
    print(f"Trello connection OK: the board matches the plan ({len(desired.cards)} cards, every note posted, "
          f"{len(desired.waiting)} waiting on you).")
    return 0


def read_board(board_id: str, creds: tuple[str, str] | None, *, with_comments: bool = True) -> tuple[Board, TrelloClient | None]:
    if creds:
        client = TrelloClient(*creds)
        return Board.from_api(client, board_id, with_comments=with_comments), client
    return read_public(board_id), None


def stale_checkout(run: Callable[..., Any] = subprocess.run) -> str | None:
    """Why a local ``--apply`` must not run here, or None. The board mirrors the pushed plan: applying from a branch,
    an unpushed or stale ``main``, or an uncommitted backlog would move cards back (Juno's S00-P16 review). GitHub's
    scheduled job checks out the current ``main`` and is not checked."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return None

    def git(*args: str) -> str:
        out = run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=60)
        if out.returncode != 0:
            raise RuntimeError(out.stderr.strip()[:200] or f"git {args[0]} failed")
        return out.stdout.strip()

    try:
        if git("rev-parse", "--abbrev-ref", "HEAD") != "main":
            return "this checkout is not on main"
        if git("status", "--porcelain", "--", "planning/backlog.json"):
            return "planning/backlog.json has uncommitted changes"
        git("fetch", "-q", "origin", "main")
        if git("rev-parse", "HEAD") != git("rev-parse", "origin/main"):
            return "main is not the same as origin/main (pull --rebase and push first)"
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        return f"git could not confirm the checkout ({exc})"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="validate the backlog and the dashboard (no network)")
    mode.add_argument("--dashboard", action="store_true", help="regenerate SPRINT_DASHBOARD.md")
    mode.add_argument("--dry-run", action="store_true", help="show what a sync would change")
    mode.add_argument("--apply", action="store_true", help="sync the board (needs credentials)")
    mode.add_argument("--report", action="store_true", help="read-only report of operator activity on the board")
    mode.add_argument("--verify", action="store_true",
                      help="read-only: the Trello connection works and the board matches the plan (exit 3 if not)")
    parser.add_argument("--backlog", type=Path, default=BACKLOG_PATH)
    parser.add_argument("--dashboard-path", type=Path, default=DASHBOARD_PATH)
    parser.add_argument("--board", default=BOARD_ID)
    parser.add_argument("--since", help="--report: only comments after this time (default: comments_read_through)")
    parser.add_argument("--all", action="store_true", help="--report: show every comment")
    parser.add_argument("--whole", action="store_true",
                        help="--report: show long comments and Inbox descriptions whole, keys still hidden (a local "
                             "session reads a comment that ends in '… [cut]' this way; S00-P20)")
    parser.add_argument("--report-file", type=Path,
                        help="--report: also write it to this file, whole, as --whole (planning/BOARD_REPORT.md for "
                             "cloud runs, which cannot read a card; S00-P16, S00-P20)")
    args = parser.parse_args(argv)

    backlog = load_backlog(args.backlog)
    errors = validate(backlog, root=ROOT if args.check else None)
    if errors:
        print("planning/backlog.json is invalid:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    if args.dashboard:
        args.dashboard_path.write_text(render_dashboard(backlog), encoding="utf-8")
        print(f"wrote {args.dashboard_path}")
        return 0
    if args.check:
        expected = render_dashboard(backlog)
        actual = args.dashboard_path.read_text(encoding="utf-8") if args.dashboard_path.exists() else ""
        if actual != expected:
            print(f"{args.dashboard_path.name} is out of date: run python scripts/trello_sync.py --dashboard",
                  file=sys.stderr)
            return 1
        desired = desired_board(backlog)
        print(f"backlog OK: {len(desired.cards)} cards, {len(desired.labels)} labels")
        return 0

    desired = desired_board(backlog, load_claims())
    creds = credentials()
    if args.verify:
        return verify_board(args.board, desired, creds)
    try:
        if args.report:
            board, _ = read_board(args.board, creds, with_comments=True)
            since = None if args.all else (args.since or backlog.get("comments_read_through"))
            text = report(board, desired, since, whole=args.whole or args.report_file is not None)
            print(text, end="")
            if args.report_file:
                args.report_file.write_text("<!-- Written from the live board by scripts/trello_sync.py --report "
                                            "--report-file. Do not edit. -->\n" + text, encoding="utf-8")
            return 0
        if args.apply and not creds:
            print("No Trello credentials: set TRELLO_KEY and TRELLO_TOKEN, or add the Keychain items "
                  "velocity-trello-key and velocity-trello-token (see SESSION_HANDOFF.md).", file=sys.stderr)
            return 2
        if args.apply and (reason := stale_checkout()):  # after the credentials, so no test depends on git's state
            print(f"Refused: {reason}. The board mirrors the pushed plan on main.", file=sys.stderr)
            return 3
        try:
            board, client = read_board(args.board, creds)
        except TrelloError as exc:
            if not args.dry_run:
                raise
            print(f"note: {exc}; planning against an empty board", file=sys.stderr)
            board, client = Board.build("dry-run-board", [], [], [], []), None
        writer = Writer(client, dry_run=not args.apply)
        log = sync(board, desired, writer, client)
    except TrelloError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    verb = "applied" if args.apply else "would apply"
    print(f"{verb} {len(log)} change(s) to {BOARD_URL}")
    for line in log:
        print(f"  {line}")
    if client is not None:
        print(f"Trello API calls: {client.calls}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
