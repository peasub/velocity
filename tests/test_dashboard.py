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


def test_progress_logic_never_writes(ui: object, no_side_effects: None) -> None:  # ui first: before the guard
    real = pg.load_backlog()
    p = pg.summarize(real)
    assert p.packages_total > 0 and p.sprints
    markup = pic.picture_html(pic.build_picture(p.sprints, real["stages"]))
    assert markup.count('<svg class="vp-piece') == len(p.sprints)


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


# --------------------------------------------------------------------- build picture (S04-P11)


@pytest.fixture
def ui():
    """The dashboard's UI kit (velocity_resources.ui), whose palette the picture's drawing needs; loaded, and the
    stylesheet built, before any write guard is on. Building the pieces needs the standard library only."""
    kit = _require("velocity_resources.ui")
    pic.stylesheet()
    return kit


def staged_backlog() -> dict:
    """backlog() with build stages, plus every state the board can give a sprint."""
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
    ]
    return data


def _picture(data: dict):
    return pic.build_picture(pg.summarize(data).sprints, data["stages"])


def test_picture_pieces_follow_the_board_status() -> None:
    picture = _picture(staged_backlog())
    assert [(s.key, s.name, [x.sprint for x in s.pieces]) for s in picture.stages] == [
        ("1", "1 Foundation", ["S01", "S02", "S07", "S08"]),
        ("2", "2 Research engine", ["S03", "S04", "S05", "S06"])]
    assert {x.sprint: (x.look, x.percent, x.caption, x.blocked) for x in picture.pieces} == {
        "S01": (pic.PART, 50, "50% · in progress", False),  # 1 of the 2 planned: the DEFERRED one is left out
        "S02": (pic.FILLED, 100, "100% · done", False),  # DONE on the board, though 1 of its 2 packages is DEFERRED
        "S07": (pic.PART, 66, "66% · in progress", False),  # 2 of 3, rounded down: never more than is done
        "S08": (pic.PART, 50, "50% · 1 blocked", True),  # under way, with a blocked package: it shows
        "S03": (pic.OUTLINED, 0, "0% · not started", False),  # an epic, not split into packages yet
        "S04": (pic.OUTLINED, 0, "0% · 1 blocked", True),
        "S05": (pic.OUTLINED, 0, "0% · deferred", False),
        "S06": (pic.OUTLINED, 0, "0% · blocked", True),
    }
    titles = {x.sprint: x.title for x in picture.pieces}  # the Sprints list's own words (SprintRow.counts)
    assert titles["S01"] == "S01 · One: IN PROGRESS, 1/3 done (1 deferred)"
    assert titles["S03"] == "S03 · Three: NOT STARTED, not yet planned"
    assert (picture.count(pic.FILLED), picture.count(pic.PART), picture.count(pic.OUTLINED)) == (1, 3, 4)
    assert [s.done for s in picture.stages] == [1, 0]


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


def test_the_planned_sprints_have_named_pieces() -> None:
    """Task 1: each sprint of the plan (S00 to S20 on 2026-10-22) is a named piece of the system. A sprint added
    later gets a piece named after itself until it is named here."""
    assert set(pic.PIECE_NAMES) == {f"S{i:02d}" for i in range(21)}
    names = list(pic.PIECE_NAMES.values())
    assert len(set(names)) == len(names) and all(0 < len(n) <= pic.MAX_LABEL for n in names)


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
    drawn = iter(re.findall(r'<svg class="vp-piece .*?</svg>', markup))
    for stage in picture.stages:
        for i, piece in enumerate(stage.pieces):
            svg = next(drawn)
            head = svg[:svg.index(">")]
            assert f'class="vp-piece vp-{piece.look}' in head and f'data-sprint="{piece.sprint}"' in head
            assert ("vp-blocked" in head) == piece.blocked
            assert f'style="z-index:{len(stage.pieces) - i}"' in head  # above the next piece: its knob overlaps it
            assert f"<title>{html.escape(piece.title)}</title>" in svg  # the hover text
            assert f">{html.escape(piece.label)}</text>" in svg and f">{html.escape(piece.caption)}</text>" in svg
            assert ('class="vp-ring"' in svg) == (i < len(stage.pieces) - 1)  # a knob into the next piece, if any
            fills = re.findall(r'<rect class="vp-bar" width="([\d.]+)"', svg)
            if piece.look == pic.PART and piece.percent:  # part-filled: the fill ends at its percentage
                assert [float(w) for w in fills] == [pytest.approx(pic.fill_edge(piece.percent), abs=0.01)]
                clip = re.search(r'<clipPath id="([^"]+)">', svg)[1]
                assert f'clip-path="url(#{clip})"' in svg
            else:  # filled (the whole piece is the fill colour) or outlined: no partial fill
                assert fills == []
    assert next(drawn, None) is None
    # Every class the markup uses has a rule in the stylesheet (a misspelt one left part-filled pieces black).
    css = pic.stylesheet()
    used = {c for attr in re.findall(r'class="([^"]+)"', markup) for c in attr.split()}
    assert used - set(re.findall(r"\.([a-z][a-z0-9-]*)", css)) == set()
    for look in (pic.FILLED, pic.PART, pic.OUTLINED):
        assert f".vp-{look} .vp-body{{fill:" in css and f".vp-{look} .vp-edge{{stroke:" in css, look
    ids = re.findall(r'id="([^"]+)"', markup)
    assert len(ids) == len(set(ids)) == 3  # one clip per part-filled piece, unique on the page
    assert pic.fill_edge(0) == pytest.approx(0.75) and pic.fill_edge(100) == pytest.approx(pic.PIECE_W - 0.75)
    assert pic.fill_edge(50) == pytest.approx(pic.PIECE_W / 2)
    # The legend: the looks add up to every piece (deferred ones apart); blocked work is marked on top of them.
    for name, n in (("Done", 1), ("In progress", 3), ("Not started", 3), ("Deferred", 1), ("Blocked work", 3)):
        assert f"{name} <b>{n}</b>" in markup, name
    assert "<b>1 Foundation</b><span>1 of 4 done</span>" in markup
    assert "<b>2 Research engine</b><span>0 of 4 done</span>" in markup
    plain = pic.picture_html(_picture(backlog() | {"stages": {}}))
    assert "Blocked work <b>" not in plain and "Deferred <b>" not in plain


