"""The build picture (S04-P11): Velocity drawn as one system of jigsaw pieces, one per sprint, grouped by build stage
in build order, each filling in as its sprint's packages finish.

Operator, Inbox, 2026-10-14: "dvelop a graphic visual completion of pieces being completed like a puzzle being
completed or modlule bing installed on a system. something easily representing the staut of the project in the
development progress tab of dashbaord." Requirements DE-3 (the V1 dashboard design rebuilt for stocks) and DE-4
(small typed modules; telemetry with no side effects).

Pure and read-only, like build_progress.py, and standard library only until it draws: ``build_picture`` turns the
sprint rows of ``build_progress.summarize`` (the board's rules) into pieces, and ``picture_html`` draws them as inline
SVG in the dashboard's palette (velocity_resources.ui). Nothing here reads a file, opens a connection or imports
Streamlit; app.py renders the markup. A piece's percentage is ``SprintRow.percent``, the same number as its sprint's
bar, so the page has one progress rule. A filled piece means its packages are finished, not that its results are good
or its gate is passed, so under each stage's heading the plan's gates for that stage say whether they are passed
(Juno's S04-P11 review, S1).

Readable in light and dark themes and in a narrow window: the picture brings its own surface and text colours (the
dashboard's tokens, with the DARK palette as fallback), so it never takes a text colour from the page's theme; its
pieces have a fixed size, so the text never shrinks, and the stages wrap onto new rows instead.
"""
from __future__ import annotations

import functools
import html
import itertools
import math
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

PIECE_W, PIECE_H = 150, 56  # px, fixed: two stages side by side still fit a 375 px wide window
_STROKE = 1.5
_HALF = _STROKE / 2  # outlines sit half a stroke inside the box, so they are never cut
_R = 8  # corner radius
_KNOB_R, _KNOB_DROP = 8, 4  # a knob: the part outside the piece of a circle whose centre is 4 px below its bottom edge
_KNOB_HALF = math.sqrt(_KNOB_R ** 2 - _KNOB_DROP ** 2)  # half the knob's neck, along the edge
_GAP = 4  # px of surface between two pieces of a stage, and around a knob where it fits the piece below
_KNOB_SPACE = math.ceil(_KNOB_DROP + _KNOB_R - _HALF + (_STROKE + 2 * _GAP) / 2)  # px under the body: knob and gap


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
    done = {row.id for row in rows if row.status == "DONE"}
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


def _n(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".")


# The knob's edge, from the right end of its neck, round below the bottom edge, to its left end; and the ring of
# surface colour drawn along it first: a gap around the knob, cut into the piece below.
_NECK_RIGHT = f"{_n(PIECE_W / 2 + _KNOB_HALF)},{_n(PIECE_H - _HALF)}"
_KNOB_ARC = f"A{_KNOB_R},{_KNOB_R} 0 1 1 {_n(PIECE_W / 2 - _KNOB_HALF)},{_n(PIECE_H - _HALF)}"
_RING = f'<path class="vp-ring" d="M{_NECK_RIGHT}{_KNOB_ARC}"/>'


def _outline(knob: bool) -> str:
    """The piece's edge, clockwise from the top-left corner: a rounded box, with a knob in the middle of the bottom
    edge when another piece of the stage sits below."""
    x0, y0, x1, y1, r = _HALF, _HALF, PIECE_W - _HALF, PIECE_H - _HALF, _R
    d = (f"M{_n(x0 + r)},{_n(y0)}H{_n(x1 - r)}A{r},{r} 0 0 1 {_n(x1)},{_n(y0 + r)}"
         f"V{_n(y1 - r)}A{r},{r} 0 0 1 {_n(x1 - r)},{_n(y1)}")
    if knob:
        d += f"H{_n(PIECE_W / 2 + _KNOB_HALF)}{_KNOB_ARC}"
    return d + f"H{_n(x0 + r)}A{r},{r} 0 0 1 {_n(x0)},{_n(y1 - r)}V{_n(y0 + r)}A{r},{r} 0 0 1 {_n(x0 + r)},{_n(y0)}Z"


