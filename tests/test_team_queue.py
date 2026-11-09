"""Tests for scripts/team_queue.py: the Dream Team's shared work queue."""

from __future__ import annotations

import copy
import datetime as dt
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
_spec = importlib.util.spec_from_file_location("team_queue", ROOT / "scripts" / "team_queue.py")
tq = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tq)
ts = tq.ts

AT = dt.datetime(2026, 10, 12, 6, 0, tzinfo=dt.timezone.utc)


@pytest.fixture()
def plan() -> dict[str, Any]:
    """A small plan: one sprint with four packages, a later sprint at epic level."""
    data = copy.deepcopy(ts.load_backlog())
    data["sprints"] = [
        {"id": "S50", "name": "Test sprint", "stage": "1", "start": "2026-10-12", "end": "2026-10-19",
         "detail": "package", "packages": [
             {"id": "S50-P01", "title": "Done one", "status": "DONE", "owner": "Kai", "estimate": "1",
              "goal": "g", "tasks": ["t"], "acceptance": ["a"]},
             {"id": "S50-P02", "title": "Local one", "status": "NOT STARTED", "owner": "Sage", "estimate": "1",
              "goal": "g", "tasks": ["t"], "acceptance": ["a"], "where": "local"},
             {"id": "S50-P03", "title": "Review one", "status": "REVIEW", "owner": "Juno", "estimate": "1",
              "goal": "g", "tasks": ["t"], "acceptance": ["a"], "depends": ["S50-P01"]},
             {"id": "S50-P04", "title": "Waits on you", "status": "IN PROGRESS", "owner": "Kai", "estimate": "1",
              "goal": "g", "tasks": ["t"], "acceptance": ["a"],
              "notes": [{"date": "2026-10-12", "from": "Claude", "needs_reply": True, "text": "OK?"}]},
             {"id": "S50-P05", "title": "Blocked by P02", "status": "NOT STARTED", "owner": "Kai", "estimate": "1",
              "goal": "g", "tasks": ["t"], "acceptance": ["a"], "depends": ["S50-P02"]},
         ]},
        {"id": "S51", "name": "Later", "stage": "1", "start": "2026-10-20", "end": "2026-10-27", "detail": "epic",
         "status": "NOT STARTED", "goal": "g", "packages": ["one", "two"]},
    ]
    data["current_sprints"] = ["S50"]
    for entry in data.get("decisions", []) + data.get("gates", []):  # no live question waits on the operator here
        entry["notes"] = [n for n in entry.get("notes", []) if n.get("needs_reply") is not True]
    return data


def ids(packages: list[dict[str, Any]]) -> list[str]:
    return [p["id"] for p in packages]


def test_cloud_skips_local_work_and_questions_waiting_on_the_operator(plan: dict[str, Any]) -> None:
    assert ids(tq.ready(plan, [], "cloud", AT)) == ["S50-P03"]
    assert tq.job(tq.ready(plan, [], "cloud", AT)[0]) == "review"


def test_local_cycles_take_only_local_work(plan: dict[str, Any]) -> None:
    assert ids(tq.ready(plan, [], "local", AT)) == ["S50-P02"]


def test_fresh_claims_hide_a_package_and_stale_ones_free_it(plan: dict[str, Any]) -> None:
    fresh = [{"package": "S50-P03", "by": "cloud", "agent": "juno", "at": "2026-10-12T05:30:00Z"}]
    stale = [{"package": "S50-P03", "by": "cloud", "agent": "juno", "at": "2026-10-12T05:05:00Z"}]  # 55 min old
    assert ids(tq.ready(plan, fresh, "cloud", AT)) == []
    assert ids(tq.ready(plan, stale, "cloud", AT)) == ["S50-P03"]


def test_a_short_queue_asks_the_project_manager_to_plan_the_next_sprint(plan: dict[str, Any]) -> None:
    assert tq.next_epic(plan)["id"] == "S51"
    plan["team"]["last_daily"] = "2026-10-11"
    text = tq.status_text(plan, [], AT)
    assert "PLAN NEEDED" in text and "S51 Later" in text
    assert "Daily loop: DUE" in text


def test_daily_loop_is_due_once_a_day(plan: dict[str, Any]) -> None:
    plan["team"]["last_daily"] = "2026-10-11"
    assert tq.daily_due(plan, AT)
    plan["team"]["last_daily"] = "2026-10-12"
    assert not tq.daily_due(plan, AT)


def test_claim_files_round_trip_and_release(tmp_path: Path, plan: dict[str, Any],
                                           capsys: pytest.CaptureFixture[str]) -> None:
    plan["sprints"][0]["packages"][2]["owner"] = "Remy (senior trader)"  # S50-P03: Juno may not claim her own review
    backlog = tmp_path / "backlog.json"
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    claims = tmp_path / "claims"
    common = ["--backlog", str(backlog), "--claims", str(claims)]
    assert tq.main([*common, "claim", "S50-P03", "--by", "cloud", "--agent", "juno"]) == 0
    saved = ts.load_claims(claims)
    assert [(c["package"], c["by"], c["agent"]) for c in saved] == [("S50-P03", "cloud", "juno")]
    assert tq.main([*common, "busy", "--by", "cloud"]) == 0
    assert tq.main([*common, "busy", "--by", "local"]) == 1
    assert tq.main([*common, "next", "--where", "cloud"]) == 1  # the only cloud package is taken
    assert tq.main([*common, "release", "S50-P03"]) == 0
    assert ts.load_claims(claims) == []
    assert tq.main([*common, "claim", "S50-P03", "--by", "cloud", "--agent", "nobody"]) == 1


def test_daily_done_records_today(tmp_path: Path, plan: dict[str, Any]) -> None:
    backlog = tmp_path / "backlog.json"
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    common = ["--backlog", str(backlog), "--claims", str(tmp_path / "claims")]
    assert tq.main([*common, "daily", "--done"]) == 0
    assert tq.main([*common, "daily"]) == 1
    assert json.loads(backlog.read_text(encoding="utf-8"))["team"]["last_daily"] == tq.now().date().isoformat()


def test_a_recent_wip_push_keeps_an_old_claim_alive(plan: dict[str, Any]) -> None:
    old = [{"package": "S50-P03", "by": "cloud", "agent": "juno", "at": "2026-10-12T04:00:00Z"}]
    assert ids(tq.ready(plan, old, "cloud", AT)) == ["S50-P03"]  # two hours old, no heartbeat: free
    tq.WIP_TIMES["S50-P03"] = AT - dt.timedelta(minutes=10)
    try:
        assert ids(tq.ready(plan, old, "cloud", AT)) == []  # wip/S50-P03 moved 10 minutes ago: still taken
    finally:
        tq.WIP_TIMES.clear()


