"""Design tokens and the shared CSS of the V1 operator dashboard (dark theme).

STATUS: PROVEN in V1 -> PORTED+TESTED (UI; visual behaviour verified with Streamlit AppTest)

PROVENANCE
    V1 path:   dashboard/dashboard.py lines 43-736 (palette constants and the global <style>
               block), commit a454538f. The V1 dashboard ran as the operator's live desk for
               months; screenshots in docs/research/V1_RESEARCH_2026-10-04/dashboard/screenshots/.
    V1 tests:  none for the styling itself (V1's dashboard tests covered data loaders).

WHAT IT GIVES YOU
    * ``Palette`` - the V1 colour tokens (black / dark grey / dark green / red, plus a
      colour-vision-safe blue and an amber accent) as a frozen dataclass.
    * ``build_css(palette)`` - the V1 stylesheet: page background, metric tiles, hero card,
      pills, section headers, chart frames, context cards, tiles, feed cards, progress bars,
      tabs and segmented controls, responsive breakpoints at 1180 px and 760 px.

CHANGES MADE IN EXTRACTION
    * Tokens are a dataclass instead of module globals; the CSS is generated from them.
    * Removed CSS for V1-only panels (TQM hero, macro bias bar, Gate 3) - the generic
      classes (``.hero``, ``.pill``, ``.sec``, ``.ctx-card``, ``.feed-card``, ``.src-tile``,
      ``.reason-box``, ``.chart-title``) are kept.
    * Hard-coded hex values inside the V1 CSS (hover border, pill borders, soft backgrounds)
      now come from the palette.

KNOWN LIMITATIONS
    * Dark theme only (as in V1). The selectors target Streamlit's ``data-testid``
      attributes, which can change between Streamlit releases.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

__all__ = ["Palette", "DARK", "build_css"]


@dataclass(frozen=True)
class Palette:
    bg: str = "#08090b"           # page background
    panel: str = "#111316"        # cards, tiles
    panel2: str = "#16191d"
    line: str = "#1f2328"         # borders, grid lines
    line2: str = "#2a2f36"
    ink: str = "#ecedef"          # primary text
    ink2: str = "#a0a5ac"         # secondary text
    ink3: str = "#6b7078"         # muted text
    green: str = "#2f9f66"        # up / good / live
    green_soft: str = "#1a5b3c"
    green_bg: str = "#0d1f17"
    green_border: str = "#1e5a3e"
    red: str = "#d35050"          # down / bad / stale
    red_soft: str = "#7a2f2f"
    red_bg: str = "#1f0e0e"
    red_border: str = "#7a2b2b"
    neutral: str = "#8a8f96"      # neutral series
    blue: str = "#6ea8d8"         # third categorical hue, colour-vision safe against green/red
    amber: str = "#c9a227"        # building / warning accents

    def as_dict(self) -> dict:
        return asdict(self)


DARK = Palette()


def build_css(p: Palette = DARK) -> str:
    """Return the full ``<style>`` block (pass to ``st.markdown(..., unsafe_allow_html=True)``)."""
    return f"""