def fill_edge(percent: int) -> float:
    """Where the fill of a part-filled piece ends, in px from the piece's left side: ``percent`` of its width."""
    return _HALF + (PIECE_W - 2 * _HALF) * percent / 100


def _piece_svg(piece: Piece, knob: bool, layer: int, clip: str) -> str:
    """One piece. ``layer`` puts it above the piece below, which its knob overlaps; ``clip`` is a page-unique id."""
    height = PIECE_H + (_KNOB_SPACE if knob else 0)
    look = f"vp-piece vp-{piece.look}" + (" vp-blocked" if piece.blocked else "")
    outline = _outline(knob)
    out = [f'<svg class="{look}" data-sprint="{_esc(piece.sprint)}" role="img" aria-label="{_esc(piece.title)}" '
           f'width="{PIECE_W}" height="{height}" viewBox="0 0 {PIECE_W} {height}" style="z-index:{layer}">'
           f"<title>{_esc(piece.title)}</title>"]
    if knob:
        out.append(_RING)
    out.append(f'<path class="vp-body" d="{outline}"/>')
    if piece.look == PART and piece.percent > 0:  # the done share, from the left, inside the piece's own outline
        edge = fill_edge(piece.percent)
        out.append(f'<clipPath id="{clip}"><path d="{outline}"/></clipPath><g clip-path="url(#{clip})">'
                   f'<rect class="vp-bar" width="{_n(edge)}" height="{height}"/>'
                   f'<line class="vp-end" x1="{_n(edge - 1)}" y1="0" x2="{_n(edge - 1)}" y2="{height}"/></g>')
    out.append(f'<path class="vp-edge" d="{outline}"/>')
    out.append(f'<text class="vp-name" x="12" y="23">{_esc(piece.label)}</text>'
               f'<text class="vp-note" x="12" y="41">{_esc(piece.caption)}</text>'
               f'<text class="vp-note vp-id" x="{PIECE_W - 12}" y="41">{_esc(corner_id(piece.sprint))}</text></svg>')
    return "".join(out)


def _swatch(look: str, blocked: bool = False) -> str:
    """The legend's small sample of a look; blocked work is shown by its red outline alone."""
    box = 'x="0.75" y="0.75" width="24.5" height="14.5" rx="4"'
    bar = ('<rect class="vp-bar" x="0.75" y="0.75" width="13" height="14.5" rx="4"/>'
           if look == PART and not blocked else "")
    return (f'<svg class="vp-swatch vp-{look}{" vp-blocked" if blocked else ""}" width="26" height="16" '
            f'viewBox="0 0 26 16" aria-hidden="true"><rect class="vp-body" {box}/>{bar}'
            f'<rect class="vp-edge" {box}/></svg>')


