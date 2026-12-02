"""Tests for the dashboard shell (S04-P07): dashboard/build_progress.py (stdlib), its parity with
the Trello board's rules, the build picture (S04-P11, dashboard/build_picture.py), .streamlit/config.toml,
and a guarded headless run of dashboard/app.py."""

from __future__ import annotations

import builtins
import html
import importlib
import importlib.util
import io
import os
import re
import socket
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GO = {"result": "GO", "date": "2026-10-01", "by": "juno", "source": "AGENTS.md"}  # a gate's recorded GO (S00-P25)


def _load(name: str, path: Path):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


pg = _load("build_progress", ROOT / "dashboard" / "build_progress.py")
pic = _load("build_picture", ROOT / "dashboard" / "build_picture.py")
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
                  {"id": "GATE-0", "title": "0", "due": "2026-10-01", "status": "DONE", "verdict": GO}],
        "decisions": [],
        "session_notes": [{"date": "2026-10-01", "text": "first"}, {"date": "2026-10-02", "text": "second"},
                          {"date": "2026-10-02", "text": "third"}],
    }


# --------------------------------------------------------------------- read-only guards


def _is_write(mode: object) -> bool:
    return any(c in str(mode) for c in "wax+")


def _is_bytecode(path: object) -> bool:
    """Python's own cache writes (S15-P01, Juno S12-P01 round 2 S-R2-6): a .pyc file (or .pyc.<digits> temp name)."""
    try:
        parts = os.fspath(path)
    except TypeError:
        return False
    text = os.fsdecode(parts)
    return re.search(r"\.pyc(\.\d+)?$", Path(text).name) is not None


