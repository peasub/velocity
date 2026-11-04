"""The build picture (S04-P11): Velocity drawn as one system of jigsaw pieces, one per sprint, grouped by build stage
in build order, each filling in as its sprint's packages finish.

Operator, Inbox, 2026-10-14: "dvelop a graphic visual completion of pieces being completed like a puzzle being
completed or modlule bing installed on a system. something easily representing the staut of the project in the
development progress tab of dashbaord." Requirements DE-3 (the V1 dashboard design rebuilt for stocks) and DE-4
(small typed modules; telemetry with no side effects).

Pure and read-only, like build_progress.py, and standard library only until it draws: ``build_picture`` turns the
sprint rows of ``build_progress.summarize`` (the board's rules) into pieces, and ``picture_html`` draws them in HTML
and CSS in the dashboard's palette (velocity_resources.ui). Nothing here reads a file, opens a connection or imports
Streamlit; app.py renders the markup. A piece's percentage is ``SprintRow.percent``, the same number as its sprint's
bar, so the page has one progress rule. A filled piece means its packages are finished, not that its results are good
or its gate is passed, so each stage's column ends with the plan's gates for that stage, saying whether they are passed
(Juno's S04-P11 review, S1).

Readable in light and dark themes and at any width: the picture brings its own surface and text colours (the
dashboard's tokens, with the DARK palette as fallback), so it never takes a text colour from the page's theme. It
fills the page's width like the sections around it (operator, 2026-10-28: "work on the graphics more, better design
that fit the width like the rest of the page"; S04-P12): the stages share the width as columns at least
``MIN_STAGE_W`` wide, and wrap onto new rows when the window is narrower; the pieces stretch with their column, and
the text keeps its size.
"""
from __future__ import annotations

import functools
import html
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from build_progress import SprintRow, by_due, gate_passed, one_line

FILLED, PART, OUTLINED = "filled", "part-filled", "outlined"

# Each sprint as a named piece of the system. A sprint missing here still gets its own piece, named after the sprint,
# so the picture never drops one. tests/test_dashboard.py checks these against the plan: every sprint of the plan has
# a name here, and each name is pinned to the sprint name it was written for, so a sprint added or renamed fails the
# test until its piece name is re-read (Juno's S04-P11 review, S3). A sprint re-scoped under its old name passes it.
PIECE_NAMES: dict[str, str] = {
    "S00": "Project setup",
    "S01": "V1 lessons",
    "S02": "SI2601 audit",
    "S03": "Requirements",
    "S04": "Architecture",
    "S05": "Market data",
    "S06": "Research input",
    "S07": "Backtest engine",
    "S08": "Edge test",
    "S09": "Feature engine",
    "S10": "Locked rules",
    "S11": "Orchestrator",
    "S12": "Risk engine",
    "S13": "IBKR broker link",
    "S14": "Reconciliation",
    "S15": "Dashboard",
    "S16": "Test-dollar run",
    "S17": "Paper trading",
    "S18": "Operations",
    "S19": "Readiness review",
    "S20": "Scale-up",
}
MAX_LABEL = 18  # characters: at 13 px a label this long still fits on one line of a piece
MAX_ID = 4  # characters: a longer sprint id is cut in a piece's corner, so it never runs into the caption beside it

MIN_STAGE_W = 150  # px: a stage's column is never narrower, so two stages still sit side by side in a 375 px window
GAP_X = 18  # px between two stage columns (12 in a narrow window)


@dataclass(frozen=True)
class Piece:
    sprint: str  # the sprint's id, e.g. "S05"
    label: str  # the piece's plain-English name, e.g. "Market data"
    look: str  # FILLED (DONE), PART (IN PROGRESS) or OUTLINED (anything else: not started, blocked, deferred)
    percent: int  # SprintRow.percent: 0-100, rounded down, 100 only when the sprint is DONE
    word: str  # the state in plain English: "done", "in progress", "not started", "2 blocked", "deferred"
    title: str  # the hover text: sprint id and name, its board status and package count
    status: str  # the sprint's status on the board, e.g. "IN PROGRESS"
    blocked: bool = False  # blocked work: a BLOCKED package, or the whole sprint BLOCKED (red outline)

    @property
    def caption(self) -> str:
        return f"{self.percent}% · {self.word}"


@dataclass(frozen=True)
class Gate:
    name: str  # as its title opens on the board, e.g. "Gate D"
    passed: bool  # DONE on the board, which a gate is only when passed (docs/TEAM.md); any other status is not passed

    @property
    def line(self) -> str:
        return f"{self.name}: {'passed' if self.passed else 'not passed'}"


