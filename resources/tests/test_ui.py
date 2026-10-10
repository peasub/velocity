"""Tests for velocity_resources.ui (tokens, components, charts) and the demo app.

V1 had no tests for its dashboard helpers; these are new. Regression tests name the V1
behaviour they guard against.
"""
from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import pytest

from velocity_resources.ui import (
    DARK,
    HeroPanel,
    Palette,
    bar,
    build_css,
    chart_header_html,
    ctx_card_html,
    direction_class,
    hero_html,
    metric_with_help,
    pill,
    pills,
    safe_color,
    section_html,
    stat_chip_row,
    version_pill,
)

ROOT = Path(__file__).resolve().parents[1]


def _balanced(markup: str) -> bool:
    return markup.count("<div") == markup.count("</div>") and markup.count("<span") == markup.count("</span>")


# ---------------------------------------------------------------- tokens


def test_css_carries_every_token_and_v1_values():
    css = build_css()
    for value in DARK.as_dict().values():
        assert value in css
    assert DARK.bg == "#08090b" and DARK.green == "#2f9f66" and DARK.red == "#d35050" and DARK.blue == "#6ea8d8"
    for cls in (".hero", ".pill", ".sec", ".ctx-card", ".chart-title", ".feed-card", ".src-tile", "@media (max-width: 760px)"):
        assert cls in css
    assert css.count("{") == css.count("}")


def test_palette_is_frozen_and_overridable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        DARK.bg = "#000"  # type: ignore[misc]
    custom = Palette(green="#00aa00")
    assert "#00aa00" in build_css(custom)


# ---------------------------------------------------------------- components


def test_safe_color():
    assert safe_color("#abc") == "#abc" and safe_color("#A1B2C3") == "#A1B2C3"
    assert safe_color("var(--green)") == "var(--green)"
    assert safe_color("green") == DARK.green
    for bad in ("red;background:url(x)", "#12345", "javascript:alert(1)", "rgb(1,2,3)", "var(--x);"):
        with pytest.raises(ValueError):
            safe_color(bad)


def test_pill_escapes_text_and_validates_class():
    # Regression: V1 inserted pill text unescaped into unsafe_allow_html markdown.
    out = pill("<b>AAPL</b> & co")
    assert "&lt;b&gt;AAPL&lt;/b&gt; &amp; co" in out and "<b>" not in out
    assert pill("ok", "green") == "<span class='pill green dot'>ok</span>"
    assert pill("ok", dot=False) == "<span class='pill'>ok</span>"
    assert pill("<i>x</i>", raw_html=True).count("<i>") == 1
    with pytest.raises(ValueError):
        pill("x", "green' onclick='x")
    assert pills([("a", "green"), ("b", "red")]).count("<span") == 2


@pytest.mark.parametrize("pct, width", [(float("nan"), "0.0%"), (None, "0.0%"), (float("inf"), "0.0%"),
                                        (1.5, "100.0%"), (-1, "0.0%"), (0.4, "40.0%"), ("bad", "0.0%")])
def test_bar_clamps_and_never_shows_unknown_as_full(pct, width):
    # Regression: V1 bar(nan) rendered width 100.0% (min(1.0, nan) == 1.0 in Python).
    assert f"width:{width}" in bar(pct, "green")


def test_bar_rejects_unsafe_colour():
    with pytest.raises(ValueError):
        bar(0.5, "red;position:fixed")


def test_section_and_chart_header_escape():
    out = section_html("P&L <today>", "a < b")
    assert "P&amp;L &lt;today&gt;" in out and "a &lt; b" in out
    assert "sec-help" not in section_html("Only title")
    assert "&lt;script&gt;" in chart_header_html("<script>", "x")


def test_stat_chip_row():
    out = stat_chip_row(("green", "RSI", "71.2", "overbought"), ("#6ea8d8", "<ATR>", "2.1"))
    assert "&lt;ATR&gt;" in out and "· overbought" in out and DARK.green in out
    with pytest.raises(ValueError):
        stat_chip_row(("green", "only two"))
    with pytest.raises(ValueError):
        stat_chip_row(("url(javascript:x)", "a", "b"))


def test_ctx_card_escapes_by_default():
    out = ctx_card_html("Trend", "<b>Up</b>", "a & b", "green")
    assert "&lt;b&gt;Up&lt;/b&gt;" in out and "a &amp; b" in out and "ctx-card green" in out
    assert "<b>Up</b>" in ctx_card_html("Trend", "<b>Up</b>", raw_html=True)
    with pytest.raises(ValueError):
        ctx_card_html("t", "v", cls="purple")


def test_hero_two_panels_and_one_panel_are_balanced():
    left = HeroPanel("Equity", "$100", "sub <x>", "up", rows=((("Cash", "$1"), ("Pos", "2")),))
    right = HeroPanel("Health", "OK", badge=version_pill("version", "v0.1"))
    two = hero_html(left, right, pill("PAPER", "amber"))
    assert _balanced(two) and "hero-grid" in two and "hero-value up" in two and "sub &lt;x&gt;" in two
    assert "version-pill" in two and "PAPER" in two
    one = hero_html(left)
    assert _balanced(one) and "hero-grid" not in one
    with pytest.raises(ValueError):
        hero_html(HeroPanel("x", "y", value_cls="sideways"))


def test_direction_class():
    assert [direction_class(v) for v in (1, -0.5, 0, None, float("nan"), "x")] == ["up", "down", "flat", "flat", "flat", "flat"]


