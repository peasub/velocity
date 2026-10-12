"""Tests for scripts/team_queue.py: the Dream Team's shared work queue."""

from __future__ import annotations

import copy
import datetime as dt
import importlib.util
import json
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


def test_idle_members_are_those_without_a_log_line_in_two_days_or_a_claim(plan: dict[str, Any]) -> None:
    plan["team"]["log"] = [
        {"date": "2026-10-12", "by": "kai", "did": "built"},  # today
        {"date": "2026-10-11", "by": "juno", "did": "reviewed"},  # yesterday: still active
        {"date": "2026-10-10", "by": "sage", "did": "researched"},  # two days ago: idle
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
    assert "Juno" in text and "S50-P03 (review, cloud)" in text
    assert "never active" in text and "give a package or a training task" in text


def test_nobody_idle_says_so(plan: dict[str, Any]) -> None:
    plan["team"]["log"] = [{"date": "2026-10-12", "by": m["id"], "did": "x"} for m in plan["team"]["members"]]
    assert tq.idle_members(plan, [], AT) == [] and "- none" in tq.idle_text(plan, [], AT)


def test_weekly_review_is_due_once_an_iso_week(plan: dict[str, Any], tmp_path: Path) -> None:
    assert tq.iso_week(AT) == "2026-W42"  # Monday 2026-10-12
    plan["team"]["last_weekly"] = "2026-W41"
    assert tq.weekly_due(plan, AT)
    plan["team"]["last_weekly"] = "2026-W42"
    assert not tq.weekly_due(plan, AT) and not tq.weekly_due(plan, AT + dt.timedelta(days=6))  # Sunday
    assert tq.weekly_due(plan, AT + dt.timedelta(days=7))
    path = tmp_path / "backlog.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    assert tq.main(["--backlog", str(path), "--claims", str(tmp_path / "claims"), "weekly", "--done"]) == 0
    assert json.loads(path.read_text())["team"]["last_weekly"] == tq.iso_week()


def test_a_bad_last_weekly_fails_the_plan_check(plan: dict[str, Any]) -> None:
    plan["team"]["last_weekly"] = "2026-42"
    assert "team.last_weekly must be an ISO week, YYYY-Www" in ts.validate(plan)