@pytest.fixture
def no_side_effects(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any file write or network connection during the test raises instead of happening."""
    real_open, real_os_open = builtins.open, os.open

    def guarded_open(file, mode="r", *args, **kwargs):
        if _is_write(mode) and not _is_bytecode(file):
            raise AssertionError(f"dashboard wrote a file: {file} ({mode})")
        return real_open(file, mode, *args, **kwargs)

    def guarded_os_open(path, flags, *args, **kwargs):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC) and not _is_bytecode(path):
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


def test_guards_allow_only_bytecode_writes(tmp_path: Path, no_side_effects: None) -> None:
    """Python's cache files pass; any other file, including one named like a cache dir's neighbour, still fails."""
    with pytest.raises(AssertionError):
        open(tmp_path / "pycache.txt", "w")
    with pytest.raises(AssertionError):
        open(tmp_path / "data.pyc.txt", "wb")
    with pytest.raises(AssertionError):
        os.open(tmp_path / "notes.py", os.O_WRONLY | os.O_CREAT)
    assert _is_bytecode(tmp_path / "__pycache__" / "m.cpython-312.pyc")
    assert _is_bytecode(tmp_path / "m.pyc")
    assert _is_bytecode(tmp_path / "__pycache__" / "m.cpython-312.pyc.1234")
    assert not _is_bytecode(tmp_path / "m.py")
    assert not _is_bytecode(tmp_path / "pycache.txt")
    assert not _is_bytecode(tmp_path / "__pycache__" / "x.txt")
    with pytest.raises(AssertionError):
        open(tmp_path / "__pycache__" / "x.txt", "w")
    (tmp_path / "__pycache__").mkdir()
    with open(tmp_path / "__pycache__" / "m.cpython-312.pyc", "wb") as handle:  # a real bytecode write passes
        handle.write(b"")


def test_guards_catch_writes(tmp_path: Path, no_side_effects: None) -> None:
    with pytest.raises(AssertionError):
        open(tmp_path / "x", "w")
    with pytest.raises(AssertionError):
        (tmp_path / "x").write_text("x")
    with pytest.raises(AssertionError):
        socket.create_connection(("127.0.0.1", 9))


def test_progress_logic_never_writes(ui: object, no_side_effects: None) -> None:  # ui first: before the guard
    real = pg.load_backlog()
    p = pg.summarize(real)
    assert p.packages_total > 0 and p.sprints
    markup = pic.picture_html(pic.build_picture(p.sprints, real["stages"], real["gates"]))
    assert markup.count('<div class="vp-piece') == len(p.sprints)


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
    # The share the sprint bars and the build picture show (S04-P11): DONE out of planned, DEFERRED left out, so the
    # DONE sprint reads 100, not 50.
    assert [(r.deferred, r.planned, r.percent) for r in rows.values()] == [(1, 2, 50), (1, 1, 100), (0, 0, 0)]
    assert [r.counts for r in rows.values()] == ["1/3 done (1 deferred)", "1/2 done (1 deferred)", "not yet planned"]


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
        ("2026-10-07", "Quinn", "PROVEN: M7. (Same day, added later. Source: `AGENTS.md:1`)"),
        ("2026-10-07", "Quinn", "PROVEN: M7. (F7. Source: `AGENTS.md:1`)"),
        ("2026-10-06", "ghost", "PROVEN: M6. (F6. Source: `AGENTS.md:1`)"),
        ("2026-10-05", "Quinn", "PROVEN: M5. (F5. Source: `AGENTS.md:1`)"),
        ("2026-10-04", "ghost", "PROVEN: M4. (F4. Source: `AGENTS.md:1`)")]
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


# --------------------------------------------------------------------- build picture (S04-P11)


@pytest.fixture
def ui():
    """The dashboard's UI kit (velocity_resources.ui), whose palette the picture's drawing needs; loaded, and the
    stylesheet built, before any write guard is on. Building the pieces needs the standard library only."""
    kit = _require("velocity_resources.ui")
    pic.stylesheet()
    return kit


def staged_backlog() -> dict:
    """backlog() with build stages and their gates, plus every state the board can give a sprint: an epic DONE, in
    REVIEW or BLOCKED, and a sprint under way with nothing done yet (Juno's S04-P11 review, S2)."""
    data = backlog()
    data["stages"] = {"2": "2 Research engine", "1": "1 Foundation"}  # out of order on purpose
    for sprint, stage in zip(data["sprints"], ("1", "1", "2")):
        sprint["stage"] = stage
    data["sprints"] += [
        {"id": "S04", "name": "Four", "stage": "2", "detail": "package", "packages": [
            {"id": "S04-P01", "title": "f", "status": "NOT STARTED"},
            {"id": "S04-P02", "title": "g", "status": "BLOCKED"}]},
        {"id": "S05", "name": "Five", "stage": "2", "detail": "package", "packages": [
            {"id": "S05-P01", "title": "h", "status": "DEFERRED"}]},
        {"id": "S06", "name": "Six", "stage": "2", "detail": "epic", "status": "BLOCKED", "packages": ["z"]},
        {"id": "S07", "name": "Seven", "stage": "1", "detail": "package", "packages": [
            {"id": f"S07-P0{i}", "title": "i", "status": s}
            for i, s in enumerate(("DONE", "DONE", "IN PROGRESS"), 1)]},
        {"id": "S08", "name": "Eight", "stage": "1", "detail": "package", "packages": [
            {"id": "S08-P01", "title": "j", "status": "DONE"},
            {"id": "S08-P02", "title": "k", "status": "BLOCKED"}]},
        {"id": "S09", "name": "Nine", "stage": "2", "detail": "epic", "status": "DONE", "packages": ["w"]},
        {"id": "S10", "name": "Ten", "stage": "2", "detail": "epic", "status": "REVIEW", "packages": ["v"]},
        {"id": "S11", "name": "Eleven", "stage": "1", "detail": "package", "packages": [  # as S12 on 2026-10-22
            {"id": "S11-P01", "title": "l", "status": "REVIEW"},
            {"id": "S11-P02", "title": "m", "status": "NOT STARTED"}]},
    ]
    data["gates"] = [  # Gate 0 is due first but listed last; only a gate DONE with its GO is passed
        {"id": "GATE-A", "title": "Gate A: discovery complete", "stage": "1", "due": "2026-11-01",
         "status": "IN PROGRESS"},
        {"id": "GATE-B", "title": "Gate B: backtest trustworthy", "stage": "2", "due": "2026-11-15",
         "status": "REVIEW"},
        {"id": "GATE-0", "title": "Gate 0: set up", "stage": "1", "due": "2026-10-01", "status": "DONE",
         "verdict": GO},
    ]
    return data


def _picture(data: dict):
    return pic.build_picture(pg.summarize(data).sprints, data["stages"], data.get("gates", []))


def _gate_line(gate: dict, done: frozenset[str] = frozenset()) -> str:
    """A gate's line as the page builds it: its name by ``gate_name``, passed only when DONE with its GO
    (``gate_passed``; ``done``: the DONE sprint ids). The two real-backlog checks share it, so they cannot drift from
    the page or from each other (Juno's round 2, R2-2)."""
    return f"{pic.gate_name(gate)}: {'passed' if pg.gate_passed(gate, done) else 'not passed'}"


def _gate_span(gate: dict, done: frozenset[str] = frozenset()) -> str:
    """A gate's pill as the page draws it: its line, in the done colours when passed (S04-P12)."""
    passed = " vp-pass" if pg.gate_passed(gate, done) else ""
    return f'<span class="vp-gate{passed}">{pic._esc(_gate_line(gate, done))}</span>'


def test_picture_pieces_follow_the_board_status() -> None:
    picture = _picture(staged_backlog())
    assert [(s.key, s.name, [x.sprint for x in s.pieces]) for s in picture.stages] == [
        ("1", "1 Foundation", ["S01", "S02", "S07", "S08", "S11"]),
        ("2", "2 Research engine", ["S03", "S04", "S05", "S06", "S09", "S10"])]
    assert {x.sprint: (x.look, x.percent, x.caption, x.blocked) for x in picture.pieces} == {
        "S01": (pic.PART, 50, "50% · in progress", False),  # 1 of the 2 planned: the DEFERRED one is left out
        "S02": (pic.FILLED, 100, "100% · done", False),  # DONE on the board, though 1 of its 2 packages is DEFERRED
        "S07": (pic.PART, 66, "66% · in progress", False),  # 2 of 3, rounded down: never more than is done
        "S08": (pic.PART, 50, "50% · 1 blocked", True),  # under way, with a blocked package: it shows
        "S11": (pic.PART, 0, "0% · in progress", False),  # under way, nothing done yet: part-filled, with no fill
        "S03": (pic.OUTLINED, 0, "0% · not started", False),  # an epic, not split into packages yet
        "S04": (pic.OUTLINED, 0, "0% · 1 blocked", True),
        "S05": (pic.OUTLINED, 0, "0% · deferred", False),
        "S06": (pic.OUTLINED, 0, "0% · blocked", True),
        "S09": (pic.FILLED, 100, "100% · done", False),  # an epic DONE: full, with no packages to count
        "S10": (pic.PART, 0, "0% · review", False),  # an epic in REVIEW is under way, not "not started"
    }
    titles = {x.sprint: x.title for x in picture.pieces}  # the Sprints list's own words (SprintRow.counts)
    assert titles["S01"] == "S01 · One: IN PROGRESS, 1/3 done (1 deferred)"
    assert titles["S03"] == "S03 · Three: NOT STARTED, not yet planned"
    assert (picture.count(pic.FILLED), picture.count(pic.PART), picture.count(pic.OUTLINED)) == (2, 5, 4)
    assert [s.done for s in picture.stages] == [1, 1]
    # Each stage's gates, by due date, in its column (Juno's review, S1, and round 2, R2-4).
    assert [[g.line for g in s.gates] for s in picture.stages] == [
        ["Gate 0: passed", "Gate A: not passed"], ["Gate B: not passed"]]


@pytest.mark.parametrize("real", [False, True], ids=["fixture", "real backlog"])
def test_picture_numbers_are_the_progress_numbers(real: bool) -> None:
    """One rule: each piece shows its sprint's share of planned packages done, and the pieces add up to the
    headline and the PM report."""
    data = pg.load_backlog() if real else staged_backlog()
    p = pg.summarize(data)
    rows = {r.id: r for r in p.sprints}
    picture = pic.build_picture(p.sprints, data["stages"])
    for piece in picture.pieces:
        row = rows[piece.sprint]
        assert 0 <= piece.percent <= 100 and piece.percent == row.percent, piece.sprint
        if row.planned:  # DONE packages out of the planned ones, rounded down
            assert piece.percent <= 100 * row.done / row.planned < piece.percent + 1, piece.sprint
        else:  # an epic, or nothing planned
            assert piece.percent == (100 if row.status == "DONE" else 0), piece.sprint
        assert (piece.percent == 100) == (row.status == "DONE") == (piece.look == pic.FILLED), piece.sprint
        assert (piece.look == pic.PART) == (row.status in ("IN PROGRESS", "REVIEW")), piece.sprint
        assert piece.blocked == (row.blocked > 0 or row.status == "BLOCKED"), piece.sprint
    assert sum(rows[x.sprint].done for x in picture.pieces) == p.packages_done
    assert sum(rows[x.sprint].planned for x in picture.pieces) == p.packages_total
    assert picture.count(pic.FILLED) == pg.pm_report(data).sprints_done


def test_every_sprint_in_the_plan_is_exactly_one_piece() -> None:
    real = pg.load_backlog()
    picture = _picture(real)
    ids = [x.sprint for x in picture.pieces]
    assert sorted(ids) == sorted(s["id"] for s in real["sprints"]) and len(set(ids)) == len(ids)
    stage_of = {s["id"]: str(s["stage"]) for s in real["sprints"]}
    order = [s["id"] for s in real["sprints"]]
    for stage in picture.stages:  # stages in build order; inside one, the plan's order
        assert stage.name == real["stages"][stage.key]
        assert all(stage_of[x.sprint] == stage.key for x in stage.pieces)
        assert [x.sprint for x in stage.pieces] == sorted((x.sprint for x in stage.pieces), key=order.index)
    keys = [stage.key for stage in picture.stages]
    assert keys == sorted(keys, key=int)
    labels = [x.label for x in picture.pieces]
    assert len(set(labels)) == len(labels) and all(0 < len(x) <= pic.MAX_LABEL for x in labels)


# Each piece name, with the plan's name for the sprint it was written for (2026-10-22). A sprint added or renamed in
# the plan fails the test below until someone re-reads its piece name in dashboard/build_picture.py and updates both
# (Juno's S04-P11 review, S3). A sprint re-scoped under its old name passes it (round 2, R2-5).
NAMED_FOR = {
    "S00": ("Project setup", "Environment discovery & project setup"),
    "S01": ("V1 lessons", "V1 forensic audit (formal documents)"),
    "S02": ("SI2601 audit", "SI2601 research archive audit"),
    "S03": ("Requirements", "Requirements"),
    "S04": ("Architecture", "Architecture"),
    "S05": ("Market data", "Data foundation"),
    "S06": ("Research input", "SI2601 contract and weekly archive"),
    "S07": ("Backtest engine", "Backtest engine"),
    "S08": ("Edge test", "Edge test: does the Orchestrator's logic beat simple controls?"),
    "S09": ("Feature engine", "Feature engine"),
    "S10": ("Locked rules", "Rule locking and model governance"),
    "S11": ("Orchestrator", "Orchestrator"),
    "S12": ("Risk engine", "Portfolio and independent risk"),
    "S13": ("IBKR broker link", "IBKR adapter (live account, read-only first)"),
    "S14": ("Reconciliation", "Reconciliation and recovery"),
    "S15": ("Dashboard", "Operator dashboard"),
    "S16": ("Test-dollar run", "Small-dollar live test (replaces shadow)"),
    "S17": ("Paper trading", "Paper trading on IBKR's paper account"),
    "S18": ("Operations", "Hardening and operations"),
    "S19": ("Readiness review", "Live-readiness review"),
    "S20": ("Scale-up", "Scale up beyond test dollars"),
}


def test_every_sprint_in_the_plan_has_the_piece_name_written_for_it() -> None:
    """Task 1: each sprint of the plan is a named piece of the system. Juno's S04-P11 review, S3: the test pinned S00
    to S20 by range, so with S21 added and S12 renamed every test passed, while S21 fell back to its own name and
    S12 kept a name written for another scope. The names are now checked against the plan's sprint ids, and each is
    pinned to the sprint name it was written for."""
    plan = {s["id"]: s["name"] for s in pg.load_backlog()["sprints"]}
    assert sorted(pic.PIECE_NAMES) == sorted(plan) == sorted(NAMED_FOR), \
        "a sprint was added to or removed from the plan: name its piece in PIECE_NAMES and pin it in NAMED_FOR"
    for sid, name in plan.items():
        assert (pic.PIECE_NAMES[sid], name) == NAMED_FOR[sid], (
            f"{sid}: the plan calls it {name!r} and its piece {pic.PIECE_NAMES[sid]!r}, a name written for "
            f"{NAMED_FOR[sid][1]!r}: re-read the piece name in dashboard/build_picture.py, then update both")
    names = list(pic.PIECE_NAMES.values())
    assert len(set(names)) == len(names) and all(0 < len(n) <= pic.MAX_LABEL for n in names)
    assert all(pic.corner_id(sid) == sid for sid in plan)  # every sprint id fits a piece's corner whole


@pytest.mark.usefixtures("ui")
def test_each_stage_says_whether_its_gates_are_passed() -> None:
    """Juno's S04-P11 review, S1: the Edge test piece read "80% · in progress", mostly green, while every gate was
    open, the go/no-go Gate D included. A filled piece means finished packages, not good results or a passed gate, so
    each stage's column ends with the plan's gates for that stage, saying whether they are passed. Only a gate DONE
    with its GO is (S00-P25; Juno's S00-P25 review, F4)."""
    title = "Gate D: GO / NO-GO, does the logic beat simple controls?"
    assert pic.gate_name({"id": "GATE-D", "title": title}) == "Gate D"  # as the title opens on the board
    assert pic.gate_name({"id": "GATE-K", "title": " Launch\n review "}) == "Launch review"  # no colon: the title
    assert pic.gate_name({"id": "GATE-K", "title": "A gate title with no colon and too long"}) == "A gate title with…"
    assert pic.gate_name({"id": "GATE-K", "title": ""}) == "GATE-K" and pic.gate_name({}) == "Gate"
    data = staged_backlog()
    data["gates"][0]["verdict"] = GO  # Gate A's GO, so its status alone decides below
    for status in pg.STATUSES:
        data["gates"][0]["status"] = status  # Gate A's
        assert [g.line for g in _picture(data).stages[0].gates] == [
            "Gate 0: passed", f"Gate A: {'passed' if status == 'DONE' else 'not passed'}"], status
    data["gates"][0]["status"] = "DONE"  # the loop left it DEFERRED; DONE, so only the missing GO decides (R2-2)
    del data["gates"][0]["verdict"]  # DONE with no GO recorded is not passed, on the page as in --check
    assert [g.line for g in _picture(data).stages[0].gates] == ["Gate 0: passed", "Gate A: not passed"]
    assert "GATE-A" in [g["id"] for g in pg.summarize(data).next_gates]  # still among the open gates
    # The word "passed" is honest because a gate is DONE only when it is passed, the rule docs/TEAM.md states beside
    # the Definition of Done; a NO-GO stays BLOCKED (Juno's round 2, R2-1).
    team = (ROOT / "docs" / "TEAM.md").read_text(encoding="utf-8")
    assert "a gate's status is DONE only when it is passed" in team and "a NO-GO stays BLOCKED" in team
    # No gate is dropped: one whose stage has no sprint yet, or that names no stage, still shows (Kai's code review).
    data = staged_backlog()
    data["stages"]["3"] = "3 Edge test"
    data["gates"] += [{"id": "GATE-D", "title": title, "stage": "3", "status": "NOT STARTED"},
                      {"id": "GATE-X", "title": "Gate X: no stage", "status": "NOT STARTED"}]
    picture = _picture(data)
    assert [(s.key, s.name, len(s.pieces), [g.line for g in s.gates]) for s in picture.stages] == [
        ("1", "1 Foundation", 5, ["Gate 0: passed", "Gate A: not passed"]),
        ("2", "2 Research engine", 6, ["Gate B: not passed"]),
        ("3", "3 Edge test", 0, ["Gate D: not passed"]), ("", "Stage ?", 0, ["Gate X: not passed"])]
    markup = pic.picture_html(picture)
    assert ('<b>3 Edge test</b><span>no sprint yet</span></div><div class="vp-gates"><span class="vp-gate">Gate D: not '
            'passed</span></div></div>') in markup
    del data["gates"][-2:]  # and a stage with neither a sprint nor a gate is still left out
    assert [s.key for s in _picture(data).stages] == ["1", "2"]
    real = pg.load_backlog()
    picture = _picture(real)
    expected: dict[str, list[str]] = {stage.key: [] for stage in picture.stages}
    for gate in pg.by_due(real["gates"]):  # each once, under its own stage, in the page's order
        expected.setdefault(str(gate["stage"]), []).append(_gate_line(gate, pg.done_sprints(real["sprints"])))
    assert {stage.key: [g.line for g in stage.gates] for stage in picture.stages} == expected


def test_a_stages_gates_come_by_due_date_as_next_gates_lists_them() -> None:
    """Juno's S04-P11 review, round 2, R2-4: stage 5 listed its gates in plan order, G, H, I, as if the $300 test
    (Gate H, due 2027-06-27) came before paper trading (Gate I, due 2027-04-18). A stage's gates come by due date now,
    as "Next gates" lists them: gates due the same day in plan order, and one with no date last."""
    data = staged_backlog()
    data["gates"] = [{"id": f"GATE-{x}", "title": f"Gate {x}: t", "stage": "1", "due": due, "status": "NOT STARTED"}
                     for x, due in (("G", "2027-03-21"), ("H", "2027-06-27"), ("N", ""), ("I", "2027-04-18"),
                                    ("E", "2027-03-21"))]
    assert [g.name for g in _picture(data).stages[0].gates] == ["Gate G", "Gate E", "Gate I", "Gate H", "Gate N"]
    assert [g["id"] for g in pg.summarize(data, gates=5).next_gates] == [
        "GATE-G", "GATE-E", "GATE-I", "GATE-H", "GATE-N"]


def test_notes_that_are_not_a_list_neither_crash_the_page_nor_pass_a_gate() -> None:
    """Juno's S00-P25 review, round 2, R2-5: "notes": null crashed the page with a TypeError, on Gate D or J DONE with
    the operator's GO (``operator_go_problem``) and on any entry (``open_question``, the "Waiting on you" list). Round 3,
    R3-1: such an entry is held, not read as "no question": it shows under "Waiting on you" until the plan is fixed
    (--check names the notes)."""
    data = staged_backlog()
    data["gates"].append({"id": "GATE-D", "title": "Gate D: GO / NO-GO", "stage": "2", "due": "2027-01-24",
                          "status": "DONE", "verdict": dict(GO, by="operator"), "notes": None})
    data["sprints"][0]["packages"][0]["notes"] = None  # a package's too: "Waiting on you" reads every entry's notes
    progress = pg.summarize(data, gates=5)
    assert [g["id"] for g in progress.next_gates] == ["GATE-A", "GATE-B", "GATE-D"]  # Gate D is not passed
    assert [w.id for w in progress.waiting] == ["S01-P01", "S01-P02", "GATE-D"]  # the two with notes null are held
    assert [w.asked for w in progress.waiting][0] == "?" and "not a list" in progress.waiting[0].text
    assert [g.line for g in _picture(data).stages[1].gates] == ["Gate B: not passed", "Gate D: not passed"]
    data["sprints"][0]["packages"][0]["notes"] = ["x", None, 3]  # a list with no object in it: nothing to read
    assert [w.id for w in pg.summarize(data, gates=5).waiting] == ["S01-P02", "GATE-D"]


def gate_j_backlog(**s16: object) -> dict:
    """staged_backlog() plus S16, the test-dollar run (an epic, planned to end 2027-06-27), and Gate J DONE with the
    operator's GO dated 2026-10-20 and the words that go with it. ``s16`` changes S16."""
    data = staged_backlog()
    data["sprints"].append({"id": "S16", "name": "Small-dollar live test", "stage": "2", "detail": "epic",
                            "status": "NOT STARTED", "end": "2027-06-27", "packages": ["x"], **s16})
    data["gates"].append({
        "id": "GATE-J", "title": "Gate J: beyond the test cap", "stage": "2", "due": "2027-06-27", "status": "DONE",
        "verdict": dict(GO, by="operator", date="2026-10-20"), "notes": [
            {"date": "2026-10-19", "from": "Claude", "by": "nova", "needs_reply": True, "text": "Do you say GO?"},
            {"date": "2026-10-20", "from": "You", "text": "go"}]})
    return data


def test_gate_j_is_passed_on_the_page_only_after_s16_ended() -> None:
    """Juno's S00-P25 round 3, R3-2 (mutants N17 and N18): the open-gates list and the picture counted every sprint as
    DONE, and only --check and the queue were tested for Gate J's S16 condition. Gate J DONE with the operator's GO but
    S16 NOT STARTED reads "not passed" on both and stays among the next gates. Round 2, R2-1c: with S16 DONE the GO
    must also be dated on or after the day S16 ended, its recorded `finished`; the planned end does not stand in for it
    (S08-P11 review, F2)."""
    def view(**s16: object) -> tuple[bool, str]:
        data = gate_j_backlog(**s16)
        in_open_gates = "GATE-J" in [g["id"] for g in pg.summarize(data, gates=20).next_gates]
        line = next(g.line for stage in _picture(data).stages for g in stage.gates if g.line.startswith("Gate J"))
        return in_open_gates, line

    assert view() == (True, "Gate J: not passed")  # S16 NOT STARTED
    assert view(status="IN PROGRESS") == (True, "Gate J: not passed")
    assert view(status="DONE") == (True, "Gate J: not passed")  # DONE, but it was planned to end after the GO
    assert view(status="DONE", finished="2026-10-21") == (True, "Gate J: not passed")  # it ended after the GO
    assert view(status="DONE", finished="2026-10-20") == (False, "Gate J: passed")
    assert view(status="DONE", finished="2026-10-19") == (False, "Gate J: passed")
    assert view(status="DONE", finished="soon") == (True, "Gate J: not passed")  # not a day: fails closed
    # Only a DONE sprint counts: planned to end before the GO but not run, S16 passes nothing (mutants N17, N18).
    for status in ("NOT STARTED", "IN PROGRESS", "REVIEW", "BLOCKED", "DEFERRED"):
        assert view(status=status, end="2026-10-01", blocked_reason="r") == (True, "Gate J: not passed"), status
    assert view(status="DONE", end="2026-10-01") == (True, "Gate J: not passed")  # DONE, no finished day: refused (F2)
    assert view(status="DONE", end="2026-10-01", finished="2026-10-20") == (False, "Gate J: passed")


def test_a_new_sprint_or_stage_still_gets_its_piece() -> None:
    assert pic.piece_label("S05", "Data foundation") == "Market data"
    assert pic.piece_label("S99", " Options \n pilot ") == "Options pilot"
    edge = "Edge test: does the Orchestrator's logic beat simple controls?"
    assert pic.piece_label("S99", edge) == "Edge test: does…"
    assert pic.piece_label("S99", "Small-dollar live test (replaces shadow)") == "Small-dollar live…"  # whole word
    assert pic.piece_label("S99", "Supercalifragilisticexpialidocious") == "Supercalifragilis…"
    assert pic.piece_label("S99", "") == "S99"
    for name in ("x" * 40, "a " * 30, "abcdefgh ijklmnopq rest", edge):
        assert len(pic.piece_label("S99", name)) <= pic.MAX_LABEL
    # The id in a piece's corner, as the board and the Sprints list name the sprint; a long one never reaches the
    # caption beside it.
    assert (pic.corner_id("S05"), pic.corner_id("S100"), pic.corner_id("S1000"), pic.corner_id("")) == \
        ("S05", "S100", "S10…", "")
    data = staged_backlog()
    data["stages"]["10"] = "10 Later"  # by number: after 2, not before it
    data["sprints"][0]["stage"] = "10"
    data["sprints"][2]["stage"] = "9"  # a stage the plan does not name
    del data["sprints"][1]["stage"]  # and no stage at all
    picture = _picture(data)
    assert [(s.key, s.name) for s in picture.stages] == [
        ("1", "1 Foundation"), ("2", "2 Research engine"), ("10", "10 Later"), ("", "Stage ?"), ("9", "Stage 9")]
    assert sorted(x.sprint for x in picture.pieces) == sorted(s["id"] for s in data["sprints"])


@pytest.mark.usefixtures("ui")
def test_picture_html_draws_each_piece_its_way() -> None:
    picture = _picture(staged_backlog())
    markup = pic.picture_html(picture)
    assert "\n" not in markup and markup.startswith("<style>")  # one line: markdown ends an HTML block at a line end
    drawn = iter(re.findall(r'<div class="vp-piece .*?</div>', markup))
    for stage in picture.stages:
        for i, piece in enumerate(stage.pieces):
            div = next(drawn)
            head = div[:div.index(">")]
            assert f'class="vp-piece vp-{piece.look}' in head and f'data-sprint="{piece.sprint}"' in head
            assert ("vp-blocked" in head) == piece.blocked
            assert f'style="z-index:{len(stage.pieces) - i}"' in head  # above the next piece: its knob overlaps it
            title = html.escape(f"{piece.title} ({piece.caption})")  # the hover text and the name a screen reader says
            assert f'role="img" aria-label="{title}"' in head and f'title="{title}"' in head
            assert f'<span class="vp-name">{html.escape(piece.label)}</span>' in div
            assert f'<span class="vp-note">{html.escape(piece.caption)}</span>' in div
            # The sprint id in the corner, in the caption's colours, so no mouse is needed for it.
            assert f'<span class="vp-note vp-id">{piece.sprint}</span>' in div
            knob = re.findall(r'<span class="vp-knob( vp-over)?"></span>', div)
            assert len(knob) == (i < len(stage.pieces) - 1)  # a knob into the next piece, if any
            if knob:  # in the fill colour where the fill reaches the middle of the piece, under the knob
                assert (knob[0] == " vp-over") == (piece.look == pic.FILLED or (piece.look == pic.PART
                                                                                and piece.percent >= 50))
            fills = re.findall(r'<span class="vp-bar" style="width:(\d+)%"></span>', div)
            if piece.look == pic.PART and piece.percent:  # part-filled: the fill ends at its percentage
                assert fills == [str(piece.percent)] and '<span class="vp-fillbox">' in div
            else:  # filled (the whole piece is the fill colour) or outlined: no partial fill
                assert fills == [] and "vp-fillbox" not in div
    assert next(drawn, None) is None
    # Every class the markup uses has a rule in the stylesheet (a misspelt one left part-filled pieces black).
    css = pic.stylesheet()
    assert _declared(_css_rules(css), ".vp-id", "text-align") == "right"  # the id ends inside the right edge
    used = {c for attr in re.findall(r'class="([^"]+)"', markup) for c in attr.split()}
    assert used - set(re.findall(r"\.([a-z][a-z0-9-]*)", css)) == set()
    for look in (pic.FILLED, pic.PART, pic.OUTLINED):
        assert f".vp-{look}{{--vp-edge:" in css, look
    assert 'id="' not in markup  # nothing on the page needs a unique id any more
    # A knob takes the fill colour only where the fill reaches the middle of its piece, under the knob (S04-P12).
    def knob_of(look: str, percent: int) -> list[str]:
        top = pic.Piece("S98", "Top", look, percent, "w", "t", "IN PROGRESS")
        below = pic.Piece("S99", "Below", pic.OUTLINED, 0, "not started", "t", "NOT STARTED")
        page = pic.picture_html(pic.Picture((pic.Stage("1", "1 One", (top, below)),)))
        return re.findall(r'<span class="vp-knob( vp-over)?"></span>', page)
    assert knob_of(pic.PART, 12) == knob_of(pic.PART, 49) == knob_of(pic.OUTLINED, 0) == [""]
    assert knob_of(pic.PART, 50) == knob_of(pic.PART, 96) == knob_of(pic.FILLED, 100) == [" vp-over"]
    # The legend: the looks add up to every piece (deferred ones apart); blocked work is marked on top of them, and
    # its key says that it counts sprints, beside the PM report's count of packages (Juno's review, S4).
    for name, n in (("Done", 2), ("In progress", 5), ("Not started", 3), ("Deferred", 1),
                    ("Sprints with blocked work", 3)):
        assert f"{name} <b>{n}</b>" in markup, name
    assert '<span class="vp-key"><span class="vp-swatch vp-blocked"></span>Sprints with blocked work' in markup
    for look, name in ((pic.FILLED, "Done"), (pic.PART, "In progress"), (pic.OUTLINED, "Not started"),
                       (pic.OUTLINED, "Deferred")):  # each key shows its own look (Juno's S04-P12 review, L15)
        assert f'<span class="vp-key"><span class="vp-swatch vp-{look}"></span>{name} <b>' in markup, name
    assert "11 pieces, one per sprint, each marked with its sprint id." in markup
    # Each stage's heading, its pieces, then whether each of its gates is passed (Juno's review, S1): the gates close
    # the column, so every stage's first piece sits at the same height (S04-P12).
    assert '<div class="vp-stage"><div class="vp-head"><b>1 Foundation</b><span>1 of 5 done</span></div><div ' in markup
    assert ('</div><div class="vp-gates"><span class="vp-gate vp-pass">Gate 0: passed</span><span class="vp-gate">'
            'Gate A: not passed</span></div></div>') in markup
    assert ('<b>2 Research engine</b><span>1 of 6 done</span></div>' in markup
            and '<div class="vp-gates"><span class="vp-gate">Gate B: not passed</span></div></div>' in markup)
    plain = pic.picture_html(_picture(backlog() | {"stages": {}}))
    assert "blocked work <b>" not in plain and "Deferred <b>" not in plain


@pytest.mark.usefixtures("ui")
def test_picture_escapes_backlog_text_and_stays_on_one_line() -> None:
    data = staged_backlog()
    data["stages"]["1"] = "1 <i>Found</i> & co"
    data["stages"]["2"] = "2 Research\n\nengine"  # a line break would end the HTML block and spill the rest as text
    data["sprints"][0]["name"] = '<script>alert(1)</script> "$5" & more'
    data["sprints"][1]["name"] = "Two\r\nlines"
    data["sprints"][3]["id"] = 'S"<4'  # an id reaches an attribute, the hover text and the piece's corner
    data["gates"][0]["title"] = 'G<b>"$1"</b>\nX: y'  # a gate's title reaches its stage's heading
    markup = pic.picture_html(_picture(data))
    assert "\n" not in markup and "\r" not in markup
    assert markup.count('<div class="vp-piece') == len(data["sprints"])
    assert "<script>" not in markup and "<i>" not in markup and '<b>"' not in markup and "<4" not in markup
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &quot;&#36;5&quot; &amp; more" in markup
    assert "1 &lt;i&gt;Found&lt;/i&gt; &amp; co" in markup and "<b>2 Research engine</b>" in markup
    assert "S02 · Two lines: DONE" in markup
    assert 'data-sprint="S&quot;&lt;4"' in markup and ">S&quot;&lt;4</span>" in markup
    assert '<span class="vp-gate">G&lt;b&gt;&quot;&#36;1&quot;&lt;/b&gt; X: not passed</span>' in markup
    assert "$" not in markup  # a "$" would start LaTeX math in Streamlit's markdown


def _luminance(colour: str) -> float:
    """WCAG 2 relative luminance of "#rrggbb"."""
    srgb = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in srgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_contrast_known_answers() -> None:
    assert _contrast("#000000", "#ffffff") == pytest.approx(21.0)
    assert _contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)  # WCAG's classic borderline grey


def _css_rules(css: str) -> list[tuple[str, dict[str, str]]]:
    """The stylesheet's rules outside its @media block, in order, as (selector, declarations): one entry for each
    selector of a selector list."""
    rules = []
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css.split("@media", 1)[0]):
        declarations = dict(d.split(":", 1) for d in body.split(";") if d.strip())
        rules += [(selector.strip(), declarations) for selector in selectors.split(",")]
    return rules