BOARD_REPORT = """# Trello board report

## Waiting on you (0)
- none

## Cards where the board and the backlog differ (1; you moved them)
- S50-P01 · Done one: on the board in 'Backlog', the backlog says 'Done'

## New comments (0)
- none
"""


def test_blockers_agenda_lists_every_stuck_item_with_an_owner(plan: dict[str, Any]) -> None:
    """S00-P11: the daily blocker meeting's agenda, for Nova."""
    plan["sprints"][0]["packages"][4].update(status="BLOCKED", blocked_reason="P02 needs the iMac.")
    claims = [{"package": "S50-P02", "by": "local", "agent": "sage", "at": "2026-10-12T04:00:00Z"},  # stale
              {"package": "S50-P03", "by": "cloud", "agent": "kai", "at": "2026-10-12T05:50:00Z"},
              {"package": "S50-P04", "by": "cloud", "agent": "kai", "at": "2026-10-12T05:55:00Z"}]
    text = tq.blockers_text(plan, claims, BOARD_REPORT, AT)
    assert "## Blocked (1)\n- S50-P05 Blocked by P02 [owner Kai]: P02 needs the iMac\n" in text
    assert "## Waiting on the operator (1)\n- S50-P04 Waits on you (asked 2026-10-12)" in text
    assert "## Stale claims (1)\n- S50-P02: Sage (local, since 2026-10-12T04:00:00Z): resume or release\n" in text
    assert "## Over the WIP limit (1; started, unfinished or claimed packages per member)\n" \
           "- Kai (2): S50-P04, S50-P03 (claimed)\n" in text  # Juno's one review is within the limit
    assert "## Board and backlog differ (1; Atlas's board check)\n- S50-P01 · Done one: on the board in 'Backlog'" in text
    assert "5 whys" in text and "team.log" in text


def test_blockers_agenda_says_none_when_nothing_is_stuck(plan: dict[str, Any], tmp_path: Path,
                                                         capsys: pytest.CaptureFixture[str]) -> None:
    plan["sprints"][0]["packages"][3]["notes"] = []
    assert tq.board_differences("## Cards where the board and the backlog differ (0)\n- none\n") == []
    backlog = tmp_path / "backlog.json"
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    common = ["--backlog", str(backlog), "--claims", str(tmp_path / "claims"),
              "--board-report", str(tmp_path / "missing.md")]
    assert tq.main([*common, "blockers"]) == 0
    out = capsys.readouterr().out
    for heading in ("Blocked (0)", "Waiting on the operator (0)", "Stale claims (0)", "Over the WIP limit (0;",
                    "Board and backlog differ (0"):
        assert f"## {heading}" in out


def test_wip_counts_started_packages_by_owner_without_any_claim(plan: dict[str, Any]) -> None:
    """S00-P11 review, must fix 1: the plan's own IN PROGRESS and REVIEW packages count, not only claim files."""
    pkgs = plan["sprints"][0]["packages"]
    pkgs[1].update(status="IN PROGRESS", owner="Quinn (quant) + Operator")
    pkgs[4].update(status="IN PROGRESS", owner="Quinn (quant)")
    pkgs[2]["owner"] = "AI dev + Operator"  # nobody on the roster: left out
    assert tq.work_in_progress(plan, []) == {"kai": ["S50-P04"], "quinn": ["S50-P02", "S50-P05"]}
    text = tq.blockers_text(plan, [], "", AT)
    assert "- Quinn (2): S50-P02, S50-P05\n" in text and "- Kai" not in text


def test_owner_text_maps_to_team_members(plan: dict[str, Any]) -> None:
    members = plan["team"]["members"]
    assert ts.member_ids("Quinn (quant)", members) == ["quinn"]
    assert ts.member_ids("Sage (researcher) + Operator", members) == ["sage"]
    assert ts.member_ids("Operator + AI dev", members) == []
    assert ts.member_ids("Rowan (architect) + Kai (senior developer)", members) == ["rowan", "kai"]


# ---------------------------------------------------------------- S00-P12: Agent Resources' activation check, weekly review


def test_idle_members_have_no_claim_and_no_log_line_today_or_the_2_days_before(plan: dict[str, Any]) -> None:
    """S00-P12 review, should fix 1: the window is today plus 2 full UTC days before, not about one day."""
    plan["team"]["log"] = [
        {"date": "2026-10-12", "by": "kai", "did": "built"},  # today
        {"date": "2026-10-10", "by": "juno", "did": "reviewed"},  # 2 UTC days before: still active
        {"date": "2026-10-09", "by": "sage", "did": "researched"},  # 3 days before: idle
    ]
    claims = [{"package": "S50-P02", "by": "local", "agent": "quinn", "at": "2026-10-12T05:30:00Z"}]
    idle = [m["id"] for m in tq.idle_members(plan, claims, AT)]
    assert "kai" not in idle and "juno" not in idle and "quinn" not in idle  # quinn holds a fresh claim
    assert "sage" in idle and "finch" in idle  # finch never worked
    assert idle == [m["id"] for m in plan["team"]["members"] if m["id"] in idle]  # roster order


def test_the_activation_check_names_each_idle_members_ready_work(plan: dict[str, Any]) -> None:
    plan["team"]["log"] = []
    text = tq.idle_text(plan, [], AT)
    assert "Sage" in text and "S50-P02 (build, local)" in text  # Sage owns the ready local package
    assert "never active" in text and "give a package or a training task" in text
    # The fixture's S50-P03 is Juno's own package: not even Juno is offered its review (the old test expected that)
    assert "S50-P03 (review" not in text
    assert "Juno · Reviewer (never active); waiting on review of S50-P03 (Juno built it: needs another reviewer)" \
        in text


def section(text: str, heading: str) -> list[str]:
    """The bullets under the activation check's "## <heading> (" section."""
    found, inside = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line.startswith(f"## {heading} (")
        elif inside and line.startswith("- "):
            found.append(line[2:])
    return found


def member(plan: dict[str, Any], member_id: str) -> dict[str, Any]:
    return next(m for m in plan["team"]["members"] if m["id"] == member_id)


def label(plan: dict[str, Any], member_id: str) -> str:
    m = member(plan, member_id)
    return f"{m['emoji']} {m['name']} · {m['role']}"


