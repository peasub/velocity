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


def sh(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    (tmp_path / "scripts" / "hooks").mkdir(parents=True)
    for name in ("session_start.py", "stop_check.py"):
        shutil.copy(ROOT / "scripts" / "hooks" / name, tmp_path / "scripts" / "hooks" / name)
    (tmp_path / "planning").mkdir()
    (tmp_path / "planning" / "backlog.json").write_text(json.dumps(
        {"session_notes": [{"date": "2026-10-11", "text": "a note for you"}]}))
    (tmp_path / "SESSION_HANDOFF.md").write_text("# Handoff\n\n## Where things stand\n\n- all good\n")
    (tmp_path / "work.txt").write_text("v1\n")
    sh(tmp_path, "init", "-q")
    sh(tmp_path, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A")
    sh(tmp_path, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")
    return tmp_path


def hook(repo: Path, name: str, payload: dict) -> str:
    out = subprocess.run([sys.executable, str(repo / "scripts" / "hooks" / name)],
                         input=json.dumps(payload), capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return out.stdout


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
