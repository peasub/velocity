"""Operator-dashboard UI kit (Streamlit + Altair) extracted from the V1 live desk.

Importing this package does not import Streamlit or Altair; they load on first use.
Typical page:

    from velocity_resources.ui import inject_css, section, hero_html, HeroPanel, render_html
    from velocity_resources.ui.charts import line_chart
    inject_css()
    render_html(hero_html(HeroPanel("Equity", "$100,000", "paper account")))
    section("Prices", "Daily closes, last 60 sessions")
"""
from .components import (
    HeroPanel,
    bar,
    chart_header,
    chart_header_html,
    ctx_card,
    ctx_card_html,
    direction_class,
    hero_html,
    inject_css,
    metric_with_help,
    pill,
    pills,
    render_html,
    safe_color,
    section,
    section_html,
    stat_chip_row,
    version_pill,
)
from .tokens import DARK, Palette, build_css

__all__ = [
    "Palette",
    "DARK",
    "build_css",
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
