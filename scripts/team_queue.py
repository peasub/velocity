#!/usr/bin/env python3
"""The Dream Team's work queue: what is ready, who is working on what, and whether the daily loop is due.

Every work cycle (the hourly cloud routine, or a local session) uses it so two
cycles never build the same package:

    python scripts/team_queue.py status                     queue, claims and the daily loop
    python scripts/team_queue.py next --where cloud         the next package to take (exit 1: none ready); reviews
                                                            first, the oldest first (S00-P15)
    python scripts/team_queue.py claim S06-P01 --by cloud --agent kai --push
                                                            (--agent is required; a REVIEW package is claimed by
                                                            --agent juno, never by its builder, and an id that is
                                                            not a package in the plan is refused: S00-P13, S00-P15)
    python scripts/team_queue.py release S06-P01            remove the claim (commit it with the work)
    python scripts/team_queue.py busy --by cloud            exit 0 when a fresh cloud claim exists
    python scripts/team_queue.py daily                      exit 0 when today's daily loop is due
    python scripts/team_queue.py daily --done               record today's daily loop
    python scripts/team_queue.py blockers                   the daily blocker meeting's agenda (S00-P11)
    python scripts/team_queue.py idle                       Agent Resources' activation check: idle members (S00-P12)
    python scripts/team_queue.py weekly                     exit 0 when this week's review is due (S00-P12)
    python scripts/team_queue.py weekly --done              record this ISO week's review (refuses until
                                                            docs/team/WEEKLY_<YYYY-Www>.md exists and is not empty)

A claim is ``planning/claims/<package>.json``. It goes stale after
``CLAIM_HOURS``, so a cycle that died (usage limit, crash) never blocks the
queue for long. ``claim --push`` commits and pushes the claim alone, from a
clean tree, so a cycle that loses the race finds out before it starts work.

Ready means: in a sprint planned at package level; NOT STARTED or IN PROGRESS
(or REVIEW with no question waiting on the operator: a reviewer's job); every
``depends`` entry DONE; no question waiting on the operator; not claimed; not parked by a ``wait_until`` date
still to come (a review held for a dated check: without it the held package headed the queue and every cloud cycle
stopped there, 2026-11-08 03:40 to 11-09 06:40 UTC, with 12 other packages ready; S00-P28).
Reviews come first, the oldest first (by ``review_since``), then builds in plan
order: finishing work comes before starting more.
Packages with ``"where": "local"`` need the operator's machines (IBKR paper,
the iMac) and are only offered to local sessions.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import trello_sync as ts  # noqa: E402

CLAIM_HOURS = 50 / 60  # a claim goes stale 50 minutes after its last sign of life (the claim or a wip/<id> push), so
#                        the next hourly cycle can resume a cycle that hit the usage limit (2026-10-12 lesson)
READY = ("IN PROGRESS", "NOT STARTED", "REVIEW")
LOW_WATER = 3  # fewer ready cloud packages than this: the project manager plans the next sprint
IDLE_DAYS = 2  # idle: no fresh claim and no team.log line today or on this many UTC days before; a roster entry's
#               "idle_days" sets its own window (Orion's rhythm is weekly: 7). S00-P12 review, should fix 1
BOARD_REPORT_PATH = ts.ROOT / "planning" / "BOARD_REPORT.md"
REVIEWER = "juno"  # REVIEW packages are offered to Juno only, never to their builder (S00-P12 review, must fix 1)
REVIEW_QUEUE_LIMIT = 3  # more packages waiting on review than this is a blocker (S00-P15; Juno's S00-P13 review, F3)
MINUTES_DIR = ts.ROOT / "docs" / "team"  # Iris's weekly minutes, WEEKLY_<YYYY-Www>.md (S00-P12 review, should fix 5)
DIFFER_HEADING = "## Cards where the board and the backlog differ"


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def parse_time(text: str) -> dt.datetime | None:
    try:
        value = dt.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def fresh(claim: dict[str, Any], at: dt.datetime) -> bool:
    started = parse_time(claim.get("at", ""))
    if started is None:
        return False
    wip = WIP_TIMES.get(claim.get("package", ""))
    latest = max(started, wip) if wip else started
    return at - latest < dt.timedelta(hours=CLAIM_HOURS)


WIP_TIMES: dict[str, dt.datetime] = {}  # package -> time of the last push to wip/<package> (the heartbeat)


def load_wip_times() -> None:
    """Fetch the wip/<package> branches and note each one's last commit time. Best effort: offline, no heartbeats."""
    WIP_TIMES.clear()
    if git("fetch", "-q", "origin", "+refs/heads/wip/*:refs/remotes/origin/wip/*", check=False).returncode != 0:
        return
    out = git("for-each-ref", "--format=%(refname:strip=4) %(committerdate:iso-strict)", "refs/remotes/origin/wip",
              check=False).stdout
    for line in out.splitlines():
        name, _, stamp = line.partition(" ")
        when = parse_time(stamp)
        if name and when:
            WIP_TIMES[name] = when


