"""Velocity operator dashboard, first shell (S04-P07; the full build is S15).

Run:  .venv/bin/streamlit run dashboard/app.py
Read-only: it reads planning/backlog.json and nothing else, and writes nothing.
Parts that are not built yet say so instead of showing zeros (V1 lesson, research 12 §2.1).
"""
from __future__ import annotations

import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import streamlit as st  # noqa: E402

from progress import load_backlog, summarize  # noqa: E402
from velocity_resources.ui import (  # noqa: E402
    DARK,
    HeroPanel,
    bar,
    hero_html,
    inject_css,
    pill,
    render_html,
    section,
    stat_chip_row,
)

st.set_page_config(page_title="Velocity", layout="wide", initial_sidebar_state="collapsed")
inject_css()

backlog = load_backlog()
p = summarize(backlog)

# Hero bar (S15 item 1): only the mode is real today; the rest are honest placeholders.
NOT_YET = "not built yet"
PILL = {"DONE": "green", "IN PROGRESS": "amber", "REVIEW": "amber", "BLOCKED": "red"}
left = HeroPanel(
    label="Mode", value="DEV", value_cls="",
    sub="No trading code runs yet. LIVE is never the default.",
    rows=((("Broker", "not connected"), ("Account", NOT_YET), ("Market", NOT_YET)),),
)
right = HeroPanel(
    label="Build progress", value=f"{p.packages_done}/{p.packages_total} packages",
    sub=f"Waiting on you: {len(p.waiting)}",
    rows=((("Data", NOT_YET), ("SI2601", NOT_YET), ("Risk", NOT_YET)),),
)
render_html(hero_html(left, right, pills_html=pill("DEV", "grey") + pill("IBKR not connected", "grey")))

page = st.radio("Section", ["Development progress", "Trading"], horizontal=True, label_visibility="collapsed")

if page == "Trading":
    section("Trading", "Positions, candidates, decisions and fills appear here from S15, once the engine runs.")
    st.info("Nothing to show yet: Velocity has not traded, on paper or live.")
else:
    section("Waiting on you", "Questions Claude asked on the board that have no answer recorded yet.")
    if not p.waiting:
        st.success("Nothing is waiting on you.")
    for w in p.waiting:
        st.warning(f"**{w.id} · {w.title}** (asked {w.asked})\n\n{w.text}")

    section("Next gates", "The checkpoints the plan must pass, earliest first.")
    render_html(stat_chip_row(*[(DARK.amber, g["title"], f"due {g['due']}") for g in p.next_gates]))

    section("Sprints", "Package progress per sprint. Later sprints are split into packages when they come near.")
    for s in p.sprints:
        label = f"{s.id} · {s.name}" + ("  (current)" if s.current else "")
        share = s.done / s.total if s.total else (1.0 if s.status == "DONE" else 0.0)
        count = f"{s.done}/{s.total}" if s.total else "epic"
        render_html(f"<div>{html.escape(label)} {pill(s.status, PILL.get(s.status, 'grey'))} "
                    f"<small>{s.start} → {s.end} · {count}</small></div>" + bar(share, DARK.green))

    section("Notes from Claude", "The latest session notes, newest first.")
    for n in p.notes:
        st.markdown(f"- **{n.get('date', '')}**: {n.get('text', '')}")