@dataclass(frozen=True)
class Stage:
    key: str  # a key of backlog["stages"], e.g. "1"
    name: str  # e.g. "1 Foundation"
    pieces: tuple[Piece, ...]
    gates: tuple[Gate, ...] = ()  # the plan's gates of this stage, by due date (build_progress.by_due)

    @property
    def done(self) -> int:
        return sum(p.look == FILLED for p in self.pieces)


@dataclass(frozen=True)
class Picture:
    stages: tuple[Stage, ...]

    @property
    def pieces(self) -> tuple[Piece, ...]:
        return tuple(p for s in self.stages for p in s.pieces)

    def count(self, look: str) -> int:
        return sum(p.look == look for p in self.pieces)


def _fit(name: str, limit: int = MAX_LABEL) -> str:
    """``name`` cut after a whole word to fit ``limit`` characters, with the "…"."""
    if len(name) <= limit:
        return name
    window = name[:limit]  # a space at its end still leaves limit - 1 whole characters before it
    cut = window.rsplit(" ", 1)[0].rstrip(" ,.:;&(-") if " " in window else ""
    return (cut or name[:limit - 1]) + "…"


def piece_label(sprint_id: str, sprint_name: str) -> str:
    """The piece's name; a sprint not in PIECE_NAMES is named after itself, cut after a whole word to fit MAX_LABEL
    with the "…"."""
    return _fit(PIECE_NAMES.get(sprint_id) or one_line(sprint_name) or sprint_id)


def gate_name(gate: Mapping[str, Any]) -> str:
    """The gate's short name, as its title opens on the board: "Gate D" from "Gate D: GO / NO-GO, …". A title with no
    colon is the name, cut like a piece's; a gate with no title goes by its id."""
    title = one_line(gate.get("title") or "")
    return _fit(title.split(":", 1)[0].strip() or one_line(gate.get("id") or "") or "Gate")


def corner_id(sprint_id: str) -> str:
    """The sprint id shown in a piece's corner, as the board and the Sprints list name the sprint ("S05"); cut to
    MAX_ID characters, with the "…"."""
    return _fit(one_line(sprint_id), MAX_ID)


def _look(status: str) -> str:
    if status == "DONE":
        return FILLED
    return PART if status in ("IN PROGRESS", "REVIEW") else OUTLINED


def _word(row: SprintRow) -> str:
    """The state in plain English; blocked packages come first, also in a sprint already under way."""
    return f"{row.blocked} blocked" if row.blocked else row.status.lower()


def build_picture(rows: Sequence[SprintRow], stage_names: Mapping[str, str],
                  gates: Sequence[Mapping[str, Any]] = ()) -> Picture:
    """Every sprint row as exactly one piece. Stages in build order, by stage number ("1" to "6"), then any stage the
    plan does not name; inside a stage, the sprints in plan order. ``gates`` are the plan's (``backlog["gates"]``):
    each goes under its own stage, by due date as "Next gates" lists them (Juno's S04-P11 review, round 2, R2-4), and
    only a gate DONE with its GO is passed (``gate_passed``, the rule --check and the board use). A stage with
    neither a sprint nor a gate is left out; one with a gate but no sprint yet still shows, so no gate is dropped."""
    groups: dict[str, list[Piece]] = {key: [] for key in sorted(stage_names, key=lambda k: (len(k), k))}
    for row in rows:
        groups.setdefault(row.stage, []).append(Piece(
            sprint=row.id, label=piece_label(row.id, row.name), look=_look(row.status), percent=row.percent,
            word=_word(row), title=f"{row.id} · {row.name}: {row.status}, {row.counts}", status=row.status,
            blocked=row.blocked > 0 or row.status == "BLOCKED"))
    checkpoints: dict[str, list[Gate]] = {}
    done = {row.id: row.finish for row in rows if row.status == "DONE"}  # with the day each ended, for Gate J
    for gate in by_due(gates):
        key = str(gate.get("stage", ""))
        checkpoints.setdefault(key, []).append(Gate(gate_name(gate), passed=gate_passed(gate, done)))
        groups.setdefault(key, [])
    return Picture(tuple(Stage(key, stage_names.get(key) or f"Stage {key or '?'}", tuple(pieces),
                               tuple(checkpoints.get(key, ())))
                         for key, pieces in groups.items() if pieces or key in checkpoints))


# --------------------------------------------------------------------- drawing


def _esc(text: object) -> str:
    """Backlog text for the markup: on one line (a line break would end the HTML block in Streamlit's markdown),
    HTML-escaped, and with '$' kept from starting LaTeX math."""
    return html.escape(one_line(text), quote=True).replace("$", "&#36;")