<style>
  :root {{
    --bg:{p.bg}; --panel:{p.panel}; --panel2:{p.panel2};
    --line:{p.line}; --line2:{p.line2};
    --ink:{p.ink}; --ink2:{p.ink2}; --ink3:{p.ink3};
    --green:{p.green}; --green-soft:{p.green_soft}; --green-bg:{p.green_bg}; --green-border:{p.green_border};
    --red:{p.red}; --red-soft:{p.red_soft}; --red-bg:{p.red_bg}; --red-border:{p.red_border};
    --neutral:{p.neutral}; --blue:{p.blue}; --amber:{p.amber};
    --shadow:0 18px 36px rgba(0,0,0,0.22);
    --shadow-soft:0 12px 28px rgba(0,0,0,0.18);
  }}
  html, body, .stApp,
  [data-testid="stAppViewContainer"], [data-testid="stHeader"], [data-testid="stToolbar"] {{
    background: var(--bg) !important; color: var(--ink);
  }}
  /* no loading overlay / rainbow bar flashing on every rerun */
  [data-testid="stStatusWidget"], [data-testid="stSpinner"],
  [data-testid="stDecoration"], [data-testid="stConnectionStatus"] {{ display: none !important; }}
  .stApp [data-testid="stAppViewBlockContainer"] > div {{ animation: none !important; }}
  [data-testid="stMetric"], .hero, [data-testid="stDataFrame"], .vega-embed, .stAltairChart, canvas {{
    transition: opacity 180ms ease-in;
  }}
  .block-container {{ max-width: 1460px; padding: 1.25rem 1.6rem 2.8rem; }}
  html, body, [class*="css"] {{
    font-feature-settings: "ss01","cv01","tnum"; letter-spacing: 0; line-height: 1.45; color: var(--ink);
  }}
  h1, h2, h3 {{ font-weight: 600; letter-spacing: 0; color: var(--ink); }}
  [data-testid="stSidebar"] {{
    background: linear-gradient(180deg, rgba(255,255,255,0.018) 0%, rgba(255,255,255,0.0) 28%), var(--panel);
    border-right: 1px solid var(--line);
  }}
  [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
  [data-testid="stSidebar"] label, [data-testid="stSidebar"] .stCaption {{ color: var(--ink2); }}
  .stButton > button, .stDownloadButton > button, button[kind="secondary"] {{
    background: linear-gradient(180deg, rgba(255,255,255,0.028) 0%, rgba(255,255,255,0.0) 100%), var(--panel);
    color: var(--ink); border: 1px solid var(--line2); border-radius: 8px; min-height: 40px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.05);
  }}
  .stButton > button:hover, .stDownloadButton > button:hover, button[kind="secondary"]:hover {{
    border-color: var(--green); color: var(--ink);
  }}
  div[data-baseweb="input"] > div, div[data-baseweb="base-input"] > div, div[data-baseweb="select"] > div {{
    background: var(--panel); border: 1px solid var(--line); border-radius: 8px;
  }}
  div[data-baseweb="tab-list"] {{
    gap: 10px; padding: 6px; margin: 0 0 20px;
    background: linear-gradient(180deg, rgba(255,255,255,0.022) 0%, rgba(255,255,255,0.0) 100%), var(--panel);
    border: 1px solid var(--line); border-radius: 8px; box-shadow: inset 0 1px 0 rgba(255,255,255,0.03);
  }}
  button[data-baseweb="tab"] {{
    border-radius: 6px; height: 40px; padding: 0 14px; border: 1px solid transparent;
    background: transparent; color: var(--ink2); font-weight: 600;
  }}
  button[data-baseweb="tab"]:hover {{ color: var(--ink); background: rgba(255,255,255,0.03); }}
  button[data-baseweb="tab"][aria-selected="true"] {{
    background: linear-gradient(180deg, rgba(255,255,255,0.03) 0%, rgba(255,255,255,0.0) 100%), var(--panel2);
    color: var(--ink); border-color: var(--line2); box-shadow: inset 0 1px 0 rgba(255,255,255,0.05);
  }}
  div[data-baseweb="tab-highlight"] {{ background: transparent !important; }}
  [data-testid="stSegmentedControl"] {{
    width: fit-content; background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 4px;
  }}
  [data-testid="stSegmentedControl"] button {{ border-radius: 6px; min-height: 34px; color: var(--ink2); font-weight: 600; border: 0; }}
  [data-testid="stSegmentedControl"] button[aria-pressed="true"] {{ background: var(--panel2); color: var(--ink); }}
  div[role="radiogroup"] {{ gap: 8px; }}
  div[role="radiogroup"] label {{ background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 7px 12px; }}

  /* metric tiles */
  [data-testid="stMetric"] {{
    background: linear-gradient(180deg, rgba(255,255,255,0.028) 0%, rgba(255,255,255,0.006) 18%, rgba(255,255,255,0.0) 55%), var(--panel);
    border: 1px solid var(--line); border-radius: 8px; padding: 14px 16px; min-height: 108px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  [data-testid="stMetricLabel"] {{ color: var(--ink3); font-size: 0.68rem; text-transform: uppercase; letter-spacing: 0; font-weight: 600; }}
  [data-testid="stMetricLabel"] svg {{ color: var(--ink3); opacity: 0.7; }}
  [data-testid="stMetricValue"] {{ font-size: 1.35rem; font-weight: 600; color: var(--ink); font-variant-numeric: tabular-nums; }}
  [data-testid="stMetricDelta"] {{ font-size: 0.78rem; }}

  /* hero card */
  .hero {{
    background: linear-gradient(180deg, rgba(255,255,255,0.034) 0%, rgba(255,255,255,0.012) 18%, rgba(255,255,255,0.0) 58%), var(--panel);
    border: 1px solid var(--line); border-radius: 8px; padding: 24px; margin-bottom: 20px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.04), var(--shadow);
  }}
  .hero-grid {{ display:grid; grid-template-columns: minmax(0, 1.18fr) minmax(0, 1fr); gap: 24px; align-items: stretch; }}
  .hero-left {{ border-right: 1px solid var(--line); padding-right: 24px; }}
  .hero-label {{ color: var(--ink3); font-size: 0.68rem; text-transform: uppercase; letter-spacing: 0; margin-bottom: 6px; font-weight: 600; }}
  .hero-value {{ font-size: 2.55rem; font-weight: 700; color: var(--ink); letter-spacing: 0; line-height: 1.02;
                 font-variant-numeric: tabular-nums; word-break: break-word; }}
  .hero-sub {{ color: var(--ink2); font-size: 0.92rem; margin-top: 10px; line-height: 1.5; font-variant-numeric: tabular-nums; }}
  .hero-head {{ display:flex; justify-content:space-between; align-items:flex-start; gap:14px; margin-bottom:6px; flex-wrap: wrap; }}
  .hero-head .hero-label {{ margin-bottom:0; }}
  .version-pill {{
    display:inline-flex; align-items:center; gap:8px; white-space:nowrap; padding:6px 10px;
    border:1px solid var(--line2); border-radius:999px;
    background: linear-gradient(180deg, rgba(255,255,255,0.026) 0%, rgba(255,255,255,0.0) 100%), var(--panel2);
    color:var(--ink); font-size:0.72rem; font-weight:600; letter-spacing:0; font-variant-numeric:tabular-nums;
  }}
  .version-pill::before {{ content:""; width:7px; height:7px; border-radius:50%; background:var(--green);
                           box-shadow:0 0 0 2px rgba(47,159,102,0.16); }}
  .version-pill span {{ color:var(--ink3); font-size:0.64rem; font-weight:600; text-transform:uppercase; letter-spacing:0; }}
  .hero-row {{ display:grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-top: 18px; }}
  .hero-row > div {{ min-width: 0; padding-top: 12px; border-top: 1px solid rgba(255,255,255,0.05); }}
  .mini-label {{ color: var(--ink3); font-size: 0.64rem; text-transform: uppercase; letter-spacing: 0; font-weight: 600; }}
  .mini-value {{ color: var(--ink); font-size: 1rem; font-weight: 600; font-variant-numeric: tabular-nums;
                 margin-top:4px; line-height: 1.3; word-break: break-word; }}

  /* pills */
  .pill {{
    display: inline-flex; align-items: center; gap: 6px; padding: 5px 12px; border-radius: 999px;
    font-size: 0.72rem; font-weight: 600; letter-spacing: 0;
    border: 1px solid var(--line2); background: var(--panel2); color: var(--ink2); margin: 0 6px 6px 0;
  }}
  .pill.green {{ border-color:{p.green_border}; color:var(--green); background:var(--green-bg); }}
  .pill.red   {{ border-color:{p.red_border}; color:var(--red); background:var(--red-bg); }}
  .pill.grey  {{ border-color:var(--line2); color:var(--ink2); background:var(--panel2); }}
  .pill.amber {{ border-color:var(--amber); color:var(--amber); background:var(--panel2); }}
  .pill.dot::before {{ content:""; width:6px; height:6px; border-radius:50%; background:currentColor; display:inline-block; }}

  /* section header with explainer */
  .sec {{
    color: var(--ink); font-size: 0.94rem; text-transform: none; letter-spacing: 0; margin: 30px 0 12px;
    font-weight:600; display:flex; align-items:baseline; gap:10px; padding-bottom:8px; border-bottom:1px solid var(--line);
  }}
  .sec-help {{ color: var(--ink3); font-size: 0.76rem; font-weight: 400; text-transform:none; letter-spacing: 0;
               font-style: normal; line-height: 1.4; }}
  .up   {{ color: var(--green) !important; }}
  .down {{ color: var(--red) !important; }}
  .flat {{ color: var(--ink2) !important; }}

  /* tables, captions, alerts */
  [data-testid="stDataFrame"] {{
    border-radius: 8px; overflow: hidden; border: 1px solid var(--line);
    background: linear-gradient(180deg, rgba(255,255,255,0.02) 0%, rgba(255,255,255,0.0) 100%), var(--panel);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  [data-testid="stCaptionContainer"] {{ color: var(--ink3); }}
  [data-testid="stAlert"] {{ border-radius: 8px; border: 1px solid var(--line); }}
  [data-testid="stProgress"] > div > div {{ background: var(--line) !important; }}
  [data-testid="stProgress"] > div > div > div {{ background: var(--green) !important; }}

  /* chart header */
  .chart-title {{
    display:flex; flex-direction:column; align-items:flex-start; gap:4px; color: var(--ink); font-size: 0.92rem;
    font-weight: 600; margin: 2px 0 8px; letter-spacing: 0; padding: 0 0 0 12px; border-left: 2px solid rgba(255,255,255,0.10);
  }}
  .chart-help {{ color: var(--ink3); font-size: 0.74rem; font-weight: 400; line-height: 1.45; }}

  /* context cards */
  .ctx-grid {{ display:grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin: 12px 0 8px; }}
  .ctx-card {{
    background: linear-gradient(180deg, rgba(255,255,255,0.028) 0%, rgba(255,255,255,0.007) 18%, rgba(255,255,255,0.0) 52%), var(--panel);
    border: 1px solid var(--line); border-radius: 8px; padding: 16px 16px 14px; min-height: 124px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  .ctx-card.green {{ box-shadow: inset 3px 0 0 var(--green), inset 0 1px 0 rgba(255,255,255,0.02); }}
  .ctx-card.red   {{ box-shadow: inset 3px 0 0 var(--red), inset 0 1px 0 rgba(255,255,255,0.02); }}
  .ctx-card.grey  {{ border-color:var(--line2); }}
  .ctx-label {{ color: var(--ink3); font-size: 0.68rem; text-transform: uppercase; letter-spacing: 0; font-weight:600; }}
  .ctx-value {{ margin-top:6px; font-size: 1.5rem; line-height:1.1; font-weight:700; letter-spacing:0;
                font-variant-numeric: tabular-nums; color:var(--ink); word-break: break-word; }}
  .ctx-sub {{ margin-top:10px; color:var(--ink2); font-size:0.8rem; line-height:1.45; }}
  .reason-box {{
    background: linear-gradient(180deg, rgba(255,255,255,0.024) 0%, rgba(255,255,255,0.0) 100%), var(--panel);
    border: 1px solid var(--line); border-radius: 8px; padding: 10px 14px; color: var(--ink2); font-size: 0.84rem;
    line-height: 1.5; box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  .reason-box div {{ padding: 8px 0; border-bottom:1px solid rgba(255,255,255,0.05); }}
  .reason-box div:last-child {{ border-bottom:0; }}

  /* status tiles and feed cards */
  .src-grid {{ display:grid; grid-template-columns: repeat(2, 1fr); gap:10px; }}
  .src-tile {{
    background: linear-gradient(180deg, rgba(255,255,255,0.024) 0%, rgba(255,255,255,0.0) 100%), rgba(255,255,255,0.015);
    border:1px solid rgba(255,255,255,0.05); border-radius:8px; padding:10px 12px;
    display:flex; justify-content:space-between; align-items:center; box-shadow: inset 0 1px 0 rgba(255,255,255,0.03);
  }}
  .src-tile.ok   {{ border-left:3px solid var(--green); }}
  .src-tile.warn {{ border-left:3px solid var(--neutral); }}
  .src-tile.err  {{ border-left:3px solid var(--red); }}
  .src-tile.none {{ border-left:3px solid var(--line2); }}
  .src-tile .nm  {{ color:var(--ink); font-weight:600; font-size:0.84rem; }}
  .src-tile .st  {{ color:var(--ink3); font-size:0.68rem; text-transform:uppercase; letter-spacing:0; margin-top:2px; }}
  .src-tile .age {{ color:var(--ink2); font-size:0.74rem; font-variant-numeric:tabular-nums; }}
  .feed-grid {{ display:grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin: 8px 0 6px; }}
  .feed-card {{
    background: linear-gradient(180deg, rgba(255,255,255,0.028) 0%, rgba(255,255,255,0.007) 18%, rgba(255,255,255,0.0) 54%), var(--panel);
    border: 1px solid var(--line); border-radius: 8px; padding: 14px 16px; min-height: 104px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  .feed-card .k {{ color: var(--ink3); font-size: 0.66rem; text-transform: uppercase; font-weight: 600; letter-spacing: 0; }}
  .feed-card .v {{ margin-top: 6px; color: var(--ink); font-size: 1.15rem; font-weight: 700; line-height: 1.15;
                   font-variant-numeric: tabular-nums; word-break: break-word; }}
  .feed-card .s {{ margin-top: 8px; color: var(--ink2); font-size: 0.78rem; line-height: 1.45; }}
  .vr-bar-track {{ background:var(--line); height:6px; border-radius:3px; overflow:hidden; margin-top:6px; }}
  .vr-bar-fill {{ height:100%; border-radius:3px; }}

  /* every Altair chart framed like the cards */
  div[data-testid="stVegaLiteChart"] {{
    background: linear-gradient(180deg, rgba(255,255,255,0.03) 0%, rgba(255,255,255,0.008) 18%, rgba(255,255,255,0.0) 58%), var(--panel);
    border: 1px solid var(--line); border-radius: 8px; margin-top: 4px; overflow: hidden; box-sizing: border-box;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.03), var(--shadow-soft);
  }}
  div[data-testid="stVegaLiteChart"] > div, div[data-testid="stVegaLiteChart"] .vega-embed,
  div[data-testid="stVegaLiteChart"] .vega-embed > div {{
    width: 100% !important; max-width: 100% !important; box-sizing: border-box; padding: 2px 4px 4px;
  }}
  div[data-testid="stVegaLiteChart"] canvas, div[data-testid="stVegaLiteChart"] svg {{ display: block; max-width: 100% !important; }}

  @media (max-width: 1180px) {{
    .hero-grid, .ctx-grid, .feed-grid, .src-grid {{ grid-template-columns: 1fr; }}
    .hero-left {{ border-right: 0; padding-right: 0; padding-bottom: 18px; border-bottom: 1px solid var(--line); }}
    .hero-row {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  }}
  @media (max-width: 760px) {{
    .block-container {{ padding: 1rem 0.9rem 2.3rem; }}
    .hero {{ padding: 18px; }}
    .hero-value {{ font-size: 2.05rem; }}
    .hero-row {{ grid-template-columns: 1fr; gap: 12px; }}
    .sec {{ flex-direction: column; align-items: flex-start; gap: 6px; }}
    button[data-baseweb="tab"] {{ flex: 1 1 0; }}
  }}
</style>
"""