def test_a_builder_is_never_offered_the_review_of_their_own_package(plan: dict[str, Any]) -> None:
    """S00-P12 review, must fix 1: an idle builder (not Juno) owns the REVIEW package. Juno gets the review; the
    builder, with nothing else ready, is waiting on review, not idle. The old fixture made Juno the owner."""
    plan["sprints"][0]["packages"][2]["owner"] = "Ellis (financial analyst)"  # S50-P03, in REVIEW
    plan["team"]["log"] = []  # everyone idle, Juno included
    text = tq.idle_text(plan, [], AT)
    idle = section(text, "Idle")
    assert [line for line in idle if "S50-P03" in line] == \
        [f"{label(plan, 'juno')} (never active); ready work for them: S50-P03 (review, cloud)"]
    assert not any(line.startswith(label(plan, "ellis")) for line in idle)
    assert section(text, "Waiting on review") == \
        [f"{label(plan, 'ellis')} (never active); waiting on review of S50-P03"]

    plan["team"]["log"] = [{"date": "2026-10-12", "by": "juno", "did": "reviewed"}]  # Juno is busy
    text = tq.idle_text(plan, [], AT)
    assert "S50-P03 (review" not in text  # still nobody else's job
    assert section(text, "Waiting on review") == \
        [f"{label(plan, 'ellis')} (never active); waiting on review of S50-P03"]


def test_a_review_under_way_still_counts_and_one_waiting_on_the_operator_does_not(plan: dict[str, Any]) -> None:
    """Code-review follow-up: Juno's fresh claim keeps the builder waiting on review; a REVIEW package with a question
    waiting on the operator is nobody's job yet, so its builder is idle and gets work from Ari."""
    review = plan["sprints"][0]["packages"][2]  # S50-P03, in REVIEW
    review["owner"] = "Ellis (financial analyst)"
    plan["team"]["log"] = []
    claim = [{"package": "S50-P03", "by": "cloud", "agent": "juno", "at": "2026-10-12T05:45:00Z"}]
    text = tq.idle_text(plan, claim, AT)
    assert section(text, "Waiting on review") == \
        [f"{label(plan, 'ellis')} (never active); waiting on review of S50-P03"]
    assert "S50-P03 (review" not in text  # Juno holds it, so it is not offered again

    review["notes"] = [{"date": "2026-10-12", "from": "Claude", "needs_reply": True, "text": "OK to close?"}]
    text = tq.idle_text(plan, [], AT)
    assert section(text, "Waiting on review") == ["none"] and "S50-P03" not in text
    assert f"{label(plan, 'ellis')} (never active); ready work for them: none (give a package or a training task)" \
        in section(text, "Idle")


def test_the_reviewer_is_on_the_roster() -> None:
    reviewer = next(m for m in ts.load_backlog()["team"]["members"] if m["id"] == tq.REVIEWER)
    assert (reviewer["name"], reviewer["agent"]) == ("Juno", "velocity-reviewer")


def test_a_builder_with_ready_work_of_their_own_is_idle_and_offered_only_that(plan: dict[str, Any]) -> None:
    pkgs = plan["sprints"][0]["packages"]
    pkgs[1]["owner"] = "Ellis (financial analyst)"  # S50-P02, ready to build (local)
    pkgs[2]["owner"] = "Ellis (financial analyst) + Operator"  # S50-P03, in REVIEW
    plan["team"]["log"] = []
    text = tq.idle_text(plan, [], AT)
    assert f"{label(plan, 'ellis')} (never active); ready work for them: S50-P02 (build, local)" \
        in section(text, "Idle")
    assert section(text, "Waiting on review") == ["none"]


def test_a_roster_idle_days_sets_a_members_own_window(plan: dict[str, Any]) -> None:
    """S00-P12 review, should fix 1: Orion's rhythm is weekly, so his window is 7 UTC days before today."""
    member(plan, "orion")["idle_days"] = 7
    plan["team"]["log"] = [{"date": "2026-10-05", "by": "orion", "did": "weekly review"},  # 7 days before
                           {"date": "2026-10-09", "by": "iris", "did": "minutes"}]  # 3 days before
    idle = [m["id"] for m in tq.idle_members(plan, [], AT)]
    assert "orion" not in idle and "iris" in idle
    assert "orion" in [m["id"] for m in tq.idle_members(plan, [], AT + dt.timedelta(days=1))]
    text = tq.idle_text(plan, [], AT)
    assert "no fresh claim and no team.log line today or on the 2 UTC days before (own windows, in days: Orion 7)" \
        in text
    assert "two days" not in text and "in 2 days" not in text


def test_nobody_idle_says_so(plan: dict[str, Any]) -> None:
    plan["team"]["log"] = [{"date": "2026-10-12", "by": m["id"], "did": "x"} for m in plan["team"]["members"]]
    assert tq.idle_members(plan, [], AT) == [] and section(tq.idle_text(plan, [], AT), "Idle") == [
        "none: every member has a fresh claim or a team.log line within their window"]