def statuses(backlog: dict[str, Any]) -> dict[str, str]:
    """Status of every id a package can depend on: packages, sprints, gates and decisions. A gate is DONE only when
    ``gate_passed``, the rule the board and --check use."""
    out: dict[str, str] = {}
    for sprint in backlog["sprints"]:
        status, _ = ts.sprint_status(sprint)
        out[sprint["id"]] = status if sprint["detail"] == "package" else sprint["status"]
        if sprint["detail"] == "package":
            out.update({p["id"]: p["status"] for p in sprint["packages"]})
    done = ts.done_sprints(backlog["sprints"])  # a gate DONE without its GO is not passed (Juno's S00-P25 review, F4)
    out.update({g["id"]: "DONE WITHOUT A GO" if g["status"] == "DONE" and not ts.gate_passed(g, done) else g["status"]
                for g in backlog.get("gates", [])})
    out.update({d["id"]: d["status"] for d in backlog.get("decisions", [])})
    return out


def ready(backlog: dict[str, Any], claims: list[dict[str, Any]], where: str,
          at: dt.datetime | None = None) -> list[dict[str, Any]]:
    """Packages a cycle in ``where`` ("cloud" or "local") may take, best first: reviews Juno can take, the oldest
    first; then builds in plan order; then reviews of packages Juno built, which need another reviewer, so they never
    hold the head of the queue (S00-P15; Juno's S00-P13 review, F3).

    Cloud gets packages not marked local; local gets only packages marked local (the usage budget is shared)."""
    at = at or now()
    state = statuses(backlog)
    taken = {c["package"] for c in claims if fresh(c, at)}
    found = []
    for sprint in backlog["sprints"]:
        if sprint["detail"] != "package" or any(state.get(d) != "DONE" for d in sprint.get("depends", [])):
            continue
        for p in sprint["packages"]:
            if p["status"] not in READY or p["id"] in taken or ts.open_question(p) is not None or waits_until(p, at):
                continue
            if any(state.get(d) != "DONE" for d in p.get("depends", [])):
                continue
            place = p.get("where", "cloud")
            if place != where:  # usage is shared: local cycles take local work only, the cloud does the rest
                continue
            found.append(p)
    def rank(p: dict[str, Any]) -> tuple[int, str]:
        if p["status"] != "REVIEW":
            return 1, ""
        return (2 if reviewer_built(backlog, p) else 0), review_since(p)

    return sorted(found, key=rank)  # stable: plan order within a rank and on the same day


def waits_until(p: dict[str, Any], at: dt.datetime) -> str:
    """The UTC date (YYYY-MM-DD) a package is parked until, while that date is still to come; else ""."""
    day = str(p.get("wait_until") or "")
    return day if day > at.astimezone(dt.timezone.utc).date().isoformat() else ""