def _declared(rules: list[tuple[str, dict[str, str]]], selector: str, prop: str) -> str | None:
    """What the last rule for exactly this selector declares for ``prop``."""
    values = [d[prop] for s, d in rules if s == selector and prop in d]
    return values[-1] if values else None


def _specificity(selector: str) -> int:
    """Classes and pseudo-classes, the only kinds of simple selector the picture's stylesheet uses."""
    return len(re.findall(r"[.:][a-z]", selector))


def test_the_looks_that_carry_meaning_are_pinned(ui) -> None:
    """Juno's S04-P11 review, S2: 12 of her 18 mutants survived, among them the blocked outline drawn amber, its rule
    moved before the look rules, the alert token set to amber, the part-fill drawn in the base colour and the dashed
    outline dropped. The stylesheet's own declarations for each look are read back here."""
    rules = _css_rules(pic.stylesheet())
    tokens = next(d for s, d in rules if s == ".vp")  # the picture's colour tokens
    d = ui.DARK
    looks = {look: next(decl for sel, decl in rules if sel == f".vp-{look}")
             for look in (pic.FILLED, pic.PART, pic.OUTLINED)}
    # Each piece, knob and legend swatch draws its edge and body in its look's two colours.
    assert _declared(rules, ".vp-piece", "border") == "1.5px solid var(--vp-edge)"
    assert _declared(rules, ".vp-piece", "background") == "var(--vp-body)"
    assert _declared(rules, ".vp-knob", "border") == "1.5px solid var(--vp-edge)"
    assert _declared(rules, ".vp-knob", "background") == "var(--vp-body)"
    assert _declared(rules, ".vp-swatch", "border") == "1.5px solid var(--vp-edge)"
    # Done: the whole body in the fill colour, and its knob too.
    assert looks[pic.FILLED]["--vp-body"] == "var(--vp-fill)"
    assert _declared(rules, ".vp-knob.vp-over", "background") == "var(--vp-fill)"
    # In progress: the base colour, with the done share drawn over it in the fill colour; the two differ.
    assert looks[pic.PART]["--vp-body"] == "var(--vp-base)"
    assert _declared(rules, ".vp-bar", "background") == "var(--vp-fill)"
    assert _declared(rules, ".vp-bar", "border-right") == "2px solid var(--vp-done)"  # the fill's leading edge
    assert _declared(rules, f".vp-swatch.vp-{pic.PART}", "background") == \
        "linear-gradient(90deg,var(--vp-fill) 50%,var(--vp-base) 50%)"
    assert tokens["--vp-fill"] == f"var(--green-soft,{d.green_soft})"
    assert tokens["--vp-base"] == f"var(--panel2,{d.panel2})" and d.green_soft != d.panel2
    # Not started: a dashed outline, on a piece and its legend swatch, whatever the order of the rules (Juno's
    # S04-P12 review, P3-1: the swatch's own solid border won).
    for selector in (f".vp-piece.vp-{pic.OUTLINED}", f".vp-swatch.vp-{pic.OUTLINED}"):
        assert _declared(rules, selector, "border-style") == "dashed", selector
        assert _specificity(selector) > max(_specificity(".vp-piece"), _specificity(".vp-swatch")), selector
    assert all("border-style" not in decl for decl in looks.values())
    # The layout that keeps the data in view (P2-1): the piece is the box its fill, text and knob are placed in; the
    # fill box covers it and clips the bar to its rounded edge; the text sits above the fill; the knob hangs from the
    # bottom edge, partly hidden in its piece, and reaches into the piece below.
    assert _declared(rules, ".vp-piece", "position") == "relative"
    assert [_declared(rules, ".vp-fillbox", k) for k in ("position", "inset", "overflow")] == ["absolute", "0", "hidden"]
    assert _declared(rules, ".vp-name", "position") == _declared(rules, ".vp-note", "position") == "relative"
    assert _declared(rules, ".vp-knob", "position") == "absolute" and _declared(rules, ".vp-knob", "top") == "100%"
    lift = float(_declared(rules, ".vp-knob", "margin").split()[0].removesuffix("px"))
    assert -float(_declared(rules, ".vp-knob", "height").removesuffix("px")) < lift < 0
    # Blocked work: a red outline, on a piece and on its legend swatch, whatever the look and the order of the rules.
    assert tokens["--vp-alert"] == f"var(--red,{d.red})"
    edges = {sel: decl["--vp-edge"] for sel, decl in rules if "--vp-edge" in decl}
    blocked = (".vp-piece.vp-blocked", ".vp-swatch.vp-blocked")
    assert set(edges) == {f".vp-{look}" for look in looks} | set(blocked)
    for selector in blocked:
        assert edges[selector] == "var(--vp-alert)", selector
        assert all(_specificity(selector) > _specificity(f".vp-{look}") for look in looks), selector
    assert all(tokens[looks[look]["--vp-edge"].removeprefix("var(").removesuffix(")")] != tokens["--vp-alert"]
               for look in looks)  # red is no look's own colour