def test_idle_through_main_prints_the_check_and_exits_0(plan: dict[str, Any], tmp_path: Path,
                                                        capsys: pytest.CaptureFixture[str],
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    """S00-P12 review, should fix 6: the command itself, as Ari runs it."""
    monkeypatch.setattr(tq, "now", lambda: AT)
    monkeypatch.setattr(tq, "load_wip_times", lambda: None)  # no git fetch from a test
    plan["sprints"][0]["packages"][2]["owner"] = "Rowan (architect)"  # S50-P03, in REVIEW
    plan["team"]["log"] = [{"date": "2026-10-12", "by": m["id"], "did": "x"} for m in plan["team"]["members"]
                           if m["id"] not in ("sage", "rowan")]
    backlog = tmp_path / "backlog.json"
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    assert tq.main(["--backlog", str(backlog), "--claims", str(tmp_path / "claims"), "idle"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("# Activation check (Agent Resources leads)\n")
    assert f"## Idle (1)\n- {label(plan, 'sage')} (never active); ready work for them: S50-P02 (build, local)\n" in out
    assert f"## Waiting on review (1; not idle: Juno reviews their work, never her own)\n- {label(plan, 'rowan')} " \
           "(never active); waiting on review of S50-P03\n" in out


def test_weekly_review_is_due_once_an_iso_week(plan: dict[str, Any]) -> None:
    assert tq.iso_week(AT) == "2026-W42"  # Monday 2026-10-12
    plan["team"]["last_weekly"] = "2026-W41"
    assert tq.weekly_due(plan, AT)
    plan["team"]["last_weekly"] = "2026-W42"
    assert not tq.weekly_due(plan, AT) and not tq.weekly_due(plan, AT + dt.timedelta(days=6))  # Sunday
    assert tq.weekly_due(plan, AT + dt.timedelta(days=7))


def test_weekly_through_main_exits_0_when_due_and_1_when_done(plan: dict[str, Any], tmp_path: Path,
                                                              capsys: pytest.CaptureFixture[str],
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """S00-P12 review, should fix 6: `weekly` without --done, through main()."""
    monkeypatch.setattr(tq, "now", lambda: AT)
    backlog = tmp_path / "backlog.json"
    common = ["--backlog", str(backlog), "--claims", str(tmp_path / "claims")]
    for last, code, said in (("2026-W41", 0, "due\n"), ("2026-W42", 1, "done this week\n")):
        plan["team"]["last_weekly"] = last
        backlog.write_text(json.dumps(plan), encoding="utf-8")
        assert tq.main([*common, "weekly"]) == code
        assert capsys.readouterr().out == said
    assert json.loads(backlog.read_text(encoding="utf-8"))["team"]["last_weekly"] == "2026-W42"  # only read


def test_weekly_done_refuses_until_this_weeks_minutes_exist(plan: dict[str, Any], tmp_path: Path,
                                                            capsys: pytest.CaptureFixture[str],
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    """S00-P12 review, should fix 5: no review is recorded without Iris's docs/team/WEEKLY_<YYYY-Www>.md."""
    assert tq.weekly_minutes("2026-W42") == ROOT / "docs" / "team" / "WEEKLY_2026-W42.md"
    monkeypatch.setattr(tq, "now", lambda: AT)
    plan["team"]["last_weekly"] = "2026-W41"
    backlog = tmp_path / "backlog.json"
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    minutes = tmp_path / "team"
    common = ["--backlog", str(backlog), "--claims", str(tmp_path / "claims"), "--minutes-dir", str(minutes)]

    def recorded() -> str:
        return json.loads(backlog.read_text(encoding="utf-8"))["team"]["last_weekly"]

    assert tq.main([*common, "weekly", "--done"]) == 1
    err = capsys.readouterr().err
    assert "weekly --done refused" in err and str(minutes / "WEEKLY_2026-W42.md") in err
    assert recorded() == "2026-W41"
    minutes.mkdir()
    (minutes / "WEEKLY_2026-W41.md").write_text("# last week", encoding="utf-8")  # last week's do not count
    assert tq.main([*common, "weekly", "--done"]) == 1 and recorded() == "2026-W41"
    (minutes / "WEEKLY_2026-W42.md").write_text("# Weekly review 2026-W42", encoding="utf-8")
    assert tq.main([*common, "weekly", "--done"]) == 0
    assert recorded() == "2026-W42"
    assert tq.main([*common, "weekly"]) == 1


def test_a_package_waiting_until_a_date_is_offered_only_from_that_day(plan: dict[str, Any], tmp_path: Path,
                                                                      capsys: pytest.CaptureFixture[str],
                                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-11-09: S00-P28's review was held for its day-6 check, but `next` served it first (the oldest review), so
    every cloud cycle stopped there from 11-08 03:40 to 11-09 06:40 UTC with 12 other packages ready. A
    ``wait_until`` date parks a package: not offered before that UTC day, listed as waiting, offered again on it."""
    monkeypatch.setattr(tq, "load_wip_times", lambda: None)
    held, other = reviews(plan, "2026-10-01", "2026-10-11")  # S50-P10, the oldest review, and S50-P11
    held["wait_until"] = "2026-10-13"
    assert "S50-P10" not in ids(tq.ready(plan, [], "cloud", AT)) and ids(tq.ready(plan, [], "cloud", AT))[0] == "S50-P11"
    late_evening = dt.datetime(2026, 10, 12, 16, 59, tzinfo=dt.timezone(dt.timedelta(hours=-7)))  # 23:59 UTC
    assert "S50-P10" not in ids(tq.ready(plan, [], "cloud", late_evening))
    assert ids(tq.ready(plan, [], "cloud", AT + dt.timedelta(days=1)))[0] == "S50-P10"  # its day has come
    assert section(tq.status_text(plan, [], AT), "Waiting until a date") == ["S50-P10 Review 0: until 2026-10-13"]
    assert "Waiting until a date" not in tq.status_text(plan, [], AT + dt.timedelta(days=1))
    backlog = tmp_path / "backlog.json"
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    monkeypatch.setattr(tq, "now", lambda: AT)
    assert tq.main(["--backlog", str(backlog), "--claims", str(tmp_path / "claims"), "next", "--where", "cloud"]) == 0
    assert capsys.readouterr().out == "S50-P11 review\n"


def test_a_bad_or_finished_wait_until_fails_the_plan_check(plan: dict[str, Any]) -> None:
    packages = plan["sprints"][0]["packages"]
    packages[1]["wait_until"] = "2026-11-31"
    packages[0]["wait_until"] = "2026-10-13"  # S50-P01 is DONE
    errors = ts.validate(plan)
    assert "S50-P02: wait_until is not a real date: '2026-11-31'" in errors
    assert "S50-P01: wait_until belongs to unfinished work; remove it when the package is DONE" in errors
    packages[1]["wait_until"], packages[0]["wait_until"] = "2026-10-13", None
    del packages[0]["wait_until"]
    assert not [e for e in ts.validate(plan) if "wait_until" in e]


def test_a_bad_last_weekly_fails_the_plan_check(plan: dict[str, Any]) -> None:
    plan["team"]["last_weekly"] = "2026-42"
    assert "team.last_weekly must be an ISO week, YYYY-Www" in ts.validate(plan)


# ---------------------------------------------------------------- S00-P13: Juno's S00-P12 round 2 follow-ups


def test_claim_refuses_a_builder_their_own_review(plan: dict[str, Any], tmp_path: Path,
                                                  capsys: pytest.CaptureFixture[str],
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """N1: `claim S11-P08 --agent remy` (Remy built it) wrote a claim and exited 0. The claim showed the builder busy
    and Juno idle. A review is claimed by Juno; a package Juno built needs another reviewer."""
    monkeypatch.setattr(tq, "load_wip_times", lambda: None)  # no git fetch from a test
    monkeypatch.setattr(tq, "push_claim", lambda *a, **k: pytest.fail("a refused claim must not be pushed"))
    review = plan["sprints"][0]["packages"][2]  # S50-P03, in REVIEW
    review["owner"] = "Remy (senior trader) + Operator"
    backlog = tmp_path / "backlog.json"
    claims = tmp_path / "claims"
    common = ["--backlog", str(backlog), "--claims", str(claims)]
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    for push in ([], ["--push"]):
        assert tq.main([*common, "claim", "S50-P03", "--by", "cloud", "--agent", "remy", *push]) == 1
        err = capsys.readouterr().err
        assert "claim refused: S50-P03 is in REVIEW and remy built it" in err and "--agent juno" in err
    assert ts.load_claims(claims) == []
    assert tq.main([*common, "claim", "S50-P03", "--by", "cloud", "--agent", "juno"]) == 0  # the reviewer may
    assert tq.main([*common, "claim", "S50-P02", "--by", "local", "--agent", "sage"]) == 0  # a build: its owner may
    assert sorted((c["package"], c["agent"]) for c in ts.load_claims(claims)) == [("S50-P02", "sage"),
                                                                                  ("S50-P03", "juno")]
    review["owner"] = "Juno"  # Juno's own build: not even Juno may claim its review
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    assert tq.main([*common, "release", "S50-P03"]) == 0
    assert tq.main([*common, "claim", "S50-P03", "--by", "cloud", "--agent", "juno"]) == 1
    assert "it needs another reviewer" in capsys.readouterr().err
    review["status"] = "IN PROGRESS"  # back to its builder after a failed review: the builder claims it again
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    assert tq.main([*common, "claim", "S50-P03", "--by", "cloud", "--agent", "juno"]) == 0


def pull_brings(monkeypatch: pytest.MonkeyPatch, backlog: Path, pulled: dict[str, Any]) -> list[tuple[str, ...]]:
    """Fake git for `claim --push`: the pull writes ``pulled`` to the backlog. Returns the git calls made."""
    monkeypatch.setattr(tq, "load_wip_times", lambda: None)
    calls: list[tuple[str, ...]] = []

    def fake_git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        if args[0] == "pull":
            backlog.write_text(json.dumps(pulled), encoding="utf-8")
        return subprocess.CompletedProcess(["git", *args], 0, stdout="", stderr="")

    monkeypatch.setattr(tq, "git", fake_git)
    return calls


def test_claim_push_checks_the_builders_own_review_again_after_the_pull(plan: dict[str, Any], tmp_path: Path,
                                                                       capsys: pytest.CaptureFixture[str],
                                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    """N1, code-review follow-up: the pull inside `claim --push` can bring another cycle's move to REVIEW. The builder's
    claim is refused then too, before anything is committed (like the already-claimed check)."""
    backlog = tmp_path / "backlog.json"
    backlog.write_text(json.dumps(plan), encoding="utf-8")  # S50-P04, Kai's, is IN PROGRESS here
    pulled = copy.deepcopy(plan)
    pulled["sprints"][0]["packages"][3]["status"] = "REVIEW"
    calls = pull_brings(monkeypatch, backlog, pulled)
    claims = tmp_path / "claims"
    assert tq.main(["--backlog", str(backlog), "--claims", str(claims),
                    "claim", "S50-P04", "--by", "cloud", "--agent", "kai", "--push"]) == 1
    assert "claim refused: S50-P04 is in REVIEW and kai built it" in capsys.readouterr().err
    assert [args for args in calls if "commit" in args or "push" in args] == [] and ts.load_claims(claims) == []


def test_weekly_done_refuses_an_empty_minutes_file(plan: dict[str, Any], tmp_path: Path,
                                                   capsys: pytest.CaptureFixture[str],
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """N4: `touch docs/team/WEEKLY_<week>.md` was enough for `weekly --done`. Empty or whitespace only is refused."""
    monkeypatch.setattr(tq, "now", lambda: AT)
    plan["team"]["last_weekly"] = "2026-W41"
    backlog = tmp_path / "backlog.json"
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    folder = tmp_path / "team"
    folder.mkdir()
    minutes = folder / "WEEKLY_2026-W42.md"
    common = ["--backlog", str(backlog), "--claims", str(tmp_path / "claims"), "--minutes-dir", str(folder)]
    for empty in ("", " \n\t\n"):
        minutes.write_text(empty, encoding="utf-8")
        assert tq.main([*common, "weekly", "--done"]) == 1
        assert "minutes are missing or empty" in capsys.readouterr().err
        assert json.loads(backlog.read_text(encoding="utf-8"))["team"]["last_weekly"] == "2026-W41"
    minutes.write_bytes("# Weekly review 2026-W42 “done”\n".encode("cp1252"))  # not UTF-8: no crash
    assert tq.main([*common, "weekly", "--done"]) == 0
    assert json.loads(backlog.read_text(encoding="utf-8"))["team"]["last_weekly"] == "2026-W42"


def test_waiting_on_review_shows_how_many_days_each_package_has_waited(plan: dict[str, Any]) -> None:
    """N5, made exact in S00-P15 (Juno's S00-P13 review, F1): the wait runs from the recorded move to REVIEW
    (``review_since``), not from the builders' latest note or team.log line, which ran short or long."""
    review = plan["sprints"][0]["packages"][2]  # S50-P03, in REVIEW
    review["owner"] = "Ellis (financial analyst)"
    review["review_since"] = "2026-10-09"
    review["notes"] = [{"date": "2026-10-08", "from": "Claude", "by": "ellis", "needs_reply": False, "text": "Built."},
                       {"date": "2026-10-11", "from": "Claude", "by": "ellis", "needs_reply": False, "text": "Note."}]
    plan["team"]["log"] = [{"date": "2026-10-09", "by": "ellis", "item": "S50-P03", "did": "handed over"}]
    text = tq.idle_text(plan, [], AT)
    assert section(text, "Waiting on review") == \
        [f"{label(plan, 'ellis')} (last active 2026-10-09); waiting on review of S50-P03 (3 days, since 2026-10-09)"]
    assert f"{label(plan, 'juno')} (never active); ready work for them: S50-P03 (review, cloud; 3 days, since " \
           "2026-10-09)" in section(text, "Idle")  # the reviewer sees the same wait
    assert tq.review_since(review) == "2026-10-09"  # the old hint gave 2026-10-11, Ellis's later note
    assert tq.waited("2026-10-11", AT) == "1 day, since 2026-10-11" and tq.waited("", AT) == ""
    assert tq.waited("2026-10-13", AT) == "0 days, since 2026-10-13"  # a date after the clock is never negative

    review["owner"] = "Juno"  # Juno's own build waits for another reviewer, and the days still show
    review["review_since"] = "2026-10-10"
    assert f"{label(plan, 'juno')} (never active); waiting on review of S50-P03 (Juno built it: needs another " \
           "reviewer; 2 days, since 2026-10-10)" in section(tq.idle_text(plan, [], AT), "Waiting on review")
    del review["review_since"]  # an invalid plan (--check refuses it): no days are made up
    assert tq.review_since(review) == "" and "since" not in tq.idle_text(plan, [], AT)


# ---------------------------------------------------------------- S00-P15: Juno's S00-P13 review follow-ups


def reviews(plan: dict[str, Any], *dates: str) -> list[dict[str, Any]]:
    """Date the fixture's S50-P03 review 2026-10-11, and add one REVIEW package per date, in that plan order."""
    next(p for p in plan["sprints"][0]["packages"] if p["id"] == "S50-P03")["review_since"] = "2026-10-11"
    first = sum(p["id"] >= "S50-P10" for p in plan["sprints"][0]["packages"])  # S50-P10, S50-P11 … on each call
    added = [{"id": f"S50-P{10 + i}", "title": f"Review {i}", "status": "REVIEW", "review_since": day,
              "owner": "Kai (senior developer)", "estimate": "1", "goal": "g", "tasks": ["t"], "acceptance": ["a"]}
             for i, day in enumerate(dates, first)]
    plan["sprints"][0]["packages"] += added
    return added


def test_next_serves_the_oldest_review_first(plan: dict[str, Any], tmp_path: Path,
                                             capsys: pytest.CaptureFixture[str],
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    """F3: `next` served packages in plan order, so S00-P13 (in REVIEW since 10-14) came before 9 reviews waiting
    since 10-12. Reviews now come first, the oldest first (plan order on the same day), then builds. A review of a
    package Juno built comes last: `claim --agent juno` refuses it, so at the head it would stop every cycle."""
    monkeypatch.setattr(tq, "load_wip_times", lambda: None)
    plan["sprints"][0]["packages"][3]["notes"] = []  # S50-P04, a build, is ready too and comes first in the plan
    plan["sprints"][0]["packages"].insert(0, plan["sprints"][0]["packages"].pop(3))
    reviews(plan, "2026-10-12", "2026-10-09", "2026-10-12")  # S50-P10, S50-P11, S50-P12
    plan["sprints"][0]["packages"][3]["owner"] = "Kai (senior developer)"  # S50-P03 (the fixture's is Juno's)
    reviews(plan, "2026-10-01")[0]["owner"] = "Juno (reviewer) + Kai (senior developer)"  # S50-P13, the oldest
    assert ids(tq.ready(plan, [], "cloud", AT)) == ["S50-P11", "S50-P03", "S50-P10", "S50-P12", "S50-P04", "S50-P13"]
    backlog = tmp_path / "backlog.json"
    common = ["--backlog", str(backlog), "--claims", str(tmp_path / "claims")]
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    assert tq.main([*common, "next", "--where", "cloud"]) == 0
    assert capsys.readouterr().out == "S50-P11 review\n"
    plan["sprints"][0]["packages"] = [p for p in plan["sprints"][0]["packages"] if p["id"] in ("S50-P01", "S50-P13")]
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    assert tq.main([*common, "next", "--where", "cloud"]) == 0
    assert capsys.readouterr().out == \
        "S50-P13 review (Juno built it: claim it with --agent <a member who did not build it>)\n"


def test_a_review_queue_over_3_is_a_blocker_listed_oldest_first(plan: dict[str, Any]) -> None:
    """F3 (N5's second half): more than 3 packages waiting on review is a blocker in the daily meeting, so Ari can give
    the waiting builders other work. A review under way still waits; one waiting on the operator does not count."""
    reviews(plan, "2026-10-10", "2026-10-09")  # with S50-P03 (2026-10-11): 3 waiting, within the limit
    text = tq.blockers_text(plan, [], "", AT)
    assert "## Review queue (3; within the limit of 3)\n- not a blocker\n" in text
    added = reviews(plan, "2026-10-12")
    claims = [{"package": "S50-P03", "by": "cloud", "agent": "juno", "at": "2026-10-12T05:50:00Z"}]  # under way
    text = tq.blockers_text(plan, claims, "", AT)
    assert "## Review queue (4; over the limit of 3, so a blocker: Juno reviews the oldest first, and Ari gives " \
           "each waiting builder other work)\n" \
           "- S50-P11 Review 1 [owner Kai (senior developer); cloud]: 3 days, since 2026-10-09\n" \
           "- S50-P10 Review 0 [owner Kai (senior developer); cloud]: 2 days, since 2026-10-10\n" \
           "- S50-P03 Review one [owner Juno; cloud]: 1 day, since 2026-10-11\n" \
           "- S50-P12 Review 2 [owner Kai (senior developer); cloud]: 0 days, since 2026-10-12\n" in text
    added[0]["notes"] = [{"date": "2026-10-12", "from": "Claude", "needs_reply": True, "text": "OK to close?"}]
    assert "## Review queue (3; within the limit of 3)" in tq.blockers_text(plan, [], "", AT)


def test_a_local_review_counts_in_the_blocker_meetings_review_queue(plan: dict[str, Any]) -> None:
    """Juno's S00-P15 review, nit 6: limiting ``review_queue`` to cloud packages passed every test, because none put
    a local review in it. A local review waits on Juno too, so it counts toward the limit and is listed."""
    reviews(plan, "2026-10-10", "2026-10-09")[1]["where"] = "local"  # S50-P11; with S50-P03 (10-11): 3 waiting
    assert ids(tq.review_queue(plan, AT)) == ["S50-P11", "S50-P10", "S50-P03"]
    assert "## Review queue (3; within the limit of 3)" in tq.blockers_text(plan, [], "", AT)
    reviews(plan, "2026-10-12")
    text = tq.blockers_text(plan, [], "", AT)
    assert "## Review queue (4; over the limit of 3" in text
    assert "- S50-P11 Review 1 [owner Kai (senior developer); local]: 3 days, since 2026-10-09\n" in text


def test_a_review_is_claimed_by_juno_only_and_agent_is_required(plan: dict[str, Any], tmp_path: Path,
                                                                capsys: pytest.CaptureFixture[str],
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """F4: `claim S11-P08 --by cloud` signed the review `nova` (the --agent default) and exited 0, and so did any
    member outside the owner string. Now --agent is required, and a REVIEW package is claimed by Juno only; a package
    Juno built is reviewed by another member who did not build it."""
    monkeypatch.setattr(tq, "load_wip_times", lambda: None)
    review = plan["sprints"][0]["packages"][2]  # S50-P03, in REVIEW
    review["owner"] = "Remy (senior trader)"
    backlog = tmp_path / "backlog.json"
    claims = tmp_path / "claims"
    common = ["--backlog", str(backlog), "--claims", str(claims)]
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    with pytest.raises(SystemExit) as exit_info:
        tq.main([*common, "claim", "S50-P03", "--by", "cloud"])
    assert exit_info.value.code == 2 and "--agent" in capsys.readouterr().err
    for agent in ("nova", "kai", "quinn"):  # the old default, and members outside the owner string
        assert tq.main([*common, "claim", "S50-P03", "--by", "cloud", "--agent", agent]) == 1
        assert f"S50-P03 is in REVIEW and its review is juno's job: claim it with --agent juno" in \
            capsys.readouterr().err
    assert ts.load_claims(claims) == []
    review["owner"] = "Juno (reviewer) + Kai (senior developer)"  # Juno built it: another non-builder reviews it
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    for agent in ("juno", "kai"):
        assert tq.main([*common, "claim", "S50-P03", "--by", "cloud", "--agent", agent]) == 1
        assert "built it; nobody claims the review of their own work" in capsys.readouterr().err
    assert tq.main([*common, "claim", "S50-P03", "--by", "cloud", "--agent", "vera"]) == 0
    assert [(c["package"], c["agent"]) for c in ts.load_claims(claims)] == [("S50-P03", "vera")]


def test_claim_push_refuses_a_non_reviewer_after_the_pull_moves_the_package_to_review(
        plan: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch) -> None:
    """F4 through `claim --push`: the check after the pull covers every member, not only the builders."""
    backlog = tmp_path / "backlog.json"
    backlog.write_text(json.dumps(plan), encoding="utf-8")  # S50-P04, Kai's, is IN PROGRESS here
    pulled = copy.deepcopy(plan)
    pulled["sprints"][0]["packages"][3].update(status="REVIEW", review_since="2026-10-12")
    calls = pull_brings(monkeypatch, backlog, pulled)
    claims = tmp_path / "claims"
    assert tq.main(["--backlog", str(backlog), "--claims", str(claims),
                    "claim", "S50-P04", "--by", "cloud", "--agent", "vera", "--push"]) == 1
    assert "S50-P04 is in REVIEW and its review is juno's job" in capsys.readouterr().err
    assert [args for args in calls if "commit" in args or "push" in args] == [] and ts.load_claims(claims) == []


def test_claim_refuses_an_id_that_is_not_a_package_in_the_plan(plan: dict[str, Any], tmp_path: Path,
                                                               capsys: pytest.CaptureFixture[str],
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """O1: `claim S99-P99` and `claim s11-p08` wrote claim files and exited 0; a fresh stray cloud claim made
    `busy --by cloud` exit 0, so other cloud cycles stopped for up to 50 minutes."""
    monkeypatch.setattr(tq, "load_wip_times", lambda: None)
    monkeypatch.setattr(tq, "push_claim", lambda *a, **k: pytest.fail("a refused claim must not be pushed"))
    backlog = tmp_path / "backlog.json"
    claims = tmp_path / "claims"
    common = ["--backlog", str(backlog), "--claims", str(claims)]
    backlog.write_text(json.dumps(plan), encoding="utf-8")
    for package in ("S99-P99", "s50-p02", "S51", "one"):  # unknown, wrong case, an epic sprint, an epic's line
        for push in ([], ["--push"]):
            assert tq.main([*common, "claim", package, "--by", "cloud", "--agent", "kai", *push]) == 1
            assert f"claim refused: {package} is not a package in the plan" in capsys.readouterr().err
    assert ts.load_claims(claims) == [] and tq.main([*common, "busy", "--by", "cloud"]) == 1
    assert tq.claim_refusal(plan, "S50-P02", "sage") == ""


def test_claim_refuses_a_package_with_no_work_left(plan: dict[str, Any]) -> None:
    """Juno's S00-P15 review, should-fix 2: `claim` took DONE, BLOCKED and DEFERRED packages, and the stray
    claim made `busy --by cloud` exit 0."""
    package = next(p for s in plan["sprints"] if s["detail"] == "package" for p in s["packages"] if p["id"] == "S50-P02")
    for status in ("DONE", "BLOCKED", "DEFERRED"):
        package["status"] = status
        assert tq.claim_refusal(plan, "S50-P02", "sage") == f"claim refused: S50-P02 is {status}: there is no work on it to claim"
    package["status"] = "IN PROGRESS"
    assert tq.claim_refusal(plan, "S50-P02", "sage") == ""


def test_claim_refuses_a_status_the_plan_does_not_know(plan: dict[str, Any]) -> None:
    """Juno's S00-P15 review, R2-5: CLOSED_STATUSES was a deny-list, so a status outside the plan's (a typo, a new
    one) was claimable. `claim` now allows only the statuses `next` offers, and so fails closed (S00-P19)."""
    package = next(p for s in plan["sprints"] if s["detail"] == "package" for p in s["packages"] if p["id"] == "S50-P02")
    for status in ("ON HOLD", "done", "IN PROGRES"):
        package["status"] = status
        assert tq.claim_refusal(plan, "S50-P02", "sage") == f"claim refused: S50-P02 is {status}: there is no work on it to claim"
    assert set(ts.STATUSES) - set(tq.READY) == {"DONE", "BLOCKED", "DEFERRED"}  # each known status: claimable or not


@pytest.mark.parametrize("blank", [
    "\ufeff",  # a byte-order mark alone
    "\u00a0\n",  # a no-break space
    "\u3000",  # an ideographic space
    "\x00\x00\x00",  # NUL bytes
    "\ufeff \u200b\t\x00\r\n",  # all of them, with a zero-width space
])
def test_minutes_that_only_look_blank_are_refused(tmp_path: Path, blank: str) -> None:
    """F7: each of these passed `has_minutes` on its own."""
    minutes = tmp_path / "WEEKLY_2026-W42.md"
    minutes.write_bytes(blank.encode("utf-8"))
    assert not tq.has_minutes(minutes)
    minutes.write_bytes((blank + "# Weekly review").encode("utf-8"))
    assert tq.has_minutes(minutes)
    minutes.write_bytes(blank.encode("utf-16"))  # UTF-16, with its byte-order mark
    assert not tq.has_minutes(minutes)
    minutes.write_bytes((blank + "# Weekly review").encode("utf-16"))
    assert tq.has_minutes(minutes)
    minutes.write_bytes(b"\x93# Weekly review\x94")  # cp1252, not UTF-8: read, never a crash
    assert tq.has_minutes(minutes)


def test_a_gate_done_without_its_go_unblocks_nothing(plan: dict[str, Any]) -> None:
    """Juno's S00-P25 review, F4: the queue read a gate's DONE alone, so an unchecked plan edit could unblock work
    behind it. A gate is DONE for its dependents only with its GO, by the rule --check and the board use. Round 2,
    R2-1, R2-3 and R2-5: a NO-GO or an incomplete GO passes no gate, Gate J waits on S16 itself and on its last day, the
    operator's words must be their latest and answer a question, and notes that are not a list neither crash the queue
    nor count as the operator's words. Round 3, R3-2: a result of "go" in lower case is no GO."""
    gate = next(g for g in plan["gates"] if g["id"] == "GATE-F")
    gate["status"] = "DONE"
    assert tq.statuses(plan)["GATE-F"] == "DONE WITHOUT A GO"
    go = {"result": "GO", "date": "2026-10-20", "by": "juno", "source": "AGENTS.md"}
    # Juno's round 2, R2-3: a NO-GO, or a GO missing a field or with one blank, passes no gate (mutants N13, N11).
    # Round 3, R3-2: nor does a result that only looks like GO (mutant N13a accepted anything but "NO-GO").
    for verdict in (dict(go, result="NO-GO"), dict(go, result="go"), dict(go, result="Go"), dict(go, result="YES"),
                    {k: v for k, v in go.items() if k != "source"}, {k: v for k, v in go.items() if k != "date"},
                    dict(go, source=" ")):
        gate["verdict"] = verdict
        assert not ts.gate_passed(gate, set()) and tq.statuses(plan)["GATE-F"] == "DONE WITHOUT A GO", verdict
    gate["verdict"] = go
    assert tq.statuses(plan)["GATE-F"] == "DONE"
    s16 = {"id": "S16", "name": "Test dollars", "stage": "5", "detail": "epic", "status": "NOT STARTED",
           "end": "2027-06-27", "packages": ["x"]}
    plan["sprints"].append(s16)  # in the plan, not yet run, so GATE-J fails on S16 alone (R2-3, mutant N16)
    gate_j = next(g for g in plan["gates"] if g["id"] == "GATE-J")
    ask = {"date": "2026-10-19", "from": "Claude", "by": "nova", "needs_reply": True, "text": "Do you say GO?"}
    you = {"date": "2026-10-20", "from": "You", "text": "go"}
    gate_j.update(status="DONE", verdict=dict(go, by="operator"), notes=[ask, you])
    assert tq.statuses(plan)["GATE-J"] == "DONE WITHOUT A GO"  # S16, the test-dollar run, is not DONE
    s16["status"] = "DONE"
    assert tq.statuses(plan)["GATE-J"] == "DONE WITHOUT A GO"  # DONE, but no finished day recorded
    s16["end"] = "2026-10-01"  # a planned end before the GO is no stand-in for it: S16 may have run late (review F2)
    assert tq.statuses(plan)["GATE-J"] == "DONE WITHOUT A GO"
    s16["finished"] = "2026-10-21"
    assert tq.statuses(plan)["GATE-J"] == "DONE WITHOUT A GO"  # it ended the day after the GO (R2-1c)
    s16["finished"] = "2026-10-19"
    assert tq.statuses(plan)["GATE-J"] == "DONE"
    # R2-1: the operator's latest word, answering the team's question, on the verdict's day.
    later = {"date": "2026-10-21", "from": "You", "text": "no, wait"}
    for notes, why in (([ask, you, later], "a later word from the operator"), ([you], "no question before the words"),
                       ([dict(ask, needs_reply=False), you], "a note that asks for no reply"),
                       ([ask, dict(you, text=" ")], "a blank note"),
                       ([ask, you, dict(later, date="2026-10-32")], "a later word with no real day (F1)"),
                       ([ask, you, dict(later, text=" ")], "a later blank word (F5)"),
                       ([dict(ask, date="2026-10-21"), you], "a question dated after the answer (F4)")):
        gate_j["notes"] = notes
        assert tq.statuses(plan)["GATE-J"] == "DONE WITHOUT A GO", why
    for notes in (None, 7):  # notes that are not a list: no crash, and no GO (R2-5)
        gate_j["notes"] = notes
        assert tq.statuses(plan)["GATE-J"] == "DONE WITHOUT A GO", notes
    plan["sprints"][0]["packages"][4]["depends"] = ["GATE-F"]  # S50-P05 now waits on the gate alone
    assert "S50-P05" in ids(tq.ready(plan, [], "cloud", AT))
    gate.pop("verdict")
    assert "S50-P05" not in ids(tq.ready(plan, [], "cloud", AT))


def test_a_package_whose_notes_cannot_be_read_is_held_not_offered(plan: dict[str, Any]) -> None:
    """Juno's S00-P25 round 3, R3-1 and R3-3: a question written as `"notes": {...}`, an object outside a list, read as
    "no question", so the next cycle was offered the package. It is held until the plan is fixed (--check names the
    notes). A notes list that holds something that is not an object no longer crashes the queue."""
    package = next(p for p in plan["sprints"][0]["packages"] if p["id"] == "S50-P02")
    assert "S50-P02" in ids(tq.ready(plan, [], "local", AT))
    question = {"date": "2026-10-12", "from": "Claude", "needs_reply": True, "text": "OK?"}
    for notes in (question, 7, None):
        package["notes"] = notes
        assert "S50-P02" not in ids(tq.ready(plan, [], "local", AT)), notes
    package["notes"] = ["x", None, 3]  # nothing to read, nothing asked: offered, no crash
    assert "S50-P02" in ids(tq.ready(plan, [], "local", AT))
    package["notes"] = ["x", question, None]  # a question among them still holds the package
    assert "S50-P02" not in ids(tq.ready(plan, [], "local", AT))
