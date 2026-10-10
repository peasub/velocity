"""[DAILY AUDIT FIX] Read-only development atlas; RNA is the status authority.

This page deliberately has no runtime, exchange, or sidecar dependencies.
"""
from __future__ import annotations

from collections import Counter
from html import escape
from hashlib import sha256
from pathlib import Path
import re
from urllib.parse import urlencode


STAGES = (
    ("Observe", "Read the market", "Prices, order flow and market regime describe the conditions.", (), "snapshot.py · regime.py"),
    ("Discover", "Find a candidate", "Workers propose a direction and a reason to trade. No candidate means wait.", ("M11", "M12", "M14"), "strategy.py · workers"),
    ("Decide", "Choose one plan", "ORCH ranks candidates and binds the chosen entry mode to this decision.", ("M09", "M10", "M15"), "ORCH · Intent"),
    ("Protect", "Pass the safety gates", "Risk, durable state, funds and account checks must allow entry.", ("M01", "M02", "M03"), "risk_engine.py · state.py"),
    ("Execute", "Enter, ride and exit", "Maker-first entry, dynamic targets and protection manage the position.", ("M06", "M10"), "execution.py · tp.py"),
    ("Learn", "Reconcile and learn", "Exact fills and sealed evidence support audits, research and qualified models.", ("M04", "M05", "M06", "M07", "M08", "M13"), "ledger · Audit+ · Brain Review"),
)
RESEARCH = (
    ("RNA overhaul", "Research/s156-rna-overhaul", "Dependencies, finish tests and rollback plans."),
    ("Audit+ scope and OX09 rethink", "Research/s169-audit-scope-ox09-rethink", "Scoped Audit+ quarantine and the pre-registered OX09 refusal grade."),
    ("Wiring, neural inputs and the ride challenger", "Research/s170-wiring-neural-challenger", "Brain authority pairing, decision-time neural freshness, and the drift-controlled ride-past-TP2 challenger."),
    ("What the worker layer refuses, and signal vs noise", "Research/s171-noise-study", "Worker-rule refusals graded against mirror and baseline, and which brain inputs predict the move."),
    ("ORCH wiring", "Research/s164-orch-wiring-trade-plan", "What reaches the decision engine and what remains report-only."),
    ("Agent usefulness", "Research/s163-v918-audit-agent-usefulness", "Process health, evidence validity and useful decisions."),
    ("Mathematics study", "Research/s155-debt-cleanup-signal-combination", "Offline formula work and its remaining validation gates."),
)


def parse_board(text: str) -> list[dict[str, str]]:
    """Read only mini-sprint table rows; unknown status never becomes completed."""
    rows = []
    seen = set()
    for line in text.splitlines():
        cells = [c.strip().replace("**", "") for c in line.strip().strip("|").split("|")]
        if len(cells) != 4:
            continue
        match = re.fullmatch(r"(M\d{2})\s*·\s*(P\d)\s*—\s*(.+)", cells[0])
        if not match:
            continue
        code, priority, title = match.groups()
        if code in seen:
            raise ValueError(f"Duplicate sprint: {code}")
        seen.add(code)
        status = re.match(r"^(COMPLETED|PARTIAL|OPEN)\b", cells[3])
        rows.append(dict(code=code, priority=priority, title=title, causes=cells[1],
                         goal=cells[2], evidence=cells[3],
                         status=status.group(1) if status else "UNKNOWN"))
    return rows


def stage_status(codes: tuple[str, ...], by_code: dict) -> str:
    if not codes:
        return "ARCHITECTURE"
    statuses = {by_code.get(code, {}).get("status", "UNKNOWN") for code in codes}
    if "UNKNOWN" in statuses:
        return "UNKNOWN"
    if statuses == {"COMPLETED"}:
        return "COMPLETED"
    return "OPEN" if statuses == {"OPEN"} else "PARTIAL"