def next_epic(backlog: dict[str, Any]) -> dict[str, Any] | None:
    """The next sprint still planned at epic level whose dependencies are done: the PM splits it into packages."""
    state = statuses(backlog)
    for sprint in backlog["sprints"]:
        if sprint["detail"] == "epic" and sprint["status"] not in ("DONE", "DEFERRED") \
                and all(state.get(d) == "DONE" for d in sprint.get("depends", [])):
            return sprint
    return None


def job(p: dict[str, Any]) -> str:
    return "review" if p["status"] == "REVIEW" else "build"


def reviewer_built(backlog: dict[str, Any], p: dict[str, Any]) -> bool:
    """Juno is one of the package's builders (its owner string names her), so another member reviews it."""
    return REVIEWER in ts.member_ids(p.get("owner", ""), backlog.get("team", {}).get("members", []))


def next_line(backlog: dict[str, Any], p: dict[str, Any]) -> str:
    """What ``next`` prints: the id and the job, and for a package Juno built, who claims its review."""
    line = f"{p['id']} {job(p)}"
    if p["status"] == "REVIEW" and reviewer_built(backlog, p):
        line += " (Juno built it: claim it with --agent <a member who did not build it>)"
    return line


def daily_due(backlog: dict[str, Any], at: dt.datetime | None = None) -> bool:
    return backlog.get("team", {}).get("last_daily", "") != (at or now()).date().isoformat()


def iso_week(at: dt.datetime | None = None) -> str:
    """The ISO week as "2026-W42": the weekly review and training session run once in each (S00-P12)."""
    year, week, _ = (at or now()).date().isocalendar()
    return f"{year}-W{week:02d}"


def weekly_due(backlog: dict[str, Any], at: dt.datetime | None = None) -> bool:
    return backlog.get("team", {}).get("last_weekly", "") != iso_week(at)


def weekly_minutes(week: str, folder: Path = MINUTES_DIR) -> Path:
    """Where Iris writes the week's minutes; ``weekly --done`` refuses until ``has_minutes`` is true for it."""
    return Path(folder) / f"WEEKLY_{week}.md"


def has_minutes(path: Path) -> bool:
    """The minutes file exists and holds more than whitespace (S00-P13, Juno's S00-P12 round 2, N4: an empty file from
    ``touch`` was enough). Characters that only look blank do not count either: a byte-order mark, a no-break or
    ideographic space, NUL bytes and other control or format characters (S00-P15; Juno's S00-P13 review, F7). Read
    as UTF-16 after a UTF-16 byte-order mark, else as UTF-8, with bad bytes replaced: never a crash."""
    if not path.is_file():
        return False
    data = path.read_bytes()
    text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", errors="replace")
    return any(not (ch.isspace() or unicodedata.category(ch) in ("Cc", "Cf")) for ch in text)


def last_active(backlog: dict[str, Any]) -> dict[str, str]:
    """Member id -> the date of their latest team.log line."""
    last: dict[str, str] = {}
    for entry in backlog.get("team", {}).get("log", []):
        who, day = entry.get("by", ""), str(entry.get("date", ""))
        if day > last.get(who, ""):
            last[who] = day
    return last


def idle_window(member: dict[str, Any], days: int = IDLE_DAYS) -> int:
    """How many UTC days before today still count as active for this member: the roster's ``idle_days``, else
    ``days``."""
    return int(member.get("idle_days", days))


def idle_members(backlog: dict[str, Any], claims: list[dict[str, Any]], at: dt.datetime | None = None,
                 days: int = IDLE_DAYS) -> list[dict[str, Any]]:
    """Members, in roster order, with no fresh claim and no team.log line today or on the ``days`` UTC days before
    (a roster entry's ``idle_days`` replaces ``days`` for that member). A member who has never worked is idle too."""
    at = at or now()
    last = last_active(backlog)
    holding = {c.get("agent") for c in claims if fresh(c, at)}
    return [m for m in backlog.get("team", {}).get("members", [])
            if m["id"] not in holding
            and last.get(m["id"], "") < (at.date() - dt.timedelta(days=idle_window(m, days))).isoformat()]


