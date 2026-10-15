"""Tests for the dashboard shell (S04-P07): dashboard/build_progress.py (stdlib), its parity with
the Trello board's rules, .streamlit/config.toml, and a guarded headless run of dashboard/app.py."""

from __future__ import annotations

import builtins
import importlib
import importlib.util
import io
import os
import socket
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


pg = _load("build_progress", ROOT / "dashboard" / "build_progress.py")
ts = _load("trello_sync", ROOT / "scripts" / "trello_sync.py")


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
                {"id": "S02-P02", "title": "e", "status": "DEFERRED"},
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


# --------------------------------------------------------------------- read-only guards


def _is_write(mode: object) -> bool:
    return any(c in str(mode) for c in "wax+")


@pytest.fixture
def no_side_effects(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any file write or network connection during the test raises instead of happening."""
    real_open, real_os_open = builtins.open, os.open

    def guarded_open(file, mode="r", *args, **kwargs):
        if _is_write(mode):
            raise AssertionError(f"dashboard wrote a file: {file} ({mode})")
        return real_open(file, mode, *args, **kwargs)

    def guarded_os_open(path, flags, *args, **kwargs):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC):
            raise AssertionError(f"dashboard opened a file for writing: {path}")
        return real_os_open(path, flags, *args, **kwargs)

    def refuse(*args, **kwargs):
        raise AssertionError("dashboard tried to write or to open a network connection")

    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(io, "open", guarded_open)
    monkeypatch.setattr(os, "open", guarded_os_open)
    monkeypatch.setattr(Path, "write_text", refuse)
    monkeypatch.setattr(Path, "write_bytes", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def test_guards_catch_writes(tmp_path: Path, no_side_effects: None) -> None:
    with pytest.raises(AssertionError):
        open(tmp_path / "x", "w")
    with pytest.raises(AssertionError):
        (tmp_path / "x").write_text("x")
    with pytest.raises(AssertionError):
        socket.create_connection(("127.0.0.1", 9))


def test_progress_logic_never_writes(no_side_effects: None) -> None:
    p = pg.summarize(pg.load_backlog())
    assert p.packages_total > 0 and p.sprints


# --------------------------------------------------------------------- build_progress


def test_counts_exclude_deferred_and_epic_strings() -> None:
    p = pg.summarize(backlog())
    assert p.packages_done == 2
    assert p.packages_total == 3
    assert p.packages_by_status["DEFERRED"] == 2


def test_sprint_rows_follow_the_board_rule_for_deferred() -> None:
    rows = {r.id: r for r in pg.summarize(backlog()).sprints}
    assert (rows["S01"].status, rows["S01"].progress, rows["S01"].current) == ("IN PROGRESS", "1/3 done", True)
    # Only DEFERRED left: the sprint is done, as the packages-done total already counts it (S00-P11 review).
    assert (rows["S02"].status, rows["S02"].done, rows["S02"].total) == ("DONE", 1, 2)
    assert (rows["S03"].status, rows["S03"].total, rows["S03"].epic) == ("NOT STARTED", 0, True)


def test_headline_names_the_unplanned_sprints() -> None:
    assert pg.summarize(backlog()).headline == "2/3 planned packages done; 1 of 3 sprints not yet planned"
    planned_only = backlog()
    planned_only["sprints"] = planned_only["sprints"][:2]
    assert pg.summarize(planned_only).headline == "2/3 planned packages done"


def test_waiting_only_unanswered_questions() -> None:
    assert [w.id for w in pg.summarize(backlog()).waiting] == ["S01-P02"]


def test_gates_open_and_sorted_by_due() -> None:
    assert [g["id"] for g in pg.summarize(backlog()).next_gates] == ["GATE-A", "GATE-B"]


def test_notes_newest_first_same_day_latest_added_first() -> None:
    assert [n["text"] for n in pg.summarize(backlog()).notes] == ["third", "second", "first"]


def test_breakthroughs_newest_first_with_the_members_name() -> None:
    """Juno's S00-P14 review, nit 8: the operator dashboard shows the Breakthroughs list too, as the board does."""
    data = backlog()
    data["team"] = {"members": [{"id": "quinn", "name": "Quinn"}], "log": []}
    data["breakthroughs"] = [{"date": f"2026-10-0{i}", "by": "quinn" if i % 2 else "ghost", "label": "PROVEN",
                              "meaning": f"M{i}.", "finding": f"F{i}.", "source": "AGENTS.md:1"} for i in range(1, 8)]
    data["breakthroughs"].append({**data["breakthroughs"][-1], "finding": "Same day, added later."})
    shown = pg.summarize(data).breakthroughs
    assert [(b["date"], b["name"], b["text"]) for b in shown] == [
        ("2026-10-07", "Quinn", "M7. (PROVEN: Same day, added later. Source: `AGENTS.md:1`)"),
        ("2026-10-07", "Quinn", "M7. (PROVEN: F7. Source: `AGENTS.md:1`)"),
        ("2026-10-06", "ghost", "M6. (PROVEN: F6. Source: `AGENTS.md:1`)"),
        ("2026-10-05", "Quinn", "M5. (PROVEN: F5. Source: `AGENTS.md:1`)"),
        ("2026-10-04", "ghost", "M4. (PROVEN: F4. Source: `AGENTS.md:1`)")]
    assert [b["text"] for b in shown] == \
        [ts.breakthrough_text(b) for b in ts.newest_first(data["breakthroughs"])][:5]  # the board's order and text
    assert pg.summarize(backlog()).breakthroughs == []


def test_parity_with_trello_board_on_every_sprint() -> None:
    real = pg.load_backlog()
    rows = pg.summarize(real).sprints
    assert [r.id for r in rows] == [s["id"] for s in real["sprints"]]
    for row, sprint in zip(rows, real["sprints"]):
        assert (row.status, row.progress) == ts.sprint_status(sprint), sprint["id"]
        if not row.epic:
            assert row.progress == f"{row.done}/{row.total} done", sprint["id"]


def test_parity_with_trello_board_on_waiting() -> None:
    real = pg.load_backlog()
    expected = [e["id"] for e in pg.entries(real) if ts.open_question(e)]
    assert [w.id for w in pg.summarize(real).waiting] == expected


# --------------------------------------------------------------------- Streamlit config


def test_streamlit_config_is_local_and_silent() -> None:
    path = ROOT / ".streamlit" / "config.toml"
    config = tomllib.loads(path.read_text(encoding="utf-8"))
    assert config["browser"]["gatherUsageStats"] is False
    assert config["server"]["address"] == "127.0.0.1"
    assert config["server"]["headless"] is True


# --------------------------------------------------------------------- headless app


def _require(module: str):
    """Import or fail. Only a job that sets VELOCITY_ALLOW_NO_STREAMLIT (no UI stack) may skip."""
    try:
        return importlib.import_module(module)
    except ImportError:
        if os.environ.get("VELOCITY_ALLOW_NO_STREAMLIT"):
            pytest.skip(f"{module} not installed and VELOCITY_ALLOW_NO_STREAMLIT is set")
        raise


def test_app_runs_headless_read_only_and_honest(no_side_effects: None) -> None:
    _require("streamlit")
    _require("velocity_resources.ui")
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=60).run()
    assert not at.exception
    hero = next(m.value for m in at.markdown if "class='hero'" in m.value)
    p = pg.summarize(pg.load_backlog())
    assert p.headline in hero
    assert f"Waiting on you: {len(p.waiting)}" in hero
    if p.sprints_unplanned:
        assert "sprints not yet planned" in hero
    # No mode or broker source exists yet, so the page fails closed and claims no state.
    assert "UNKNOWN" in hero and "not checked by this page" in hero
    claims = hero.replace("LIVE is never the default", "")
    for word in ("LIVE", "DEV", "PAPER", "connected", "approved"):
        assert word not in claims, word

    pm = pg.pm_report(pg.load_backlog())
    page = "\n".join(m.value for m in at.markdown)
    assert "Project manager&#x27;s report" in page or "Project manager's report" in page
    assert f"{pm.sprints_done} of {pm.sprints_total}" in page and "Finished steps per member" in page

    for b in p.breakthroughs:  # S00-P15: the Breakthroughs list, as on the board
        assert f"**{b['date']}** · {b['name']} · {b['text']}" in page.replace("\\$", "$")

    at.radio[0].set_value("Trading").run()
    assert not at.exception