def _piece_html(piece: Piece, knob: bool, layer: int) -> str:
    """One piece: its name, its percentage and state, its sprint id in the corner. A part-filled piece has its done
    share drawn from the left; ``knob``: a tab in the middle of the bottom edge reaching into the piece below, which
    ``layer`` keeps it above."""
    look = f"vp-piece vp-{piece.look}" + (" vp-blocked" if piece.blocked else "")
    name = _esc(f"{piece.title} ({piece.caption})")  # what a screen reader says, and the hover text: the caption too
    out = [f'<div class="{look}" data-sprint="{_esc(piece.sprint)}" role="img" aria-label="{name}" title="{name}" '
           f'style="z-index:{layer}">']
    if piece.look == PART and piece.percent > 0:  # the done share, from the left, inside the piece's rounded edge
        out.append(f'<span class="vp-fillbox"><span class="vp-bar" style="width:{piece.percent}%"></span></span>')
    out.append(f'<span class="vp-name">{_esc(piece.label)}</span><span class="vp-note">{_esc(piece.caption)}</span>'
               f'<span class="vp-note vp-id">{_esc(corner_id(piece.sprint))}</span>')
    if knob:  # in the fill colour where the fill reaches the middle of the piece
        over = piece.look == FILLED or (piece.look == PART and piece.percent >= 50)
        out.append(f'<span class="vp-knob{" vp-over" if over else ""}"></span>')
    return "".join(out) + "</div>"


def _swatch(look: str, blocked: bool = False) -> str:
    """The legend's small sample of a look; blocked work is shown by its red outline alone."""
    return f'<span class="vp-swatch {"vp-blocked" if blocked else f"vp-{look}"}"></span>'


@functools.cache
def stylesheet() -> str:
    """The picture's CSS. Every colour is a dashboard token (velocity_resources.ui.build_css) with the DARK palette's
    value as fallback, so the picture follows the palette the page injects and still reads without it. Each look sets
    the piece's edge and body colours (``--vp-edge``, ``--vp-body``); its knob and legend swatch use the same two."""
    from velocity_resources.ui.tokens import DARK  # here, so that building the pieces needs the standard library only

    def var(field: str) -> str:
        return f"var(--{field.replace('_', '-')},{getattr(DARK, field)})"

    return (
        ".vp{"
        f"--vp-surface:{var('panel')};--vp-base:{var('panel2')};--vp-line:{var('line')};--vp-ink:{var('ink')};"
        f"--vp-ink2:{var('ink2')};--vp-todo:{var('ink3')};--vp-done:{var('green')};--vp-fill:{var('green_soft')};"
        f"--vp-part:{var('amber')};--vp-alert:{var('red')};"
        "background:var(--vp-surface);color:var(--vp-ink);border:1px solid var(--vp-line);border-radius:8px;"
        "padding:16px 18px 18px;margin:4px 0 12px;width:100%;box-sizing:border-box}"
        ".vp-legend{display:flex;flex-wrap:wrap;align-items:center;gap:6px 18px;margin:0 0 16px;font-size:.78rem;"
        "color:var(--vp-ink2)}"
        ".vp-key{display:inline-flex;align-items:center;gap:6px}.vp-key b{color:var(--vp-ink);font-weight:600}"
        f".vp-board{{display:grid;grid-template-columns:repeat(auto-fit,minmax({MIN_STAGE_W}px,1fr));"
        f"align-items:start;gap:20px {GAP_X}px}}"
        ".vp-stage{min-width:0}"
        ".vp-head{margin:0 0 10px;padding:0 0 8px;border-bottom:1px solid var(--vp-line);line-height:1.35}"
        ".vp-head b{display:block;color:var(--vp-ink);font-size:.82rem;font-weight:600}"
        ".vp-head span{display:block;color:var(--vp-ink2);font-size:.72rem}"
        # A stage's gates close its column, as the checkpoints its pieces lead to; a passed one in the done colours.
        ".vp-gates{display:flex;flex-wrap:wrap;gap:4px;margin:12px 0 0}"
        ".vp-gate{padding:0 7px;border:1px solid var(--vp-todo);border-radius:999px;color:var(--vp-ink2);"
        "font-size:.72rem;line-height:1.6}.vp-gate.vp-pass{border-color:var(--vp-done);background:var(--vp-fill);"
        "color:var(--vp-ink)}"
        ".vp-piece{position:relative;box-sizing:border-box;display:grid;grid-template-columns:1fr auto;"
        "column-gap:8px;align-items:baseline;min-height:56px;padding:8px 12px 9px;border:1.5px solid var(--vp-edge);"
        "border-radius:8px;background:var(--vp-body)}"
        ".vp-piece+.vp-piece{margin-top:8px}.vp-piece:hover{filter:brightness(1.2)}"
        f".vp-{FILLED}{{--vp-edge:var(--vp-done);--vp-body:var(--vp-fill)}}"
        f".vp-{PART}{{--vp-edge:var(--vp-part);--vp-body:var(--vp-base)}}"
        f".vp-{OUTLINED}{{--vp-edge:var(--vp-todo);--vp-body:var(--vp-surface)}}"
        # Blocked work: more specific than every look, so the red outline never depends on rule order; and not
        # started: dashed, more specific than the solid border of a piece or swatch (Juno's S04-P12 review, P3-1).
        ".vp-piece.vp-blocked,.vp-swatch.vp-blocked{--vp-edge:var(--vp-alert)}"
        f".vp-piece.vp-{OUTLINED},.vp-swatch.vp-{OUTLINED}{{border-style:dashed}}"
        ".vp-fillbox{position:absolute;inset:0;overflow:hidden;border-radius:6.5px}"
        ".vp-bar{position:absolute;top:0;bottom:0;left:0;box-sizing:border-box;background:var(--vp-fill);"
        "border-right:2px solid var(--vp-done)}"
        ".vp-name,.vp-note{position:relative}"
        ".vp-name{grid-column:1/-1;font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;"
        "text-overflow:ellipsis}.vp-note{font-size:12px}.vp-id{text-align:right}"
        f".vp-{OUTLINED} .vp-name,.vp-{OUTLINED} .vp-note{{color:var(--vp-ink2)}}"
        # The knob: a disc on the middle of the bottom edge, its top 4 px hidden inside the piece, so it opens the
        # edge where it joins and reaches across the gap into the piece below.
        ".vp-knob{position:absolute;top:100%;left:50%;z-index:1;width:18px;height:18px;margin:-4px 0 0 -9px;"
        "box-sizing:border-box;border:1.5px solid var(--vp-edge);border-radius:50%;background:var(--vp-body);"
        "clip-path:inset(4px -2px -2px -2px)}.vp-knob.vp-over{background:var(--vp-fill)}"
        ".vp-swatch{display:inline-block;width:26px;height:16px;box-sizing:border-box;border:1.5px solid "
        "var(--vp-edge);border-radius:4px;background:var(--vp-body)}"
        f".vp-swatch.vp-{PART}{{background:linear-gradient(90deg,var(--vp-fill) 50%,var(--vp-base) 50%)}}"
        f".vp-{OUTLINED}.vp-swatch,.vp-swatch.vp-blocked{{background:var(--vp-surface)}}"
        # Narrow screens: a slimmer frame and gaps, so two stages still sit side by side in a 375 px wide window.
        "@media (max-width:760px){.vp{padding:12px 10px 14px}.vp-board{column-gap:12px}}"
    )