@pytest.mark.usefixtures("ui")
def test_picture_escapes_backlog_text_and_stays_on_one_line() -> None:
    data = staged_backlog()
    data["stages"]["1"] = "1 <i>Found</i> & co"
    data["stages"]["2"] = "2 Research\n\nengine"  # a line break would end the HTML block and spill the rest as text
    data["sprints"][0]["name"] = '<script>alert(1)</script> "$5" & more'
    data["sprints"][1]["name"] = "Two\r\nlines"
    markup = pic.picture_html(_picture(data))
    assert "\n" not in markup and "\r" not in markup
    assert markup.count('<svg class="vp-piece') == len(data["sprints"])
    assert "<script>" not in markup and "<i>" not in markup
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &quot;&#36;5&quot; &amp; more" in markup
    assert "1 &lt;i&gt;Found&lt;/i&gt; &amp; co" in markup and "<b>2 Research engine</b>" in markup
    assert "S02 · Two lines: DONE" in markup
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


def test_picture_reads_in_light_and_dark_themes_and_on_a_phone(ui) -> None:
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
    assert set(re.findall(r'style="([^"]*)"', body)) <= {f"z-index:{n}" for n in range(1, 10)}
    # Contrast in the DARK palette: text at least 4.5:1 on everything it sits on (WCAG 1.4.3); outlines and the fill's
    # leading edge at least 3:1 (WCAG 1.4.11).
    d = ui.DARK
    for text, ground in ((d.ink, d.green_soft), (d.ink, d.panel2), (d.ink, d.panel), (d.ink2, d.panel)):
        assert _contrast(text, ground) >= 4.5, (text, ground)
    for edge in (d.green, d.amber, d.ink3, d.red):
        assert _contrast(edge, d.panel) >= 3, edge
    assert _contrast(d.green, d.panel2) >= 3
    # Narrow screens: the stages wrap, and the pieces keep a fixed size (the text never shrinks). Two stages side by
    # side (2 pieces, the 14 px gap, 2 x 10 px padding, 2 px border) still fit a 375 px phone's 346 px column.
    assert ".vp-board{display:flex;flex-wrap:wrap" in css
    assert "@media (max-width:760px){.vp{padding:12px 10px 14px}.vp-board{column-gap:14px}}" in css
    assert 2 * pic.PIECE_W + 14 + 2 * 10 + 2 <= 346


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

    # S04-P11: the build picture is on the page, drawn by the pure function from the plan, a piece per sprint.
    picture = pic.build_picture(p.sprints, pg.load_backlog()["stages"])
    markup = pic.picture_html(picture)
    assert markup in [m.value for m in at.markdown] and "Build picture" in page
    drawn = re.findall(r'<svg class="vp-piece [^"]*" data-sprint="([^"]+)"', markup)
    assert drawn == [x.sprint for x in picture.pieces] and sorted(drawn) == sorted(r.id for r in p.sprints)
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