def test_metric_with_help_requires_help_and_passes_it():
    calls = []

    class Box:
        def metric(self, label, value, delta=None, **kw):
            calls.append((label, value, delta, kw))

    metric_with_help(Box(), "Net", "+10", help="explained", delta="+1")
    assert calls == [("Net", "+10", "+1", {"help": "explained"})]
    with pytest.raises(ValueError):
        metric_with_help(Box(), "Net", "+10", help="  ")


# ---------------------------------------------------------------- charts

alt = pytest.importorskip("altair")
pd = pytest.importorskip("pandas")

from velocity_resources.ui.charts import (  # noqa: E402
    line_chart,
    multi_line_chart,
    padded_domain,
    pnl_line_chart,
    signed_line_chart,
)


def _frame(columns, n=10):
    idx = pd.date_range("2026-09-01", periods=n, freq="B")
    return pd.DataFrame({c: [float(i * (k + 1)) - 3 for i in range(n)] for k, c in enumerate(columns)}, index=idx)


def _walk(obj, key):
    """Yield every value stored under ``key`` anywhere in a nested dict/list."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key:
                yield v
            yield from _walk(v, key)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v, key)


def test_theme_config_survives_and_titles_are_kept():
    # Regression: V1 ended apply_chart_theme with .configure(background=...), which replaced
    # the whole config; only "background" (and Altair's default view) survived.
    spec = line_chart(_frame(["close"]), "close", "USD", baseline=0.0).to_dict()
    config = spec["config"]
    assert config["background"] == DARK.panel
    assert config["axis"]["gridColor"] == DARK.line and config["axis"]["gridDash"] == [2, 3]
    assert config["legend"]["orient"] == "top"
    assert config["view"]["stroke"] == DARK.line
    assert "USD" in list(_walk(spec, "title"))


def test_field_names_with_spaces_and_dots_are_safe():
    # Regression: V1 wrote f"datum.{field} >= 0" and used the raw name as a Vega field, so
    # "net bps" broke the colour condition and "ret.5d" was read as a nested field.
    spec = signed_line_chart(_frame(["net bps"]), "net bps", "Net (bps)").to_dict()
    tests = list(_walk(spec, "test"))
    assert tests and all(t == "datum.v0 >= 0" for t in tests)
    fields = set(_walk(spec, "field"))
    assert "net bps" not in fields and "v0" in fields
    spec2 = line_chart(_frame(["ret.5d"]), "ret.5d", "5-day return").to_dict()
    assert "ret.5d" not in set(_walk(spec2, "field"))


def test_multi_line_colours_cycle_for_many_series():
    # Regression: V1 passed a 5-colour range for any number of series.
    cols = [f"S{i}" for i in range(7)]
    spec = multi_line_chart(_frame(cols), cols, "Index").to_dict()
    scales = [s for s in _walk(spec, "scale") if isinstance(s, dict) and "range" in s]
    assert scales and len(scales[0]["range"]) == len(scales[0]["domain"]) == 7


def test_multi_line_labels_and_missing_columns():
    spec = multi_line_chart(_frame(["a", "b"]), ["a", "b"], "y", labels={"a": "Alpha"}).to_dict()
    scales = [s for s in _walk(spec, "scale") if isinstance(s, dict) and "domain" in s and "range" in s]
    assert scales[0]["domain"] == ["Alpha", "b"]
    with pytest.raises(KeyError):
        multi_line_chart(_frame(["a"]), ["a", "zzz"], "y")
    with pytest.raises(ValueError):
        multi_line_chart(_frame(["a"]), [], "y")


def test_pnl_chart_is_the_stronger_signed_variant():
    spec = pnl_line_chart(_frame(["pnl"]), "pnl", "USD").to_dict()
    opacities = [m.get("opacity") for m in _walk(spec, "mark") if isinstance(m, dict)]
    assert 0.18 in opacities


def test_padded_domain():
    assert padded_domain([5.0, 5.0]) == [4.0, 6.0]                       # flat: max(|5|*0.08, 1) = 1
    assert padded_domain([0.0, 10.0]) == pytest.approx([-0.8, 10.8])
    # V1 forced a 0.5 minimum pad; percentages stay readable now unless asked for.
    assert padded_domain([0.01, 0.02]) == pytest.approx([0.0092, 0.0208])
    assert padded_domain([0.01, 0.02], min_pad=0.5) == pytest.approx([-0.49, 0.52])
    assert padded_domain([float("nan"), float("inf"), "x"]) is None
    assert padded_domain([1.0, float("inf"), 3.0]) == pytest.approx([0.84, 3.16])


def test_time_field_option():
    df = _frame(["v"]).reset_index().rename(columns={"index": "when"})
    spec = line_chart(df, "v", "y", time_field="when").to_dict()
    assert spec["config"]["background"] == DARK.panel


# ---------------------------------------------------------------- the demo app


def test_demo_app_runs_headless_without_exceptions():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(ROOT / "examples" / "ui_demo.py"), default_timeout=60).run()
    assert not at.exception, [e.value for e in at.exception]
    markdown = " ".join(m.value for m in at.markdown)
    assert "hero-grid" in markdown and "Account equity (sample)" in markdown
    assert len(at.metric) == 4 and all(m.help for m in at.metric)
    assert re.search(r"RSI\(14\)", markdown)