def picture_html(picture: Picture) -> str:
    """The picture as one line of HTML (no blank line or indent, which markdown would break on), for
    ``render_html``: a legend with the count of each look, then one column per stage: its heading, its interlocking
    pieces, and whether each of its gates is passed. The gates close the column, so that every stage's first piece
    sits at the same height whatever its number of gates."""
    every_piece = picture.pieces
    deferred = sum(p.status == "DEFERRED" for p in every_piece)
    blocked = sum(p.blocked for p in every_piece)
    keys = [(FILLED, False, "Done", picture.count(FILLED)), (PART, False, "In progress", picture.count(PART)),
            (OUTLINED, False, "Not started", picture.count(OUTLINED) - deferred)]  # these add up to every piece
    if deferred:
        keys.append((OUTLINED, False, "Deferred", deferred))
    if blocked:  # on top of the looks: red outlines, whatever the fill; it counts sprints, not packages (Juno's S4)
        keys.append((PART, True, "Sprints with blocked work", blocked))
    legend = "".join(f'<span class="vp-key">{_swatch(look, alert)}{name} <b>{n}</b></span>'
                     for look, alert, name, n in keys)
    legend += (f"<span>{len(every_piece)} pieces, one per sprint, each marked with its sprint id. Hover a piece for "
               "the sprint's full name.</span>")
    stages = []
    for stage in picture.stages:
        n = len(stage.pieces)
        column = "".join(_piece_html(piece, knob=i < n - 1, layer=n - i) for i, piece in enumerate(stage.pieces))
        gates = "".join(f'<span class="vp-gate{" vp-pass" if gate.passed else ""}">{_esc(gate.line)}</span>'
                        for gate in stage.gates)
        count = f"{stage.done} of {n} done" if n else "no sprint yet"  # a stage that has only its gates so far
        closing = f'<div class="vp-gates">{gates}</div>' if gates else ""  # no backslash in an f-string's {} (3.11)
        stages.append(f'<div class="vp-stage"><div class="vp-head"><b>{_esc(stage.name)}</b><span>{count}</span>'
                      f"</div>{column}{closing}</div>")
    return (f'<style>{stylesheet()}</style><div class="vp" role="group" aria-label="Build picture">'
            f'<div class="vp-legend">{legend}</div><div class="vp-board">{"".join(stages)}</div></div>')