CSS = """<style>
[data-testid="stCaptionContainer"],[data-testid="stCaptionContainer"] p{color:#adbdcc!important}
.dev-hero{background:radial-gradient(ellipse at 90% 10%,#184747 0,transparent 52%),#101b26;border:1px solid #355568;border-radius:22px;padding:30px;margin:12px 0 24px;color:#eff6fc}
.dev-eyebrow{font:600 12px monospace;letter-spacing:2px;color:#9bdddb;text-transform:uppercase}
.dev-hero h1{font-size:clamp(28px,4vw,48px);letter-spacing:-1.4px;margin:10px 0!important;color:#eff6fc}
.dev-hero p{color:#c1d2df;max-width:760px;font-size:16px}
.dev-map{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px;margin:18px 0}
.dev-node{position:relative;border:1px solid #3a4c5f;border-top:3px solid #77b7e8;background:#111e2a;border-radius:14px;padding:20px;color:#edf4fa;min-height:220px}
.dev-node h3{font-size:21px;margin:12px 0 7px!important;color:#edf4fa}.dev-node p{color:#bed0de;font-size:14px;line-height:1.65}
.dev-node small{color:#adbdcc}.dev-step{font:600 12px monospace;color:#9fc5e2;text-transform:uppercase;letter-spacing:1px}
.dev-badge{display:inline-block;border:1px solid currentColor;border-radius:20px;padding:3px 9px;font:600 11px monospace;letter-spacing:.5px;color:#b6c8d9}
.dev-COMPLETED{color:#8aebbd}.dev-PARTIAL{color:#ffd38b}.dev-OPEN{color:#b6c6ff}.dev-UNKNOWN{color:#ffadaf}
.dev-link{color:#abe5fa!important;text-decoration:underline!important;text-underline-offset:3px}
.dev-branch{padding:16px 20px;border:1px dashed #58728a;border-radius:12px;color:#c7daeb;background:#101a25;margin:12px 0}
.dev-cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}
.dev-card{background:#111e2a;border:1px solid #3a4c5f;border-radius:14px;padding:19px;color:#edf4fa}.dev-card h4{color:#edf4fa;margin:12px 0!important}.dev-card p{font-size:14px;color:#bed0de;line-height:1.6}.dev-card summary{cursor:pointer;color:#aee2ff;margin-top:15px}.dev-card details p{border-top:1px solid #3a4c5f;padding-top:10px}
@media(max-width:900px){.dev-map,.dev-cards{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:600px){.dev-map,.dev-cards{grid-template-columns:1fr}.dev-hero{padding:22px}}
</style>"""


def flow_html(rows: list[dict[str, str]]) -> str:
    by_code = {row["code"]: row for row in rows}
    nodes = []
    for number, (name, title, description, codes, owner) in enumerate(STAGES, 1):
        status = stage_status(codes, by_code)
        label = "BOUNDED WORK COMPLETE" if status == "COMPLETED" else status
        nodes.append(
            f'<article class="dev-node"><div class="dev-step">{number:02d} / {name} →</div>'
            f'<h3>{title}</h3><span class="dev-badge dev-{status}">{label}</span>'
            f'<p>{description}</p><small>{owner}</small><p>{" · ".join(codes) or "No RNA sprint mapped"}</p></article>'
        )
    return '<div class="dev-map" aria-label="Bot flow, read in numbered order">' + "".join(nodes) + '</div>'


def diagram_html() -> str:
    """Local SVG: no remote diagram renderer, JavaScript or network request."""
    nodes = []
    for index, (name, *_rest) in enumerate(STAGES):
        x = 15 + index * 164
        nodes.append(f'<rect x="{x}" y="55" width="145" height="62" rx="12" fill="#162c3c" stroke="#79b8d9"/>'
                     f'<text x="{x + 72}" y="81" text-anchor="middle" fill="#a9cde2" font-size="12">0{index + 1}</text>'
                     f'<text x="{x + 72}" y="102" text-anchor="middle" fill="#eef8ff" font-size="17">{name}</text>')
        if index < 5:
            nodes.append(f'<path d="M{x + 145} 86h17" stroke="#9bccdf" marker-end="url(#dev-arrow)"/>')
    return ('<div style="overflow-x:auto;margin-top:18px"><svg viewBox="0 0 1000 205" '
            'style="width:100%;min-width:780px" role="img" aria-label="Observe to discover to decide to protect to execute to learn; failed gates return to observe; learning informs reviewed research." '
            'xmlns="http://www.w3.org/2000/svg"><defs><marker id="dev-arrow" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">'
            '<path d="M0 0L6 3L0 6" fill="#9bccdf"/></marker></defs>'
            '<text x="15" y="25" fill="#a9cde2" font-family="sans-serif" font-size="12">SIMPLIFIED BOT FLOW · NOT LIVE TELEMETRY</text>'
            '<g font-family="sans-serif">' + ''.join(nodes) +
            '<path d="M580 117v28H88v-27" fill="none" stroke="#f5cd8a" stroke-dasharray="5 4" marker-end="url(#dev-arrow)"/>'
            '<text x="240" y="138" fill="#f5cd8a" font-size="12">No candidate / gate refuses → wait</text>'
            '<path d="M907 117v65H250v-26" fill="none" stroke="#9bccdf" stroke-dasharray="5 4" marker-end="url(#dev-arrow)"/>'
            '<text x="420" y="175" fill="#b9dae9" font-size="12">Evidence → research → tested, reviewed improvements</text>'
            '</g></svg></div>')