def review_since(p: dict[str, Any]) -> str:
    """The UTC date a REVIEW package moved to REVIEW, as the plan records it (``review_since``; ``--check`` requires it
    while the package is in REVIEW); "" when it is missing (S00-P15; Juno's S00-P13 review, F1). It replaces the
    S00-P13 hint, the builders' latest signed note or ``team.log`` line, which ran short when a builder wrote after
    the handover and long when someone else made it."""
    return str(p.get("review_since", ""))


def review_queue(backlog: dict[str, Any], at: dt.datetime | None = None) -> list[dict[str, Any]]:
    """Packages waiting on review, cloud and local, the oldest first. Claims are left out, so a review under way still
    waits; a REVIEW package with a question waiting on the operator, or with unfinished dependencies, does not."""
    found = [p for where in ("cloud", "local") for p in ready(backlog, [], where, at) if p["status"] == "REVIEW"]
    return sorted(found, key=review_since)


def waited(since: str, at: dt.datetime) -> str:
    """The wait as text, like "3 days, since 2026-10-09"; "" when ``since`` is not a date. A date after ``at`` counts
    as 0 days."""
    try:
        days = max(0, (at.date() - dt.date.fromisoformat(since)).days)
    except ValueError:
        return ""
    return f"{days} day{'' if days == 1 else 's'}, since {since}"


def idle_text(backlog: dict[str, Any], claims: list[dict[str, Any]], at: dt.datetime | None = None) -> str:
    """Agent Resources' activation check (S00-P12; operator, 2026-10-12: "make sure all the agents are acitviated"):
    every idle member, with the ready work for them, so each gets one job today.

    Ready packages to build are offered to their owners; ready REVIEW packages to Juno only, and never to their
    builder, Juno included (S00-P12 review, must fix 1). An idle member with nothing offered whose own package is
    ready for review (or under review now) is listed as waiting on review, not idle; a REVIEW package that waits on
    the operator or on unfinished dependencies does not count. Each review, offered or waited on, shows how many days
    it has waited since its recorded move to REVIEW (``review_since``), so a long review queue shows in the daily loop
    (S00-P13, N5; S00-P15, F1)."""
    at = at or now()
    members = backlog.get("team", {}).get("members", [])
    team = ts.team_members(backlog)
    last = last_active(backlog)
    taken = {c["package"] for c in claims if fresh(c, at)}
    offered: dict[str, list[str]] = {}
    reviewing: dict[str, list[str]] = {}
    for where in ("cloud", "local"):
        for p in ready(backlog, [], where, at):  # claims left out, so a review under way still counts as waiting
            owners = ts.member_ids(p.get("owner", ""), members)
            days = waited(review_since(p), at) if p["status"] == "REVIEW" else ""
            if p["status"] != "REVIEW":
                takers = owners
            else:
                takers = [] if REVIEWER in owners else [REVIEWER]  # never the builder's own review
                tags = ([] if takers else ["Juno built it: needs another reviewer"]) + ([days] if days else [])
                for member in owners:
                    reviewing.setdefault(member, []).append(p["id"] + (f" ({'; '.join(tags)})" if tags else ""))
            if p["id"] not in taken:
                offer = f"{p['id']} ({job(p)}, {where}" + (f"; {days}" if days else "") + ")"
                for member in takers:
                    offered.setdefault(member, []).append(offer)
    idle, waiting = [], []
    for m in idle_members(backlog, claims, at):
        (waiting if not offered.get(m["id"]) and reviewing.get(m["id"]) else idle).append(m)
    own = ", ".join(f"{m['name']} {m['idle_days']}" for m in members if "idle_days" in m)
    lines = ["# Activation check (Agent Resources leads)", "",
             f"Idle: no fresh claim and no team.log line today or on the {IDLE_DAYS} UTC days before"
             + (f" (own windows, in days: {own})" if own else "") + ". Each idle member gets one job today: a ready "
             "package they own, a review (Juno only, never of their own work), or a training task tied to coming "
             "work. Log each assignment as one team.log line by ari.", "", f"## Idle ({len(idle)})"]

    def who(m: dict[str, Any]) -> str:
        return ts.speaker(team, m["id"]) + (f" (last active {last[m['id']]})" if m["id"] in last else " (never active)")

    for m in idle:
        work = ", ".join(offered.get(m["id"], [])) or "none (give a package or a training task)"
        lines.append(f"- {who(m)}; ready work for them: {work}")
    if not idle:
        lines.append("- none: every member has a fresh claim or a team.log line within their window")
    lines += ["", f"## Waiting on review ({len(waiting)}; not idle: Juno reviews their work, never her own)"]
    lines += [f"- {who(m)}; waiting on review of {', '.join(reviewing[m['id']])}" for m in waiting] or ["- none"]
    return "\n".join(lines) + "\n"