def test_picture_reads_in_light_and_dark_themes_and_in_a_narrow_window(ui) -> None:
    css = pic.stylesheet()
    root = css[css.index(".vp{"):css.index("}", css.index(".vp{"))]
    # Its own surface and text colour: nothing is inherited from the page's theme, light or dark.
    assert "background:var(--vp-surface)" in root and "color:var(--vp-ink)" in root
    # Every colour is a dashboard token (velocity_resources.ui.build_css) with the DARK palette as fallback, so the
    # picture follows the palette the page injects and still reads without it.
    tokens = re.findall(r"var\(--([a-z0-9-]+),(#[0-9a-f]{6})\)", css)
    assert len(tokens) == 10
    for name, fallback in tokens:
        assert getattr(ui.DARK, name.replace("-", "_")) == fallback and f"--{name}:" in ui.build_css(ui.DARK), name
    body = pic.picture_html(_picture(staged_backlog())).split("</style>", 1)[1]
    assert not re.findall(r'\b(?:fill|stroke|color)="', body)  # colours come from the stylesheet only
    styles = set(re.findall(r'style="([^"]*)"', body))  # only a piece's layer and a fill's length
    assert styles <= {f"z-index:{n}" for n in range(1, 10)} | {f"width:{n}%" for n in range(1, 100)}, styles
    # Contrast in the DARK palette: text at least 4.5:1 on everything it sits on (WCAG 1.4.3); outlines and the fill's
    # leading edge at least 3:1 (WCAG 1.4.11).
    d = ui.DARK
    for text, ground in ((d.ink, d.green_soft), (d.ink, d.panel2), (d.ink, d.panel), (d.ink2, d.panel)):
        assert _contrast(text, ground) >= 4.5, (text, ground)
    for edge in (d.green, d.amber, d.ink3, d.red):
        assert _contrast(edge, d.panel) >= 3, edge
    # Each text rule's own colour on the ground it sits on (Juno's S04-P12 review, P3-2): the pairs above are the ones
    # in use. Text with no colour of its own takes the frame's ink.
    rules = _css_rules(css)
    ink = {"var(--vp-ink)": d.ink, "var(--vp-ink2)": d.ink2}
    for selector, ground in ((".vp", d.panel), (".vp-legend", d.panel), (".vp-key b", d.panel), (".vp-head b", d.panel),
                             (".vp-head span", d.panel), (".vp-gate", d.panel), (".vp-gate.vp-pass", d.green_soft),
                             (f".vp-{pic.OUTLINED} .vp-name", d.panel), (f".vp-{pic.OUTLINED} .vp-note", d.panel)):
        colour = _declared(rules, selector, "color")
        assert colour in ink and _contrast(ink[colour], ground) >= 4.5, (selector, colour)
    assert _declared(rules, ".vp-gate.vp-pass", "background") == "var(--vp-fill)"
    assert all(_declared(rules, sel, "color") is None for sel in (".vp-piece", ".vp-name", ".vp-note"))
    assert _contrast(d.green, d.panel2) >= 3
    # The page's width, like the sections around it (operator, 2026-10-28; S04-P12): the frame fills it, and the
    # stages share it as columns at least MIN_STAGE_W wide, which wrap onto new rows in a narrower window. The pieces
    # stretch with their column; the text keeps its size (px, not a share of the width).
    rules = _css_rules(css)
    assert _declared(rules, ".vp", "width") == "100%" and _declared(rules, ".vp", "box-sizing") == "border-box"
    assert _declared(rules, ".vp-board", "grid-template-columns") == \
        f"repeat(auto-fit,minmax({pic.MIN_STAGE_W}px,1fr))"
    assert _declared(rules, ".vp-name", "font-size") == "13px" and _declared(rules, ".vp-note", "font-size") == "12px"
    # Two stages side by side (2 columns, the 12 px gap, 2 x 10 px padding, 2 px border) still fit the 346 px column
    # of a 375 px wide window (the server binds to 127.0.0.1, so a narrow window, not a phone).
    assert "@media (max-width:760px){.vp{padding:12px 10px 14px}.vp-board{column-gap:12px}}" in css
    assert 2 * pic.MIN_STAGE_W + 12 + 2 * 10 + 2 <= 346


