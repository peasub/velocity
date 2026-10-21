"""Tests for the Claude Code hooks in scripts/hooks/, run against a throwaway git repo."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
# Stands in for scripts/trello_sync.py so that no test talks to Trello.
STUB = """import os, sys
if "--report" in sys.argv and os.environ.get("FAKE_REPORT_FAIL"):
    sys.exit(1)
if "--verify" in sys.argv:
    print(os.environ.get("FAKE_VERIFY_TEXT", "Trello connection OK: the board matches the plan."))
    sys.exit(int(os.environ.get("FAKE_VERIFY_CODE", "0")))
print("# Trello board report (stub)")
"""


def sh(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    (tmp_path / "scripts" / "hooks").mkdir(parents=True)
    for name in ("session_start.py", "stop_check.py"):
        shutil.copy(ROOT / "scripts" / "hooks" / name, tmp_path / "scripts" / "hooks" / name)
    (tmp_path / "scripts" / "trello_sync.py").write_text(STUB)
    (tmp_path / "planning").mkdir()
    (tmp_path / "planning" / "backlog.json").write_text(json.dumps(
        {"session_notes": [{"date": "2026-10-11", "text": "a note for you"}]}))
    (tmp_path / "SESSION_HANDOFF.md").write_text("# Handoff\n\n## Where things stand\n\n- all good\n")
    (tmp_path / "work.txt").write_text("v1\n")
    sh(tmp_path, "init", "-q")
    sh(tmp_path, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    sh(tmp_path, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    return tmp_path


def hook(repo: Path, name: str, payload: dict, **env: str) -> str:
    out = subprocess.run([sys.executable, str(repo / "scripts" / "hooks" / name)],
                         input=json.dumps(payload), capture_output=True, text=True, timeout=60,
                         env={**os.environ, "VELOCITY_BOARD_WAIT": "0", **env})
    assert out.returncode == 0, out.stderr
    return out.stdout


def commit(repo: Path, message: str) -> None:
    sh(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", message)


def touch_plan(repo: Path) -> None:
    for plan in (repo / "planning" / "backlog.json", repo / "SESSION_HANDOFF.md"):
        later(plan, plan.read_text() + "\n")


def later(path: Path, text: str) -> None:
    path.write_text(text)
    stamp = time.time() + 5
    os.utime(path, (stamp, stamp))


def test_start_prints_the_notes_and_records_the_start(repo: Path) -> None:
    (repo / "dirty before.txt").write_text("x")  # a leading-space porcelain line and a space in the name
    later(repo / "work.txt", "changed before the session\n")
    out = hook(repo, "session_start.py", {"session_id": "s1"})
    assert "all good" in out and "a note for you" in out and "FIRST:" in out
    record = json.loads((repo / ".git" / "velocity-sessions" / "s1.json").read_text())
    assert sorted(record["dirty"]) == ["dirty before.txt", "work.txt"]


def test_stop_allows_a_session_that_changed_nothing(repo: Path) -> None:
    hook(repo, "session_start.py", {"session_id": "s2"})
    assert hook(repo, "stop_check.py", {"session_id": "s2"}) == ""


def test_stop_asks_for_the_plan_then_for_a_commit(repo: Path) -> None:
    hook(repo, "session_start.py", {"session_id": "s3"})
    later(repo / "work.txt", "v2\n")
    first = json.loads(hook(repo, "stop_check.py", {"session_id": "s3"}))
    assert first["decision"] == "block" and "work.txt" in first["reason"] and "board-keeper" in first["reason"]
    assert hook(repo, "stop_check.py", {"session_id": "s3", "stop_hook_active": True}) == ""
    stamp = time.time() + 10
    for plan in (repo / "planning" / "backlog.json", repo / "SESSION_HANDOFF.md"):
        plan.write_text(plan.read_text() + "\n")
        os.utime(plan, (stamp, stamp))
    second = json.loads(hook(repo, "stop_check.py", {"session_id": "s3"}))
    assert second["decision"] == "block" and "not committed" in second["reason"]
    sh(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "work and plan")
    assert hook(repo, "stop_check.py", {"session_id": "s3"}) == ""


def test_stop_ignores_files_that_were_dirty_before_the_session(repo: Path) -> None:
    later(repo / "work.txt", "operator edit\n")
    hook(repo, "session_start.py", {"session_id": "s4"})
    assert hook(repo, "stop_check.py", {"session_id": "s4"}) == ""


def test_stop_without_a_start_record_allows(repo: Path) -> None:
    assert hook(repo, "stop_check.py", {"session_id": "never-started"}) == ""


def test_start_shows_the_trello_check_and_flags_a_failure(repo: Path) -> None:
    good = hook(repo, "session_start.py", {"session_id": "t1"})
    assert "## Trello connection (checked now)" in good and "matches the plan" in good and "ACTION:" not in good
    bad = hook(repo, "session_start.py", {"session_id": "t2"}, FAKE_VERIFY_CODE="1",
               FAKE_VERIFY_TEXT="Trello check FAILED: cannot read the board (HTTP 401).")
    assert "Trello check FAILED" in bad and "ACTION:" in bad


def test_stop_asks_to_commit_a_plan_only_change(repo: Path) -> None:
    hook(repo, "session_start.py", {"session_id": "t3"})
    touch_plan(repo)
    reply = json.loads(hook(repo, "stop_check.py", {"session_id": "t3"}))
    assert reply["decision"] == "block" and "not committed" in reply["reason"]


def test_stop_checks_the_board_after_each_new_commit(repo: Path) -> None:
    hook(repo, "session_start.py", {"session_id": "t4"})
    touch_plan(repo)
    commit(repo, "plan")
    reply = json.loads(hook(repo, "stop_check.py", {"session_id": "t4"}, FAKE_VERIFY_CODE="3",
                            FAKE_VERIFY_TEXT="Trello connection OK, but the board does not match the plan yet."))
    assert reply["decision"] == "block" and "does not match the plan" in reply["reason"]
    assert "GitHub syncs only every 2 hours" in reply["reason"]  # S00-P16's message, not the old Action advice
    assert hook(repo, "stop_check.py", {"session_id": "t4"}, FAKE_VERIFY_CODE="3") == "", "asked once per commit"
    touch_plan(repo)
    commit(repo, "plan again")
    assert hook(repo, "stop_check.py", {"session_id": "t4"}) == "", "a matching board lets the session end"


def test_stop_asks_to_push_before_checking_the_board(repo: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    remote = tmp_path_factory.mktemp("remote") / "origin.git"
    sh(repo, "init", "-q", "--bare", str(remote))
    sh(repo, "remote", "add", "origin", str(remote))
    sh(repo, "push", "-q", "-u", "origin", "HEAD")
    hook(repo, "session_start.py", {"session_id": "t5"})
    touch_plan(repo)
    commit(repo, "plan")
    reply = json.loads(hook(repo, "stop_check.py", {"session_id": "t5"}))
    assert reply["decision"] == "block" and "1 commit(s) are not pushed" in reply["reason"]
    sh(repo, "push", "-q")
    assert hook(repo, "stop_check.py", {"session_id": "t5"}) == ""


def commit_at(repo: Path, message: str, when: int) -> None:
    stamp = f"@{when} +0000"
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", message],
                   check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp})


def test_stop_wants_the_plan_in_the_same_or_a_later_commit_than_the_work(repo: Path) -> None:
    hook(repo, "session_start.py", {"session_id": "t6"})
    now = int(time.time())
    touch_plan(repo)
    later(repo / "work.txt", "edited after the plan, committed with it\n")
    commit_at(repo, "work and plan", now)
    assert hook(repo, "stop_check.py", {"session_id": "t6"}) == ""
    later(repo / "work.txt", "more work\n")
    commit_at(repo, "more work, plan untouched", now + 60)
    reply = json.loads(hook(repo, "stop_check.py", {"session_id": "t6"}))
    assert reply["decision"] == "block" and "board-keeper" in reply["reason"]


def test_the_start_hook_says_how_often_github_writes_the_board_report() -> None:
    """Juno's S00-P15 review, R2-5: after S00-P16 moved board-report.yml to every 2 hours, session_start.py still said
    the report is "written hourly" (S00-P19)."""
    workflow = (ROOT / ".github" / "workflows" / "board-report.yml").read_text(encoding="utf-8")
    assert 'cron: "17 */2 * * *"' in workflow
    start = (ROOT / "scripts" / "hooks" / "session_start.py").read_text(encoding="utf-8").splitlines()
    above = start[start.index('BOARD_REPORT = ROOT / "planning" / "BOARD_REPORT.md"') - 1]
    assert above.startswith("# Written by .github/workflows/board-report.yml every 2 hours")
    assert not [line for line in start if "hourly" in line]


def test_cloud_run_without_trello_credentials_reads_the_report_file_and_is_not_blocked(repo: Path) -> None:
    (repo / "planning" / "BOARD_REPORT.md").write_text("# Trello board report\n- a comment from the operator\n")
    out = hook(repo, "session_start.py", {"session_id": "c1"}, FAKE_VERIFY_CODE="2", FAKE_REPORT_FAIL="1")
    assert "Skipped: no Trello credentials" in out and "a comment from the operator" in out and "ACTION:" not in out
    touch_plan(repo)
    commit(repo, "plan")
    assert hook(repo, "stop_check.py", {"session_id": "c1"}, FAKE_VERIFY_CODE="2") == ""
