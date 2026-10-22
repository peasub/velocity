"""Velocity operator dashboard, first shell (S04-P07; the full build is S15).

Run from the repo root, so that .streamlit/config.toml applies (no usage telemetry,
served on 127.0.0.1 only):  cd ~/Documents/velocity && .venv/bin/streamlit run dashboard/app.py
Read-only: it reads planning/backlog.json and the packaged CSS, writes nothing and opens
no connections. Parts that are not built or not wired yet say so instead of showing zeros
(V1 lesson, research 12 §2.1); nothing claims a mode or a broker state it has not read.
"""
from __future__ import annotations

import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import streamlit as st  # noqa: E402

from build_picture import build_picture, picture_html  # noqa: E402
from build_progress import load_backlog, pm_report, summarize  # noqa: E402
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
pm = pm_report(backlog)


def md(text: object) -> str:
    """Backlog text for Streamlit markdown: '$' would otherwise start LaTeX math."""
    return str(text).replace("$", "\\$")


# Hero bar (S15 item 1). There is no mode or broker state source yet (S04-P08, S04-P10 define the
# mode file), so the mode fails closed to UNKNOWN and nothing here claims a state it has not read.
NOT_YET = "not built yet"
PILL = {"DONE": "green", "IN PROGRESS": "amber", "REVIEW": "amber", "BLOCKED": "red"}
left = HeroPanel(
    label="Mode", value="UNKNOWN", value_cls="flat",
    sub="No mode source exists yet, so this page cannot tell. LIVE is never the default.",
    rows=((("Broker", "not checked by this page"), ("Account", NOT_YET), ("Market", "not wired here")),),
)
right = HeroPanel(
    label="Build progress", value=p.headline,
    sub=f"Waiting on you: {len(p.waiting)} · Built: data layer, SI2601 archive reader, backtest engine. "
        "No broker order code exists.",
    rows=((("Data", "layer built, not wired here"), ("SI2601", "archive reader built, not wired here"),
           ("Risk", "test-dollar ceiling in code; risk engine not built yet")),),
)
render_html(hero_html(left, right, pills_html=pill("Mode UNKNOWN", "amber") + pill("Broker not checked", "grey")))

page = st.radio("Section", ["Development progress", "Trading"], horizontal=True, label_visibility="collapsed")

if page == "Trading":
    section("Trading", "Positions, candidates, decisions and fills appear here from S15, once the engine runs.")
    st.info("Nothing to show yet: Velocity has not traded, on paper or live.")
else:
    section("Project manager's report", "Atlas's one-minute summary, from the plan (S00-P11).")
    render_html(stat_chip_row(
        (DARK.green, "Sprints done", f"{pm.sprints_done} of {pm.sprints_total}"),
        (DARK.green, "Planned packages done", f"{pm.packages_done} of {pm.packages_total}"),
        (DARK.red if pm.blocked else DARK.green, "Blocked", str(len(pm.blocked))),
        (DARK.amber if pm.waiting else DARK.green, "Waiting on you", str(len(pm.waiting)))))
    st.markdown("**Finished steps per member** (team.log): "
                + md(" · ".join(f"{name} {n}" for name, n in pm.activity) or "no team yet"))
    for b in pm.blocked:
        st.error(f"**Blocked: {md(b.id)} · {md(b.title)}** (owner: {md(b.owner)})\n\n{md(b.why)}")

    # S04-P11, the operator's Inbox idea of 2026-10-14: the whole build as one picture of pieces filling in. Each stage
    # also says whether its gates are passed (Juno's review, S1).
    section("Build picture", "Velocity as one system: one piece per sprint, stages in build order. A piece fills in "
                             "as its planned packages finish; the Sprints list below has the same numbers. A filled "
                             "piece means its packages are finished, not that its results are good or its gate is "
                             "passed.")
    render_html(picture_html(build_picture(p.sprints, backlog.get("stages", {}), backlog.get("gates", []))))

    section("Waiting on you", "Questions Claude asked on the board that have no answer recorded yet.")
    if not p.waiting:
        st.success("Nothing is waiting on you.")
    for w in p.waiting:
        st.warning(f"**{md(w.id)} · {md(w.title)}** (asked {md(w.asked)})\n\n{md(w.text)}")

    section("Next gates", "The checkpoints the plan must pass, earliest first.")
    render_html(stat_chip_row(*[(DARK.amber, g["title"], f"due {g['due']}") for g in p.next_gates]))

    section("Sprints", "Package progress per sprint. Later sprints are split into packages when they come near.")
    for s in p.sprints:
        label = f"{s.id} · {s.name}" + ("  (current)" if s.current else "")
        colour = PILL.get(s.status, "red" if "blocked" in s.status else "grey")
        render_html(f"<div>{html.escape(label)} {pill(s.status, colour)} "
                    f"<small>{html.escape(f'{s.start} → {s.end} · {s.counts}')}</small></div>"
                    + bar(s.percent / 100, DARK.green))  # the build picture's number, so both agree (S04-P11)

    section("Notes from Claude", "The latest session notes, newest first.")
    for n in p.notes:
        st.markdown(f"- **{md(n.get('date', ''))}**: {md(n.get('text', ''))}")

    if p.breakthroughs:  # Juno's S00-P14 review, nit 8: the list was on the board and SPRINT_DASHBOARD.md only
        section("Breakthroughs", "Special findings, newest first, each with its evidence label and the repo file "
                                 "that holds the evidence (planning/backlog.json).")
        for b in p.breakthroughs:
            st.markdown(f"- **{md(b['date'])}** · {md(b['name'])} · {md(b['text'])}")