# --------------------------------------------------------------------- Streamlit config


def test_streamlit_config_is_local_and_silent() -> None:
    path = ROOT / ".streamlit" / "config.toml"
    config = tomllib.loads(path.read_text(encoding="utf-8"))
    assert config["browser"]["gatherUsageStats"] is False
    assert config["server"]["address"] == "127.0.0.1"
    assert config["server"]["headless"] is True
    assert config["server"]["port"] == 8502  # not 8501, the iMac's old dashboard (operator, 2026-10-28: "set a new port")


# --------------------------------------------------------------------- headless app


def _require(module: str):
    """Import or fail. Only a job that sets VELOCITY_ALLOW_NO_STREAMLIT (no UI stack) may skip."""
    try:
        return importlib.import_module(module)
    except ImportError:
        if os.environ.get("VELOCITY_ALLOW_NO_STREAMLIT"):
            pytest.skip(f"{module} not installed and VELOCITY_ALLOW_NO_STREAMLIT is set")
        raise


@pytest.fixture
def apptest():
    """Streamlit's AppTest, imported before any write guard is on. pytest rewrites the asserts of every module named
    like a test file, streamlit/testing/v1/app_test.py included, and caches the result as a .pyc on its first import:
    in a fresh venv the guard refused that cache write, so the headless test failed unless another suite had imported
    AppTest first (CI's resources job does; 2026-10-22, a fresh cloud venv). Only AppTest: the test imports the UI kit
    itself, under the guard (Juno's round 2, R2-3)."""
    return _require("streamlit.testing.v1").AppTest