def claim_refusal(backlog: dict[str, Any], package: str, agent: str) -> str:
    """Why ``claim`` refuses ``agent`` on ``package``; "" when it may claim it.

    - The id is not a package in the plan, letter case included (S00-P15; Juno's S00-P13 review, O1: a stray claim
      on "S99-P99" made ``busy --by cloud`` stop other cloud cycles).
    - The package is in REVIEW and ``agent`` built it: its owner string names them (S00-P13, N1).
    - The package is in REVIEW and ``agent`` is not Juno: a review is Juno's job. Only a package Juno built is
      reviewed by another member, one who did not build it (S00-P15, F4: a claim signed ``nova``, the old default,
      showed Nova busy and took the review off Juno's list).
    - The package's status is not one ``next`` offers (``READY``): DONE, BLOCKED or DEFERRED leave no work to take, and
      a stray claim made ``busy --by cloud`` exit 0 (Juno's S00-P15 review, should-fix 2). ``READY`` is an allow-list,
      so a status the plan does not know is refused too (S00-P19; her round 2, R2-5)."""
    found = next((p for sprint in backlog["sprints"] if sprint["detail"] == "package"
                  for p in sprint["packages"] if p["id"] == package), None)
    if found is None:
        return f"claim refused: {package} is not a package in the plan (check the id and its letter case)"
    if found["status"] not in READY:
        return f"claim refused: {package} is {found['status']}: there is no work on it to claim"
    if found["status"] != "REVIEW":
        return ""
    builders = ts.member_ids(found.get("owner", ""), backlog.get("team", {}).get("members", []))
    if agent in builders:
        fix = ("it needs another reviewer, a member who did not build it" if agent == REVIEWER
               else f"claim it with --agent {REVIEWER}")
        return (f"claim refused: {package} is in REVIEW and {agent} built it; nobody claims the review of their own "
                f"work: {fix}")
    if agent != REVIEWER and REVIEWER not in builders:
        return f"claim refused: {package} is in REVIEW and its review is {REVIEWER}'s job: claim it with --agent {REVIEWER}"
    return ""


