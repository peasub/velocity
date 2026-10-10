"""Velocity UI kit demo - renders every component with SAMPLE data.

No network, no files, no broker: the prices below are a seeded random walk.
Run from the resources folder:

    pip install -e ".[ui]"        # or: pip install streamlit altair pandas
    streamlit run examples/ui_demo.py
"""
from __future__ import annotations

import random
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run without installing

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from velocity_resources.indicators import adx_wilder, atr_wilder, rsi_wilder  # noqa: E402
from velocity_resources.ui import (  # noqa: E402
    DARK,
    HeroPanel,
    bar,
    chart_header,
    ctx_card_html,
    direction_class,
    hero_html,
    inject_css,
    metric_with_help,
    pill,
    render_html,
    section,
    stat_chip_row,
    version_pill,
)
from velocity_resources.ui.charts import line_chart, multi_line_chart, pnl_line_chart  # noqa: E402

st.set_page_config(page_title="Velocity UI kit", layout="wide", initial_sidebar_state="collapsed")
inject_css()


def business_days(end: date, n: int) -> list:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return list(reversed(out))


def sample_bars(seed: int, start: float, n: int) -> pd.DataFrame:
    rng = random.Random(seed)
    rows, px = [], start
    for _ in range(n):
        o = px
        c = max(1.0, o * (1 + rng.gauss(0.0004, 0.014)))
        h = max(o, c) * (1 + abs(rng.gauss(0, 0.005)))
        lo = min(o, c) * (1 - abs(rng.gauss(0, 0.005)))
        rows.append((round(o, 2), round(h, 2), round(lo, 2), round(c, 2)))
        px = c
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"])


DAYS = business_days(date(2026, 10, 9), 120)
INDEX = pd.to_datetime(DAYS)
BARS = {sym: sample_bars(seed, start, len(DAYS)).set_index(INDEX)
        for sym, seed, start in (("AAA", 1, 120.0), ("BBB", 2, 45.0), ("CCC", 3, 310.0))}
closes = pd.DataFrame({sym: b["close"] for sym, b in BARS.items()})
normalised = closes / closes.iloc[0] * 100.0
daily_pnl = pd.Series([random.Random(i).gauss(40, 600) for i in range(len(DAYS))], index=INDEX)
equity = pd.DataFrame({"equity": 100_000 + daily_pnl.cumsum()})
pnl_frame = pd.DataFrame({"cumulative P&L ($)": daily_pnl.cumsum()})

# ------------------------------------------------------------------ hero
last_equity = float(equity["equity"].iloc[-1])
change = float(daily_pnl.iloc[-1])
left = HeroPanel(
    label="Account equity (sample)", value=f"${last_equity:,.0f}", value_cls=direction_class(change),
    sub=f"Today {change:+,.0f} USD · mode PAPER · sample data only",
    rows=((("Cash", "$41,250"), ("Positions", "3"), ("Open orders", "1"), ("Exposure", "58%")),),
)
right = HeroPanel(
    label="Data health", value="All feeds fresh", sub="Last closed daily bar: " + DAYS[-1].isoformat(),
    rows=((("Bars", str(len(DAYS))), ("Symbols", "3"), ("Calendar", "NYSE"), ("Stale", "0")),),
    badge=version_pill("version", "v0.1-demo"),
)
render_html(hero_html(left, right, pill("PAPER", "amber") + pill("Feeds fresh", "green") + pill("Risk veto: none", "grey")))

# ------------------------------------------------------------------ metric tiles
section("Today", "Every number carries a '?' explanation (metric-with-help pattern).")
cols = st.columns(4)
metric_with_help(cols[0], "Net P&L today", f"{change:+,.0f} USD", help="Realised + unrealised, after commissions.")
metric_with_help(cols[1], "Win rate (30d)", "54%", delta="+2 pp", help="Closed trades with net > 0 over the last 30 sessions.")
metric_with_help(cols[2], "Max drawdown", "-4.1%", help="Largest peak-to-trough fall of equity this year.")
metric_with_help(cols[3], "Orders today", "2", help="Orders submitted to the broker since the open.")

# ------------------------------------------------------------------ indicators for one symbol
section("AAA - daily indicators", "Computed with velocity_resources.indicators on the sample bars.")
b = BARS["AAA"]
rsi = rsi_wilder(list(b["close"]), 14)
atr = atr_wilder(list(b["high"]), list(b["low"]), list(b["close"]), 14)
adx, pdi, mdi = adx_wilder(list(b["high"]), list(b["low"]), list(b["close"]), 14)
render_html(stat_chip_row(
    (DARK.neutral, "RSI(14)", f"{float(rsi):.1f}", "overbought" if rsi > 70 else "oversold" if rsi < 30 else "neutral"),
    (DARK.blue, "ATR(14)", f"{float(atr):.2f}"),
    (DARK.green if pdi > mdi else DARK.red, "ADX(14)", f"{float(adx):.0f}", "trending" if adx >= 25 else "no trend"),
))
render_html("<div class='ctx-grid'>"
            + ctx_card_html("Trend", "Up" if pdi > mdi else "Down", f"+DI {float(pdi):.1f} vs -DI {float(mdi):.1f}",
                            "green" if pdi > mdi else "red")
            + ctx_card_html("Volatility", f"{float(atr) / float(b['close'].iloc[-1]) * 100:.2f}%", "ATR as % of the last close")
            + ctx_card_html("Position budget", "40% used", "of the per-symbol risk budget", "grey")
            + "</div>")
render_html("<div class='mini-label'>Risk budget used</div>" + bar(0.4, "green")
            + "<div class='mini-label' style='margin-top:10px'>Unknown value (renders empty, never full)</div>"
            + bar(float("nan"), "red"))

# ------------------------------------------------------------------ charts
section("Charts", "Altair with the shared dark theme, padded domains and a top legend.")
c1, c2 = st.columns(2)
with c1:
    chart_header("AAA close", "Daily close with a dashed reference at the first close.")
    st.altair_chart(line_chart(b, "close", "USD", baseline=float(b["close"].iloc[0])), width="stretch")
with c2:
    chart_header("Relative performance", "Closes rebased to 100 on the first day.")
    st.altair_chart(multi_line_chart(normalised, list(normalised.columns), "Index (start = 100)"),
                    width="stretch")
chart_header("Cumulative P&L", "Green at or above zero, red below.")
st.altair_chart(pnl_line_chart(pnl_frame, "cumulative P&L ($)", "USD"), width="stretch")
st.caption("Sample data only. Nothing on this page reads an account or places an order.")