def test_app_runs_headless_read_only_and_honest(apptest, no_side_effects: None) -> None:  # apptest first: unguarded
    # Under the guard: a write when the UI kit is first imported fails the test. Run alone, this is the first import;
    # in a whole-file run the `ui` fixture has imported the kit unguarded before (Juno's round 2, R2-3).
    _require("velocity_resources.ui")
    at = apptest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=60).run()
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

    # S04-P11: the build picture is on the page, drawn by the pure function from the plan, a piece per sprint.
    real = pg.load_backlog()
    picture = pic.build_picture(p.sprints, real["stages"], real["gates"])
    markup = pic.picture_html(picture)
    assert markup in [m.value for m in at.markdown] and "Build picture" in page
    drawn = re.findall(r'<div class="vp-piece [^"]*" data-sprint="([^"]+)"', markup)
    assert drawn == [x.sprint for x in picture.pieces] and sorted(drawn) == sorted(r.id for r in p.sprints)
    # Juno's review, S1: what a filled piece does not mean is said beside the picture, and each gate of the plan is
    # in its stage's column, passed only when DONE with its GO.
    assert ("A filled piece means its packages are finished, not that its results are good or its gate is "
            "passed.") in page
    for gate in real["gates"]:  # escaped as the page escapes backlog text (Juno's round 2, R2-2)
        assert _gate_span(gate, pg.done_sprints(real["sprints"])) in markup, gate["id"]
    # One progress rule on the page: each sprint's bar is as long as its piece's percentage, and its count reads as
    # in the piece's hover text.
    for row in p.sprints:
        line = next(m.value for m in at.markdown if m.value.startswith(f"<div>{html.escape(row.id)} · "))
        assert f"width:{float(row.percent):.1f}%" in line, row.id
        assert html.escape(f"{row.start} → {row.end} · {row.counts}") in line, row.id

    at.radio[0].set_value("Trading").run()
    assert not at.exception
    assert not any("vp-board" in m.value for m in at.markdown)  # the picture belongs to Development progress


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
    for flag in ("--server.showEmailPrompt false", "--server.address 127.0.0.1", '--server.port "$PORT"',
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
    assert 'PORT="${VELOCITY_DASHBOARD_PORT:-8502}"' in code  # 8502: the iMac's old bot holds 8501
    # Who holds the port is checked after the folder and .venv checks, before Streamlit starts (round 2, R2-1).
    check = code.index('lsof -nP -t -iTCP:"$PORT" -sTCP:LISTEN')
    assert code.index("[ -x .venv/bin/streamlit ]") < check < code.index("exec .venv/bin/streamlit")


def _launch(repo: Path, port: int, home: Path) -> "subprocess.CompletedProcess[str]":
    import shutil
    import subprocess

    env = {"PATH": os.environ.get("PATH", "") + ":/usr/sbin:/usr/bin:/bin", "HOME": str(home),
           "VELOCITY_REPO": str(repo), "VELOCITY_DASHBOARD_PORT": str(port), "VELOCITY_OPEN": "echo"}
    return subprocess.run([shutil.which("bash") or "bash", str(LAUNCHER)], env=env, input="\n", capture_output=True,
                          text=True, timeout=30, check=False)


def test_launcher_never_shows_another_programs_page_as_velocitys(tmp_path: Path) -> None:
    """2026-10-28, the operator: "codex accidently uploaded the old bot dash update to http://localhost:8502". A launcher
    that opened whatever answered on the port would show that page as Velocity's. It opens the page only when Velocity's
    own dashboard holds the port; another program gets named, and nothing starts; a free port starts Streamlit."""
    import shutil
    import socket
    import subprocess
    import sys

    if not (shutil.which("bash") and Path("/usr/sbin/lsof").exists()):
        pytest.skip("bash or lsof not available")
    repo = tmp_path / "velocity"
    (repo / ".venv" / "bin").mkdir(parents=True)
    stub = repo / ".venv" / "bin" / "streamlit"
    stub.write_text('#!/bin/sh\necho "STREAMLIT $*"\n', encoding="utf-8")
    stub.chmod(0o755)
    with socket.socket() as probe:  # a free port, so the operator's own dashboard on 8502 is never touched
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    free = _launch(repo, port, tmp_path)
    assert free.returncode == 0 and "STREAMLIT run dashboard/app.py" in free.stdout and f"--server.port {port}" in free.stdout

    hold = "import socket, time; s = socket.socket(); s.bind(('127.0.0.1', %d)); s.listen(); print('up', flush=True); time.sleep(30)"
    for cwd, args, opens in ((tmp_path, [], False), (repo, ["dashboard/app.py"], True), (tmp_path, ["dashboard/app.py"], False)):
        other = subprocess.Popen([sys.executable, "-c", hold % port, *args], cwd=cwd, stdout=subprocess.PIPE, text=True)
        try:
            assert other.stdout.readline().strip() == "up"
            out = _launch(repo, port, tmp_path)
        finally:
            other.kill()
            other.wait()
        if opens:  # Velocity's own dashboard, from this repo: open the page
            assert out.returncode == 0 and f"already running: opening http://localhost:{port}" in out.stdout
        else:  # another program, or another folder's dashboard/app.py (the old bot's): say so, start nothing
            assert out.returncode == 1 and "is in use by another program, not Velocity's dashboard" in out.stdout
            assert "STREAMLIT" not in out.stdout and "opening" not in out.stdout


def test_dashboard_code_compiles_on_the_oldest_python_it_supports() -> None:
    """Juno's S04-P12 review: a backslash inside an f-string's braces compiles only from Python 3.12, and the daily
    3.11 CI job is the only other check (paused since 2026-10-27, billing). macOS's own Python 3.9 stands in for it
    here, where it exists; the dashboard's code must compile on it."""
    import subprocess

    old = Path("/usr/bin/python3")
    if not old.exists():
        pytest.skip("no system Python 3 below 3.12 here")
    version = subprocess.run([str(old), "-c", "import sys; print(sys.version_info[:2] < (3, 12))"],
                             capture_output=True, text=True, check=False).stdout.strip()
    if version != "True":
        pytest.skip("the system Python 3 is 3.12 or later")
    files = sorted(str(f) for f in (ROOT / "dashboard").glob("*.py"))
    out = subprocess.run([str(old), "-c", "import ast, sys\nfor f in sys.argv[1:]: ast.parse(open(f).read(), f)", *files],
                         capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stderr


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
