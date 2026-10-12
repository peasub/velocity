"""Tests for the dashboard shell: dashboard/progress.py (stdlib) and a headless run of dashboard/app.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("progress", ROOT / "dashboard" / "progress.py")
pg = importlib.util.module_from_spec(_spec)
sys.modules["progress"] = pg
_spec.loader.exec_module(pg)


def backlog() -> dict:
    return {
        "current_sprints": ["S01"],
        "sprints": [
            {"id": "S01", "name": "One", "detail": "package", "packages": [
                {"id": "S01-P01", "title": "a", "status": "DONE"},
                {"id": "S01-P02", "title": "b", "status": "REVIEW", "notes": [
                    {"date": "2026-10-01", "from": "Claude", "needs_reply": True, "text": "OK?"}]},
                {"id": "S01-P03", "title": "c", "status": "DEFERRED"},
            ]},
            {"id": "S02", "name": "Two", "detail": "package", "packages": [
                {"id": "S02-P01", "title": "d", "status": "DONE", "notes": [
                    {"date": "2026-10-01", "from": "Claude", "needs_reply": True, "text": "OK?"},
                    {"date": "2026-10-02", "from": "You", "text": "ok"}]},
            ]},
            {"id": "S03", "name": "Three", "detail": "epic", "status": "NOT STARTED", "packages": ["x", "y"]},
        ],
        "gates": [{"id": "GATE-B", "title": "B", "due": "2026-11-15", "status": "NOT STARTED"},
                  {"id": "GATE-A", "title": "A", "due": "2026-11-01", "status": "NOT STARTED"},
                  {"id": "GATE-0", "title": "0", "due": "2026-10-01", "status": "DONE"}],
        "decisions": [],
        "session_notes": [{"date": "2026-10-01", "text": "first"}, {"date": "2026-10-02", "text": "second"},
                          {"date": "2026-10-02", "text": "third"}],
    }


def test_counts_exclude_deferred_and_epic_strings() -> None:
    p = pg.summarize(backlog())
    assert p.packages_done == 2
    assert p.packages_total == 3
    assert p.packages_by_status["DEFERRED"] == 1


def test_sprint_rows() -> None:
    rows = {r.id: r for r in pg.summarize(backlog()).sprints}
    assert (rows["S01"].status, rows["S01"].done, rows["S01"].total, rows["S01"].current) == ("IN PROGRESS", 1, 2, True)
    assert rows["S02"].status == "DONE"
    assert (rows["S03"].status, rows["S03"].total) == ("NOT STARTED", 0)


def test_waiting_only_unanswered_questions() -> None:
    assert [w.id for w in pg.summarize(backlog()).waiting] == ["S01-P02"]


def test_gates_open_and_sorted_by_due() -> None:
    assert [g["id"] for g in pg.summarize(backlog()).next_gates] == ["GATE-A", "GATE-B"]


def test_notes_newest_first_same_day_latest_added_first() -> None:
    assert [n["text"] for n in pg.summarize(backlog()).notes] == ["third", "second", "first"]


def test_real_backlog_summarizes() -> None:
    p = pg.summarize(pg.load_backlog())
    assert p.packages_total > 0 and p.sprints


def test_progress_module_never_writes() -> None:
    source = (ROOT / "dashboard" / "progress.py").read_text(encoding="utf-8")
    assert "write_text" not in source and "open(" not in source


def test_app_runs_headless() -> None:
    pytest.importorskip("streamlit")
    pytest.importorskip("velocity_resources.ui")
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=60).run()
    assert not at.exception
    at.radio[0].set_value("Trading").run()
    assert not at.exception