def test_pm_report_matches_the_dashboard_summary() -> None:
    """S00-P11: the project manager's report uses the same counts as the dashboard headline."""
    data = backlog()
    data["team"] = {"members": [{"id": "kai", "name": "Kai"}, {"id": "vera", "name": "Vera"}],
                    "log": [{"by": "kai"}, {"by": "kai"}, {"by": "ghost"}]}
    data["sprints"][0]["packages"][2]["status"] = "BLOCKED"
    r = pg.pm_report(data)
    p = pg.summarize(data)
    assert (r.packages_done, r.packages_total) == (p.packages_done, p.packages_total) == (2, 4)
    assert (r.sprints_done, r.sprints_total) == (1, 3)  # S02: one DONE, one DEFERRED
    assert r.activity == (("Kai", 2), ("Vera", 0))
    assert [i.id for i in r.blocked] == ["S01-P03"] and r.blocked[0].owner == "no owner yet"
    assert [i.id for i in r.waiting] == [w.id for w in p.waiting]


# --------------------------------------------------------------------- Desktop launcher

LAUNCHER = ROOT / "scripts" / "velocity_dashboard.command"


def test_launcher_is_local_silent_and_read_only() -> None:
    """The double-click launcher (S04-P07 follow-up review, must-fix 1 and should-fix 2-3)."""
    import re
    import shutil
    import stat
    import subprocess

    text = LAUNCHER.read_text(encoding="utf-8")
    assert LAUNCHER.stat().st_mode & stat.S_IXUSR
    for flag in ("--server.showEmailPrompt false", "--server.address 127.0.0.1",
                 "--browser.gatherUsageStats false"):
        assert flag in text, flag
    assert "0.0.0.0" not in text
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    # A read-only double-click must not change the repo (a "git clone" hint in a message is fine).
    assert not re.search(r"^\s*(exec\s+)?git\s", code, re.M), "launcher runs git"
    assert not re.search(r"git\s+(pull|fetch|merge|checkout|reset|commit|push)", text)
    bash = shutil.which("bash")
    if bash:
        assert subprocess.run([bash, "-n", str(LAUNCHER)], check=False).returncode == 0


@pytest.mark.parametrize("make_repo", [False, True])
def test_launcher_explains_a_missing_repo_or_venv(tmp_path: Path, make_repo: bool) -> None:
    """Missing folder or .venv: a plain-English message and a fix, then it waits (must-fix 2)."""
    import shutil
    import subprocess

    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash not available")
    repo = tmp_path / "velocity"
    if make_repo:
        repo.mkdir()
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path), "VELOCITY_REPO": str(repo)}
    out = subprocess.run([bash, str(LAUNCHER)], env=env, input="\n", capture_output=True,
                         text=True, timeout=30, check=False)
    assert out.returncode == 1
    expected = ".venv" if make_repo else "folder is missing"
    assert "cannot start" in out.stdout and expected in out.stdout and "To fix it:" in out.stdout
    assert "Press Return" in out.stdout
    assert not (tmp_path / ".streamlit").exists()