def render(root: Path) -> None:
    import streamlit as st

    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown('<div class="dev-hero"><div class="dev-eyebrow">Velocity / Development atlas</div>'
                '<h1>One bot. A clearer path forward.</h1>'
                '<p>Follow how the bot thinks, see what has been built, and explore what still needs proof. '
                'The mission: choose the right side, then ride the move.</p></div>', unsafe_allow_html=True)
    try:
        source = (root / "RNA.md").read_text(encoding="utf-8")
        rows = parse_board(source)
    except (OSError, UnicodeError, ValueError) as exc:
        st.error(f"Development board unavailable ({type(exc).__name__}). No progress is inferred.")
        return
    if not rows:
        st.warning("No recognized mini-sprints in RNA.md. Progress is unknown.")
        return
    updated = next((line for line in source.splitlines() if line.startswith("Updated:")), "Updated date unavailable")
    date = updated.split("·")[0].strip()
    st.caption(f"Planning snapshot · {date} · source: RNA.md in this dashboard checkout · SHA256 {sha256(source.encode()).hexdigest()[:12]}")
    if st.button("Refresh development board"):
        st.rerun()
    st.info("Development status is not live bot health. Completed means the bounded implementation is finished; "
            "natural behavior, full lifecycle coverage and profitability may still be unverified.")
    counts = Counter(row["status"] for row in rows)
    metrics = [("Mini-sprints", len(rows)), ("Bounded work complete", counts["COMPLETED"]),
               ("Partially finished", counts["PARTIAL"]), ("Open / unknown", counts["OPEN"] + counts["UNKNOWN"])]
    for col, (label, value) in zip(st.columns(4), metrics):
        col.metric(label, value)
    st.progress(counts["COMPLETED"] / len(rows), text=f'{counts["COMPLETED"]} of {len(rows)} mini-sprints completed within their stated scope')
    st.caption("Sprint counts are unweighted; this is not a percentage of engineering effort or trading readiness.")
    st.subheader("The bot, in six steps")
    st.caption("Read left to right in numbered order. Status summarizes the linked RNA work, not the operational health of a component.")
    st.markdown(diagram_html(), unsafe_allow_html=True)
    st.markdown(flow_html(rows), unsafe_allow_html=True)
    st.markdown('<div class="dev-branch">↳ <b>Wait branch · steps 02–04:</b> no valid candidate or a failed safety gate → stand down → observe again.</div>'
                '<div class="dev-branch">↻ <b>Learning loop · step 06 → research → reviewed change:</b> reports inform development; '
                'qualified, typed inputs may advise ORCH. Secretary prose does not directly control a trade.</div>', unsafe_allow_html=True)
    st.subheader("What needs to happen next")
    st.markdown("**Current research path:** earn a measured edge from live trades (**M11**: every trade and candidate now feeds the "
                "forward scoreboard and the brain's corpus) → clean, settled training examples (**M06**) → one entry/stop/exit plan (**M10**) "
                "→ the last Audit+ legs (**M13**) → learning while flat before any EV floor is tightened again (**M15**). "
                "M01–M05, M07–M09, M12 (negative result) and M14 are complete.")
    st.caption("PROPOSED dependency path · S175 verification pass, 27 September 2026. Sprint status below is read from RNA.md.")
    st.subheader("Explore the work")
    a, b, c = st.columns([1, 1, 2])
    stage = a.selectbox("Bot stage", ["All stages"] + [s[0] for s in STAGES])
    status = b.selectbox("Work status", ["All statuses", "COMPLETED", "PARTIAL", "OPEN", "UNKNOWN"])
    query = c.text_input("Find a sprint", placeholder="Try inventory, M10, risk or evidence")
    stage_codes = next((s[3] for s in STAGES if s[0] == stage), ())
    selected = [r for r in rows if (stage == "All stages" or r["code"] in stage_codes)
                and (status == "All statuses" or r["status"] == status)
                and query.casefold() in " ".join(r.values()).casefold()]
    st.caption(f"Showing {len(selected)} of {len(rows)} mini-sprints · expand a card for its recorded evidence and remaining work.")
    cards = []
    for row in selected:
        r = {key: escape(value) for key, value in row.items()}
        cards.append(f'<article class="dev-card"><div class="dev-step">{r["code"]} / {r["priority"]}</div>'
                     f'<h4>{r["title"]}</h4><span class="dev-badge dev-{r["status"]}">{r["status"]}</span>'
                     f'<p>{r["goal"]}</p><details><summary>Evidence &amp; remaining work</summary>'
                     f'<p>{r["evidence"]}</p><p>Root causes: {r["causes"]}<br>Source: RNA.md · {r["code"]}</p></details></article>')
    if cards:
        st.markdown('<div class="dev-cards">' + "".join(cards) + '</div>', unsafe_allow_html=True)
    else:
        st.info("No sprints match these filters. Try All stages or a broader search.")
    st.subheader("Research shelf")
    st.caption("Open these notes on a device with the VELOCITY BOT Obsidian vault. The RNA download works without Obsidian.")
    for title, path, description in RESEARCH:
        url = "obsidian://open?" + urlencode({"vault": "VELOCITY BOT", "file": path})
        st.markdown(f'<p><a class="dev-link" href="{escape(url, quote=True)}">{escape(title)} ↗</a> '
                    f'— {escape(description)}</p>', unsafe_allow_html=True)
    with st.expander("Read the source board and status definitions"):
        st.markdown("**PROVEN:** supported by the stated evidence. **INFERRED:** supported explanation. "
                    "**PROPOSED:** awaiting validation. **UNVERIFIED:** further evidence required. "
                    "These evidence labels are separate from COMPLETED / PARTIAL / OPEN work status.")
        st.code(source, language="markdown")
    st.download_button("Download RNA research board", source, "RNA.md", "text/markdown")
    st.caption("Design references: progressive disclosure (Nielsen Norman Group); status text alongside color (W3C WCAG 1.4.1).")