@functools.cache
def stylesheet() -> str:
    """The picture's CSS. Every colour is a dashboard token (velocity_resources.ui.build_css) with the DARK palette's
    value as fallback, so the picture follows the palette the page injects and still reads without it."""
    from velocity_resources.ui.tokens import DARK  # here, so that building the pieces needs the standard library only

    def var(field: str) -> str:
        return f"var(--{field.replace('_', '-')},{getattr(DARK, field)})"

    return (
        ".vp{"
        f"--vp-surface:{var('panel')};--vp-base:{var('panel2')};--vp-line:{var('line')};--vp-ink:{var('ink')};"
        f"--vp-ink2:{var('ink2')};--vp-todo:{var('ink3')};--vp-done:{var('green')};--vp-fill:{var('green_soft')};"
        f"--vp-part:{var('amber')};--vp-alert:{var('red')};"
        "background:var(--vp-surface);color:var(--vp-ink);border:1px solid var(--vp-line);border-radius:8px;"
        "padding:14px 16px 16px;margin:4px 0 12px;width:fit-content;max-width:100%;box-sizing:border-box}"
        ".vp-legend{display:flex;flex-wrap:wrap;align-items:center;gap:6px 18px;margin:0 0 14px;font-size:.78rem;"
        "color:var(--vp-ink2)}"
        ".vp-key{display:inline-flex;align-items:center;gap:6px}.vp-key b{color:var(--vp-ink);font-weight:600}"
        ".vp-board{display:flex;flex-wrap:wrap;align-items:flex-start;gap:18px 20px}"
        f".vp-stage{{flex:0 0 auto;width:{PIECE_W}px;max-width:100%}}"
        ".vp-head{margin:0 0 8px;line-height:1.3}.vp-head b{display:block;color:var(--vp-ink);font-size:.78rem;"
        "font-weight:600}.vp-head span{display:block;color:var(--vp-ink2);font-size:.72rem}"
        ".vp-piece{display:block;position:relative;max-width:100%;height:auto;overflow:visible}"
        f".vp-piece+.vp-piece{{margin-top:-{_KNOB_SPACE - _GAP}px}}.vp-piece:hover{{filter:brightness(1.25)}}"
        f".vp-ring{{fill:none;stroke:var(--vp-surface);stroke-width:{_n(_STROKE + 2 * _GAP)}}}"
        f".vp-{FILLED} .vp-body{{fill:var(--vp-fill)}}.vp-{PART} .vp-body{{fill:var(--vp-base)}}"
        f".vp-{OUTLINED} .vp-body{{fill:var(--vp-surface)}}.vp-bar{{fill:var(--vp-fill)}}"
        ".vp-end{stroke:var(--vp-done);stroke-width:2}"
        f".vp-edge{{fill:none;stroke-width:{_n(_STROKE)}}}.vp-{FILLED} .vp-edge{{stroke:var(--vp-done)}}"
        f".vp-{PART} .vp-edge{{stroke:var(--vp-part)}}"
        f".vp-{OUTLINED} .vp-edge{{stroke:var(--vp-todo);stroke-dasharray:5 4}}"
        f".vp-swatch.vp-{OUTLINED} .vp-edge{{stroke-dasharray:3 2}}"
        # Blocked work: more specific than every look's edge rule, so the red outline never depends on rule order.
        ".vp-piece.vp-blocked .vp-edge,.vp-swatch.vp-blocked .vp-edge{stroke:var(--vp-alert)}"
        ".vp-name{font-size:13px;font-weight:600;fill:var(--vp-ink)}.vp-note{font-size:12px;fill:var(--vp-ink)}"
        f".vp-{OUTLINED} .vp-name,.vp-{OUTLINED} .vp-note{{fill:var(--vp-ink2)}}.vp-id{{text-anchor:end}}"
        # Narrow screens: a slimmer frame, so two stages still sit side by side in a 375 px wide window.
        "@media (max-width:760px){.vp{padding:12px 10px 14px}.vp-board{column-gap:14px}}"
    )


def picture_html(picture: Picture) -> str:
    """The picture as one line of HTML with inline SVG (no blank line or indent, which markdown would break on), for
    ``render_html``: a legend with the count of each look, then one column of interlocking pieces per stage, under
    the stage's heading and whether each of its gates is passed."""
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
    clips, stages = itertools.count(), []
    for stage in picture.stages:
        n = len(stage.pieces)
        column = "".join(_piece_svg(piece, knob=i < n - 1, layer=n - i, clip=f"vp-clip-{next(clips)}")
                         for i, piece in enumerate(stage.pieces))
        gates = "".join(f"<span>{_esc(gate.line)}</span>" for gate in stage.gates)
        count = f"{stage.done} of {n} done" if n else "no sprint yet"  # a stage that has only its gates so far
        stages.append(f'<div class="vp-stage"><div class="vp-head"><b>{_esc(stage.name)}</b>'
                      f"<span>{count}</span>{gates}</div>{column}</div>")
    return (f'<style>{stylesheet()}</style><div class="vp" role="group" aria-label="Build picture">'
            f'<div class="vp-legend">{legend}</div><div class="vp-board">{"".join(stages)}</div></div>')
