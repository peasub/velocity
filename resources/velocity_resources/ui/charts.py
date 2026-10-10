"""Altair chart helpers of the V1 dashboard: one shared dark theme, top legends, padded
domains, single-line + area, multi-line, and sign-coloured (P&L) lines.

STATUS: PROVEN in V1 -> PORTED+TESTED

PROVENANCE
    V1 path:   dashboard/dashboard.py - apply_chart_theme (l.2800), top_series_legend (2828),
               line_chart (2855), multi_line_chart (2877), _padded_domain (2898),
               pnl_line_chart (2977), signed_line_chart (2994); commit a454538f.
    V1 tests:  none for these helpers.

CONVENTION (as in V1)
    The DataFrame index is the time axis (or pass ``time_field``); value columns are plotted.

CHANGES MADE IN EXTRACTION (see CHANGELOG)
    * Bug fix - the theme was never applied: V1's ``apply_chart_theme`` ended with
      ``.configure(background=...)``, and Altair's ``configure`` REPLACES the whole config,
      so the view stroke, axis/grid colours and dashes, fonts and legend styling were
      discarded (reproduced with Altair 5.5 and 6.3: only ``background`` survived).
      ``configure`` now runs first.
    * Bug fix - field names: V1 put the column name straight into Vega expressions and
      field strings (``datum.{field} >= 0``), so a column like ``"net bps"`` produced an
      invalid colour condition and a column like ``"ret.5d"`` was read as a NESTED field
      (an empty chart). Columns are now copied to safe internal names; the original name
      is used for titles and tooltips.
    * Bug fix - multi-line colours: with more series than palette colours V1 passed a
      shorter colour range than the domain; colours now cycle explicitly.
    * ``padded_domain``: V1 always padded by at least 0.50 price units (an ETH-scale
      constant that swamps a chart of percentages); the minimum pad is now a parameter
      (default 0). A flat series is still padded by max(|v| * ratio, 1).
    * Time axis format is a parameter (default ``%b %d`` for daily bars; V1 used ``%H:%M``).
    * V1's series-label map (px/tp1/adx ...) replaced by an optional ``labels`` mapping.

KNOWN LIMITATIONS
    * Needs altair (>= 5) and pandas (the ``ui`` extra).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .tokens import DARK, Palette

__all__ = [
    "apply_chart_theme",
    "top_series_legend",
    "padded_domain",
    "line_chart",
    "multi_line_chart",
    "signed_line_chart",
    "pnl_line_chart",
]

FONT = "-apple-system,Helvetica,Arial"


def _alt():
    import altair as alt

    return alt


def apply_chart_theme(chart: Any, height: int = 260, pad_right: int = 16, palette: Palette = DARK) -> Any:
    """Apply the shared dark theme. ``pad_right`` can be widened for end-of-line labels."""
    p = palette
    # .configure() REPLACES the whole config, so it must come first. V1 called it last,
    # which silently discarded the view/axis/legend styling below.
    return (chart
            .properties(height=height, padding={"left": 12, "right": pad_right, "top": 10, "bottom": 10},
                        autosize={"type": "fit", "contains": "padding"})
            .configure(background=p.panel)
            .configure_view(stroke=p.line, strokeWidth=1)
            .configure_axis(gridColor=p.line, gridOpacity=0.5, gridDash=[2, 3], domainColor=p.line2,
                            tickColor=p.line2, labelColor=p.ink2, titleColor=p.ink2, labelFontSize=10,
                            titleFontSize=11, titleFontWeight=500, labelPadding=8, titlePadding=10,
                            labelFont=FONT, titleFont=FONT)
            .configure_legend(labelColor=p.ink2, titleColor=p.ink3, labelFontSize=11, symbolSize=80,
                              orient="top", titleOrient="top", padding=8))


def top_series_legend(columns: int = 3, palette: Palette = DARK) -> Any:
    """Horizontal legend above the plot (V1 style)."""
    return _alt().Legend(title=None, orient="top", direction="horizontal", columns=max(1, int(columns)),
                         offset=6, padding=0, symbolSize=90, labelColor=palette.ink2, labelFontSize=11)


def padded_domain(values: Any, pad_ratio: float = 0.08, min_pad: float = 0.0) -> Optional[List[float]]:
    """``[lo - pad, hi + pad]`` over the finite numeric values; ``None`` if there are none.
    ``pad = max((hi - lo) * pad_ratio, min_pad)``; a flat series uses ``max(|v| * pad_ratio, 1)``."""
    import pandas as pd

    vals = pd.to_numeric(pd.Series(values), errors="coerce")
    vals = vals.replace([math.inf, -math.inf], math.nan).dropna()
    if vals.empty:
        return None
    lo, hi = float(vals.min()), float(vals.max())
    pad = max(abs(lo) * pad_ratio, 1.0) if lo == hi else max((hi - lo) * pad_ratio, float(min_pad))
    return [lo - pad, hi + pad]


def _frame(df: Any, fields: Sequence[str], time_field: Optional[str]) -> Tuple[Any, Dict[str, str]]:
    """Copy ``df`` to columns ``ts, v0, v1, ...``; return (frame, {safe_name: original})."""
    import pandas as pd

    missing = [f for f in fields if f not in df.columns]
    if missing:
        raise KeyError(f"missing columns: {missing}")
    ts = df[time_field] if time_field is not None else df.index
    out = pd.DataFrame({"ts": list(ts)})
    names: Dict[str, str] = {}
    for i, f in enumerate(fields):
        safe = f"v{i}"
        out[safe] = list(pd.to_numeric(df[f], errors="coerce"))
        names[safe] = str(f)
    return out, names


def _x(time_format: str) -> Any:
    alt = _alt()
    return alt.X("ts:T", title=None, axis=alt.Axis(format=time_format, labelAngle=0))


def line_chart(df: Any, y_field: str, y_title: str, color: Optional[str] = None, height: int = 260,
               domain: Optional[Sequence[float]] = None, baseline: Optional[float] = None, *,
               time_field: Optional[str] = None, time_format: str = "%b %d",
               tooltip_time_format: str = "%Y-%m-%d %H:%M", value_format: str = ".3f",
               palette: Palette = DARK) -> Any:
    """Single series: smooth line + subtle area; optional dashed baseline rule."""
    alt = _alt()
    import pandas as pd

    data, _ = _frame(df, [y_field], time_field)
    stroke = color or palette.neutral
    scale = alt.Scale(domain=list(domain), zero=False) if domain else alt.Scale(zero=False)
    base = alt.Chart(data).encode(
        x=_x(time_format),
        y=alt.Y("v0:Q", title=y_title, scale=scale),
        tooltip=[alt.Tooltip("ts:T", title="time", format=tooltip_time_format),
                 alt.Tooltip("v0:Q", title=y_title, format=value_format)],
    )
    layers = base.mark_area(opacity=0.12, color=stroke, interpolate="monotone") + \
        base.mark_line(color=stroke, strokeWidth=1.6, interpolate="monotone")
    if baseline is not None:
        ref = alt.Chart(pd.DataFrame({"y": [baseline]})).mark_rule(
            color=palette.ink3, strokeDash=[2, 3], opacity=0.5).encode(y="y:Q")
        layers = ref + layers
    return apply_chart_theme(layers, height=height, palette=palette)


def multi_line_chart(df: Any, fields: Sequence[str], y_title: str, colors: Optional[Sequence[str]] = None,
                     height: int = 260, domain: Optional[Sequence[float]] = None, legend: bool = True, *,
                     labels: Optional[Mapping[str, str]] = None, time_field: Optional[str] = None,
                     time_format: str = "%b %d", tooltip_time_format: str = "%Y-%m-%d %H:%M",
                     value_format: str = ".3f", palette: Palette = DARK) -> Any:
    """Several series on one axis with a top legend; colours cycle if there are more series."""
    alt = _alt()
    if not fields:
        raise ValueError("fields must not be empty")
    data, names = _frame(df, fields, time_field)
    long = data.melt("ts", var_name="safe", value_name="value").dropna()
    shown = {safe: str((labels or {}).get(orig, orig)) for safe, orig in names.items()}
    long["series"] = long["safe"].map(shown)
    base_colors = list(colors) if colors else [palette.green, palette.red, palette.neutral, palette.amber, palette.blue]
    domain_labels = [shown[f"v{i}"] for i in range(len(fields))]
    rng = [base_colors[i % len(base_colors)] for i in range(len(fields))]
    chart = alt.Chart(long).mark_line(strokeWidth=1.6, interpolate="monotone").encode(
        x=_x(time_format),
        y=alt.Y("value:Q", title=y_title, scale=alt.Scale(domain=list(domain)) if domain else alt.Undefined),
        color=alt.Color("series:N", scale=alt.Scale(domain=domain_labels, range=rng),
                        legend=top_series_legend(columns=len(fields), palette=palette) if legend else None),
        tooltip=[alt.Tooltip("ts:T", title="time", format=tooltip_time_format),
                 alt.Tooltip("series:N", title="series"), alt.Tooltip("value:Q", format=value_format)],
    )
    return apply_chart_theme(chart, height=height, palette=palette)


def signed_line_chart(df: Any, y_field: str, y_title: str, domain: Optional[Sequence[float]] = None,
                      height: int = 260, *, time_field: Optional[str] = None, time_format: str = "%b %d",
                      tooltip_time_format: str = "%Y-%m-%d %H:%M", value_format: str = "+.3f",
                      area_opacity: float = 0.15, stroke_width: float = 1.6, palette: Palette = DARK) -> Any:
    """Line + area coloured green at/above zero and red below, with a dashed zero rule."""
    alt = _alt()
    import pandas as pd

    data, _ = _frame(df, [y_field], time_field)
    y_enc = alt.Y("v0:Q", title=y_title, scale=alt.Scale(domain=list(domain)) if domain else alt.Undefined)
    color_cond = alt.condition("datum.v0 >= 0", alt.value(palette.green), alt.value(palette.red))
    base = alt.Chart(data).encode(
        x=_x(time_format), y=y_enc,
        tooltip=[alt.Tooltip("ts:T", title="time", format=tooltip_time_format),
                 alt.Tooltip("v0:Q", title=y_title, format=value_format)],
    )
    area = base.mark_area(opacity=area_opacity, interpolate="monotone").encode(color=color_cond)
    line = base.mark_line(strokeWidth=stroke_width, interpolate="monotone").encode(color=color_cond)
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=palette.ink3, strokeDash=[2, 3], opacity=0.5).encode(y="y:Q")
    return apply_chart_theme(zero + area + line, height=height, palette=palette)


def pnl_line_chart(df: Any, y_field: str, y_title: str, height: int = 280, **kwargs: Any) -> Any:
    """V1's P&L variant of ``signed_line_chart`` (slightly stronger area and stroke)."""
    kwargs.setdefault("area_opacity", 0.18)
    kwargs.setdefault("stroke_width", 1.8)
    return signed_line_chart(df, y_field, y_title, height=height, **kwargs)
