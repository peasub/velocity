# Development progress

Open **Development progress** in the top-level dashboard selector, or use
`http://localhost:8501/?page=development` on the dashboard host.

The page reads the local `RNA.md` mini-sprint table on each interaction. Use
**Refresh development board** after updating the file. It shows the documented
date and a content-hash prefix; a deployed dashboard reads the board shipped
with that release, not the MacBook's newest working copy.

The six-step flow is an explanatory architecture map, not live telemetry.
Sprint status is parsed from the beginning of each status cell, so a completed
slice inside a PARTIAL sprint cannot turn the whole sprint green. Missing or
unrecognized records are unknown. Counts are unweighted and do not express
effort, safety, strategy readiness or profitability.

Stage mappings, plain-English descriptions and the dated dependency path live
in `development_progress.py`; review them when responsibilities change.
Research links open the local VELOCITY BOT Obsidian vault. The source viewer and
RNA download remain usable without that app.

The development route stops before runtime loading and P5 refresh. No exchange
client, bot process, live audit writer or state modification is needed to view it.
Do not edit an active iMac release to install the page; adoption there follows
the existing managed release lifecycle.

Validation: `python3 tests/test_development_progress.py`; Streamlit AppTest
checks the actual dashboard route, filters and empty results without PRL.

Design research:
- https://www.nngroup.com/articles/progressive-disclosure/
- https://www.w3.org/WAI/WCAG22/Understanding/use-of-color
