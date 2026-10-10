"""HTML components of the V1 operator dashboard: pills, progress bars, section headers,
chart headers, stat-chip rows, context cards, the hero status card and the
metric-with-help tile. Pure HTML builders (testable without Streamlit) plus thin
``render_*`` / ``st``-calling helpers.

STATUS: PROVEN in V1 -> PORTED+TESTED

PROVENANCE
    V1 path:   dashboard/dashboard.py - pill (l.2776), bar (2783), section (2794),
               stat_chip_row (3030), chart_header (3238), render_ctx_card (3312), the hero
               markup (9428) and the ``st.metric(..., help=...)`` tiles (7379); commit a454538f.
    V1 tests:  none for these helpers.

CHANGES MADE IN EXTRACTION (see CHANGELOG)
    * Bug fix - HTML injection: V1's ``pill``, ``section`` and ``stat_chip_row`` (and the
      value/sub of ``render_ctx_card``) inserted text unescaped into ``unsafe_allow_html``
      markdown; a ticker note or broker message containing ``<`` broke or injected markup.
      All text is escaped by default; ``raw_html=True`` opts out where markup is intended.
    * Bug fix - ``bar(nan)`` rendered a FULL bar (``min(1.0, nan)`` is 1.0 in Python), so an
      unknown value looked like 100%. Non-finite and ``None`` now render empty.
    * Colours inserted into ``style=`` attributes are validated (hex, ``var(--token)`` or a
      palette token name); anything else raises ``ValueError``.
    * The hero card is a generic two-panel builder (``HeroPanel``) instead of V1's
      bot-specific f-string; ``metric_with_help`` wraps the V1 tile pattern.

KNOWN LIMITATIONS
    * The classes need ``inject_css()`` (``ui.tokens.build_css``) to look right.
"""
from __future__ import annotations

import html
import math
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional, Sequence, Tuple

from .tokens import DARK, Palette, build_css

__all__ = [
    "safe_color",
    "direction_class",
    "pill",
    "pills",
    "bar",
    "section_html",
    "chart_header_html",
    "stat_chip_row",
    "ctx_card_html",
    "HeroPanel",
    "hero_html",
    "version_pill",
    "inject_css",
    "render_html",
    "section",
    "chart_header",
    "ctx_card",
    "metric_with_help",
]

_HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_VAR_RE = re.compile(r"^var\(--[a-z0-9-]+\)$")
_PILL_CLASSES = {"", "green", "red", "grey", "amber"}
_CARD_CLASSES = {"", "green", "red", "grey"}


def _esc(text: Any) -> str:
    return html.escape("" if text is None else str(text), quote=True)


def safe_color(value: str, palette: Palette = DARK) -> str:
    """Return a CSS colour that is safe inside ``style=``: ``#rgb``/``#rrggbb``/``#rrggbbaa``,
    ``var(--token)`` or a palette field name (e.g. ``"green"``)."""
    text = str(value).strip()
    if _HEX_RE.match(text) or _VAR_RE.match(text):
        return text
    tokens = palette.as_dict()
    if text in tokens:
        return tokens[text]
    raise ValueError(f"unsafe or unknown colour: {value!r}")


def direction_class(value: Optional[float]) -> str:
    """``up`` / ``down`` / ``flat`` CSS class for a signed number (NaN/None -> flat)."""
    try:
        v = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "flat"
    if not math.isfinite(v) or v == 0:
        return "flat"
    return "up" if v > 0 else "down"


def pill(text: Any, cls: str = "", dot: bool = True, *, raw_html: bool = False) -> str:
    """Status pill. ``cls`` in {"", "green", "red", "grey", "amber"}."""
    if cls not in _PILL_CLASSES:
        raise ValueError(f"unknown pill class: {cls!r}")
    klass = "pill" + (f" {cls}" if cls else "") + (" dot" if dot else "")
    body = str(text) if raw_html else _esc(text)
    return f"<span class='{klass}'>{body}</span>"


def pills(items: Iterable[Tuple[Any, str]]) -> str:
    """Several pills: ``[(text, cls), ...]``."""
    return "".join(pill(text, cls) for text, cls in items)


def bar(pct: Optional[float], color: str, palette: Palette = DARK) -> str:
    """Thin progress bar; ``pct`` is a 0..1 fraction (clamped). Non-finite/None -> empty."""
    try:
        frac = float(pct) if pct is not None else 0.0
    except (TypeError, ValueError):
        frac = 0.0
    if not math.isfinite(frac):
        frac = 0.0
    width = max(0.0, min(1.0, frac)) * 100
    track = safe_color(palette.line, palette)
    fill = safe_color(color, palette)
    return (f"<div style='background:{track};height:6px;border-radius:3px;overflow:hidden;margin-top:6px;'>"
            f"<div style='width:{width:.1f}%;height:100%;background:{fill};border-radius:3px;'></div></div>")


def section_html(title: Any, explainer: Any = "") -> str:
    """Section header with an optional one-line explainer."""
    hint = f"<span class='sec-help'>{_esc(explainer)}</span>" if explainer else ""
    return f"<div class='sec'><span>{_esc(title)}</span>{hint}</div>"


def chart_header_html(title: Any, explain: Any) -> str:
    """Title + plain-language explainer above a chart."""
    return (f"<div class='chart-title'><div>{_esc(title)}</div>"
            f"<div class='chart-help'>{_esc(explain)}</div></div>")