def save_backlog(backlog: dict[str, Any], path: Path = ts.BACKLOG_PATH) -> None:
    Path(path).write_text(json.dumps(backlog, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=ts.ROOT, check=check, capture_output=True, text=True)


def claim_file(package: str, folder: Path) -> Path:
    return Path(folder) / f"{package}.json"


def write_claim(package: str, by: str, agent: str, folder: Path, at: dt.datetime | None = None) -> Path:
    path = claim_file(package, folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = (at or now()).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    path.write_text(json.dumps({"package": package, "by": by, "agent": agent, "at": stamp}, indent=2) + "\n",
                    encoding="utf-8")
    return path


def push_claim(package: str, by: str, agent: str, folder: Path, attempts: int = 3,
               backlog_path: Path = ts.BACKLOG_PATH) -> int:
    """Commit and push one claim from a clean, up-to-date tree. 0 claimed, 3 someone else has it, 1 error or refused
    (the pull may have moved the package to REVIEW or out of the plan: ``claim_refusal`` is checked again after it)."""
    if git("status", "--porcelain", "--untracked-files=no").stdout.strip():
        print("claim --push needs a clean tree: commit or stash first", file=sys.stderr)
        return 1
    for _ in range(attempts):
        pull = git("pull", "--rebase", "-q", check=False)
        if pull.returncode != 0:
            print(f"git pull failed: {pull.stderr.strip()}", file=sys.stderr)
            return 1
        if git("rev-list", "@{u}..HEAD").stdout.strip():
            print("claim --push needs every commit pushed first", file=sys.stderr)
            return 1
        refusal = claim_refusal(ts.load_backlog(backlog_path), package, agent)
        if refusal:
            print(refusal, file=sys.stderr)
            return 1
        existing = [c for c in ts.load_claims(folder) if c["package"] == package and fresh(c, now())]
        if existing:
            print(f"{package} is already claimed ({existing[0].get('by')}, since {existing[0].get('at')})")
            return 3
        path = write_claim(package, by, agent, folder)
        git("add", str(path))
        git("-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", f"team: {agent} ({by}) claims {package}")
        if git("push", "-q", check=False).returncode == 0:
            print(f"claimed {package} for {agent} ({by})")
            return 0
        git("reset", "-q", "--hard", "HEAD~1")  # only the claim commit: the tree was clean before it
    print("could not push the claim; try again", file=sys.stderr)
    return 1


def status_text(backlog: dict[str, Any], claims: list[dict[str, Any]], at: dt.datetime | None = None) -> str:
    at = at or now()
    team = ts.team_members(backlog)
    lines = ["# Dream Team queue", ""]
    lines.append("Daily loop: " + ("DUE (run it first)" if daily_due(backlog, at)
                                   else f"done today ({backlog['team']['last_daily']})"))
    lines.append("Weekly review: " + ("DUE (after the daily loop)" if weekly_due(backlog, at)
                                      else f"done this week ({backlog['team']['last_weekly']})"))
    lines += ["", "## Working now"]
    for c in claims:
        who = team.get(c.get("agent", ""), {}).get("name", c.get("agent", "?"))
        state = "" if fresh(c, at) else " STALE (free to take over)"
        lines.append(f"- {c['package']}: {who} ({c.get('by')}, since {c.get('at')}){state}")
    if not claims:
        lines.append("- nobody")
    for where in ("cloud", "local"):
        queue = ready(backlog, claims, where, at)
        lines += ["", f"## Ready for a {where} cycle ({len(queue)})"]
        lines += [f"- {p['id']} {p['title']} [{job(p)}; owner {p['owner']}]" for p in queue[:6]] or ["- none"]
    parked = [p for s in backlog["sprints"] if s["detail"] == "package" for p in s["packages"] if waits_until(p, at)]
    if parked:
        lines += ["", f"## Waiting until a date ({len(parked)})"]
        lines += [f"- {p['id']} {p['title']}: until {p['wait_until']}" for p in parked]
    if len(ready(backlog, claims, "cloud", at)) < LOW_WATER:
        epic = next_epic(backlog)
        if epic:
            lines += ["", f"PLAN NEEDED: fewer than {LOW_WATER} packages ready. Atlas (project manager) splits "
                          f"{epic['id']} {epic['name']} into packages with owners."]
    return "\n".join(lines) + "\n"


def board_differences(text: str) -> list[str]:
    """The bullets under BOARD_REPORT.md's "Cards where the board and the backlog differ" heading."""
    found, inside = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line.startswith(DIFFER_HEADING)
        elif inside and line.startswith("- ") and line != "- none":
            found.append(line[2:])
    return found


WIP_STATUSES = ("IN PROGRESS", "REVIEW")  # started and not finished: lean counts review as work in progress


def work_in_progress(backlog: dict[str, Any], live_claims: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Member id -> unfinished packages: those the plan says they own and started (IN PROGRESS or REVIEW,
    labelled), plus those they hold a fresh claim on. In roster order."""
    members = backlog.get("team", {}).get("members", [])
    wip: dict[str, list[str]] = {m["id"]: [] for m in members}
    for sprint in backlog["sprints"]:
        if sprint["detail"] != "package":
            continue
        for p in sprint["packages"]:
            if p["status"] in WIP_STATUSES:
                for member in ts.member_ids(p.get("owner", ""), members):
                    wip[member].append(p["id"] + (" (review)" if p["status"] == "REVIEW" else ""))
    for c in live_claims:
        held = wip.setdefault(c.get("agent", ""), [])
        if not any(entry.split(" ")[0] == c["package"] for entry in held):
            held.append(f"{c['package']} (claimed)")
    return {member: pkgs for member, pkgs in wip.items() if pkgs}


def blockers_text(backlog: dict[str, Any], claims: list[dict[str, Any]], board_report: str = "",
                  at: dt.datetime | None = None) -> str:
    """The daily blocker meeting's agenda (S00-P11): every stuck item with its owner, for Nova to run. A review queue
    longer than ``REVIEW_QUEUE_LIMIT`` is one of them, listed the oldest first (S00-P15)."""
    at = at or now()
    team = ts.team_members(backlog)
    report = ts.pm_report(backlog)

    def who(agent: str) -> str:
        return team.get(agent, {}).get("name", agent or "?")

    stale = [c for c in claims if not fresh(c, at)]
    wip = work_in_progress(backlog, [c for c in claims if fresh(c, at)])
    lines = ["# Blocker meeting (Nova leads)", "",
             "For each item: one owner and one next step. Anything blocked more than a day gets a quick 5 whys. "
             "WIP limit: one package per member at a time. Record the outcome as one team.log line by nova.", ""]
    lines.append(f"## Blocked ({len(report.blocked)})")
    lines += [f"- {i.id} {i.title} [owner {i.owner}]: {i.why}" for i in report.blocked] or ["- none"]
    lines += ["", f"## Waiting on the operator ({len(report.waiting)})"]
    lines += [f"- {i.id} {i.title} ({i.why}): keep it on 'Your decisions'; work around it meanwhile"
              for i in report.waiting] or ["- none"]
    lines += ["", f"## Stale claims ({len(stale)})"]
    lines += [f"- {c['package']}: {who(c.get('agent', ''))} ({c.get('by')}, since {c.get('at')}): resume or release"
              for c in stale] or ["- none"]
    over = {member: pkgs for member, pkgs in wip.items() if len(pkgs) > 1}
    lines += ["", f"## Over the WIP limit ({len(over)}; started, unfinished or claimed packages per member)"]
    lines += [f"- {who(member)} ({len(pkgs)}): {', '.join(pkgs)}" for member, pkgs in over.items()] or ["- none"]
    queue = review_queue(backlog, at)  # S00-P15; Juno's S00-P13 review, F3 (N5's second half)
    if len(queue) > REVIEW_QUEUE_LIMIT:
        lines += ["", f"## Review queue ({len(queue)}; over the limit of {REVIEW_QUEUE_LIMIT}, so a blocker: Juno "
                      "reviews the oldest first, and Ari gives each waiting builder other work)"]
        lines += [f"- {p['id']} {p['title']} [owner {p['owner']}; {p.get('where', 'cloud')}]: "
                  + (waited(review_since(p), at) or "no review_since recorded") for p in queue]
    else:
        lines += ["", f"## Review queue ({len(queue)}; within the limit of {REVIEW_QUEUE_LIMIT})", "- not a blocker"]
    moved = board_differences(board_report)
    lines += ["", f"## Board and backlog differ ({len(moved)}; Atlas's board check)"]
    lines += [f"- {m}" for m in moved] or ["- none"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    nxt = sub.add_parser("next")
    nxt.add_argument("--where", choices=("cloud", "local"), required=True)
    claim = sub.add_parser("claim")
    claim.add_argument("package")
    claim.add_argument("--by", choices=("cloud", "local"), required=True)
    claim.add_argument("--agent", required=True, help="the team member doing it (team roster id); a review: juno")
    claim.add_argument("--push", action="store_true", help="commit and push the claim on its own")
    release = sub.add_parser("release")
    release.add_argument("package")
    busy = sub.add_parser("busy")
    busy.add_argument("--by", choices=("cloud", "local"), required=True)
    daily = sub.add_parser("daily")
    daily.add_argument("--done", action="store_true")
    sub.add_parser("blockers")
    sub.add_parser("idle")
    weekly = sub.add_parser("weekly")
    weekly.add_argument("--done", action="store_true")
    parser.add_argument("--backlog", type=Path, default=ts.BACKLOG_PATH)
    parser.add_argument("--claims", type=Path, default=ts.CLAIMS_DIR)
    parser.add_argument("--board-report", type=Path, default=BOARD_REPORT_PATH)
    parser.add_argument("--minutes-dir", type=Path, default=MINUTES_DIR, help="where the weekly minutes are")
    args = parser.parse_args(argv)

    backlog = ts.load_backlog(args.backlog)
    claims = ts.load_claims(args.claims)
    if args.command in ("status", "next", "busy", "claim", "blockers", "idle"):
        load_wip_times()
    if args.command == "idle":
        print(idle_text(backlog, claims), end="")
        return 0
    if args.command == "weekly":
        if args.done:
            week = iso_week()
            minutes = weekly_minutes(week, args.minutes_dir)
            if not has_minutes(minutes):
                print(f"weekly --done refused: this week's minutes are missing or empty ({minutes}). Iris writes "
                      "them first (docs/TEAM.md, weekly review step 4).", file=sys.stderr)
                return 1
            backlog.setdefault("team", {})["last_weekly"] = week
            save_backlog(backlog, args.backlog)
            print(f"weekly review recorded for {backlog['team']['last_weekly']}")
            return 0
        due = weekly_due(backlog)
        print("due" if due else "done this week")
        return 0 if due else 1
    if args.command == "status":
        print(status_text(backlog, claims), end="")
        return 0
    if args.command == "blockers":
        board = args.board_report.read_text(encoding="utf-8") if args.board_report.exists() else ""
        print(blockers_text(backlog, claims, board), end="")
        return 0
    if args.command == "next":
        queue = ready(backlog, claims, args.where)
        if not queue:
            print("nothing ready")
            return 1
        print(next_line(backlog, queue[0]))
        return 0
    if args.command == "claim":
        if args.agent not in ts.team_members(backlog):
            print(f"unknown team member {args.agent!r}", file=sys.stderr)
            return 1
        refusal = claim_refusal(backlog, args.package, args.agent)
        if refusal:
            print(refusal, file=sys.stderr)
            return 1
        if args.push:
            return push_claim(args.package, args.by, args.agent, args.claims, backlog_path=args.backlog)
        print(f"wrote {write_claim(args.package, args.by, args.agent, args.claims)}")
        return 0
    if args.command == "release":
        path = claim_file(args.package, args.claims)
        if path.exists():
            path.unlink()
            print(f"released {args.package}")
        return 0
    if args.command == "busy":
        live = [c for c in claims if c.get("by") == args.by and fresh(c, now())]
        for c in live:
            print(f"{c['package']} claimed by {c.get('agent')} since {c.get('at')}")
        return 0 if live else 1
    if args.command == "daily":
        if args.done:
            backlog.setdefault("team", {})["last_daily"] = now().date().isoformat()
            save_backlog(backlog, args.backlog)
            print(f"daily loop recorded for {backlog['team']['last_daily']}")
            return 0
        due = daily_due(backlog)
        print("due" if due else "done today")
        return 0 if due else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
