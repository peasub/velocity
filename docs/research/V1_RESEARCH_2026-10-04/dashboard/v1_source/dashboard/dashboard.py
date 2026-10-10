"""Read-only heartbeat monitor for KuCoin ETH-USDT bot.
Single-page layout. Auto-refresh via streamlit-autorefresh.
Never writes to state/logs/ledger. Safe alongside the live bot.
"""
from __future__ import annotations

import csv
import html
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import altair as alt
import pandas as pd
import streamlit as st
from streamlit_autorefresh import st_autorefresh

ROOT = Path(__file__).resolve().parent.parent
PRL = ROOT / "PRL"
P5_ARCHIVE = ROOT / "P5" / "archive"
RUN_LOGS = ROOT / "run_logs"
TZ = "America/Los_Angeles"

# [DAILY AUDIT FIX] Streamlit prepends this script's directory. Keep the repo
# first even when already present, or `import dashboard` re-executes this file
# instead of resolving the dashboard package and duplicates every widget.
if str(ROOT) in sys.path:
    sys.path.remove(str(ROOT))
sys.path.insert(0, str(ROOT))

from opportunity_identity import legacy_opportunity_id, short_opportunity_id
from trade_identity import canonicalize_ledger_rows, short_trade_id
from sidecar.trade_quality.opportunity_entry_match import read_opportunity_rows

st.set_page_config(page_title="Bot Heartbeat", layout="wide", initial_sidebar_state="collapsed")

# ========== palette: black / dark-grey / dark-green / red ==========
BG        = "#08090b"
PANEL     = "#111316"
PANEL2    = "#16191d"
LINE      = "#1f2328"
LINE2     = "#2a2f36"
INK       = "#ecedef"
INK2      = "#a0a5ac"
INK3      = "#6b7078"
GREEN     = "#2f9f66"   # dark green
GREEN_SOFT= "#1a5b3c"
RED       = "#d35050"
RED_SOFT  = "#7a2f2f"
NEUTRAL   = "#8a8f96"   # light grey for neutral series
BLUE      = "#6ea8d8"   # distinct 3rd categorical hue (CVD-safe vs green/red)

# KuCoin margin taker fee = 0.10% per side → 20 bps round-trip.
# Raise to ~33 to include typical spread + adverse slippage (CLAUDE.md benchmark).
# Ledger stores gross bps; all displayed PnL subtracts this to match account reality.
FEE_BPS_ROUND_TRIP = 20.0

# Dashboard "Session" history window: latest 100 heartbeat rows, roughly 15 minutes.
SESSION_HEARTBEATS = 100

# ========== css ==========
st.markdown(f"""
<style>
  :root {{
    --bg:{BG}; --panel:{PANEL}; --panel2:{PANEL2};
    --line:{LINE}; --line2:{LINE2};
    --ink:{INK}; --ink2:{INK2}; --ink3:{INK3};
    --green:{GREEN}; --green-bg:#0d1f17;
    --red:{RED};     --red-bg:#1f0e0e;
    --neutral:{NEUTRAL};
    --shadow:0 18px 36px rgba(0,0,0,0.22);
    --shadow-soft:0 12px 28px rgba(0,0,0,0.18);
  }}
  html, body, .stApp,
  [data-testid="stAppViewContainer"],
  [data-testid="stHeader"],
  [data-testid="stToolbar"] {{
    background: var(--bg) !important;
    color: var(--ink);
  }}
  /* suppress Streamlit's rerun loading overlay / top progress bar so the
     screen doesn't flash dark every refresh */
  [data-testid="stStatusWidget"],
  [data-testid="stSpinner"],
  [data-testid="stDecoration"],
  [data-testid="stConnectionStatus"] {{ display: none !important; }}
  /* keep running-rainbow / skeletons from painting */
  .stApp [data-testid="stAppViewBlockContainer"] > div {{
    animation: none !important;
  }}
  /* soft crossfade between reruns so content updates without a hard blink */
  [data-testid="stMetric"], .hero, [data-testid="stDataFrame"],
  .vega-embed, .stAltairChart, canvas {{
    transition: opacity 180ms ease-in;
  }}
  .block-container {{ max-width: 1460px; padding: 1.25rem 1.6rem 2.8rem; }}

  html, body, [class*="css"] {{
    font-feature-settings: "ss01","cv01","tnum";
    letter-spacing: 0;
    line-height: 1.45;
    color: var(--ink);
  }}
  h1, h2, h3 {{ font-weight: 600; letter-spacing: 0; color: var(--ink); }}

  [data-testid="stSidebar"] {{
    background:
      linear-gradient(180deg, rgba(255,255,255,0.018) 0%, rgba(255,255,255,0.0) 28%),
      var(--panel);
    border-right: 1px solid var(--line);
  }}
  [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
  [data-testid="stSidebar"] label,
  [data-testid="stSidebar"] .stCaption {{
    color: var(--ink2);
  }}

  .stButton > button,
  .stDownloadButton > button,
  button[kind="secondary"] {{
    background:
      linear-gradient(180deg, rgba(255,255,255,0.028) 0%, rgba(255,255,255,0.0) 100%),
      var(--panel);
    color: var(--ink);
    border: 1px solid var(--line2);
    border-radius: 8px;
    min-height: 40px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.05);
  }}
  .stButton > button:hover,
  .stDownloadButton > button:hover,
  button[kind="secondary"]:hover {{
    border-color: #2f9f66;
    color: var(--ink);
  }}

  div[data-baseweb="input"] > div,
  div[data-baseweb="base-input"] > div,
  div[data-baseweb="select"] > div {{
    background: var(--panel);
    border: 1px solid var(--line);
    border-radius: 8px;
  }}

  div[data-baseweb="tab-list"] {{
    gap: 10px;
    padding: 6px;
    margin: 0 0 20px;
    background:
      linear-gradient(180deg, rgba(255,255,255,0.022) 0%, rgba(255,255,255,0.0) 100%),
      var(--panel);
    border: 1px solid var(--line);
    border-radius: 8px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03);
  }}
  button[data-baseweb="tab"] {{
    border-radius: 6px;
    height: 40px;
    padding: 0 14px;
    border: 1px solid transparent;
    background: transparent;
    color: var(--ink2);
    font-weight: 600;
  }}
  button[data-baseweb="tab"]:hover {{
    color: var(--ink);
    background: rgba(255,255,255,0.03);
  }}
  button[data-baseweb="tab"][aria-selected="true"] {{
    background:
      linear-gradient(180deg, rgba(255,255,255,0.03) 0%, rgba(255,255,255,0.0) 100%),
      var(--panel2);
    color: var(--ink);
    border-color: var(--line2);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.05);
  }}
  div[data-baseweb="tab-highlight"] {{
    background: transparent !important;
  }}

  [data-testid="stSegmentedControl"] {{
    width: fit-content;
    background: var(--panel);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 4px;
  }}
  [data-testid="stSegmentedControl"] button {{
    border-radius: 6px;
    min-height: 34px;
    color: var(--ink2);
    font-weight: 600;
    border: 0;
  }}
  [data-testid="stSegmentedControl"] button[aria-pressed="true"] {{
    background: var(--panel2);
    color: var(--ink);
  }}
  div[role="radiogroup"] {{
    gap: 8px;
  }}
  div[role="radiogroup"] label {{
    background: var(--panel);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 7px 12px;
  }}

  /* metric */
  [data-testid="stMetric"] {{
    background:
      linear-gradient(180deg, rgba(255,255,255,0.028) 0%, rgba(255,255,255,0.006) 18%, rgba(255,255,255,0.0) 55%),
      var(--panel);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 14px 16px;
    min-height: 108px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  [data-testid="stMetricLabel"] {{
    color: var(--ink3); font-size: 0.68rem; text-transform: uppercase;
    letter-spacing: 0; font-weight: 600;
  }}
  [data-testid="stMetricLabel"] svg {{ color: var(--ink3); opacity: 0.7; }}
  [data-testid="stMetricValue"] {{
    font-size: 1.35rem; font-weight: 600; color: var(--ink);
    font-variant-numeric: tabular-nums;
  }}
  [data-testid="stMetricDelta"] {{ font-size: 0.78rem; }}

  /* hero */
  .hero {{
    background:
      linear-gradient(180deg, rgba(255,255,255,0.034) 0%, rgba(255,255,255,0.012) 18%, rgba(255,255,255,0.0) 58%),
      var(--panel);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 24px;
    margin-bottom: 20px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.04), var(--shadow);
  }}
  .hero-grid {{
    display:grid;
    grid-template-columns: minmax(0, 1.18fr) minmax(0, 1fr);
    gap: 24px;
    align-items: stretch;
  }}
  .hero-left {{ border-right: 1px solid var(--line); padding-right: 24px; }}
  .hero-label {{
    color: var(--ink3);
    font-size: 0.68rem;
    text-transform: uppercase;
    letter-spacing: 0;
    margin-bottom: 6px;
    font-weight: 600;
  }}
  .hero-value {{
    font-size: 2.55rem;
    font-weight: 700;
    color: var(--ink);
    letter-spacing: 0;
    line-height: 1.02;
    font-variant-numeric: tabular-nums;
    word-break: break-word;
  }}
  .hero-sub {{
    color: var(--ink2);
    font-size: 0.92rem;
    margin-top: 10px;
    line-height: 1.5;
    font-variant-numeric: tabular-nums;
  }}
  .hero-head {{
    display:flex;
    justify-content:space-between;
    align-items:flex-start;
    gap:14px;
    margin-bottom:6px;
    flex-wrap: wrap;
  }}
  .hero-head .hero-label {{ margin-bottom:0; }}
  .version-pill {{
    display:inline-flex;
    align-items:center;
    gap:8px;
    white-space:nowrap;
    padding:6px 10px;
    border:1px solid var(--line2);
    border-radius:999px;
    background:
      linear-gradient(180deg, rgba(255,255,255,0.026) 0%, rgba(255,255,255,0.0) 100%),
      var(--panel2);
    color:var(--ink);
    font-size:0.72rem;
    font-weight:600;
    letter-spacing:0;
    font-variant-numeric:tabular-nums;
  }}
  .version-pill::before {{
    content:"";
    width:7px;
    height:7px;
    border-radius:50%;
    background:var(--green);
    box-shadow:0 0 0 2px rgba(47,159,102,0.16);
  }}
  .version-pill span {{
    color:var(--ink3);
    font-size:0.64rem;
    font-weight:600;
    text-transform:uppercase;
    letter-spacing:0;
  }}
  .hero-row {{
    display:grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 14px;
    margin-top: 18px;
  }}
  .hero-row > div {{
    min-width: 0;
    padding-top: 12px;
    border-top: 1px solid rgba(255,255,255,0.05);
  }}
  .mini-label {{
    color: var(--ink3);
    font-size: 0.64rem;
    text-transform: uppercase;
    letter-spacing: 0;
    font-weight: 600;
  }}
  .mini-value {{
    color: var(--ink);
    font-size: 1rem;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    margin-top:4px;
    line-height: 1.3;
    word-break: break-word;
  }}

  /* pill */
  .pill {{
    display: inline-flex; align-items: center; gap: 6px;
    padding: 5px 12px; border-radius: 999px;
    font-size: 0.72rem; font-weight: 600; letter-spacing: 0;
    border: 1px solid var(--line2); background: var(--panel2); color: var(--ink2);
  }}
  .pill.green   {{ border-color:#1e5a3e; color:var(--green); background:var(--green-bg); }}
  .pill.red     {{ border-color:#7a2b2b; color:var(--red);   background:var(--red-bg); }}
  .pill.grey    {{ border-color:var(--line2); color:var(--ink2); background:var(--panel2); }}
  .pill.dot::before {{ content:""; width:6px; height:6px; border-radius:50%; background:currentColor; display:inline-block; }}

  /* section header w/ help */
  .sec {{
    color: var(--ink);
    font-size: 0.94rem;
    text-transform: none;
    letter-spacing: 0;
    margin: 30px 0 12px;
    font-weight:600;
    display:flex;
    align-items:baseline;
    gap:10px;
    padding-bottom:8px;
    border-bottom:1px solid var(--line);
  }}
  .sec-help {{
    color: var(--ink3);
    font-size: 0.76rem;
    font-weight: 400;
    text-transform:none;
    letter-spacing: 0;
    font-style: normal;
    line-height: 1.4;
  }}

  .up   {{ color: var(--green) !important; }}
  .down {{ color: var(--red) !important; }}
  .flat {{ color: var(--ink2) !important; }}

  /* dataframes */
  [data-testid="stDataFrame"] {{
    border-radius: 8px;
    overflow: hidden;
    border: 1px solid var(--line);
    background:
      linear-gradient(180deg, rgba(255,255,255,0.02) 0%, rgba(255,255,255,0.0) 100%),
      var(--panel);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  [data-testid="stCaptionContainer"] {{
    color: var(--ink3);
  }}
  [data-testid="stAlert"] {{
    border-radius: 8px;
    border: 1px solid var(--line);
  }}

  /* progress (unused — we render custom bars) */
  [data-testid="stProgress"] > div > div {{ background: var(--line) !important; }}
  [data-testid="stProgress"] > div > div > div {{ background: var(--green) !important; }}

  /* chart caption */
  .chart-title {{
    display:flex;
    flex-direction:column;
    align-items:flex-start;
    gap:4px;
    color: var(--ink);
    font-size: 0.92rem;
    font-weight: 600;
    margin: 2px 0 8px;
    letter-spacing: 0;
    padding: 0 0 0 12px;
    border-left: 2px solid rgba(255,255,255,0.10);
  }}
  .chart-help {{
    color: var(--ink3);
    font-size: 0.74rem;
    font-weight: 400;
    line-height: 1.45;
  }}

  /* P5 context cards */
  .ctx-grid {{
    display:grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 14px;
    margin: 12px 0 8px;
  }}
  .ctx-card {{
    background:
      linear-gradient(180deg, rgba(255,255,255,0.028) 0%, rgba(255,255,255,0.007) 18%, rgba(255,255,255,0.0) 52%),
      var(--panel);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 16px 16px 14px;
    min-height: 124px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  .ctx-card.green {{
    border-color: var(--line);
    box-shadow: inset 3px 0 0 var(--green), inset 0 1px 0 rgba(255,255,255,0.02);
  }}
  .ctx-card.red {{
    border-color: var(--line);
    box-shadow: inset 3px 0 0 var(--red), inset 0 1px 0 rgba(255,255,255,0.02);
  }}
  .ctx-card.grey {{ border-color:var(--line2); }}
  .ctx-label {{
    color: var(--ink3);
    font-size: 0.68rem;
    text-transform: uppercase;
    letter-spacing: 0;
    font-weight:600;
  }}
  .ctx-value {{
    margin-top:6px;
    font-size: 1.5rem;
    line-height:1.1;
    font-weight:700;
    letter-spacing:0;
    font-variant-numeric: tabular-nums;
    color:var(--ink);
    word-break: break-word;
  }}
  .ctx-sub {{ margin-top:10px; color:var(--ink2); font-size:0.8rem; line-height:1.45; }}
  .reason-box {{
    background:
      linear-gradient(180deg, rgba(255,255,255,0.024) 0%, rgba(255,255,255,0.0) 100%),
      var(--panel); border: 1px solid var(--line);
    border-radius: 8px; padding: 10px 14px; color: var(--ink2);
    font-size: 0.84rem; line-height: 1.5;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  .reason-box div {{ padding: 8px 0; border-bottom:1px solid rgba(255,255,255,0.05); }}
  .reason-box div:last-child {{ border-bottom:0; }}

  /* P5 v2 visual language — uses the same tokens as .ctx-card / .hero */
  .tqm-hero {{
    display:grid; grid-template-columns: 1.35fr 1fr 1fr; gap:14px;
    margin: 6px 0 10px;
  }}
  .tqm-panel {{
    background:
      linear-gradient(180deg, rgba(255,255,255,0.028) 0%, rgba(255,255,255,0.007) 18%, rgba(255,255,255,0.0) 52%),
      var(--panel); border:1px solid var(--line);
    border-radius: 8px; padding:16px 18px;
    min-height: 112px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  .tqm-panel .lbl {{ color:var(--ink3); font-size:0.68rem; text-transform:uppercase;
                     letter-spacing:0; font-weight:600; }}
  .tqm-panel .val {{ margin-top:4px; font-size:1.48rem; font-weight:700;
                     letter-spacing:0; color:var(--ink); font-variant-numeric:tabular-nums;
                     line-height:1.15; }}
  .tqm-panel .sub {{ color:var(--ink2); font-size:0.8rem; margin-top:6px; line-height:1.4; }}
  /* State accents: single-pixel left border, no coloured backgrounds */
  .tqm-panel.actionable   {{ border-left:3px solid var(--green); }}
  .tqm-panel.protective   {{ border-left:3px solid var(--green); }}
  .tqm-panel.contrarian   {{ border-left:3px solid var(--red); }}
  .tqm-panel.ambiguous    {{ border-left:3px solid var(--line2); }}
  .tqm-panel.insufficient {{ border-left:3px solid var(--line2); }}

  /* Diverging bias bar — dark rail, subtle half-tint only, marker carries the colour */
  .bias-bar {{
    position:relative; height:8px; border-radius:4px;
    background: linear-gradient(90deg,
      rgba(211,80,80,0.14) 0%,
      rgba(42,47,54,0.00) 50%,
      rgba(47,159,102,0.14) 100%);
    border:1px solid var(--line); overflow:visible; margin:10px 0 0;
  }}
  .bias-bar .mid {{
    position:absolute; top:-4px; bottom:-4px; left:50%; width:1px;
    background:var(--line2);
  }}
  .bias-bar .marker {{
    position:absolute; top:-4px; height:16px; width:3px; border-radius:2px;
    transform:translateX(-50%); transition:left .25s ease;
  }}
  .bias-bar .marker.green   {{ background:var(--green); }}
  .bias-bar .marker.red     {{ background:var(--red); }}
  .bias-bar .marker.neutral {{ background:var(--neutral); }}
  .bias-scale {{
    display:flex; justify-content:space-between; color:var(--ink3);
    font-size:0.64rem; margin-top:6px; letter-spacing:0;
  }}

  /* Source tiles — grid matches the 14px gap rhythm; status accent only */
  .src-shell {{
    background:
      linear-gradient(180deg, rgba(255,255,255,0.026) 0%, rgba(255,255,255,0.008) 20%, rgba(255,255,255,0.0) 56%),
      var(--panel);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 8px;
    min-height: 208px;
    box-sizing: border-box;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  .src-grid {{
    display:grid;
    grid-template-columns: repeat(2, 1fr);
    gap:10px;
    grid-auto-rows: minmax(0, 1fr);
    min-height: 190px;
    height: 100%;
    align-content: stretch;
  }}
  .src-tile {{
    background:
      linear-gradient(180deg, rgba(255,255,255,0.024) 0%, rgba(255,255,255,0.0) 100%),
      rgba(255,255,255,0.015);
    border:1px solid rgba(255,255,255,0.05);
    border-radius:8px; padding:10px 12px;
    display:flex; justify-content:space-between; align-items:center;
    min-height: 0;
    height: 100%;
    box-sizing: border-box;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03);
  }}
  .src-tile.ok   {{ border-left:3px solid var(--green); }}
  .src-tile.warn {{ border-left:3px solid var(--neutral); }}
  .src-tile.err  {{ border-left:3px solid var(--red); }}
  .src-tile.none {{ border-left:3px solid var(--line2); }}
  .src-tile .nm  {{ color:var(--ink); font-weight:600; font-size:0.84rem; }}
  .src-tile .st  {{ color:var(--ink3); font-size:0.68rem; text-transform:uppercase;
                    letter-spacing:0; margin-top:2px; }}
  .src-tile .age {{ color:var(--ink2); font-size:0.74rem; font-variant-numeric:tabular-nums; }}

  .feed-grid {{
    display:grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 12px;
    margin: 8px 0 6px;
  }}
  .feed-card {{
    background:
      linear-gradient(180deg, rgba(255,255,255,0.028) 0%, rgba(255,255,255,0.007) 18%, rgba(255,255,255,0.0) 54%),
      var(--panel);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 14px 16px;
    min-height: 104px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  .feed-card .k {{
    color: var(--ink3);
    font-size: 0.66rem;
    text-transform: uppercase;
    font-weight: 600;
    letter-spacing: 0;
  }}
  .feed-card .v {{
    margin-top: 6px;
    color: var(--ink);
    font-size: 1.15rem;
    font-weight: 700;
    line-height: 1.15;
    font-variant-numeric: tabular-nums;
    word-break: break-word;
  }}
  .feed-card .s {{
    margin-top: 8px;
    color: var(--ink2);
    font-size: 0.78rem;
    line-height: 1.45;
  }}

  /* Gate 3 progress — green / grey / red only, same radius as other panels */
  .gate3 {{
    display:grid; grid-template-columns: 1fr 1fr; gap:14px;
    margin: 6px 0 8px;
  }}
  .gate3 .cell {{
    background:
      linear-gradient(180deg, rgba(255,255,255,0.026) 0%, rgba(255,255,255,0.008) 18%, rgba(255,255,255,0.0) 56%),
      var(--panel); border:1px solid var(--line);
    border-radius:8px; padding:14px 16px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  .gate3 .cell .lbl {{ color:var(--ink3); font-size:0.68rem; text-transform:uppercase;
                       letter-spacing:0; font-weight:600; }}
  .gate3 .cell .val {{ margin-top:4px; font-size:1.2rem; font-weight:700;
                       font-variant-numeric:tabular-nums; color:var(--ink); }}
  .gate3 .cell .mini {{ color:var(--ink2); font-size:0.74rem; margin-top:6px; line-height:1.4; }}
  .gate3 .bar-track {{
    background:var(--line); height:6px; border-radius:3px; overflow:hidden; margin-top:10px;
  }}
  .gate3 .bar-fill-green   {{ height:100%; background:var(--green); border-radius:3px; }}
  .gate3 .bar-fill-neutral {{ height:100%; background:var(--neutral); border-radius:3px; }}
  .gate3 .bar-fill-red     {{ height:100%; background:var(--red); border-radius:3px; }}

  /* Altair chart containers — frame every chart in the same outlined panel
     style as .src-tile / .ctx-card so wide charts read as the same UI family. */
  div[data-testid="stVegaLiteChart"] {{
    background:
      linear-gradient(180deg, rgba(255,255,255,0.03) 0%, rgba(255,255,255,0.008) 18%, rgba(255,255,255,0.0) 58%),
      var(--panel);
    border: 1px solid var(--line);
    border-radius: 8px;
    margin-top: 4px;
    overflow: hidden;
    box-sizing: border-box;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  div[data-testid="stVegaLiteChart"] > div,
  div[data-testid="stVegaLiteChart"] .vega-embed,
  div[data-testid="stVegaLiteChart"] .vega-embed > div {{
    width: 100% !important;
    max-width: 100% !important;
    box-sizing: border-box;
    padding: 2px 4px 4px;
  }}
  div[data-testid="stVegaLiteChart"] canvas,
  div[data-testid="stVegaLiteChart"] svg {{
    display: block;
    max-width: 100% !important;
  }}

  @media (max-width: 1180px) {{
    .hero-grid,
    .tqm-hero,
    .gate3,
    .ctx-grid,
    .feed-grid,
    .src-grid {{
      grid-template-columns: 1fr;
    }}
    .hero-left {{
      border-right: 0;
      padding-right: 0;
      padding-bottom: 18px;
      border-bottom: 1px solid var(--line);
    }}
    .hero-row {{
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }}
  }}

  @media (max-width: 760px) {{
    .block-container {{
      padding: 1rem 0.9rem 2.3rem;
    }}
    .hero {{
      padding: 18px;
    }}
    .hero-value {{
      font-size: 2.05rem;
    }}
    .hero-row {{
      grid-template-columns: 1fr;
      gap: 12px;
    }}
    .sec {{
      flex-direction: column;
      align-items: flex-start;
      gap: 6px;
    }}
    button[data-baseweb="tab"] {{
      flex: 1 1 0;
    }}
  }}
</style>
""", unsafe_allow_html=True)

# [DAILY AUDIT FIX] Development is available even without PRL/heartbeats and
# exits before any runtime reads or background cache-refresh helpers.
dashboard_page = st.radio(
    "Dashboard page", ["Trading dashboard", "Development progress"],
    index=1 if st.query_params.get("page") == "development" else 0,
    horizontal=True, key="dashboard_page",
)
if dashboard_page == "Development progress":
    from dashboard.development_progress import render as render_development_progress
    render_development_progress(ROOT)
    st.stop()

# ========== sidebar ==========
with st.sidebar:
    st.header("Monitor")
    auto = st.toggle("Auto-refresh", value=True)
    interval = st.slider("Every (sec)", 5, 120, 20, disabled=not auto)
    if st.button("Refresh now", width="stretch"):
        st.rerun()
    st.caption("Read-only — the dashboard never touches orders or bot state. The macro feed cache may refresh in the background.")

if auto:
    st_autorefresh(interval=interval * 1000, key="auto")

# ========== helpers ==========
def all_version_dirs() -> list[Path]:
    out = []
    for root in (PRL, PRL / "Old"):
        if root.exists():
            out += [p for p in root.iterdir() if p.is_dir() and p.name.startswith("kucoin_bot_V")]
    return out


def latest_version_dir() -> Path:
    dirs = all_version_dirs()
    if not dirs:
        st.error(f"No kucoin_bot_V* folders under {PRL}")
        st.stop()
    current = [d for d in dirs if "Old" not in d.parts]
    pool = current or dirs
    def bot_activity_ts(path: Path) -> float:
        logs = list(path.glob("kucoin_bot_*.csv"))
        if logs:
            return max(p.stat().st_mtime for p in logs)
        state = path / "state.json"
        if state.exists():
            return state.stat().st_mtime
        return path.stat().st_mtime
    return max(pool, key=bot_activity_ts)


def load_state(vdir: Path) -> dict:
    f = vdir / "state.json"
    try:
        return json.loads(f.read_text()) if f.exists() else {}
    except Exception:
        return {}


def maybe_start_p5_refresh(vdir: Path, *, max_age_sec: int = 75, min_spawn_gap_sec: int = 55) -> None:
    """Best-effort dashboard helper: refresh P5 cache when stale without touching the live bot."""
    try:
        # [V8.8 P5-DEDUP 2026-06-11] Defer to the managed P5 loop. PROVEN live:
        # the managed loop's 60s cadence + a slow feed cycle (GDELT retries)
        # routinely pushes the heartbeat past the 75s stale threshold, so this
        # fallback spawned one-shot run_context duplicates RACING the healthy
        # loop — doubled feed fetching, worse rate-limiting, slower cycles, a
        # self-amplifying race. If main.py's supervised p5_context child is
        # alive, it will refresh within one interval; never race it. The
        # fallback still covers the standalone-dashboard case (main not
        # running) it was built for.
        try:
            from sidecar.process_supervisor import managed_child_alive
            if managed_child_alive("p5_context"):
                return
        except Exception:
            pass
        RUN_LOGS.mkdir(parents=True, exist_ok=True)
        hb_path = vdir / "macro_news_heartbeat.csv"
        now = time.time()
        if hb_path.exists() and (now - hb_path.stat().st_mtime) <= max_age_sec:
            return

        lock = RUN_LOGS / "p5_dashboard_refresh.lock"
        if lock.exists() and (now - lock.stat().st_mtime) <= min_spawn_gap_sec:
            return
        lock.write_text(str(now), encoding="utf-8")

        py = ROOT / ".venv-1" / "bin" / "python"
        python_bin = str(py) if py.exists() else sys.executable
        log_f = (RUN_LOGS / "p5_dashboard_refresh.log").open("ab")
        subprocess.Popen(
            [
                python_bin,
                "-m",
                "sidecar.macro_news.run_context",
                "--feeds",
                "free",
                "--version-dir",
                str(vdir),  # [DAILY AUDIT FIX] Refresh the displayed version's P5 cache; "latest" can resolve to an older folder before the new bot log exists.
            ],
            cwd=str(ROOT),
            stdout=log_f,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except Exception:
        # Dashboard must remain read-only for trading state and never fail because P5 refresh failed.
        return


def neutral_p5_context() -> dict:
    now = pd.Timestamp.now(tz="UTC").timestamp()
    return {
        "ts": now,
        "stale_after_ts": now,
        "macro_bias": "0",
        "crypto_bias": "0",
        "news_bias": "0",
        "p_macro_risk_on": "0.50",
        "p_macro_risk_off": "0.50",
        "p_macro_event_vol": "0",
        "p_crypto_tailwind": "0.50",
        "p_crypto_headwind": "0.50",
        "p_crowding_reversal": "0",
        "p_news_tailwind": "0.50",
        "p_news_headwind": "0.50",
        "p_news_shock": "0",
        "combined_bias": "0",
        "combined_confidence": "0",
        "risk_event_block": False,
        "top_reasons": ["neutral:no macro context cache found"],
        "source_health": {"cache": "MISSING"},
        "schema_version": "p5.context.v1",
    }


@st.cache_data(ttl=5, show_spinner=False)
def load_p5_context(vdir_str: str) -> tuple[dict, str]:
    """Read P5 cached context only. No network calls, no live bot mutation."""
    vdir = Path(vdir_str)
    candidates = [
        vdir / "macro_news_context.json",  # legacy PRL-local cache
        P5_ARCHIVE / vdir.name / "macro_news_context.json",
        PRL / "macro_news_context.json",
    ]
    for p in candidates:
        try:
            if p.exists():
                return json.loads(p.read_text(encoding="utf-8")), str(p)
        except Exception:
            ctx = neutral_p5_context()
            ctx["source_health"] = {"cache": "ERR"}
            ctx["top_reasons"] = [f"cache read error:{p.name}"]
            return ctx, str(p)
    return neutral_p5_context(), ""


# [P5 TQM 2026-04-24] Read the advisory trade-quality modifier bundle
# generated by sidecar/macro_news/trade_quality_modifier.py. Falls back
# to the stable pointer when the per-version file is absent.
@st.cache_data(ttl=30, show_spinner=False)
def load_p5_tqm(vdir_str: str) -> dict:
    vdir = Path(vdir_str)
    candidates = [
        P5_ARCHIVE / vdir.name / "trade_quality_modifier.json",
        ROOT / "P5" / "trade_quality_modifier_latest.json",
    ]
    for p in candidates:
        try:
            if p.exists():
                return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
    return {}


# [P5.1 MIROFISH 2026-04-25] Load the latest MiroFish horizon forecast for
# the current bot version. Returns the dict + source path, or ({}, "") when
# the predictor has not yet emitted its first artifact for this version.
@st.cache_data(ttl=30, show_spinner=False)
def load_mirofish_context(vdir_str: str) -> tuple[dict, str]:
    vdir = Path(vdir_str)
    candidates = [
        P5_ARCHIVE / vdir.name / "mirofish_context.json",
        vdir / "mirofish_context.json",
    ]
    for p in candidates:
        try:
            if p.exists():
                return json.loads(p.read_text(encoding="utf-8")), str(p)
        except Exception:
            continue
    return {}, ""


@st.cache_data(ttl=30, show_spinner=False)
def load_mirofish_history(vdir_str: str, max_rows: int = 200) -> pd.DataFrame:
    vdir = Path(vdir_str)
    candidates = [
        P5_ARCHIVE / vdir.name / "mirofish_context_history.jsonl",
        vdir / "mirofish_context_history.jsonl",
    ]
    for p in candidates:
        if not p.exists():
            continue
        try:
            lines = p.read_text(encoding="utf-8").splitlines()
        except Exception:
            continue
        recs = []
        for line in lines[-max_rows:]:
            try:
                obj = json.loads(line)
            except Exception:
                continue
            try:
                ts = float(obj.get("ts") or 0)
                if ts <= 0:
                    continue
                horizons = obj.get("horizons") or {}
                h60 = horizons.get("60") or {}
                recs.append({
                    "ts": pd.to_datetime(ts, unit="s", utc=True),
                    "signal": str(obj.get("signal") or "HOLD"),
                    "confidence": float(obj.get("confidence") or 0),
                    "entropy": float(obj.get("entropy") or 0),
                    "h60_long": float(h60.get("p_long") or 0),
                    "h60_short": float(h60.get("p_short") or 0),
                    "h60_no_edge": float(h60.get("p_no_edge") or 0),
                    "h60_vol_shock": float(h60.get("p_vol_shock") or 0),
                })
            except Exception:
                continue
        if recs:
            return pd.DataFrame(recs)
    return pd.DataFrame(columns=["ts", "signal", "confidence", "entropy",
                                 "h60_long", "h60_short", "h60_no_edge", "h60_vol_shock"])


# [P5 TQM 2026-04-24] Parse the P5 context history JSONL for a combined-bias
# sparkline. Best-effort; empty frame when missing.
@st.cache_data(ttl=30, show_spinner=False)
def load_p5_bias_history(vdir_str: str, max_rows: int = 200) -> pd.DataFrame:
    vdir = Path(vdir_str)
    candidates = [
        P5_ARCHIVE / vdir.name / "macro_news_context_history.jsonl",
        vdir / "macro_news_context_history.jsonl",
    ]
    for p in candidates:
        if not p.exists():
            continue
        try:
            lines = p.read_text(encoding="utf-8").splitlines()
        except Exception:
            continue
        recs = []
        for line in lines[-max_rows:]:
            try:
                obj = json.loads(line)
            except Exception:
                continue
            ctx = obj.get("context") or {}
            try:
                ts = float(obj.get("ts") or ctx.get("ts") or 0)
                if ts <= 0:
                    continue
                recs.append({
                    "ts": pd.to_datetime(ts, unit="s", utc=True),
                    "bias": float(ctx.get("combined_bias") or 0),
                    "conf": float(ctx.get("combined_confidence") or 0),
                    "crypto_bias": float(ctx.get("crypto_bias") or 0),
                    "news_bias": float(ctx.get("news_bias") or 0),
                    "macro_bias": float(ctx.get("macro_bias") or 0),
                })
            except Exception:
                continue
        if not recs:
            continue
        return pd.DataFrame(recs).sort_values("ts").reset_index(drop=True)
    return pd.DataFrame()


# [2026-05-17 PERF] TTL bumped 5s -> 30s. The function walks every PRL CSV
# across every version (cross-version scan), which is expensive on disk. 5s
# made the dashboard re-walk the same files ~12x per minute even when no new
# rows had been written. 30s is a healthy floor — heartbeat cadence is 15s
# so worst-case staleness is 2 heartbeats. The 7-day call is further
# protected by the 120s wrapper TTL on _psych_today_vs_7d_stats.
@st.cache_data(ttl=30, show_spinner=False)
def load_logs_in_range(days: float | None) -> pd.DataFrame:
    frames = []
    cutoff = None if days is None else pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=days)
    for vdir in all_version_dirs():
        for p in vdir.glob("kucoin_bot_*.csv"):
            if cutoff is not None:
                if pd.Timestamp(p.stat().st_mtime, unit="s", tz="UTC") < cutoff - pd.Timedelta(days=1):
                    continue
            try:
                df = pd.read_csv(p, on_bad_lines="skip")
                df["_src"] = vdir.name
                frames.append(df)
            except Exception:
                pass
    if not frames:
        return pd.DataFrame()
    out = pd.concat(frames, ignore_index=True)
    out["ts_parsed"] = pd.to_datetime(out["ts"], errors="coerce", utc=True)
    out = out.dropna(subset=["ts_parsed"])
    if cutoff is not None:
        out = out[out["ts_parsed"] >= cutoff]
    return out.sort_values("ts_parsed").reset_index(drop=True)


# [PERF 2026-07-18] ttl 5 forced the full cross-version read + dedupe +
# canonicalize + per-row qty regex (~0.3s) on virtually every rerun. Ledger
# rows only change on trade events; 30s matches the log loader's floor.
@st.cache_data(ttl=30, show_spinner=False)
def load_all_ledgers() -> pd.DataFrame:
    frames = []
    for vdir in all_version_dirs():
        f = vdir / "trade_quality_ledger.csv"
        if not f.exists():
            continue
        try:
            df = pd.read_csv(f, on_bad_lines="skip")
            df["_src"] = vdir.name
            frames.append(df)
        except Exception:
            pass
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    # Dashboard-only guard: version bumps can seed/copy the ledger into a new PRL
    # folder. Drop identical rows across versions so PnL is not double-counted.
    if "_src" in df.columns:
        dedupe_cols = [c for c in df.columns if c != "_src"]
        df = df.drop_duplicates(subset=dedupe_cols, keep="last")
        canonical_frames = []
        for source, group in df.groupby("_src", sort=False, dropna=False):
            rows = canonicalize_ledger_rows(group.to_dict("records"), str(source or ""))
            canonical_frames.append(pd.DataFrame(rows))
        if canonical_frames:
            df = pd.concat(canonical_frames, ignore_index=True, sort=False)
    df["ts"] = pd.to_datetime(df["ts"], unit="s", errors="coerce", utc=True)
    for c in ("realized_pnl_bps", "best_excursion_bps", "worst_excursion_bps",
              "hold_seconds", "entry_px", "exit_px"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    # Net = gross − round-trip fee (simple: apply to all, filter EXIT_DONE downstream anyway)
    if "realized_pnl_bps" in df.columns:
        df["pnl_bps_net"] = df["realized_pnl_bps"] - FEE_BPS_ROUND_TRIP
    if "notes" in df.columns:
        df["qty"] = df["notes"].astype(str).apply(
            lambda s: float(m.group(1)) if (m := re.search(r"qty=([0-9.]+)", s)) else None
        )
    return df.sort_values("ts").reset_index(drop=True)


def parse_hb(detail: str) -> dict:
    if not isinstance(detail, str):
        return {}
    return {k: v for k, v in (tok.split("=", 1) for tok in detail.split() if "=" in tok)}


def to_float(x):
    try: return float(x)
    except Exception: return None


def to_pct_float(x):
    if x is None:
        return None
    try:
        return float(str(x).strip().rstrip("%"))
    except Exception:
        return None


def to_secs(x):
    if x is None: return None
    try: return float(str(x).rstrip("s"))
    except Exception: return None


def fmt_usd(v, dp: int = 4, signed: bool = True) -> str:
    """Format dollars with sign and thousands separator: +$1,234.5678 / -$12.34."""
    if v is None:
        return "—"
    if signed:
        sign = "+" if v > 0 else "-" if v < 0 else ""
        return f"{sign}${abs(v):,.{dp}f}"
    return f"${v:,.{dp}f}"


def fmt_pct(v, dp: int = 3, signed: bool = True) -> str:
    if v is None:
        return "—"
    return f"{v:+.{dp}f}%" if signed else f"{v:.{dp}f}%"


def _trade_action(side: str, *, exit_leg: bool = False) -> str:
    side_l = str(side or "").lower()
    if side_l == "sell":
        return "bought-covered" if exit_leg else "sold"
    return "sold" if exit_leg else "bought"


@st.cache_data(ttl=30, show_spinner=False)
def load_daily_opportunities(vdir_str: str) -> pd.DataFrame:
    f = Path(vdir_str) / "daily_opportunity_annotations.csv"
    try:
        df = pd.DataFrame(read_opportunity_rows(f))
    except Exception as exc:
        failed = pd.DataFrame()
        failed.attrs["identity_error"] = str(exc)
        return failed
    if df.empty:
        return pd.DataFrame()
    df["start_ts"] = df.get("start_iso").map(_parse_opportunity_timestamp)
    df["end_ts"] = df.get("end_iso").map(_parse_opportunity_timestamp)
    for col in (
        "expected_entry_px",
        "expected_exit_px",
        "expected_move_bps",
        "aligned_coverage_pct",
        "opposed_coverage_pct",
        "timeframe_min",
        "sample_count",
    ):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["start_ts"]).sort_values("start_ts").reset_index(drop=True)


@st.cache_data(ttl=30, show_spinner=False)
def load_opportunity_desk_review(vdir_str: str) -> pd.DataFrame:
    """[S77] Desk-grade tradeability review beside the miner windows.

    Fail-soft: an absent or malformed file hides the panel rather than
    breaking the desk — the calibration chart never depends on this layer.
    """
    path = Path(vdir_str) / "opportunity_desk_review.csv"
    if not path.exists():
        return pd.DataFrame()
    try:
        df = pd.read_csv(path, dtype=str).fillna("")
    except Exception:
        return pd.DataFrame()
    if df.empty or "grade" not in df.columns:
        return pd.DataFrame()
    for col in ("tradeable_net_bps", "capturable_bps", "mae_after_confirmation_bps", "confirmation_lag_s"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def opp_miner_freshness(vdir_str: str) -> dict | None:
    """Opp-miner liveness for the Live Desk: last-run age + newest mined window.

    Deliberately uncached: the annotations mtime is the run heartbeat, and the
    whole point is telling a healthy-but-quiet miner apart from a dead one.
    """
    path = Path(vdir_str) / "daily_opportunity_annotations.csv"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    newest = None
    raw = load_daily_opportunities(vdir_str)
    if not raw.empty and "start_ts" in raw.columns:
        value = raw["start_ts"].max()
        if pd.notna(value):
            newest = value
    return {"run_age_min": max(0.0, (time.time() - mtime) / 60.0), "newest_start": newest}


@st.cache_data(ttl=30, show_spinner=False)
def load_trade_opportunity_links(vdir_str: str) -> pd.DataFrame:
    path = Path(vdir_str) / "trade_opportunity_links.csv"
    if not path.exists():
        return pd.DataFrame()
    try:
        # Validate the full canonical/member/link graph first.  A valid-looking
        # link CSV must not bypass a corrupt identity registry in the dashboard.
        read_opportunity_rows(path.with_name("daily_opportunity_annotations.csv"))
        with path.open("r", newline="", encoding="utf-8") as fp:
            reader = csv.DictReader(fp)
            fieldnames = list(reader.fieldnames or [])
            fields = set(fieldnames)
            if len(fieldnames) != len(fields) or not {
                "trade_id", "opportunity_id", "expected_side", "onset_epoch", "end_epoch"
            }.issubset(fields):
                raise ValueError(f"unexpected trade/opportunity link header: {fieldnames}")
            records = []
            seen_trade_ids: set[str] = set()
            for row in reader:
                if None in row:
                    raise ValueError("trade/opportunity link row has extra columns")
                trade_id = str(row.get("trade_id", "") or "")
                if trade_id and trade_id in seen_trade_ids:
                    raise ValueError(f"duplicate trade/opportunity link: {trade_id}")
                if trade_id:
                    seen_trade_ids.add(trade_id)
                records.append(row)
        rows = pd.DataFrame(records, columns=fieldnames)
    except Exception as exc:
        failed = pd.DataFrame()
        failed.attrs["identity_error"] = str(exc)
        return failed
    for col in ("onset_epoch", "end_epoch", "onset_lag_min", "expected_move_bps"):
        if col in rows.columns:
            rows[col] = pd.to_numeric(rows[col], errors="coerce")
    return rows


def _parse_opportunity_timestamp(value: object) -> pd.Timestamp:
    """Parse miner-local legacy ISO values without inheriting host timezone."""
    try:
        timestamp = pd.Timestamp(value)
        if pd.isna(timestamp):
            return pd.NaT
        if timestamp.tzinfo is None:
            timestamp = timestamp.tz_localize(TZ)
        return timestamp.tz_convert("UTC")
    except Exception:
        return pd.NaT


# [DAILY AUDIT FIX] One wave answers to several identities: its canonical ID, the
# pre-migration legacy ID, and any preserved aliases.  Every consumer must ask the
# same question — a reader that matches on the canonical ID alone silently misses
# a row that a reader using the full set already considers known.
def _opportunity_alias_set(row: object) -> set[str]:
    values = ";".join(
        [
            str(row.get("opportunity_id", "") or ""),
            str(row.get("legacy_opportunity_id", "") or ""),
            str(row.get("opportunity_aliases", "") or ""),
        ]
    )
    return {alias for alias in values.split(";") if alias}


def add_linked_opportunity_history(
    opportunity_clusters: pd.DataFrame,
    links: pd.DataFrame,
    start_ts: pd.Timestamp | None,
) -> pd.DataFrame:
    """Restore immutable matched waves that the ranked miner snapshot dropped."""
    if links.empty:
        return opportunity_clusters
    out = opportunity_clusters.copy()
    known: set[str] = set()
    if not out.empty:
        for _, cluster_row in out.iterrows():
            known |= _opportunity_alias_set(cluster_row)
    recovered = []
    for _, link in links.iterrows():
        opportunity_id = str(link.get("opportunity_id", "") or "")
        legacy_id = str(link.get("legacy_opportunity_id", "") or "")
        link_aliases = _opportunity_alias_set(link)
        if not opportunity_id or link_aliases & known:
            continue
        onset = link.get("onset_epoch")
        end = link.get("end_epoch")
        if pd.isna(onset) or pd.isna(end):
            continue
        onset_ts = pd.to_datetime(float(onset), unit="s", utc=True)
        end_ts = pd.to_datetime(float(end), unit="s", utc=True)
        if start_ts is not None and end_ts < start_ts:
            continue
        side = str(link.get("expected_side", "") or "").lower()
        recovered.append(
            {
                "opportunity_id": opportunity_id,
                "legacy_opportunity_id": legacy_id,
                "opportunity_aliases": ";".join(sorted(link_aliases - {opportunity_id})),
                "opp #": str(link.get("opportunity_code", "") or short_opportunity_id(opportunity_id)),
                "start_ts": onset_ts,
                "end_ts": end_ts,
                "side": side,
                "side_label": side.upper(),
                "timeframes": "linked",
                "windows": max(1, len(str(link.get("annotation_ids", "") or "").split(";"))),
                "best_bps": link.get("expected_move_bps"),
                "min_bps": link.get("expected_move_bps"),
                "max_bps": link.get("expected_move_bps"),
                "entry_px": None,
                "exit_px": None,
                "bot_action": str(link.get("actual_bot_action", "") or "—"),
                "label": "final trade-linked wave",
                "aligned_pct": None,
                "opposed_pct": None,
            }
        )
        # Multiple trades may legitimately point at one wave.  The canonical
        # reader already rejects conflicting lifecycles; display it once.
        known.update(link_aliases)
    if recovered:
        out = pd.concat([out, pd.DataFrame(recovered)], ignore_index=True, sort=False)
        out = out.sort_values("start_ts").reset_index(drop=True)
    return out


def _move_pct_label(side: str, bps: float | None) -> str:
    if bps is None or pd.isna(bps):
        return "—"
    sign = "-" if str(side or "").lower() == "sell" else "+"
    return f"{sign}{abs(float(bps)) / 100.0:.3f}%"


def build_opportunity_clusters(
    opps: pd.DataFrame,
    start_ts: pd.Timestamp | None = None,
    merge_gap_min: int = 10,
) -> pd.DataFrame:
    if opps.empty:
        return pd.DataFrame()
    df = opps.copy()
    # [DAILY AUDIT FIX] The identity migration deliberately preserved old
    # minute-resolution annotation aliases beside their second-resolution
    # replacements.  They are one measured interval, so the observable UI must
    # not show them as two windows or inflate a timeframe x-count.
    semantic_columns = [
        column
        for column in (
            "opportunity_id",
            "start_ts",
            "end_ts",
            "expected_side",
            "expected_entry_px",
            "expected_exit_px",
            "expected_move_bps",
            "timeframe_min",
            "threshold_bps",
            "actual_bot_action",
            "label",
            "event_type",
        )
        if column in df.columns
    ]
    if semantic_columns:
        df = df.drop_duplicates(subset=semantic_columns, keep="last")

    clusters = []
    clusters_by_id = {}
    merge_gap = pd.Timedelta(minutes=merge_gap_min)
    for _, r in df.sort_values("start_ts").iterrows():
        side = str(r.get("expected_side", "") or "").lower()
        start = r.get("start_ts")
        end = r.get("end_ts")
        if pd.isna(start):
            continue
        if pd.isna(end) or end < start:
            end = start + pd.Timedelta(minutes=1)
        opportunity_id = str(r.get("opportunity_id", "") or "")
        cluster = clusters_by_id.get(opportunity_id) if opportunity_id else None
        if cluster is not None and cluster["side"] != side:
            raise ValueError(f"canonical opportunity side conflict: {opportunity_id}")
        if cluster is None:
            compatible = []
            for cluster_index, candidate in enumerate(clusters):
                if candidate["side"] != side:
                    continue
                candidate_ids = set(candidate.get("opportunity_ids", []))
                if opportunity_id and candidate_ids and opportunity_id not in candidate_ids:
                    continue
                if end < candidate["start_ts"]:
                    distance = candidate["start_ts"] - end
                elif start > candidate["end_ts"]:
                    distance = start - candidate["end_ts"]
                else:
                    distance = pd.Timedelta(0)
                if distance <= merge_gap:
                    compatible.append(
                        (distance, abs(start - candidate["start_ts"]), cluster_index, candidate)
                    )
            if compatible:
                cluster = min(compatible, key=lambda item: item[:3])[3]
        if cluster is not None:
            cluster["start_ts"] = min(cluster["start_ts"], start)
            cluster["end_ts"] = max(cluster["end_ts"], end)
            cluster["rows"].append(r)
            if opportunity_id and opportunity_id not in cluster["opportunity_ids"]:
                cluster["opportunity_ids"].append(opportunity_id)
            if opportunity_id:
                clusters_by_id[opportunity_id] = cluster
        else:
            cluster = {
                "side": side,
                "start_ts": start,
                "end_ts": end,
                "rows": [r],
                "opportunity_ids": [opportunity_id] if opportunity_id else [],
            }
            clusters.append(cluster)
            if opportunity_id:
                clusters_by_id[opportunity_id] = cluster

    clusters.sort(key=lambda cluster: cluster["start_ts"])

    out_rows = []
    for cluster in clusters:
        rows_raw = cluster["rows"]
        side = cluster["side"]
        side_label = "BUY" if side == "buy" else "SELL" if side == "sell" else side.upper() or "—"
        bps_vals = [float(r.get("expected_move_bps")) for r in rows_raw if pd.notna(r.get("expected_move_bps"))]
        best_bps = max(bps_vals) if bps_vals else None
        min_bps = min(bps_vals) if bps_vals else None
        max_bps = max(bps_vals) if bps_vals else None
        best_row = max(
            rows_raw,
            key=lambda rr: float(rr.get("expected_move_bps")) if pd.notna(rr.get("expected_move_bps")) else float("-inf"),
        )
        timeframes = []
        for tf in sorted({int(r.get("timeframe_min")) for r in rows_raw if pd.notna(r.get("timeframe_min"))}):
            count = sum(1 for r in rows_raw if pd.notna(r.get("timeframe_min")) and int(r.get("timeframe_min")) == tf)
            timeframes.append(f"{tf}m" + (f" x{count}" if count > 1 else ""))
        actions = []
        labels = []
        for r in rows_raw:
            action = str(r.get("actual_bot_action", "") or "").replace("_", " ")
            label = str(r.get("label", "") or "").replace("_", " ")
            if action and action not in actions:
                actions.append(action)
            if label and label not in labels:
                labels.append(label)
        # [DAILY AUDIT FIX] Coverage is a PAIR measured against one window's own
        # heartbeat samples, so aligned + opposed <= 100 always holds within a
        # window.  Taking each side's max independently across the cluster drew
        # the halves from different windows and could display a pair summing over
        # 100% — describing no window the miner ever measured.  Report the
        # headline window's own pair: the same row whose entry/exit and best move
        # are already shown beside it.
        aligned_cov = best_row.get("aligned_coverage_pct")
        opposed_cov = best_row.get("opposed_coverage_pct")
        entry_px = best_row.get("expected_entry_px")
        exit_px = best_row.get("expected_exit_px")
        canonical_ids = list(cluster.get("opportunity_ids", []))
        legacy_id = legacy_opportunity_id(side, cluster["start_ts"].timestamp())
        opportunity_id = canonical_ids[0] if canonical_ids else legacy_id
        aliases: list[str] = []
        for raw_row in rows_raw:
            for alias in ";".join(
                [
                    str(raw_row.get("legacy_opportunity_id", "") or ""),
                    str(raw_row.get("opportunity_aliases", "") or ""),
                ]
            ).split(";"):
                if alias and alias not in aliases:
                    aliases.append(alias)
        if legacy_id and legacy_id not in aliases:
            aliases.append(legacy_id)
        out_rows.append(
            {
                "opportunity_id": opportunity_id,
                "legacy_opportunity_id": aliases[0] if aliases else legacy_id,
                "opportunity_aliases": ";".join(aliases),
                "opp #": short_opportunity_id(opportunity_id),
                "start_ts": cluster["start_ts"],
                "end_ts": cluster["end_ts"],
                "side": side,
                "side_label": side_label,
                "timeframes": " + ".join(timeframes) if timeframes else "—",
                "windows": len(rows_raw),
                "best_bps": best_bps,
                "min_bps": min_bps,
                "max_bps": max_bps,
                "entry_px": float(entry_px) if pd.notna(entry_px) else None,
                "exit_px": float(exit_px) if pd.notna(exit_px) else None,
                "bot_action": " + ".join(actions) if actions else "—",
                "label": " + ".join(labels) if labels else "—",
                "aligned_pct": float(aligned_cov) if pd.notna(aligned_cov) else None,
                "opposed_pct": float(opposed_cov) if pd.notna(opposed_cov) else None,
            }
        )

    out = pd.DataFrame(out_rows).sort_values("start_ts").reset_index(drop=True)
    # [DAILY AUDIT FIX] Filter only after the stable onset-derived ID exists.
    if start_ts is not None and not out.empty:
        out = out[out["end_ts"] >= start_ts].reset_index(drop=True)
    return out


def build_opportunity_table(opportunity_clusters: pd.DataFrame) -> pd.DataFrame:
    if opportunity_clusters.empty:
        return pd.DataFrame()

    rows = []
    for _, r in opportunity_clusters.sort_values("start_ts").iterrows():
        start = r.get("start_ts")
        end = r.get("end_ts")
        start_s = start.tz_convert(TZ).strftime("%m-%d %H:%M") if pd.notna(start) else "—"
        end_s = end.tz_convert(TZ).strftime("%H:%M") if pd.notna(end) else "—"
        side = str(r.get("side", "") or "").lower()
        side_label = str(r.get("side_label", "") or "—")
        entry_px = r.get("entry_px")
        exit_px = r.get("exit_px")
        best_bps = r.get("best_bps")
        min_bps = r.get("min_bps")
        max_bps = r.get("max_bps")
        move = _move_pct_label(side, best_bps)
        if pd.notna(min_bps) and pd.notna(max_bps) and abs(float(max_bps) - float(min_bps)) > 0.01:
            move = f"{move} best · range {_move_pct_label(side, min_bps)} to {_move_pct_label(side, max_bps)}"
        expected = f"{side_label} {fmt_usd(float(entry_px), 2, signed=False) if pd.notna(entry_px) else '—'} → {fmt_usd(float(exit_px), 2, signed=False) if pd.notna(exit_px) else '—'}"
        aligned = r.get("aligned_pct")
        opposed = r.get("opposed_pct")
        coverage = "—"
        if pd.notna(aligned) or pd.notna(opposed):
            aligned_v = float(aligned) if pd.notna(aligned) else 0.0
            opposed_v = float(opposed) if pd.notna(opposed) else 0.0
            coverage = f"aligned {aligned_v:.0f}% / opposed {opposed_v:.0f}%"
        label = str(r.get("label", "") or "—")
        action = str(r.get("bot_action", "") or "—")
        rows.append(
            {
                "opp #": r.get("opp #", "—"),
                "opportunity id": r.get("opportunity_id", "—"),
                "window": f"{start_s} → {end_s}",
                "timeframes": r.get("timeframes", "—"),
                "windows": int(r.get("windows") or 0),
                "expected": expected,
                "move": move,
                "bot action": action or "—",
                "coverage": coverage,
                "label": label or "—",
            }
        )

    out = pd.DataFrame(rows).reset_index(drop=True)
    return out


def dashboard_version_dir(version: str, current_vdir: Path) -> Path | None:
    """Resolve one PRL version without allowing another version's evidence."""
    version_name = str(version or "").strip()
    if not version_name:
        return None
    candidates = [current_vdir, PRL / version_name, PRL / "Old" / version_name]
    for candidate in candidates:
        if candidate.name == version_name and candidate.is_dir():
            return candidate
    return None


def load_cross_version_trade_opportunity_evidence(
    trade_model: pd.DataFrame,
    current_vdir: Path,
    start_ts: pd.Timestamp | None,
) -> tuple[pd.DataFrame, pd.DataFrame, str, bool]:
    """Load validated miner evidence for every version visible in the chart."""
    versions: list[str] = []
    if not trade_model.empty:
        if "version" in trade_model.columns:
            for value in trade_model["version"]:
                version = str(value or "").strip()
                if version.lower() not in {"", "nan", "none"} and version not in versions:
                    versions.append(version)
        if "trade_id" in trade_model.columns:
            for value in trade_model["trade_id"]:
                trade_id = str(value or "").strip()
                if "-T" not in trade_id:
                    continue
                version = trade_id.rsplit("-T", 1)[0]
                if version and version not in versions:
                    versions.append(version)
    if current_vdir.name not in versions:
        versions.append(current_vdir.name)
    # [S171] The miner scans only its own version's heartbeats, so every
    # release restarted it at zero and the chart showed only the current
    # version plus versions linked to a visible trade. With no recent trades,
    # four same-day releases hid every window mined in the previous 48 hours
    # (V9.22's 20 and V9.24's 18). Earlier versions are now read as CONTEXT:
    # the same step-back rule the evidence capture uses, only when the folder
    # exists, and a corrupt context file is skipped and named instead of
    # blanking the chart. Trade-linked versions keep the fail-closed rule.
    import re as _re

    context_versions: list[str] = []
    _match = _re.fullmatch(r"kucoin_bot_V(\d+)\.(\d+)", current_vdir.name)
    if _match:
        _major, _minor = int(_match.group(1)), int(_match.group(2))
        for _number in range(_minor - 1, max(_minor - 1 - 12, 0), -1):
            _name = f"kucoin_bot_V{_major}.{_number}"
            if _name not in versions:
                context_versions.append(_name)
    context_set = set(context_versions)
    versions.extend(context_versions)

    cluster_frames: list[pd.DataFrame] = []
    link_frames: list[pd.DataFrame] = []
    identity_errors: list[str] = []
    context_skipped: list[str] = []
    source_available = False
    for version in versions:
        version_dir = dashboard_version_dir(version, current_vdir)
        if version in context_set and (version_dir is None or not version_dir.is_dir()):
            continue
        if version_dir is None:
            identity_errors.append(f"{version}: PRL evidence directory missing")
            continue
        raw = load_daily_opportunities(str(version_dir))
        links = load_trade_opportunity_links(str(version_dir))
        identity_error = raw.attrs.get("identity_error") or links.attrs.get("identity_error")
        if identity_error and version in context_set:
            context_skipped.append(f"{version}: {identity_error}")
            continue
        if identity_error:
            identity_errors.append(f"{version}: {identity_error}")
            continue
        source_available = source_available or not raw.empty

        visible_trade_ids = set()
        if not trade_model.empty and "trade_id" in trade_model.columns:
            version_mask = (
                trade_model["version"].astype(str) == version
                if "version" in trade_model.columns
                else trade_model["trade_id"].astype(str).str.startswith(f"{version}-T")
            )
            visible_trade_ids = set(
                trade_model.loc[version_mask, "trade_id"].dropna().astype(str)
            )
        visible_links = (
            links[links["trade_id"].astype(str).isin(visible_trade_ids)].copy()
            if not links.empty and "trade_id" in links.columns
            else pd.DataFrame()
        )
        try:
            clusters = build_opportunity_clusters(raw, start_ts)
            # Preserve a frozen wave that begins before the selected range when
            # its canonical trade remains visible inside that range.
            clusters = add_linked_opportunity_history(clusters, visible_links, None)
        except Exception as exc:
            identity_errors.append(f"{version}: {exc}")
            continue
        if not clusters.empty:
            clusters = clusters.copy()
            clusters["version"] = version
            cluster_frames.append(clusters)
        if not visible_links.empty:
            visible_links["version"] = version
            link_frames.append(visible_links)

    if identity_errors:
        return (
            pd.DataFrame(),
            pd.DataFrame(),
            "; ".join(identity_errors),
            source_available,
        )
    clusters = (
        pd.concat(cluster_frames, ignore_index=True, sort=False)
        .sort_values("start_ts")
        .reset_index(drop=True)
        if cluster_frames
        else pd.DataFrame()
    )
    links = pd.concat(link_frames, ignore_index=True, sort=False) if link_frames else pd.DataFrame()
    clusters.attrs["context_skipped"] = context_skipped
    return clusters, links, "", source_available


def build_recent_round_trip_model(ledger_rows: pd.DataFrame) -> pd.DataFrame:
    """Build canonical round trips from the *complete* ledger history.

    [DAILY AUDIT FIX] Identity is assigned upstream from complete per-version
    history.  This function never invents a range-local T number.
    """
    if ledger_rows.empty or "event" not in ledger_rows.columns:
        return pd.DataFrame()

    df = ledger_rows.copy().sort_values("ts")
    for col in ("worker_tag", "side", "regime_name", "exit_reason", "_src", "trade_id"):
        if col not in df.columns:
            df[col] = ""

    entries = df[df["event"] == "ENTRY_TAKEN"].copy()
    closes = df[df["event"].isin(("EXIT_DONE", "TP_FILL"))].copy()
    if closes.empty:
        return pd.DataFrame()

    def lifecycle_key(row: pd.Series) -> str:
        trade_id = str(row.get("trade_id", "") or "")
        if trade_id and trade_id.lower() != "nan":
            return trade_id
        return "legacy|" + "|".join(
            str(row.get(col, "") or "") for col in ("_src", "worker_tag", "side", "entry_px")
        )

    closes["__lifecycle_key"] = closes.apply(lifecycle_key, axis=1)
    rows = []
    for _, grp in closes.groupby("__lifecycle_key", dropna=False, sort=False):
        grp = grp.sort_values("ts")
        first_close = grp.iloc[0]
        src = str(first_close.get("_src", "") or "")
        worker = str(first_close.get("worker_tag", "") or "")
        side = str(first_close.get("side", "") or "").lower()
        entry_px = first_close.get("entry_px")
        trade_id = str(first_close.get("trade_id", "") or "")

        if trade_id and trade_id.lower() != "nan":
            entry_match = entries[entries["trade_id"].astype(str) == trade_id].copy()
        else:
            entry_match = entries[
                (entries.get("_src", "") == src)
                & (entries.get("worker_tag", "") == worker)
                & (entries.get("side", "").astype(str).str.lower() == side)
            ].copy()
            if "entry_px" in entry_match.columns and pd.notna(entry_px):
                entry_match = entry_match[(entry_match["entry_px"] - entry_px).abs() < 0.0001]
            entry_match = entry_match[entry_match["ts"] <= first_close["ts"]]
        entry_row = entry_match.iloc[-1] if not entry_match.empty else None
        if entry_row is not None:
            trade_id = str(entry_row.get("trade_id", "") or trade_id)
            worker = str(entry_row.get("worker_tag", "") or worker)
            side = str(entry_row.get("side", "") or side).lower()
            entry_px = entry_row.get("entry_px", entry_px)

        def _row_qty(row: pd.Series | None) -> float | None:
            if row is None:
                return None
            qty_value = row.get("qty")
            if pd.notna(qty_value):
                try:
                    return float(qty_value)
                except (TypeError, ValueError):
                    pass
            match = re.search(r"(?:^|[| ;])(?:qty|deal)=([0-9.]+)", str(row.get("notes", "") or ""))
            return float(match.group(1)) if match else None

        # A partial TP is not a completed round trip.  Only EXIT_DONE or TP
        # fills covering >=90% of the entry quantity prove terminal lifecycle
        # state; the active-position row below owns any still-open remainder.
        entry_qty = _row_qty(entry_row)
        close_qty = sum((_row_qty(close_row) or 0.0) for _, close_row in grp.iterrows())
        terminal = bool((grp["event"] == "EXIT_DONE").any()) or bool(
            entry_qty and close_qty >= 0.90 * entry_qty
        )
        if not terminal:
            continue

        open_ts = entry_row["ts"] if entry_row is not None else pd.NaT
        close_ts = grp["ts"].max()
        direction = "SHORT" if side == "sell" else "LONG"
        entry_action = _trade_action(side, exit_leg=False)
        exit_action = _trade_action(side, exit_leg=True)

        def _leg_label(r) -> str:
            ts_s = r["ts"].tz_convert(TZ).strftime("%H:%M") if pd.notna(r.get("ts")) else "—"
            px_s = fmt_usd(float(r["exit_px"]), 2, signed=False) if pd.notna(r.get("exit_px")) else "—"
            reason = str(r.get("exit_reason", "") or r.get("event", "") or "")
            return f"{ts_s} {exit_action} {px_s} {reason}".strip()

        qty = grp.apply(_row_qty, axis=1)
        pnl = pd.to_numeric(grp.get("realized_pnl_bps"), errors="coerce")
        if len(qty) == len(grp) and qty.notna().any() and qty.sum() > 0:
            gross_bps = float((pnl.fillna(0) * qty.fillna(0)).sum() / qty.fillna(0).sum())
            pnl_usd = float(((pnl.fillna(0) - FEE_BPS_ROUND_TRIP) * grp["entry_px"].fillna(0) * qty.fillna(0) / 10000).sum())
        else:
            gross_bps = float(pnl.sum()) if pnl.notna().any() else None
            pnl_usd = None
        net_bps = gross_bps - FEE_BPS_ROUND_TRIP if gross_bps is not None else None

        hold_seconds = None
        if pd.notna(open_ts) and pd.notna(close_ts):
            hold_seconds = int((close_ts - open_ts).total_seconds())
        elif "hold_seconds" in grp.columns:
            hs = pd.to_numeric(grp["hold_seconds"], errors="coerce")
            hold_seconds = int(hs.max()) if hs.notna().any() else None

        rows.append(
            {
                "__sort_ts": open_ts if pd.notna(open_ts) else close_ts,
                "trade_id": trade_id,
                "trade code": trade_id,
                "trade #": short_trade_id(trade_id) if trade_id else "—",
                "status": "CLOSED",
                "opened_ts": open_ts,
                "closed_ts": close_ts,
                "worker": worker,
                "regime": str(entry_row.get("regime_name", "") if entry_row is not None else first_close.get("regime_name", "") or ""),
                "direction": direction,
                "side": side,
                "entry_action": entry_action,
                "exit_action": exit_action,
                "entry_px": float(entry_px) if pd.notna(entry_px) else None,
                "legs": "; ".join(_leg_label(r) for _, r in grp.iterrows()),
                "gross_bps": gross_bps,
                "net_bps": net_bps,
                "pnl_usd": pnl_usd,
                "hold_seconds": hold_seconds,
                "version": src,
            }
        )

    out = pd.DataFrame(rows)
    if out.empty:
        return out
    return out.sort_values("__sort_ts").reset_index(drop=True).drop(columns=["__sort_ts"])


def filter_trade_model_to_range(
    trade_model: pd.DataFrame,
    start_ts: pd.Timestamp | None,
) -> pd.DataFrame:
    """Filter canonical lifecycles by interval overlap without changing IDs."""
    if trade_model.empty or start_ts is None or pd.isna(start_ts):
        return trade_model.copy()
    end = trade_model.get("closed_ts", pd.Series(pd.NaT, index=trade_model.index))
    opened = trade_model.get("opened_ts", pd.Series(pd.NaT, index=trade_model.index))
    mask = (end >= start_ts) | (opened >= start_ts)
    return trade_model[mask].copy().reset_index(drop=True)


SESSION_TIMELINE_LOOKBACK_HOURS = 48


def trade_opportunity_range_start(
    range_key: str,
    range_start_ts: pd.Timestamp | None,
    session_start_ts: pd.Timestamp,
    *,
    now_ts: pd.Timestamp | None = None,
) -> pd.Timestamp | None:
    """One explicit cutoff for both sides of the comparison chart.

    [FIX 2026-07-19] The Session view anchored to LOCAL MIDNIGHT, so the
    trades-vs-opportunities panel blanked for hours after every local midnight
    — until the new day mined its first qualifying window — even though
    yesterday's windows were sitting right there (operator: "the graph keeps
    disappearing / comes back sometimes"). Session now uses a rolling
    48-hour floor instead: combined with the timeline's built-in 12-most-recent
    cap, it always shows the latest trades and opportunity windows regardless
    of the calendar-day boundary, and only ever empties when there is genuinely
    nothing in the last two days. Explicit ranges keep their exact cutoff.
    Both series still receive this one shared value, so they stay aligned.
    """
    if str(range_key or "").lower() == "session":
        now_ts = now_ts if now_ts is not None else pd.Timestamp.now(tz="UTC")
        return now_ts - pd.Timedelta(hours=SESSION_TIMELINE_LOOKBACK_HOURS)
    return range_start_ts


def build_active_position_model(
    state: dict,
    hb: dict,
    latest_ts: pd.Timestamp | None,
    version_name: str,
    effective_side: str | None,
    display_qty: float,
    upnl_pct: float | None,
    upnl_usd: float | None,
) -> pd.DataFrame:
    """Dashboard-only open-trade row from state/HB truth.

    Recent-trade ledger rows only appear after a TP/exit leg is written. This
    row keeps an active dust-hidden residual visible in the trade/opportunity
    timeline without mutating bot state.
    """
    mode = str(hb.get("mode") or state.get("mode") or "")
    if mode not in ("IN_POSITION", "IN_POSITION_RECOVER", "EXIT_PENDING"):
        return pd.DataFrame()
    side_label = effective_side if effective_side in ("LONG", "SHORT") else None
    if side_label is None:
        return pd.DataFrame()
    avg = to_float(hb.get("avg")) or to_float(state.get("avg_cost"))
    if not avg:
        return pd.DataFrame()
    open_raw = to_float(state.get("pos_open_ts"))
    open_ts = pd.to_datetime(open_raw, unit="s", utc=True) if open_raw and open_raw > 0 else pd.NaT
    close_ts = latest_ts if latest_ts is not None and pd.notna(latest_ts) else pd.Timestamp.now(tz="UTC")
    if pd.notna(close_ts) and close_ts.tzinfo is None:
        close_ts = close_ts.tz_localize("UTC")
    side = "buy" if side_label == "LONG" else "sell"
    gross_bps = (float(upnl_pct) * 100.0) if upnl_pct is not None else None
    tp2 = hb.get("tp2_order") if str(hb.get("tp2_order", "") or "").strip() not in {"", "-"} else hb.get("tp2", "—")
    worker = str(state.get("entry_intent_tag") or "ACTIVE")
    hold_seconds = None
    if pd.notna(open_ts) and pd.notna(close_ts):
        hold_seconds = int((close_ts - open_ts).total_seconds())
    row = {
        "__sort_ts": open_ts if pd.notna(open_ts) else close_ts,
        "opened_ts": open_ts,
        "closed_ts": close_ts,
        "status": "OPEN",
        "worker": worker,
        "regime": str(hb.get("reg", "") or ""),
        "direction": side_label,
        "side": side,
        "entry_action": _trade_action(side, exit_leg=False),
        "exit_action": _trade_action(side, exit_leg=True),
        "entry_px": float(avg),
        "legs": f"OPEN · TP2 {tp2} · qty {display_qty:.6f}",
        "gross_bps": gross_bps,
        "net_bps": None,
        "pnl_usd": upnl_usd,
        "hold_seconds": hold_seconds,
        "version": version_name,
        "trade_id": str(state.get("active_trade_id") or ""),
        "trade code": str(state.get("active_trade_id") or ""),
        "trade #": short_trade_id(state.get("active_trade_id")) or "OPEN",
    }
    return pd.DataFrame([row]).drop(columns=["__sort_ts"])


def format_recent_round_trips(trade_model: pd.DataFrame) -> pd.DataFrame:
    if trade_model.empty:
        return pd.DataFrame()
    rows = []
    for _, r in trade_model.iterrows():
        open_ts = r.get("opened_ts")
        close_ts = r.get("closed_ts")
        entry_px = r.get("entry_px")
        gross_bps = r.get("gross_bps")
        net_bps = r.get("net_bps")
        pnl_usd = r.get("pnl_usd")
        hold_seconds = r.get("hold_seconds")
        rows.append(
            {
                "trade #": r.get("trade #", "—"),
                "trade code": r.get("trade code", r.get("trade_id", "")),
                "opened": open_ts.tz_convert(TZ).strftime("%m-%d %H:%M") if pd.notna(open_ts) else "—",
                "closed": "open" if str(r.get("status", "")).upper() == "OPEN" else close_ts.tz_convert(TZ).strftime("%m-%d %H:%M") if pd.notna(close_ts) else "—",
                "worker": r.get("worker", ""),
                "regime": r.get("regime", ""),
                "direction": r.get("direction", ""),
                "entry": f"{r.get('entry_action', '—')} {fmt_usd(float(entry_px), 2, signed=False) if pd.notna(entry_px) else '—'}",
                "close / cover legs": r.get("legs", "—"),
                "gross": fmt_pct(float(gross_bps) / 100.0, 3) if pd.notna(gross_bps) else "—",
                "net est": fmt_pct(float(net_bps) / 100.0, 3) if pd.notna(net_bps) else "—",
                "net est $": fmt_usd(float(pnl_usd), 4) if pd.notna(pnl_usd) else "—",
                "hold": f"{int(float(hold_seconds) // 60)}m" if pd.notna(hold_seconds) else "—",
                "version": r.get("version", ""),
            }
        )
    return pd.DataFrame(rows)


# [DAILY AUDIT FIX] Observable decision flow for grouped trade-node records.
def load_trade_node_records() -> dict:
    path = PRL / "REPORTS" / "latest_trade_node_records.json"
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def build_trade_story_cards(payload: dict, limit: int = 8) -> list[dict]:
    records = payload.get("records") if isinstance(payload, dict) else []
    if not isinstance(records, list) or not records:
        return []

    def match(text: str, pattern: str, default: str = "—") -> str:
        found = re.search(pattern, text, flags=re.IGNORECASE)
        return found.group(1).strip() if found else default

    cards = []
    for record in records[-limit:]:
        if not isinstance(record, dict):
            continue
        trade_number = record.get("trade_number")
        trade_label = f"T{int(trade_number):03d}" if isinstance(trade_number, (int, float)) else str(record.get("trade_code") or "—")
        direction = str(record.get("direction") or "—").upper()
        worker = str(record.get("worker") or "—")
        market_detail = str(record.get("market_node") or "—")
        brain_detail = str(record.get("brain_node") or "—")
        quality_detail = str(record.get("advisory_node") or "—")
        execution_detail = str(record.get("execution_node") or "—")
        exit_detail = str(record.get("exit_node") or "—")
        is_open = str(record.get("exit_time") or "").lower() == "open" or "UNVERIFIED" in exit_detail.upper()
        gross_match = re.search(r"gross=([+-]?\d+(?:\.\d+)?)bps", exit_detail, flags=re.IGNORECASE)
        gross_bps = float(gross_match.group(1)) if gross_match else None
        result = "OPEN" if is_open else "WIN" if gross_bps is not None and gross_bps > 0 else "LOSS" if gross_bps is not None and gross_bps < 0 else "CLOSED"
        regime = match(market_detail, r"ledger reg=([^;]+)")
        ps6_state = match(market_detail, r"PS6 state=([^ ]+)")
        ps6_strength = match(market_detail, r"PS6[^;]*strength=([\d.]+)")
        mode = match(brain_detail, r"mode ([A-Z_]+)")
        selected = match(brain_detail, r"rank pick=([^ ]+)")
        expected_value = match(brain_detail, r"ev=([+-]?[\d.]+bps)")
        quality_ok = match(quality_detail, r"quality ok=([01])")
        quality_score = match(quality_detail, r"score=([\d.]+)")
        blocker = match(quality_detail, r"blocker=([^ ;]+)")
        fill_price = match(execution_detail, r"avg=([\d.]+)")
        fill_qty = match(execution_detail, r"filled qty=([\d.]+)")
        exit_reason = match(exit_detail, r"reason=([^;]+)")
        quality_summary = "No separate quality advisory recorded"
        if quality_detail not in {"", "-", "—"}:
            quality_summary = "Advisory allowed" if quality_ok == "1" else "Advisory flagged" if quality_ok == "0" else "Advisory recorded"
            if quality_score != "—":
                quality_summary += f" · score {quality_score}"
            if blocker not in {"—", "-"}:
                quality_summary += f" · blocker {blocker}"
        brain_summary = "No separate brain node recorded"
        if brain_detail not in {"", "-", "—"}:
            brain_summary = f"{mode} · selected {selected}"
            if expected_value != "—":
                brain_summary += f" · EV {expected_value}"
        cards.append(
            {
                "trade": trade_label,
                "title": f"{worker} {direction}",
                "direction": direction,
                "result": result,
                "result_label": "Still open" if is_open else f"{gross_bps:+.1f} bps" if gross_bps is not None else result.title(),
                "opened": str(record.get("entry_time") or "—"),
                "closed": str(record.get("exit_time") or "—"),
                "market": f"{regime} regime · PS6 {ps6_state}" + (f" ({ps6_strength})" if ps6_strength != "—" else ""),
                "decision": brain_summary,
                "quality": quality_summary,
                "entry": f"Filled at {fill_price} · qty {fill_qty}" if fill_price != "—" else "Entry execution recorded",
                "exit": "Waiting for the final exit" if is_open else f"{exit_reason} · {gross_bps:+.1f} bps" if gross_bps is not None else exit_reason,
                "observation": record.get("root_cause_note", "—"),
                "raw_flow": record.get("flow", "—"),
            }
        )
    return cards


def render_trade_node_flow() -> None:
    cards = build_trade_story_cards(load_trade_node_records())
    if not cards:
        return
    section(
        "Trade decision flow",
        "ORCH V2 is the decision brain. Quality is an advisory signal; execution and exit remain separate stages.",
    )
    st.markdown(
        "<style>"
        ".trade-path{display:grid;grid-template-columns:repeat(5,minmax(155px,1fr));gap:0;min-width:775px}"
        ".trade-path-step{position:relative;text-align:center;padding:0 10px}"
        ".trade-path-step:not(:first-child)::before{content:'';position:absolute;top:19px;right:50%;width:100%;height:2px;background:var(--line2)}"
        ".trade-path-step:not(:first-child)::after{content:'›';position:absolute;z-index:2;top:6px;left:-5px;color:var(--ink3);font-size:1.25rem;font-weight:700;background:var(--panel);padding:0 3px}"
        ".trade-path-node{position:relative;z-index:1;width:38px;height:38px;border-radius:50%;margin:0 auto 9px;display:flex;align-items:center;justify-content:center;background:var(--panel2);border:2px solid #315f78;color:var(--ink);font-size:.9rem;font-weight:700;box-shadow:0 0 0 5px var(--panel)}"
        ".trade-path-label{color:var(--ink3);font-size:.62rem;font-weight:700;letter-spacing:.06em}"
        ".trade-path-copy{color:var(--ink);font-size:.74rem;line-height:1.45;margin:7px auto 0;max-width:190px}"
        "</style>",
        unsafe_allow_html=True,
    )
    for card in reversed(cards):
        tone = GREEN if card["result"] == "WIN" else RED if card["result"] == "LOSS" else "#c9a66b" if card["result"] == "OPEN" else NEUTRAL
        outcome_symbol = "✓" if card["result"] == "WIN" else "✕" if card["result"] == "LOSS" else "…" if card["result"] == "OPEN" else "●"
        entry_icon = "↗" if card["direction"] == "LONG" else "↘" if card["direction"] == "SHORT" else "→"
        stages = (
            ("◇", "MARKET STATE", card["market"], "#315f78"),
            ("◆", "ORCH V2 DECIDED", card["decision"], "#557da0"),
            ("✓", "QUALITY ADVISORY", card["quality"], "#6f7790"),
            (entry_icon, "EXECUTION FILLED", card["entry"], "#c9a66b"),
            (outcome_symbol, "EXIT / STATUS", card["exit"], tone),
        )
        stage_html = "".join(
            f"<div class='trade-path-step' role='listitem' aria-label='{html.escape(label + ': ' + str(value), quote=True)}'>"
            f"<div class='trade-path-node' style='border-color:{color};color:{color};box-shadow:0 0 0 5px var(--panel),0 0 16px {color}33'>{icon}</div>"
            f"<div class='trade-path-label'>{label}</div>"
            f"<div class='trade-path-copy'>{html.escape(str(value))}</div>"
            "</div>"
            for icon, label, value, color in stages
        )
        st.markdown(
            "<div style='background:var(--panel);border:1px solid var(--line);border-left:3px solid " + tone + ";"
            "border-radius:10px;padding:15px 16px;margin:12px 0 18px'>"
            "<div style='display:flex;justify-content:space-between;gap:14px;align-items:flex-start;margin-bottom:12px'>"
            f"<div><span style='color:var(--ink);font-weight:700'>{html.escape(card['trade'])} · {html.escape(card['title'])}</span>"
            f"<div style='color:var(--ink3);font-size:.72rem;margin-top:3px'>{html.escape(card['opened'])} → {html.escape(card['closed'])}</div></div>"
            f"<span style='color:{tone};font-weight:700;white-space:nowrap'>{outcome_symbol} {html.escape(card['result_label'])}</span></div>"
            f"<div style='overflow-x:auto;padding:5px 0 3px'>{'<div class=\"trade-path\" role=\"list\" aria-label=\"Trade decision flow\">' + stage_html + '</div>'}</div>"
            "<div style='border-top:1px solid var(--line);margin-top:13px;padding-top:10px;color:var(--ink2);font-size:.75rem;line-height:1.4'>"
            f"<b style='color:var(--ink3)'>WHAT TO WATCH</b> · {html.escape(str(card['observation']))}</div></div>",
            unsafe_allow_html=True,
        )


# [DAILY AUDIT FIX] Keep a bounded chart without separating frozen trade/wave links.
def select_trade_opportunity_timeline_rows(
    trades: pd.DataFrame,
    opportunities: pd.DataFrame,
    frozen_links: pd.DataFrame | None = None,
    limit: int = 12,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Select recent renderable records, reserving opportunity slots for links."""
    cap = max(1, int(limit))
    selected_trades = trades.copy()
    if not selected_trades.empty:
        opened = pd.to_datetime(
            selected_trades.get("opened_ts", pd.Series(pd.NaT, index=selected_trades.index)),
            errors="coerce",
            utc=True,
        )
        closed = pd.to_datetime(
            selected_trades.get("closed_ts", pd.Series(pd.NaT, index=selected_trades.index)),
            errors="coerce",
            utc=True,
        )
        selected_trades["__timeline_ts"] = opened.fillna(closed)
        selected_trades = (
            selected_trades.dropna(subset=["__timeline_ts"])
            .sort_values("__timeline_ts")
            .tail(cap)
            .drop(columns=["__timeline_ts"])
            .reset_index(drop=True)
        )

    selected_opportunities = opportunities.copy()
    if not selected_opportunities.empty:
        selected_opportunities["__timeline_ts"] = pd.to_datetime(
            selected_opportunities.get(
                "start_ts", pd.Series(pd.NaT, index=selected_opportunities.index)
            ),
            errors="coerce",
            utc=True,
        )
        selected_opportunities = selected_opportunities.dropna(subset=["__timeline_ts"])
        required_aliases: set[str] = set()
        if (
            frozen_links is not None
            and not frozen_links.empty
            and not selected_trades.empty
            and "trade_id" in selected_trades.columns
        ):
            visible_trade_ids = {
                str(value)
                for value in selected_trades["trade_id"]
                if str(value or "").lower() not in {"", "nan", "none"}
            }
            for _, link in frozen_links.iterrows():
                trade_id = str(link.get("trade_id", "") or "")
                if trade_id in visible_trade_ids and str(link.get("opportunity_id", "") or ""):
                    required_aliases |= _opportunity_alias_set(link)

        # [DAILY AUDIT FIX] Reserve by the wave's full identity set: a frozen link
        # may name the wave by a preserved legacy alias, and matching the canonical
        # ID alone dropped that trade-linked wave off the capped timeline.
        required_mask = pd.Series(
            [
                bool(required_aliases & _opportunity_alias_set(row))
                for _, row in selected_opportunities.iterrows()
            ],
            index=selected_opportunities.index,
            dtype=bool,
        )
        required = selected_opportunities[required_mask].copy()
        if "opportunity_id" in required.columns:
            required = required.drop_duplicates(subset=["opportunity_id"], keep="last")
        remaining = selected_opportunities[~required_mask].copy()
        remaining = remaining.sort_values("__timeline_ts").tail(max(0, cap - len(required)))
        selected_opportunities = (
            pd.concat([required, remaining], ignore_index=True, sort=False)
            .sort_values("__timeline_ts")
            .drop(columns=["__timeline_ts"])
            .reset_index(drop=True)
        )
    return selected_trades, selected_opportunities


# [DAILY AUDIT FIX] Frozen trade/opportunity links are authoritative; only
# trades without a frozen record use the nearest same-side display fallback.
def pair_trade_opportunity_rows(
    timeline: pd.DataFrame,
    frozen_links: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    if timeline.empty:
        return timeline, pd.DataFrame(), []
    out = timeline.copy()
    out["pair_label"] = ""
    if "row_identity" not in out.columns:
        out["row_identity"] = [
            f"{row.get('kind', 'record')}|{row.get('row', 'row')}|{index}"
            for index, row in out.iterrows()
        ]
    if "trade_id" not in out.columns:
        out["trade_id"] = ""
    if "opportunity_id" not in out.columns:
        out["opportunity_id"] = ""
    if "version" not in out.columns:
        out["version"] = ""
    duplicate_labels = out.groupby("row")["row_identity"].transform("nunique") > 1
    for row_index, row in out[duplicate_labels & (out["kind"] == "Actual trade")].iterrows():
        trade_id = str(row.get("trade_id", "") or "")
        if "-T" not in trade_id:
            continue
        namespace, _ = trade_id.rsplit("-T", 1)
        namespace = namespace.removeprefix("kucoin_bot_")
        display_id = str(row.get("row", "")).replace("▶ TRADE · ", "")
        out.at[row_index, "row"] = f"▶ TRADE · {namespace}/{display_id}"
    for row_index, row in out[duplicate_labels & (out["kind"] == "Opportunity")].iterrows():
        version = str(row.get("version", "") or "").removeprefix("kucoin_bot_")
        if not version:
            continue
        display_id = str(row.get("row", "")).replace("◇ MINER · ", "")
        out.at[row_index, "row"] = f"◇ MINER · {version}/{display_id}"
    actual = out[out["kind"] == "Actual trade"].copy()
    opportunities = out[out["kind"] == "Opportunity"].copy()
    links = []
    matched_trade_rows: set[str] = set()
    opportunity_to_trades: dict[str, list[tuple[pd.Timestamp, str]]] = {}
    frozen_by_trade: dict[str, pd.Series] = {}
    if frozen_links is not None and not frozen_links.empty:
        for _, link in frozen_links.iterrows():
            trade_id = str(link.get("trade_id", "") or "")
            opportunity_id = str(link.get("opportunity_id", "") or "")
            if trade_id and opportunity_id:
                frozen_by_trade[trade_id] = link

    for trade_idx, trade in actual.iterrows():
        trade_side = "BUY" if str(trade.get("side", "")).upper() == "LONG" else "SELL"
        best = None
        best_score = None
        match_rule = "Display match: same side; overlap preferred; otherwise entry within 3h after wave"
        frozen = frozen_by_trade.get(str(trade.get("trade_id", "") or ""))
        if frozen is not None:
            frozen_opportunity_id = str(frozen.get("opportunity_id", "") or "")
            candidates = opportunities[
                opportunities["opportunity_id"].astype(str) == frozen_opportunity_id
            ]
            if not candidates.empty:
                opp_idx = candidates.sort_values("start").index[0]
                opp = candidates.loc[opp_idx]
                onset_gap_seconds = (trade["start"] - opp["start"]).total_seconds()
                best = (opp_idx, opp, onset_gap_seconds)
                match_rule = "Frozen trade_opportunity_links authority"
        else:
            candidates = opportunities[opportunities["side"].astype(str).str.upper() == trade_side]
            trade_version = str(trade.get("version", "") or "")
            if trade_version:
                candidates = candidates[candidates["version"].astype(str) == trade_version]
            for opp_idx, opp in candidates.iterrows():
                overlap_seconds = max(
                    0.0,
                    (min(trade["end"], opp["end"]) - max(trade["start"], opp["start"])).total_seconds(),
                )
                post_wave_seconds = (trade["start"] - opp["end"]).total_seconds()
                if overlap_seconds <= 0 and not (
                    0 <= post_wave_seconds <= pd.Timedelta(hours=3).total_seconds()
                ):
                    continue
                onset_gap_seconds = (trade["start"] - opp["start"]).total_seconds()
                score = (1 if overlap_seconds > 0 else 0, overlap_seconds, -abs(onset_gap_seconds))
                if best_score is None or score > best_score:
                    best = (opp_idx, opp, onset_gap_seconds)
                    best_score = score
        if best is None:
            continue

        _, opp, onset_gap_seconds = best
        lag_minutes = int(round(onset_gap_seconds / 60.0))
        lag_abs = abs(lag_minutes)
        lag_time = f"{lag_abs // 60}h {lag_abs % 60}m" if lag_abs >= 60 else f"{lag_abs}m"
        opp_id = str(opp["row"]).replace("◇ MINER · ", "")
        if lag_minutes > 0:
            lag_label = f"↳ entered {lag_time} after {opp_id} began"
            lag_badge = f"+{lag_time}"
        elif lag_minutes < 0:
            lag_label = f"↳ already in {lag_time} before {opp_id} began"
            lag_badge = f"−{lag_time}"
        else:
            lag_label = f"↳ entered as {opp_id} began"
            lag_badge = "0m"
        out.at[trade_idx, "pair_label"] = lag_label
        trade_row = str(trade["row"])
        opp_row = str(opp["row"])
        trade_identity = str(trade["row_identity"])
        opp_identity = str(opp["row_identity"])
        matched_trade_rows.add(trade_identity)
        opportunity_to_trades.setdefault(opp_identity, []).append((trade["start"], trade_identity))
        links.append(
            {
                "opp_start": opp["start"],
                "opp_row": opp_row,
                "opp_identity": opp_identity,
                "trade_start": trade["start"],
                "lag_midpoint": opp["start"] + ((trade["start"] - opp["start"]) / 2),
                "trade_row": trade_row,
                "trade_identity": trade_identity,
                "side": trade_side,
                "lag": lag_label.replace("↳ ", ""),
                "lag_badge": lag_badge,
                "match_rule": match_rule,
            }
        )

    sort_order: list[str] = []
    for _, opp in opportunities.sort_values("start").iterrows():
        opp_identity = str(opp["row_identity"])
        if opp_identity not in sort_order:
            sort_order.append(opp_identity)
        for _, trade_identity in sorted(opportunity_to_trades.get(opp_identity, [])):
            if trade_identity not in sort_order:
                sort_order.append(trade_identity)
    for _, trade in actual.sort_values("start").iterrows():
        trade_identity = str(trade["row_identity"])
        if trade_identity not in matched_trade_rows and trade_identity not in sort_order:
            sort_order.append(trade_identity)
    labels = dict(zip(out["row_identity"].astype(str), out["row"].astype(str)))
    row_keys = {
        identity: f"{position:02d}|{labels.get(identity, identity)}"
        for position, identity in enumerate(sort_order)
    }
    out["row_key"] = out["row_identity"].astype(str).map(row_keys)
    links_df = pd.DataFrame(links)
    if not links_df.empty:
        links_df["opp_key"] = links_df["opp_identity"].map(row_keys)
        links_df["trade_key"] = links_df["trade_identity"].map(row_keys)
    return out, links_df, [row_keys[identity] for identity in sort_order]


def trade_opportunity_timeline_chart(
    trades: pd.DataFrame,
    opportunities: pd.DataFrame,
    frozen_links: pd.DataFrame | None = None,
    desk_grades: dict | None = None,
):
    trades, opportunities = select_trade_opportunity_timeline_rows(
        trades, opportunities, frozen_links
    )
    rows = []
    if not trades.empty:
        for row_number, (_, r) in enumerate(trades.iterrows()):
            start = r.get("opened_ts")
            end = r.get("closed_ts")
            if pd.isna(start):
                start = end
            if pd.isna(start):
                continue
            is_open = str(r.get("status", "")).upper() == "OPEN"
            if pd.isna(end) and is_open:
                end = pd.Timestamp.now(tz=TZ)
            elif pd.isna(end) or end <= start:
                end = start + pd.Timedelta(minutes=1)
            direction = str(r.get("direction", "") or "—")
            net_bps = r.get("net_bps")
            net_s = f"{float(net_bps) / 100.0:+.3f}%" if pd.notna(net_bps) else "—"
            trade_code = str(r.get("trade_id", "") or r.get("trade code", "") or "")
            if trade_code.lower() in {"", "nan", "none"}:
                trade_code = f"{r.get('version', 'legacy')}|close-only|{start.value}|{row_number}"
            trade_number = str(r.get("trade #", "T??"))
            if trade_number.lower() in {"", "nan", "none"}:
                trade_number = "legacy-close"
            trade_id = f"{start.tz_convert(TZ).strftime('%Y%m%d')}-{trade_number}"
            result_mark = (
                "…"
                if is_open
                else "✓"
                if pd.notna(net_bps) and float(net_bps) > 0
                else "✕"
                if pd.notna(net_bps) and float(net_bps) < 0
                else "●"
            )
            result_state = (
                "OPEN"
                if result_mark == "…"
                else "POSITIVE"
                if result_mark == "✓"
                else "NEGATIVE"
                if result_mark == "✕"
                else "FLAT"
            )
            rows.append(
                {
                    "row": f"▶ TRADE · {trade_id}",
                    "row_identity": f"trade|{trade_code}",
                    "trade_id": trade_code,
                    "opportunity_id": "",
                    "version": str(r.get("version", "") or ""),
                    "start": start.tz_convert(TZ),
                    "end": end.tz_convert(TZ),
                    "series": f"Actual {direction}",
                    "kind": "Actual trade",
                    "side": direction,
                    "move": net_s,
                    "label": f"{r.get('worker', '—')} {direction} · {net_s}",
                    "result_mark": result_mark,
                    "result_state": result_state,
                    "detail": f"{trade_code} · {r.get('legs', '—')}",
                }
            )

    if not opportunities.empty and "start_ts" in opportunities.columns:
        for row_number, (_, r) in enumerate(opportunities.iterrows()):
            start = r.get("start_ts")
            end = r.get("end_ts")
            if pd.isna(start):
                continue
            if pd.isna(end) or end <= start:
                end = start + pd.Timedelta(minutes=1)
            side_label = str(r.get("side_label", "") or "—")
            move_s = _move_pct_label(str(r.get("side", "")), r.get("best_bps"))
            opp_id = str(r.get("opp #", "O??"))
            opportunity_id = str(r.get("opportunity_id", "") or opp_id)
            if opportunity_id.lower() in {"", "nan", "none"}:
                opportunity_id = f"opportunity|{start.value}|{row_number}"
            # [S79 LOOP] Desk tradeability grade on the wave's bar: could this
            # window actually have been traded, net of fees? Fail-soft lookup
            # by canonical ID or any preserved alias.
            desk_suffix = ""
            desk_detail = ""
            if desk_grades:
                hit = desk_grades.get(opportunity_id)
                if hit is None:
                    for alias in _opportunity_alias_set(r):
                        if alias in desk_grades:
                            hit = desk_grades[alias]
                            break
                if hit is not None:
                    grade, net_label = hit
                    desk_suffix = f" · desk {grade}"
                    desk_detail = f" · desk grade {grade} ({net_label} net of fee)"
            rows.append(
                {
                    "row": f"◇ MINER · {opp_id}",
                    "row_identity": f"opportunity|{opportunity_id}",
                    "trade_id": "",
                    "opportunity_id": opportunity_id,
                    "version": str(r.get("version", "") or ""),
                    "start": start.tz_convert(TZ),
                    "end": end.tz_convert(TZ),
                    "series": f"Opportunity {side_label}",
                    "kind": "Opportunity",
                    "side": side_label,
                    "move": move_s,
                    "label": f"{side_label} · {move_s} · {r.get('timeframes', '—')}{desk_suffix}",
                    "result_mark": "◇",
                    "result_state": "OPPORTUNITY",
                    "detail": f"{opportunity_id} · {r.get('bot_action', '—')}{desk_detail}",
                }
            )

    if not rows:
        # [FIX 2026-07-19] Operator: "I want the graph always showing even if
        # there is nothing." Draw a valid empty-state chart with the amber
        # now-line and a plain note, instead of returning None (which hid the
        # graph behind a caption). Kept minimal and single-dataset so it always
        # compiles in Vega.
        now_local = pd.Timestamp.now(tz=TZ)
        empty_frame = pd.DataFrame(
            {
                "now": [now_local],
                "msg": ["No trades or opportunity windows in the last 48h — the miner is watching; nothing has qualified yet."],
            }
        )
        now_rule = (
            alt.Chart(empty_frame)
            .mark_rule(strokeDash=[2, 3], strokeWidth=1.2, color="#c9a66b", opacity=0.85)
            .encode(x=alt.X("now:T", title=None, axis=alt.Axis(format="%b %d %H:%M", labelAngle=0)))
        )
        now_text = (
            alt.Chart(empty_frame)
            .mark_text(align="right", baseline="top", dx=-4, dy=2, color="#c9a66b", fontSize=9, fontWeight=700)
            .encode(x=alt.X("now:T"), text=alt.value(f"now {now_local.strftime('%H:%M')}"))
        )
        note = (
            alt.Chart(empty_frame)
            .mark_text(align="center", baseline="middle", color=INK2, fontSize=12)
            .encode(text="msg:N")
        )
        return apply_chart_theme(alt.layer(now_rule, now_text, note), height=200)
    timeline = pd.DataFrame(rows)
    timeline, pair_links, sort_order = pair_trade_opportunity_rows(timeline, frozen_links)
    domain = ["Actual LONG", "Actual SHORT", "Opportunity BUY", "Opportunity SELL"]
    colors = [GREEN, RED, "#4f8a6b", "#9b5555"]
    height = max(280, min(960, 42 * len(timeline) + 64))
    # [DAILY AUDIT FIX 2026-07-17] HH:MM-only labels on a multi-day span made
    # yesterday's and today's bars indistinguishable — the chart read as
    # "stuck on one day". Add the date to tick labels whenever the visible
    # span (including the now-marker) crosses a local calendar-day boundary.
    now_local = pd.Timestamp.now(tz=TZ)
    span_days = (
        pd.concat([timeline["start"], timeline["end"], pd.Series([now_local])])
        .dt.tz_convert(TZ)
        .dt.date
    )
    axis_format = "%H:%M" if span_days.nunique() <= 1 else "%b %d %H:%M"
    # [OPERATOR 2026-07-17] The axis used to END at the last bar, so a quiet
    # tape looked identical to a frozen chart. The now-rule datum stretches the
    # shared time scale to the current minute: the gap after the last bar IS
    # the quiet stretch, visible and growing with the clock.
    now_frame = pd.DataFrame(
        {"now": [now_local], "now_label": [f"now {now_local.strftime('%H:%M')}"]}
    )
    base = alt.Chart(timeline).encode(
        x=alt.X("start:T", title=None, axis=alt.Axis(format=axis_format, labelAngle=0)),
        y=alt.Y(
            "row_key:N",
            sort=sort_order,
            title=None,
            axis=alt.Axis(
                labelExpr="split(datum.label, '|')[1]",
                labelLimit=170,
                labelFontSize=10,
                labelFontWeight=600,
                labelPadding=10,
                ticks=False,
            ),
        ),
    )
    series_color = alt.Color(
        "series:N",
        scale=alt.Scale(domain=domain, range=colors),
        legend=None,
    )
    opportunities_layer = (
        base.transform_filter(alt.datum.kind == "Opportunity")
        .mark_bar(cornerRadius=7, height=18, fillOpacity=0.06, strokeWidth=1.8)
        .encode(x2="end:T", fill=series_color, stroke=series_color)
    )
    trades_layer = (
        base.transform_filter(alt.datum.kind == "Actual trade")
        .mark_bar(cornerRadius=7, height=18, opacity=0.96)
        .encode(x2="end:T", color=series_color)
    )
    labels_layer = base.mark_text(
        align="left",
        baseline="middle",
        dy=-14,
        color=INK,
        fontSize=10,
        fontWeight=600,
        limit=250,
    ).encode(text="label:N")
    entry_layer = (
        base.transform_filter(alt.datum.kind == "Actual trade")
        .mark_point(shape="triangle-right", filled=True, size=90, color=INK, stroke=BG, strokeWidth=1)
    )
    entry_guides_layer = (
        alt.Chart(timeline[timeline["kind"] == "Actual trade"])
        .mark_rule(strokeDash=[3, 4], opacity=0.24, strokeWidth=1)
        .encode(
            x=alt.X("start:T"),
            color=alt.Color(
                "side:N",
                scale=alt.Scale(domain=["LONG", "SHORT"], range=[GREEN, RED]),
                legend=None,
            ),
        )
    )
    # [FIX 2026-07-19] When there are no matched trade↔opportunity pairs (the
    # normal case for this low-frequency bot), these four layers used to be
    # degenerate placeholders — `alt.Chart(empty).mark_rule(opacity=0)` with NO
    # encoding block. Vega-Lite's compiler crashes on a mark-only layer inside a
    # layered spec ("Cannot read properties of undefined (reading 'shape')"),
    # which blanked the ENTIRE chart in the browser (server-side dict generation
    # still succeeded, so AppTest never caught it). The chart only rendered when
    # a trade happened to pair with a window — exactly the operator's "comes back
    # sometimes". Fix: omit these layers entirely when there are no pairs (None →
    # filtered out of the layer list below) instead of emitting invalid stubs.
    if pair_links.empty:
        pair_vertical_layer = None
        pair_lag_layer = None
        opportunity_onset_layer = None
        lag_labels_layer = None
    else:
        pair_trace_color = alt.Color(
            "side:N",
            scale=alt.Scale(domain=["BUY", "SELL"], range=[GREEN, RED]),
            legend=None,
        )
        pair_vertical_layer = (
            alt.Chart(pair_links)
            .mark_rule(strokeDash=[3, 3], strokeWidth=1.5, opacity=0.7)
            .encode(
                x=alt.X("opp_start:T"),
                y=alt.Y("opp_key:N", sort=sort_order),
                y2=alt.Y2("trade_key:N"),
                color=pair_trace_color,
            )
        )
        pair_lag_layer = (
            alt.Chart(pair_links)
            .mark_rule(strokeDash=[3, 3], strokeWidth=1.5, opacity=0.7)
            .encode(
                x=alt.X("opp_start:T"),
                x2=alt.X2("trade_start:T"),
                y=alt.Y("trade_key:N", sort=sort_order),
                color=pair_trace_color,
                tooltip=[
                    alt.Tooltip("opp_row:N", title="Opportunity"),
                    alt.Tooltip("trade_row:N", title="Matched trade"),
                    alt.Tooltip("lag:N", title="Entry timing"),
                    alt.Tooltip("match_rule:N", title="Pairing rule"),
                ],
            )
        )
        opportunity_onset_layer = (
            alt.Chart(pair_links)
            .mark_point(shape="diamond", filled=True, size=72, stroke=BG, strokeWidth=1)
            .encode(
                x=alt.X("opp_start:T"),
                y=alt.Y("opp_key:N", sort=sort_order),
                color=pair_trace_color,
                tooltip=[
                    alt.Tooltip("opp_row:N", title="Opportunity onset"),
                    alt.Tooltip("opp_start:T", title="Onset", format="%m-%d %H:%M"),
                ],
            )
        )
        lag_labels_layer = (
            alt.Chart(pair_links)
            .mark_text(align="center", baseline="middle", dy=14, color=INK2, fontSize=9, fontWeight=600)
            .encode(
                x=alt.X("lag_midpoint:T"),
                y=alt.Y("trade_key:N", sort=sort_order),
                text="lag_badge:N",
                tooltip=[alt.Tooltip("lag:N", title="Entry timing")],
            )
        )
    result_layer = (
        alt.Chart(timeline)
        .transform_filter(alt.datum.kind == "Actual trade")
        .mark_text(align="left", baseline="middle", dx=7, fontSize=13, fontWeight=700)
        .encode(
            x=alt.X("end:T"),
            y=alt.Y("row_key:N", sort=sort_order),
            text="result_mark:N",
            color=alt.Color(
                "result_state:N",
                scale=alt.Scale(
                    domain=["POSITIVE", "NEGATIVE", "OPEN", "FLAT"],
                    range=[GREEN, RED, "#c9a66b", NEUTRAL],
                ),
                legend=None,
            ),
        )
    )
    hover_layer = base.mark_bar(opacity=0, height=38).encode(
        x2="end:T",
        color=alt.Color(
            "series:N", scale=alt.Scale(domain=domain, range=colors), legend=None
        ),
        tooltip=[
            alt.Tooltip("row:N", title="Record"),
            alt.Tooltip("kind:N", title="Type"),
            alt.Tooltip("side:N", title="Side"),
            alt.Tooltip("move:N", title="Move / net"),
            alt.Tooltip("start:T", title="From", format="%m-%d %H:%M"),
            alt.Tooltip("end:T", title="To", format="%m-%d %H:%M"),
            alt.Tooltip("detail:N", title="What happened"),
        ],
    )
    now_rule_layer = (
        alt.Chart(now_frame)
        .mark_rule(strokeDash=[2, 3], strokeWidth=1.2, color="#c9a66b", opacity=0.85)
        .encode(x=alt.X("now:T"))
    )
    now_label_layer = (
        alt.Chart(now_frame)
        .mark_text(align="right", baseline="top", dx=-4, dy=2, color="#c9a66b", fontSize=9, fontWeight=700)
        .encode(x=alt.X("now:T"), y=alt.value(0), text="now_label:N")
    )
    # Only real, encoded layers go into the layered spec. Pair layers are None
    # when there are no matched pairs; a mark-only stub layer crashes Vega-Lite.
    layers = [
        layer
        for layer in (
            entry_guides_layer,
            pair_vertical_layer,
            pair_lag_layer,
            opportunity_onset_layer,
            opportunities_layer,
            trades_layer,
            labels_layer,
            lag_labels_layer,
            entry_layer,
            result_layer,
            now_rule_layer,
            now_label_layer,
            hover_layer,
        )
        if layer is not None
    ]
    return apply_chart_theme(alt.layer(*layers), height=height)


NUMERIC = {"px", "bid", "ask", "sprd", "p", "chop", "pb", "dir", "pos",
           "vol", "norm", "rsi", "obi", "adx", "dip", "dim", "avg",
           "q_free", "b_free", "q_total", "b_total", "q_liab", "b_liab",
           "total_asset", "net_asset", "open", "upnl_usd"}
DURATION = {"hold", "cd", "ws_age", "c1", "c5"}


def first_not_none(*values):
    for value in values:
        if value is not None:
            return value
    return None


def local_session_start_utc() -> pd.Timestamp:
    return pd.Timestamp.now(tz=TZ).normalize().tz_convert("UTC")


def hb_net_asset_series(hb_rows: pd.DataFrame) -> pd.Series:
    """Net account value from heartbeat rows; returns empty when old HBs lack liability fields."""
    if hb_rows.empty:
        return pd.Series(dtype="float64")
    # [PERF 2026-07-18] one-pass frame build; .apply(pd.Series) was 13x slower.
    parsed = pd.DataFrame([parse_hb(v) for v in hb_rows["detail"]], index=hb_rows.index)

    def row_net_asset(row) -> float | None:
        direct = first_not_none(to_float(row.get("net_asset")), to_float(row.get("total_asset")))
        if direct is not None:
            return direct
        px_v = to_float(row.get("px"))
        q_total_v = to_float(row.get("q_total"))
        b_total_v = to_float(row.get("b_total"))
        if px_v is None or (q_total_v is None and b_total_v is None):
            return None
        q_liab_v = to_float(row.get("q_liab")) or 0.0
        b_liab_v = to_float(row.get("b_liab")) or 0.0
        return ((q_total_v or 0.0) - q_liab_v) + (((b_total_v or 0.0) - b_liab_v) * px_v)

    vals = parsed.apply(row_net_asset, axis=1)
    out = pd.Series(pd.to_numeric(vals, errors="coerce").values, index=hb_rows["ts_parsed"])
    return out.dropna()


def build_latest_heartbeat_table(hb_rows: pd.DataFrame, limit: int = 20) -> pd.DataFrame:
    """Compact raw HB table for checking live desk math against source rows."""
    if hb_rows.empty:
        return pd.DataFrame()
    rows = []
    for _, r in hb_rows.tail(limit).iterrows():
        d = parse_hb(str(r.get("detail", "")))
        ts = r.get("ts_parsed")
        if pd.notna(ts):
            if getattr(ts, "tzinfo", None) is None:
                ts = ts.tz_localize("UTC")
            ts_s = ts.tz_convert(TZ).strftime("%m-%d %H:%M:%S")
        else:
            ts_s = "—"
        px_v = to_float(d.get("px"))
        pos_v = to_float(d.get("pos"))
        avg_v = to_float(d.get("avg"))
        q_total = to_float(d.get("q_total"))
        b_total = to_float(d.get("b_total"))
        q_liab = to_float(d.get("q_liab")) or 0.0
        b_liab = to_float(d.get("b_liab")) or 0.0
        net_eth = (b_total - b_liab) if b_total is not None else None
        net_quote = (q_total - q_liab) if q_total is not None else None
        upnl_usd = to_float(d.get("upnl_usd"))
        upnl_pct = to_pct_float(d.get("upnl"))
        net_asset = to_float(d.get("net_asset"))
        rows.append({
            "time": ts_s,
            "mode": d.get("mode", "—"),
            "side": d.get("side", "—"),
            "px": fmt_usd(px_v, 2, signed=False) if px_v is not None else "—",
            "HB pos $": fmt_usd(abs(pos_v), 2, signed=False) if pos_v is not None else "—",
            "net ETH": f"{net_eth:+.8f}" if net_eth is not None else "—",
            "net quote": fmt_usd(net_quote, 2, signed=True) if net_quote is not None else "—",
            "avg": fmt_usd(avg_v, 2, signed=False) if avg_v is not None else "—",
            "uPnL": fmt_usd(upnl_usd, 4) if upnl_usd is not None else (fmt_pct(upnl_pct) if upnl_pct is not None else "—"),
            "TP1": d.get("tp1_order") or d.get("tp1") or "—",
            "TP2": d.get("tp2_order") or d.get("tp2") or "—",
            "net asset": fmt_usd(net_asset, 2, signed=False) if net_asset is not None else "—",
            "open": d.get("open", "—"),
        })
    return pd.DataFrame(rows)


def pill(text: str, cls: str = "", dot=True) -> str:
    klass = "pill"
    if cls: klass += " " + cls
    if dot: klass += " dot"
    return f"<span class='{klass}'>{text}</span>"


def bar(pct: float, color: str) -> str:
    """custom progress bar — dark-grey track, coloured fill."""
    pct = max(0.0, min(1.0, pct if pct is not None else 0)) * 100
    return (
        f"<div style='background:{LINE};height:6px;border-radius:3px;"
        f"overflow:hidden;margin-top:6px;'>"
        f"<div style='width:{pct:.1f}%;height:100%;background:{color};"
        f"border-radius:3px;'></div></div>"
    )


def section(title: str, explainer: str = ""):
    hint = f"<span class='sec-help'>{explainer}</span>" if explainer else ""
    st.markdown(f"<div class='sec'><span>{title}</span>{hint}</div>", unsafe_allow_html=True)


# ========== altair theme ==========
def apply_chart_theme(ch, height: int = 260, pad_right: int = 16):
    # pad_right can be widened to leave room for direct end-of-line labels.
    return (ch
            .properties(
                height=height,
                padding={"left": 12, "right": pad_right, "top": 10, "bottom": 10},
                autosize={"type": "fit", "contains": "padding"},
            )
            .configure_view(stroke=LINE, strokeWidth=1)
            .configure_axis(
                gridColor=LINE, gridOpacity=0.5, gridDash=[2, 3],
                domainColor=LINE2, tickColor=LINE2,
                labelColor=INK2, titleColor=INK2,
                labelFontSize=10, titleFontSize=11, titleFontWeight=500,
                labelPadding=8, titlePadding=10,
                labelFont="-apple-system,Helvetica,Arial",
                titleFont="-apple-system,Helvetica,Arial",
            )
            .configure_legend(
                labelColor=INK2, titleColor=INK3,
                labelFontSize=11, symbolSize=80,
                orient="top", titleOrient="top",
                padding=8,
            )
            .configure(background=PANEL)
            )


def top_series_legend(columns: int = 3):
    return alt.Legend(
        title=None,
        orient="top",
        direction="horizontal",
        columns=max(1, columns),
        offset=6,
        padding=0,
        symbolSize=90,
        labelColor=INK2,
        labelFontSize=11,
    )


def desk_series_label(name: str) -> str:
    return {
        "px": "Price",
        "tp1_px": "TP1",
        "tp2_px": "TP2",
        "p": "p",
        "chop": "chop",
        "pb": "pb",
        "adx": "adx",
        "dir_scaled": "dir",
    }.get(name, name)


def line_chart(df: pd.DataFrame, y_field: str, y_title: str, color=NEUTRAL,
               height: int = 260, domain=None, baseline: float | None = None):
    """single-series line chart, smooth + subtle area fill; optional baseline
    reference rule (e.g. Vol-norm's 1.0 normal level)."""
    data = df.reset_index().rename(columns={df.index.name or "index": "ts"})
    base = alt.Chart(data).encode(
        x=alt.X("ts:T", title=None, axis=alt.Axis(format="%H:%M", labelAngle=0)),
        y=alt.Y(f"{y_field}:Q", title=y_title,
                scale=alt.Scale(domain=domain, zero=False) if domain else alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("ts:T", title="time", format="%b %d %H:%M:%S"),
                 alt.Tooltip(f"{y_field}:Q", title=y_title, format=".3f")],
    )
    area = base.mark_area(opacity=0.12, color=color, interpolate="monotone")
    line = base.mark_line(color=color, strokeWidth=1.6, interpolate="monotone")
    layers = area + line
    if baseline is not None:
        ref = alt.Chart(pd.DataFrame({"y": [baseline]})).mark_rule(
            color=INK3, strokeDash=[2, 3], opacity=0.5).encode(y="y:Q")
        layers = ref + layers
    return apply_chart_theme(layers, height=height)


def multi_line_chart(df: pd.DataFrame, fields: list[str], y_title: str,
                     colors: list[str] | None = None, height: int = 260, domain=None,
                     legend: bool = True):
    data = df[fields].reset_index().rename(columns={df.index.name or "index": "ts"})
    long = data.melt("ts", var_name="series", value_name="value").dropna()
    long["series_label"] = long["series"].map(desk_series_label)
    palette = colors or [GREEN, RED, NEUTRAL, "#c9a66b", "#7ea9d0"]
    ch = alt.Chart(long).mark_line(strokeWidth=1.6, interpolate="monotone").encode(
        x=alt.X("ts:T", title=None, axis=alt.Axis(format="%H:%M", labelAngle=0)),
        y=alt.Y("value:Q", title=y_title,
                scale=alt.Scale(domain=domain) if domain else alt.Undefined),
        color=alt.Color("series_label:N",
                        scale=alt.Scale(domain=[desk_series_label(f) for f in fields], range=palette[:len(fields)]),
                        legend=top_series_legend(columns=len(fields)) if legend else None),
        tooltip=[alt.Tooltip("ts:T", title="time", format="%b %d %H:%M:%S"),
                 alt.Tooltip("series_label:N", title="series"),
                 alt.Tooltip("value:Q", format=".3f")],
    )
    return apply_chart_theme(ch, height=height)


def _padded_domain(series: pd.Series, pad_ratio: float = 0.08) -> list[float] | None:
    vals = pd.to_numeric(series, errors="coerce").dropna()
    if vals.empty:
        return None
    lo = float(vals.min())
    hi = float(vals.max())
    if lo == hi:
        pad = max(abs(lo) * pad_ratio, 1.0)
    else:
        pad = max((hi - lo) * pad_ratio, 0.50)
    return [lo - pad, hi + pad]


def price_tp_chart(df: pd.DataFrame, height: int = 280):
    fields = [c for c in ("px", "tp1_px", "tp2_px") if c in df.columns and df[c].notna().any()]
    if not fields:
        return None
    data = df[fields].reset_index().rename(columns={df.index.name or "index": "ts"})
    long = data.melt("ts", var_name="series", value_name="value").dropna()
    long["series_label"] = long["series"].map(desk_series_label)
    domain = _padded_domain(long["value"])
    series_colors = {"px": NEUTRAL, "tp1_px": GREEN, "tp2_px": RED}
    series_dashes = {"px": [1, 0], "tp1_px": [5, 4], "tp2_px": [2, 5]}
    ch = alt.Chart(long).mark_line(strokeWidth=1.7, interpolate="monotone").encode(
        x=alt.X("ts:T", title=None, axis=alt.Axis(format="%H:%M", labelAngle=0)),
        y=alt.Y("value:Q", title="ETH-USDT",
                scale=alt.Scale(domain=domain, zero=False, nice=False) if domain else alt.Scale(zero=False)),
        color=alt.Color(
            "series_label:N",
            scale=alt.Scale(domain=[desk_series_label(f) for f in fields], range=[series_colors[f] for f in fields]),
            legend=top_series_legend(columns=len(fields)),
        ),
        strokeDash=alt.StrokeDash(
            "series_label:N",
            scale=alt.Scale(domain=[desk_series_label(f) for f in fields], range=[series_dashes[f] for f in fields]),
            legend=None,
        ),
        tooltip=[
            alt.Tooltip("ts:T", title="time", format="%b %d %H:%M:%S"),
            alt.Tooltip("series_label:N", title="series"),
            alt.Tooltip("value:Q", format=",.2f"),
        ],
    )
    return apply_chart_theme(ch, height=height)


def direction_adx_chart(df: pd.DataFrame, height: int = 260):
    fields = [c for c in ("adx", "dir_scaled") if c in df.columns and df[c].notna().any()]
    if not fields:
        return None
    data = df[fields].reset_index().rename(columns={df.index.name or "index": "ts"})
    long = data.melt("ts", var_name="series", value_name="value").dropna()
    long["series_label"] = long["series"].map(desk_series_label)
    ch = alt.Chart(long).mark_line(strokeWidth=1.6, interpolate="monotone").encode(
        x=alt.X("ts:T", title=None, axis=alt.Axis(format="%H:%M", labelAngle=0)),
        y=alt.Y("value:Q", title="ADX / dir scaled", scale=alt.Scale(domain=[0, 100], zero=False)),
        color=alt.Color(
            "series_label:N",
            scale=alt.Scale(domain=[desk_series_label(f) for f in fields], range=[NEUTRAL, GREEN]),
            legend=None,  # identity lives in the header chips (full-height plot)
        ),
        strokeDash=alt.StrokeDash(
            "series_label:N",
            scale=alt.Scale(domain=[desk_series_label(f) for f in fields], range=[[1, 0], [4, 4]]),
            legend=None,
        ),
        tooltip=[
            alt.Tooltip("ts:T", title="time", format="%b %d %H:%M:%S"),
            alt.Tooltip("series_label:N", title="series"),
            alt.Tooltip("value:Q", format=".2f"),
        ],
    )
    band25 = alt.Chart(pd.DataFrame({"y": [25]})).mark_rule(
        color=INK3, strokeDash=[2, 3], opacity=0.5).encode(y="y:Q")
    mid = alt.Chart(pd.DataFrame({"y": [50]})).mark_rule(
        color=INK3, strokeDash=[1, 4], opacity=0.35).encode(y="y:Q")
    return apply_chart_theme(band25 + mid + ch, height=height)


def pnl_line_chart(df: pd.DataFrame, y_field: str, y_title: str, height: int = 280):
    """area line coloured by sign — green above zero, red below."""
    data = df.reset_index().rename(columns={df.index.name or "index": "ts"})
    base = alt.Chart(data).encode(
        x=alt.X("ts:T", title=None, axis=alt.Axis(format="%H:%M", labelAngle=0)),
        y=alt.Y(f"{y_field}:Q", title=y_title),
        tooltip=[alt.Tooltip("ts:T", title="time", format="%b %d %H:%M:%S"),
                 alt.Tooltip(f"{y_field}:Q", title=y_title, format="+.3f")],
    )
    color_cond = alt.condition(f"datum.{y_field} >= 0", alt.value(GREEN), alt.value(RED))
    area = base.mark_area(opacity=0.18, interpolate="monotone").encode(color=color_cond)
    line = base.mark_line(strokeWidth=1.8, interpolate="monotone").encode(color=color_cond)
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(
        color=INK3, strokeDash=[2, 3], opacity=0.5).encode(y="y:Q")
    return apply_chart_theme(zero + area + line, height=height)


def signed_line_chart(df: pd.DataFrame, y_field: str, y_title: str,
                      domain=None, height: int = 260):
    """line that colours green when positive, red when negative, with zero rule."""
    data = df.reset_index().rename(columns={df.index.name or "index": "ts"})
    y_enc = alt.Y(f"{y_field}:Q", title=y_title,
                  scale=alt.Scale(domain=domain) if domain else alt.Undefined)
    color_cond = alt.condition(f"datum.{y_field} >= 0", alt.value(GREEN), alt.value(RED))
    base = alt.Chart(data).encode(
        x=alt.X("ts:T", title=None, axis=alt.Axis(format="%H:%M", labelAngle=0)),
        y=y_enc,
        tooltip=[alt.Tooltip("ts:T", title="time", format="%b %d %H:%M:%S"),
                 alt.Tooltip(f"{y_field}:Q", title=y_title, format="+.3f")],
    )
    area = base.mark_area(opacity=0.15, interpolate="monotone").encode(color=color_cond)
    line = base.mark_line(strokeWidth=1.6, interpolate="monotone").encode(color=color_cond)
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(
        color=INK3, strokeDash=[2, 3], opacity=0.5).encode(y="y:Q")
    return apply_chart_theme(zero + area + line, height=height)


REGIME_LABELS = {"p": "Trend", "chop": "Chop", "pb": "Breakout"}
REGIME_ORDER = ["Trend", "Chop", "Breakout"]
REGIME_COLORS = [GREEN, RED, BLUE]


REGIME_CHIP_COLORS = {"Trend": GREEN, "Chop": RED, "Breakout": BLUE}


def last_num(df: pd.DataFrame, col: str):
    """Latest finite numeric value in a column, or None."""
    if col not in df.columns:
        return None
    vals = pd.to_numeric(df[col], errors="coerce").dropna()
    return float(vals.iloc[-1]) if not vals.empty else None


def stat_chip_row(*chips) -> str:
    """One compact colored-dot value row shared by every heartbeat panel: the
    dot carries the series hue; the label, value, and state wear ink tokens.
    Each chip is (dot_color, label, value_str[, state_str]). Matches the
    trades-vs-opportunities legend style so all panels read as one design."""
    spans = []
    for chip in chips:
        dot, label, value = chip[0], chip[1], chip[2]
        state = chip[3] if len(chip) > 3 and chip[3] else ""
        state_html = f" · {state}" if state else ""
        spans.append(
            f"<span><b style='color:{dot}'>&#9679;</b> {label} "
            f"<b style='color:var(--ink)'>{value}</b>{state_html}</span>"
        )
    return (
        "<div style='display:flex;flex-wrap:wrap;gap:18px;margin:2px 0 8px;"
        "color:var(--ink2);font-size:.72rem'>" + "".join(spans) + "</div>"
    )


def direction_adx_chips(df: pd.DataFrame) -> str | None:
    """Current trend strength (ADX) and direction bias, in plain words."""
    chips = []
    adx = last_num(df, "adx")
    if adx is not None:
        state = "trending" if adx >= 25 else ("no trend" if adx < 20 else "weak")
        chips.append((NEUTRAL, "ADX", f"{adx:.0f}", state))
    d = last_num(df, "dir")
    if d is not None:
        chips.append((GREEN, "Dir", "up") if d > 0
                     else (RED, "Dir", "down") if d < 0
                     else (NEUTRAL, "Dir", "flat"))
    return stat_chip_row(*chips) if chips else None


def obi_chip(df: pd.DataFrame) -> str | None:
    """Order-book imbalance: bid-heavy (buyers) vs ask-heavy (sellers)."""
    v = last_num(df, "obi")
    if v is None:
        return None
    if v > 0.1:
        dot, state = GREEN, "bid-heavy"
    elif v < -0.1:
        dot, state = RED, "ask-heavy"
    else:
        dot, state = NEUTRAL, "balanced"
    return stat_chip_row((dot, "OBI", f"{v:+.2f}", state))


def volnorm_chip(df: pd.DataFrame) -> str | None:
    """Volatility vs its recent baseline of 1.0."""
    v = last_num(df, "norm")
    if v is None:
        return None
    state = "calm" if v < 0.7 else ("active" if v > 1.3 else "normal")
    return stat_chip_row((NEUTRAL, "Vol-norm", f"{v:.2f}", state))


def spread_chip(df: pd.DataFrame) -> str | None:
    """Bid-ask spread — tight is cheap to trade, wide is costly."""
    v = last_num(df, "sprd")
    if v is None:
        return None
    if v < 0.05:
        dot, state = GREEN, "tight"
    elif v > 0.15:
        dot, state = RED, "wide"
    else:
        dot, state = NEUTRAL, "normal"
    return stat_chip_row((dot, "Spread", f"{v:.3f}", state))


def feed_health_chip(df: pd.DataFrame) -> str | None:
    """Seconds since the last websocket tick — fresh is near zero."""
    v = last_num(df, "ws_age")
    if v is None:
        return None
    if v <= 2:
        dot, state = GREEN, "fresh"
    elif v > 10:
        dot, state = RED, "stale"
    else:
        dot, state = NEUTRAL, "ok"
    return stat_chip_row((dot, "Feed age", f"{v:.0f}s", state))


def cancel_chip(df: pd.DataFrame) -> str | None:
    """Recent cancel-burst gauges c1 (last minute) and c5 (last 5 minutes)."""
    chips = []
    c1 = last_num(df, "c1")
    c5 = last_num(df, "c5")
    if c1 is not None:
        chips.append((RED, "c1", f"{c1:.0f}s"))
    if c5 is not None:
        chips.append((NEUTRAL, "c5", f"{c5:.0f}s"))
    return stat_chip_row(*chips) if chips else None


def ledger_pnl_chip(cum_pct) -> str | None:
    """Latest cumulative realized PnL % across closed trades in range."""
    if cum_pct is None or pd.isna(cum_pct):
        return None
    v = float(cum_pct)
    dot = GREEN if v >= 0 else RED
    return stat_chip_row((dot, "Cumulative", f"{v:+.2f}%"))


def regime_current_values(df: pd.DataFrame) -> dict[str, float]:
    """Latest probability per regime, in display order, for the header chips."""
    out: dict[str, float] = {}
    for key in ("p", "chop", "pb"):
        v = last_num(df, key)
        if v is not None:
            out[REGIME_LABELS[key]] = v
    return out


def regime_probability_chips(values: dict[str, float]) -> str:
    return stat_chip_row(*[
        (REGIME_CHIP_COLORS[label], label, f"{values[label] * 100:.0f}%")
        for label in REGIME_ORDER if label in values
    ])


def regime_prob_chart(df: pd.DataFrame, height: int = 280):
    """Regime probabilities as clean % lines with a subtle area body and a 50%
    'coin-flip' reference line. Identity lives in the header chip row (the
    legend, moved out of the plot), so the plot itself is full height/width and
    matches the RSI panel beside it."""
    fields = [c for c in ("p", "chop", "pb") if c in df.columns]
    if not fields:
        return None
    data = df[fields].reset_index().rename(columns={df.index.name or "index": "ts"})
    long = data.melt("ts", var_name="k", value_name="v").dropna()
    if long.empty:
        return None
    long["series"] = long["k"].map(REGIME_LABELS)
    color = alt.Color(
        "series:N",
        scale=alt.Scale(domain=REGIME_ORDER, range=REGIME_COLORS),
        legend=None,
    )
    x = alt.X("ts:T", title=None, axis=alt.Axis(format="%H:%M", labelAngle=0))
    base = alt.Chart(long)
    area = base.mark_area(opacity=0.06, interpolate="monotone", clip=True).encode(
        x=x,
        y=alt.Y("v:Q", title="probability", scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%")),
        color=color,
    )
    line = base.mark_line(strokeWidth=2, interpolate="monotone", clip=True).encode(
        x=x, y="v:Q", color=color,
        tooltip=[alt.Tooltip("ts:T", title="time", format="%b %d %H:%M:%S"),
                 alt.Tooltip("series:N", title="regime"),
                 alt.Tooltip("v:Q", title="probability", format=".0%")],
    )
    fifty = alt.Chart(pd.DataFrame({"y": [0.5]})).mark_rule(
        color=INK3, strokeDash=[1, 4], opacity=0.5).encode(y="y:Q")
    return apply_chart_theme(fifty + area + line, height=height)


def rsi_state_chip(df: pd.DataFrame) -> str | None:
    """Header value chip for RSI: a colored dot by zone + the current reading."""
    v = last_num(df, "rsi")
    if v is None:
        return None
    if v >= 70:
        dot, state = RED, "overbought"
    elif v <= 30:
        dot, state = GREEN, "oversold"
    else:
        dot, state = NEUTRAL, "neutral"
    return stat_chip_row((dot, "RSI", f"{v:.0f}", state))


def rsi_chart(df: pd.DataFrame, height: int = 260):
    """RSI line with shaded overbought/oversold zones and labeled 30/70 bands.
    The current reading lives in the header chip (mirrors the regime panel), so
    the plot stays a clean neutral line — the zones carry the good/bad meaning."""
    data = df.reset_index().rename(columns={df.index.name or "index": "ts"})
    x = alt.X("ts:T", title=None, axis=alt.Axis(format="%H:%M", labelAngle=0))
    y = alt.Y("rsi:Q", title="RSI", scale=alt.Scale(domain=[0, 100]),
              axis=alt.Axis(values=[0, 30, 50, 70, 100]))
    zones = pd.DataFrame({"y0": [70, 0], "y1": [100, 30], "c": [RED, GREEN]})
    zone = alt.Chart(zones).mark_rect(opacity=0.07).encode(
        y=alt.Y("y0:Q", scale=alt.Scale(domain=[0, 100])), y2="y1:Q",
        color=alt.Color("c:N", scale=None, legend=None))

    def _rule(v, c):
        return alt.Chart(pd.DataFrame({"y": [v]})).mark_rule(
            color=c, strokeDash=[3, 3], opacity=0.55).encode(y="y:Q")

    def _zone_lab(v, c, txt):
        return alt.Chart(pd.DataFrame({"y": [v], "t": [txt]})).mark_text(
            align="left", baseline="middle", dx=4, fontSize=9, fontWeight=600,
            color=c, opacity=0.85).encode(x=alt.value(4), y="y:Q", text="t:N")

    mid = alt.Chart(pd.DataFrame({"y": [50]})).mark_rule(
        color=INK3, strokeDash=[1, 4], opacity=0.35).encode(y="y:Q")
    line = alt.Chart(data).mark_line(color=INK, strokeWidth=1.8, interpolate="monotone", clip=True).encode(
        x=x, y=y,
        tooltip=[alt.Tooltip("ts:T", title="time", format="%b %d %H:%M:%S"),
                 alt.Tooltip("rsi:Q", title="RSI", format=".1f")])
    chart = (zone + mid + _rule(70, RED) + _rule(30, GREEN)
             + _zone_lab(85, RED, "overbought") + _zone_lab(15, GREEN, "oversold")
             + line)
    return apply_chart_theme(chart, height=height)


def chart_header(title: str, explain: str):
    st.markdown(
        f"<div class='chart-title'>"
        f"<div>{html.escape(title)}</div>"
        f"<div class='chart-help'>{html.escape(explain)}</div>"
        f"</div>",
        unsafe_allow_html=True)


def clamp_float(v, lo: float, hi: float, default: float = 0.0) -> float:
    try:
        x = float(v)
    except Exception:
        x = default
    return max(lo, min(hi, x))


def p5_num(ctx: dict, key: str, default: float = 0.0) -> float:
    return clamp_float(ctx.get(key, default), -10.0, 10.0, default)


def p5_prob(ctx: dict, key: str, default: float = 0.0) -> float:
    return clamp_float(ctx.get(key, default), 0.0, 1.0, default)


def p5_signal(ctx: dict) -> dict:
    bias = clamp_float(ctx.get("combined_bias", 0), -1.0, 1.0)
    conf = p5_prob(ctx, "combined_confidence", 0.0)
    volrisk = max(
        p5_prob(ctx, "p_macro_event_vol", 0.0),
        p5_prob(ctx, "p_news_shock", 0.0),
        p5_prob(ctx, "p_crowding_reversal", 0.0),
    )
    long_prob = (
        0.35 * p5_prob(ctx, "p_macro_risk_on", 0.50)
        + 0.40 * p5_prob(ctx, "p_crypto_tailwind", 0.50)
        + 0.25 * p5_prob(ctx, "p_news_tailwind", 0.50)
    )
    short_prob = (
        0.35 * p5_prob(ctx, "p_macro_risk_off", 0.50)
        + 0.40 * p5_prob(ctx, "p_crypto_headwind", 0.50)
        + 0.25 * p5_prob(ctx, "p_news_headwind", 0.50)
    )
    hold_prob = max(volrisk, 1.0 - min(1.0, abs(long_prob - short_prob) * 2.0))

    if bool(ctx.get("risk_event_block")) or volrisk >= 0.85:
        action, cls = "HOLD / RISK BLOCK", "grey"
    elif conf < 0.35 or abs(bias) < 0.08:
        action, cls = "HOLD / NEUTRAL", "grey"
    elif bias > 0:
        action, cls = "LONG TAILWIND", "green"
    else:
        action, cls = "SHORT TAILWIND", "red"

    raw_long_mod = bias * conf * 0.08
    raw_short_mod = -bias * conf * 0.08
    long_mod = max(-0.10, min(0.04, raw_long_mod))
    short_mod = max(-0.10, min(0.04, raw_short_mod))
    size_mult = 0.50 if volrisk >= 0.85 else 0.75 if volrisk >= 0.70 else 1.00
    return {
        "action": action,
        "cls": cls,
        "bias": bias,
        "conf": conf,
        "volrisk": volrisk,
        "long_prob": long_prob,
        "short_prob": short_prob,
        "hold_prob": hold_prob,
        "long_mod": long_mod,
        "short_mod": short_mod,
        "size_mult": size_mult,
    }


def render_ctx_card(title: str, value: str, sub: str, cls: str):
    st.markdown(
        f"<div class='ctx-card {cls}'>"
        f"<div class='ctx-label'>{html.escape(title)}</div>"
        f"<div class='ctx-value'>{value}</div>"
        f"<div class='ctx-sub'>{sub}</div>"
        f"</div>",
        unsafe_allow_html=True,
    )


def _bias_state_colour(bias: float, conf: float) -> str:
    """Colour class for bias marker: green long, red short, neutral otherwise."""
    if conf < 0.35 or abs(bias) < 0.04:
        return "neutral"
    return "green" if bias > 0 else "red"


def _tqm_state_meta(state: str) -> tuple[str, str]:
    """Return (css_class, one-line summary) for a TQM state token."""
    table = {
        "ACTIONABLE": ("actionable", "Aligned trades beat opposed by ≥10bps across 50+ trades — macro direction is a trade-quality modifier."),
        "PROTECTIVE_ONLY": ("protective", "Aligned beats opposed by ≥5bps but gate not crossed — usable as protective prior, not a booster."),
        "CONTRARIAN_SIGNAL": ("contrarian", "Aligned trades UNDERperform opposed trades. Macro direction currently inverted; treat as a contrarian hint."),
        "AMBIGUOUS": ("ambiguous", "Aligned/opposed spread between −5 and +5bps. Macro direction is not yet discriminating trade outcomes."),
        "INSUFFICIENT_DATA": ("insufficient", "Fewer than 15 joined closed trades — not enough evidence to classify."),
    }
    return table.get(state, ("ambiguous", "Unknown TQM state."))


# [2026-05-17 WORDING] Plain-English aliases for the regime tokens and
# psychology labels. Engine/sidecar persistence stays on the raw tokens
# (RISK_ON / RISK_OFF / RISK_NEUTRAL and PANIC / CHASE / TRAP /
# EXHAUSTION / EXPANSION / SQUEEZE / ACCEPTANCE / REJECTION) — these
# helpers only translate for display.
_REGIME_FRIENDLY = {
    "RISK_ON":        "Bullish",
    "RISK_NEUTRAL":   "Neutral",
    "RISK_OFF":       "Bearish",
    "MACRO_RISK_ON":  "Bullish",
    "MACRO_NEUTRAL":  "Neutral",
    "MACRO_RISK_OFF": "Bearish",
}


def regime_friendly(state: str | None) -> str:
    """Map an engine regime token to a plain-English label for the dashboard."""
    if not state:
        return "—"
    return _REGIME_FRIENDLY.get(str(state).upper(), str(state).replace("_", " ").title())


# PSYCH 8-label → short plain-English (warning labels are operator priority).
_PSYCH_FRIENDLY = {
    "EXPANSION":  "Trending",
    "ACCEPTANCE": "Calm",
    "SQUEEZE":    "Compressed",
    "REJECTION":  "Rejected",
    "PANIC":      "Panic move",
    "CHASE":      "Overextended",
    "TRAP":       "Trap",
    "EXHAUSTION": "Trend tired",
}


def psych_label_friendly(label: str | None) -> str:
    if not label:
        return "—"
    return _PSYCH_FRIENDLY.get(str(label).upper(), str(label).title())


# [PM-S10 2026-05-14] MacroPulse + TQM v3 verdict helpers --------------------
def _macro_pulse_state_meta(state: str) -> tuple[str, str]:
    """Return (css_class, one-line label) for a MacroPulse regime."""
    table = {
        "MACRO_RISK_ON":  ("green", "Bullish — feeds confirm a directional tailwind"),
        "MACRO_NEUTRAL":  ("grey",  "Neutral — feeds too noisy / degraded / too weak to call a direction"),
        "MACRO_RISK_OFF": ("red",   "Bearish — feeds confirm capitulation / defensive context"),
    }
    return table.get(state, ("grey", "Unknown macro state"))


def _macro_pulse_why_label(why: str) -> str:
    table = {
        "feeds_degraded":     "feeds degraded (not enough healthy sources)",
        "low_n_eff":          "low effective sample size",
        "low_confidence":     "scorer confidence below floor",
        "low_bias":           "combined bias below threshold",
        "vol_risk_override":  "vol-risk override (event/shock probability ≥ floor)",
        "blackout_window":    "calendar blackout window active",
        "confirmed_risk_off": "consensus bearish across multiple feeds",
        "confirmed_risk_on":  "consensus bullish across multiple feeds",
        "disabled":           "MacroPulse disabled by knob",
    }
    return table.get(why, why)


def _tqm_v3_verdict_meta(verdict: str) -> tuple[str, str]:
    """Return (css_class, one-line plain-English explanation) for TQM v3 verdict."""
    table = {
        "OBSERVING":      ("grey",   "Not enough data — observing trades by regime."),
        "NO_EDGE_FOUND":  ("grey",   "Trades close roughly the same in every regime. No regime-based edge yet."),
        "AVOID_RISK_OFF": ("red",    "Trades during bearish regimes cluster losses. Avoid entries when macro is bearish."),
        "AVOID_RISK_ON":  ("red",    "Trades during bullish regimes cluster losses. Avoid entries when macro is bullish (contrarian pattern)."),
    }
    return table.get(verdict, ("grey", "Unknown verdict."))


def _tqm_v3_verdict_friendly(verdict: str | None) -> str:
    """Short headline form of a TQM v3 verdict, plain English."""
    if not verdict:
        return "—"
    table = {
        "OBSERVING":      "Observing",
        "NO_EDGE_FOUND":  "No edge",
        "AVOID_RISK_OFF": "Avoid bearish regime",
        "AVOID_RISK_ON":  "Avoid bullish regime",
    }
    return table.get(verdict, verdict.replace("_", " ").title())


# [2026-05-17 WORDING] Plain-English MiroFish signal + tier translators.
def signal_friendly(signal: str | None) -> str:
    """Translate raw MiroFish signal tokens to plain English."""
    if not signal:
        return "—"
    table = {
        "HOLD":          "No direction",
        "LONG_CONTEXT":  "Long-supportive",
        "SHORT_CONTEXT": "Short-supportive",
        "VOL_RISK":      "Volatility risk",
        "STALE_NEUTRAL": "Stale data",
    }
    return table.get(str(signal).upper(), signal)


def tier_friendly(tier: str | None) -> str:
    """Translate MiroFish layer tier (advisory/contributing) to plain English."""
    if not tier:
        return "—"
    table = {
        "contributing": "active",
        "advisory":     "watching",
    }
    return table.get(str(tier).lower(), tier)


@st.cache_data(ttl=30, show_spinner=False)
def load_p5_macro_pulse(vdir_str: str) -> dict:
    """[PM-S10 2026-05-14] Read the MacroPulse 3-state regime JSON.

    Falls back to the stable pointer when the per-version cache is absent.
    """
    vdir = Path(vdir_str)
    candidates = [
        P5_ARCHIVE / vdir.name / "macro_pulse.json",
        ROOT / "P5" / "macro_pulse_latest.json",
    ]
    for p in candidates:
        try:
            if p.exists():
                return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
    return {}


def _render_macro_pulse_hero(pulse: dict, tqm_v3_verdict: dict | None = None) -> None:
    """[PM-S10] Single hero pill replacing the cluttered direction-read cards.

    Surfaces:
      - MacroPulse state (RISK_ON / NEUTRAL / RISK_OFF) with direction arrow
      - intensity bar (bounded [0, 1])
      - one-line "why" explanation
      - TQM v3 verdict (AVOID_RISK_ON / OBSERVING / etc.) inline
    """
    if not pulse:
        st.info(
            "Macro Pulse cache not found. Run "
            "`python3 -m sidecar.macro_news.run_context --feeds free --version-dir latest` to populate."
        )
        return
    state = str(pulse.get("state") or "MACRO_NEUTRAL")
    direction = int(pulse.get("direction") or 0)
    intensity = float(pulse.get("intensity") or 0.0)
    why = str(pulse.get("why") or "")
    n_healthy = int(pulse.get("n_active_healthy_feeds") or 0)
    cov_state = str(pulse.get("source_coverage_state") or "UNKNOWN")
    bias = float(pulse.get("combined_bias") or 0.0)
    conf = float(pulse.get("combined_confidence") or 0.0)
    n_eff = float(pulse.get("n_eff") or 0.0)
    vol_risk = float(pulse.get("vol_risk") or 0.0)

    arrow = "▲" if direction > 0 else "▼" if direction < 0 else "•"
    state_cls, state_label = _macro_pulse_state_meta(state)
    why_label = _macro_pulse_why_label(why)
    intensity_pct = max(0.0, min(intensity, 1.0)) * 100
    bar_html = (
        f"<div style='background:#222;border-radius:4px;overflow:hidden;width:100%;height:8px;'>"
        f"<div style='width:{intensity_pct:.1f}%;height:8px;background:#4cc;'></div></div>"
    )

    # [2026-05-17 WORDING] Plain-English state label.
    state_display = regime_friendly(state)

    v3_row = ""
    if tqm_v3_verdict:
        verdict = str(tqm_v3_verdict.get("verdict") or "OBSERVING")
        v3_n = int(tqm_v3_verdict.get("verdict_n") or 0)
        v3_spread = tqm_v3_verdict.get("verdict_spread_median_bps")
        v3_cls, v3_label = _tqm_v3_verdict_meta(verdict)
        v3_spread_s = (
            f"{float(v3_spread):+.1f} bps median"
            if isinstance(v3_spread, (int, float)) else "—"
        )
        v3_row = (
            f"<div class='sub' style='margin-top:6px;'>"
            f"<b>Historical verdict (n={v3_n})</b>: "
            f"{html.escape(_tqm_v3_verdict_friendly(verdict))} · "
            f"{html.escape(v3_label)} · "
            f"Bearish − Bullish spread {v3_spread_s}"
            f"</div>"
        )

    st.markdown(
        f"""
        <div class='tqm-panel {state_cls}'>
          <div class='lbl'>Macro Pulse · live regime</div>
          <div class='val'>{arrow} {html.escape(state_display)}</div>
          <div class='sub'>{html.escape(state_label)} · <b>{html.escape(why_label)}</b></div>
          {bar_html}
          <div class='sub' style='margin-top:6px;'>
            intensity {intensity:.2f} · {n_healthy} healthy feed{'s' if n_healthy != 1 else ''} · coverage {html.escape(cov_state)} ·
            bias {bias:+.4f} · conf {conf:.2f} · n_eff {n_eff:.1f} · vol_risk {vol_risk:.2f}
          </div>
          {v3_row}
        </div>
        """,
        unsafe_allow_html=True,
    )


# [PM-S12 Option C 2026-05-17] 3-bucket realised PnL surface ----------------
@st.cache_data(ttl=120, show_spinner=False)
def load_macro_verdict_matrix() -> dict:
    """Read the latest PM-S12 Option C macro × verdict matrix JSON written
    by sidecar/trade_quality/macro_verdict_matrix.py. Returns {} when the
    sidecar has not produced output yet."""
    cross = ROOT / "PRL" / "REPORTS" / "cross_version"
    try:
        files = sorted(cross.glob("macro_verdict_matrix_*_ALL.json"))
        if not files:
            return {}
        return json.loads(files[-1].read_text(encoding="utf-8"))
    except Exception:
        return {}


def _render_macro_verdict_matrix_panel(matrix: dict, v3_verdict_dict: dict | None) -> None:
    """[PM-S12 Option C] Render the 3-bucket realised PnL card. Compares
    `dominant_avoid` against the live TQM v3 verdict so the operator can
    see when PM-S11c's binary RISK_ON/RISK_OFF design is aligned (or not)
    with what closed trades actually did."""
    if not matrix:
        st.caption(
            "PM-S12 Option C matrix not yet on disk. Run "
            "`python3 -m sidecar.trade_quality.macro_verdict_matrix` to populate."
        )
        return
    if matrix.get("skipped_reason"):
        st.caption(f"Macro × verdict matrix skipped: {matrix['skipped_reason']}")
        return
    buckets = matrix.get("buckets") or {}
    dom = matrix.get("dominant_avoid")
    dom_n = int(matrix.get("dominant_n") or 0)
    dom_med = float(matrix.get("dominant_median_bps") or 0.0)
    n_total = int(matrix.get("n_total") or 0)
    n_elig = int(matrix.get("n_eligible") or 0)
    n_pre = int(matrix.get("n_pre_macro_pulse") or 0)
    v4_consistent = bool(matrix.get("verdict_v4_consistent"))

    if dom:
        # [2026-05-17 WORDING] Plain-English bucket label.
        dom_label = regime_friendly(dom)
        # Match live TQM v3 verdict colour scheme: red when avoidance fires.
        dom_cls = "red"
        headline = f"Avoid: {dom_label} regime"
        sub = (
            f"n={dom_n} closed trades · median {dom_med:+.2f} bps · "
            f"vs live TQM v3 verdict: "
            f"<b>{'matches' if v4_consistent else 'differs'}</b>"
        )
    else:
        dom_cls = "grey"
        headline = "No bucket to avoid"
        sub = "No bucket meets n≥5 + |median|≥5bps. Need more non-neutral macro trades."

    st.markdown(
        f"<div class='tqm-panel {dom_cls}'>"
        f"<div class='lbl'>Macro × verdict matrix (PM-S12 Option C)</div>"
        f"<div class='val'>{html.escape(headline)}</div>"
        f"<div class='sub'>{sub}</div>"
        f"</div>",
        unsafe_allow_html=True,
    )
    rows = []
    for key in ("MACRO_RISK_ON", "MACRO_NEUTRAL", "MACRO_RISK_OFF"):
        b = buckets.get(key) or {}
        n = int(b.get("n") or 0)
        rows.append({
            # [2026-05-17 WORDING] Bullish / Neutral / Bearish in the table.
            "macro_state": regime_friendly(key),
            "n": n,
            "mean_bps": float(b.get("mean_bps") or 0.0) if n > 0 else None,
            "median_bps": float(b.get("median_bps") or 0.0) if n > 0 else None,
            "win_pct": float(b.get("win_pct") or 0.0) if n > 0 else None,
        })
    df = pd.DataFrame(rows)
    st.dataframe(
        df,
        width="stretch",
        hide_index=True,
        column_config={
            "macro_state": st.column_config.TextColumn("macro state"),
            "n": st.column_config.NumberColumn(format="%d"),
            "mean_bps": st.column_config.NumberColumn("mean bps", format="%+.2f"),
            "median_bps": st.column_config.NumberColumn("median bps", format="%+.2f"),
            "win_pct": st.column_config.NumberColumn("win %", format="%.1f"),
        },
    )
    st.caption(
        f"Joined: {n_elig}/{n_total} closed trades had MacroPulse coverage "
        f"({n_pre} pre-MacroPulse versions excluded). PM-S11c penalty fires "
        f"only on bullish/bearish regimes — when the avoid bucket is Neutral "
        f"or the row says \"differs\", PM-S11c can't help that bucket."
    )


# [PM1.0 Promotion Tracker dashboard panel 2026-05-17] ---------------------
@st.cache_data(ttl=120, show_spinner=False)
def load_pm_promotion_tracker_digest() -> dict:
    """Call the cheap PM-tracker digest helpers (no cell-shift refresh side
    effects). Returns a dict with `pm_s7`, `pm_s8`, `pm_s11c`, `cell_shifts`
    keys. Failure-isolated."""
    out: dict = {}
    try:
        from sidecar.trade_quality.pm_promotion_tracker import (
            pm_s7_promotion_status,
            pm_s8_label_growth,
            pm_s11c_outcome_study_summary,
        )
        try:
            out["pm_s7"] = pm_s7_promotion_status()
        except Exception as ex:
            out["pm_s7"] = {"skipped_reason": f"err:{type(ex).__name__}"}
        try:
            out["pm_s8"] = pm_s8_label_growth()
        except Exception as ex:
            out["pm_s8"] = {"skipped_reason": f"err:{type(ex).__name__}"}
        try:
            out["pm_s11c"] = pm_s11c_outcome_study_summary()
        except Exception as ex:
            out["pm_s11c"] = {"skipped_reason": f"err:{type(ex).__name__}"}
    except Exception as ex:
        out["import_err"] = f"{type(ex).__name__}:{ex}"
    # PM-S5e cell_shifts — read JSON only, never trigger retrain from dashboard.
    try:
        cs_path = ROOT / "sidecar" / "mirofish" / "calibration" / "cell_shifts.json"
        if cs_path.exists():
            out["cell_shifts"] = json.loads(cs_path.read_text(encoding="utf-8"))
        else:
            out["cell_shifts"] = {}
    except Exception:
        out["cell_shifts"] = {}
    return out


def _brain_review_last_run() -> tuple[str, str]:
    """[2026-05-18 AUDIT FIX] Return (age_str, log_path) describing when
    the brain_review_ml support agent last completed a run. Returns ('—', '')
    when the log can't be parsed.
    """
    log = RUN_LOGS / "support_agent_brain_review_ml.log"
    if not log.exists():
        return "—", ""
    try:
        # The agent log uses lines like:
        #   === 2026-05-18T16:27:26.213948+00:00 DONE brain_review_ml rc=0 timeout=0 ===
        # Scan backwards to find the latest DONE.
        last_done_ts = None
        with log.open(errors="replace") as f:
            for line in f:
                if "DONE" in line and "brain_review_ml" in line:
                    m = re.search(r"=== (\S+) DONE", line)
                    if m:
                        ts = pd.to_datetime(m.group(1), utc=True, errors="coerce")
                        if pd.notna(ts):
                            last_done_ts = ts
        if last_done_ts is None:
            return "—", str(log)
        age_s = (pd.Timestamp.now(tz="UTC") - last_done_ts).total_seconds()
        return _fmt_age(age_s), str(log)
    except Exception:
        return "—", str(log)


def _render_pm_promotion_tracker_panel() -> None:
    """[PM1.0 Promotion Tracker 2026-05-17] Surface the same four sub-sections
    the brain-review rollup carries (PM-S5e / PM-S7 / PM-S8 / PM-S11c) so
    the operator does not have to grep the rollup file."""
    digest = load_pm_promotion_tracker_digest()
    if digest.get("import_err"):
        st.caption(f"PM promotion tracker unavailable: {digest['import_err']}")
        return
    # [2026-05-18 AUDIT FIX] Surface when brain_review_ml last produced
    # fresh evidence — answers "is this panel current?"
    last_age, _ = _brain_review_last_run()
    with st.expander(f"PM1.0 Promotion Tracker — last brain-review {last_age} ago", expanded=False):
        # PM-S11c
        s11c = digest.get("pm_s11c") or {}
        if s11c.get("skipped_reason"):
            st.markdown(f"**PM-S11c outcome study** — skipped: {s11c['skipped_reason']}")
        else:
            verdict = s11c.get("verdict", "UNKNOWN")
            v_cls = {
                "PM_S11C_VALIDATED": "actionable",
                "PM_S11C_INVERTED": "red",
                "PM_S11C_AMBIGUOUS": "ambiguous",
                "INSUFFICIENT_DATA": "insufficient",
                "GATE_TOO_LOOSE": "ambiguous",
            }.get(verdict, "ambiguous")
            st.markdown(
                f"<div class='tqm-panel {v_cls}'>"
                f"<div class='lbl'>PM-S11c outcome study (PM-S12 Option A)</div>"
                f"<div class='val'>{html.escape(verdict.replace('_', ' '))}</div>"
                f"<div class='sub'>"
                f"eligible {s11c.get('n_eligible', 0)}/{s11c.get('n_trades', 0)} · "
                f"would-fire n={s11c.get('fire_n', 0)} median {float(s11c.get('fire_median_bps') or 0):+.2f}bps · "
                f"would-NOT-fire n={s11c.get('no_fire_n', 0)} median {float(s11c.get('no_fire_median_bps') or 0):+.2f}bps"
                f"</div></div>",
                unsafe_allow_html=True,
            )
            if verdict == "PM_S11C_VALIDATED":
                st.success(
                    "**Operator action:** flip `tqm_verdict_orch_penalty_enable=True` "
                    "in config.py after a live-shadow watch confirms no regression."
                )

        # PM-S7
        st.markdown("---")
        s7 = digest.get("pm_s7") or {}
        if s7.get("skipped_reason"):
            st.markdown(f"**PM-S7 cell-penalty** — skipped: {s7['skipped_reason']}")
        else:
            cands = s7.get("candidates") or []
            watch = s7.get("watch_list") or []
            st.markdown(
                f"**PM-S7 cell-penalty promotion** — "
                f"source rows={int(s7.get('rows') or 0)} · "
                f"candidates clearing n≥40 + sign-consistent gate: **{len(cands)}** · "
                f"watch (n≥20): **{len(watch)}**"
            )
            if cands:
                st.success(
                    "**PM_S7_PROMOTION_READY** — operator moves tuple from "
                    "`cell_penalty_watch_cells` → `cell_penalty_cells` and flips "
                    "`cell_penalty_enable=True`."
                )
                df_c = pd.DataFrame(cands)
                st.dataframe(df_c, width="stretch", hide_index=True)
            if watch:
                df_w = pd.DataFrame(watch)
                st.caption("Watch list (accumulating, not yet promotion-ready):")
                st.dataframe(df_w, width="stretch", hide_index=True)

        # PM-S8
        st.markdown("---")
        s8 = digest.get("pm_s8") or {}
        if s8.get("skipped_reason"):
            st.markdown(f"**PM-S8 ML label growth** — skipped: {s8['skipped_reason']}")
        else:
            cur = int(s8.get("current_labels") or 0)
            tgt = int(s8.get("target") or 500)
            pct = float(s8.get("progress_pct") or 0.0)
            rate = float(s8.get("label_rate_per_day") or 0.0)
            eta = s8.get("eta_days")
            # [2026-05-18 BUGFIX] was reading `reject_model` (which holds label
            # counts) instead of `live_model` (which holds the ML JSON metrics).
            # That made brier_skill always read as 0 and age never populate.
            live = s8.get("live_model") or {}
            eta_s = f"{int(eta)} days" if isinstance(eta, (int, float)) and eta else "—"
            st.markdown(
                f"**PM-S8 closed-trade ML label growth** — "
                f"**{cur}/{tgt}** ({pct:.1f}%) · rate {rate:.2f}/day · "
                f"ETA **{eta_s}** to n≥500 gate"
            )
            st.progress(min(pct / 100.0, 1.0))
            if live:
                # [2026-05-18 AUDIT FIX] Field is `age_hours` (not `age_h`).
                # Age alarm pill: 🟢 green <144h · 🟡 amber 144-168h · 🔴 red
                # >168h. The 168h wall is CFG.brain_ml_model_max_age_hours;
                # past that the engine auto-disables the reject ML advisory.
                age_h = float(live.get("age_hours") or 0.0)
                if age_h >= 168.0:
                    age_pill = "🔴 MODEL STALE"
                elif age_h >= 144.0:
                    age_pill = "🟡 model aging"
                else:
                    age_pill = "🟢 model fresh"
                brier = live.get("brier_skill")
                brier_s = f"{float(brier):+.4f}" if isinstance(brier, (int, float)) else "—"
                roc = live.get("roc_auc")
                roc_s = f"{float(roc):.4f}" if isinstance(roc, (int, float)) else "—"
                st.caption(
                    f"Live reject model: schema={live.get('schema', '-')} · "
                    f"live_eligible={live.get('live_eligible', '-')} · "
                    f"brier_skill={brier_s} · roc_auc={roc_s} · "
                    f"age={age_h:.1f}h / wall=168h · {age_pill}"
                )
                if age_h >= 144.0 and age_h < 168.0:
                    st.warning(
                        f"ML model is {age_h:.1f}h old (within {168.0 - age_h:.1f}h "
                        f"of the 168h staleness wall). Operator: run "
                        f"`python3 -m sidecar.trade_quality.run_brain_review "
                        f"--ml-write-model-artifact` to promote a fresh model."
                    )
                elif age_h >= 168.0:
                    st.error(
                        f"ML model STALE: {age_h:.1f}h ≥ 168h wall — engine "
                        f"has auto-disabled the reject ML advisory. Promote a "
                        f"fresh model with `run_brain_review --ml-write-model-artifact`."
                    )

        # PM-S5e cell_shifts (cells is dict keyed by "REGIME:HORIZON")
        st.markdown("---")
        cs = digest.get("cell_shifts") or {}
        if not cs:
            st.markdown("**PM-S5e MiroFish cell_shifts** — no calibration JSON on disk yet.")
        else:
            cells_dict = cs.get("cells") or {}
            cell_rows = []
            for cell_key, cell in cells_dict.items():
                if not isinstance(cell, dict):
                    continue
                row = dict(cell)
                row["cell"] = cell_key
                cell_rows.append(row)
            elig = [c for c in cell_rows if c.get("eligible")]
            cap = float(cs.get("max_shift_magnitude") or 0.10)
            near = [
                c for c in cell_rows
                if not c.get("eligible")
                and float(c.get("test_brier_skill_vs_base") or 0) >= float(cs.get("min_test_brier_skill") or 0.05)
                and abs(float(c.get("max_abs_shift") or 0)) > cap
            ]
            st.markdown(
                f"**PM-S5e MiroFish cell_shifts** — eligible: **{len(elig)}/{len(cell_rows)}** · "
                f"near-gate (passes skill floor, fails |raw shift| cap {cap:.2f}): **{len(near)}** · "
                f"generated_utc={cs.get('generated_utc', '-')}"
            )
            if elig:
                st.caption("Eligible cells (live v3.5 active when `mirofish_math_version=\"v3.5\"`):")
                df_e = pd.DataFrame(elig)
                show_cols = [c for c in ("cell", "n_train", "test_brier_skill_vs_base", "max_abs_shift") if c in df_e.columns]
                st.dataframe(df_e[show_cols], width="stretch", hide_index=True)
            elif near:
                st.caption("Near-gate cells (would be eligible if raw-shift cap relaxed):")
                df_n = pd.DataFrame(near)
                show_cols = [c for c in ("cell", "n_train", "test_brier_skill_vs_base", "max_abs_shift") if c in df_n.columns]
                st.dataframe(df_n[show_cols], width="stretch", hide_index=True)


# [Recent PM events feed 2026-05-17] -----------------------------------------
_PM_EVENT_TOKENS: tuple = (
    "ORCH_TQM_VERDICT_PENALTY",
    "ORCH_PM_UNCERTAINTY_ASSIST",
    "ORCH_CELL_PENALTY_FIRED",
    "ORCH_CELL_PENALTY_WATCH",
    "THESIS_DEAD_SUPPRESSED",
    "MIROFISH_VOL_SHOCK_ALLOW",
    "ORCH_ML_MODEL_LOADED",
    "ORCH_ML_MODEL_STALE",
)


def _render_recent_pm_events_panel(cur_df) -> None:
    """[2026-05-17] Tail of PM-tier events from the current session PRL CSV.
    Lets the operator see what the PM stack actually did this session
    without grepping the CSV by hand."""
    if cur_df is None or len(cur_df) == 0:
        return
    df = cur_df
    code_col = None
    for c in ("code", "event", "kind", "type"):
        if c in df.columns:
            code_col = c
            break
    if code_col is None:
        st.caption("Recent-PM-events panel: log-row schema lacks a code column.")
        return
    mask = df[code_col].isin(_PM_EVENT_TOKENS)
    hits = df[mask].copy()
    if len(hits) == 0:
        st.caption("No PM-tier events fired this session yet.")
        return
    # Take last 20 in original order.
    hits = hits.tail(20)
    cols_wanted = [c for c in ("ts", "ts_iso", "iso", "code", "event", "detail") if c in hits.columns]
    if not cols_wanted:
        cols_wanted = list(hits.columns)[:5]
    st.dataframe(
        hits[cols_wanted].iloc[::-1],  # newest first
        width="stretch",
        hide_index=True,
    )
    st.caption(
        f"Last {len(hits)} of {int(mask.sum())} PM-tier events this session. "
        f"Watch tokens: " + ", ".join(_PM_EVENT_TOKENS)
    )


def _render_bias_hero(bias: float, conf: float, volrisk: float, action: str, action_cls: str):
    """Top strip: combined bias diverging bar + confidence + vol-risk ring."""
    pct = max(0.0, min(1.0, (bias + 1.0) / 2.0)) * 100
    marker_cls = _bias_state_colour(bias, conf)
    bias_txt = f"{bias:+.3f}"
    conf_txt = f"{conf*100:.0f}%"
    vol_txt = f"{volrisk*100:.0f}%"
    vol_cls = "contrarian" if volrisk >= 0.85 else ("ambiguous" if volrisk >= 0.70 else "")
    st.markdown(
        f"""
        <div class='tqm-hero'>
          <div class='tqm-panel'>
            <div class='lbl'>Combined bias</div>
            <div class='val'>{bias_txt}</div>
            <div class='bias-bar'>
              <div class='mid'></div>
              <div class='marker {marker_cls}' style='left:{pct:.1f}%'></div>
            </div>
            <div class='bias-scale'><span>−1.0 short</span><span>0</span><span>+1.0 long</span></div>
            <div class='sub'>{html.escape(action)} · conf {conf_txt}</div>
          </div>
          <div class='tqm-panel'>
            <div class='lbl'>Confidence</div>
            <div class='val'>{conf_txt}</div>
            {bar(conf, GREEN if conf >= 0.5 else NEUTRAL)}
            <div class='sub'>Kish-shrunk. Below 35% → dashboard shows "no direction" regardless of bias.</div>
          </div>
          <div class='tqm-panel {vol_cls}'>
            <div class='lbl'>Vol / shock risk</div>
            <div class='val'>{vol_txt}</div>
            {bar(volrisk, RED if volrisk >= 0.70 else NEUTRAL)}
            <div class='sub'>Blackout + news-shock + crowding-reversal, capped. ≥85% would block new entries if wired.</div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _component_bias_chart(ctx: dict, height: int = 180):
    """Horizontal diverging bar chart: Macro / Crypto / News bias.

    Labels are anchored to the zero axis so nothing bleeds out of the frame
    regardless of bias sign.
    """
    rows = [
        {"cat": "Daily news", "bias": p5_num(ctx, "news_bias"),
         "tail": p5_prob(ctx, "p_news_tailwind", 0.5), "head": p5_prob(ctx, "p_news_headwind", 0.5),
         "risk": p5_prob(ctx, "p_news_shock", 0.0)},
        {"cat": "Crypto / ETH", "bias": p5_num(ctx, "crypto_bias"),
         "tail": p5_prob(ctx, "p_crypto_tailwind", 0.5), "head": p5_prob(ctx, "p_crypto_headwind", 0.5),
         "risk": p5_prob(ctx, "p_crowding_reversal", 0.0)},
        {"cat": "Macro", "bias": p5_num(ctx, "macro_bias"),
         "tail": p5_prob(ctx, "p_macro_risk_on", 0.5), "head": p5_prob(ctx, "p_macro_risk_off", 0.5),
         "risk": p5_prob(ctx, "p_macro_event_vol", 0.0)},
    ]
    df = pd.DataFrame(rows)
    extremes = [abs(r["bias"]) for r in rows] + [0.1]
    lim = max(0.20, max(extremes) * 1.6)
    sort_order = ["Daily news", "Crypto / ETH", "Macro"]
    bars = (
        alt.Chart(df)
        .mark_bar(height=18, cornerRadiusEnd=3)
        .encode(
            y=alt.Y("cat:N", sort=sort_order,
                    axis=alt.Axis(title=None, labelFontSize=11, labelColor=INK2,
                                  domain=False, ticks=False, labelPadding=8)),
            x=alt.X("bias:Q", scale=alt.Scale(domain=[-lim, lim]),
                    axis=alt.Axis(title=None, format="+.2f", titleColor=INK2,
                                  grid=False, domain=False, tickCount=5)),
            color=alt.condition("datum.bias >= 0", alt.value(GREEN), alt.value(RED)),
            tooltip=[
                alt.Tooltip("cat:N", title="bucket"),
                alt.Tooltip("bias:Q", title="bias", format="+.3f"),
                alt.Tooltip("tail:Q", title="tailwind", format=".2f"),
                alt.Tooltip("head:Q", title="headwind", format=".2f"),
                alt.Tooltip("risk:Q", title="risk", format=".2f"),
            ],
        )
    )
    zero = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color=INK3, strokeDash=[2, 3], opacity=0.5).encode(x="x:Q")
    labels_pos = (
        alt.Chart(df)
        .transform_filter("datum.bias >= 0")
        .mark_text(fontSize=11, fontWeight=500, color=INK2, align="left", dx=6)
        .encode(
            y=alt.Y("cat:N", sort=sort_order),
            x=alt.X("bias:Q"),
            text=alt.Text("bias:Q", format="+.2f"),
        )
    )
    labels_neg = (
        alt.Chart(df)
        .transform_filter("datum.bias < 0")
        .mark_text(fontSize=11, fontWeight=500, color=INK2, align="right", dx=-6)
        .encode(
            y=alt.Y("cat:N", sort=sort_order),
            x=alt.X("bias:Q"),
            text=alt.Text("bias:Q", format="+.2f"),
        )
    )
    return apply_chart_theme(zero + bars + labels_pos + labels_neg, height=height)


def _tqm_bucket_chart(buckets: dict, height: int = 200):
    """Horizontal bar chart: per-bucket net_mean_bps with trade-count badges.

    Trade-count labels sit to the *inside* of the zero axis so they remain in
    the panel regardless of bar length. Magnitude labels stay close to the bar
    end with outward alignment clamped by the domain.
    """
    rows = []
    for key in ("aligned", "opposed", "p5_flat", "no_snap"):
        b = (buckets or {}).get(key, {}) or {}
        n = b.get("n", 0) or 0
        net = b.get("net_mean_bps")
        if net is None:
            continue
        rows.append({"bucket": key, "n": int(n), "net": float(net)})
    if not rows:
        return None
    df = pd.DataFrame(rows)
    lim = max(10.0, max(abs(r["net"]) for r in rows) * 1.5)
    sort_order = ["aligned", "opposed", "p5_flat", "no_snap"]
    bars = (
        alt.Chart(df)
        .mark_bar(height=22, cornerRadiusEnd=3)
        .encode(
            y=alt.Y("bucket:N", sort=sort_order,
                    axis=alt.Axis(title=None, labelFontSize=11, labelColor=INK2,
                                  domain=False, ticks=False, labelPadding=8)),
            x=alt.X("net:Q", scale=alt.Scale(domain=[-lim, lim]),
                    axis=alt.Axis(title="mean net-after-fee (bps)", format="+.0f",
                                  titleColor=INK3, titleFontSize=10,
                                  grid=False, domain=False, tickCount=5)),
            color=alt.condition("datum.net >= 0", alt.value(GREEN), alt.value(RED)),
            tooltip=[
                alt.Tooltip("bucket:N", title="bucket"),
                alt.Tooltip("n:Q", title="trades"),
                alt.Tooltip("net:Q", title="net mean (bps)", format="+.2f"),
            ],
        )
    )
    zero = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color=INK3, strokeDash=[2, 3], opacity=0.5).encode(x="x:Q")
    # Magnitude labels at bar ends — two filtered layers so label direction flips with sign.
    value_pos = (
        alt.Chart(df)
        .transform_filter("datum.net >= 0")
        .mark_text(fontSize=11, fontWeight=500, color=INK, align="left", dx=6)
        .encode(
            y=alt.Y("bucket:N", sort=sort_order),
            x=alt.X("net:Q"),
            text=alt.Text("net:Q", format="+.1f"),
        )
    )
    value_neg = (
        alt.Chart(df)
        .transform_filter("datum.net < 0")
        .mark_text(fontSize=11, fontWeight=500, color=INK, align="right", dx=-6)
        .encode(
            y=alt.Y("bucket:N", sort=sort_order),
            x=alt.X("net:Q"),
            text=alt.Text("net:Q", format="+.1f"),
        )
    )
    # Trade-count badges anchored at zero axis, opposite side of each bar.
    count_pos = (
        alt.Chart(df)
        .transform_filter("datum.net >= 0")
        .mark_text(fontSize=10, fontWeight=600, color=INK3, align="right", dx=-8)
        .encode(
            y=alt.Y("bucket:N", sort=sort_order),
            x=alt.value(0),
            text=alt.Text("n:Q", format="d"),
        )
    )
    count_neg = (
        alt.Chart(df)
        .transform_filter("datum.net < 0")
        .mark_text(fontSize=10, fontWeight=600, color=INK3, align="left", dx=8)
        .encode(
            y=alt.Y("bucket:N", sort=sort_order),
            x=alt.value(0),
            text=alt.Text("n:Q", format="d"),
        )
    )
    return apply_chart_theme(zero + bars + value_pos + value_neg + count_pos + count_neg, height=height)


def _bias_history_chart(hist: pd.DataFrame, height: int = 200):
    if hist.empty or "bias" not in hist.columns:
        return None
    df = hist.set_index("ts")[["bias"]]
    return pnl_line_chart(df, "bias", "combined bias", height=height)


def _classify_source_status(status: str) -> str:
    s = (status or "").upper()
    if s.startswith("OK"):
        return "ok"
    if s.startswith("WARN") or s.startswith("RATE") or s.startswith("STALE"):
        return "warn"
    if s.startswith("ERR") or s.startswith("MISSING"):
        return "err"
    return "none"


def _source_status_bucket(status: str) -> str:
    s = (status or "").upper()
    if s.startswith("OK"):
        return "ok"
    if s.startswith("WARN") or s.startswith("RATE") or s.startswith("STALE"):
        return "warn"
    if s.startswith("ERR") or s.startswith("MISSING"):
        return "err"
    if s.startswith("EMPTY"):
        return "empty"
    return "none"


def _parse_any_ts(value):
    if value in ("", None):
        return pd.NaT
    try:
        if isinstance(value, (int, float)):
            return pd.to_datetime(float(value), unit="s", errors="coerce", utc=True)
        s = str(value).strip()
        if not s:
            return pd.NaT
        try:
            return pd.to_datetime(float(s), unit="s", errors="coerce", utc=True)
        except Exception:
            return pd.to_datetime(s, errors="coerce", utc=True)
    except Exception:
        return pd.NaT


def _fmt_local_ts(value, default: str = "—", with_date: bool = True) -> str:
    ts = _parse_any_ts(value)
    if pd.isna(ts):
        return default
    fmt = "%b %d %H:%M" if with_date else "%H:%M:%S"
    return ts.tz_convert(TZ).strftime(fmt)


def _render_source_coverage_panel():
    """[PM-S4 2026-05-09] 24h per-feed source-coverage timeline.

    Reads P5/source_coverage_latest.json. Surfaces:
      - Top-level state pill (ALL_OK / DEGRADED / MIXED / INSUFFICIENT_DATA)
      - Per-feed table: success_rate, avg_age, last_health, stale_flag
      - 24h health-strip sparkline per feed (one cell per bucket)

    Tolerates missing JSON (renders nothing). Sidecar-only data path; never
    touches the engine.
    """
    coverage_path = ROOT / "P5" / "source_coverage_latest.json"
    if not coverage_path.exists():
        return
    try:
        cov = json.loads(coverage_path.read_text(encoding="utf-8"))
    except Exception:
        return

    state = cov.get("state", "INSUFFICIENT_DATA")
    n_snap = int(cov.get("n_snapshots") or 0)
    hours = float(cov.get("window_hours") or 0)
    feeds = cov.get("feeds") or {}
    if not feeds:
        return

    section(
        f"Source coverage · {hours:.0f}h timeline",
        "Per-feed health and average item-age over the last "
        f"{hours:.0f} hours ({n_snap} snapshots). Catches silent feed "
        "degradation — e.g., GDELT going RATE_LIMITED for hours while the "
        "current snapshot looks fine.",
    )

    pill_cls = {
        "ALL_OK": "green",
        "DEGRADED": "red",
        "MIXED": "amber",
        "INSUFFICIENT_DATA": "grey",
    }.get(state, "grey")
    st.markdown(
        f"{pill('Coverage · ' + state.replace('_', ' ').title(), pill_cls)} "
        f"{pill(f'{n_snap} snapshots', 'grey')} "
        f"{pill(f'{len(feeds)} feeds', 'grey')}",
        unsafe_allow_html=True,
    )

    # Per-feed rows. Health strip is rendered as inline HTML cells.
    health_color = {
        "OK": "#1f7a3d",
        "EMPTY": "#6c6f78",
        "RATE_LIMITED": "#b06800",
        "ERR": "#a83232",
        "NONE": "#3d3f47",
        "UNKNOWN": "#3d3f47",
    }
    rows_html: list[str] = []
    table_rows: list[dict] = []
    for name, f in sorted(feeds.items(), key=lambda kv: -kv[1].get("success_rate", 0)):
        timeline = f.get("timeline") or []
        cells = []
        for cell in timeline:
            h = cell.get("health")
            if h is None:
                bg = "#222428"
                title = "no data"
            else:
                bg = health_color.get(h, "#3d3f47")
                age = cell.get("avg_age_min")
                age_s = f" age={age:.0f}m" if isinstance(age, (int, float)) else ""
                title = f"{h} n={cell.get('n', 0)}{age_s}"
            cells.append(
                f"<span title='{html.escape(title)}' "
                f"style='display:inline-block;width:14px;height:18px;"
                f"background:{bg};margin-right:1px;border-radius:2px;'></span>"
            )
        strip_html = "".join(cells)
        last_health = f.get("last_health") or "—"
        stale = bool(f.get("stale_flag"))
        passive = bool(f.get("is_passive"))
        sr = float(f.get("success_rate") or 0) * 100
        avg_age = f.get("avg_age_min")
        avg_age_s = f"{avg_age:.0f}m" if isinstance(avg_age, (int, float)) else "—"
        last_age = f.get("last_age_min")
        last_age_s = f"{last_age:.0f}m" if isinstance(last_age, (int, float)) else "—"
        marker = "🟥" if stale else ("🔵" if passive else "🟢")
        rows_html.append(
            f"<div style='display:flex;align-items:center;gap:10px;"
            f"padding:6px 0;border-bottom:1px solid var(--line2);'>"
            f"<div style='min-width:170px;font-weight:600;'>{marker} {html.escape(name)}</div>"
            f"<div>{strip_html}</div>"
            f"<div style='margin-left:auto;color:var(--ink2);font-size:0.8rem;'>"
            f"{sr:.0f}% OK · last={html.escape(last_health)} ({last_age_s}) · "
            f"avg age {avg_age_s}{(' · ' + html.escape(f.get('stale_reason') or '')) if stale else ''}"
            f"</div></div>"
        )
        table_rows.append({
            "feed": name,
            "passive": passive,
            # [2026-05-17 BUGFIX] Streamlit ProgressColumn format="%.0f%%" does
            # not auto-scale; store as 0-100 + max_value=100 below so label
            # matches bar fill.
            "n_snap": int(f.get("n_snapshots") or 0),
            "success_rate": float(f.get("success_rate") or 0) * 100.0,
            "last_health": last_health,
            "last_age_min": last_age if isinstance(last_age, (int, float)) else None,
            "avg_age_min": avg_age if isinstance(avg_age, (int, float)) else None,
            "stale": stale,
            "stale_reason": f.get("stale_reason") or "",
        })

    st.markdown(
        f"<div style='font-family:monospace;font-size:0.8rem;'>"
        + "".join(rows_html)
        + "</div>",
        unsafe_allow_html=True,
    )
    st.caption(
        "Each cell = 1 timeline bucket (default 1h). Green=OK, "
        "amber=RATE_LIMITED, red=ERR, grey=EMPTY/NONE, dark=no data. 🟥 = "
        "stale (active feed is currently degraded or success_rate<50%). "
        "🔵 = passive feed (blackout calendar / offline items — EMPTY by "
        "design when no events in window)."
    )

    # Compact dataframe for keyboard-only navigation / sorting.
    if table_rows:
        st.dataframe(
            pd.DataFrame(table_rows),
            width="stretch",
            hide_index=True,
            column_config={
                "n_snap": st.column_config.NumberColumn(format="%d"),
                "success_rate": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f%%"),
                "last_age_min": st.column_config.NumberColumn(format="%.0f"),
                "avg_age_min": st.column_config.NumberColumn(format="%.0f"),
            },
        )


def _render_source_tiles(ctx: dict):
    meta = ctx.get("source_meta") or {}
    health = ctx.get("source_health") or {}
    if meta:
        items = []
        for name, v in meta.items():
            v = v if isinstance(v, dict) else {}
            status = (v.get("health") or "").upper() or _classify_source_status(health.get(name, "")).upper()
            age = v.get("last_item_age_min") or ""
            n_items = v.get("items") or ""
            last_item_ts = v.get("last_item_ts") or ""
            items.append((name, status, age, n_items, last_item_ts))
    else:
        items = [(k, str(v).upper().split(":")[0], "", "", "") for k, v in (health or {"cache": "MISSING"}).items()]
    tiles = []
    for name, status, age, n_items, last_item_ts in items:
        cls = _classify_source_status(status)
        age_txt = f"{age}m ago" if age else "—"
        item_chip = f" · {n_items} items" if n_items else ""
        last_local = _fmt_local_ts(last_item_ts, default="no update", with_date=True)
        tiles.append(
            f"<div class='src-tile {cls}' title='last update {html.escape(last_local)}'>"
            f"<div><div class='nm'>{html.escape(str(name))}</div>"
            f"<div class='st'>{html.escape(status)}{item_chip}</div></div>"
            f"<div class='age'>{html.escape(age_txt)}</div>"
            f"</div>"
        )
    st.markdown(f"<div class='src-shell'><div class='src-grid'>{''.join(tiles)}</div></div>", unsafe_allow_html=True)


def _render_feed_status_panel(ctx: dict):
    meta = ctx.get("source_meta") or {}
    health = ctx.get("source_health") or {}
    cache_ts_num = pd.to_numeric(ctx.get("ts"), errors="coerce")
    stale_after_num = pd.to_numeric(ctx.get("stale_after_ts"), errors="coerce")
    cache_window_min = (
        int(max(0.0, float(stale_after_num) - float(cache_ts_num)) / 60.0)
        if pd.notna(cache_ts_num) and pd.notna(stale_after_num)
        else None
    )
    rows = []
    for name, value in meta.items():
        v = value if isinstance(value, dict) else {}
        rows.append({
            "name": name,
            "status": (v.get("health") or "").upper() or str(health.get(name, "")).upper(),
            "age_min": pd.to_numeric(v.get("last_item_age_min"), errors="coerce"),
            "last_item_ts": _parse_any_ts(v.get("last_item_ts")),
            "items": pd.to_numeric(v.get("items"), errors="coerce"),
        })
    if not rows and health:
        for name, value in health.items():
            rows.append({
                "name": name,
                "status": str(value).upper().split(":")[0],
                "age_min": pd.NA,
                "last_item_ts": pd.NaT,
                "items": pd.NA,
            })

    bucket_counts = {"ok": 0, "warn": 0, "err": 0, "empty": 0, "none": 0}
    for row in rows:
        bucket_counts[_source_status_bucket(row["status"])] += 1

    valid_ts_rows = [r for r in rows if not pd.isna(r["last_item_ts"])]
    latest_row = max(valid_ts_rows, key=lambda r: r["last_item_ts"]) if valid_ts_rows else None
    fresh_60 = sum(1 for r in rows if pd.notna(r["age_min"]) and float(r["age_min"]) <= 60.0)
    recent_180 = sum(1 for r in rows if pd.notna(r["age_min"]) and float(r["age_min"]) <= 180.0)
    active_rows = [r for r in rows if _source_status_bucket(r["status"]) not in {"none"}]

    cards = [
        {
            "label": "Cache updated",
            "value": _fmt_local_ts(ctx.get("ts"), default="—", with_date=True),
            "sub": f"{cache_window_min if cache_window_min is not None else '—'}m cache window · {_fmt_local_ts(ctx.get('stale_after_ts'), default='—', with_date=False)} stale cutoff",
        },
        {
            "label": "Latest source item",
            "value": _fmt_local_ts(latest_row['last_item_ts'], default="—", with_date=True) if latest_row else "—",
            "sub": (
                f"{latest_row['name']} · {float(latest_row['age_min']):.1f}m ago"
                if latest_row and pd.notna(latest_row["age_min"])
                else (f"{latest_row['name']} · no age" if latest_row else "no source timestamps")
            ),
        },
        {
            "label": "Feed health",
            "value": f"{bucket_counts['ok']} ok · {bucket_counts['err']} err",
            "sub": f"{bucket_counts['warn']} warn · {bucket_counts['empty']} empty · {bucket_counts['none']} none",
        },
        {
            "label": "Fresh coverage",
            "value": f"{fresh_60} / {len(active_rows) if active_rows else len(rows)}",
            "sub": f"within 60m · {recent_180} within 180m",
        },
    ]

    html_cards = "".join(
        f"<div class='feed-card'>"
        f"<div class='k'>{html.escape(card['label'])}</div>"
        f"<div class='v'>{html.escape(str(card['value']))}</div>"
        f"<div class='s'>{html.escape(str(card['sub']))}</div>"
        f"</div>"
        for card in cards
    )
    st.markdown(f"<div class='feed-grid'>{html_cards}</div>", unsafe_allow_html=True)


def _render_gate3_progress(tqm: dict):
    spread = tqm.get("spread_bps")
    n = int(tqm.get("n_joined") or 0)
    target = tqm.get("gate3_target") or {}
    n_min = int(target.get("n_joined_min") or 50)
    spread_min = float(target.get("spread_bps_min") or 10.0)

    n_pct = max(0.0, min(1.0, n / float(n_min))) * 100 if n_min else 0.0
    if spread is None:
        spread_pct = 0.0
        spread_cls = "bar-fill-red"
        spread_val = "n/a"
    else:
        spread_pct = max(0.0, min(1.0, (spread / spread_min))) * 100 if spread_min > 0 else 0.0
        if spread >= spread_min:
            spread_cls = "bar-fill-green"
        elif spread >= 0:
            spread_cls = "bar-fill-neutral"
        else:
            spread_cls = "bar-fill-red"
        spread_val = f"{spread:+.1f} bps"
    n_cls = "bar-fill-green" if n >= n_min else "bar-fill-neutral"

    st.markdown(
        f"""
        <div class='gate3'>
          <div class='cell'>
            <div class='lbl'>Closed trades scored</div>
            <div class='val'>{n} / {n_min}</div>
            <div class='bar-track'><div class='{n_cls}' style='width:{n_pct:.1f}%'></div></div>
            <div class='mini'>Macro alignment graduates from "advisory" to "actionable" once ≥ {n_min} closed trades join with positive aligned-vs-opposed spread.</div>
          </div>
          <div class='cell'>
            <div class='lbl'>Aligned − opposed spread</div>
            <div class='val'>{spread_val}</div>
            <div class='bar-track'><div class='{spread_cls}' style='width:{spread_pct:.1f}%'></div></div>
            <div class='mini'>Target ≥ +{spread_min:.0f} bps. Negative spread today reflects pre-2026-04-23 F&amp;G inversion; new trades reset this.</div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


# ==========================================================================
# Phase D — Psychology / OU / Hawkes advisory sidecar tab.
# Reads PSYCH / OU_EST / HAWKES_EST rows from the current version log and
# renders label distribution, latest verdicts, and time-series.
# Advisory-only: the engine never acts on these outputs.
# ==========================================================================

_PSYCH_LABEL_COLOURS = {
    "EXPANSION":  "#2f9f66",   # GREEN — healthy directional
    "PANIC":      "#d35050",   # RED
    "EXHAUSTION": "#c9a66b",   # amber
    "SQUEEZE":    "#7ea9d0",   # blue
    "CHASE":      "#d35050",
    "TRAP":       "#7a2f2f",   # dark red
    "ACCEPTANCE": "#8a8f96",   # NEUTRAL
    "REJECTION":  "#c9a66b",
}

# [V7.8.6 PM-S9f] 3-state Risk Tier colours for the regime overlay.
# Replaces the 8-label price strip on the Price × Psychology hero chart.
# Direction arrow + intensity bar render alongside the state pill.
_REGIME_STATE_COLOURS = {
    "RISK_ON":      "#2f9f66",   # green — tradeable directional state
    "RISK_NEUTRAL": "#8a8f96",   # grey — wait
    "RISK_OFF":     "#d35050",   # red — defensive
}
_REGIME_DIR_GLYPH = {1: "▲", 0: "·", -1: "▼"}


_MIROFISH_SIGNAL_CLASS = {
    "HOLD": "grey",
    "STALE_NEUTRAL": "grey",
    "LONG_CONTEXT": "green",
    "SHORT_CONTEXT": "red",
    "VOL_RISK": "red",
}


@st.cache_data(ttl=60, show_spinner=False)
def load_mirofish_replay() -> dict:
    """Parse the latest cross-version replay aggregate. Returns a dict
    keyed by horizon ("15", "60", "180") with skill_vs_neutral,
    skill_vs_uniform, top1_acc, n. Empty when the replay hasn't run yet.
    """
    pointer = ROOT / "PRL" / "REPORTS" / "latest_mirofish_replay.md"
    if not pointer.exists():
        return {}
    out: dict = {"horizons": {}, "proposed_status": "unvalidated", "deadband_bps": None}
    try:
        text = pointer.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return out
    # Parse the cross-version aggregate table:
    # | h (m) | n | Brier model | Brier neutral | Brier uniform | skill vs neutral | skill vs uniform | top-1 acc | LONG/SHORT/NO_EDGE |
    in_aggregate = False
    for line in text.splitlines():
        if line.startswith("Cross-version aggregate"):
            in_aggregate = True
            continue
        if in_aggregate:
            if line.startswith("PROPOSED calibration_status"):
                out["proposed_status"] = line.split(":", 1)[-1].strip()
                in_aggregate = False
                continue
            if line.startswith("|") and not line.startswith("| h") and not line.startswith("|---"):
                parts = [p.strip() for p in line.strip("|").split("|")]
                if len(parts) < 9:
                    continue
                h = parts[0]
                if h not in ("15", "60", "180"):
                    continue
                try:
                    n = int(parts[1])
                except Exception:
                    n = 0
                def _f(s):
                    try:
                        return float(s.replace("+", "").replace("%", ""))
                    except Exception:
                        return None
                out["horizons"][h] = {
                    "n": n,
                    "brier_model": _f(parts[2]),
                    "brier_neutral": _f(parts[3]),
                    "brier_uniform": _f(parts[4]),
                    "skill_vs_neutral": _f(parts[5]),
                    "skill_vs_uniform": _f(parts[6]),
                    "top1_acc_pct": _f(parts[7]),
                    "realized_counts": parts[8],
                }
        if line.startswith("Deadband:"):
            try:
                out["deadband_bps"] = float(line.split(":", 1)[-1].split("bps")[0].strip())
            except Exception:
                pass
    return out


def _render_tqm_attribution_panel(tqm: dict | None):
    """[PM-S3 2026-05-07] Per-component attribution: answer "WHICH brain
    layer is contributing the spread" by surfacing the phase_d_buckets +
    p5_subbuckets fields added in TQM schema v2.

    Tolerates schema v1 (no fields) and missing TQM (no panel rendered).
    """
    if not tqm:
        return
    pdb = tqm.get("phase_d_buckets") or {}
    p5b = tqm.get("p5_subbuckets") or {}
    if not pdb and not p5b:
        return  # schema v1 — nothing to render

    section(
        "Component attribution · WHICH layer is causing the spread",
        "Splits the trade-quality-modifier evidence by Phase D label "
        "(Psychology / OU / Hawkes) and by P5 sub-bucket (Macro / Crypto / "
        "News). Answers 'why does TQM say CONTRARIAN_SIGNAL' — is it the "
        "macro view inverted, or just one Phase D advisor over-blocking?",
    )
    # Phase D summary
    if pdb:
        n_pd = int(pdb.get("n_with_phase_d") or 0)
        all_med = (pdb.get("all") or {}).get("net_median_bps")
        all_med_s = f"{float(all_med):+.2f} bps" if isinstance(all_med, (int, float)) else "—"
        st.caption(f"Phase D context joined onto **{n_pd}** closed trades · all-trades median = **{all_med_s}**.")

        psych = pdb.get("psych") or {}
        if psych:
            psych_rows = []
            for label, row in sorted(psych.items()):
                # [2026-05-17 BUGFIX] win_rate stored as 0-100 (not 0-1) so
                # ProgressColumn format label matches bar fill.
                # [2026-05-17 WORDING] Plain-English tape label first.
                psych_rows.append({
                    "tape": psych_label_friendly(label),
                    "raw": label,
                    "n": int(row.get("n") or 0),
                    "win_rate": (float(row.get("win_rate")) * 100.0) if row.get("win_rate") is not None else None,
                    "net_mean_bps": row.get("net_mean_bps"),
                    "net_median_bps": row.get("net_median_bps"),
                })
            st.dataframe(
                pd.DataFrame(psych_rows),
                width="stretch",
                hide_index=True,
                column_config={
                    "n": st.column_config.NumberColumn(format="%d"),
                    "win_rate": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f%%"),
                    "net_mean_bps": st.column_config.NumberColumn(format="%+.2f"),
                    "net_median_bps": st.column_config.NumberColumn(format="%+.2f"),
                },
            )

        # OU + Hawkes binary spreads — show both mean and median (median
        # is robust to single-trade outliers like a -500bps EMERGENCY).
        rows = []
        for blk_name in ("ou", "hawkes"):
            blk = pdb.get(blk_name) or {}
            sp = blk.get("spread_bps")
            sp_med = blk.get("spread_median_bps")
            sp_s = f"{float(sp):+.2f}" if isinstance(sp, (int, float)) else "—"
            sp_med_s = f"{float(sp_med):+.2f}" if isinstance(sp_med, (int, float)) else "—"
            state = blk.get("state") or "INSUFFICIENT_DATA"
            rows.append({
                "layer": blk_name.upper(),
                "n_total": int(blk.get("n_total") or 0),
                "spread_mean_bps": sp_s,
                "spread_median_bps": sp_med_s,
                "state": state.replace("_", " ").title(),
            })
        st.dataframe(
            pd.DataFrame(rows),
            width="stretch",
            hide_index=True,
            column_config={
                "n_total": st.column_config.NumberColumn(format="%d"),
            },
        )
        st.caption(
            "OU spread = (mr=1) − (mr=0); Hawkes spread = (herd=1) − (herd=0). "
            "Negative = the flagged state hurts trade quality. State pill uses the "
            "**median** spread (robust to single-trade outliers like an EMERGENCY exit). "
            "Cross-version rollup is deduplicated by (trade_ts, side, worker)."
        )

    # P5 sub-bucket summary — same dual-spread display.
    if p5b:
        sub_rows = []
        for name in ("macro", "crypto", "news"):
            blk = p5b.get(name) or {}
            sp = blk.get("spread_bps")
            sp_med = blk.get("spread_median_bps")
            sp_s = f"{float(sp):+.2f}" if isinstance(sp, (int, float)) else "—"
            sp_med_s = f"{float(sp_med):+.2f}" if isinstance(sp_med, (int, float)) else "—"
            sub_rows.append({
                "bucket": name.title(),
                "n_total": int(blk.get("n_total") or 0),
                "aligned_n": int((blk.get("aligned") or {}).get("n") or 0),
                "opposed_n": int((blk.get("opposed") or {}).get("n") or 0),
                "p5_flat_n": int((blk.get("p5_flat") or {}).get("n") or 0),
                "spread_mean_bps": sp_s,
                "spread_median_bps": sp_med_s,
                "state": (blk.get("state") or "INSUFFICIENT_DATA").replace("_", " ").title(),
            })
        st.dataframe(
            pd.DataFrame(sub_rows),
            width="stretch",
            hide_index=True,
            column_config={
                "n_total": st.column_config.NumberColumn(format="%d"),
                "aligned_n": st.column_config.NumberColumn(format="%d"),
                "opposed_n": st.column_config.NumberColumn(format="%d"),
                "p5_flat_n": st.column_config.NumberColumn(format="%d"),
            },
        )
        st.caption(
            "Per-bucket P5 alignment: aligned = trade direction matched bucket bias sign "
            "(|bias|>0.005); opposed = mismatched; p5_flat = bucket near zero "
            "(includes 'feed silent' for older versions where macro/news adapters "
            "emitted 0.0). State pill uses the **median** spread for outlier "
            "robustness; n_total = aligned + opposed + p5_flat (deduped trades)."
        )


def _render_mirofish_panel(vdir: Path):
    """[P5.1 MIROFISH 2026-04-25] Sprint 1 horizon-forecast advisory panel.

    Reads sidecar/mirofish/predictor.py output. The predictor is unvalidated
    — this UI explicitly tags it as research evidence and does not propose a
    trading action. No live wiring.
    """
    mf, mf_path = load_mirofish_context(str(vdir))
    section(
        "Forward bias forecast (MiroFish · watch-only)",
        "Chance the next 15 / 60 / 180 minutes resolve LONG, SHORT, or no "
        "clear move. Starts from history, then tilts for macro news + tape "
        "behaviour. Research only — not yet trading.",
    )
    if not mf:
        st.info(
            "No forecast on disk yet. The predictor refreshes with every macro sidecar run "
            "(`sidecar.macro_news.run_context`, driven by the P5 sidecar)."
        )
        return

    signal = str(mf.get("signal") or "HOLD")
    sig_cls = _MIROFISH_SIGNAL_CLASS.get(signal, "grey")
    calib = str(mf.get("calibration_status") or "unvalidated")
    calib_cls = "green" if calib == "usable_advisory" else (
        "amber" if calib in ("usable_research", "watch") else "red"
    )
    try:
        conf = float(mf.get("confidence") or 0)
    except Exception:
        conf = 0.0
    try:
        ent = float(mf.get("entropy") or 0)
    except Exception:
        ent = 0.0
    p5_block = mf.get("p5") or {}
    try:
        p5_bias = float(p5_block.get("bias") or 0)
    except Exception:
        p5_bias = 0.0
    tqm_state = str(p5_block.get("tqm_state") or "INSUFFICIENT_DATA")
    calibration_meta = mf.get("calibration") or {}
    sample_n = int(calibration_meta.get("sample_n") or 0)

    st.markdown(
        f"{pill('Signal · ' + signal_friendly(signal), sig_cls)} "
        f"{pill('calibration · ' + calib, calib_cls)} "
        f"{pill('research only', 'grey')} "
        f"{pill('schema ' + str(mf.get('schema_version') or '—'), 'grey')}",
        unsafe_allow_html=True,
    )
    st.caption(
        f"Cache · {mf_path or 'inline'} · "
        f"forecast confidence {conf:.2f} · uncertainty {ent:.2f} · "
        f"macro bias {p5_bias:+.4f} · alignment-modifier state {tqm_state} · "
        f"closed-trade samples in calibration n={sample_n}"
    )

    horizons = mf.get("horizons") or {}
    base_rates = (mf.get("inputs") or {}).get("base_rates") or {}
    cols = st.columns(3)
    for col, h in zip(cols, ("15", "60", "180")):
        f = horizons.get(h) or {}
        try:
            p_long = float(f.get("p_long") or 0)
            p_short = float(f.get("p_short") or 0)
            p_no_edge = float(f.get("p_no_edge") or 0)
            p_vol = float(f.get("p_vol_shock") or 0)
        except Exception:
            p_long = p_short = p_no_edge = p_vol = 0.0
        base = base_rates.get(h) or {}
        try:
            base_long = float(base.get("p_long") or 0)
            base_short = float(base.get("p_short") or 0)
            base_no_edge = float(base.get("p_no_edge") or 0)
        except Exception:
            base_long = base_short = base_no_edge = 0.0
        delta_long = p_long - base_long
        delta_short = p_short - base_short
        # Decision tier: ≥+5pp above base = mild lean; ≥+10pp = strong lean.
        if p_vol >= 0.5:
            tile_cls, tile_label = "red", "Volatility risk"
        elif delta_long >= 0.10 and delta_long > delta_short:
            tile_cls, tile_label = "green", "Strong long lean"
        elif delta_long >= 0.05 and delta_long > delta_short:
            tile_cls, tile_label = "green", "Mild long lean"
        elif delta_short >= 0.10 and delta_short > delta_long:
            tile_cls, tile_label = "red", "Strong short lean"
        elif delta_short >= 0.05 and delta_short > delta_long:
            tile_cls, tile_label = "red", "Mild short lean"
        else:
            tile_cls, tile_label = "grey", "No clear direction"
        delta_long_pp = delta_long * 100.0
        delta_short_pp = delta_short * 100.0
        with col:
            render_ctx_card(
                f"{h}m horizon",
                tile_label,
                f"long {p_long*100:.1f}% ({delta_long_pp:+.1f}pp vs base) · "
                f"short {p_short*100:.1f}% ({delta_short_pp:+.1f}pp vs base) · "
                f"no_edge {p_no_edge*100:.1f}% · vol {p_vol*100:.0f}%",
                tile_cls,
            )
            st.markdown(bar(p_long, GREEN), unsafe_allow_html=True)
            st.markdown(bar(p_short, RED), unsafe_allow_html=True)
            if base_long or base_short or base_no_edge:
                st.caption(
                    f"replay base · long {base_long*100:.1f}% / "
                    f"short {base_short*100:.1f}% / "
                    f"no_edge {base_no_edge*100:.1f}%"
                )

    # Replay-derived calibration evidence. Honest about what the predictor
    # has earned: top-1 accuracy + Brier-skill vs uniform / vs neutral.
    replay = load_mirofish_replay()
    if replay.get("horizons"):
        section(
            "Calibration evidence (offline replay)",
            "Cross-version replay: every recorded macro snapshot was replayed "
            "through the predictor and joined to the bot's forward 15 / 60 / "
            "180-minute price moves. Numbers are research evidence; the "
            "predictor is still advisory-only.",
        )
        rows = []
        for h in ("15", "60", "180"):
            r = replay["horizons"].get(h) or {}
            if not r:
                continue
            rows.append({
                "horizon (m)": int(h),
                "n samples": r.get("n", 0),
                "Brier model": r.get("brier_model"),
                "Brier base-rate": r.get("brier_neutral"),
                "Brier uniform": r.get("brier_uniform"),
                "skill vs base-rate": r.get("skill_vs_neutral"),
                "skill vs uniform": r.get("skill_vs_uniform"),
                "top-1 accuracy %": r.get("top1_acc_pct") or 0,
            })
        if rows:
            calib_df = pd.DataFrame(rows)
            st.dataframe(
                calib_df,
                width="stretch",
                hide_index=True,
                column_config={
                    "n samples": st.column_config.NumberColumn(format="%d"),
                    "Brier model": st.column_config.NumberColumn(format="%.3f"),
                    "Brier base-rate": st.column_config.NumberColumn(format="%.3f"),
                    "Brier uniform": st.column_config.NumberColumn(format="%.3f"),
                    "skill vs base-rate": st.column_config.NumberColumn(format="%+.3f"),
                    "skill vs uniform": st.column_config.NumberColumn(format="%+.3f"),
                    "top-1 accuracy %": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.1f%%"),
                },
            )
            st.caption(
                f"PROPOSED calibration_status: **{replay.get('proposed_status', 'unvalidated')}**. "
                "Refresh: `python3 -m sidecar.mirofish.offline_replay --version-dir all`. "
                "Update base-rate prior: append `--write-base-rates`."
            )

    scenarios = mf.get("top_scenarios") or []
    if scenarios:
        scen_rows = []
        for s in scenarios[:6]:
            try:
                prob = float(s.get("probability") or 0)
                conf_s = float(s.get("confidence") or 0)
            except Exception:
                prob = conf_s = 0.0
            scen_rows.append({
                "horizon_min": int(s.get("horizon_min") or 0),
                "direction": str(s.get("direction") or ""),
                "label": str(s.get("label") or ""),
                "probability": prob,
                "confidence": conf_s,
                "reason": str(s.get("reason") or ""),
            })
        scen_df = pd.DataFrame(scen_rows)
        st.dataframe(
            scen_df,
            width="stretch",
            hide_index=True,
            column_config={
                "horizon_min": st.column_config.NumberColumn("h (m)", format="%d"),
                "probability": st.column_config.ProgressColumn("prob", min_value=0, max_value=1, format="%.2f"),
                "confidence": st.column_config.ProgressColumn("conf", min_value=0, max_value=1, format="%.2f"),
            },
        )

    mf_hist = load_mirofish_history(str(vdir))
    if not mf_hist.empty and len(mf_hist) >= 2:
        try:
            chart_df = mf_hist[["ts", "h60_long", "h60_short", "h60_no_edge"]].melt(
                id_vars="ts", var_name="series", value_name="probability",
            )
            chart = alt.Chart(chart_df).mark_line().encode(
                x=alt.X("ts:T", title=None),
                y=alt.Y("probability:Q", scale=alt.Scale(domain=[0, 1])),
                color=alt.Color("series:N", scale=alt.Scale(
                    domain=["h60_long", "h60_short", "h60_no_edge"],
                    range=["#3aa55c", "#d35050", "#8a8f96"],
                )),
            ).properties(height=180)
            st.altair_chart(chart, width="stretch")
        except Exception:
            pass

    st.caption(
        "MiroFish predictor: rules-first, deterministic, advisory-only. "
        "calibration_status='unvalidated' until offline replay produces Brier-skill > 0 vs neutral. "
        "Schema p5.microfish.v0 enforces safety.advisory_only=true and live_hot_path_import=false."
    )


def _phase_d_parse_psych(detail: str) -> dict:
    """Parse a PSYCH detail string back into a flat dict of key→value."""
    out: dict = {}
    if not isinstance(detail, str):
        return out
    # detail is space-separated key=val tokens (reason= is last and may contain
    # internal '+' chars but no whitespace).
    try:
        for tok in detail.split():
            if "=" not in tok:
                continue
            k, _, v = tok.partition("=")
            out[k.strip()] = v.strip()
    except Exception:
        return out
    return out


def _phase_d_parse_kv(detail: str) -> dict:
    """Parse a space-separated key=val OU_EST / HAWKES_EST detail string."""
    return _phase_d_parse_psych(detail)


def _phase_d_rows(cur_df: pd.DataFrame, code: str) -> pd.DataFrame:
    if cur_df is None or cur_df.empty or "code" not in cur_df.columns:
        return pd.DataFrame()
    view = cur_df[cur_df["code"] == code].copy()
    if view.empty:
        return view
    parsed = view["detail"].astype(str).apply(_phase_d_parse_kv)
    meta = pd.DataFrame(list(parsed))
    view = view.reset_index(drop=True).join(meta)
    return view


def _phase_d_label_pill_cls(label: str) -> str:
    table = {
        "EXPANSION": "green",
        "PANIC": "red",
        "EXHAUSTION": "grey",
        "SQUEEZE": "grey",
        "CHASE": "red",
        "TRAP": "red",
        "ACCEPTANCE": "grey",
        "REJECTION": "grey",
    }
    return table.get((label or "").upper(), "grey")


def _phase_d_psych_distribution_chart(psych_df: pd.DataFrame, height: int = 200):
    """Horizontal bar chart of label counts, sorted biggest-first so the
    dominant regime sits at the top. Bar height adapts to panel height so
    the chart always fills its container regardless of sibling-panel size.
    """
    if psych_df.empty or "label" not in psych_df.columns:
        return None
    counts = psych_df["label"].value_counts().reset_index()
    counts.columns = ["label", "n"]
    # Rule-tree canonical order for colour stability (regardless of sort order).
    canonical = ["EXPANSION", "PANIC", "EXHAUSTION", "SQUEEZE", "CHASE",
                 "TRAP", "ACCEPTANCE", "REJECTION"]
    counts = counts[counts["label"].isin(canonical)]
    if counts.empty:
        return None
    # Order rows by count (descending) so biggest is visually first.
    counts = counts.sort_values("n", ascending=False)
    # [2026-05-17 WORDING] Friendly label column for axis; raw label stays
    # as `label` for tooltip + colour-scale match.
    counts["label_friendly"] = counts["label"].map(psych_label_friendly)
    label_order = counts["label"].tolist()
    label_friendly_order = counts["label_friendly"].tolist()
    colour_range = [_PSYCH_LABEL_COLOURS.get(l, NEUTRAL) for l in label_order]
    # Adaptive bar size so the chart grows vertically with the panel height.
    bar_size = max(14, int((height - 40) / max(1, len(label_order))) - 4)

    ch = alt.Chart(counts).mark_bar(size=bar_size, cornerRadius=2).encode(
        y=alt.Y("label_friendly:N", sort=label_friendly_order, title=None,
                axis=alt.Axis(labelFontSize=10, labelPadding=6)),
        x=alt.X("n:Q", title="count",
                axis=alt.Axis(tickMinStep=1, labelFontSize=10)),
        color=alt.Color("label:N",
                        scale=alt.Scale(domain=label_order, range=colour_range),
                        legend=None),
        tooltip=[alt.Tooltip("label_friendly:N", title="tape"),
                 alt.Tooltip("label:N", title="raw"),
                 alt.Tooltip("n:Q", title="count")],
    )
    return apply_chart_theme(ch, height=height)


def _phase_d_timeline_chart(df: pd.DataFrame, y_field: str, y_title: str,
                            color: str = NEUTRAL, height: int = 200,
                            domain: list[float] | None = None):
    if df.empty or y_field not in df.columns:
        return None
    view = df.copy()
    view["ts"] = pd.to_datetime(view["ts"], errors="coerce", utc=True)
    view[y_field] = pd.to_numeric(view[y_field], errors="coerce")
    view = view.dropna(subset=["ts", y_field])
    if view.empty:
        return None
    base = alt.Chart(view).encode(
        x=alt.X("ts:T", title=None, axis=alt.Axis(format="%H:%M", labelAngle=0)),
        y=alt.Y(f"{y_field}:Q", title=y_title,
                scale=alt.Scale(domain=domain, zero=False) if domain else alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("ts:T", title="time", format="%b %d %H:%M:%S"),
                 alt.Tooltip(f"{y_field}:Q", title=y_title, format=".3f")],
    )
    area = base.mark_area(opacity=0.12, color=color, interpolate="monotone")
    line = base.mark_line(color=color, strokeWidth=1.6, interpolate="monotone")
    return apply_chart_theme(area + line, height=height)


def _phase_d_price_label_chart(psych_df: pd.DataFrame, hb_df: pd.DataFrame,
                               height: int = 280,
                               regime_df: "pd.DataFrame | None" = None):
    """Price line with PSYCH labels as coloured background strip.

    [V7.8.6 PM-S9f] When regime_df is provided and non-empty, the chart
    overlays the 3-state Risk Tier (RISK_ON / RISK_NEUTRAL / RISK_OFF)
    instead of the legacy 8-label strip. This matches the new canonical
    output the bot's brain reads. The 8-label data path remains the
    fallback so older logs without PSYCH_REGIME rows still render.
    """
    if hb_df is None or hb_df.empty:
        return None
    try:
        hb = hb_df.copy()
        hb["ts_parsed"] = pd.to_datetime(hb.get("ts_parsed", hb.get("ts")), errors="coerce", utc=True)
        hb = hb.dropna(subset=["ts_parsed"]).sort_values("ts_parsed")
        # Parse price out of detail — detail is a space-separated key=val string
        def _px(detail):
            try:
                for tok in str(detail).split():
                    if tok.startswith("px="):
                        return float(tok.split("=", 1)[1])
            except Exception:
                pass
            return None
        hb["px"] = hb["detail"].apply(_px)
        hb = hb.dropna(subset=["px"])[["ts_parsed", "px"]].rename(columns={"ts_parsed": "ts"})
        if hb.empty:
            return None

        # Choose regime overlay when fresh PSYCH_REGIME rows exist; otherwise
        # fall back to the legacy 8-label strip so older PRL folders still
        # render. PM-S9f canonical output is the regime.
        use_regime = regime_df is not None and not regime_df.empty
        if use_regime:
            src = regime_df.copy()
            src["ts"] = pd.to_datetime(src["ts"], errors="coerce", utc=True)
            src = src.dropna(subset=["ts", "state"]).sort_values("ts").reset_index(drop=True)
            value_col = "state"
            # [2026-05-17 WORDING] Domain stays raw for data match; colour
            # range built from raw keys; legend remaps via friendly names in
            # the strips DataFrame below.
            domain = ["RISK_ON", "RISK_NEUTRAL", "RISK_OFF"]
            colour_range = [_REGIME_STATE_COLOURS.get(s, NEUTRAL) for s in domain]
            legend_title = "regime"
        else:
            if psych_df is None or psych_df.empty:
                # Render bare price line
                line_chart_only = alt.Chart(hb).mark_line(
                    color=NEUTRAL, strokeWidth=1.8, interpolate="monotone"
                ).encode(
                    x=alt.X("ts:T", title=None, axis=alt.Axis(format="%H:%M", labelAngle=0)),
                    y=alt.Y("px:Q", title="ETH-USDT", scale=alt.Scale(zero=False)),
                    tooltip=[alt.Tooltip("ts:T", title="time", format="%b %d %H:%M:%S"),
                             alt.Tooltip("px:Q", title="price", format=",.2f")],
                )
                return apply_chart_theme(line_chart_only, height=height)
            src = psych_df.copy()
            src["ts"] = pd.to_datetime(src["ts"], errors="coerce", utc=True)
            src = src.dropna(subset=["ts", "label"]).sort_values("ts").reset_index(drop=True)
            value_col = "label"
            domain = ["EXPANSION", "PANIC", "EXHAUSTION", "SQUEEZE",
                      "CHASE", "TRAP", "ACCEPTANCE", "REJECTION"]
            colour_range = [_PSYCH_LABEL_COLOURS.get(l, NEUTRAL) for l in domain]
            legend_title = "label (legacy)"
        if src.empty:
            return None

        # [2026-05-17 WORDING] Build strips with raw value (for colour-scale
        # matching against `domain`) and friendly value (for legend/tooltip).
        if use_regime:
            friendly_fn = regime_friendly
        else:
            friendly_fn = psych_label_friendly
        friendly_domain = [friendly_fn(s) for s in domain]

        strips = []
        hb_max_ts = hb["ts"].max()
        for i in range(len(src)):
            t0 = src.iloc[i]["ts"]
            t1 = src.iloc[i + 1]["ts"] if i + 1 < len(src) else hb_max_ts
            if pd.isna(t0) or pd.isna(t1) or t1 <= t0:
                continue
            v = str(src.iloc[i][value_col]).upper()
            strips.append({"t0": t0, "t1": t1, "value": v, "value_friendly": friendly_fn(v)})
        strip_df = pd.DataFrame(strips) if strips else pd.DataFrame(columns=["t0", "t1", "value", "value_friendly"])

        strips_chart = alt.Chart(strip_df).mark_rect(opacity=0.22).encode(
            x=alt.X("t0:T", title=None, axis=alt.Axis(format="%H:%M", labelAngle=0)),
            x2="t1:T",
            color=alt.Color("value_friendly:N",
                            scale=alt.Scale(domain=friendly_domain, range=colour_range),
                            legend=top_series_legend(columns=max(3, min(4, len(friendly_domain))))),
            tooltip=[alt.Tooltip("value_friendly:N", title=legend_title),
                     alt.Tooltip("value:N", title="raw"),
                     alt.Tooltip("t0:T", title="from", format="%b %d %H:%M:%S"),
                     alt.Tooltip("t1:T", title="to", format="%b %d %H:%M:%S")],
        )
        line_chart_ = alt.Chart(hb).mark_line(color=NEUTRAL, strokeWidth=1.8, interpolate="monotone").encode(
            x=alt.X("ts:T"),
            y=alt.Y("px:Q", title="ETH-USDT", scale=alt.Scale(zero=False)),
            tooltip=[alt.Tooltip("ts:T", title="time", format="%b %d %H:%M:%S"),
                     alt.Tooltip("px:Q", title="price", format=",.2f")],
        )
        return apply_chart_theme(strips_chart + line_chart_, height=height)
    except Exception:
        return None


# [2026-05-17 AUDIT FIX] Today-vs-7d PSYCH comparison + ACCEPTANCE-escalation
# rate. Surfaces calibration drift (e.g., PANIC firing too often) and tracks
# how often the regime mapper's `_acceptance_at_extreme` escalation rule
# actually fires (rule was added to catch the V7.7.7.10 19:51 -41bps miss).
@st.cache_data(ttl=120, show_spinner=False)
def _psych_today_vs_7d_stats() -> dict:
    """Compare today's PSYCH label distribution + escalation rate against
    rolling 7d. Returns a digest dict for the render function.

    Cross-version: reads all bot_*.csv across all version folders within the
    7-day window. Today's slice is the local-TZ calendar day.
    """
    out = {
        "today_total": 0,
        "week_total": 0,
        "today_psych_regime_total": 0,
        "week_psych_regime_total": 0,
        "today_label_counts": {},
        "week_label_counts": {},
        "today_acceptance_escalated": 0,
        "today_acceptance_total": 0,
        "week_acceptance_escalated": 0,
        "week_acceptance_total": 0,
        "skipped_reason": None,
    }
    try:
        df = load_logs_in_range(7)
        if df is None or df.empty or "code" not in df.columns:
            out["skipped_reason"] = "no_log_rows_in_window"
            return out

        # Local-TZ today boundary.
        now_utc = pd.Timestamp.now(tz="UTC")
        local_today_start_utc = now_utc.tz_convert(TZ).normalize().tz_convert("UTC")

        psych = df[df["code"] == "PSYCH"].copy()
        psych_regime = df[df["code"] == "PSYCH_REGIME"].copy()

        # Label from detail.
        if not psych.empty and "detail" in psych.columns:
            psych["_label"] = psych["detail"].astype(str).str.extract(r"label=(\w+)", expand=False)
        today_mask = psych["ts_parsed"] >= local_today_start_utc if not psych.empty else None
        today_psych = psych[today_mask] if not psych.empty else psych
        out["today_total"] = int(len(today_psych))
        out["week_total"] = int(len(psych))
        if "_label" in psych.columns:
            out["today_label_counts"] = today_psych["_label"].value_counts().to_dict() if not today_psych.empty else {}
            out["week_label_counts"] = psych["_label"].value_counts().to_dict() if not psych.empty else {}

        if not psych_regime.empty and "detail" in psych_regime.columns:
            psych_regime["_state"] = psych_regime["detail"].astype(str).str.extract(r"state=(\w+)", expand=False)
            psych_regime["_primary"] = psych_regime["detail"].astype(str).str.extract(r"primary=(\w+)", expand=False)
            today_reg = psych_regime[psych_regime["ts_parsed"] >= local_today_start_utc]
            out["today_psych_regime_total"] = int(len(today_reg))
            out["week_psych_regime_total"] = int(len(psych_regime))
            # Acceptance escalation = state=RISK_OFF AND primary=ACCEPTANCE
            acc_today = today_reg[today_reg["_primary"] == "ACCEPTANCE"]
            acc_week = psych_regime[psych_regime["_primary"] == "ACCEPTANCE"]
            out["today_acceptance_total"] = int(len(acc_today))
            out["week_acceptance_total"] = int(len(acc_week))
            out["today_acceptance_escalated"] = int((acc_today["_state"] == "RISK_OFF").sum())
            out["week_acceptance_escalated"] = int((acc_week["_state"] == "RISK_OFF").sum())
        return out
    except Exception as ex:
        out["skipped_reason"] = f"err:{type(ex).__name__}"
        return out


def _render_psych_today_vs_7d_panel() -> None:
    """[2026-05-17 AUDIT FIX] Calibration drift panel + ACCEPTANCE-escalation
    rate tracker. Compares today's label distribution to rolling 7d and
    surfaces how often the regime mapper escalates ACCEPTANCE at extremes."""
    digest = _psych_today_vs_7d_stats()
    if digest.get("skipped_reason"):
        st.caption(f"PSYCH today-vs-7d unavailable: {digest['skipped_reason']}")
        return
    today_total = digest.get("today_total", 0)
    week_total = digest.get("week_total", 0)
    if today_total == 0 and week_total == 0:
        st.caption("No PSYCH rows in the 7-day window yet.")
        return

    today_counts = digest.get("today_label_counts") or {}
    week_counts = digest.get("week_label_counts") or {}
    labels = ("EXPANSION", "PANIC", "EXHAUSTION", "SQUEEZE", "CHASE", "TRAP", "ACCEPTANCE", "REJECTION")
    rows = []
    for lbl in labels:
        t_n = int(today_counts.get(lbl) or 0)
        w_n = int(week_counts.get(lbl) or 0)
        # [2026-05-17 BUGFIX] Store as 0-100 (not 0-1). Streamlit's
        # ProgressColumn format="%.0f%%" applies the format to the raw value
        # — for a value of 0.20 it prints "0%" even though the bar fills 20%.
        # Multiplying by 100 + max_value=100 makes the label match the bar.
        t_pct100 = (t_n / today_total * 100.0) if today_total > 0 else 0.0
        w_pct100 = (w_n / week_total * 100.0) if week_total > 0 else 0.0
        rows.append({
            # [2026-05-17 WORDING] Plain-English label + raw token for grep.
            "tape": psych_label_friendly(lbl),
            "raw": lbl,
            "today_n": t_n,
            "today_pct": t_pct100,
            "7d_n": w_n,
            "7d_pct": w_pct100,
            "drift_pp": t_pct100 - w_pct100,  # already in percentage points
        })
    df_view = pd.DataFrame(rows)
    # [2026-05-17] Sort by |drift_pp| DESC so the most-drifting labels surface
    # at the top, regardless of alphabetic order. Operator scans top rows first.
    df_view = df_view.sort_values(by="drift_pp", key=lambda s: s.abs(), ascending=False).reset_index(drop=True)
    st.caption(
        f"Today: n={today_total} PSYCH rows · 7-day window: n={week_total} rows. "
        f"`drift_pp` is today's share minus 7d share — large positive = label "
        f"firing more than usual; large negative = quieter than usual. Rows sorted "
        f"by |drift|; ≥3pp drift on a warning label (PANIC/CHASE/TRAP) is worth a closer look."
    )
    st.dataframe(
        df_view,
        width="stretch",
        hide_index=True,
        column_config={
            "tape": st.column_config.TextColumn(width="small"),
            "raw": st.column_config.TextColumn("raw label", width="small"),
            "today_n": st.column_config.NumberColumn(format="%d"),
            "today_pct": st.column_config.ProgressColumn("today %", min_value=0, max_value=100, format="%.0f%%"),
            "7d_n": st.column_config.NumberColumn(format="%d"),
            "7d_pct": st.column_config.ProgressColumn("7d %", min_value=0, max_value=100, format="%.0f%%"),
            "drift_pp": st.column_config.NumberColumn("drift pp", format="%+.1f"),
        },
    )

    # ACCEPTANCE-escalation rate (the V7.7.7.10 19:51 miss-protection rule).
    t_acc_n = digest.get("today_acceptance_total", 0)
    t_acc_esc = digest.get("today_acceptance_escalated", 0)
    w_acc_n = digest.get("week_acceptance_total", 0)
    w_acc_esc = digest.get("week_acceptance_escalated", 0)
    t_rate = (t_acc_esc / t_acc_n) if t_acc_n > 0 else None
    w_rate = (w_acc_esc / w_acc_n) if w_acc_n > 0 else None
    st.markdown("**Calm-at-extreme escalation** — how often the regime mapper escalates Calm (ACCEPTANCE) rows to Bearish when RSI≥75 AND VWAP≥+25bps (or short-side mirror).")
    cols = st.columns(3)
    cols[0].metric(
        "Today",
        f"{t_acc_esc}/{t_acc_n}" if t_acc_n > 0 else "0/0",
        delta=f"{t_rate * 100:.0f}%" if t_rate is not None else None,
    )
    cols[1].metric(
        "7-day",
        f"{w_acc_esc}/{w_acc_n}" if w_acc_n > 0 else "0/0",
        delta=f"{w_rate * 100:.0f}%" if w_rate is not None else None,
    )
    cols[2].metric(
        "Drift",
        (f"{(t_rate - w_rate) * 100:+.1f}pp" if (t_rate is not None and w_rate is not None) else "—"),
    )
    if t_acc_n > 0 and t_rate == 0:
        st.caption("Today: zero escalations. The rule is dormant — either no extreme-RSI ACCEPTANCE rows occurred, or thresholds may be too tight.")


def _phase_d_session_stats(psych_df: pd.DataFrame, ou_df: pd.DataFrame,
                           hawk_df: pd.DataFrame) -> dict:
    """Single-glance session rollup: dominant psych label, % mean-reverting
    OU reads, % herding HAWKES reads, longest label run.
    """
    out = {
        "dominant_label": "—",
        "dominant_pct": 0.0,
        "mr_pct": 0.0,
        "herd_pct": 0.0,
        "longest_run_label": "—",
        "longest_run_n": 0,
        "total_psych": len(psych_df),
        "total_ou": len(ou_df),
        "total_hawkes": len(hawk_df),
    }
    if not psych_df.empty and "label" in psych_df.columns:
        try:
            vc = psych_df["label"].value_counts()
            out["dominant_label"] = str(vc.index[0])
            out["dominant_pct"] = float(vc.iloc[0]) / max(1, len(psych_df))
            # Longest consecutive run
            labels = psych_df["label"].astype(str).tolist()
            best_run = 0; best_lbl = labels[0]; cur_run = 1; cur_lbl = labels[0]
            for l in labels[1:]:
                if l == cur_lbl:
                    cur_run += 1
                else:
                    if cur_run > best_run:
                        best_run = cur_run; best_lbl = cur_lbl
                    cur_lbl = l; cur_run = 1
            if cur_run > best_run:
                best_run = cur_run; best_lbl = cur_lbl
            out["longest_run_label"] = best_lbl
            out["longest_run_n"] = int(best_run)
        except Exception:
            pass
    if not ou_df.empty and "mr" in ou_df.columns:
        try:
            mr_bool = ou_df["mr"].astype(str) == "1"
            out["mr_pct"] = float(mr_bool.sum()) / max(1, len(ou_df))
        except Exception:
            pass
    if not hawk_df.empty and "herd" in hawk_df.columns:
        try:
            herd_bool = hawk_df["herd"].astype(str) == "1"
            out["herd_pct"] = float(herd_bool.sum()) / max(1, len(hawk_df))
        except Exception:
            pass
    return out


# ========== Agents activity tab ==========
AGENT_SPECS = [
    {
        "name": "audit_watch",
        "label": "Audit Watch",
        "cadence_min": 15,
        "log": "support_agent_audit_watch.log",
        "enable_knob": "support_agent_audit_enable",
        "interval_knob": "support_agent_audit_interval_sec",
        "offset_knob": "",
        "command": "python -m sidecar.audit_agent.run --version-dir latest",
        "report": "PRL/REPORTS/latest_auto_audit.md",
        "purpose": "Refreshes latest auto audit and improvement backlog.",
    },
    {
        "name": "daily_opportunity_miner",
        "label": "Daily Opportunity Miner",
        "cadence_min": 15,
        "log": "support_agent_daily_opportunity_miner.log",
        "enable_knob": "support_agent_daily_opportunity_enable",
        "interval_knob": "support_agent_daily_opportunity_interval_sec",
        "offset_knob": "support_agent_daily_opportunity_start_offset_sec",
        "command": "python -m sidecar.trade_quality.daily_opportunity_miner --version-dir latest",
        "report": "PRL/<BOT_VERSION>/daily_opportunity_report.md",
        "purpose": "Captures missed daily movement opportunities for ML review.",
    },
    {
        "name": "trade_log",
        "label": "Trade Log",
        "cadence_min": 30,
        "log": "support_agent_trade_log.log",
        "enable_knob": "support_agent_trade_log_enable",
        "interval_knob": "support_agent_trade_log_interval_sec",
        "offset_knob": "support_agent_trade_log_start_offset_sec",
        "command": "python -m sidecar.trade_quality.trade_log_agent --version-dir latest",
        "report": "TRADE_LOG.md",
        "purpose": "Maintains the one-line trade index and short per-trade decision-node flow for audits.",
    },
    {
        "name": "readiness_efficacy",
        "label": "Readiness Efficacy",
        "cadence_min": 60,
        "log": "support_agent_readiness_efficacy.log",
        "enable_knob": "support_agent_readiness_efficacy_enable",
        "interval_knob": "support_agent_readiness_efficacy_interval_sec",
        "offset_knob": "support_agent_readiness_efficacy_start_offset_sec",
        "command": "python -m sidecar.trade_quality.readiness_efficacy --version-dir latest",
        "report": "PRL/REPORTS/latest_trade_readiness_efficacy.md",
        "purpose": "Joins the readiness LOG vs opp-miner missed windows + actual trades; validates the Live Desk bar and surfaces the dominant bottleneck on missed money.",
    },
    {
        "name": "psych2_positioning",
        "label": "Psych2 Positioning (behavioral)",
        "cadence_min": 10,
        "log": "support_agent_psych2_positioning.log",
        "enable_knob": "support_agent_psych2_positioning_enable",
        "interval_knob": "support_agent_psych2_positioning_interval_sec",
        "offset_knob": "support_agent_psych2_positioning_start_offset_sec",
        "command": "python -m sidecar.market_psychology.positioning",
        "report": "P5/psych2_positioning_latest.json",
        "purpose": "PSY2-1 behavioral crowd-state: collects funding rate / open interest / long-short ratio (free keyless exchange APIs) into a shadow cache. No live decision use yet.",
    },
    {
        "name": "psych2_index",
        "label": "Psych2 BSI (crowd regime)",
        "cadence_min": 10,
        "log": "support_agent_psych2_index.log",
        "enable_knob": "support_agent_psych2_index_enable",
        "interval_knob": "support_agent_psych2_index_interval_sec",
        "offset_knob": "support_agent_psych2_index_start_offset_sec",
        "command": "python -m sidecar.market_psychology.behavioral_index",
        "report": "P5/psych2_bsi_latest.json",
        "purpose": "PSY2-3/4 Behavioral Sentiment Index: z-scores positioning + attention into a crowd-mood composite + regime/extremity (contrarian at extremes). Shadow cache; no live decision use until PSY2-5 proves forward skill.",
    },
    {
        "name": "agent_meeting",
        "label": "Agent Meeting",
        "cadence_min": 60,
        "log": "support_agent_agent_meeting.log",
        "enable_knob": "support_agent_agent_meeting_enable",
        "interval_knob": "support_agent_agent_meeting_interval_sec",
        "offset_knob": "support_agent_agent_meeting_start_offset_sec",
        "command": "python -m sidecar.trade_quality.agent_meeting --version-dir latest",
        "report": "PRL/REPORTS/latest_agent_meeting.md",
        "purpose": "Reviews support-agent attendance, lag, output freshness, and staffing recommendations for the supervisor.",
    },
    {
        "name": "opportunity_chair",
        "label": "Opportunity Chair",
        "cadence_min": 360,
        "log": "support_agent_opportunity_chair.log",
        "enable_knob": "support_agent_opportunity_chair_enable",
        "interval_knob": "support_agent_opportunity_chair_interval_sec",
        "offset_knob": "support_agent_opportunity_chair_start_offset_sec",
        "command": "python -m sidecar.trade_quality.opportunity_chair --version-dir latest",
        "report": "PRL/REPORTS/latest_opportunity_chair.md",
        "purpose": "Chairs the six-hour missed-opportunity meeting, assigns one owner per fix lane, and routes support agents.",
    },
    {
        "name": "brain_review_ml",
        "label": "Brain Review + ML",
        "cadence_min": 60,
        "log": "support_agent_brain_review_ml.log",
        "enable_knob": "support_agent_brain_review_enable",
        "interval_knob": "support_agent_brain_review_interval_sec",
        "offset_knob": "support_agent_brain_review_start_offset_sec",
        "extra_knobs": ["support_agent_brain_review_write_model_enable"],
        "command": "python -m sidecar.trade_quality.run_brain_review --version-dir latest --ml-combine-archive --target reject",
        "report": "PRL/<BOT_VERSION>/brain_review_run_<DATE>_<BOT_VERSION>.md",
        "purpose": "Builds brain telemetry, veto review, shadow scores, and ML archive inputs.",
    },
    {
        "name": "deep_improvement_cycle",
        "label": "Deep Improvement Cycle",
        "cadence_min": 180,
        "log": "support_agent_deep_improvement_cycle.log",
        "enable_knob": "support_agent_deep_cycle_enable",
        "interval_knob": "support_agent_deep_cycle_interval_sec",
        "offset_knob": "support_agent_deep_cycle_start_offset_sec",
        "command": "python -m sidecar.audit_agent.run --version-dir latest --deep-cycle --safe-fix",
        "report": "PRL/REPORTS/fix_work_orders/*.md",
        "purpose": "Runs deeper offline audit cycle and creates fix work orders.",
    },
    {
        "name": "hygiene_curator",
        "label": "Hygiene Curator",
        "cadence_min": 360,
        "log": "support_agent_hygiene_curator.log",
        "enable_knob": "support_agent_hygiene_curator_enable",
        "interval_knob": "support_agent_hygiene_curator_interval_sec",
        "offset_knob": "support_agent_hygiene_curator_start_offset_sec",
        "extra_knobs": [
            "support_agent_hygiene_apply_archive_enable",
            "support_agent_hygiene_ml_pack_snapshots_enable",
            "support_agent_hygiene_delete_enable",
        ],
        "command": "python -m sidecar.hygiene_agent.run --version-dir latest",
        "report": "PRL/REPORTS/latest_hygiene_curator_report.md",
        "purpose": "Indexes ML inputs, writes archive candidates, rotates oversized logs, and packs old dated ML snapshots when enabled.",
    },
    {
        "name": "ps_health_monitor",
        "label": "PS Health Monitor",
        "cadence_min": 30,
        "log": "support_agent_ps_health_monitor.log",
        "enable_knob": "support_agent_ps_health_monitor_enable",
        "interval_knob": "support_agent_ps_health_monitor_interval_sec",
        "offset_knob": "support_agent_ps_health_monitor_start_offset_sec",
        "command": "python -m sidecar.trade_quality.ps_health_monitor --version-dir latest --auto-apply",
        "report": "PRL/REPORTS/latest_ps_health_monitor.md",
        "purpose": "Watches win rate, SIDECAR_EXIT ratio, per-cell loss streaks, opp-miner capture, and plumbing tokens. Writes PRL/REPORTS/latest_ps_health_alerts.md only when alerts fire.",
    },
    {
        "name": "ml_feed_integrity_guard",
        "label": "ML Feed Integrity Guard",
        "cadence_min": 30,
        "log": "support_agent_ml_feed_integrity_guard.log",
        "enable_knob": "support_agent_ml_feed_guard_enable",
        "interval_knob": "support_agent_ml_feed_guard_interval_sec",
        "offset_knob": "support_agent_ml_feed_guard_start_offset_sec",
        "command": "python -m sidecar.trade_quality.ml_feed_integrity_guard --version-dir latest",
        "report": "PRL/REPORTS/latest_ml_feed_integrity_guard.md",
        "purpose": "Separates central ML consumer/training feeds from version-local snapshots so a fresh version can't look like training-data loss. Report-only.",
    },
    {
        "name": "sprint_report_card",
        "label": "Sprint Report Card",
        "cadence_min": 60,
        "log": "support_agent_sprint_report_card.log",
        "enable_knob": "support_agent_sprint_report_card_enable",
        "interval_knob": "support_agent_sprint_report_card_interval_sec",
        "offset_knob": "support_agent_sprint_report_card_start_offset_sec",
        "command": "python -m sidecar.trade_quality.sprint_report_card --version-dir latest",
        "report": "PRL/REPORTS/latest_sprint_report_card.md",
        "purpose": "Grades the trailing 24h sprint versus baseline and separates quiet-gate behavior from silent-bot failure.",
    },
    {
        "name": "orch_v2_eval",
        "label": "ORCH V2 Evaluator (OR03)",
        "cadence_min": 60,
        "log": "support_agent_orch_v2_eval.log",
        "enable_knob": "support_agent_orch_v2_eval_enable",
        "interval_knob": "support_agent_orch_v2_eval_interval_sec",
        "offset_knob": "support_agent_orch_v2_eval_start_offset_sec",
        "command": "python -m sidecar.trade_quality.orch_v2_eval",
        "report": "PRL/REPORTS/latest_orch_v2_eval.md",
        "purpose": "Scores the V8 ORCH V2 ranker on the pooled ledger with its own EV math (per-cell expected value). Writes PRL/REPORTS/latest_orch_v2_eval.md.",
    },
    {
        "name": "orch_v2_secretary",
        "label": "ORCH V2 Secretary",
        "cadence_min": 10,
        "log": "support_agent_orch_v2_secretary.log",
        "enable_knob": "support_agent_orch_v2_secretary_enable",
        "interval_knob": "support_agent_orch_v2_secretary_interval_sec",
        "offset_knob": "support_agent_orch_v2_secretary_start_offset_sec",
        "command": "python -m sidecar.trade_quality.orch_v2_secretary",
        "report": "PRL/REPORTS/latest_orch_v2_secretary.md",
        "purpose": "Chief-of-staff for ORCH V2: wiring/knob coherence, expert-input freshness, workload signals, missed-move attribution (opp_miner x ORCH V2), narrow hygiene. Writes PRL/REPORTS/latest_orch_v2_secretary.md.",
    },
]

_AGENT_START_RE = re.compile(r"^===\s+(.+?)\s+START\s+([A-Za-z0-9_]+)\s+===")
_AGENT_DONE_RE = re.compile(
    r"^===\s+(.+?)\s+DONE\s+([A-Za-z0-9_]+)\s+rc=([-\d]+)\s+timeout=([01])\s+==="
)
_ARTIFACT_RE = re.compile(r"^([A-Z0-9_]+)\s+(.+)$")


def _ts_utc(value):
    try:
        ts = pd.to_datetime(value, utc=True, errors="coerce")
        if pd.isna(ts):
            return None
        return ts
    except Exception:
        return None


def _fmt_age(seconds) -> str:
    if seconds is None or pd.isna(seconds):
        return "-"
    seconds = max(0.0, float(seconds))
    if seconds < 90:
        return f"{seconds:.0f}s"
    minutes = seconds / 60.0
    if minutes < 90:
        return f"{minutes:.0f}m"
    hours = minutes / 60.0
    if hours < 48:
        return f"{hours:.1f}h"
    return f"{hours / 24.0:.1f}d"


def _agent_cfg():
    try:
        import config as _config_mod
        return _config_mod.CFG
    except Exception:
        return None


def _agent_cfg_value(cfg, name: str, default=None):
    if not cfg or not name:
        return default
    try:
        return getattr(cfg, name, default)
    except Exception:
        return default


def _agent_bool_text(value) -> str:
    if value is None or pd.isna(value):
        return "-"
    return "ON" if bool(value) else "OFF"


def _fmt_minutes(value) -> str:
    if value is None or pd.isna(value):
        return "-"
    try:
        return f"{float(value):.0f}m"
    except Exception:
        return "-"


def _fmt_extra_knobs(cfg, names: list[str] | tuple[str, ...] | None) -> str:
    if not names:
        return ""
    out = []
    for name in names:
        value = _agent_cfg_value(cfg, str(name), None)
        if isinstance(value, bool):
            out.append(f"{name}={_agent_bool_text(value)}")
        elif value is None:
            out.append(f"{name}=-")
        else:
            out.append(f"{name}={value}")
    return ", ".join(out)


def _rel_path(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except Exception:
        return str(path)


def _parse_support_agent_log(path: Path, expected_name: str) -> list[dict]:
    runs = []
    current = None
    if not path.exists():
        return runs
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception:
        return runs
    for line in lines:
        start = _AGENT_START_RE.match(line.strip())
        if start:
            if current is not None:
                runs.append(current)
            current = {
                "agent": start.group(2),
                "start_ts": _ts_utc(start.group(1)),
                "done_ts": None,
                "rc": None,
                "timeout": None,
                "duration_s": None,
                "artifacts": [],
                "artifact_count": 0,
                "log": _rel_path(path),
            }
            continue
        done = _AGENT_DONE_RE.match(line.strip())
        if done:
            name = done.group(2)
            if current is None or current.get("agent") != name:
                current = {
                    "agent": name,
                    "start_ts": None,
                    "done_ts": None,
                    "rc": None,
                    "timeout": None,
                    "duration_s": None,
                    "artifacts": [],
                    "artifact_count": 0,
                    "log": _rel_path(path),
                }
            current["done_ts"] = _ts_utc(done.group(1))
            try:
                current["rc"] = int(done.group(3))
            except Exception:
                current["rc"] = None
            current["timeout"] = done.group(4) == "1"
            if current.get("start_ts") is not None and current.get("done_ts") is not None:
                current["duration_s"] = (
                    current["done_ts"] - current["start_ts"]
                ).total_seconds()
            current["artifact_count"] = len(current.get("artifacts") or [])
            runs.append(current)
            current = None
            continue
        if current is not None:
            artifact = _ARTIFACT_RE.match(line.strip())
            if artifact and "/" in artifact.group(2):
                current.setdefault("artifacts", []).append(
                    {"kind": artifact.group(1), "path": artifact.group(2).strip()}
                )
    if current is not None and current.get("agent") == expected_name:
        current["artifact_count"] = len(current.get("artifacts") or [])
        runs.append(current)
    return runs


def _parse_p5_refresh_log(path: Path) -> tuple[dict, list[dict]]:
    if not path.exists():
        return {}, []
    try:
        lines = [line.strip() for line in path.read_text(encoding="utf-8", errors="replace").splitlines()]
    except Exception:
        return {}, []
    wrote = [line for line in lines if line.startswith("WROTE ")]
    rows = []
    for line in wrote[-25:]:
        parts = line.split(" ", 2)
        rows.append({
            "agent": "p5_dashboard_refresh",
            "target": parts[1] if len(parts) > 1 else "-",
            "detail": (parts[2] if len(parts) > 2 else "")[:240],
        })
    last_ts = None
    try:
        last_ts = pd.Timestamp.fromtimestamp(path.stat().st_mtime, tz="UTC")
    except Exception:
        pass
    return {"runs": len(wrote), "last_done_utc": last_ts, "log": _rel_path(path)}, rows


@st.cache_data(ttl=20, show_spinner=False)
def load_agent_activity_snapshot() -> dict:
    now = pd.Timestamp.now(tz="UTC")
    cfg = _agent_cfg()
    # [2026-05-17 AUDIT FIX] Local-TZ day boundary so "today" matches what the
    # operator means by today. Previously now.date() (UTC) made "today" start
    # at 5pm PDT the prior day for a PST operator.
    local_now = now.tz_convert(TZ)
    local_today_start = local_now.normalize()  # 00:00 local
    local_today_start_utc = local_today_start.tz_convert("UTC")
    seconds_into_local_day = max(1.0, (local_now - local_today_start).total_seconds())
    rolling_24h_cutoff = now - pd.Timedelta(hours=24)
    summaries = []
    all_runs = []
    artifact_rows = []
    for spec in AGENT_SPECS:
        enable_knob = str(spec.get("enable_knob") or "")
        interval_knob = str(spec.get("interval_knob") or "")
        offset_knob = str(spec.get("offset_knob") or "")
        enabled_value = _agent_cfg_value(cfg, enable_knob, True if enable_knob else None)
        interval_sec_value = _agent_cfg_value(cfg, interval_knob, None)
        offset_sec_value = _agent_cfg_value(cfg, offset_knob, None)
        try:
            cadence_min = (
                float(interval_sec_value) / 60.0
                if interval_sec_value is not None
                else float(spec.get("cadence_min") or 0)
            )
        except Exception:
            cadence_min = float(spec.get("cadence_min") or 0)
        try:
            first_delay_sec = float(_agent_cfg_value(cfg, "support_agent_start_delay_sec", 0.0) or 0.0)
            if offset_sec_value is not None:
                first_delay_sec += float(offset_sec_value or 0.0)
        except Exception:
            first_delay_sec = None

        log_path = RUN_LOGS / spec["log"]
        runs = _parse_support_agent_log(log_path, spec["name"])
        completed = [r for r in runs if r.get("done_ts") is not None]
        last = completed[-1] if completed else (runs[-1] if runs else {})
        last_done = last.get("done_ts")
        last_start = last.get("start_ts")
        is_running = last_start is not None and (last_done is None or last_start > last_done)
        failures = sum(1 for r in completed if r.get("rc") not in (0, None) or r.get("timeout"))
        successes = sum(1 for r in completed if r.get("rc") == 0 and not r.get("timeout"))
        # [2026-05-17 AUDIT FIX] Today = local-TZ day, not UTC day.
        today_completed = [
            r for r in completed
            if r.get("done_ts") is not None and r["done_ts"] >= local_today_start_utc
        ]
        today_runs = len(today_completed)
        today_artifacts = sum(int(r.get("artifact_count") or 0) for r in today_completed)
        # [2026-05-17 AUDIT FIX] Expected runs today = elapsed local hours × (60 / cadence_min).
        # Caps at the per-cadence ceiling so an agent with cadence_min=15 never
        # shows expected > 96. Provides operator-meaningful "are we on pace?" ratio.
        # `expected_today` (informational) = nominal runs since local midnight.
        expected_today = (seconds_into_local_day / 60.0) / cadence_min if cadence_min > 0 else None
        # [2026-05-31 FIX] PACE = SCHEDULE ADHERENCE, not a since-midnight ratio.
        # The old metric (today_runs / expected_since_midnight) pinned EVERY
        # agent to the 150% cap in the first hours of the local day and right
        # after a restart: expected_since_midnight is ~0 that early (e.g. 0.07
        # for a 6h agent at 00:25), and the startup burst makes today_runs a few,
        # so the ratio explodes. Schedule adherence answers the real question —
        # "is this agent running on time?" — as cadence / age_since_last_run,
        # capped at 1.0. 100% = ran within the last cadence (on schedule); it
        # falls below 100% as the agent becomes overdue (50% = 2 cadences late,
        # 33% = 3 cadences late ≈ the STALE threshold). Independent of wall-clock
        # time-of-day and unaffected by restart bursts.
        if cadence_min <= 0:
            pace_pct = None
        elif is_running:
            pace_pct = 1.0
        elif last_done is not None:
            _age_min = max(0.0, (now - last_done).total_seconds() / 60.0)
            pace_pct = min(1.0, cadence_min / max(_age_min, cadence_min * 0.01))
        else:
            pace_pct = None
        # [2026-05-17 AUDIT FIX] Rolling 24h success rate — catches fresh
        # regressions even when lifetime rate is high.
        rolling_runs = [r for r in completed if r.get("done_ts") is not None and r["done_ts"] >= rolling_24h_cutoff]
        rolling_n = len(rolling_runs)
        rolling_ok = sum(1 for r in rolling_runs if r.get("rc") == 0 and not r.get("timeout"))
        rolling_success_rate = (rolling_ok / rolling_n) if rolling_n > 0 else None
        age_s = (now - last_done).total_seconds() if last_done is not None else None
        next_due_utc = None
        due_in_s = None
        if last_done is not None and cadence_min > 0:
            next_due_utc = last_done + pd.Timedelta(minutes=cadence_min)
            due_in_s = (next_due_utc - now).total_seconds()
        # [2026-05-17 AUDIT FIX] Tighter stale threshold. Was max(90min, 2.5x cadence) —
        # too generous for fast agents (15-min cadence stayed ACTIVE for 90min
        # even though it had missed 5 cycles). Now max(45min, 3x cadence).
        stale_after_s = max(45 * 60, cadence_min * 60.0 * 3.0)
        if not runs:
            health = "NO LOG"
            cls = "grey"
        elif is_running:
            health = "RUNNING"
            cls = "green"
        elif completed and (completed[-1].get("rc") not in (0, None) or completed[-1].get("timeout")):
            health = "ERROR"
            cls = "red"
        elif age_s is not None and age_s <= stale_after_s:
            health = "ACTIVE"
            cls = "green"
        else:
            health = "STALE"
            cls = "grey"
        durations = [float(r["duration_s"]) for r in completed if r.get("duration_s") is not None]
        avg_duration = sum(durations) / len(durations) if durations else None
        # [2026-05-17 AUDIT FIX] Latency p95 — surfaces rare slow runs that
        # avg hides. Falls back to None when <5 samples (statistically weak).
        p95_duration = None
        if len(durations) >= 5:
            ds_sorted = sorted(durations)
            idx = int(round(0.95 * (len(ds_sorted) - 1)))
            p95_duration = ds_sorted[idx]
        artifacts_total = sum(int(r.get("artifact_count") or 0) for r in completed)
        summaries.append({
            "agent": spec["label"],
            "key": spec["name"],
            "health": health,
            "pill_cls": cls,
            "runs": len(completed),
            "runs_today": today_runs,
            "expected_today": expected_today,
            "pace_pct": pace_pct,
            "successes": successes,
            "failures": failures,
            "success_rate": successes / max(1, len(completed)),
            "rolling_24h_n": rolling_n,
            "rolling_24h_success_rate": rolling_success_rate,
            "enabled": enabled_value if enable_knob else None,
            "enable_knob": enable_knob,
            "interval_knob": interval_knob,
            "offset_knob": offset_knob,
            "cadence_min": cadence_min,
            "cfg_cadence_min": cadence_min if cadence_min > 0 else None,
            "first_due_min": first_delay_sec / 60.0 if first_delay_sec is not None else None,
            "extra_knobs": _fmt_extra_knobs(cfg, spec.get("extra_knobs")),
            "command": spec.get("command", ""),
            "report": spec.get("report", ""),
            "last_done_utc": last_done,
            "last_done_local": last_done.tz_convert(TZ).strftime("%m-%d %H:%M:%S") if last_done is not None else "-",
            "next_due_local": next_due_utc.tz_convert(TZ).strftime("%m-%d %H:%M:%S") if next_due_utc is not None else "-",
            "due_in_s": due_in_s,
            "due_in": "due" if due_in_s is not None and due_in_s <= 0 else _fmt_age(due_in_s),
            "age_s": age_s,
            "age": _fmt_age(age_s),
            "avg_duration_s": avg_duration,
            "p95_duration_s": p95_duration,
            # [2026-05-17 AUDIT FIX] artifacts column on the table now shows
            # TODAY's artifacts (operator-meaningful, changes day-to-day).
            # artifacts_total kept for the cumulative metric tile.
            "artifacts": today_artifacts,
            "artifacts_total": artifacts_total,
            "purpose": spec["purpose"],
            "log": _rel_path(log_path),
        })
        for r in completed:
            row = dict(r)
            row["agent_label"] = spec["label"]
            all_runs.append(row)
            for art in r.get("artifacts") or []:
                artifact_rows.append({
                    "agent": spec["label"],
                    "kind": art.get("kind"),
                    "path": art.get("path"),
                    "run_done": r.get("done_ts"),
                })

    p5_summary, p5_rows = _parse_p5_refresh_log(RUN_LOGS / "p5_dashboard_refresh.log")
    if p5_summary:
        last_done = p5_summary.get("last_done_utc")
        age_s = (now - last_done).total_seconds() if last_done is not None else None
        is_active = age_s is not None and age_s <= 20 * 60
        summaries.append({
            "agent": "P5 Dashboard Refresh",
            "key": "p5_dashboard_refresh",
            "health": "ACTIVE" if is_active else "STALE",
            "pill_cls": "green" if is_active else "grey",
            "runs": int(p5_summary.get("runs") or 0),
            "runs_today": None,
            "expected_today": None,
            "pace_pct": None,
            "successes": int(p5_summary.get("runs") or 0),
            "failures": 0,
            "success_rate": 1.0,
            "rolling_24h_n": None,
            "rolling_24h_success_rate": None,
            "enabled": None,
            "enable_knob": "",
            "interval_knob": "",
            "offset_knob": "",
            "cadence_min": None,
            "cfg_cadence_min": None,
            "first_due_min": None,
            "extra_knobs": "",
            "command": "python -m sidecar.macro_news.run_context --feeds free --version-dir <dashboard version>",
            "report": "P5/* context files",
            "last_done_utc": last_done,
            "last_done_local": last_done.tz_convert(TZ).strftime("%m-%d %H:%M:%S") if last_done is not None else "-",
            "next_due_local": "-",
            "due_in_s": None,
            "due_in": "-",
            "age_s": age_s,
            "age": _fmt_age(age_s),
            "avg_duration_s": None,
            "p95_duration_s": None,
            "artifacts": int(p5_summary.get("runs") or 0),
            "artifacts_total": int(p5_summary.get("runs") or 0),
            "purpose": "Continuously refreshes PM1.0 / macro-news context files used by the dashboard and brain evidence.",
            "log": p5_summary.get("log", "run_logs/p5_dashboard_refresh.log"),
        })

    min_ts = pd.Timestamp.min.tz_localize("UTC")
    all_runs = sorted(all_runs, key=lambda r: r.get("done_ts") or min_ts, reverse=True)
    artifact_rows = sorted(artifact_rows, key=lambda r: r.get("run_done") or min_ts, reverse=True)
    return {
        "now_utc": now,
        "summaries": summaries,
        "runs": all_runs,
        "artifacts": artifact_rows,
        "p5_rows": p5_rows,
    }


@st.cache_data(ttl=30, show_spinner=False)
def load_opportunity_workboard() -> dict:
    chair_path = PRL / "REPORTS" / "latest_opportunity_chair.csv"
    action_path = PRL / "REPORTS" / "latest_opportunity_chair_action_plan.csv"
    out = {
        "chair_path": _rel_path(chair_path),
        "action_path": _rel_path(action_path),
        "chair_age_s": None,
        "action_age_s": None,
        "rows": pd.DataFrame(),
        "actions": pd.DataFrame(),
    }
    try:
        if chair_path.exists():
            out["rows"] = pd.read_csv(chair_path)
            out["chair_age_s"] = max(0.0, time.time() - chair_path.stat().st_mtime)
    except Exception:
        out["rows"] = pd.DataFrame()
    try:
        if action_path.exists():
            out["actions"] = pd.read_csv(action_path)
            out["action_age_s"] = max(0.0, time.time() - action_path.stat().st_mtime)
    except Exception:
        out["actions"] = pd.DataFrame()
    return out


def render_opportunity_workboard() -> None:
    wb = load_opportunity_workboard()
    rows = wb.get("rows", pd.DataFrame()).copy()
    actions = wb.get("actions", pd.DataFrame()).copy()
    if rows.empty and actions.empty:
        st.info("Opportunity Chair has not produced a workboard yet.")
        return

    section(
        "Opportunity Workboard",
        "Six-hour chair output: missed-window root causes, assigned agents, and next action tasks.",
    )

    if not rows.empty and "expected_move_bps" in rows.columns:
        rows["expected_move_bps_num"] = pd.to_numeric(rows["expected_move_bps"], errors="coerce").fillna(0.0)
    else:
        rows["expected_move_bps_num"] = 0.0
    for col in ("fix_readiness", "root_class", "next_owner", "annotation_id"):
        if col not in rows.columns:
            rows[col] = ""

    task_n = int(len(actions)) if isinstance(actions, pd.DataFrame) else 0
    active_tasks = (
        int(actions["status"].astype(str).isin(["ACTIVE_NEXT", "REPLAY_QUEUE", "RESEARCH_QUEUE"]).sum())
        if task_n and "status" in actions.columns else 0
    )
    total_bps = float(rows["expected_move_bps_num"].sum()) if not rows.empty else 0.0
    next_code = int(rows["fix_readiness"].astype(str).str.startswith("NEXT_CODE_SPRINT").sum()) if not rows.empty else 0
    blockers = int(rows["fix_readiness"].astype(str).str.startswith("BLOCK").sum()) if not rows.empty else 0
    chair_age = wb.get("chair_age_s")

    c = st.columns(5)
    c[0].metric("Missed windows", f"{len(rows):,}")
    c[1].metric("Expected move", f"{total_bps:.1f} bps")
    c[2].metric("Next-code rows", f"{next_code:,}")
    c[3].metric("Blocked controls", f"{blockers:,}")
    c[4].metric("Action tasks", f"{task_n:,}", delta=f"{active_tasks} active" if active_tasks else None)
    st.caption(f"Chair report age: {_fmt_age(chair_age) if chair_age is not None else '-'} · {wb.get('chair_path')}")

    chart_cols = st.columns(2)
    with chart_cols[0]:
        chart_header("Fix-lane load", "Rows by readiness: code candidates, research queue, and blocked controls.")
        if not rows.empty:
            lane = rows.groupby("fix_readiness", dropna=False).agg(
                rows=("annotation_id", "count"),
                bps=("expected_move_bps_num", "sum"),
            ).reset_index()
            ch = alt.Chart(lane).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
                x=alt.X("bps:Q", title="missed bps"),
                y=alt.Y("fix_readiness:N", sort="-x", title=None),
                color=alt.Color(
                    "fix_readiness:N",
                    scale=alt.Scale(
                        domain=[
                            "NEXT_CODE_SPRINT_SELECTOR",
                            "NEXT_CODE_SPRINT_REPLAY",
                            "RESEARCH_QUEUE",
                            "BLOCK_LIVE_GATE_LOOSEN",
                        ],
                        range=[GREEN, GREEN_SOFT, NEUTRAL, RED],
                    ),
                    legend=None,
                ),
                tooltip=["fix_readiness:N", "rows:Q", alt.Tooltip("bps:Q", format=".1f")],
            )
            st.altair_chart(apply_chart_theme(ch, height=210), width="stretch")
        else:
            st.caption("No chair rows yet.")

    with chart_cols[1]:
        chart_header("Owner load", "Assigned missed-window ownership by agent.")
        if not rows.empty:
            owners = rows.groupby("next_owner", dropna=False).agg(
                rows=("annotation_id", "count"),
                bps=("expected_move_bps_num", "sum"),
            ).reset_index()
            ch = alt.Chart(owners).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3, color=GREEN).encode(
                x=alt.X("bps:Q", title="missed bps owned"),
                y=alt.Y("next_owner:N", sort="-x", title=None),
                tooltip=["next_owner:N", "rows:Q", alt.Tooltip("bps:Q", format=".1f")],
            )
            st.altair_chart(apply_chart_theme(ch, height=210), width="stretch")
        else:
            st.caption("No owner rows yet.")

    if not actions.empty:
        task_cols = [
            "priority", "task_id", "owner_agent", "support_agents", "status",
            "due_cadence", "source_rows", "task_title", "success_condition", "next_report",
        ]
        for col in task_cols:
            if col not in actions.columns:
                actions[col] = ""
        st.dataframe(actions[task_cols], width="stretch", hide_index=True, height=230)
    else:
        st.caption("No action-plan tasks emitted yet.")

    if not rows.empty:
        top_cols = [
            "start_iso", "timeframe_min", "expected_side", "expected_move_bps",
            "root_class", "fix_readiness", "next_owner", "next_action",
        ]
        for col in top_cols:
            if col not in rows.columns:
                rows[col] = ""
        st.caption("Top chair-assigned missed windows")
        st.dataframe(rows[top_cols].head(8), width="stretch", hide_index=True, height=260)


@st.cache_data(ttl=45, show_spinner=False)
def load_agent_hygiene_snapshot() -> tuple[pd.DataFrame, dict]:
    inventory_path = PRL / "ML_ARCHIVE" / "latest_ml_input_inventory.csv"
    archive_path = PRL / "REPORTS" / "latest_hygiene_archive_candidates.csv"
    inv = pd.DataFrame()
    stats = {
        "inventory_rows": 0,
        "inventory_size_mb": 0.0,
        "archive_candidates": 0,
        "archive_size_mb": 0.0,
        "never_touch": 0,
    }
    if inventory_path.exists():
        try:
            inv = pd.read_csv(inventory_path)
            stats["inventory_rows"] = len(inv)
            for col in ("size_bytes", "bytes"):
                if col in inv.columns:
                    stats["inventory_size_mb"] = pd.to_numeric(inv[col], errors="coerce").fillna(0).sum() / 1_000_000
                    break
        except Exception:
            inv = pd.DataFrame()
    if archive_path.exists():
        try:
            arch = pd.read_csv(archive_path)
            stats["archive_candidates"] = len(arch)
            for col in ("size_bytes", "bytes"):
                if col in arch.columns:
                    stats["archive_size_mb"] = pd.to_numeric(arch[col], errors="coerce").fillna(0).sum() / 1_000_000
                    break
            if "never_touch" in arch.columns:
                stats["never_touch"] = int((arch["never_touch"].astype(str).str.lower() == "true").sum())
            elif "decision" in arch.columns:
                stats["never_touch"] = int(arch["decision"].astype(str).str.contains("NEVER", case=False, na=False).sum())
        except Exception:
            pass
    return inv, stats


def _read_runtime_applied() -> Optional[dict]:
    """[S43 OXF-HONESTY 2026-07-02] BOT-TRUTH: read the snapshot the RUNNING
    bot process wrote at startup (`P5/runtime_applied_config.json`, written by
    main.py). This is the only honest source for "what is the bot running" —
    the dashboard's own `config.CFG` reflects the DASHBOARD process's import
    time, which diverges from the bot whenever the two restart at different
    times (the root of the 2026-07-02 "did my fee apply?" confusion).
    Returns the payload dict or None (missing/old-schema/parse error)."""
    try:
        import json as _json
        p = ROOT / "P5" / "runtime_applied_config.json"
        if not p.exists():
            return None
        data = _json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or str(data.get("schema", "")) != "runtime.applied.v1":
            return None
        return data
    except Exception:
        return None


def _pid_is_alive(pid: int) -> bool:
    """Read-only liveness check for the bot-truth startup receipt."""
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        # The process exists but this dashboard cannot signal it.
        return True
    except (ProcessLookupError, TypeError, ValueError, OSError):
        return False


def _runtime_version_for_display(
    runtime: object,
    heartbeat_version: object,
    *,
    now_ts: float | None = None,
    pid_alive=None,
) -> tuple[str, str]:
    """Resolve the Running pill from process truth, then heartbeat evidence.

    Heartbeat frames are cached and can retain the previous PRL folder briefly
    across a restart.  The runtime receipt is authoritative only while its exact
    PID still exists; a dead receipt must never pin the display forever.
    """
    fallback = str(heartbeat_version or "").strip()
    data = runtime if isinstance(runtime, dict) else {}
    version = str(data.get("bot_version") or "").strip()
    try:
        pid = int(data.get("pid", 0) or 0)
        receipt_ts = float(data.get("ts", 0.0) or 0.0)
        now = float(time.time() if now_ts is None else now_ts)
    except (TypeError, ValueError, OverflowError):
        pid = 0
        receipt_ts = 0.0
        now = 0.0
    alive_check = pid_alive or _pid_is_alive
    receipt_valid = bool(
        data.get("schema") == "runtime.applied.v1"
        and re.fullmatch(r"kucoin_bot_V\d+(?:\.\d+)*", version)
        and pid > 1
        and receipt_ts > 0.0
        and receipt_ts <= now + 300.0
        # A long-running bot remains authoritative once heartbeat and receipt
        # agree.  A mismatched receipt may override the cached pre-restart
        # heartbeat only during a bounded startup window; this also contains
        # stale-file + PID-reuse false positives.
        and (version == fallback or now - receipt_ts <= 600.0)
    )
    if receipt_valid:
        try:
            if alive_check(pid):
                return version, f"runtime receipt · live pid {pid}"
        except Exception:
            pass
    return fallback, "latest heartbeat"


def _render_fee_master_panel(cur_df: pd.DataFrame) -> None:
    """[PROFIT-FLOOR redesign 2026-06-16] Lead with ONE plain control — the
    minimum move a trade must make before the bot takes it — in the operator's own
    "0.50%" terms, with a dollar example. The expert fee-assumption / EV machinery
    (the old "Fee Master" + scalp-EV) is demoted into an Advanced expander. Wiring
    is unchanged: the floor maps to the native `min_net_edge_pct` via the proven
    min-edge override; the fee assumption maps to `effective_fee_bps_rt`. Both are
    restart-required and the banners say so.
    """
    try:
        import config as _cfg_mod
        live_cfg = _cfg_mod.CFG
        write_fee = _cfg_mod.write_operator_fee_override
        read_fee_payload = _cfg_mod.read_operator_fee_override_payload
        write_min_edge = _cfg_mod.write_operator_min_edge_override
        read_min_edge_payload = _cfg_mod.read_operator_min_edge_override_payload
        FEE_MIN = float(getattr(_cfg_mod, "_FEE_RT_MIN_BPS", 8.0))
        FEE_MAX = float(getattr(_cfg_mod, "_FEE_RT_MAX_BPS", 120.0))
    except Exception as exc:
        st.error(f"Profit-floor panel unavailable: {type(exc).__name__}: {exc}")
        return

    import math as _fmath

    # ---- BOT-TRUTH (what the RUNNING bot loaded at ITS startup) ------------
    _rt = _read_runtime_applied()

    # ---- real economics (the numbers that don't change) --------------------
    fee_rt = float(live_cfg.fee_buy + live_cfg.fee_sell) * 1e4        # real round-trip fee, bps
    adv = float(live_cfg.adverse_select_pct) * 1e4                    # adverse buffer, bps
    if _rt is not None and "min_net_edge_pct" in _rt:
        live_edge = float(_rt["min_net_edge_pct"]) * 1e4
    else:
        live_edge = float(getattr(live_cfg, "min_net_edge_pct", 0.0015) or 0.0015) * 1e4
    live_move = fee_rt + adv + live_edge                             # live required gross move, bps
    usd = float(getattr(live_cfg, "usd_per_trade", 50) or 50)
    ox07_pct = float(getattr(live_cfg, "ox07_target_pct", 0.0) or 0.0) * 100.0

    # persisted min-edge override (what applies on next restart)
    try:
        _me = read_min_edge_payload()
    except Exception:
        _me = None
    me_edge = (float(_me["min_net_edge_pct"]) * 1e4) if (_me and "min_net_edge_pct" in _me) else live_edge
    next_move = fee_rt + adv + me_edge
    floor_pending = (_me is not None) and (abs(next_move - live_move) > 0.5)

    # ========================================================================
    # 1) THE ONE CONTROL — minimum move per trade (plain language)
    # ========================================================================
    section(
        "💰 Trade profit floor — only take trades worth doing",
        "The simplest lever: the smallest price move a trade must be able to make "
        "before the bot will take it. Below this it stands aside. Set it the way you "
        "think about it — a percentage. (The expert fee / EV machinery is under "
        "Advanced at the bottom.)",
    )

    # status line
    if floor_pending:
        st.markdown(
            f"<div style='padding:14px 18px;border-radius:10px;background:rgba(230,162,60,0.14);"
            f"border:1px solid #e6a23c;margin:4px 0 10px 0;'>"
            f"<b>⏳ Saved — restart to apply.</b> You set a floor of "
            f"<b>{next_move/100:.2f}%</b>; the bot is still running <b>{live_move/100:.2f}%</b>. "
            f"Restart <code>main.py</code> to apply.</div>",
            unsafe_allow_html=True)
    else:
        st.markdown(
            f"<div style='padding:14px 18px;border-radius:10px;background:rgba(76,175,80,0.12);"
            f"border:1px solid #4caf50;margin:4px 0 10px 0;'>"
            f"<b>🟢 Active.</b> The bot will only take a trade it expects can move at least "
            f"<b>~{live_move/100:.2f}%</b> (covering a {fee_rt/100:.2f}% assumed cost — the real 0.16% fee with "
            f"KCS plus a protection buffer — and your profit).</div>",
            unsafe_allow_html=True)

    # cool segmented dial: red = fee portion, green = your profit, needle at setting
    def _floor_gauge_svg(move_bps: float, fee_bps: float, max_bps: float) -> str:
        max_bps = max(1e-9, float(max_bps))
        mv = max(0.0, min(max_bps, float(move_bps)))
        fee = max(0.0, min(mv, float(fee_bps)))
        cx, cy, R = 130.0, 130.0, 100.0

        def _pt(v: float, r: float = R):
            a = _fmath.radians(180.0 - max(0.0, min(1.0, v / max_bps)) * 180.0)
            return cx + r * _fmath.cos(a), cy - r * _fmath.sin(a)

        def _arc(v1: float, v2: float, color: str, w: float = 16.0) -> str:
            if v2 <= v1:
                return ""
            x1, y1 = _pt(v1)
            x2, y2 = _pt(v2)
            return (f"<path d='M {x1:.1f} {y1:.1f} A {R:.0f} {R:.0f} 0 0 1 {x2:.1f} {y2:.1f}' "
                    f"fill='none' stroke='{color}' stroke-width='{w:.0f}' stroke-linecap='round'/>")

        nx, ny = _pt(mv, R - 8.0)
        return (
            "<svg viewBox='0 0 260 152' width='100%' style='max-width:300px;display:block;margin:2px auto;'>"
            + _arc(0.0, max_bps, "#2b2f37")          # full track (gray)
            + _arc(0.0, fee, "#ef5350")              # fee portion (red)
            + _arc(fee, mv, "#4caf50")               # your profit (green)
            + f"<line x1='{cx:.0f}' y1='{cy:.0f}' x2='{nx:.1f}' y2='{ny:.1f}' stroke='#e8eaed' stroke-width='3'/>"
            + f"<circle cx='{cx:.0f}' cy='{cy:.0f}' r='6' fill='#e8eaed'/>"
            + f"<text x='130' y='112' fill='#e8eaed' font-size='26' font-weight='700' text-anchor='middle'>{mv/100.0:.2f}%</text>"
            + "<text x='130' y='128' fill='#8a8f99' font-size='10' text-anchor='middle'>min move</text>"
            + "<text x='24' y='148' fill='#8a8f99' font-size='10'>0%</text>"
            + f"<text x='196' y='148' fill='#8a8f99' font-size='10'>{max_bps/100.0:.1f}%</text>"
            + "</svg>"
        )

    # slider band depends on the (now-correct) fee: a move below the round-trip fee
    # can never profit, so the floor of the slider is just above break-even.
    _floor_lo = round((fee_rt + 10.0) / 100.0, 2)
    _floor_hi = 2.0
    if "profit_floor_slider" not in st.session_state:
        st.session_state["profit_floor_slider"] = max(_floor_lo, min(_floor_hi, round(next_move / 100.0, 2)))
    else:
        st.session_state["profit_floor_slider"] = max(
            _floor_lo, min(_floor_hi, float(st.session_state["profit_floor_slider"])))
    _cur_move_bps = float(st.session_state["profit_floor_slider"]) * 100.0

    col_dial, col_ctrl = st.columns([1, 1.3])
    with col_dial:
        st.markdown(_floor_gauge_svg(_cur_move_bps, fee_rt, 150.0), unsafe_allow_html=True)
        _pp_bps = max(0.0, _cur_move_bps - fee_rt)
        st.markdown(
            "<div style='text-align:center;font-size:0.8rem;margin-top:-4px;'>"
            "<span style='color:#ef5350;'>● fee ~%0.2f%%</span> &nbsp; "
            "<span style='color:#4caf50;'>● your profit ~%0.2f%%</span></div>"
            "<div style='text-align:center;font-size:0.95rem;margin-top:4px;'>"
            "≈ <b style='color:#4caf50;'>$%0.2f</b> profit on a $%0.0f trade</div>"
            % (fee_rt / 100.0, _pp_bps / 100.0, usd * _pp_bps / 1e4, usd),
            unsafe_allow_html=True,
        )

    with col_ctrl:
        move_pct = st.slider(
            "Minimum move a trade must make (%)", _floor_lo, _floor_hi, step=0.05,
            key="profit_floor_slider",
            help=f"How far price must move for the trade to be worth it. Below ~{fee_rt/100:.2f}%% "
                 "(the round-trip fee) there is no profit, so that's the floor. The green part of "
                 "the dial is your profit.",
        )
        move_bps = move_pct * 100.0
        profit_bps = max(0.0, move_bps - fee_rt)
        st.markdown(
            f"<div style='font-size:0.92rem;color:var(--ink1);margin:2px 0 2px 0;'>"
            f"A <b>{move_pct:.2f}%</b> move = ~<b>{fee_rt/100:.2f}%</b> fee + "
            f"~<b>{profit_bps/100:.2f}%</b> profit.</div>",
            unsafe_allow_html=True,
        )
        fb1, fb2 = st.columns([1.3, 1])
        with fb1:
            if st.button("💾 Save", key="floor_save", type="primary", width="stretch"):
                try:
                    _edge = max(0.0, min(100.0, move_bps - fee_rt - adv)) / 1e4
                    w = write_min_edge(_edge, note="dashboard profit floor")
                    st.success(f"Saved ~{move_pct:.2f}% floor (buffer {w['min_net_edge_pct']*1e4:.0f}bps). "
                               "Restart to apply.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Save failed: {type(exc).__name__}: {exc}")
        with fb2:
            if st.button("↩︎ Reset", key="floor_reset", width="stretch"):
                try:
                    write_min_edge(0.0015, note="reset to default")
                    st.session_state["profit_floor_slider"] = round((fee_rt + adv + 15.0) / 100.0, 2)
                    st.success("Reset to default (~0.45%). Restart to apply.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Reset failed: {type(exc).__name__}: {exc}")

    # [S190b] The KCS wallet that pays the fees at 20% off (the bot checks it hourly).
    try:
        _kw = cur_df[cur_df["code"] == "KCS_FEE_WALLET"] if (cur_df is not None and not cur_df.empty
                                                              and "code" in cur_df.columns) else None
        if _kw is not None and not _kw.empty:
            _kd = str(_kw.iloc[-1].get("detail") or "")
            _kcs = next((t.split("=", 1)[1] for t in _kd.split() if t.startswith("kcs=")), "?")
            if "active=1" in _kd:
                st.caption(f"🪙 KCS pays your fees at 20% off — wallet {_kcs} KCS. Keep it topped up: "
                           "without KCS the fee goes back to 0.20% a round trip.")
            else:
                st.warning(f"🪙 KCS wallet low ({_kcs} KCS): fees are back to the full 0.20% a round trip. "
                           "Top up KCS in your KuCoin spot (trade) account.")
    except Exception:
        pass

    _note = (f"Heads-up: the bot already aims for ~{ox07_pct:.0f}% on real moves and only trades in "
             "volatile conditions, so this floor is a guardrail more than a daily limiter. "
             "Restart-required (the bot reads it at startup).")
    st.caption(_note)

    # ========================================================================
    # 2) ADVANCED — the fee assumption + EV machinery (expert only)
    # ========================================================================
    with st.expander("⚙️ Advanced — fee assumption & EV machinery (expert only)", expanded=False):
        st.caption(
            "This sets the fee the bot ASSUMES in its EV math (the EV objective, the "
            "act-floor, and Kelly). Your REAL round-trip cost is 16 bps while KCS pays the "
            "fee: KuCoin charges 0.1%/side in USDT, refunds it and takes KCS at 20% off "
            "(8 bps/side, ledger-verified 2026-10-01). Without KCS it is 20 bps. You chose "
            "to keep this dial at 30 for protection (real 16 + a 14 bps buffer). Raising it "
            "makes the bot pickier; setting it below 30 removes that protection. "
            "Restart-required: the bot reads it once at startup.")

        # [S43] BOT-TRUTH: the running bot's loaded fee (from the startup
        # snapshot). Falls back to this dashboard process's own config copy
        # (labeled as such) when the snapshot doesn't exist yet.
        if _rt is not None and "effective_fee_bps_rt" in _rt:
            live_fee = float(_rt["effective_fee_bps_rt"])
            _fee_src_is_bot_truth = True
        else:
            live_fee = float(getattr(live_cfg, "effective_fee_bps_rt", 30.0))
            _fee_src_is_bot_truth = False
        act_floor = float(getattr(live_cfg, "ev_brain_act_floor_bps", -40.0))
        reach_per_side_bps = float(getattr(live_cfg, "fee_buy", 0) or 0) * 1e4
        try:
            fpay = read_fee_payload()
        except Exception:
            fpay = None
        persisted = float(fpay["effective_fee_bps_rt"]) if (fpay and "effective_fee_bps_rt" in fpay) else None
        fee_next = persisted if persisted is not None else live_fee
        fee_pending = (persisted is not None) and (abs(persisted - live_fee) > 1e-9)

        def _fee_gauge_svg(set_fee: float, live_v: float) -> str:
            span = max(1e-9, FEE_MAX - FEE_MIN)

            def _ang(v: float) -> float:
                fr = max(0.0, min(1.0, (float(v) - FEE_MIN) / span))
                return _fmath.radians(180.0 - fr * 180.0)

            cx, cy, r = 130.0, 130.0, 100.0
            a = _ang(set_fee)
            nx = cx + (r - 8.0) * _fmath.cos(a)
            ny = cy - (r - 8.0) * _fmath.sin(a)
            fr = (float(set_fee) - FEE_MIN) / span
            ncol = "#54a24b" if fr < 0.33 else ("#e6a23c" if fr < 0.60 else "#e45756")
            return (
                "<svg viewBox='0 0 260 152' width='100%' style='max-width:280px;display:block;margin:4px auto;'>"
                "<path d='M 30 130 A 100 100 0 0 1 230 130' fill='none' stroke='#33373f' "
                "stroke-width='16' stroke-linecap='round'/>"
                f"<line x1='{cx:.1f}' y1='{cy:.1f}' x2='{nx:.1f}' y2='{ny:.1f}' stroke='{ncol}' stroke-width='4'/>"
                f"<circle cx='{cx:.0f}' cy='{cy:.0f}' r='7' fill='{ncol}'/>"
                f"<text x='22' y='148' fill='#8a8f99' font-size='10'>{FEE_MIN:.0f}</text>"
                f"<text x='200' y='148' fill='#8a8f99' font-size='10'>{FEE_MAX:.0f}</text>"
                f"<text x='130' y='118' fill='#e8eaed' font-size='22' font-weight='700' text-anchor='middle'>{set_fee:.0f}</text>"
                "<text x='130' y='134' fill='#8a8f99' font-size='9' text-anchor='middle'>bps RT</text>"
                "</svg>"
            )

        # [S43] Always-visible truth line: saved file vs the RUNNING bot.
        if _fee_src_is_bot_truth:
            try:
                from datetime import datetime as _dtf
                _bot_started = _dtf.fromtimestamp(float(_rt.get("ts", 0.0))).strftime("%b %d %H:%M")
            except Exception:
                _bot_started = "?"
            _run_lbl = f"bot loaded <b>{live_fee:.0f} bps</b> at startup ({_bot_started})"
        else:
            _run_lbl = (f"no bot startup snapshot yet — dashboard's own copy says "
                        f"<b>{live_fee:.0f} bps</b> (restart the bot once to get bot-truth)")
        st.markdown(
            f"<div style='font-size:0.85rem;color:var(--ink2);margin:2px 0 6px 0;'>"
            f"Saved file: <b>{fee_next:.0f} bps</b> · Running: {_run_lbl}</div>",
            unsafe_allow_html=True)
        if fee_pending:
            st.info(f"⏳ Pending {fee_next:.0f} bps (bot running {live_fee:.0f}); restart to apply.")
        cda, cdb = st.columns([1, 1.25])
        with cda:
            st.markdown(_fee_gauge_svg(fee_next, live_fee), unsafe_allow_html=True)
        with cdb:
            if "fee_master_slider" not in st.session_state:
                st.session_state["fee_master_slider"] = int(round(fee_next))
            new_fee = st.slider("Assumed decision fee (round-trip bps)", int(FEE_MIN), int(FEE_MAX),
                                step=1, key="fee_master_slider",
                                help="30 = protected model cost (real 16bps RT with the KCS discount + a 14bps "
                                     "protection buffer) · higher = extra selectivity. Drives EV/act-floor/Kelly "
                                     "only (decoupled from TP-reach).")
            ca, cb = st.columns(2)
            with ca:
                if st.button("💾 Save fee", key="fee_master_save", width="stretch"):
                    try:
                        write_fee(float(new_fee), note="dashboard advanced fee")
                        st.success(f"Saved {new_fee:.0f} bps. Restart to apply.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Save failed: {type(exc).__name__}: {exc}")
            with cb:
                # [S43 P0 FIX 2026-07-02 → corrected 2026-07-10] Reset target is 30 —
                # the model cost: real 20bps RT (KuCoin /api/v1/trade-fees 2026-07-10,
                # 0.001/side maker=taker) + a 10bps slippage/borrow buffer. Supersedes
                # the old "Reset 40" (the disproven 0.20%/side figure). Assumptions
                # BELOW 30 remain banned (they underprice the real cost).
                # [S190b] KCS pays the fee at 20% off: real 16 bps RT; the operator keeps 30 for protection.
                if st.button("↩︎ Reset 30 (protected cost)", key="fee_master_reset", width="stretch"):
                    try:
                        write_fee(30.0, note="reset to protected model cost (real 16 with KCS + 14 buffer)")
                        st.session_state["fee_master_slider"] = 30
                        st.success("Reset to 30 (real 16 with KCS + 14 protection buffer). Restart to apply.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Reset failed: {type(exc).__name__}: {exc}")

        # EV-vs-fee chart (scalp EV across the band) — expert context
        def _scalp_ev(rt: float) -> float:
            p_win, e = 0.40, 33.0
            return p_win * e - (1.0 - p_win) * e - rt
        try:
            xs = list(range(int(FEE_MIN), int(FEE_MAX) + 1, 2))
            chart_df = pd.DataFrame({"fee_rt_bps": xs, "scalp_ev_bps": [_scalp_ev(x) for x in xs]})
            line = alt.Chart(chart_df).mark_line(color="#e45756").encode(
                x=alt.X("fee_rt_bps:Q", title="assumed fee (round-trip bps)"),
                y=alt.Y("scalp_ev_bps:Q", title="representative scalp EV (bps)"))
            floor_rule = alt.Chart(pd.DataFrame({"y": [act_floor]})).mark_rule(
                color="#54a24b", strokeDash=[6, 4]).encode(y="y:Q")
            cur_rule = alt.Chart(pd.DataFrame({"x": [float(new_fee)]})).mark_rule(
                color="#4c78a8", strokeDash=[2, 2]).encode(x="x:Q")
            st.altair_chart(apply_chart_theme(line + floor_rule + cur_rule, height=170),
                            width="stretch")
            st.caption("Red = representative scalp EV at each assumed fee; green dashed = act-floor; "
                       "blue dashed = your assumed fee. Higher assumed fee → scalps floored → bot pickier.")
        except Exception:
            pass

    st.divider()


def render_x_factor_tab(vdir: Path, cur_df: pd.DataFrame) -> None:
    """[XF-2 2026-05-18] Operator X-Factor input + live preview.

    The operator manually sets discretionary weights on three signal axes
    (Fundamental / Technical / Psychology). The bot's orchestrator score
    receives a bounded, signed adjustment built from those weights and
    the existing PM1.0/MiroFish/regime cache slots — design + scientific
    formula in `PRL/REPORTS/fix_work_orders/2026-05-18_operator_x_factor_sprint_plan.md`.

    WRITES `P5/operator_x_factor_latest.json` when the operator clicks Save.
    This is the one dashboard-side write exception, mirroring the P5
    sidecar pattern. The bot reads the file via the phase_d cache loop and
    only acts on it when `oxf_orch_influence_enable=True`.
    """
    import sys as _sys
    if str(ROOT) not in _sys.path:
        _sys.path.insert(0, str(ROOT))

    # [V8.7.x 2026-06-09] Operator Control Center framing. The FEE MASTER panel
    # renders FIRST and is INDEPENDENT of the OXF sidecar (so the fee controller
    # works even if the OXF package fails to import). New knobs are kept SEPARATE
    # from the OXF weighting function below.
    section(
        "⚙️ Operator Control Center",
        "Your hand on the wheel: the FEE MASTER (single control for every fee "
        "surface) sits up top, the OXF discretionary F/T/P weighting below it, and "
        "the live shadow-influence stats at the bottom. The fee control and the OXF "
        "weights write to separate files and are independent.",
    )
    _render_fee_master_panel(cur_df)

    # [STALE-CLASS FIX 2026-05-18] Streamlit's hot-reload watches the script
    # file but not always its dependencies. When `sidecar/operator_x_factor/
    # calculator.py` gains a new dataclass field (e.g. `live_enabled`),
    # Streamlit's cached `sys.modules` entry can hold the OLD class. The
    # dashboard then constructs `OperatorWeights(live_enabled=...)` against
    # the stale class and TypeErrors. Force-reload the sidecar modules at
    # tab entry so we always get the freshest class. Best-effort: a failure
    # here doesn't abort the tab.
    try:
        import importlib as _il
        for _mod_name in (
            "sidecar.operator_x_factor.calculator",
            "sidecar.operator_x_factor.persistence",
            "sidecar.operator_x_factor",
        ):
            if _mod_name in _sys.modules:
                try:
                    _il.reload(_sys.modules[_mod_name])
                except Exception:
                    pass
    except Exception:
        pass

    try:
        from sidecar.operator_x_factor.calculator import (
            DEFAULT_MAX_INFLUENCE,
            DEFAULT_TAU,
            DEFAULT_W_F,
            DEFAULT_W_P,
            DEFAULT_W_T,
            OperatorWeights,
            compute_influence,
            softmax_weights,
        )
        from sidecar.operator_x_factor.persistence import (
            DEFAULT_OXF_JSON_PATH,
            load_operator_weights,
            write_operator_weights,
        )
    except Exception as exc:
        st.error(f"X-Factor sidecar unavailable: {type(exc).__name__}: {exc}")
        return

    # [STALE-CLASS FIX 2026-05-18] Detect a stale OperatorWeights class
    # (missing the live_enabled field). When detected, surface a banner
    # and use direct-JSON write to bypass the constructor.
    import dataclasses as _dc
    try:
        _ow_fields = {f.name for f in _dc.fields(OperatorWeights)}
    except Exception:
        _ow_fields = set()
    _stale_class = "live_enabled" not in _ow_fields
    if _stale_class:
        st.warning(
            "⚠️ Streamlit's module cache holds a stale `OperatorWeights` class "
            "(missing `live_enabled` field). The Save/Apply Toggle buttons will use "
            "a direct JSON write to bypass this. **Restart Streamlit** to get the "
            "fresh class loaded and re-enable full functionality."
        )

    def _direct_write_oxf_json(payload: dict):
        """[STALE-CLASS FIX] Atomic JSON write that does NOT use OperatorWeights.

        Use this when the cached class is missing fields the dashboard wants
        to persist. Same atomic-replace pattern as persistence.py but with
        a dict payload.
        """
        import json as _json
        import os as _os
        import time as _time
        from pathlib import Path as _Path
        p = _Path(DEFAULT_OXF_JSON_PATH)
        p.parent.mkdir(parents=True, exist_ok=True)
        payload.setdefault("schema", "oxf.weights.v1")
        payload.setdefault("ts", _time.time())
        tmp = p.with_suffix(p.suffix + f".tmp.{_os.getpid()}")
        try:
            tmp.write_text(_json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
            _os.replace(str(tmp), str(p))
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
        return p

    # ===================== X-FACTOR — REDESIGNED 2026-06-15 =====================
    # Status-first rebuild. The old tab buried the two-key safety + 24h freshness
    # gate behind toggle/session plumbing, so an operator could set weights and
    # see NOTHING happen with no explanation. This version leads with a big
    # ACTIVE/INACTIVE banner that names every reason it's off, a dial for the
    # live influence, plain 0-100 weight sliders, and ONE Arm+Activate button
    # that sets both keys together. Engine/calculator untouched.
    import math as _math
    import time as _t
    from datetime import datetime as _dt2

    section(
        "🎛️ X-Factor — your discretionary bias dial",
        "Tell the bot how much YOUR read of three forces should nudge its trade "
        "scoring: Fundamental (macro/news), Technical (regime/trend), Psychology "
        "(crowd/flow). It's a small, hard-capped nudge that stacks with the bot's own "
        "brain — it can never override a safety gate. For it to actually touch live "
        "trades, THREE things must all be true: the engineering knob "
        "(oxf_orch_influence_enable) ON in the running bot, weights saved within the "
        "last 24h, AND the live wire armed here. The banner below tells you exactly "
        "where you stand.",
    )

    # ---- nested helpers -----------------------------------------------------
    def _oxf_gauge_svg(value: float, cap: float, color: str) -> str:
        cap = max(1e-9, float(cap))
        v = max(-cap, min(cap, float(value)))
        frac = v / cap                       # -1 .. +1
        ang = 180.0 - (frac + 1.0) * 90.0    # deg: -1->180(left), 0->90(up), +1->0(right)
        rad = _math.radians(ang)
        cx, cy, r = 130.0, 130.0, 100.0
        nx = cx + (r - 8.0) * _math.cos(rad)
        ny = cy - (r - 8.0) * _math.sin(rad)
        return (
            "<svg viewBox='0 0 260 152' width='100%' style='max-width:300px;display:block;margin:4px auto;'>"
            "<path d='M 30 130 A 100 100 0 0 1 230 130' fill='none' stroke='#33373f' "
            "stroke-width='16' stroke-linecap='round'/>"
            f"<line x1='{cx:.1f}' y1='{cy:.1f}' x2='{nx:.1f}' y2='{ny:.1f}' "
            f"stroke='{color}' stroke-width='4'/>"
            f"<circle cx='{cx:.0f}' cy='{cy:.0f}' r='7' fill='{color}'/>"
            f"<text x='26' y='148' fill='#8a8f99' font-size='10'>-{cap:.2f}</text>"
            "<text x='126' y='16' fill='#8a8f99' font-size='10'>0</text>"
            f"<text x='204' y='148' fill='#8a8f99' font-size='10'>+{cap:.2f}</text>"
            f"<text x='130' y='118' fill='#e8eaed' font-size='22' font-weight='700' "
            f"text-anchor='middle'>{v:+.3f}</text>"
            "</svg>"
        )

    def _oxf_latest_shadow_influence() -> Optional[float]:
        """Most recent influence the bot actually computed (from ORCH_OXF_SHADOW
        rows in this session's log). None when there's no recent computation."""
        try:
            if cur_df is None or cur_df.empty or "detail" not in cur_df.columns:
                return None
            m = cur_df["detail"].astype(str).str.contains("ORCH_OXF_SHADOW", na=False)
            rws = cur_df[m].tail(1)
            if rws.empty:
                return None
            d = str(rws.iloc[0].get("detail", "") or "")
            mm = re.search(r"oxf_influence=([+-]?[0-9]*\.?[0-9]+)", d)
            return float(mm.group(1)) if mm else None
        except Exception:
            return None

    def _oxf_save(wf_raw, wt_raw, wp_raw, tau, cap, master, live, note):
        payload = {
            "schema": "oxf.weights.v1",
            "w_f_raw": float(wf_raw), "w_t_raw": float(wt_raw), "w_p_raw": float(wp_raw),
            "tau": float(tau), "max_influence": float(cap),
            "live_enabled": bool(live), "master_enabled": bool(master),
            "ts": _t.time(), "note": str(note or ""),
        }
        try:
            if _stale_class:
                _direct_write_oxf_json(payload)
            else:
                write_operator_weights(OperatorWeights(
                    w_f_raw=payload["w_f_raw"], w_t_raw=payload["w_t_raw"], w_p_raw=payload["w_p_raw"],
                    tau=payload["tau"], max_influence=payload["max_influence"],
                    live_enabled=payload["live_enabled"], master_enabled=payload["master_enabled"],
                    ts=payload["ts"], schema="oxf.weights.v1", note=payload["note"],
                ))
            return True, ""
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"

    # ---- load saved state + config defaults ---------------------------------
    current = load_operator_weights()
    has_current = current is not None
    try:
        import config as _cfgd
        _def_f = float(getattr(_cfgd.CFG, "oxf_default_w_f", DEFAULT_W_F) or DEFAULT_W_F)
        _def_t = float(getattr(_cfgd.CFG, "oxf_default_w_t", DEFAULT_W_T) or DEFAULT_W_T)
        _def_p = float(getattr(_cfgd.CFG, "oxf_default_w_p", DEFAULT_W_P) or DEFAULT_W_P)
        _def_tau = float(getattr(_cfgd.CFG, "oxf_default_tau", DEFAULT_TAU) or DEFAULT_TAU)
        _def_cap = float(getattr(_cfgd.CFG, "oxf_max_influence", DEFAULT_MAX_INFLUENCE) or DEFAULT_MAX_INFLUENCE)
        _max_age = float(getattr(_cfgd.CFG, "oxf_json_max_age_s", 86400.0) or 86400.0)
    except Exception:
        _def_f, _def_t, _def_p = DEFAULT_W_F, DEFAULT_W_T, DEFAULT_W_P
        _def_tau, _def_cap, _max_age = DEFAULT_TAU, DEFAULT_MAX_INFLUENCE, 86400.0

    cur_f = float(getattr(current, "w_f_raw", _def_f)) if has_current else _def_f
    cur_t = float(getattr(current, "w_t_raw", _def_t)) if has_current else _def_t
    cur_p = float(getattr(current, "w_p_raw", _def_p)) if has_current else _def_p
    cur_tau = float(getattr(current, "tau", _def_tau)) if has_current else _def_tau
    cur_cap = float(getattr(current, "max_influence", _def_cap)) if has_current else _def_cap
    cur_ts = float(getattr(current, "ts", 0.0)) if has_current else 0.0
    cur_master = bool(getattr(current, "master_enabled", False)) if has_current else False
    cur_live = bool(getattr(current, "live_enabled", False)) if has_current else False
    cur_note = str(getattr(current, "note", "")) if has_current else ""

    # [S43 OXF-HONESTY 2026-07-02] The THIRD key the old banner ignored: the
    # engineering master knob `oxf_orch_influence_enable` (config.py /
    # P5/knob_overrides.json, restart-gated). strategy.py now hard-ANDs it,
    # so the banner must count it or the ACTIVE state is a lie.
    _rt_oxf = _read_runtime_applied()
    if _rt_oxf is not None and "oxf_orch_influence_enable" in _rt_oxf:
        _knob_running = bool(_rt_oxf["oxf_orch_influence_enable"])   # bot-truth
        _knob_src = "running bot"
    else:
        try:
            import config as _cfgk
            _knob_running = bool(getattr(_cfgk.CFG, "oxf_orch_influence_enable", False))
        except Exception:
            _knob_running = False
        _knob_src = "dashboard copy (no bot snapshot yet)"
    try:
        import json as _kjson
        _knob_saved_raw = _kjson.loads((ROOT / "P5" / "knob_overrides.json").read_text(encoding="utf-8"))
        _knob_saved = bool(_knob_saved_raw.get("oxf_orch_influence_enable", _knob_running)) \
            if isinstance(_knob_saved_raw, dict) else _knob_running
    except Exception:
        _knob_saved = _knob_running

    _now = _t.time()
    _age = (_now - cur_ts) if cur_ts > 0 else None
    _stale = (_age is None) or (_age > _max_age)
    _active = bool(cur_master and cur_live and (not _stale) and _knob_running)

    # ---- STATUS BANNER (the headline) ---------------------------------------
    _reasons = []
    if not _knob_running:
        if _knob_saved and not _knob_running:
            _reasons.append(
                "Engineering master knob <b>oxf_orch_influence_enable</b> is saved ON but the "
                f"running bot loaded it <b>OFF</b> ({_knob_src}) — <b>restart the bot</b> to load it"
            )
        else:
            _reasons.append(
                "Engineering master knob <b>oxf_orch_influence_enable</b> is <b>OFF</b> "
                f"({_knob_src}) — flip it in P5/knob_overrides.json + restart"
            )
    if not cur_live:
        _reasons.append("Live wire is <b>not armed</b> (daily toggle off)")
    if not cur_master:
        _reasons.append("Master authorization is <b>off</b>")
    if _stale:
        if _age is None:
            _reasons.append("No weights have been saved yet")
        else:
            _reasons.append(
                f"Saved config is <b>{_age/86400:.1f} days old</b> — past the 24h freshness "
                "gate, so it's ignored. Click <b>Save</b> to refresh it."
            )
    if _active:
        _emoji, _label, _bg, _bd = "🟢", "ACTIVE", "rgba(76,175,80,0.12)", "#4caf50"
        _body = "X-Factor <b>is nudging live trade scores right now.</b>"
    else:
        _emoji, _label, _bg, _bd = "🔴", "INACTIVE", "rgba(239,83,80,0.12)", "#ef5350"
        _items = "".join(f"<li style='margin:2px 0;'>{r}</li>" for r in _reasons)
        _body = (
            "X-Factor is <b>not affecting any trades.</b> To turn it on, fix:"
            f"<ul style='margin:6px 0 0 0;padding-left:18px;font-size:0.85rem;'>{_items}</ul>"
        )
    st.markdown(
        f"<div style='padding:18px 22px;border-radius:12px;background:{_bg};"
        f"border:1px solid {_bd};margin:6px 0 14px 0;'>"
        f"<div style='font-size:1.9rem;font-weight:700;margin-bottom:4px;'>{_emoji} {_label}</div>"
        f"<div style='font-size:0.9rem;color:var(--ink2);'>{_body}</div>"
        "</div>",
        unsafe_allow_html=True,
    )
    # [S43] One-shot Arm/Activate notice stashed before st.rerun() (a plain
    # st.warning would be wiped by the rerun before the operator reads it).
    _arm_notice = st.session_state.pop("oxf_arm_notice", None)
    if _arm_notice:
        _kind, _msg = _arm_notice
        (st.success if _kind == "success" else st.warning)(_msg)

    # ---- DIAL (left) + CONTROLS (right) -------------------------------------
    _last_inf = _oxf_latest_shadow_influence()
    _dial_val = _last_inf if _last_inf is not None else 0.0
    _dial_color = "#4caf50" if _dial_val >= 0 else "#ef5350"

    col_dial, col_ctrl = st.columns([1, 1.25])
    with col_dial:
        st.markdown("<div style='font-size:0.72rem;color:var(--ink3);text-transform:uppercase;"
                    "letter-spacing:0.05em;font-weight:600;text-align:center;'>Current influence</div>",
                    unsafe_allow_html=True)
        st.markdown(_oxf_gauge_svg(_dial_val, cur_cap, _dial_color), unsafe_allow_html=True)
        if _last_inf is None:
            if _active:
                st.caption("✅ **Armed & idle.** X-Factor IS active — but the bot has no trade "
                           "candidate to nudge right now (it's standing aside / flat). X-Factor "
                           "only computes a nudge while the bot is evaluating a real setup, so "
                           "the needle stays at 0 until one appears, then it moves automatically. "
                           "Nothing is wrong — it's loaded and waiting.")
            else:
                st.caption("No recent computation — X-Factor isn't active. Arm it below; once "
                           "active it computes a nudge whenever the bot evaluates a candidate.")
        else:
            _d = "boost" if _dial_val >= 0 else "penalty"
            st.caption(f"Last computed nudge = **{_dial_val:+.3f}** ({_d}); cap is ±{cur_cap:.2f}. "
                       f"{'Applied to the score.' if _active else 'Shadow only (X-Factor inactive).'}")

    with col_ctrl:
        # init slider session state once from disk (0-100 scale)
        if "oxf_wf_pct" not in st.session_state:
            st.session_state["oxf_wf_pct"] = int(round(max(0.0, min(1.0, cur_f)) * 100))
        if "oxf_wt_pct" not in st.session_state:
            st.session_state["oxf_wt_pct"] = int(round(max(0.0, min(1.0, cur_t)) * 100))
        if "oxf_wp_pct" not in st.session_state:
            st.session_state["oxf_wp_pct"] = int(round(max(0.0, min(1.0, cur_p)) * 100))
        # [S43] Cap slider ceiling = the ENGINEERING cap (CFG.oxf_max_influence).
        # The old 0.30 ceiling let the operator save a cap the hot path silently
        # clipped to 0.20 — the dial lied about its own range.
        _cap_ceiling = max(0.01, float(round(_def_cap, 2)))
        if "oxf_cap_val" not in st.session_state:
            st.session_state["oxf_cap_val"] = min(_cap_ceiling, float(round(cur_cap, 2)))
        else:
            st.session_state["oxf_cap_val"] = max(
                0.0, min(_cap_ceiling, float(st.session_state["oxf_cap_val"])))

        wf_pct = st.slider("Fundamental — macro / news", 0, 100, key="oxf_wf_pct",
                           help="MacroPulse + P5 + TQM verdict.")
        wt_pct = st.slider("Technical — regime / trend", 0, 100, key="oxf_wt_pct",
                           help="Regime + ADX/DI + MiroFish + Hawkes.")
        wp_pct = st.slider("Psychology — crowd / flow", 0, 100, key="oxf_wp_pct",
                           help="PSYCH regime + label + OU mean-reversion.")
        cap_val = st.slider("Influence cap (max nudge)", 0.0, _cap_ceiling, key="oxf_cap_val",
                            step=0.01,
                            help="Hard ceiling on how far X-Factor can move a score, either way. "
                                 f"The engineering ceiling is ±{_cap_ceiling:.2f} "
                                 "(CFG.oxf_max_influence) — the bot clips anything above it.")

        # live normalized %
        _nf, _nt, _np = softmax_weights(float(wf_pct), float(wt_pct), float(wp_pct), float(cur_tau))
        st.markdown(
            "<div style='font-size:0.8rem;color:var(--ink2);margin-top:4px;'>"
            f"Normalized weighting → <b>F {(_nf*100):.0f}%</b> · "
            f"<b>T {(_nt*100):.0f}%</b> · <b>P {(_np*100):.0f}%</b>"
            "</div>",
            unsafe_allow_html=True,
        )

    # ---- ACTION ROW: Save + Arm/Activate ------------------------------------
    b1, b2, b3 = st.columns([1, 1, 1.4])
    with b1:
        if st.button("💾 Save weights", width="stretch",
                     help="Persist the sliders + refresh the freshness clock. Keeps the "
                          "current armed/disarmed state."):
            ok, msg = _oxf_save(wf_pct / 100.0, wt_pct / 100.0, wp_pct / 100.0,
                                cur_tau, cap_val, cur_master, cur_live, cur_note)
            if ok:
                st.success("Saved + freshness clock reset.")
                st.rerun()
            else:
                st.error(f"Save failed: {msg}")

    with b2:
        if _active:
            if st.button("⏸️ Deactivate", width="stretch",
                         help="Stop X-Factor from affecting trades (keeps your weights)."):
                ok, msg = _oxf_save(cur_f, cur_t, cur_p, cur_tau, cur_cap,
                                    cur_master, False, cur_note)
                if ok:
                    st.toast("X-Factor deactivated", icon="⏸️")
                    st.rerun()
                else:
                    st.error(f"Deactivate failed: {msg}")
        else:
            st.button("⏸️ Deactivate", width="stretch", disabled=True,
                      help="Already inactive.")

    with b3:
        if not _active:
            _confirm = st.checkbox("I understand X-Factor will start nudging LIVE trade scores",
                                   key="oxf_arm_confirm")
            if st.button("🟢 Arm + Activate live", width="stretch",
                         disabled=not _confirm,
                         help="Sets the two DASHBOARD keys (master + daily toggle) and refreshes "
                              "the freshness clock, using the sliders above. The third key — the "
                              "engineering knob — must also be ON in the running bot."):
                ok, msg = _oxf_save(wf_pct / 100.0, wt_pct / 100.0, wp_pct / 100.0,
                                    cur_tau, cap_val, True, True, cur_note)
                if ok:
                    # [S43 OXF-HONESTY] Never claim ACTIVE when the running
                    # bot's engineering knob is off — the old message lied.
                    # Stash as a one-shot notice so it survives st.rerun().
                    if _knob_running:
                        st.session_state["oxf_arm_notice"] = (
                            "success", "X-Factor ARMED + ACTIVE. It now nudges live "
                                       "scores (bounded by the cap).")
                    elif _knob_saved:
                        st.session_state["oxf_arm_notice"] = (
                            "warning", "Dashboard keys armed — but the RUNNING bot loaded the "
                                       "engineering knob OFF. Restart the bot to make X-Factor live.")
                    else:
                        st.session_state["oxf_arm_notice"] = (
                            "warning", "Dashboard keys armed — but the engineering knob "
                                       "`oxf_orch_influence_enable` is OFF, so X-Factor will NOT "
                                       "touch live trades. Flip it in P5/knob_overrides.json + restart.")
                    st.rerun()
                else:
                    st.error(f"Activate failed: {msg}")
        else:
            st.markdown(
                f"<div style='padding-top:6px;color:var(--ink3);font-size:0.8rem;'>"
                f"Saved {(_age/3600.0):.1f}h ago · cap ±{cur_cap:.2f}</div>",
                unsafe_allow_html=True,
            )

    # ---- raw telemetry + formula (advanced) ---------------------------------
    with st.expander("Raw shadow telemetry + how it changes a score", expanded=False):
        st.markdown(
            "<div style='font-size:0.8rem;color:var(--ink3);margin-bottom:6px;'>"
            "Per-heartbeat ORCH_OXF_SHADOW rows (report-only until armed):</div>",
            unsafe_allow_html=True,
        )
        _render_oxf_shadow_panel(cur_df)
        st.markdown(
            "\n**How it works**\n\n"
            "1. Your F/T/P sliders are normalized to weights `w_F, w_T, w_P` (sum 1).\n"
            "2. Each axis reads its live caches and emits a signed signal `s ∈ [-1,+1]` "
            "(+ supports the trade side, − opposes) with a confidence `c ∈ [0,1]` "
            "(stale caches → c=0 → that axis contributes nothing).\n"
            "3. Nudge `I = clip(cap × Σ wᵢ·sᵢ·cᵢ, ±cap)` is added to the score.\n"
            "4. **It can never** bypass the quality hard-filter, the safety wall, or the 5 hard "
            "exchange/state gates. It's a bounded modulator, not a veto or a mandate.\n\n"
            "Rollback any time: **Deactivate** here, or `oxf_orch_influence_enable=False` in config.py."
        )


def _render_oxf_shadow_panel(cur_df: pd.DataFrame) -> None:
    """[CODEX FIX #4 2026-05-18] Parse ORCH_OXF_SHADOW rows from PRL.

    Engine emits one row per heartbeat where any intent had
    |influence_shadow| ≥ oxf_shadow_log_min_abs_influence. Format:

        ORCH_OXF_SHADOW mode=oxf_v1 live_wire=on|off rows=N
        detail=<row1>;<row2>;...

    Each <row> is colon-delimited:

        TAG/SIDE:oxf_influence=±0.XXX:oxf_applied=±0.XXX:oxf_w_f=0.XX:
        oxf_w_t=0.XX:oxf_w_p=0.XX:oxf_sf=±0.XX:oxf_st=±0.XX:oxf_sp=±0.XX:
        oxf_state=...:tag=...:side=...

    The pre-fix parser used `tok.split()` which only saw top-level
    whitespace-separated tokens (mode, live_wire, rows, detail) and
    treated the whole detail= value as a single opaque string. Fixed
    here by splitting `detail=` on `;` (between intents) and `:` (within
    one intent's fields).
    """
    try:
        if cur_df is None or cur_df.empty:
            st.info("No log rows yet.")
            return
        if "detail" not in cur_df.columns:
            st.info("Current log has no detail column.")
            return
        mask = cur_df["detail"].astype(str).str.contains("ORCH_OXF_SHADOW", na=False)
        rows = cur_df[mask].tail(20)
        if rows.empty:
            st.caption(
                "No `ORCH_OXF_SHADOW` rows yet in this session. Telemetry fires on each "
                "heartbeat where the OXF influence is non-trivial (|I| ≥ 0.05). Until then, "
                "either the bot hasn't seen a strong-enough signal, or the shadow log knob is OFF."
            )
            return
        records = []
        for _, r in rows.iterrows():
            full_detail = str(r.get("detail", "") or "")
            # Step 1: extract top-level fields (mode / live_wire / rows / detail)
            top_kv = {}
            detail_field = ""
            # Split on whitespace, but `detail=` may contain colons + equals,
            # so we partition on the literal `detail=` marker.
            head, _sep, tail = full_detail.partition("detail=")
            for tok in head.split():
                if "=" in tok:
                    k, _, v = tok.partition("=")
                    top_kv[k.strip()] = v.strip()
            detail_field = tail.strip()

            # Step 2: each intent's row is semicolon-separated inside detail=
            intent_rows = [s for s in detail_field.split(";") if s.strip()]
            ts = str(r.get("ts", "") or "")[:19]
            live_wire = top_kv.get("live_wire", "?")
            if not intent_rows:
                # Header-only event — still surface one row for completeness
                records.append({
                    "time": ts, "live": live_wire, "tag/side": "-",
                    "I": "-", "applied": "-",
                    "wF": "-", "wT": "-", "wP": "-",
                    "sF": "-", "sT": "-", "sP": "-",
                    "state": "-",
                })
                continue
            for intent_row in intent_rows:
                # Each intent row is colon-delimited.
                # First segment is "TAG/SIDE", rest are key=value.
                segs = intent_row.split(":")
                tag_side = segs[0] if segs else "-"
                kv = {}
                for seg in segs[1:]:
                    if "=" in seg:
                        k, _, v = seg.partition("=")
                        kv[k.strip()] = v.strip()
                records.append({
                    "time": ts,
                    "live": live_wire,
                    "tag/side": tag_side,
                    "I": kv.get("oxf_influence", "-"),
                    "applied": kv.get("oxf_applied", "-"),
                    "wF": kv.get("oxf_w_f", "-"),
                    "wT": kv.get("oxf_w_t", "-"),
                    "wP": kv.get("oxf_w_p", "-"),
                    "sF": kv.get("oxf_sf", "-"),
                    "sT": kv.get("oxf_st", "-"),
                    "sP": kv.get("oxf_sp", "-"),
                    "state": kv.get("oxf_state", "-"),
                })
        st.dataframe(pd.DataFrame(records), hide_index=True, width="stretch")
    except Exception as exc:
        st.caption(f"_(could not parse OXF shadow rows: {type(exc).__name__}: {exc})_")


def _humanize_mtf_row(detail: str) -> dict:
    """Translate one raw `MTF_BIAS` token into plain-English fields."""
    def _g(key: str):
        m = re.search(rf"{key}=([+\-]?[\d.]+)", str(detail))
        return m.group(1) if m else None

    cdir, cint = _g("dir"), _g("int")
    agree, fresh = _g("agree"), _g("fresh")
    try:
        iv = float(cint) if cint is not None else 0.0
    except Exception:
        iv = 0.0
    bias = {"+1": "Up", "-1": "Down"}.get(str(cdir), "Sideways")
    if bias == "Sideways":
        strength = "—"
    else:
        strength = "strong" if iv >= 0.66 else ("moderate" if iv >= 0.33 else "weak")
    reason = str(detail).split("| ")[-1].strip()
    reason_h = {
        "htf_confirmed_aligned": "15m and 1h both point the same way",
        "htf_led_15m_neutral": "1h is trending; 15m is flat (not against it)",
        "15m_only_no_htf": "only 15m is trending; 1h is flat (weaker signal)",
        "conflict_15m_vs_1h": "15m and 1h disagree — no clean bias",
        "not_fresh": "higher-timeframe data is stale",
        "both_neutral": "no higher-timeframe trend right now",
        "neutral": "no higher-timeframe trend right now",
    }.get(reason, reason)
    return {
        "bias": bias,
        "strength": strength,
        "agree": "yes" if str(agree) == "1" else "no",
        "data": "fresh" if str(fresh) == "1" else "stale",
        "plain": reason_h,
        "intensity": iv,
    }


def _render_mtf_bias_panel(vdir: Path) -> None:
    """[DA01 2026-05-31] Multi-timeframe HIGHER-tf bias — compact, human-readable.

    One plain-English status line + a collapsed table of recent reads, so it
    stays out of the way at the bottom of the Agents tab. SHADOW only — the
    bias is logged but NOT yet used for any live trade decision.
    """
    try:
        logs = sorted(vdir.glob("kucoin_bot_*.csv"))
        if not logs:
            return
        cur = max(logs, key=lambda p: p.stat().st_mtime)
        df = pd.read_csv(cur, on_bad_lines="skip")
        if "code" not in df.columns or "detail" not in df.columns:
            return
        mtf = df[df["code"].astype(str) == "MTF_BIAS"].copy()

        st.markdown(
            "**🛰️ Multi-timeframe bias** &nbsp;·&nbsp; "
            "_higher-timeframe (15m + 1h) trend read — shadow, not yet used for trades_"
        )
        if mtf.empty:
            st.caption(
                "No reads yet — a plain-English line appears here ~1×/min once the bot "
                "is running and the 15m/1h candle caches are warm."
            )
            return

        h = _humanize_mtf_row(str(mtf.iloc[-1]["detail"]))
        arrow = {"Up": "▲", "Down": "▼"}.get(h["bias"], "▬")
        strength_txt = f" — {h['strength']}" if h["bias"] != "Sideways" else ""
        try:
            age_s = max(0, int(time.time() - cur.stat().st_mtime))
        except Exception:
            age_s = 0
        st.markdown(
            f"&nbsp;&nbsp;{arrow} **{h['bias']}{strength_txt}** &nbsp;·&nbsp; {h['plain']} "
            f"&nbsp;·&nbsp; data {h['data']} &nbsp;·&nbsp; updated {_fmt_age(age_s)} ago"
        )

        with st.expander(f"Recent multi-timeframe reads ({len(mtf):,} today)"):
            rows = []
            for _, r in mtf.tail(25).iloc[::-1].iterrows():
                hr = _humanize_mtf_row(str(r["detail"]))
                ts_loc = str(r["ts"])
                try:
                    ts_loc = pd.to_datetime(r["ts"], utc=True).tz_convert(TZ).strftime("%m-%d %H:%M:%S")
                except Exception:
                    pass
                row_arrow = {"Up": "▲", "Down": "▼"}.get(hr["bias"], "▬")
                rows.append({
                    "time": ts_loc,
                    "bias": f"{row_arrow} {hr['bias']}",
                    "strength": hr["strength"],
                    "15m vs 1h": hr["agree"],
                    "data": hr["data"],
                    "what it means": hr["plain"],
                })
            st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True, height=300)
            st.caption(
                "**Bias** = which way the higher timeframes (15m + 1h together) are leaning. "
                "**Strength** = how convincing the trend is (weak / moderate / strong). "
                "**15m vs 1h** = do the two frames agree. The 1h frame anchors the call; if 15m "
                "points the opposite way the bias goes Sideways (the filter). "
                "_Shadow only — collected as evidence; nothing trades on it yet._"
            )
    except Exception as exc:
        st.caption(f"_(multi-timeframe panel unavailable: {type(exc).__name__})_")


def _mtf_agent_summary(vdir: Path, now) -> Optional[dict]:
    """[DA01 2026-05-31] Build an agents-table row for the in-engine MTF bias
    collector from its `MTF_BIAS` bot-log rows.

    The collector is NOT a run_logs subprocess (it runs inside the engine
    heartbeat), so it has no support_agent_*.log. We synthesise the same row
    shape the other agents use — health/pace/last-run come from the `MTF_BIAS`
    rows in the active bot CSV. Returns None only when there is no bot log at
    all. `MTF_BIAS` liveness doubles as engine/phase-D liveness.
    """
    try:
        logs = sorted(vdir.glob("kucoin_bot_*.csv"))
        if not logs:
            return None
        cur = max(logs, key=lambda p: p.stat().st_mtime)
        df = pd.read_csv(cur, on_bad_lines="skip")
        last_done = None
        runs_today = 0
        if "code" in df.columns and "ts" in df.columns:
            mtf = df[df["code"].astype(str) == "MTF_BIAS"].copy()
            if not mtf.empty:
                mtf["ts_parsed"] = pd.to_datetime(mtf["ts"], errors="coerce", utc=True)
                mtf = mtf.dropna(subset=["ts_parsed"])
                if not mtf.empty:
                    last_done = mtf["ts_parsed"].max()
                    try:
                        today_local = now.tz_convert(TZ).date()
                        runs_today = int((mtf["ts_parsed"].dt.tz_convert(TZ).dt.date == today_local).sum())
                    except Exception:
                        runs_today = int(len(mtf))

        cadence_s = 60.0   # logs ~1×/min (mtf_bias_log_every_n_hb=4 × 15s hb)
        stale_s = 300.0
        age_s = (now - last_done).total_seconds() if last_done is not None else None
        if last_done is None:
            health, cls, pace = "NO LOG", "grey", None
        elif age_s is not None and age_s <= stale_s:
            health, cls = "ACTIVE", "green"
        else:
            health, cls = "STALE", "grey"

        if age_s is None:
            pace = None
        elif age_s <= cadence_s:
            pace = 1.0
        elif age_s >= stale_s:
            pace = 0.0
        else:
            pace = max(0.0, 1.0 - (age_s - cadence_s) / (stale_s - cadence_s))

        next_due_utc = (last_done + pd.Timedelta(seconds=cadence_s)) if last_done is not None else None
        due_in_s = (next_due_utc - now).total_seconds() if next_due_utc is not None else None
        cfg = _agent_cfg()
        log_every_hb = _agent_cfg_value(cfg, "mtf_bias_log_every_n_hb", None)
        refresh_sec = _agent_cfg_value(cfg, "mtf_refresh_sec", None)

        return {
            "agent": "Multi-timeframe Bias (DA01)",
            "key": "mtf_bias",
            "health": health,
            "pill_cls": cls,
            "runs": runs_today,
            "runs_today": runs_today,
            "expected_today": None,         # ~1/min would swamp the tile; left blank
            "pace_pct": pace,
            "successes": runs_today,
            "failures": 0,
            "success_rate": 1.0,
            "rolling_24h_n": None,
            "rolling_24h_success_rate": None,
            "enabled": _agent_cfg_value(cfg, "mtf_bias_shadow_enable", None),
            "enable_knob": "mtf_bias_shadow_enable",
            "interval_knob": "mtf_refresh_sec",
            "offset_knob": "",
            "cadence_min": 1,
            "cfg_cadence_min": float(refresh_sec) / 60.0 if refresh_sec is not None else None,
            "first_due_min": None,
            "extra_knobs": (
                f"mtf_bias_log_every_n_hb={log_every_hb}"
                if log_every_hb is not None
                else "mtf_bias_log_every_n_hb=-"
            ),
            "command": "in-engine Phase-D collector",
            "report": "PRL/<BOT_VERSION>/kucoin_bot_<BOT_VERSION>_<DATE>.csv",
            "last_done_utc": last_done,
            "last_done_local": last_done.tz_convert(TZ).strftime("%m-%d %H:%M:%S") if last_done is not None else "-",
            "next_due_local": next_due_utc.tz_convert(TZ).strftime("%m-%d %H:%M:%S") if next_due_utc is not None else "-",
            "due_in_s": due_in_s,
            "due_in": "due" if due_in_s is not None and due_in_s <= 0 else _fmt_age(due_in_s),
            "age_s": age_s,
            "age": _fmt_age(age_s),
            "avg_duration_s": None,
            "p95_duration_s": None,
            "artifacts": 0,
            "artifacts_total": 0,
            "purpose": "In-engine higher-timeframe (15m+1h) bias collector (DA01, SHADOW). "
                       "Logs MTF_BIAS to the bot log each minute; nothing trades on it yet. "
                       "ACTIVE here also confirms the engine heartbeat + Phase-D are alive.",
            "log": _rel_path(cur),
        }
    except Exception:
        return None


def _session_scorecard(vdir: Path) -> dict:
    """[V8.14] Parse the live ledger + log into the 'are we winning?' scorecard:
    net bps, # closed trades, win rate, exit-reason mix, worker mix, rides armed."""
    import csv as _csv
    from collections import Counter
    _REASONS = {"TRAIL", "STOP", "SIDECAR_EXIT", "THESIS_DEAD", "EMERGENCY", "WRONG_SIDE",
                "OX07_FLIP", "OX07_TARGET", "ox07_wide", "TIME", "GIVEBACK", "TP", "TP1", "TP2",
                "ox03_horizon", "proveit_tight", "proveit_wide"}
    out = {"net": 0.0, "n": 0, "wins": 0, "win_rate": 0.0, "exit_mix": {}, "worker_mix": {}, "rides": 0}
    try:
        led = vdir / "trade_quality_ledger.csv"
        nets, reasons, workers = [], [], []
        if led.exists():
            with led.open("r", newline="", encoding="utf-8") as fp:
                for parts in _csv.reader(fp):
                    if len(parts) < 3 or parts[1] != "EXIT_DONE":
                        continue
                    ridx = next((i for i, p in enumerate(parts) if p in _REASONS), None)
                    if ridx and ridx > 0:
                        try:
                            nets.append(float(parts[ridx - 1]))
                            reasons.append(parts[ridx])
                            workers.append(parts[7] if len(parts) > 7 and parts[7] else "?")
                        except (ValueError, IndexError):
                            pass
        out["n"] = len(nets)
        out["net"] = round(sum(nets), 1)
        out["wins"] = sum(1 for x in nets if x > 0)
        out["win_rate"] = (out["wins"] / out["n"]) if out["n"] else 0.0
        out["exit_mix"] = dict(Counter(reasons))
        out["worker_mix"] = dict(Counter(workers))
        logs = sorted(vdir.glob(f"{vdir.name}_*.csv"))
        if logs:
            txt = logs[-1].read_text(encoding="utf-8", errors="ignore")
            out["rides"] = txt.count("RIDE_MODE_ARMED")
    except Exception:
        pass
    return out


def _render_agents_overview(vdir: Path, summaries, now) -> None:
    """🏠 The clean landing: one health line + the are-we-winning scorecard +
    the diagnosis + what is being worked on next. Everything else is a sub-tab."""
    import json
    feed = {}
    try:
        fp = ROOT / "PRL" / "REPORTS" / "latest_brain_feed.json"
        if fp.exists():
            feed = json.loads(fp.read_text(encoding="utf-8"))
    except Exception:
        feed = {}
    # one health line
    alerts_path = ROOT / "PRL" / "REPORTS" / "latest_ps_health_alerts.md"
    err_n = int((summaries["health"] == "ERROR").sum()) if not summaries.empty else 0
    stale_n = int(summaries["health"].isin(["STALE", "NO LOG"]).sum()) if not summaries.empty else 0
    if alerts_path.exists():
        try:
            txt = alerts_path.read_text(encoding="utf-8")
            codes = re.findall(r"\*\*(WARN|P1)\s+·\s+(\w+)\*\*", txt)
            csum = " · ".join(f"{s}:{c}" for s, c in codes) or "see The Team tab"
            st.error(f"🔴 **Health — PS Monitor has {len(codes)} alert(s):** {csum}", icon="⚠️")
        except Exception:
            st.error("🔴 PS Health alert present — see The Team tab.")
    elif err_n:
        st.error(f"🔴 **Health — {err_n} agent error(s).** Open **The Team** tab for details.")
    elif stale_n:
        st.warning(f"🟡 **Health — {stale_n} agent(s) stale** (not running on cadence).")
    else:
        st.success("🟢 **Health — all good.** Agents firing on cadence, no alerts.")
    # scorecard
    sc = _session_scorecard(vdir)
    math_pass = math_flag = None
    try:
        mp = ROOT / "PRL" / "REPORTS" / "latest_math_audit.json"
        if mp.exists():
            mj = json.loads(mp.read_text(encoding="utf-8"))
            math_pass = (mj.get("counts") or {}).get("PASS")
            math_flag = (mj.get("counts") or {}).get("FLAG")
    except Exception:
        pass
    st.markdown("#### 📊 This session — are we winning?")
    k = st.columns(5)
    k[0].metric("Net result", f"{sc['net']:+.0f} bps",
                help="Closed-trade net bps this version. The V8.12 baseline (before the recent fixes) was about −885 bps.")
    k[1].metric("Trades", sc["n"], f"{sc['win_rate']*100:.0f}% win" if sc["n"] else None)
    k[2].metric("Round-trips", sc["n"],
                help="Separate trades taken. The churn fix turns many round-trips on ONE move into a few held rides.")
    k[3].metric("Rides armed", sc["rides"], help="Times the OX07b hold-to-target ride engaged.")
    mlab = (f"🟢 {math_pass}/0" if (math_flag == 0 and math_pass) else (f"🔴 {math_flag} flag" if math_flag else "?"))
    k[4].metric("Math health", mlab, help="The math-auditor re-checks every indicator formula each cycle.")
    if sc["exit_mix"]:
        st.caption("How trades closed: " + " · ".join(f"{r}×{n}" for r, n in sorted(sc["exit_mix"].items(), key=lambda x: -x[1])))
    # diagnosis
    if feed.get("diagnosis"):
        st.markdown("#### 🎯 What the team sees")
        st.info(f"**{feed['diagnosis']}**")
    # next-audit agenda (evolves each meeting: run-down + last meeting + ML; stale items escalate)
    agenda = feed.get("audit_agenda", []) if isinstance(feed.get("audit_agenda"), list) else []
    mt = feed.get("meeting") if isinstance(feed.get("meeting"), dict) else {}
    st.markdown("#### 📌 What Claude builds next (the agents' agenda)")
    if mt:
        ns = mt.get("next_sprint") or {}
        st.caption(
            f"Meeting #{mt.get('meeting_no','?')} · {mt.get('carryover_open',0)} item(s) carried over · "
            f"{len(mt.get('escalated') or [])} escalated to a sprint decision"
            + (f" · 👉 next sprint: {ns.get('item','')}" if ns else "")
        )
    if agenda:
        for a in agenda[:6]:
            age = int(a.get("meetings_open", 1) or 1)
            badge = " ⏫" if a.get("escalated") else (f" ×{age}" if age > 1 else "")
            st.markdown(f"- `{a.get('priority','')}`{badge} **{a.get('item','')}** _(from the {a.get('source','')})_")
    else:
        st.markdown("- _nothing queued — the agents are still collecting evidence on the live bot._")
    st.caption("Read-only. The bot's brain + the 5 hard safety gates make every live decision; agents only advise. The fee is fixed, never a lever.")


def _render_agents_findings(vdir: Path) -> None:
    """🎯 What the agents found + the plan: the two memos, the improvement plan,
    the leak chart, and the missed-money workboard."""
    import json
    feed = {}
    try:
        fp = ROOT / "PRL" / "REPORTS" / "latest_brain_feed.json"
        if fp.exists():
            feed = json.loads(fp.read_text(encoding="utf-8"))
    except Exception:
        feed = {}
    fo = feed.get("for_orch", {}) if isinstance(feed.get("for_orch"), dict) else {}
    fm = feed.get("for_ml", {}) if isinstance(feed.get("for_ml"), dict) else {}
    plan = feed.get("improvement_plan", []) if isinstance(feed.get("improvement_plan"), list) else []
    st.markdown("#### 🧠 Decision evidence and research context")
    st.caption("These reports guide coding review; the live ORCH ranker does not read this narrative. ML review logs the hints as context after training.")
    meeting = feed.get("meeting") or {}
    next_work = meeting.get("next_sprint") or {}
    if next_work:
        st.markdown(f"**Next action:** {next_work.get('item', '—')}")
        st.markdown(f"**Owner:** {next_work.get('owner') or 'UNASSIGNED'} · `{next_work.get('action_id') or next_work.get('key')}`")
        for condition in next_work.get("done_when") or []:
            st.markdown(f"- Done when: {condition}")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**👔 ORCH review:**")
        st.markdown(f"- lever: {str(fo.get('lever','—'))[:200]}")
        st.markdown(f"- leak now: `{fo.get('right_side_giveback_supply','—')}`")
        for w in (fo.get("warnings") or [])[:3]:
            st.markdown(f"- ⚠️ {w}")
    with c2:
        st.markdown("**🧠 ML review context:**")
        st.markdown(f"- math health: {fm.get('math_audit_status','?')}")
        hints = fm.get("retrain_hints") or []
        for h in hints[:3]:
            st.markdown(f"- 💡 {h}")
        if not hints:
            st.markdown("- 💡 nothing new to learn this pass")
    st.markdown("#### 🗳️ The improvement plan (expand for detail)")
    if not plan:
        st.markdown("- _no items queued yet — still collecting evidence._")
    for imp in plan:
        flag = "  👈 next audit" if imp.get("pick_up_next_audit") else ""
        with st.expander(f"{imp.get('priority','')} · {imp.get('title','')} — {imp.get('status','')}{flag}"):
            st.markdown(f"- owner agent: `{imp.get('owner','—')}`")
            st.markdown(f"- evidence: {imp.get('evidence','—')}")
    mm = feed.get("agent_findings", {}).get("missed_money", {}) if isinstance(feed.get("agent_findings"), dict) else {}
    bps = mm.get("bps_by_class") or {}
    _nice = {"supply": "🔇 Supply (no candidate)", "ranking": "🧭 Wrong side", "exit": "💸 Giveback", "unknown": "❓ Other"}
    leak = [{"cause": _nice.get(kk, kk), "bps": round(float(vv), 1)} for kk, vv in bps.items()
            if isinstance(vv, (int, float)) and float(vv) > 0]
    if leak:
        st.markdown("#### 💰 Where the money is leaking")
        ch = (alt.Chart(pd.DataFrame(leak)).mark_bar(cornerRadiusEnd=4)
              .encode(x=alt.X("bps:Q", title="missed money (bps)"), y=alt.Y("cause:N", sort="-x", title=None),
                      color=alt.Color("cause:N", legend=None, scale=alt.Scale(scheme="redyellowgreen", reverse=True)),
                      tooltip=["cause", "bps"]).properties(height=130))
        st.altair_chart(ch, width="stretch")
        st.caption("Tallest bar = the biggest leak = what the next fix targets.")
    st.divider()
    render_opportunity_workboard()


def _render_second_brain_panel() -> None:
    """Obsidian second-brain health + the indexing agent's activity (read-only).

    Reads the canonical MacBook vault. Fully defensive: any error
    degrades to an info message and can never break the dashboard. Touches nothing.
    """
    from sidecar.trade_quality.second_brain_agent import DEFAULT_VAULT, scan_vault
    vault = DEFAULT_VAULT
    st.markdown("#### 🧠 Second Brain — Obsidian vault health & the indexing agent")
    if not vault.exists():
        st.info("Second Brain maintenance is owned by the MacBook's canonical "
                "Documents/Obsidian vault and com.velocitybot.indexer LaunchAgent. "
                "This host has no canonical vault; the old iMac Desktop copy is historical. "
                "Current indexing activity is unverified here.")
        return
    try:
        health = scan_vault(vault, ROOT)
        if health.get("state") != "ok":
            st.warning(f"Canonical vault scan failed: {health.get('state')}")
            return
        activity = health.get("indexer", {})
        run_log = vault / ".maintenance" / "last_run.log"
        age = activity.get("last_success_age_s")
        c = st.columns(5)
        c[0].metric("Vault pages", health.get("pages", 0))
        c[1].metric("Wikilinks", health.get("wikilinks", 0))
        c[2].metric("Broken links", health.get("broken_links", 0))
        c[3].metric("Latest attempt", activity.get("status", "UNVERIFIED"))
        c[4].metric("Last successful pass", _fmt_age(age) if age is not None else "unverified")
        if not activity.get("healthy"):
            st.warning("Indexing is blocked, failed, stale, or has no completed-pass receipt.")
        st.caption(
            "MacBook-owned maintenance uses an isolated vault copy and commits only verified "
            "Markdown paths without overlapping existing work. A skipped attempt never counts "
            "as a successful indexing pass. Health receipts live in the vault's .maintenance folder."
        )

        log_md = vault / "log.md"
        if log_md.exists():
            try:
                entries = [l.rstrip() for l in log_md.read_text(encoding="utf-8", errors="replace").splitlines()
                           if l.startswith("## [")]
                if entries:
                    st.markdown("**🪵 Recent vault activity** (newest first)")
                    for l in entries[-10:][::-1]:
                        st.markdown(f"- {l[3:]}")
            except Exception:
                pass

        trk = vault / "_archive" / "migration" / "trim-candidates.md"
        if trk.exists():
            with st.expander("🚚 Migration tracker (CLAUDE.md → vault)"):
                st.markdown(trk.read_text(encoding="utf-8", errors="replace")[:6000])
        if run_log.exists():
            with st.expander("🤖 Last indexing-agent run output"):
                tail = run_log.read_text(encoding="utf-8", errors="replace").splitlines()[-30:]
                st.code("\n".join(tail) or "(empty)")
    except Exception as e:
        st.info(f"Second-brain panel error (non-fatal, dashboard unaffected): {e}")


def render_agents_activity_tab(vdir: Path) -> None:
    section(
        "Agents Activity",
        "Read-only view of the bot-owned support agents, organized into tabs. It parses run logs + ML/hygiene files; it never starts, stops, or rewires anything.",
    )
    snap = load_agent_activity_snapshot()
    now = snap["now_utc"]
    rows = list(snap["summaries"])
    _mtf_row = _mtf_agent_summary(vdir, now)
    if _mtf_row is not None:
        rows.append(_mtf_row)
    summaries = pd.DataFrame(rows)

    ov_tab, team_tab, find_tab, detail_tab, brain_tab = st.tabs(
        ["🏠 Overview", "👥 The Team", "🎯 Findings & Plan", "🔧 Detail", "🧠 Second Brain"])

    with ov_tab:
        _render_agents_overview(vdir, summaries, now)
        # Auto-flipper pending-change banner (actionable -> lives on the landing).
        # Auto-flipper recent-activity banner. Reads the audit log and surfaces
        # the most recent N writes so the operator can see what was changed +
        # restart to apply.
        auto_audit_path = ROOT / "P5" / "knob_overrides_auto_history.csv"
        if auto_audit_path.exists():
            try:
                audit_df = pd.read_csv(auto_audit_path)
                recent = audit_df.tail(5)
                if not recent.empty:
                    age_s = max(0, int(time.time() - auto_audit_path.stat().st_mtime))
                    st.warning(
                        f"🤖 **Auto-flipper applied {len(recent)} change(s)** · most recent "
                        f"{_fmt_age(age_s)} ago · **restart `python3 main.py`** for changes "
                        f"to take effect.",
                        icon="🤖",
                    )
                    with st.expander("Show recent auto-flipper writes"):
                        st.dataframe(recent[["ts_utc", "knob", "from_val", "to_val",
                                             "rule_id", "alert_code",
                                             "consecutive_sessions", "evidence"]],
                                     width="stretch", hide_index=True)
                        st.caption(
                            "Reverting: edit `P5/knob_overrides.json` by hand, OR restore the "
                            "most-recent file from `P5/knob_overrides_backups/`, OR click "
                            "**🗑️ Clear ALL overrides** in the Knobs tab."
                        )
            except Exception as e:
                st.info(f"Auto-flipper audit log present but unreadable: {e}")

    with find_tab:
        _render_agents_findings(vdir)

    with brain_tab:
        _render_second_brain_panel()

    with team_tab:
        if summaries.empty:
            st.warning("No support-agent logs found in run_logs yet.")
        else:
            active_n = int(summaries["health"].isin(["ACTIVE", "RUNNING"]).sum())
            error_n = int((summaries["health"] == "ERROR").sum())
            stale_n = int(summaries["health"].isin(["STALE", "NO LOG"]).sum())
            # Exclude the in-engine MTF collector (~1 read/min) AND P5 from the support
            # run/artifact SUMS so those tiles stay meaningful; both still show as rows.
            support_summaries = summaries[~summaries["key"].isin(["p5_dashboard_refresh", "mtf_bias"])].copy()
            total_runs_today = int(pd.to_numeric(support_summaries["runs_today"], errors="coerce").fillna(0).sum())
            # [2026-05-17 AUDIT FIX] Artifacts tile now shows TODAY's artifacts (the
            # operator-meaningful count that changes day-to-day). Lifetime artifacts
            # remain accessible via the `artifacts_total` column.
            artifacts_today = int(pd.to_numeric(support_summaries["artifacts"], errors="coerce").fillna(0).sum())
            artifacts_lifetime = int(pd.to_numeric(summaries["artifacts_total"], errors="coerce").fillna(0).sum())
            latest_done = summaries["last_done_utc"].dropna().max()
            latest_age = _fmt_age((now - latest_done).total_seconds()) if latest_done is not None and not pd.isna(latest_done) else "-"

            st.markdown(
                " ".join(pill(f"{row.agent} {row.health}", row.pill_cls) for row in summaries.itertuples()),
                unsafe_allow_html=True,
            )

            c = st.columns(5)
            c[0].metric("Active services", f"{active_n}/{len(summaries)}")
            c[1].metric("Runs today (local)", f"{total_runs_today:,}")
            c[2].metric("Artifacts today", f"{artifacts_today:,}", delta=f"{artifacts_lifetime:,} lifetime" if artifacts_lifetime else None)
            c[3].metric("Errors", f"{error_n:,}")
            c[4].metric("Latest run age", latest_age, delta=f"{stale_n} stale/no-log" if stale_n else None)

            # [2026-05-17 AUDIT FIX] Table now exposes expected/today pace, rolling
            # 24h success rate, and latency p95. Lifetime success_rate kept but
            # de-emphasized — operator looks at rolling first.
            table_cols = [
                "agent", "enabled", "health", "runs_today", "expected_today", "pace_pct",
                "rolling_24h_n", "rolling_24h_success_rate", "success_rate",
                "failures", "last_done_local", "age", "cadence_min", "cfg_cadence_min",
                "due_in", "next_due_local", "first_due_min",
                "enable_knob", "interval_knob", "offset_knob", "extra_knobs",
                "avg_duration_s", "p95_duration_s", "artifacts", "report", "log",
                "command", "purpose",
            ]
            for col in table_cols:
                if col not in summaries.columns:
                    summaries[col] = None
            display = summaries[table_cols].copy()
            display["enabled"] = display["enabled"].apply(_agent_bool_text)
            display["runs_today"] = display["runs_today"].apply(lambda v: "-" if pd.isna(v) else f"{int(v):,}")
            display["expected_today"] = display["expected_today"].apply(
                lambda v: "-" if pd.isna(v) else (f"{float(v):.1f}" if float(v) < 10 else f"{float(v):.0f}")
            )
            # [2026-05-31 FIX] Pace is now schedule adherence in [0, 100%]: 100% = ran
            # within the last cadence (on schedule), falling as the agent goes overdue.
            # 🟢 on schedule (≤1.5 cadences late), 🟡 slipping (1.5–3 cadences late),
            # 🔴 overdue (>3 cadences late ≈ the STALE threshold). String column because
            # Streamlit NumberColumn has no per-row colour API.
            def _pace_pill(v):
                if pd.isna(v):
                    return "not due"
                # Round before threshold compare so FP noise doesn't flip a borderline.
                p = round(float(v) * 100.0)
                if p >= 66:
                    dot = "🟢"
                elif p >= 33:
                    dot = "🟡"
                else:
                    dot = "🔴"
                return f"{dot} {p}%"
            display["pace_pct"] = display["pace_pct"].apply(_pace_pill)
            display["rolling_24h_n"] = display["rolling_24h_n"].apply(lambda v: "-" if pd.isna(v) else f"{int(v):,}")
            display["rolling_24h_success_rate"] = display["rolling_24h_success_rate"].apply(
                lambda v: "-" if pd.isna(v) else f"{float(v) * 100:.0f}%"
            )
            display["success_rate"] = display["success_rate"].apply(lambda v: f"{float(v) * 100:.0f}%")
            display["avg_duration_s"] = display["avg_duration_s"].apply(lambda v: "-" if pd.isna(v) else f"{float(v):.1f}s")
            display["p95_duration_s"] = display["p95_duration_s"].apply(lambda v: "-" if pd.isna(v) else f"{float(v):.1f}s")
            display["cadence_min"] = display["cadence_min"].apply(_fmt_minutes)
            display["cfg_cadence_min"] = display["cfg_cadence_min"].apply(_fmt_minutes)
            display["first_due_min"] = display["first_due_min"].apply(_fmt_minutes)
            display = display.rename(columns={
                "enabled": "enabled",
                "runs_today": "runs (today)",
                "expected_today": "expected",
                "pace_pct": "pace",
                "rolling_24h_n": "runs (24h)",
                "rolling_24h_success_rate": "ok % (24h)",
                "success_rate": "ok % (life)",
                "cadence_min": "cadence",
                "cfg_cadence_min": "cfg cadence",
                "due_in": "due in",
                "next_due_local": "next due",
                "first_due_min": "first due",
                "enable_knob": "enable knob",
                "interval_knob": "interval knob",
                "offset_knob": "offset knob",
                "extra_knobs": "extra knobs",
                "avg_duration_s": "avg dur",
                "p95_duration_s": "p95 dur",
                "artifacts": "artifacts (today)",
            })
            st.dataframe(display, width="stretch", hide_index=True, height=388)

            chart_df = summaries[summaries["key"] != "p5_dashboard_refresh"].copy()
            if not chart_df.empty:
                chart_df["runs_today"] = pd.to_numeric(chart_df["runs_today"], errors="coerce").fillna(0)
                chart_df["artifacts"] = pd.to_numeric(chart_df["artifacts"], errors="coerce").fillna(0)
                row = st.columns(2)
                with row[0]:
                    chart_header("Runs today by agent", "Completed support-agent runs in the current UTC day.")
                    ch = alt.Chart(chart_df).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3, color=GREEN).encode(
                        x=alt.X("runs_today:Q", title="runs today"),
                        y=alt.Y("agent:N", sort="-x", title=None),
                        tooltip=["agent:N", "runs_today:Q", "runs:Q", "health:N"],
                    )
                    st.altair_chart(apply_chart_theme(ch, height=230), width="stretch")
                with row[1]:
                    chart_header("Artifacts produced", "Output file lines emitted by completed support-agent runs.")
                    ch = alt.Chart(chart_df).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3, color=NEUTRAL).encode(
                        x=alt.X("artifacts:Q", title="artifacts"),
                        y=alt.Y("agent:N", sort="-x", title=None),
                        tooltip=["agent:N", "artifacts:Q", "runs:Q"],
                    )
                    st.altair_chart(apply_chart_theme(ch, height=230), width="stretch")

            # [2026-05-30] Activity timeline (last 24h) — when each agent actually fired.
            # Each tick is a completed run; red = rc!=0/timeout. Even spacing = healthy
            # cadence; a gap = a stall. This is the at-a-glance "is everything firing on
            # time?" view the count bars can't show. Defensive: never breaks the tab.
            try:
                tl = pd.DataFrame(snap["runs"])
                if not tl.empty and "done_ts" in tl.columns:
                    tl = tl.dropna(subset=["done_ts"]).copy()
                    cutoff = now - pd.Timedelta(hours=24)
                    tl = tl[tl["done_ts"] >= cutoff]
                if not tl.empty:
                    chart_header(
                        "Activity timeline (24h)",
                        "Each tick = one completed run; red = rc≠0 or timeout. Even spacing "
                        "means the cadence is being respected; a gap is a stall.",
                    )
                    tl["when"] = tl["done_ts"].apply(lambda ts: ts.tz_convert(TZ).tz_localize(None))
                    tl["when_local"] = tl["done_ts"].apply(lambda ts: ts.tz_convert(TZ).strftime("%m-%d %H:%M:%S"))

                    def _run_status(r):
                        try:
                            return "fail" if (int(float(r["rc"])) != 0 or bool(r["timeout"])) else "ok"
                        except Exception:
                            return "ok"

                    tl["status"] = tl.apply(_run_status, axis=1)
                    n_agents = max(1, int(tl["agent_label"].nunique()))
                    tline = alt.Chart(tl).mark_tick(thickness=2, size=15).encode(
                        x=alt.X("when:T", title="time (local · last 24h)"),
                        y=alt.Y("agent_label:N", sort="ascending", title=None),
                        color=alt.Color(
                            "status:N",
                            scale=alt.Scale(domain=["ok", "fail"], range=[GREEN, "#d62728"]),
                            legend=alt.Legend(title=None, orient="top"),
                        ),
                        tooltip=["agent_label:N", "when_local:N", "rc:Q", "timeout:N"],
                    )
                    st.altair_chart(apply_chart_theme(tline, height=max(150, 30 * n_agents)),
                                    width="stretch")
            except Exception:
                pass

    with detail_tab:
        if summaries.empty:
            st.caption("No agent records yet.")
        else:
            section("Recent agent runs", "Newest completed runs first. rc=0 and timeout=False is healthy.")
            runs = pd.DataFrame(snap["runs"])
            if runs.empty:
                st.caption("No completed support-agent runs parsed yet.")
            else:
                runs["done_local"] = runs["done_ts"].apply(lambda ts: ts.tz_convert(TZ).strftime("%m-%d %H:%M:%S") if pd.notna(ts) else "-")
                runs["start_local"] = runs["start_ts"].apply(lambda ts: ts.tz_convert(TZ).strftime("%m-%d %H:%M:%S") if pd.notna(ts) else "-")
                runs["duration"] = runs["duration_s"].apply(lambda v: "-" if pd.isna(v) else f"{float(v):.1f}s")
                # [2026-05-17] Relative-age column so operator doesn't have to mentally
                # compute "now - done_ts". Uses the shared _fmt_age helper.
                runs["age"] = runs["done_ts"].apply(
                    lambda ts: _fmt_age((now - ts).total_seconds()) if pd.notna(ts) else "-"
                )
                show = runs[["agent_label", "age", "start_local", "done_local", "rc", "timeout", "duration", "artifact_count", "log"]].head(40)
                st.dataframe(show, width="stretch", hide_index=True, height=360)

            section("Data and ML hygiene", "Latest inventory/candidate files written by Hygiene Curator. Archive actions remain report-only unless explicitly enabled in config.")
            inv, hygiene = load_agent_hygiene_snapshot()
            h = st.columns(4)
            h[0].metric("ML inventory rows", f"{int(hygiene.get('inventory_rows') or 0):,}")
            h[1].metric("Inventory size", f"{float(hygiene.get('inventory_size_mb') or 0):.1f} MB")
            h[2].metric("Archive candidates", f"{int(hygiene.get('archive_candidates') or 0):,}")
            h[3].metric("Never-touch rows", f"{int(hygiene.get('never_touch') or 0):,}")
            if not inv.empty:
                inv_show = inv.copy()
                cols = [c for c in ("class", "artifact_class", "path", "relative_path", "size_bytes", "modified_utc", "reason") if c in inv_show.columns]
                if not cols:
                    cols = list(inv_show.columns)[:8]
                st.dataframe(inv_show[cols].head(60), width="stretch", hide_index=True, height=320)

            artifacts = pd.DataFrame(snap["artifacts"])
            if not artifacts.empty:
                section("Latest artifacts", "Recent output paths reported by support agents.")
                artifacts["run_done_local"] = artifacts["run_done"].apply(lambda ts: ts.tz_convert(TZ).strftime("%m-%d %H:%M:%S") if pd.notna(ts) else "-")
                st.dataframe(
                    artifacts[["agent", "kind", "run_done_local", "path"]].head(35),
                    width="stretch",
                    hide_index=True,
                    height=300,
                )

            p5_rows = pd.DataFrame(snap.get("p5_rows") or [])
            if not p5_rows.empty:
                section("P5 dashboard refresh tail", "Most recent PM1.0/macro context writes from run_logs/p5_dashboard_refresh.log.")
                st.dataframe(p5_rows.iloc[::-1], width="stretch", hide_index=True, height=240)

            # [DA01 2026-05-31] Compact multi-timeframe bias summary — kept at the BOTTOM
            # of the tab so it stays out of the way; the detailed table is collapsed.
            st.divider()
            _render_mtf_bias_panel(vdir)
        st.caption(
            f"Snapshot refreshed {now.tz_convert(TZ).strftime('%m-%d %H:%M:%S %Z')} from run_logs and PRL/ML_ARCHIVE."
        )

def render_knobs_tab() -> None:
    """Operator-facing toggle panel for the whitelisted PS/ML knobs
    (config._KNOB_OVERRIDE_REGISTRY — 56 as of 2026-07-08; count shown live).

    Writes `P5/knob_overrides.json` and tells the operator to restart. We
    do NOT auto-reload — the bot reads overrides ONCE at module load, so
    mid-decision knob flips can't sneak in. The whitelist + bool-only
    contract lives in config._KNOB_OVERRIDE_REGISTRY.

    Read-only on `CFG` itself: this tab never mutates live config; the
    JSON is the persistent layer the bot picks up on the next restart.
    """
    import json as _json
    section(
        "Knobs · PS/ML toggles",
        "Persistent toggles for the whitelisted live-path knobs (count in the "
        "metric below — sourced live from config, never hardcoded). "
        "Saves settings for the next managed bot restart. "
        "Numeric / Decimal calibration knobs still require source edits.",
    )

    # Import fresh so dashboard reload picks up registry changes.
    try:
        from importlib import reload as _reload
        import config as _config_mod
        _reload(_config_mod)
        registry = _config_mod._KNOB_OVERRIDE_REGISTRY
        allowed = _config_mod._KNOB_OVERRIDE_ALLOWED
        applied_at_load = _config_mod._KNOB_OVERRIDES_APPLIED
        live_cfg = _config_mod.CFG
    except Exception as e:
        st.error(f"Couldn't load config registry: {e}")
        return

    override_path = ROOT / "P5" / "knob_overrides.json"
    persisted: dict = {}
    if override_path.exists():
        try:
            persisted = _json.loads(override_path.read_text(encoding="utf-8"))
            if not isinstance(persisted, dict):
                persisted = {}
        except Exception:
            persisted = {}

    n_total = len(registry)
    n_overridden = sum(1 for k in allowed if k in persisted)
    n_off = sum(1 for k in allowed if getattr(live_cfg, k, False) is False)
    n_on = sum(1 for k in allowed if getattr(live_cfg, k, False) is True)
    c = st.columns(4)
    c[0].metric("Whitelisted knobs", f"{n_total}")
    c[1].metric("Next start OFF", f"{n_off}",
                help="Source plus saved overrides; these may differ from the running bot.")
    c[2].metric("Next start ON", f"{n_on}")
    c[3].metric("Persisted overrides", f"{n_overridden}",
                help="Saved override file; the bot reads it only at startup.")

    # [DAILY AUDIT FIX S152] Reloading dashboard Config cannot prove bot values.
    from sidecar.knob_evidence import read_knob_receipt
    startup_receipt = read_knob_receipt(ROOT, as_of=time.time())
    startup_values = startup_receipt['values']
    if startup_receipt['valid']:
        st.caption(f"Recorded at verified bot startup: {startup_receipt['bot_version']} · "
                   f"PID {startup_receipt['pid']}. Branch activity is separate from ON/OFF.")
        changed_since_start = [dict(knob=k, recorded_startup=startup_values[k],
                                   next_start=getattr(live_cfg, k, False))
                               for k in sorted(allowed) if k in startup_values
                               and startup_values[k] != getattr(live_cfg, k, False)]
        if changed_since_start:
            st.info('Saved settings differ from the recorded bot startup; a managed restart is required.')
            st.dataframe(pd.DataFrame(changed_since_start), width='stretch', hide_index=True)
    else:
        st.caption('Bot startup knob inventory unavailable; the settings below describe the next start.')

    if applied_at_load:
        st.caption(
            "Loaded by this dashboard from the saved override file: "
            + ", ".join(f"`{k}`: {v['from']} → {v['to']}"
                        for k, v in applied_at_load.items())
        )

    # Functional grouping — matches SPRINTS.md and config._KNOB_OVERRIDE_REGISTRY.
    group_order = [
        ("entry", "🎯 Entry · when to take a trade",
         "Recommenders + rescues that add candidates or adjust their score BEFORE the orchestrator ranks."),
        ("exit", "🚪 Exit · when to close a trade",
         "Sidecar exit rules + ML recommenders + PM-backed timing. Sits below capital gates (EMERGENCY/STOP)."),
        ("sizing", "📏 Sizing · how big each trade is",
         "Multipliers on `usd_target` after the orchestrator picks. Bounded; the 5 hard gates still gate above."),
        ("discretion", "👤 Operator discretion",
         "Your-hand-on-the-wheel inputs. X-Factor weights and the PM uncertainty rescue."),
        ("quality_filters", "🛡️ Quality filters · rollback paths",
         "Hard pre-trade filters. Default ON; flip OFF only as a diagnostic / rollback when a filter regresses."),
        ("ml_brain", "🤖 ML brain · rollback paths",
         "Live ML reject/overfilter advisory + its auto-refresh. Default ON; flip OFF disables the ML brain entirely."),
        # [V8.1 dashboard FIX 2026-05-30] ev_brain was in the registry but missing
        # here, so the V8.0 main ranker (ev_brain_rank_enable) never rendered.
        ("ev_brain", "🧠 EV-brain · expected-value ranker (V8.0 main brain)",
         "Ranks surviving candidates by expected net-after-fee bps (replaces the legacy adj() heuristic). "
         "Shadow telemetry + the master rank switch + an optional ML expert tilt."),
    ]

    # Build a CLEAN Config once so we can compare against source defaults
    # for the "Reset to defaults" master action per group.
    try:
        source_default = _config_mod.Config()
    except Exception:
        source_default = None

    # ── on_change callbacks (run BEFORE the next render, so they can
    # mutate widget session-state for the next pass) ──
    def _knob_master_on_change(group_key: str, members_keys_list: list) -> None:
        master_val = bool(st.session_state.get(f"knob_master_{group_key}", False))
        for kk in members_keys_list:
            st.session_state[f"knob_toggle_{kk}"] = master_val

    def _knob_child_on_change(group_key: str, members_keys_list: list) -> None:
        # Sync master to reflect "all children agree" — leaves it OFF on mixed.
        all_on_now = all(
            bool(st.session_state.get(f"knob_toggle_{kk}", False))
            for kk in members_keys_list
        )
        st.session_state[f"knob_master_{group_key}"] = all_on_now

    # Initialize child widget session-state from live CFG on first render
    # (Streamlit's `value=` only applies once a widget key exists, so we seed
    # the keys ourselves rather than fight the widget state machine).
    # [V8.1 dashboard FIX 2026-05-30] Re-seed whenever the bot's EFFECTIVE knob
    # state changes (first load OR a restart that rewrote knob_overrides.json).
    # The old "seed once if missing" logic kept a STALE Streamlit session value,
    # which made the toggles show every knob OFF even when the bot had them ON.
    # Snapshot-keyed so it only re-seeds on a real state change (never clobbers
    # an in-progress edit, since the snapshot is stable until the file changes).
    _cfg_snapshot = {k: bool(getattr(live_cfg, k, False)) for k in allowed}
    if st.session_state.get("_knob_cfg_snapshot") != _cfg_snapshot:
        for knob in allowed:
            st.session_state[f"knob_toggle_{knob}"] = _cfg_snapshot[knob]
        # Drop stale master checkboxes so they recompute from the fresh children.
        for _g in set(e[1] for e in registry):
            st.session_state.pop(f"knob_master_{_g}", None)
        st.session_state["_knob_cfg_snapshot"] = _cfg_snapshot

    for group_key, group_title, group_help in group_order:
        members = [e for e in registry if e[1] == group_key]
        if not members:
            continue
        members_keys = [m[0] for m in members]

        pending_on = sum(
            1 for k in members_keys
            if bool(st.session_state.get(f"knob_toggle_{k}", False))
        )
        all_on = pending_on == len(members_keys)
        all_off = pending_on == 0

        master_wkey = f"knob_master_{group_key}"
        if master_wkey not in st.session_state:
            st.session_state[master_wkey] = all_on

        header_state = (
            "🟢 all ON" if all_on
            else ("🔴 all OFF" if all_off else f"🟡 {pending_on}/{len(members_keys)} ON")
        )
        with st.expander(f"{group_title}  ·  {header_state}", expanded=False):
            st.caption(group_help)

            master_col, all_off_col, reset_col = st.columns([2, 1, 1])
            with master_col:
                st.checkbox(
                    "Master · force this whole group ON",
                    key=master_wkey,
                    on_change=_knob_master_on_change,
                    args=(group_key, members_keys),
                    help="Tick to force EVERY knob in this group ON. "
                         "Untick to force every knob OFF. "
                         "Auto-unticks when individual toggles disagree.",
                )
            with all_off_col:
                if st.button("All OFF",
                             key=f"knob_alloff_{group_key}",
                             help="Force every knob in this group OFF.",
                             width="stretch"):
                    for k in members_keys:
                        st.session_state[f"knob_toggle_{k}"] = False
                    st.session_state[master_wkey] = False
                    st.rerun()
            with reset_col:
                if st.button("Reset defaults",
                             key=f"knob_reset_{group_key}",
                             disabled=(source_default is None),
                             help="Set every knob in this group back to its source default.",
                             width="stretch"):
                    for k in members_keys:
                        st.session_state[f"knob_toggle_{k}"] = bool(
                            getattr(source_default, k, False)
                        )
                    st.session_state[master_wkey] = all(
                        bool(getattr(source_default, k, False)) for k in members_keys
                    )
                    st.rerun()

            st.markdown("")
            for knob, _grp, desc, gate in members:
                effective = bool(getattr(live_cfg, knob, False))
                is_persisted = knob in persisted
                cols = st.columns([3, 1])
                with cols[0]:
                    state_pill = "Next start: 🟢 ON" if effective else "Next start: 🔴 OFF"
                    recorded = startup_values.get(knob)
                    if type(recorded) is bool:
                        state_pill += ' · bot startup: ' + ('ON' if recorded else 'OFF')
                    persist_marker = " · 📌 persisted" if is_persisted else " · source default"
                    st.markdown(f"**`{knob}`** &nbsp; {state_pill}{persist_marker}")
                    st.caption(desc)
                    st.caption(f"_Gate:_ {gate}")
                with cols[1]:
                    st.toggle(
                        "Enabled",
                        key=f"knob_toggle_{knob}",
                        on_change=_knob_child_on_change,
                        args=(group_key, members_keys),
                        help="Toggle this knob in the pending override set. "
                             "Click 'Save changes' below to persist.",
                    )

    pending = {
        k: bool(st.session_state.get(f"knob_toggle_{k}",
                                     getattr(live_cfg, k, False)))
        for k in allowed
    }

    diff_rows = []
    for knob in allowed:
        cur = bool(getattr(live_cfg, knob, False))
        new = bool(pending.get(knob, cur))
        if cur != new:
            diff_rows.append({"knob": knob, "current": cur, "new": new})

    if diff_rows:
        st.markdown("#### Pending changes")
        st.dataframe(pd.DataFrame(diff_rows), width="stretch", hide_index=True)
    else:
        st.caption("No unsaved changes — toggles match the saved next-start settings.")

    save_col, clear_col, reset_col = st.columns(3)
    with save_col:
        if st.button("💾 Save changes",
                     disabled=(not diff_rows or source_default is None),
                     help="Writes P5/knob_overrides.json. Restart bot to apply."):
            # Persist ONLY entries that differ from source default. This
            # keeps the override file minimal — when an operator flips a
            # knob back to its source default, we delete it from the JSON.
            try:
                next_overrides = {}
                for knob in allowed:
                    new = bool(pending.get(knob, getattr(live_cfg, knob, False)))
                    src_default = bool(getattr(source_default, knob, False))
                    if new != src_default:
                        next_overrides[knob] = new
                override_path.parent.mkdir(parents=True, exist_ok=True)
                override_path.write_text(
                    _json.dumps(next_overrides, indent=2, sort_keys=True),
                    encoding="utf-8",
                )
                st.success(f"Wrote {override_path.relative_to(ROOT)} with "
                           f"{len(next_overrides)} override(s). "
                           f"**Restart `python3 main.py` to apply.**")
            except Exception as e:
                st.error(f"Failed to write override file: {e}")
    with clear_col:
        if st.button("↩️ Discard pending",
                     help="Reset all toggles to the bot's current effective state."):
            # Mutate widget session-state directly so the toggles + master
            # checkboxes re-read live_cfg on the next render.
            for k in allowed:
                st.session_state[f"knob_toggle_{k}"] = bool(getattr(live_cfg, k, False))
            for group_key, *_rest in group_order:
                members_k = [e[0] for e in registry if e[1] == group_key]
                if members_k:
                    st.session_state[f"knob_master_{group_key}"] = all(
                        bool(getattr(live_cfg, k, False)) for k in members_k
                    )
            st.rerun()
    with reset_col:
        if st.button("🗑️ Clear ALL overrides",
                     help="Delete P5/knob_overrides.json — restart returns to source defaults."):
            try:
                if override_path.exists():
                    override_path.unlink()
                    st.success("Override file deleted. Restart returns to source defaults.")
                else:
                    st.info("No override file to clear.")
            except Exception as e:
                st.error(f"Failed to clear: {e}")

    if override_path.exists():
        with st.expander(f"Current `P5/knob_overrides.json` ({override_path.stat().st_size} bytes)"):
            try:
                st.code(override_path.read_text(encoding="utf-8"), language="json")
            except Exception as e:
                st.warning(f"Couldn't read: {e}")

    st.caption(
        "**Safety:** the override layer is whitelist-gated (only the 26 knobs above) and "
        "bool-only. Numeric / Decimal calibration knobs (thresholds, weights, floors) still "
        "require source edits. Auto-reload is disabled to prevent mid-decision knob flips."
    )


def render_phase_d_tab(vdir: Path, cur_df: pd.DataFrame):
    """Psychology — behavioural sidecar dashboard tab.

    Mirrors the Macro Pulse tab structure: status pill row → hero cards → price /
    label overlay → timelines → latency panel → recent events. Log-only;
    this tab never shows live P&L or touches trading state.
    """
    psych_df  = _phase_d_rows(cur_df, "PSYCH")
    ou_df     = _phase_d_rows(cur_df, "OU_EST")
    hawk_df   = _phase_d_rows(cur_df, "HAWKES_EST")
    regime_df = _phase_d_rows(cur_df, "PSYCH_REGIME")  # [V7.8.6 PM-S9f] canonical 3-state output
    hb_df     = cur_df[cur_df.get("code") == "HB"] if cur_df is not None and not cur_df.empty else pd.DataFrame()

    section(
        "Psychology · market-tape behavioural read",
        "Tape-state classifier (PSYCH) + mean-reversion estimator (OU) + self-exciting flow detector (HAWKES). The 8 raw labels are collapsed into a 3-state regime (Bullish / Neutral / Bearish) plus signed direction and bounded intensity — that's the canonical feed to the bot's brain (V7.8.6 PM-S9).",
    )

    # Status pill row
    psych_live = not psych_df.empty
    ou_live    = not ou_df.empty
    hawk_live  = not hawk_df.empty
    regime_live = not regime_df.empty
    st.markdown(
        f"{pill('REGIME ' + ('LIVE' if regime_live else 'IDLE'), 'green' if regime_live else 'grey')} "
        f"{pill('PSYCH ' + ('LIVE' if psych_live else 'IDLE'), 'green' if psych_live else 'grey')} "
        f"{pill('OU ' + ('LIVE' if ou_live else 'IDLE'), 'green' if ou_live else 'grey')} "
        f"{pill('HAWKES ' + ('LIVE' if hawk_live else 'IDLE'), 'green' if hawk_live else 'grey')}",
        unsafe_allow_html=True,
    )

    # [V7.8.6 PM-S9f] Regime hero strip — the simplified output the brain reads.
    if regime_live:
        try:
            last_reg = regime_df.iloc[-1]
            r_state = str(last_reg.get("state", "—")).upper()
            try:
                r_dir = int(last_reg.get("dir", "0"))
            except Exception:
                r_dir = 0
            try:
                r_int = float(last_reg.get("intensity", "0"))
            except Exception:
                r_int = 0.0
            r_primary = str(last_reg.get("primary", "—"))
            try:
                r_conf = float(last_reg.get("conf", "0"))
            except Exception:
                r_conf = 0.0
            r_trans = str(last_reg.get("transition", "0")) == "1"
            state_colour = _REGIME_STATE_COLOURS.get(r_state, NEUTRAL)
            arrow = _REGIME_DIR_GLYPH.get(r_dir, "·")
            # [2026-05-17 WORDING] Plain-English direction labels.
            dir_word = {1: "long bias", 0: "no bias", -1: "short bias"}.get(r_dir, "—")
            transition_badge = "  ·  regime change" if r_trans else ""
            # [2026-05-17 WORDING] Plain-English state label (Bullish/Neutral/Bearish).
            state_friendly = regime_friendly(r_state)
            primary_friendly = psych_label_friendly(r_primary)
            st.markdown(
                f"<div style='display:flex;gap:16px;align-items:center;padding:14px 18px;"
                f"border:1px solid #2a2f36;border-radius:8px;background:#171b21;margin:8px 0 12px 0;'>"
                f"<div style='font-size:22px;font-weight:700;color:{state_colour};'>"
                f"{arrow}&nbsp;{html.escape(state_friendly)}</div>"
                f"<div style='color:#c9ced6;'>{html.escape(dir_word)}{html.escape(transition_badge)}</div>"
                f"<div style='flex:1;'></div>"
                f"<div style='color:#8a8f96;font-size:12px;'>from {html.escape(primary_friendly)} · conf {r_conf:.2f}</div>"
                f"</div>",
                unsafe_allow_html=True,
            )
            st.markdown(bar(r_int, state_colour), unsafe_allow_html=True)
            st.caption(
                f"intensity {r_int:.2f} — confidence × feature severity blend; "
                f"under V7.8.6 PM-S9 this is the simplified output that feeds the brain "
                f"(consumers migrate to it under PM-S9a/b/c/d/e)."
            )
        except Exception:
            pass

    # ---- hero cards: latest verdict of each sidecar ----
    section("Latest verdicts", "Most recent read from each advisor. The coloured confidence bar under each card is the rule-tree score (PSYCH), the fit R² (OU), or the branching ratio n̂ (HAWKES).")
    st.markdown("<div class='ctx-grid'>", unsafe_allow_html=True)
    cols = st.columns(3)

    # Psychology card
    with cols[0]:
        if psych_live:
            last = psych_df.iloc[-1]
            label = str(last.get("label", "—")).upper()
            conf_raw = last.get("conf", "0")
            try:
                conf = float(conf_raw)
            except Exception:
                conf = 0.0
            sub = (
                f"raw label {label} · r3={last.get('r3','—')} · vol_r={last.get('vol_r','—')} · "
                f"atr_r={last.get('atr_r','—')} · rsi={last.get('rsi','—')}"
            )
            # [2026-05-17 WORDING] Show the plain-English label on the card;
            # raw label moved into the sub-line for reference.
            render_ctx_card(
                "Tape",
                psych_label_friendly(label),
                sub,
                _phase_d_label_pill_cls(label),
            )
            st.markdown(bar(conf, _PSYCH_LABEL_COLOURS.get(label, NEUTRAL)), unsafe_allow_html=True)
            st.caption(f"confidence {conf:.2f}  ·  reason {last.get('reason','—')}  ·  took {last.get('took_ms','—')}ms")
        else:
            render_ctx_card("Psychology", "—", "No PSYCH rows yet for this session.", "grey")

    # OU card
    with cols[1]:
        if ou_live:
            last = ou_df.iloc[-1]
            mr = str(last.get("mr", "0"))
            hl = last.get("half_life_s", "—")
            r2_raw = last.get("r2", "0")
            try:
                r2 = float(r2_raw) if r2_raw != "-" else 0.0
            except Exception:
                r2 = 0.0
            sub = (
                f"θ={last.get('theta','—')} · μ={last.get('mu','—')} · "
                f"σ={last.get('sigma','—')} · n={last.get('n','—')}"
            )
            mr_label = "MEAN-REVERT" if mr == "1" else "TREND / RW"
            mr_cls = "green" if mr == "1" else "grey"
            render_ctx_card(
                "OU estimator",
                mr_label,
                sub,
                mr_cls,
            )
            st.markdown(bar(max(0.0, min(1.0, r2)), GREEN if mr == "1" else NEUTRAL), unsafe_allow_html=True)
            st.caption(f"R² {r2:.2f}  ·  half-life {hl}s  ·  took {last.get('took_ms','—')}ms")
        else:
            render_ctx_card("OU estimator", "—", "No OU_EST rows yet for this session.", "grey")

    # Hawkes card
    with cols[2]:
        if hawk_live:
            last = hawk_df.iloc[-1]
            herd = str(last.get("herd", "0"))
            dir_v = str(last.get("dir", "0"))
            try:
                n_val = float(last.get("n", "0"))
            except Exception:
                n_val = 0.0
            sub = (
                f"μ={last.get('mu','—')} · α={last.get('alpha','—')} · "
                f"β={last.get('beta','—')} · vmr={last.get('vmr','—')}"
            )
            if herd == "1":
                dir_txt = {"1": "BUY-HERD", "-1": "SELL-HERD", "0": "MIXED"}.get(dir_v, "HERD")
                card_cls = "green" if dir_v == "1" else ("red" if dir_v == "-1" else "grey")
            else:
                dir_txt = "INDEPENDENT"
                card_cls = "grey"
            render_ctx_card(
                "Hawkes detector",
                dir_txt,
                sub,
                card_cls,
            )
            bar_col = GREEN if dir_v == "1" and herd == "1" else (RED if dir_v == "-1" and herd == "1" else NEUTRAL)
            st.markdown(bar(max(0.0, min(1.0, n_val)), bar_col), unsafe_allow_html=True)
            st.caption(f"n̂ {n_val:.2f}  ·  took {last.get('took_ms','—')}ms")
        else:
            render_ctx_card("Hawkes detector", "—", "No HAWKES_EST rows yet for this session.", "grey")
    st.markdown("</div>", unsafe_allow_html=True)

    # ---- Price × regime overlay — the hero chart ----
    section(
        "Price × psychology",
        "ETH-USDT price with the 3-state regime painted as a coloured strip. Green = Bullish (tradeable conviction), grey = Neutral (wait), red = Bearish (defensive). When PSYCH_REGIME rows aren't present the chart falls back to the legacy 8-label strip.",
    )
    ch = _phase_d_price_label_chart(psych_df, hb_df, height=280, regime_df=regime_df)
    if ch is not None:
        st.altair_chart(ch, width="stretch")
    else:
        st.caption("Need at least one PSYCH_REGIME (or PSYCH) row plus matching HB rows in the current session.")

    # ---- Session rollup — single-line health summary ----
    stats = _phase_d_session_stats(psych_df, ou_df, hawk_df)
    section(
        "Session rollup",
        "Dominant regime, OU mean-reversion hit rate, Hawkes herding frequency, and longest consecutive label run. The Week-4 correlation analysis will cross these against closed-trade outcomes.",
    )
    st.markdown("<div class='ctx-grid'>", unsafe_allow_html=True)
    scols = st.columns(4)
    with scols[0]:
        dom = stats["dominant_label"]
        render_ctx_card(
            "Dominant label",
            dom,
            f"{stats['dominant_pct']*100:.0f}% of {stats['total_psych']} PSYCH rows",
            _phase_d_label_pill_cls(dom),
        )
    with scols[1]:
        render_ctx_card(
            "OU · mean-reverting %",
            f"{stats['mr_pct']*100:.0f}%",
            f"Over {stats['total_ou']} OU_EST rows",
            "green" if stats['mr_pct'] > 0.30 else "grey",
        )
    with scols[2]:
        render_ctx_card(
            "HAWKES · herding %",
            f"{stats['herd_pct']*100:.0f}%",
            f"Over {stats['total_hawkes']} HAWKES_EST rows",
            "green" if stats['herd_pct'] > 0.30 else "grey",
        )
    with scols[3]:
        render_ctx_card(
            "Longest run",
            f"{stats['longest_run_label']} × {stats['longest_run_n']}",
            "Consecutive-tick streak of the same label",
            _phase_d_label_pill_cls(stats['longest_run_label']),
        )
    st.markdown("</div>", unsafe_allow_html=True)

    # [2026-05-17 AUDIT FIX] Today-vs-7d PSYCH calibration drift + ACCEPTANCE
    # escalation rate. Surfaces label-distribution drift that could indicate
    # threshold drift (e.g., PANIC firing 3pp more than usual = check the
    # vol_ratio threshold). Also tracks how often the regime mapper's
    # ACCEPTANCE-at-extreme escalation rule actually fires.
    section(
        "Calibration drift · today vs 7d",
        "Label distribution drift versus the rolling 7-day window. Flags labels "
        "firing materially more (or less) than usual — often a calibration "
        "signal worth investigating.",
    )
    _render_psych_today_vs_7d_panel()

    # ---- Psychology: label distribution + confidence timeline (equal width) ----
    PANEL_H = 200
    rc = st.columns(2)
    with rc[0]:
        section("Psychology · label distribution", "Count of each rule-tree verdict in this session. Bars coloured by label family (green = permissive, red/amber = warning).")
        ch = _phase_d_psych_distribution_chart(psych_df, height=PANEL_H)
        if ch is not None:
            st.altair_chart(ch, width="stretch")
        else:
            st.caption("No PSYCH rows yet for this session.")
    with rc[1]:
        section("Psychology · confidence over time", "Rule-tree confidence per verdict. 0.30 = no rule fired; 0.73 = 2 of 3 sub-conditions; 0.95 = 3 of 3.")
        if not psych_df.empty and "conf" in psych_df.columns:
            psych_df["conf"] = pd.to_numeric(psych_df["conf"], errors="coerce")
            ch = _phase_d_timeline_chart(psych_df, "conf", "confidence", color=GREEN, height=PANEL_H, domain=[0, 1])
            if ch is not None:
                st.altair_chart(ch, width="stretch")
            else:
                st.caption("Confidence not parseable in current rows.")
        else:
            st.caption("No PSYCH rows yet for this session.")

    # ---- OU estimator: primary metric + AR(1) slope (always populated) ----
    rc2 = st.columns(2)
    with rc2[0]:
        # Half-life is the interpretive metric we want, but when the regime is
        # trending (b ≥ 1 or near-unit-root) the estimator writes "-" into
        # half_life_s. Detect that and fall back to the AR(1) slope, which is
        # always populated and carries the same information: closer to 0 =
        # fast reversion, closer to 1 = random-walk / trend.
        hl_series = pd.to_numeric(ou_df["half_life_s"], errors="coerce") if (not ou_df.empty and "half_life_s" in ou_df.columns) else pd.Series(dtype=float)
        hl_live = hl_series.notna().sum() >= 2 if not hl_series.empty else False
        if hl_live:
            section("OU · half-life (seconds)", "Time for the series to revert halfway to its long-run mean. Shorter = faster reversion.")
            view = ou_df.copy()
            view["half_life_s"] = pd.to_numeric(view["half_life_s"], errors="coerce")
            ch = _phase_d_timeline_chart(view, "half_life_s", "half-life (s)", color=GREEN, height=PANEL_H)
            if ch is not None:
                st.altair_chart(ch, width="stretch")
            else:
                st.caption("No parseable half-life values yet.")
        else:
            section("OU · AR(1) slope (b)", "Closer to 0 = fast mean-reversion. Closer to 1 = random-walk / trending. Shown when every current row is non-mean-reverting (half-life unresolved).")
            if not ou_df.empty and "b" in ou_df.columns:
                view = ou_df.copy()
                view["b"] = pd.to_numeric(view["b"], errors="coerce")
                ch = _phase_d_timeline_chart(view, "b", "slope b", color=NEUTRAL, height=PANEL_H, domain=[0, 1.05])
                if ch is not None:
                    st.altair_chart(ch, width="stretch")
                else:
                    st.caption("AR(1) slope not parseable — restart required to pick up OU fix (b field is new).")
            else:
                st.caption("No OU_EST rows yet for this session.")
    with rc2[1]:
        section("OU · fit quality (R²)", "AR(1) OLS goodness-of-fit. Higher = the series behaves more like a well-defined AR(1) process.")
        if not ou_df.empty:
            view = ou_df.copy()
            view["r2"] = pd.to_numeric(view["r2"], errors="coerce")
            ch = _phase_d_timeline_chart(view, "r2", "R²", color=NEUTRAL, height=PANEL_H, domain=[0, 1])
            if ch is not None:
                st.altair_chart(ch, width="stretch")
            else:
                st.caption("No parseable R² values yet.")
        else:
            st.caption("No OU_EST rows yet for this session.")

    # ---- Hawkes: branching ratio + variance-to-mean (equal width) ----
    rc3 = st.columns(2)
    with rc3[0]:
        section("Hawkes · branching ratio n̂", "Self-excitation strength. n̂ ≥ 0.5 combined with ρ₁ ≥ 0.30 triggers the herding flag.")
        if not hawk_df.empty:
            view = hawk_df.copy()
            view["n"] = pd.to_numeric(view["n"], errors="coerce")
            ch = _phase_d_timeline_chart(view, "n", "n̂", color=RED, height=PANEL_H, domain=[0, 1])
            if ch is not None:
                st.altair_chart(ch, width="stretch")
            else:
                st.caption("No parseable branching-ratio values yet.")
        else:
            st.caption("No HAWKES_EST rows yet for this session.")
    with rc3[1]:
        section("Hawkes · variance-to-mean (Fano)", "VMR > 1 is the signature of clustering / self-exciting flow. VMR ≈ 1 is pure Poisson arrival.")
        if not hawk_df.empty:
            view = hawk_df.copy()
            view["vmr"] = pd.to_numeric(view["vmr"], errors="coerce")
            ch = _phase_d_timeline_chart(view, "vmr", "VMR", color=NEUTRAL, height=PANEL_H)
            if ch is not None:
                st.altair_chart(ch, width="stretch")
            else:
                st.caption("No parseable VMR values yet.")
        else:
            st.caption("No HAWKES_EST rows yet for this session.")

    # ---- Hot-path latency panel (feasibility gate from spec) ----
    section("Hot-path latency", "Per-call `took_ms` for each advisor. Budget is < 5 ms per psychology indicator; p95 turns red above 10 ms.")
    lcols = st.columns(3)
    for col, df, name, col_hex in (
        (lcols[0], psych_df, "PSYCH",  GREEN),
        (lcols[1], ou_df,    "OU",     NEUTRAL),
        (lcols[2], hawk_df,  "HAWKES", RED),
    ):
        with col:
            if df.empty or "took_ms" not in df.columns:
                render_ctx_card(name, "—", "No rows yet.", "grey")
                continue
            view = df.copy()
            view["took_ms"] = pd.to_numeric(view["took_ms"], errors="coerce")
            view = view.dropna(subset=["took_ms"])
            if view.empty:
                render_ctx_card(name, "—", "No parseable latencies yet.", "grey")
                continue
            last = view["took_ms"].iloc[-1]
            p95 = float(view["took_ms"].quantile(0.95)) if len(view) >= 5 else float(view["took_ms"].max())
            cls = "green" if p95 < 5.0 else ("red" if p95 >= 10.0 else "grey")
            render_ctx_card(name, f"{last:.2f} ms", f"p95 {p95:.2f} ms · n {len(view)}", cls)

    # ---- Recent raw events table ----
    section("Recent advisor events", "Latest 40 PSYCH / OU_EST / HAWKES_EST rows. Raw detail preserved so any verdict can be traced to its features.")
    frames = []
    for df, code in ((psych_df, "PSYCH"), (ou_df, "OU_EST"), (hawk_df, "HAWKES_EST")):
        if df.empty:
            continue
        keep_cols = [c for c in ("ts", "code", "detail") if c in df.columns]
        tmp = df[keep_cols].copy()
        if "code" not in tmp.columns:
            tmp["code"] = code
        frames.append(tmp)
    if frames:
        events = pd.concat(frames, ignore_index=True)
        events["ts"] = pd.to_datetime(events["ts"], errors="coerce", utc=True)
        events = events.dropna(subset=["ts"]).sort_values("ts", ascending=False).head(40)
        st.dataframe(events[["ts", "code", "detail"]], width="stretch", hide_index=True, height=320)
    else:
        st.caption("No psychology indicator rows yet in the current session.")


def render_p5_context_tab(vdir: Path):
    ctx, ctx_path = load_p5_context(str(vdir))
    sig = p5_signal(ctx)
    tqm = load_p5_tqm(str(vdir))
    hist = load_p5_bias_history(str(vdir))
    now = pd.Timestamp.now(tz="UTC")
    ts = pd.to_datetime(ctx.get("ts"), unit="s", errors="coerce", utc=True)
    stale_after = pd.to_datetime(ctx.get("stale_after_ts"), unit="s", errors="coerce", utc=True)
    age_s_ctx = (now - ts).total_seconds() if pd.notna(ts) else None
    stale = bool(pd.isna(stale_after) or stale_after <= now)
    age_txt = f"{int(age_s_ctx)}s old" if age_s_ctx is not None else "age unknown"
    cache_txt = ctx_path if ctx_path else "no cache file found"
    status_cls = "red" if stale else "green" if ctx_path else "grey"
    status_txt = "STALE" if stale else "LIVE CACHE" if ctx_path else "NO CACHE"
    tqm_state = tqm.get("state", "INSUFFICIENT_DATA") if tqm else "INSUFFICIENT_DATA"
    tqm_cls, tqm_summary = _tqm_state_meta(tqm_state)

    section(
        "Macro Pulse · macro context + horizon forecasts",
        "Advisory only — the live bot never reads news in its hot path. "
        "Top half = current macro/news read. Bottom half = MiroFish horizon "
        "forecasts derived from macro context + behavioural microstructure.",
    )
    tqm_label = "Macro alignment · " + tqm_state.replace("_", " ").title()
    tqm_pill_cls = "green" if tqm_cls == "actionable" else ("red" if tqm_cls == "contrarian" else "grey")
    st.markdown(
        f"{pill(status_txt, status_cls)} "
        f"{pill(sig['action'], sig['cls'])} "
        f"{pill(tqm_label, tqm_pill_cls)} "
        f"{pill('advisory only', 'grey')}",
        unsafe_allow_html=True,
    )
    st.caption(
        f"Cache · {cache_txt} · {age_txt} · schema {ctx.get('schema_version', '—')} · "
        f"TQM {tqm_state} · {tqm_summary}"
    )

    _render_bias_hero(sig["bias"], sig["conf"], sig["volrisk"], sig["action"], sig["cls"])

    section("Direction read", "Macro context translated into long / short / hold probabilities. These are the macro-bucket priors, before MiroFish blends them with psychology.")
    st.markdown("<div class='ctx-grid'>", unsafe_allow_html=True)
    cols = st.columns(3)
    with cols[0]:
        render_ctx_card(
            "Long",
            f"{sig['long_prob']*100:.0f}%",
            f"Proposed score mod if enabled: {sig['long_mod']:+.3f}",
            "green" if sig["long_prob"] > sig["short_prob"] and sig["conf"] >= 0.35 else "grey",
        )
        st.markdown(bar(sig["long_prob"], GREEN), unsafe_allow_html=True)
    with cols[1]:
        render_ctx_card(
            "Short",
            f"{sig['short_prob']*100:.0f}%",
            f"Proposed score mod if enabled: {sig['short_mod']:+.3f}",
            "red" if sig["short_prob"] > sig["long_prob"] and sig["conf"] >= 0.35 else "grey",
        )
        st.markdown(bar(sig["short_prob"], RED), unsafe_allow_html=True)
    with cols[2]:
        render_ctx_card(
            "Hold / Risk",
            f"{max(sig['hold_prob'], sig['volrisk'])*100:.0f}%",
            f"Vol-risk {sig['volrisk']*100:.0f}% · proposed size mult {sig['size_mult']:.2f}x.",
            "red" if sig["volrisk"] >= 0.85 else "grey",
        )
        st.markdown(bar(max(sig["hold_prob"], sig["volrisk"]), NEUTRAL), unsafe_allow_html=True)
    st.markdown("</div>", unsafe_allow_html=True)

    rc = st.columns([1.25, 1])
    with rc[0]:
        section("Where the macro bias comes from", "Bias from each macro/news bucket (macro · crypto · news). Bars left = short-supportive context, bars right = long-supportive.")
        st.altair_chart(_component_bias_chart(ctx, height=200), width="stretch")
    with rc[1]:
        section("Macro feeds · health", "One tile per feed. Left edge colour = OK / warn / error. Right number = how stale the newest item is.")
        _render_source_tiles(ctx)

    if not hist.empty:
        section("Combined bias · recent history", "Per-minute combined macro/news bias from heartbeats on disk (last 200 snapshots).")
        chart = _bias_history_chart(hist, height=200)
        if chart is not None:
            st.altair_chart(chart, width="stretch")

    # [PM-S10 2026-05-14] Macro Alignment redesign.
    # Old "Aligned vs opposed" math drove a CONTRARIAN_SIGNAL pill for 10+
    # versions while internal sub-buckets all said AMBIGUOUS — top pill
    # incoherent with its own attribution. Replaced with:
    #   1. MacroPulse hero (live regime, gated by feed coverage health)
    #   2. TQM v3 verdict (RISK_ON / RISK_OFF cluster attribution)
    #   3. Regime attribution bar chart (regime is signal, alignment is noise)
    #   4. Old v2 panel preserved under an expander for audit reproducibility
    section(
        "Macro Pulse · regime evidence",
        "Live macro/news regime state on top, historical trade-quality verdict below. "
        "The old aligned-vs-opposed math (which compared microscopic bias-sign coin "
        "flips) is preserved under the legacy expander.",
    )
    macro_pulse = load_p5_macro_pulse(str(vdir))
    # Build a v3 verdict dict if present on the loaded TQM JSON.
    v3_verdict_dict = None
    if tqm and "verdict" in tqm:
        v3_verdict_dict = {
            "verdict": tqm.get("verdict"),
            "verdict_n": tqm.get("verdict_n"),
            "verdict_spread_median_bps": tqm.get("verdict_spread_median_bps"),
            "verdict_why": tqm.get("verdict_why"),
        }
    _render_macro_pulse_hero(macro_pulse, v3_verdict_dict)

    # [PM-S12 Option C 2026-05-17] 3-bucket realised PnL per macro state.
    # Surfaces dominant_avoid bucket + cross-check against live TQM v3
    # verdict so operator sees when PM-S11c's binary RISK_ON/RISK_OFF
    # design covers the worst bucket (CONSISTENT) or misses it (DIFFERENT).
    _render_macro_verdict_matrix_panel(load_macro_verdict_matrix(), v3_verdict_dict)

    # Regime attribution bar chart — what did closed trades do under each regime.
    regime_block = ((tqm or {}).get("phase_d_buckets") or {}).get("regime") or {}
    regime_rows = []
    for key in ("RISK_ON", "RISK_NEUTRAL", "RISK_OFF"):
        bucket = regime_block.get(key) or {}
        n = int(bucket.get("n") or 0)
        if n <= 0:
            continue
        # [2026-05-17 BUGFIX] win_rate stored as 0-100 (not 0-1) so
        # ProgressColumn format label matches bar fill.
        wr_raw = bucket.get("win_rate")
        regime_rows.append({
            # [2026-05-17 WORDING] Bullish / Neutral / Bearish.
            "regime": regime_friendly(key),
            "n": n,
            "net_median_bps": bucket.get("net_median_bps"),
            "net_mean_bps":   bucket.get("net_mean_bps"),
            "win_rate":       (float(wr_raw) * 100.0) if wr_raw is not None else None,
        })
    if regime_rows:
        df_reg = pd.DataFrame(regime_rows)
        st.caption(
            f"Regime attribution across n={regime_block.get('n_total', 0)} closed trades "
            "(median net_bps after fees per regime cell)."
        )
        st.dataframe(
            df_reg,
            width="stretch",
            hide_index=True,
            column_config={
                "n": st.column_config.NumberColumn(format="%d"),
                "win_rate": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f%%"),
                "net_median_bps": st.column_config.NumberColumn("median bps", format="%+.2f"),
                "net_mean_bps": st.column_config.NumberColumn("mean bps", format="%+.2f"),
            },
        )
    else:
        st.info(
            "No regime-bucketed evidence on disk yet. The trade quality side of PM-S10 "
            "populates as closed trades join with PSYCH labels — run "
            "`python3 -m sidecar.trade_quality.phase_d_outcome_join --version-dir all` "
            "then `python3 -m sidecar.macro_news.trade_quality_modifier` to refresh."
        )

    # Legacy v2 panel — preserved under an expander so the operator can still
    # audit the old aligned/opposed math, but it no longer fronts the dashboard.
    with st.expander("Legacy v2 attribution (aligned vs opposed, sub-buckets, Gate-3)", expanded=False):
        sp_mean = tqm.get("spread_bps") if tqm else None
        sp_med = tqm.get("spread_median_bps") if tqm else None
        why = (tqm or {}).get("why_hint") or {}
        spread_line = ""
        if isinstance(sp_med, (int, float)) or isinstance(sp_mean, (int, float)):
            sp_med_s = f"{float(sp_med):+.1f}" if isinstance(sp_med, (int, float)) else "—"
            sp_mean_s = f"{float(sp_mean):+.1f}" if isinstance(sp_mean, (int, float)) else "—"
            spread_line = f" · spread median {sp_med_s} bps · mean {sp_mean_s} bps"
        why_line = ""
        if why:
            wb = why.get("dominant_bucket")
            wsp = why.get("dominant_spread_median_bps")
            if wb and isinstance(wsp, (int, float)):
                why_line = (
                    f" · dominant driver: <b>{html.escape(str(wb).title())}</b> "
                    f"({float(wsp):+.1f} bps median)"
                )
        st.caption(
            "Legacy v2 state. Driven by `aligned − opposed` net-bps spread, where "
            "alignment is the sign of the combined macro bias at entry. This math is "
            "noise-dominated when bias magnitude is below ~0.01 (most snapshots) — "
            "PM-S10 verdict above is the active surface."
        )
        st.markdown(
            f"<div class='tqm-panel {tqm_cls}'>"
            f"<div class='lbl'>Legacy v2 state</div>"
            f"<div class='val'>{html.escape(tqm_state.replace('_', ' ').title())}</div>"
            f"<div class='sub'>{html.escape(tqm_summary)}{spread_line}{why_line}</div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        _render_gate3_progress(tqm or {})
        buckets = (tqm or {}).get("buckets") or {}
        chart = _tqm_bucket_chart(buckets, height=200)
        if chart is not None:
            st.altair_chart(chart, width="stretch")

    # [Sprint 3b 2026-04-26] MiroFish alignment dimension. Built on the same
    # ledger-join output but using h60 posterior delta-vs-base instead of
    # P5 bias sign. Independent dimension — a trade can be P5-aligned and
    # MiroFish-opposed at once. Empty (INSUFFICIENT_DATA) until trades
    # close after the MiroFish predictor started emitting.
    mf_block = (tqm or {}).get("mirofish") or {}
    if mf_block:
        section(
            "Forecast Alignment · trade-quality evidence",
            "Same closed trades, scored against the MiroFish forward-bias "
            "forecast at entry time. Aligned = trade side matched the "
            "predictor's directional lean (≥5 percentage points above base "
            "rate). Independent dimension from macro alignment — a trade "
            "can be macro-aligned but forecast-opposed at the same time.",
        )
        mf_state = mf_block.get("state", "INSUFFICIENT_DATA")
        mf_cls, mf_summary = _tqm_state_meta(mf_state)
        st.markdown(
            f"<div class='tqm-panel {mf_cls}'>"
            f"<div class='lbl'>Forecast alignment state</div>"
            f"<div class='val'>{html.escape(mf_state.replace('_', ' ').title())}</div>"
            f"<div class='sub'>{html.escape(mf_summary)}</div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        mf_buckets = mf_block.get("buckets") or {}
        mf_rows = []
        for k in ("mf_aligned", "mf_opposed", "mf_base", "mf_no_snap"):
            row = mf_buckets.get(k) or {}
            # [2026-05-17 BUGFIX] win_rate stored as 0-100 (not 0-1) so
            # ProgressColumn format label matches bar fill.
            wr_raw = row.get("win_rate")
            mf_rows.append({
                "bucket": k.replace("mf_", "").replace("_", " "),
                "n": int(row.get("n") or 0),
                "win_rate": (float(wr_raw) * 100.0) if wr_raw is not None else None,
                "net_mean_bps": row.get("net_mean_bps"),
                "net_median_bps": row.get("net_median_bps"),
            })
        mf_df = pd.DataFrame(mf_rows)
        st.dataframe(
            mf_df,
            width="stretch",
            hide_index=True,
            column_config={
                "n": st.column_config.NumberColumn(format="%d"),
                "win_rate": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f%%"),
                "net_mean_bps": st.column_config.NumberColumn(format="%+.2f"),
                "net_median_bps": st.column_config.NumberColumn(format="%+.2f"),
            },
        )
        sp_mf = mf_block.get("spread_bps")
        spread_str = f"{sp_mf:+.1f} bps" if isinstance(sp_mf, (int, float)) else "—"
        st.caption(
            f"Aligned − opposed spread: **{spread_str}** across n={mf_block.get('n_joined', 0)} "
            f"closed trades · forecast becomes ACTIONABLE once the spread is "
            f"≥ +10 bps with n ≥ 50 trades (gate met: {mf_block.get('gate3_met', False)})."
        )

    # [PM-S3 2026-05-07] Per-component attribution panel.
    # Answers "WHICH brain layer is contributing the spread the top-level
    # TQM is showing". Reads phase_d_buckets + p5_subbuckets fields added
    # to the TQM JSON in schema v2.
    _render_tqm_attribution_panel(tqm)

    # [PM1.0 Promotion Tracker 2026-05-17] Surface the four gated PM1.0
    # sub-sections (PM-S5e / PM-S7 / PM-S8 / PM-S11c) the brain-review
    # rollup carries, so operator sees promotion readiness without grepping.
    _render_pm_promotion_tracker_panel()

    # [P5.1 MIROFISH 2026-04-25] Sprint 1 advisory horizon forecast.
    # Reads sidecar/mirofish/predictor.py output. Calibration is unvalidated
    # — the panel labels itself as research evidence, not live signal.
    _render_mirofish_panel(vdir)

    section("Macro feeds · timestamps", "Detailed cache freshness — when each feed was last updated and whether it's currently within the 60-minute fresh window.")
    _render_feed_status_panel(ctx)

    # [PM-S4 2026-05-09] 24h source-coverage timeline. Reads
    # P5/source_coverage_latest.json (refreshed by run_context after each
    # P5 cycle) and surfaces per-feed avg-age + success-rate over a
    # rolling window. Catches silent feed degradation that the
    # point-in-time `Macro feeds · health` panel can't show.
    _render_source_coverage_panel()

    rc2 = st.columns([1.25, 1])
    with rc2[0]:
        section("Why macro bias is what it is", "Top audit strings from the latest scorer pass — each line is an item that moved the macro bias in this snapshot.")
        reasons = ctx.get("top_reasons") or ["neutral:no reasons available"]
        reason_html = "".join(f"<div>{html.escape(str(r))}</div>" for r in reasons[:10])
        st.markdown(f"<div class='reason-box'>{reason_html}</div>", unsafe_allow_html=True)
    with rc2[1]:
        section("If the engine actually used this", "Hypothetical score-modifier and size multiplier the macro view WOULD apply if it were wired into trading (currently it is not — sidecar only).")
        impact = pd.DataFrame([
            {"intent": "Long workers", "prob": sig["long_prob"], "mod": sig["long_mod"], "size": sig["size_mult"]},
            {"intent": "Short workers", "prob": sig["short_prob"], "mod": sig["short_mod"], "size": sig["size_mult"]},
            {"intent": "New entries", "prob": sig["volrisk"], "mod": 0.0, "size": sig["size_mult"]},
        ])
        st.dataframe(
            impact,
            width="stretch",
            hide_index=True,
            column_config={
                "prob": st.column_config.ProgressColumn("prob", min_value=0, max_value=1, format="%.2f"),
                "mod": st.column_config.NumberColumn("score mod", format="%+.3f"),
                "size": st.column_config.NumberColumn("size mult", format="%.2fx"),
            },
        )

    st.caption(
        "Macro Pulse rule: advisory prior with a cap. Protects first, boosts only after replay validation, never trades off a single headline. "
        "Current boundary (CLAUDE.md): macro context is not wired into the engine."
    )


# ========== explainer copy ==========
EXP = {
    "spread":   "Bid-ask spread in quote units. Wider = more friction per round-trip.",
    "vol_norm": "Volatility normalized against its recent baseline (1.0 ≈ average). Used to size TPs.",
    "rsi":      "Relative Strength Index (0-100). <30 oversold, >70 overbought.",
    "adx":      "Average Directional Index (0-100). Higher = stronger trend; direction still comes from DI/bias.",
    "obi":      "Order-book imbalance (-1 to +1). Positive = bids heavier, negative = asks heavier.",
    "tp1":      "Current TP1 distance from average entry. Uses the resting exchange order when active; otherwise the model target.",
    "tp2":      "Current TP2 distance from average entry. Uses the resting exchange order when active; otherwise the model target.",
    "tp_order": "Actual resting TP order distance from average entry. This is the live order, not just the model target.",
    "tp_drift": "Difference between the actual resting TP order and the entry-time TP plan. Positive = target floated farther away.",
    "p_trend":  "Probability the market is in a directional trend (0-1). Higher favors MOMO/DIP.",
    "p_chop":   "Probability the market is choppy (range-bound). Higher favors mean-reversion workers.",
    "p_break":  "Probability of an imminent breakout. Used by breakout workers and SFOL gating.",
    "regime":   "Regime classifier output: TREND, MIXED, CHOP, or SQUEEZE.",
    "mode":     "State machine: FLAT, ENTRY_PENDING, IN_POSITION, EXIT_PENDING, IN_POSITION_RECOVER.",
    "dir":      "Directional bias from orchestrator (-1 short, 0 neutral, +1 long).",
    "hb_age":   "Seconds since the most recent heartbeat. <30s healthy, >90s is stale.",
    "hold":     "Time since position was opened.",
    "cd":       "Cooldown remaining before bot is allowed to re-enter.",
    "avg":      "Average fill price of the current open position.",
    "price":    "Last mark price from the exchange.",
    "qty":      "Position quantity in base asset (ETH).",
    "upnl":     "Unrealized PnL from heartbeat. New HBs provide dollars; old HBs provide percent and the dashboard estimates dollars from notional.",
    "q_free":   "Free quote balance ($) available for new entries.",
    "b_free":   "Free base balance (ETH) — non-zero when long or residual from unwinds.",
    "net_asset": "Total net account value in USDT: quote total − quote liability + (base total − base liability) × ETH price.",
    "open_ord": "Number of open exchange orders (maker entries, TPs, maker exits).",
    "ws_age":   "Seconds since last websocket message. Large values = stale feed.",
    "c1_c5":    "Recent cancel activity: c1 = last-minute cancels, c5 = last 5 minutes.",
    "net_bps":  "Ledger net realized PnL as a percentage across closed ledger exits. Gross − 20bps round-trip fee per EXIT_DONE row.",
    "net_usdt": "Ledger net realized PnL in dollars across closed ledger exits. Partial TP fills may be missing until written to the ledger.",
    "last_trade_net": "Net PnL for the most recent closed ledger exit in the selected range. Gross − 20bps round-trip fee estimate.",
    "account_delta": "Heartbeat account truth: change in net_asset over the selected range, including fees, partial TP fills, and residual balance effects.",
    "session_pnl": "Session PnL uses heartbeat net_asset delta when available; otherwise it falls back to the ledger estimate.",
    "win_rate": "Share of closed trades with positive realized PnL.",
    "trades":   "Count of closed trades (EXIT_DONE events) in the range.",
    "cum_bps":  "Running sum of realized PnL (%) across closed trades.",
    "cum_usdt": "Running sum of realized PnL ($) across closed trades.",
}


# ========== load ==========
vdir = latest_version_dir()
maybe_start_p5_refresh(vdir)
state = load_state(vdir)

range_map = {"Session": ("session", None),
             "6h": ("6h", 0.25),
             "24h": ("24h", 1),
             "2d": ("2d", 2),
             "7d": ("7d", 7),
             "All": ("all", None)}

current_log = max(vdir.glob("kucoin_bot_*.csv"),
                  key=lambda p: p.stat().st_mtime, default=None)

ledger = load_all_ledgers()
if current_log:
    recent_df = load_logs_in_range(1)
    cur_df = recent_df[recent_df["_src"] == vdir.name] if not recent_df.empty else recent_df
else:
    recent_df = pd.DataFrame()
    cur_df = pd.DataFrame()
hb_cur = cur_df[cur_df.get("code") == "HB"].copy() if not cur_df.empty else pd.DataFrame()
hb_recent = recent_df[recent_df.get("code") == "HB"].copy() if not recent_df.empty else pd.DataFrame()

latest_hb = hb_cur.iloc[-1] if not hb_cur.empty else None
hb = parse_hb(latest_hb["detail"]) if latest_hb is not None else {}

# ---- hero values ----
session_start_utc = local_session_start_utc()
session_label = pd.Timestamp.now(tz=TZ).strftime("%b %d %Z")

mode = hb.get("mode", state.get("mode", "—"))
side = hb.get("side", "—")

# Resolve effective side before any position math. HB can report side="-" when
# the exchange notional is under the dashboard/bot dust display floor; state is
# still the tracked truth for active TP2 residuals.
def _norm_side(v):
    if not v:
        return None
    s = str(v).strip().lower()
    if s in ("buy", "long", "+1", "1"):
        return "LONG"
    if s in ("sell", "short", "-1"):
        return "SHORT"
    return None

effective_side = _norm_side(side) or _norm_side(state.get("position_side")) \
                 or _norm_side(state.get("position_dir"))
in_pos = mode in ("IN_POSITION", "IN_POSITION_RECOVER", "EXIT_PENDING")

q_free_v = to_float(hb.get("q_free"))
b_free_v = to_float(hb.get("b_free"))
q_total_v = to_float(hb.get("q_total"))
b_total_v = to_float(hb.get("b_total"))
q_liab_v = to_float(hb.get("q_liab")) or 0.0
b_liab_v = to_float(hb.get("b_liab")) or 0.0

# HB "pos" is pos_usd (dollar notional), NOT ETH qty.
pos_usd = to_float(hb.get("pos")) or 0.0
state_pos_qty = abs(to_float(state.get("position_qty")) or 0.0)
net_base_qty = None
if b_total_v is not None:
    net_base_qty = b_total_v - b_liab_v
live_residual_qty = None
if effective_side == "LONG" and net_base_qty is not None and net_base_qty > 0:
    live_residual_qty = net_base_qty
elif effective_side == "SHORT" and net_base_qty is not None and net_base_qty < 0:
    live_residual_qty = abs(net_base_qty)
position_qty_source = "state"
pos_qty = state_pos_qty
if live_residual_qty and live_residual_qty > 0:
    pos_qty = live_residual_qty
    position_qty_source = "account residual"
avg = to_float(hb.get("avg")) or to_float(state.get("avg_cost"))
px = to_float(hb.get("px"))
if (not pos_qty) and pos_usd and px:
    pos_qty = abs(pos_usd) / px
    position_qty_source = "heartbeat notional"
upnl_raw = hb.get("upnl", "-")
mark_notional = abs(px * pos_qty) if (px and pos_qty) else None
cost_notional = abs(avg * pos_qty) if (avg and pos_qty) else None
if mark_notional is not None and position_qty_source in ("account residual", "heartbeat notional"):
    notional_abs = mark_notional
else:
    notional_abs = abs(pos_usd) if pos_usd else (mark_notional if mark_notional is not None else (cost_notional or 0.0))
upnl_pct = to_pct_float(upnl_raw) if upnl_raw not in ("-", None) else None
if upnl_pct is None and in_pos and px is not None and avg:
    if effective_side == "LONG":
        upnl_pct = ((px - avg) / avg) * 100.0
    elif effective_side == "SHORT":
        upnl_pct = ((avg - px) / avg) * 100.0
upnl_usd_v = to_float(hb.get("upnl_usd"))
if upnl_usd_v is None and in_pos and px is not None and avg and pos_qty:
    if effective_side == "LONG":
        upnl_usd_v = (px - avg) * abs(pos_qty)
    elif effective_side == "SHORT":
        upnl_usd_v = (avg - px) * abs(pos_qty)
if upnl_usd_v is None and upnl_pct is not None and notional_abs > 0:
    upnl_usd_v = notional_abs * (upnl_pct / 100.0)
position_notional_math = None
if in_pos and pos_qty and px:
    position_notional_math = (
        f"{pos_qty:.8f} ETH x {fmt_usd(px, 2, signed=False)} = "
        f"{fmt_usd(mark_notional if mark_notional is not None else notional_abs, 2, signed=False)}"
    )
position_upnl_math = None
if in_pos and pos_qty and px is not None and avg and upnl_usd_v is not None:
    price_diff = (px - avg) if effective_side == "LONG" else (avg - px) if effective_side == "SHORT" else None
    if price_diff is not None:
        position_upnl_math = (
            f"{fmt_usd(price_diff, 2)} per ETH x {pos_qty:.8f} ETH = {fmt_usd(upnl_usd_v, 4)}"
        )
snapshot_hidden_position = (
    in_pos
    and abs(pos_usd) <= 0.0
    and bool(effective_side)
    and (state_pos_qty > 0 or bool(state.get("tp1_order")) or bool(state.get("tp2_order")))
)
net_asset_v = first_not_none(to_float(hb.get("net_asset")), to_float(hb.get("total_asset")))
net_asset_source = "heartbeat"
if net_asset_v is None and px is not None:
    if q_total_v is not None or b_total_v is not None:
        net_asset_v = ((q_total_v or 0.0) - q_liab_v) + (((b_total_v or 0.0) - b_liab_v) * px)
        net_asset_source = "computed"
if net_asset_v is None:
    net_asset_source = "waiting_for_new_hb"

reg = hb.get("reg", "—")
p_t = to_float(hb.get("p")) or 0
p_c = to_float(hb.get("chop")) or 0
p_b = to_float(hb.get("pb")) or 0

# ---- session PnL ----
today = ledger[ledger["ts"] >= session_start_utc] if not ledger.empty else pd.DataFrame()
exits_today = today[today.get("event") == "EXIT_DONE"] if not today.empty else pd.DataFrame()
session_hb = hb_recent[hb_recent["ts_parsed"] >= session_start_utc] if not hb_recent.empty else pd.DataFrame()
session_assets = hb_net_asset_series(session_hb)

if not exits_today.empty:
    gross_bps = exits_today["realized_pnl_bps"].sum()
    fee_bps = FEE_BPS_ROUND_TRIP * len(exits_today)
    sess_bps = gross_bps - fee_bps
    if {"qty", "entry_px"}.issubset(exits_today.columns):
        exits_today = exits_today.assign(
            gross_dollars=exits_today["realized_pnl_bps"] * exits_today["entry_px"] * exits_today["qty"] / 10000,
            fee_dollars=FEE_BPS_ROUND_TRIP * exits_today["entry_px"] * exits_today["qty"] / 10000,
        )
        exits_today = exits_today.assign(
            dollars=exits_today["gross_dollars"] - exits_today["fee_dollars"]
        )
        sess_usd = exits_today["dollars"].sum()
        gross_usd = exits_today["gross_dollars"].sum()
        fee_usd = exits_today["fee_dollars"].sum()
    else:
        sess_usd = None
        gross_usd = None
        fee_usd = None
    n_trades = len(exits_today)
    wins = int((exits_today["pnl_bps_net"] > 0).sum())
    losses = n_trades - wins
else:
    sess_bps = 0.0
    sess_usd = 0.0
    gross_bps = 0.0
    gross_usd = 0.0
    fee_usd = 0.0
    n_trades = 0
    wins = losses = 0

asset_pnl_usd = None
asset_pnl_pct = None
if len(session_assets) >= 2:
    start_asset = float(session_assets.iloc[0])
    latest_asset = float(session_assets.iloc[-1])
    asset_pnl_usd = latest_asset - start_asset
    if start_asset > 0:
        asset_pnl_pct = asset_pnl_usd / start_asset * 100.0

open_upnl_usd = upnl_usd_v if mode in ("IN_POSITION", "IN_POSITION_RECOVER", "EXIT_PENDING") and upnl_usd_v is not None else 0.0
live_est_usd = None
if sess_usd is not None:
    live_est_usd = sess_usd + open_upnl_usd

age_s = None
if latest_hb is not None:
    age_s = (pd.Timestamp.now(tz="UTC") - latest_hb["ts_parsed"]).total_seconds()

# ---- hero render ----
# IN_POSITION pill colour tracks uPnL sign so pill and hero agree
if mode == "IN_POSITION":
    if upnl_usd_v is not None and upnl_usd_v > 0:
        mode_pill_cls = "green"
    elif upnl_usd_v is not None and upnl_usd_v < 0:
        mode_pill_cls = "red"
    else:
        mode_pill_cls = "grey"
else:
    mode_pill_cls = {"FLAT": "grey", "ENTRY_PENDING": "grey",
                     "EXIT_PENDING": "grey",
                     "IN_POSITION_RECOVER": "red"}.get(mode, "grey")
mode_cls = mode_pill_cls
reg_cls = {"TREND": "green", "MIXED": "grey", "CHOP": "grey", "SQUEEZE": "red"}.get(reg, "grey")
pnl_cls = "up" if (upnl_usd_v or 0) > 0 else "down" if (upnl_usd_v or 0) < 0 else "flat"
pnl_str = fmt_usd(upnl_usd_v, 4) if upnl_usd_v is not None else "—"

if in_pos:
    side_label = effective_side or "—"
    left_label = f"POSITION · {side_label}"
    if notional_abs > 0:
        # The big position value is notional; uPnL is shown separately below.
        left_value = (f"{fmt_usd(notional_abs, 2, signed=False)}"
                      f" <span style='font-size:1rem;color:var(--ink3)'>mark notional</span>")
        left_class = "flat"
    else:
        left_value = f"<span class='flat'>{side_label}</span>"
        left_class = "flat"
    pct_str = fmt_pct(upnl_pct) if upnl_pct is not None else ""
    avg_str = fmt_usd(avg, 2, signed=False) if avg else "—"
    mark_str = fmt_usd(px, 2, signed=False) if px else "—"
    notional_line = position_notional_math or f"{pos_qty:.8f} ETH"
    left_sub = (
        f"{notional_line} · qty source {html.escape(position_qty_source)} · "
        f"avg {avg_str} · mark {mark_str} · "
        f"uPnL <span class='{pnl_cls}'>{pnl_str}</span>"
        + (f" ({pct_str})" if pct_str else "")
        + f" · hold {hb.get('hold','—')}"
    )
else:
    left_label = "STATUS"
    left_value = f"<span class='flat'>{mode if mode and mode != '—' else 'FLAT'}</span>"
    left_class = "flat"
    cd = hb.get("cd", "0s")
    left_sub = f"regime {reg} · dir {hb.get('dir','—')} · cooldown {cd}"

session_est_value = live_est_usd if live_est_usd is not None else sess_usd
session_basis = "ledger estimate"
if asset_pnl_usd is not None:
    session_est_value = asset_pnl_usd
    session_basis = "account delta"
session_est_str = fmt_usd(session_est_value, 4) if session_est_value is not None else "—"

if in_pos:
    pnl_card_label = "LIVE P/L · POSITION"
    pnl_card_basis = upnl_usd_v
    pnl_card_value = f"{fmt_usd(upnl_usd_v, 4)}<span style='font-size:1rem;color:var(--ink3)'> USDT</span>" if upnl_usd_v is not None else "—"
    pnl_card_sub = (
        f"{fmt_pct(upnl_pct) if upnl_pct is not None else '—'} on "
        f"{fmt_usd(notional_abs, 2, signed=False)} mark notional · open trade"
    )
else:
    pnl_card_label = "LEDGER NET $"
    pnl_card_basis = sess_usd
    pnl_card_value = f"{fmt_usd(sess_usd, 4)}<span style='font-size:1rem;color:var(--ink3)'> USDT</span>" if sess_usd is not None else "—"
    if n_trades:
        pnl_card_sub = (
            f"{n_trades} closed exits today · {fmt_pct(sess_bps / 100.0)}"
            f" · gross {fmt_usd(gross_usd, 4) if gross_usd is not None else '—'}"
            f" · fee est {fmt_usd(fee_usd, 4, signed=False) if fee_usd is not None else '—'}"
        )
    else:
        pnl_card_sub = "no closed ledger exits today"

pnl_card_class = "up" if (pnl_card_basis or 0) > 0 else "down" if (pnl_card_basis or 0) < 0 else "flat"

age_cls = "green" if (age_s or 0) < 30 else "grey" if (age_s or 0) < 90 else "red"
hb_time = latest_hb["ts_parsed"].tz_convert(TZ).strftime("%H:%M:%S") if latest_hb is not None else "—"
heartbeat_version = str(
    latest_hb.get("_src", vdir.name) if latest_hb is not None else vdir.name
)
running_version, running_version_source = _runtime_version_for_display(
    _read_runtime_applied(),
    heartbeat_version,
)
running_version_short = running_version.replace("kucoin_bot_", "")
version_title = f"{running_version_source} · PRL source {running_version}"
if current_log is not None:
    version_title += f" · log {current_log.name}"
# [2026-05-18 AUDIT FIX] Count version bumps in the last 24h. A bump = a
# fresh PRL kucoin_bot_V* folder created within the rolling 24h window.
# 3+ bumps signals fragmented PRL evidence (PM-S7 watch cells, brain-review
# rollups, ML labels all spread across folders).
bumps_24h = 0
bumps_pill_html = ""
try:
    _now = pd.Timestamp.now(tz="UTC")
    _cutoff = _now - pd.Timedelta(hours=24)
    for _vd in all_version_dirs():
        if "Old" in _vd.parts:
            continue
        try:
            _ct = pd.Timestamp(_vd.stat().st_ctime, unit="s", tz="UTC")
            _mt = pd.Timestamp(_vd.stat().st_mtime, unit="s", tz="UTC")
            # Use the earlier of ctime/mtime as "created/touched" proxy.
            _ts = min(_ct, _mt)
            if _ts >= _cutoff:
                bumps_24h += 1
        except Exception:
            continue
    if bumps_24h >= 3:
        bumps_pill_html = (
            f"<div class='version-pill' style='background:#3a2a1a;border-color:#a06832;'"
            f" title='{bumps_24h} version bumps in last 24h — PRL evidence fragmented across folders'>"
            f"<span>Bumps 24h</span>🟡 {bumps_24h}</div>"
        )
    elif bumps_24h >= 2:
        bumps_pill_html = (
            f"<div class='version-pill' title='{bumps_24h} bumps in last 24h'>"
            f"<span>Bumps 24h</span>{bumps_24h}</div>"
        )
except Exception:
    pass
version_pill_html = (
    f"<div class='version-pill' title='{html.escape(version_title)}'>"
    f"<span>Running</span>{html.escape(running_version_short)}</div>"
    + bumps_pill_html
)

pills = [pill(mode, mode_cls)]
if in_pos:
    if effective_side == "LONG":
        pills.append(pill("LONG", "green"))
    elif effective_side == "SHORT":
        pills.append(pill("SHORT", "red"))
    else:
        pills.append(pill("SIDE · ?", "red"))
pills += [
    pill(f"regime · {reg}", reg_cls),
    pill(f"dir · {hb.get('dir','—')}", "grey"),
    pill(f"px · {fmt_usd(px, 2, signed=False)}" if px else "px · —", "grey"),
    pill(f"hb · {int(age_s) if age_s is not None else '—'}s · {hb_time}", age_cls),
]
pills_html = " ".join(pills)
if state.get("pause_reason"):
    pills_html += " " + pill(f"pause · {state['pause_reason']}", "red")

# [STEP 5 2026-04-25] Hero reorg: LEFT = position + ledger net + sidecar
# verdicts merged into one combined-status card. RIGHT = MiroFish fusion
# calculation showing the per-layer shifts that produced the indicator.
# This pulls together what previously lived split across the right hero
# card and the two sidecar tabs, so the operator gets the bot's full
# posture in one glance.
mf_ctx_for_hero, _mf_path_unused = load_mirofish_context(str(vdir))
mf_horizons_h60 = (mf_ctx_for_hero.get("horizons") or {}).get("60") or {}
mf_signal = str(mf_ctx_for_hero.get("signal") or "—")
mf_telemetry_h60 = ((mf_ctx_for_hero.get("inputs") or {}).get("layer_telemetry") or {}).get("60", {})
try:
    mf_p5_delta_long = float(mf_telemetry_h60.get("p5_delta_long") or 0)
    mf_p5_delta_short = float(mf_telemetry_h60.get("p5_delta_short") or 0)
    mf_pd_delta_long = float(mf_telemetry_h60.get("phase_d_delta_long") or 0)
    mf_pd_delta_short = float(mf_telemetry_h60.get("phase_d_delta_short") or 0)
    mf_p5_tier = str(mf_telemetry_h60.get("p5_intensity_applied") and "contributing" or "advisory")
    mf_pd_tier = str(mf_telemetry_h60.get("phase_d_intensity_applied") and "contributing" or "advisory")
    mf_h60_long = float(mf_horizons_h60.get("p_long") or 0)
    mf_h60_short = float(mf_horizons_h60.get("p_short") or 0)
    mf_h60_no_edge = float(mf_horizons_h60.get("p_no_edge") or 0)
except Exception:
    mf_p5_delta_long = mf_p5_delta_short = mf_pd_delta_long = mf_pd_delta_short = 0.0
    mf_h60_long = mf_h60_short = mf_h60_no_edge = 0.0
    mf_p5_tier = mf_pd_tier = "advisory"

mf_base_h60 = ((mf_ctx_for_hero.get("inputs") or {}).get("base_rates") or {}).get("60") or {}
try:
    mf_base_long = float(mf_base_h60.get("p_long") or 0)
    mf_base_short = float(mf_base_h60.get("p_short") or 0)
    mf_base_no_edge = float(mf_base_h60.get("p_no_edge") or 0)
except Exception:
    mf_base_long = mf_base_short = mf_base_no_edge = 0.0

# Sidecar verdicts for the unified status block.
def _hero_mf_label(sig: str) -> tuple[str, str]:
    sig = (sig or "HOLD").upper()
    if sig in ("LONG_CONTEXT",):
        return "Macro view · long-supportive", "up"
    if sig in ("SHORT_CONTEXT",):
        return "Macro view · short-supportive", "down"
    if sig in ("VOL_RISK",):
        return "Macro view · volatility risk", "down"
    if sig in ("STALE_NEUTRAL",):
        return "Macro view · stale data", "flat"
    return "Macro view · no clear direction", "flat"

mf_label_text, mf_label_cls = _hero_mf_label(mf_signal)

# Pull the latest PSYCH label from the bot CSV.
psych_latest_label = "—"
psych_latest_conf = 0.0
psych_latest_age_s = None
try:
    if not cur_df.empty and "code" in cur_df.columns:
        psych_rows = cur_df[cur_df["code"] == "PSYCH"]
        if not psych_rows.empty:
            last = psych_rows.iloc[-1]
            kv = _phase_d_parse_psych(str(last.get("detail", "")))
            psych_latest_label = str(kv.get("label", "—")).upper()
            try:
                psych_latest_conf = float(kv.get("conf", 0.0) or 0.0)
            except Exception:
                psych_latest_conf = 0.0
            try:
                psych_latest_age_s = (pd.Timestamp.now(tz="UTC") - last["ts_parsed"]).total_seconds()
            except Exception:
                pass
except Exception:
    pass

psych_cls = {
    "PANIC": "down", "TRAP": "down", "CHASE": "down",
    "EXHAUSTION": "down", "REJECTION": "down", "SQUEEZE": "flat",
    "EXPANSION": "up", "ACCEPTANCE": "flat",
}.get(psych_latest_label, "flat")

# Combined posture verdict for the LEFT hero. This is the synthesized
# "what does the brain think right now" line — macro + psychology fused.
def _fusion_verdict() -> tuple[str, str]:
    if mf_signal == "VOL_RISK":
        return "Volatility risk", "down"
    long_lean = (mf_h60_long - mf_base_long) >= 0.04 or mf_signal == "LONG_CONTEXT"
    short_lean = (mf_h60_short - mf_base_short) >= 0.04 or mf_signal == "SHORT_CONTEXT"
    panicky = psych_latest_label in ("PANIC", "TRAP", "CHASE", "EXHAUSTION")
    if long_lean and not short_lean:
        return ("Long tilt", "up")
    if short_lean and not long_lean:
        return ("Short tilt", "down")
    if panicky:
        # [2026-05-17 WORDING] Was "Combined posture · psychology warning
        # (EXHAUSTION)". Plain-English form via psych_label_friendly.
        return (f"Caution · {psych_label_friendly(psych_latest_label).lower()}", "down")
    # [2026-05-17 WORDING] Was "Neutral (base rate)" — "base rate" is stats jargon.
    return ("No clear direction", "flat")

fusion_text, fusion_cls = _fusion_verdict()

# [PM-FUSION 2026-06-21] The "60-minute outlook" is now the weighted probabilistic
# FUSION of the three PM pillars (psychology BSI + MiroFish + macro), not MiroFish
# alone. Read the fusion sidecar's latest record; gracefully fall back to the legacy
# MiroFish-only panel when the fusion cache is absent / stale / still warming.
def _dir_cls(x):
    try:
        x = float(x)
    except Exception:
        return "flat"
    return "up" if x > 0.0001 else ("down" if x < -0.0001 else "flat")

_pm_fx = {}
try:
    _pm_path = Path("P5") / "pm_fusion_outlook_latest.json"
    if _pm_path.exists():
        _pm_fx = json.loads(_pm_path.read_text(encoding="utf-8"))
except Exception:
    _pm_fx = {}
_pm_age = None
try:
    _pm_ts = float(_pm_fx.get("ts", 0.0) or 0.0)
    if _pm_ts > 0:
        _pm_age = time.time() - _pm_ts
except Exception:
    _pm_age = None
_pm_fresh = bool(_pm_fx) and (_pm_age is None or _pm_age <= 3600) \
    and str(_pm_fx.get("state", "")) not in ("", "INSUFFICIENT_DATA")

if _pm_fresh:
    _sig_map = {
        "LONG_LEAN": ("Long lean", "up"), "SHORT_LEAN": ("Short lean", "down"),
        "VOL_RISK": ("Volatility risk", "down"), "NEUTRAL": ("No clear direction", "flat"),
        "INSUFFICIENT": ("Warming up", "flat"),
    }
    fusion_text, fusion_cls = _sig_map.get(str(_pm_fx.get("signal", "NEUTRAL")),
                                           ("No clear direction", "flat"))
    _pm_pill = _pm_fx.get("pillars") or {}

    def _pill_cell(name, label):
        p = _pm_pill.get(name) or {}
        if not p.get("present"):
            return (f"<div><div class='mini-label'>{html.escape(label)} · "
                    f"{html.escape(str(p.get('note', '—')))}</div>"
                    f"<div class='mini-value flat'>—</div></div>")
        d = float(p.get("direction", 0.0) or 0.0)
        w = float(p.get("eff_weight", 0.0) or 0.0)
        return (f"<div><div class='mini-label'>{html.escape(label)} · "
                f"{html.escape(str(p.get('note', '')))}</div>"
                f"<div class='mini-value {_dir_cls(d)}'>{d:+.2f} &times;w{w:.2f}</div></div>")

    _nudge = float(_pm_fx.get("nudge", 0.0) or 0.0)
    _conf = float(_pm_fx.get("confidence", 0.0) or 0.0)
    _agree = float(_pm_fx.get("agreement", 0.0) or 0.0)
    _pl = float(_pm_fx.get("p_long", 0.0) or 0.0)
    _ps = float(_pm_fx.get("p_short", 0.0) or 0.0)
    _pn = float(_pm_fx.get("p_no_edge", 0.0) or 0.0)
    _pv = float(_pm_fx.get("p_vol", 0.0) or 0.0)
    _br = _pm_fx.get("base_rate") or {}
    _brl = float(_br.get("p_long", 0.0) or 0.0)
    _brs = float(_br.get("p_short", 0.0) or 0.0)
    _npill = int(_pm_fx.get("n_pillars", 0) or 0)
    outlook_rows_html = (
        "<div class='hero-row' style='margin-top:10px'>"
        + _pill_cell("psychology", "Psychology")
        + _pill_cell("mirofish", "MiroFish")
        + _pill_cell("macro", "Macro")
        + (f"<div><div class='mini-label'>Nudge · conf {_conf:.2f}</div>"
           f"<div class='mini-value {_dir_cls(_nudge)}'>{_nudge:+.2f}</div></div>")
        + "</div>"
        + "<div class='hero-row' style='margin-top:6px'>"
        + (f"<div><div class='mini-label'>Outlook · long</div>"
           f"<div class='mini-value {_dir_cls(_pl - _brl)}'>{_pl*100:.1f}%</div></div>")
        + (f"<div><div class='mini-label'>Outlook · short</div>"
           f"<div class='mini-value {_dir_cls(_brs - _ps)}'>{_ps*100:.1f}%</div></div>")
        + (f"<div><div class='mini-label'>Outlook · no-edge</div>"
           f"<div class='mini-value flat'>{_pn*100:.1f}%</div></div>")
        + (f"<div><div class='mini-label'>Vol risk</div>"
           f"<div class='mini-value {'down' if _pv >= 0.5 else 'flat'}'>{_pv*100:.1f}%</div></div>")
        + "</div>"
    )
    # [2026-06-23] Surface the SKILL self-gate + live-consumer state so the
    # operator can see whether the fused nudge has proven forward skill and
    # whether the live EV tilt is armed/live. Pure read; never trades.
    _skill_status = ""
    try:
        _sk_verdict, _sk_n = "", 0
        _skp = Path("PRL") / "REPORTS" / "latest_pm_fusion_skill.json"
        if _skp.exists():
            for _st in (json.loads(_skp.read_text(encoding="utf-8")).get("stats") or []):
                if str(_st.get("name")) == "fusion_nudge" and int(_st.get("horizon_min", 0) or 0) == 60:
                    _sk_verdict, _sk_n = str(_st.get("verdict", "")), int(_st.get("n", 0) or 0)
                    break
        import config as _cfg_pm
        _master = bool(getattr(_cfg_pm.Config(), "ev_brain_pm_fusion_tilt_enable", False))
        _ovp = ROOT / "P5" / "knob_overrides.json"
        if _ovp.exists():
            _ov = json.loads(_ovp.read_text(encoding="utf-8"))
            if isinstance(_ov, dict) and isinstance(_ov.get("ev_brain_pm_fusion_tilt_enable"), bool):
                _master = _ov["ev_brain_pm_fusion_tilt_enable"]
        # Live gate requires a ROBUST SKILL (n >= 60), matching phase_d_tick's
        # pm_fusion_skill_ok floor — a thin/borderline SKILL (it flips around the
        # threshold on small samples) must not read as ARMED/LIVE.
        _robust = (_sk_verdict == "SKILL" and _sk_n >= 60)
        if _robust and _master:
            _skill_status = f" 🟢 LIVE — nudging trades (robust forward SKILL @60m, n={_sk_n})."
        elif _robust:
            _skill_status = (f" 🟡 ARMED — robust forward SKILL @60m (n={_sk_n}); "
                             f"flip ev_brain_pm_fusion_tilt_enable to activate the live nudge.")
        elif _sk_verdict == "SKILL":
            _skill_status = (f" ⚪ Shadow — SKILL @60m but still thin (n={_sk_n}<60); "
                             f"needs sustained evidence before the live gate opens.")
        else:
            _skill_status = (f" ⚪ Shadow — forward skill not yet proven @60m "
                             f"({_sk_verdict or 'no verdict'}); stays watch-only.")
    except Exception:
        _skill_status = ""
    outlook_sub = (f"Weighted probabilistic fusion of psychology + MiroFish + macro "
                   f"({_npill}/3 voting · agreement {_agree*100:.0f}%) off the empirical base "
                   f"rate.{_skill_status}")
else:
    # Legacy MiroFish-only fallback (fusion cache absent / stale / warming).
    outlook_sub = (f"Macro signal: {html.escape(signal_friendly(mf_signal))} · the forecast starts "
                   f"from history, then tilts for macro news + tape behaviour. Watch-only — nothing here trades.")
    outlook_rows_html = (
        "<div class='hero-row' style='margin-top:10px'>"
        + f"<div><div class='mini-label'>Base · long</div><div class='mini-value'>{mf_base_long*100:.1f}%</div></div>"
        + (f"<div><div class='mini-label'>Macro shift · long ({html.escape(tier_friendly(mf_p5_tier))})</div>"
           f"<div class='mini-value {_dir_cls(mf_p5_delta_long)}'>{mf_p5_delta_long*100:+.2f}pp</div></div>")
        + (f"<div><div class='mini-label'>Tape shift · long ({html.escape(tier_friendly(mf_pd_tier))})</div>"
           f"<div class='mini-value {_dir_cls(mf_pd_delta_long)}'>{mf_pd_delta_long*100:+.2f}pp</div></div>")
        + (f"<div><div class='mini-label'>Forecast · long</div>"
           f"<div class='mini-value {_dir_cls(mf_h60_long - mf_base_long)}'>{mf_h60_long*100:.1f}%</div></div>")
        + "</div>"
        + "<div class='hero-row' style='margin-top:6px'>"
        + f"<div><div class='mini-label'>Base · short</div><div class='mini-value'>{mf_base_short*100:.1f}%</div></div>"
        + (f"<div><div class='mini-label'>Macro shift · short</div>"
           f"<div class='mini-value {_dir_cls(-mf_p5_delta_short)}'>{mf_p5_delta_short*100:+.2f}pp</div></div>")
        + (f"<div><div class='mini-label'>Tape shift · short</div>"
           f"<div class='mini-value {_dir_cls(-mf_pd_delta_short)}'>{mf_pd_delta_short*100:+.2f}pp</div></div>")
        + (f"<div><div class='mini-label'>Forecast · short</div>"
           f"<div class='mini-value {_dir_cls(mf_base_short - mf_h60_short)}'>{mf_h60_short*100:.1f}%</div></div>")
        + "</div>"
    )

st.markdown(f"""
<div class='hero'>
  <div class='hero-grid'>
    <div class='hero-left'>
      <div class='hero-label'>{left_label}</div>
      <div class='hero-value {left_class}'>{left_value}</div>
      <div class='hero-sub'>{left_sub}</div>
      <div class='hero-row'>
        <div><div class='mini-label' title="{EXP['avg']}">Avg cost</div><div class='mini-value'>{fmt_usd(avg, 2, signed=False) if avg else '—'}</div></div>
        <div><div class='mini-label' title="{EXP['price']}">Price</div><div class='mini-value'>{fmt_usd(px, 2, signed=False) if px else '—'}</div></div>
        <div><div class='mini-label' title="{EXP['session_pnl']} · basis={session_basis}">Ledger / Session</div><div class='mini-value'>{session_est_str}</div></div>
        <div><div class='mini-label' title="{EXP['net_asset']} · source={net_asset_source}">Net asset</div><div class='mini-value'>{fmt_usd(net_asset_v, 2, signed=False) if net_asset_v is not None else '—'}</div></div>
      </div>
      <div class='hero-row' style='margin-top:8px'>
        <div><div class='mini-label'>{html.escape(mf_label_text)}</div><div class='mini-value {mf_label_cls}'>60-min forecast · long {mf_h60_long*100:.1f}% · short {mf_h60_short*100:.1f}%</div></div>
        <div><div class='mini-label'>Tape · {html.escape(psych_label_friendly(psych_latest_label))}</div><div class='mini-value {psych_cls}'>conf {psych_latest_conf:.2f}{(' · '+str(int(psych_latest_age_s))+'s ago') if psych_latest_age_s is not None else ''}</div></div>
        <div><div class='mini-label'>Brain says</div><div class='mini-value {fusion_cls}'>{html.escape(fusion_text)}</div></div>
        <div><div class='mini-label' title="{EXP['upnl']}">Open uPnL · ETH qty</div><div class='mini-value {pnl_cls}'>{pnl_str} · {pos_qty:.6f}</div></div>
      </div>
    </div>
    <div>
      <div class='hero-head'>
        <div class='hero-label'>60-minute outlook</div>
        {version_pill_html}
      </div>
      <div class='hero-value {fusion_cls}'>{html.escape(fusion_text)}</div>
      <div class='hero-sub'>{outlook_sub}</div>
      {outlook_rows_html}
      <div class='hero-row' style='margin-top:6px'>
        <div><div class='mini-label' title="{EXP['q_free']}">Quote free</div><div class='mini-value'>{fmt_usd(q_free_v, 2, signed=False) if q_free_v is not None else '—'}</div></div>
        <div><div class='mini-label' title="{EXP['open_ord']}">Open ord</div><div class='mini-value'>{hb.get('open','—')}</div></div>
        <div><div class='mini-label'>{pnl_card_label}</div><div class='mini-value {pnl_card_class}'>{pnl_card_value}</div></div>
        <div><div class='mini-label'>Math</div><div class='mini-value'>{html.escape(str((mf_ctx_for_hero.get("inputs") or {}).get("math_version") or "—"))}</div></div>
      </div>
    </div>
  </div>
  <div style='margin-top:18px'>{pills_html}</div>
</div>
""", unsafe_allow_html=True)

if latest_hb is None:
    st.info("Waiting for first heartbeat in this session…")
    st.stop()

# ========== tabs ==========
# [PERF 2026-07-18] st.tabs renders EVERY tab's body on EVERY rerun (tabs are
# only a visual affordance) — six sections × 20s autorefresh pinned the server
# at 100% CPU and made each interaction wait a full multi-second re-render.
# A selector executes ONLY the visible section; the others cost nothing.
_SECTION_NAMES = ["Live Desk", "Macro Pulse", "Psychology", "X-Factor", "Knobs", "Agents Activity"]
selected_section = (
    st.segmented_control(
        "Section", _SECTION_NAMES, default="Live Desk",
        label_visibility="collapsed", key="main_section",
    )
    if hasattr(st, "segmented_control")
    else st.radio(
        "Section", _SECTION_NAMES, index=0, horizontal=True,
        label_visibility="collapsed", key="main_section",
    )
)
if selected_section not in _SECTION_NAMES:
    selected_section = "Live Desk"

def render_trade_readiness():
    """[TRADE-READINESS 2026-06-24] Live Desk "how close to a trade" bar.

    Renders the REAL entry funnel computed by phase_d_tick (P5/trade_readiness_latest.json):
    a single progress bar (fills as the bot approaches a trade; full = trade imminent),
    the live blocking gate, a per-gate segmented breakdown, and the ORCH/PM/ML/regime
    conviction context. Pure read; reflects actual gate state, not a gimmick."""
    import json as _json
    try:
        _p = Path("P5") / "trade_readiness_latest.json"
        d = _json.loads(_p.read_text(encoding="utf-8")) if _p.exists() else {}
    except Exception:
        d = {}
    if not d or str(d.get("schema", "")) != "trade.readiness.v1":
        st.markdown(
            "<div style='background:#111316;border:1px solid #1f2328;border-radius:12px;"
            "padding:14px 16px;margin-bottom:8px;color:#6b7078;font-size:0.82rem'>"
            "⏳ Trade-readiness meter warming up — the bot computes it each heartbeat once "
            "the Phase-D loop is live.</div>", unsafe_allow_html=True)
        return
    age = None
    try:
        age = time.time() - float(d.get("ts", 0.0) or 0.0)
    except Exception:
        age = None
    pct = float(d.get("pct", 0.0) or 0.0)
    state = str(d.get("state", "flat") or "flat")
    blocker = str(d.get("blocker_label", "") or "")
    stages = d.get("stages") or []
    sig = d.get("signals") or {}

    # headline color + status by state/closeness
    if state == "in_position":
        accent, status, head = "#2f9f66", "● IN TRADE", "Managing an open position"
        pct = 100.0
    elif state == "halt":
        accent, status, head = "#d35050", "■ HALTED", "Trading halted"
        pct = 0.0
    elif state == "cold":
        accent, status, head = "#6b7078", "○ warming", "Waiting for the compass feed"
    elif pct >= 80.0:
        accent, status, head = "#2f9f66", "▲ very close", f"Waiting on: {html.escape(blocker)}"
    elif pct >= 50.0:
        accent, status, head = "#c9a227", "▲ building", f"Waiting on: {html.escape(blocker)}"
    else:
        accent, status, head = "#5a8f6f", "· standing by", f"Waiting on: {html.escape(blocker)}"
    if age is not None and age > 180:
        status += f" · stale {age/60:.0f}m"

    # [S53 2026-07-11] the headline bar IS the oscillating composite readiness now;
    # the amber tick marks the pinned AND-funnel ("this gate refuses"). Pre-S53
    # payloads carry pressure_pct (the old composite) instead of funnel_pct — the
    # funnel ≤ composite invariant picks the right number either way.
    press = None
    try:
        _fp = d.get("funnel_pct")
        if _fp is not None:
            press = float(_fp)
        elif d.get("pressure_pct") is not None:
            press = min(pct, float(d.get("pressure_pct")))
    except Exception:
        press = None
    if press is not None and state == "flat":
        head += f" &nbsp;·&nbsp; <span style='color:#c9a227'>gate funnel {press:.0f}%</span>"

    # main bar (gradient fill + soft glow when high)
    glow = f"box-shadow:0 0 14px {accent}66;" if pct >= 80.0 else ""
    press_marker = (
        f"<div title='gate funnel {press:.0f}%' style='position:absolute;top:0;"
        f"left:{press:.1f}%;width:2px;height:100%;background:#c9a227;opacity:.85'></div>"
        if (press is not None and state == "flat") else "")
    bar_html = (
        f"<div style='background:#0c0d10;border:1px solid #1f2328;border-radius:8px;"
        f"height:26px;width:100%;overflow:hidden;position:relative'>"
        f"<div style='height:100%;width:{pct:.1f}%;{glow}"
        f"background:linear-gradient(90deg,{accent}99,{accent});transition:width .6s ease'></div>"
        f"{press_marker}"
        f"<div style='position:absolute;top:0;left:0;right:0;height:100%;display:flex;"
        f"align-items:center;justify-content:center;font-weight:700;font-size:0.92rem;"
        f"color:#ecedef;text-shadow:0 1px 3px #000'>{pct:.0f}% &nbsp;readiness index</div></div>"
    )

    # per-gate segmented funnel (each gate colored by its fill)
    segs = []
    for s_ in stages:
        f = float(s_.get("fill", 0.0) or 0.0)
        passed = bool(s_.get("passed"))
        col = "#2f9f66" if passed else ("#c9a227" if f >= 0.5 else "#3a3f46")
        w = float(s_.get("weight", 0.1) or 0.1)
        lbl = html.escape(str(s_.get("label", "")))
        det = html.escape(str(s_.get("detail", "")))
        segs.append(
            f"<div title='{lbl}: {det}' style='flex:{w:.3f};min-width:0;background:#0c0d10;"
            f"border:1px solid #1f2328;border-radius:5px;padding:4px 5px;overflow:hidden'>"
            f"<div style='height:4px;border-radius:3px;background:#16191d;margin-bottom:4px'>"
            f"<div style='height:100%;width:{f*100:.0f}%;background:{col};border-radius:3px'></div></div>"
            f"<div style='font-size:0.6rem;color:#a0a5ac;white-space:nowrap;overflow:hidden;"
            f"text-overflow:ellipsis'>{lbl}</div>"
            f"<div style='font-size:0.58rem;color:#6b7078;white-space:nowrap;overflow:hidden;"
            f"text-overflow:ellipsis'>{det}</div></div>")
    segs_html = "<div style='display:flex;gap:5px;margin-top:8px'>" + "".join(segs) + "</div>"

    # conviction context line — the operator's ORCH / PM / ML / regime advice
    def _pmtxt():
        nd = float(sig.get("pm_nudge", 0.0) or 0.0)
        s2 = str(sig.get("pm_signal", "") or "—")
        n = int(sig.get("pm_pillars", 0) or 0)
        return f"PM {nd:+.2f} {html.escape(s2)} ({n}p)"
    adx = sig.get("adx")
    ctx = (
        f"<span style='color:#a0a5ac'>ORCH EV</span> "
        + (f"{float(sig['orch_ev']):+.1f}bps" if sig.get('orch_ev') is not None else 'not ranked')
        +
        f"{' · stand-down' if sig.get('orch_standdown') else ''}"
        f" &nbsp;·&nbsp; <span style='color:#a0a5ac'>{_pmtxt()}</span>"
        f" &nbsp;·&nbsp; <span style='color:#a0a5ac'>ML</span> {float(sig.get('ml',0.5) or 0.5)*100:.0f}%"
        f" &nbsp;·&nbsp; <span style='color:#a0a5ac'>ADX</span> {adx if adx is not None else '—'}"
        f" {html.escape(str(sig.get('regime','') or ''))}"
        f" &nbsp;·&nbsp; legacy vol context {sig.get('vol_24h_bps') if sig.get('vol_24h_bps') is not None else '—'}bps"
    )
    if sig.get('readiness_basis') == 'adaptive_candidate_binary_v1':
        ctx += ('<br>Adaptive OX09 uses observed pass/refusal; awaiting assessment earns no credit. '
                'This index is not a probability and is not directly comparable with the legacy volatility index.')

    st.markdown(
        f"<div style='background:#111316;border:1px solid #1f2328;border-radius:12px;"
        f"padding:14px 16px 12px;margin-bottom:10px'>"
        f"<div style='display:flex;justify-content:space-between;align-items:baseline;margin-bottom:7px'>"
        f"<div style='font-size:0.74rem;letter-spacing:.08em;color:#a0a5ac;text-transform:uppercase'>"
        f"Trade readiness</div>"
        f"<div style='font-size:0.78rem;color:{accent};font-weight:600'>{status}</div></div>"
        f"{bar_html}"
        f"<div style='font-size:0.74rem;color:#6b7078;margin-top:6px'>{head}</div>"
        f"{segs_html}"
        f"<div style='font-size:0.68rem;color:#6b7078;margin-top:9px;border-top:1px solid #1f2328;"
        f"padding-top:7px'>{ctx}</div></div>", unsafe_allow_html=True)


def _tr_history_frame():
    """(df_from_log, hist_df_from_cache) — both time-indexed, tz-local naive.
    The version-local trade_readiness_log.csv is the rich multi-signal history
    (populates after the next bot restart); the live cache `history` array is the
    dense last-~30m [ts, overall] fallback so the trend chart is never empty."""
    df = None
    try:
        # [AUDIT+ 2026-07-11] stitch across version dirs: a restart opens a fresh
        # version folder with an empty log, which blanked this chart right when the
        # operator checks it. Concat the 3 most recently written version-local logs;
        # ts sort + dedupe keeps one continuous honest series (older logs without
        # pressure_pct just contribute NaN there).
        logs = sorted((v / "trade_readiness_log.csv" for v in all_version_dirs()
                       if (v / "trade_readiness_log.csv").exists()),
                      key=lambda p: p.stat().st_mtime, reverse=True)[:3]
        frames = [f for f in (pd.read_csv(p) for p in logs) if len(f)]
        if frames:
            raw = pd.concat(frames, ignore_index=True, sort=False)
            for c in ("ts", "overall", "pct", "pressure_pct", "funnel_pct",
                      "compass_int", "window_open",
                      "window_age_min", "vol_24h_bps", "adx", "orch_ev",
                      "pm_nudge", "pm_pillars", "compass_dir", "compass_agree"):
                if c in raw.columns:
                    raw[c] = pd.to_numeric(raw[c], errors="coerce")
            raw = (raw.dropna(subset=["ts"]).drop_duplicates(subset=["ts"])
                   .sort_values("ts"))
            # [S53 2026-07-11] semantic migration: pct is now the oscillating
            # composite and funnel_pct the pinned AND-funnel. Old rows carried the
            # funnel in pct and the composite in pressure_pct; funnel ≤ composite
            # always, so max/min reconstructs both exactly. Pre-S49 rows (no
            # pressure_pct) only knew the funnel — carry it in both.
            if "pressure_pct" not in raw.columns:
                raw["pressure_pct"] = float("nan")
            if "funnel_pct" not in raw.columns:
                raw["funnel_pct"] = float("nan")
            old = raw["funnel_pct"].isna()
            both = old & raw["pressure_pct"].notna() & raw["pct"].notna()
            hi = raw[["pct", "pressure_pct"]].max(axis=1)
            lo = raw[["pct", "pressure_pct"]].min(axis=1)
            raw.loc[both, "funnel_pct"] = lo[both]
            raw.loc[both, "pct"] = hi[both]
            raw.loc[old & ~both, "funnel_pct"] = raw.loc[old & ~both, "pct"]
            raw["t"] = (pd.to_datetime(raw["ts"], unit="s", utc=True)
                        .dt.tz_convert(TZ).dt.tz_localize(None))
            df = raw
    except Exception:
        df = None
    hist = None
    try:
        p = Path("P5") / "trade_readiness_latest.json"
        d = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        h = d.get("history") or []
        # [AUDIT+ 2026-07-10] rows are [ts, overall] or [ts, overall, pressure] —
        # tolerate both (index, never unpack).
        rows = [(float(r[0]), float(r[1]) * 100.0,
                 (float(r[2]) * 100.0 if len(r) > 2 and r[2] is not None else None))
                for r in h if r and r[0] is not None and r[1] is not None]
        if rows:
            hh = pd.DataFrame(rows, columns=["ts", "pct", "funnel_pct"])
            # [S53] slot[2] was pressure (== old composite) pre-restart and is the
            # funnel post-restart; funnel ≤ composite disambiguates per row.
            _hi = hh[["pct", "funnel_pct"]].max(axis=1)
            _lo = hh[["pct", "funnel_pct"]].min(axis=1)
            _has2 = hh["funnel_pct"].notna()
            hh.loc[_has2, "pct"] = _hi[_has2]
            hh.loc[_has2, "funnel_pct"] = _lo[_has2]
            hh["t"] = (pd.to_datetime(hh["ts"], unit="s", utc=True)
                       .dt.tz_convert(TZ).dt.tz_localize(None))
            hist = hh
    except Exception:
        hist = None
    return df, hist


def render_trade_readiness_history(range_choice: str):
    """[TRADE-READINESS-HISTORY 2026-06-24] The closeness TREND under the Live Desk
    readiness bar. ONE wide chart: % to a trade over time, across the SAME range the
    History section below uses (`range_choice`) — no separate time selector. Sourced
    from the live cache history (dense, recent) for Session, else the version-local
    readiness log; real data only, never synthetic."""
    df, hist = _tr_history_frame()
    if (df is None or not len(df)) and (hist is None or not len(hist)):
        return  # nothing to show yet (the bar already renders the warming-up note)

    # Map the shared range control to a cutoff. Session -> the dense cache history
    # (~recent); a day-range -> the log filtered to now-Nd; All -> the whole log.
    days = range_map.get(range_choice, ("session", None))[1]
    now = time.time()
    _cols = ["t", "ts", "pct"] + (["funnel_pct"] if (df is not None and "funnel_pct" in getattr(df, "columns", [])) else [])
    if range_choice == "Session":
        trend = hist
    else:
        cutoff = (now - float(days) * 86400.0) if days is not None else 0.0
        logw = (df[df["ts"] >= cutoff][_cols].copy()
                if (df is not None and len(df)) else None)
        trend = logw if (logw is not None and len(logw) >= 2) else hist
    if trend is None or len(trend) < 1:
        return

    has_pressure = ("funnel_pct" in trend.columns
                    and trend["funnel_pct"].notna().any())
    st.markdown(
        "<div style='display:flex;justify-content:space-between;align-items:baseline;"
        "margin:2px 0 6px'>"
        "<div style='font-size:0.74rem;letter-spacing:.08em;color:#a0a5ac;"
        "text-transform:uppercase'>Readiness history</div>"
        f"<div style='font-size:0.66rem;color:#6b7078'>readiness (oscillates with the market)"
        + (" · <span style='color:#c9a227'>amber = gate funnel (the blocking gate's math)</span>" if has_pressure else "")
        + f" · {html.escape(str(range_choice))}"
        " · follows the History range below</div></div>", unsafe_allow_html=True)

    base = alt.Chart(trend)
    area = base.mark_area(color=GREEN, opacity=0.16, interpolate="monotone").encode(
        x=alt.X("t:T", axis=alt.Axis(title=None, format="%H:%M")),
        y=alt.Y("pct:Q", scale=alt.Scale(domain=[0, 100]),
                axis=alt.Axis(title="% to a trade", values=[0, 25, 50, 75, 100])))
    line = base.mark_line(color=GREEN, strokeWidth=2, interpolate="monotone").encode(
        x="t:T", y="pct:Q")
    r80 = alt.Chart(pd.DataFrame({"y": [80]})).mark_rule(
        color=GREEN, strokeDash=[3, 3], opacity=0.55).encode(y="y:Q")
    r50 = alt.Chart(pd.DataFrame({"y": [50]})).mark_rule(
        color="#c9a227", strokeDash=[2, 4], opacity=0.5).encode(y="y:Q")
    pts = base.mark_circle(size=26, color=GREEN, opacity=0).encode(
        x="t:T", y="pct:Q",
        tooltip=[alt.Tooltip("t:T", title="time", format="%H:%M"),
                 alt.Tooltip("pct:Q", title="readiness", format=".0f")])
    chart = area + r50 + r80 + line + pts
    if has_pressure:
        # [S53 2026-07-11] the gate-funnel overlay: the sequential AND-funnel pinned
        # at the first refusing gate — the headline green line is the oscillating
        # composite readiness the operator calibrates against missed opportunities.
        pline = base.mark_line(color="#c9a227", strokeWidth=1.6, opacity=0.85,
                               interpolate="monotone", strokeDash=[5, 3]).encode(
            x="t:T", y="funnel_pct:Q",
            tooltip=[alt.Tooltip("t:T", title="time", format="%H:%M"),
                     alt.Tooltip("funnel_pct:Q", title="gate funnel", format=".0f")])
        chart = chart + pline
    st.altair_chart(apply_chart_theme(chart, height=168),
                    width="stretch")


if selected_section == "Live Desk":
    render_trade_readiness()
    # the trend chart follows the History range control below (read from session_state
    # so the one selector drives both; defaults to "Session" before first interaction)
    render_trade_readiness_history(st.session_state.get("desk_range_choice", "Session"))
    # ========== market + signal ==========
    section("Market &amp; signal", "Current heartbeat reading — hover the ? icon on each tile for detail")
    c = st.columns(8)
    c[0].metric("Spread",    f"{to_float(hb.get('sprd')) or 0:.4f}", help=EXP["spread"])
    c[1].metric("Vol norm",  f"{to_float(hb.get('norm')) or 0:.3f}", help=EXP["vol_norm"])
    c[2].metric("RSI",       f"{to_float(hb.get('rsi')) or 0:.1f}",  help=EXP["rsi"])
    c[3].metric("Dir",       hb.get("dir", "—"), help=EXP["dir"])
    c[4].metric("ADX",       f"{to_float(hb.get('adx')):.1f}" if to_float(hb.get("adx")) is not None else "—", help=EXP["adx"])
    c[5].metric("OBI",       f"{to_float(hb.get('obi')) or 0:+.2f}", help=EXP["obi"])
    tp1_display = hb.get("tp1_order") if str(hb.get("tp1_order", "") or "").strip() not in {"", "-"} else hb.get("tp1", "—")
    tp2_display = hb.get("tp2_order") if str(hb.get("tp2_order", "") or "").strip() not in {"", "-"} else hb.get("tp2", "—")
    c[6].metric("TP1 order", tp1_display, help=EXP["tp1"])
    c[7].metric("TP2 order", tp2_display, help=EXP["tp2"])

    if snapshot_hidden_position:
        tp_refs = []
        if state.get("tp1_order"):
            tp_refs.append("TP1 tracked")
        if state.get("tp2_order"):
            tp_refs.append("TP2 tracked")
        math_bits = []
        if position_notional_math:
            math_bits.append(f"notional {position_notional_math}")
        if position_upnl_math:
            math_bits.append(f"uPnL {position_upnl_math}")
        st.warning(
            "Tracked position is active but the heartbeat snapshot is dust-suppressed "
            f"(`pos=0.00 side=-`). Dashboard qty source: {position_qty_source}; "
            "side/avg may fall back to state. "
            f"{effective_side} qty {pos_qty:.8f}. "
            + ("; ".join(math_bits) + ". " if math_bits else "")
            + ("; ".join(tp_refs) if tp_refs else "No TP refs in state.")
        )

    cc = st.columns(3)
    cc[0].metric("p_trend",  f"{p_t:.2f}", help=EXP["p_trend"])
    cc[0].markdown(bar(p_t, GREEN), unsafe_allow_html=True)  # high = good (trending)
    cc[1].metric("p_chop",   f"{p_c:.2f}", help=EXP["p_chop"])
    cc[1].markdown(bar(p_c, RED),   unsafe_allow_html=True)  # high = bad (choppy)
    cc[2].metric("p_break",  f"{p_b:.2f}", help=EXP["p_break"])
    cc[2].markdown(bar(p_b, GREEN), unsafe_allow_html=True)  # high = good (breakout signal)

    # ========== history ==========
    section("History", "Heartbeat time series across the selected range")
    range_choice = st.segmented_control(
        "Range", options=list(range_map.keys()), default="Session",
        label_visibility="collapsed", key="desk_range_choice",
    ) if hasattr(st, "segmented_control") else st.radio(
        "Range", list(range_map.keys()), index=0, horizontal=True,
        label_visibility="collapsed", key="desk_range_choice",
    )
    if range_choice not in range_map:
        range_choice = "Session"

    key, days = range_map[range_choice]
    session_range_start = None
    if key == "session":
        if not hb_cur.empty:
            log_range = hb_cur.tail(SESSION_HEARTBEATS).copy()
            session_range_start = log_range["ts_parsed"].min()
        else:
            log_range = cur_df
    else:
        log_range = load_logs_in_range(days)

    range_start_ts = None
    if days is not None:
        cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=days)
        range_start_ts = cutoff
        ledg_range = ledger[ledger["ts"] >= cutoff] if not ledger.empty else pd.DataFrame()
    elif key == "session":
        range_start_ts = session_range_start
        ledg_range = ledger[ledger["ts"] >= session_range_start] if session_range_start is not None and not ledger.empty else pd.DataFrame()
    else:
        ledg_range = ledger

    exits_r = ledg_range[ledg_range.get("event") == "EXIT_DONE"].copy() if not ledg_range.empty else pd.DataFrame()
    if not exits_r.empty:
        exits_r = exits_r.sort_values("ts")
        exits_r["ts_local"] = exits_r["ts"].dt.tz_convert(TZ)
        exits_r["pnl_pct"] = exits_r["pnl_bps_net"] / 100
        exits_r["cum_pct"] = exits_r["pnl_pct"].cumsum()
        if {"qty", "entry_px"}.issubset(exits_r.columns):
            exits_r["pnl_usd"] = exits_r["pnl_bps_net"] * exits_r["entry_px"] * exits_r["qty"] / 10000

    hb_range = log_range[log_range.get("code") == "HB"].copy() if not log_range.empty else pd.DataFrame()
    range_assets = hb_net_asset_series(hb_range)
    range_account_delta = None
    range_account_delta_pct = None
    if len(range_assets) >= 2:
        range_start_asset = float(range_assets.iloc[0])
        range_latest_asset = float(range_assets.iloc[-1])
        range_account_delta = range_latest_asset - range_start_asset
        if range_start_asset > 0:
            range_account_delta_pct = range_account_delta / range_start_asset * 100.0
    # [UI 2026-07-22] Operator layout: the trades-vs-opportunities graph is
    # the headline of the desk and now sits ABOVE the heartbeat price charts.
    # [DAILY AUDIT FIX] Build identities/lifecycles from complete history first;
    # the selected range may hide a prior entry but can never rename its trade.
    comparison_range_start = trade_opportunity_range_start(
        key, range_start_ts, session_start_utc
    )
    trade_model = filter_trade_model_to_range(
        build_recent_round_trip_model(ledger),
        comparison_range_start,
    )
    active_trade_model = build_active_position_model(
        state,
        hb,
        latest_hb["ts_parsed"] if latest_hb is not None else None,
        vdir.name,
        effective_side,
        pos_qty,
        upnl_pct,
        upnl_usd_v,
    )
    if not active_trade_model.empty:
        active_id = str(active_trade_model.iloc[0].get("trade_id", "") or "")
        if active_id and not trade_model.empty and "trade_id" in trade_model.columns:
            trade_model = trade_model[trade_model["trade_id"].astype(str) != active_id].copy()
        trade_model = pd.concat([trade_model, active_trade_model], ignore_index=True, sort=False)
    (
        opportunity_clusters,
        comparison_links,
        opportunity_identity_error,
        opportunity_source_available,
    ) = load_cross_version_trade_opportunity_evidence(
        trade_model,
        vdir,
        comparison_range_start,
    )
    # [S79 LOOP] Desk grades feed the graph, the panel below, and (via the
    # telemetry bus) the ML corpus — one loop, one source file.
    desk_df = load_opportunity_desk_review(str(vdir))
    desk_grade_map: dict = {}
    if not desk_df.empty and "opportunity_id" in desk_df.columns:
        rank = {"A": 0, "B": 1, "C": 2, "D": 3}
        for opp_id, group in desk_df.groupby("opportunity_id"):
            graded = group[group["grade"].isin(rank)]
            if graded.empty or not str(opp_id):
                continue
            best_grade = min(graded["grade"], key=lambda g: rank[g])
            best_rows = graded[graded["grade"] == best_grade]
            net = best_rows["tradeable_net_bps"].max() if "tradeable_net_bps" in best_rows else None
            net_label = f"{float(net) / 100.0:+.2f}%" if pd.notna(net) else "—"
            desk_grade_map[str(opp_id)] = (best_grade, net_label)

    if opportunity_identity_error:
        timeline_ch = None
    else:
        timeline_ch = trade_opportunity_timeline_chart(
            trade_model,
            opportunity_clusters,
            comparison_links,
            desk_grade_map or None,
        )
    if opportunity_identity_error:
        st.error(
            "Opportunity identity integrity check failed; the graph and linked "
            "fallback are hidden to avoid showing renamed or partial evidence. "
            f"{opportunity_identity_error}"
        )
    elif timeline_ch is not None:
        chart_header(
            "Trades vs opportunities",
            "Actual holds and opportunity-miner waves share one time axis, so overlap and timing are directly comparable.",
        )
        st.markdown(
            "<div style='display:flex;flex-wrap:wrap;gap:12px;margin:2px 0 10px;color:var(--ink3);font-size:.7rem'>"
            f"<span><b style='color:{GREEN}'>━</b> long / buy</span>"
            f"<span><b style='color:{RED}'>━</b> short / sell</span>"
            "<span><b style='color:var(--ink2)'>━━</b> actual hold</span>"
            "<span><b style='color:var(--ink2)'>▭</b> miner-wave outline</span>"
            "<span>◆ wave onset</span><span>┆ entry time</span>"
            "<span>└ onset→entry lag trace</span><span>+ lag / − lead</span>"
            "<span>timing match, not causation</span><span>✓ / ✕ result</span>"
            "</div>",
            unsafe_allow_html=True,
        )
        st.altair_chart(timeline_ch, width="stretch")
        _skipped = (opportunity_clusters.attrs.get("context_skipped")
                    if isinstance(opportunity_clusters, pd.DataFrame) else None)
        if _skipped:
            st.caption("Earlier-version miner files skipped (identity check failed): "
                       + "; ".join(_skipped))
    elif not opportunity_source_available:
        st.caption("Opportunity miner graph waiting for daily_opportunity_annotations.csv")
    else:
        st.info(
            "No trades or opportunity windows in the last 48h to chart. This is the "
            "real state, not a stuck page — if the amber ‘now’ line elsewhere matches "
            "your clock, the dashboard is live and simply has nothing recent to show. "
            "If the page looks frozen at an old time, refresh the browser tab."
        )

    # [DAILY AUDIT FIX 2026-07-17] Miner liveness at the point of use: the graph
    # sitting still is normal on a quiet tape (windows must beat the day-scaled
    # threshold), but the operator could not tell that apart from a dead agent.
    miner_health = opp_miner_freshness(str(vdir))
    if miner_health is not None:
        newest_ts = miner_health["newest_start"]
        run_age = miner_health["run_age_min"]
        if newest_ts is not None:
            newest_s = newest_ts.tz_convert(TZ).strftime("%b %d %H:%M")
            quiet_min = max(
                0,
                int((pd.Timestamp.now(tz="UTC") - newest_ts.tz_convert("UTC")).total_seconds() // 60),
            )
            hours, minutes = divmod(quiet_min, 60)
            quiet_s = f"{hours}h {minutes:02d}m" if hours else f"{minutes}m"
            note = (
                f"Miner is alive — it last checked {run_age:.0f} min ago and checks every 15 min. "
                f"The newest opportunity it found started {newest_s}. "
                f"Nothing since = the market has been too quiet for {quiet_s} "
                "(no move big enough to count), NOT a frozen chart — watch the amber 'now' line keep moving."
            )
        else:
            note = (
                f"Miner is alive — it last checked {run_age:.0f} min ago and checks every 15 min. "
                "No opportunity windows found yet in this version's history."
            )
        if run_age > 45:
            st.warning(
                f"⚠ The miner has NOT run for {run_age:.0f} min (3+ cycles missed) — it may actually be down. "
                "Check run_logs/support_agent_daily_opportunity_miner.log"
            )
        else:
            st.caption(note)


    if hb_range.empty:
        st.caption("no heartbeats in range")
    else:
        # [PERF 2026-07-18] .apply(parse_hb).apply(pd.Series) measured 13x
        # slower (1.9s per 5k rows) than building the frame in one pass; this
        # runs every rerun on the whole selected range.
        parsed = pd.DataFrame(
            [parse_hb(v) for v in hb_range["detail"]], index=hb_range.index
        )
        parsed["ts"] = hb_range["ts_parsed"].dt.tz_convert(TZ)
        for col in NUMERIC:
            if col in parsed.columns: parsed[col] = parsed[col].apply(to_float)
        for col in DURATION:
            if col in parsed.columns: parsed[col] = parsed[col].apply(to_secs)
        for col in ("tp1", "tp2", "tp1_order", "tp2_order"):
            if col in parsed.columns:
                parsed[f"{col}_pct"] = parsed[col].apply(to_pct_float)
        if "dir" in parsed.columns:
            parsed["dir_scaled"] = parsed["dir"].apply(lambda v: (v * 50.0) + 50.0 if v is not None else None)

        def _tp_target(row, pct_col: str):
            avg_v = row.get("avg")
            pct_v = row.get(pct_col)
            if pd.isna(avg_v) or pd.isna(pct_v):
                return None
            side_v = str(row.get("side", "")).lower()
            if side_v in ("short", "sell"):
                mult = -1.0
            elif side_v in ("long", "buy"):
                mult = 1.0
            else:
                dir_v = row.get("dir")
                mult = -1.0 if pd.notna(dir_v) and float(dir_v) < 0 else 1.0
            return float(avg_v) * (1.0 + mult * float(pct_v) / 100.0)

        if "tp1_order_pct" in parsed.columns and "tp1_pct" in parsed.columns:
            parsed["tp1_current_pct"] = parsed["tp1_order_pct"].combine_first(parsed.get("tp1_pct"))
        elif "tp1_order_pct" in parsed.columns:
            parsed["tp1_current_pct"] = parsed["tp1_order_pct"]
        elif "tp1_pct" in parsed.columns:
            parsed["tp1_current_pct"] = parsed["tp1_pct"]
        if "tp2_order_pct" in parsed.columns and "tp2_pct" in parsed.columns:
            parsed["tp2_current_pct"] = parsed["tp2_order_pct"].combine_first(parsed.get("tp2_pct"))
        elif "tp2_order_pct" in parsed.columns:
            parsed["tp2_current_pct"] = parsed["tp2_order_pct"]
        elif "tp2_pct" in parsed.columns:
            parsed["tp2_current_pct"] = parsed["tp2_pct"]

        if {"avg", "tp1_current_pct"}.issubset(parsed.columns):
            parsed["tp1_px"] = parsed.apply(lambda row: _tp_target(row, "tp1_current_pct"), axis=1)
        if {"avg", "tp2_current_pct"}.issubset(parsed.columns):
            parsed["tp2_px"] = parsed.apply(lambda row: _tp_target(row, "tp2_current_pct"), axis=1)
        parsed = parsed.set_index("ts")

        span = parsed.index.max() - parsed.index.min()
        st.caption(f"{len(parsed):,} heartbeats · {parsed.index.min().strftime('%b %d %H:%M')} → "
                   f"{parsed.index.max().strftime('%b %d %H:%M')} · span {span}")

        CHART_H = 280
        # [UI 2026-07-22] Operator layout: Price (ETH-USDT) is the ONLY wide
        # chart — full width but the SAME height as every other panel. Regime
        # probabilities is back to the standard half-width grid size beside RSI.
        chart_header("Price (ETH-USDT)",
                     "Mark price with TP1/TP2 overlays when in position. Full width; axis fit to recent prices.")
        if "px" in parsed.columns:
            ch = price_tp_chart(parsed, height=CHART_H)
            if ch is not None:
                st.altair_chart(ch, width="stretch")

        row1 = st.columns(2)
        with row1[0]:
            chart_header("Regime probabilities",
                         "Model's odds on each state. Above the dotted 50% line = more likely than not.")
            regime_vals = regime_current_values(parsed)
            if regime_vals:
                st.markdown(regime_probability_chips(regime_vals), unsafe_allow_html=True)
            regime_ch = regime_prob_chart(parsed, height=CHART_H)
            if regime_ch is not None:
                st.altair_chart(regime_ch, width="stretch")
        with row1[1]:
            chart_header("RSI",
                         "Momentum 0–100. Shaded bands: red ≥70 overbought, green ≤30 oversold.")
            rsi_chip = rsi_state_chip(parsed)
            if rsi_chip:
                st.markdown(rsi_chip, unsafe_allow_html=True)
            if "rsi" in parsed.columns:
                st.altair_chart(rsi_chart(parsed, height=CHART_H), width="stretch")

        row2 = st.columns(2)
        with row2[0]:
            chart_header("Direction / ADX",
                         "Trend strength (ADX ≥25 = trending) and which way the bias leans.")
            adx_chip = direction_adx_chips(parsed)
            if adx_chip:
                st.markdown(adx_chip, unsafe_allow_html=True)
            ch = direction_adx_chart(parsed, height=CHART_H)
            if ch is not None:
                st.altair_chart(ch, width="stretch")
        with row2[1]:
            chart_header("Order-book imbalance (OBI)",
                         "Green = more bids (buyers), red = more asks (sellers). Zero = balanced.")
            obi = obi_chip(parsed)
            if obi:
                st.markdown(obi, unsafe_allow_html=True)
            if "obi" in parsed.columns:
                st.altair_chart(signed_line_chart(parsed, "obi", "obi",
                                                  domain=[-1, 1], height=CHART_H),
                                width="stretch")

        row3 = st.columns(2)
        with row3[0]:
            chart_header("Vol-norm",
                         "Volatility vs its recent baseline. Dotted 1.0 line = normal.")
            vol = volnorm_chip(parsed)
            if vol:
                st.markdown(vol, unsafe_allow_html=True)
            if "norm" in parsed.columns:
                st.altair_chart(line_chart(parsed, "norm", "norm", color=NEUTRAL, height=CHART_H, baseline=1.0),
                                width="stretch")
        with row3[1]:
            chart_header("Spread",
                         "Bid-ask spread in quote units. Tight is cheap to trade, wide is costly.")
            sprd = spread_chip(parsed)
            if sprd:
                st.markdown(sprd, unsafe_allow_html=True)
            if "sprd" in parsed.columns:
                st.altair_chart(line_chart(parsed, "sprd", "sprd", color=RED, height=CHART_H),
                                width="stretch")

        row4 = st.columns(2)
        with row4[0]:
            chart_header("Feed health (WS age)",
                         "Seconds since the last websocket tick. Fresh is near zero.")
            feed = feed_health_chip(parsed)
            if feed:
                st.markdown(feed, unsafe_allow_html=True)
            if "ws_age" in parsed.columns:
                st.altair_chart(line_chart(parsed, "ws_age", "seconds", color=RED, height=CHART_H),
                                width="stretch")
        with row4[1]:
            chart_header("Cancel activity (c1 / c5)",
                         "Recent cancel bursts — c1 = last minute, c5 = last 5 minutes.")
            cancel = cancel_chip(parsed)
            if cancel:
                st.markdown(cancel, unsafe_allow_html=True)
            fields = [c for c in ("c1", "c5") if c in parsed.columns]
            if fields:
                st.altair_chart(multi_line_chart(parsed, fields, "seconds",
                                                 colors=[RED, NEUTRAL], height=CHART_H, legend=False),
                                width="stretch")

        row5 = st.columns(2)
        with row5[0]:
            chart_header("Ledger cumulative PnL (%)",
                         "Running sum of net realized ledger exits. Account delta below is cash truth.")
            if exits_r.empty:
                st.caption("no closed trades in range")
            else:
                pnl_chip = ledger_pnl_chip(exits_r["cum_pct"].iloc[-1] if "cum_pct" in exits_r.columns and not exits_r.empty else None)
                if pnl_chip:
                    st.markdown(pnl_chip, unsafe_allow_html=True)
                st.altair_chart(
                    pnl_line_chart(exits_r.set_index("ts_local")[["cum_pct"]], "cum_pct", "%", height=CHART_H),
                    width="stretch",
                )

    # ========== PnL history ==========
    section("PnL over time",
            f"Account delta is primary when net_asset heartbeats exist; ledger estimate subtracts {FEE_BPS_ROUND_TRIP:.0f} bps per EXIT_DONE row")
    ledger_net_pct = exits_r["pnl_pct"].sum() if not exits_r.empty else None
    ledger_net_usd = exits_r["pnl_usd"].sum() if not exits_r.empty and "pnl_usd" in exits_r.columns else None
    range_last_trade_net_usd = None
    range_last_trade_label = "—"
    if not exits_r.empty:
        try:
            range_last_exit = exits_r.sort_values("ts").iloc[-1]
            if "pnl_usd" in exits_r.columns and pd.notna(range_last_exit.get("pnl_usd")):
                range_last_trade_net_usd = float(range_last_exit["pnl_usd"])
            range_last_ts = range_last_exit["ts_local"].strftime("%H:%M") if pd.notna(range_last_exit.get("ts_local")) else "—"
            range_last_trade_label = f"{range_last_ts} · {range_last_exit.get('worker_tag', '—')} · {range_last_exit.get('exit_reason', '—')}"
        except Exception:
            pass
    win_rate = (exits_r["pnl_pct"] > 0).mean() * 100 if not exits_r.empty else None
    c = st.columns(5)
    c[0].metric("Ledger exits", len(exits_r), help=EXP["trades"])
    c[1].metric("Ledger net %", fmt_pct(ledger_net_pct) if ledger_net_pct is not None else "—", help=EXP["net_bps"])
    c[2].metric(
        "Last trade net",
        fmt_usd(range_last_trade_net_usd, 4) if range_last_trade_net_usd is not None else "—",
        help=f"{EXP['last_trade_net']} Last: {range_last_trade_label}",
    )
    c[3].metric("Account Δ", fmt_usd(range_account_delta, 4) if range_account_delta is not None else "—", help=EXP["account_delta"])
    c[4].metric("Win rate", f"{win_rate:.0f}%" if win_rate is not None else "—", help=EXP["win_rate"])

    if range_account_delta is not None and ledger_net_usd is not None:
        delta_gap = range_account_delta - ledger_net_usd
        st.caption(
            f"Account Δ {fmt_usd(range_account_delta, 4)}"
            + (f" ({fmt_pct(range_account_delta_pct)})" if range_account_delta_pct is not None else "")
            + f" vs ledger estimate {fmt_usd(ledger_net_usd, 4)}; gap {fmt_usd(delta_gap, 4)}. "
            "Ledger rows can miss partial TP fills or use fallback exit prices, so account Δ is the cash-truth check."
        )
    elif range_account_delta is not None:
        st.caption(f"Account Δ {fmt_usd(range_account_delta, 4)} from heartbeat net_asset; no closed ledger exits in range.")
    elif exits_r.empty:
        st.caption("no closed ledger exits in range and no net_asset account delta available")

    recent_round_trips = format_recent_round_trips(trade_model)
    if not recent_round_trips.empty:
        with st.expander("Recent trades · grouped round trips", expanded=False):
            st.caption("Canonical trade IDs · opened time and closed/covered time are separate")
            tbl = recent_round_trips.tail(25).copy()
            st.dataframe(tbl, width="stretch", hide_index=True, height=360)


    opportunity_rows = build_opportunity_table(opportunity_clusters)
    if not opportunity_rows.empty:
        with st.expander("Opportunity miner · grouped waves", expanded=False):
            st.caption("Immutable date + O serial · related 15m/60m windows share one canonical wave ID")
            st.dataframe(opportunity_rows.tail(25), width="stretch", hide_index=True, height=320)

    # [S77 2026-07-18] Desk review: how a professional desk grades each window
    # — could it actually have been traded, net of fees, given the pain en
    # route and the market state at onset? Research-only labels.
    # (desk_df loaded above, before the timeline chart, and shared here.)
    if not desk_df.empty:
        counts = desk_df["grade"].value_counts()
        summary = " · ".join(
            f"{grade} ×{int(counts[grade])}"
            for grade in ("A", "B", "C", "D", "ungraded")
            if grade in counts
        )
        with st.expander(f"Opportunity desk review · tradeability grades ({summary})", expanded=False):
            st.caption(
                "A = desk quality (confirms fast, nets ≥0.40% after the 0.30% fee, low pain) · "
                "B = tradeable · C = thin or painful · D = hindsight-only (never confirmed before its peak). "
                "Research labels — they never touch live trading."
            )
            # [FIX 2026-07-19] Cleaned columns: the raw start_iso showed the
            # repetitive "-07:00" Pacific offset on every row, and the desk_note
            # column duplicated every other column (net/lag/pain/regime/adx/rsi/
            # session). Show a tidy local time and the structured fields only;
            # the full narrative note still lives in opportunity_desk_review.csv
            # and the .md report for the agents' meeting.
            disp = desk_df.tail(30).copy()
            when = (
                pd.to_datetime(disp.get("start_iso"), errors="coerce", utc=True)
                .dt.tz_convert(TZ)
                .dt.strftime("%b %d %H:%M")
            )

            def _pct(col: str, signed: bool = True) -> pd.Series:
                vals = pd.to_numeric(disp.get(col), errors="coerce") / 100.0
                fmt = "{:+.2f}%" if signed else "{:.2f}%"
                return vals.map(lambda x: fmt.format(x) if pd.notna(x) else "—")

            lag = pd.to_numeric(disp.get("confirmation_lag_s"), errors="coerce")
            table = pd.DataFrame(
                {
                    "wave": disp.get("opportunity_code", ""),
                    "when": when,
                    "side": disp.get("expected_side", "").astype(str).str.upper(),
                    "tf": disp.get("timeframe_min", "").astype(str) + "m",
                    "grade": disp.get("grade", ""),
                    "net after fee": _pct("tradeable_net_bps"),
                    "confirm lag": lag.map(lambda s: f"{int(s)}s" if pd.notna(s) else "—"),
                    "pain after entry": _pct("mae_after_confirmation_bps", signed=False),
                    "regime": disp.get("regime", ""),
                    "adx": disp.get("adx", ""),
                    "rsi": disp.get("rsi", ""),
                    "session": disp.get("session", ""),
                }
            )
            st.dataframe(table, width="stretch", hide_index=True, height=340)

    with st.expander("Trade decision flow · recent trades", expanded=False):
        render_trade_node_flow()

    latest_hb_rows = build_latest_heartbeat_table(hb_range, limit=24)
    if not latest_hb_rows.empty:
        with st.expander("Latest heartbeats (raw Live Desk math rows)", expanded=False):
            st.caption("Raw heartbeat rows used by Live Desk math; newest first.")
            st.dataframe(latest_hb_rows.iloc[::-1], width="stretch", hide_index=True, height=320)

    # ========== events ==========
    section("Events", "Non-heartbeat log lines — filter by code or detail substring")
    non_hb = log_range[log_range.get("code") != "HB"].copy() if not log_range.empty else pd.DataFrame()
    if non_hb.empty:
        st.caption("no events in range")
    else:
        ec = st.columns([1, 3])
        with ec[0]:
            counts = non_hb["code"].value_counts().head(20).rename("n")
            st.dataframe(counts, width="stretch", height=380)
        with ec[1]:
            flt = st.text_input("filter", "", placeholder="GHOST, EMERGENCY, ENTRY, EXIT, …",
                                label_visibility="collapsed")
            view = non_hb
            if flt:
                m = view["code"].astype(str).str.contains(flt, case=False, na=False) | \
                    view["detail"].astype(str).str.contains(flt, case=False, na=False)
                view = view[m]
            view = view.tail(60).iloc[::-1][["ts", "level", "code", "detail"]].copy()
            view["ts"] = pd.to_datetime(view["ts"], errors="coerce").dt.tz_convert(TZ).dt.strftime("%m-%d %H:%M:%S")
            st.dataframe(view, width="stretch", hide_index=True, height=380)

if selected_section == "Macro Pulse":
    render_p5_context_tab(vdir)
    # [2026-05-17] Recent PM-tier events from the current session PRL CSV
    # (TQM verdict penalty, PM uncertainty assist, cell penalty, THESIS_DEAD
    # suppress, MiroFish vol-shock allow, ML model load/stale). Lets the
    # operator see what the PM stack actually did without grepping.
    section(
        "Recent PM events · this session",
        "Tail of PM-tier engine telemetry rows from the current PRL CSV. "
        "Empty when nothing fired this session — the stack is mostly defensive.",
    )
    _render_recent_pm_events_panel(cur_df)

if selected_section == "Psychology":
    render_phase_d_tab(vdir, cur_df)

if selected_section == "X-Factor":
    render_x_factor_tab(vdir, cur_df)

if selected_section == "Knobs":
    render_knobs_tab()

if selected_section == "Agents Activity":
    render_agents_activity_tab(vdir)

# ========== footer ==========
st.markdown(f"<div style='margin-top:22px;color:var(--ink3);font-size:0.72rem'>"
            f"Source · {vdir.name} · log {current_log.name if current_log else '—'} · "
            f"refreshed {datetime.now().astimezone().strftime('%H:%M:%S %Z')}"
            f"</div>", unsafe_allow_html=True)