def stat_chip_row(*chips: Sequence[Any], palette: Palette = DARK) -> str:
    """One row of coloured-dot chips: each chip is ``(dot_color, label, value[, state])``.
    The dot carries the series hue; label, value and state use the ink tokens."""
    spans = []
    for chip in chips:
        if len(chip) < 3:
            raise ValueError("chip needs (dot_color, label, value[, state])")
        dot = safe_color(chip[0], palette)
        state = chip[3] if len(chip) > 3 and chip[3] else ""
        state_html = f" · {_esc(state)}" if state else ""
        spans.append(f"<span><b style='color:{dot}'>&#9679;</b> {_esc(chip[1])} "
                     f"<b style='color:var(--ink)'>{_esc(chip[2])}</b>{state_html}</span>")
    return ("<div style='display:flex;flex-wrap:wrap;gap:18px;margin:2px 0 8px;"
            "color:var(--ink2);font-size:.72rem'>" + "".join(spans) + "</div>")


def ctx_card_html(title: Any, value: Any, sub: Any = "", cls: str = "", *, raw_html: bool = False) -> str:
    """Context card (label, big value, explanation). ``cls`` adds a green/red/grey accent."""
    if cls not in _CARD_CLASSES:
        raise ValueError(f"unknown card class: {cls!r}")
    value_html = str(value) if raw_html else _esc(value)
    sub_html = str(sub) if raw_html else _esc(sub)
    return (f"<div class='ctx-card {cls}'><div class='ctx-label'>{_esc(title)}</div>"
            f"<div class='ctx-value'>{value_html}</div><div class='ctx-sub'>{sub_html}</div></div>")


def version_pill(label: Any, value: Any) -> str:
    """Small pill with a green dot: ``<span>LABEL</span> value`` (V1's version badge)."""
    return f"<span class='version-pill'><span>{_esc(label)}</span>{_esc(value)}</span>"


@dataclass(frozen=True)
class HeroPanel:
    """One side of the hero card. ``rows`` are rows of up to four ``(label, value)`` minis;
    ``value_cls`` is "", "up", "down" or "flat"; ``badge`` is pre-built HTML (e.g. a
    ``version_pill``) shown top-right."""
    label: str
    value: str
    sub: str = ""
    value_cls: str = ""
    rows: Tuple[Tuple[Tuple[str, str], ...], ...] = field(default_factory=tuple)
    badge: str = ""


def _panel_html(p: HeroPanel) -> str:
    if p.value_cls not in ("", "up", "down", "flat"):
        raise ValueError(f"unknown value class: {p.value_cls!r}")
    head = (f"<div class='hero-head'><div class='hero-label'>{_esc(p.label)}</div>{p.badge}</div>"
            if p.badge else f"<div class='hero-label'>{_esc(p.label)}</div>")
    rows = ""
    for row in p.rows:
        cells = "".join(f"<div><div class='mini-label'>{_esc(k)}</div><div class='mini-value'>{_esc(v)}</div></div>"
                        for k, v in row[:4])
        rows += f"<div class='hero-row'>{cells}</div>"
    sub = f"<div class='hero-sub'>{_esc(p.sub)}</div>" if p.sub else ""
    return f"{head}<div class='hero-value {p.value_cls}'>{_esc(p.value)}</div>{sub}{rows}"


def hero_html(left: HeroPanel, right: Optional[HeroPanel] = None, pills_html: str = "") -> str:
    """The status card shown at the top of every page (two panels side by side)."""
    if right is None:
        grid = f"<div>{_panel_html(left)}</div>"
        body = f"<div class='hero'>{grid}"
    else:
        body = (f"<div class='hero'><div class='hero-grid'><div class='hero-left'>{_panel_html(left)}</div>"
                f"<div>{_panel_html(right)}</div></div>")
    footer = f"<div style='margin-top:18px'>{pills_html}</div>" if pills_html else ""
    return body + footer + "</div>"


# ---------------------------------------------------------------- Streamlit wrappers


def _st():
    import streamlit as st  # imported lazily: the HTML builders above need no Streamlit

    return st


def inject_css(palette: Palette = DARK) -> None:
    """Install the dashboard stylesheet on the current page (call once, near the top)."""
    _st().markdown(build_css(palette), unsafe_allow_html=True)


def render_html(markup: str) -> None:
    _st().markdown(markup, unsafe_allow_html=True)


def section(title: Any, explainer: Any = "") -> None:
    render_html(section_html(title, explainer))


def chart_header(title: Any, explain: Any) -> None:
    render_html(chart_header_html(title, explain))


def ctx_card(title: Any, value: Any, sub: Any = "", cls: str = "", *, raw_html: bool = False) -> None:
    render_html(ctx_card_html(title, value, sub, cls, raw_html=raw_html))


def metric_with_help(container: Any, label: str, value: Any, *, help: str, delta: Any = None) -> Any:
    """V1's metric tile: ``container.metric(label, value, delta, help=...)``. ``help`` is
    required - every number on the page explains itself (the ``?`` tooltip)."""
    if not help or not str(help).strip():
        raise ValueError("metric_with_help needs a non-empty help text")
    return container.metric(label, value, delta, help=help)
