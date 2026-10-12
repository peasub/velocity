# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-12) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-12:** You brought back paper trading on D4. Answers on the card: the paper account is free; switching to real later is a small settings change (same code, the Gateway logs in Live instead of Paper); paper proves the plumbing, not the profit. The plan now has a 4-week paper stage (S17, Gate I: 'running smoothly' spelled out) before the $300 test, which moves the real-money test from Mar 22 to Apr 19, 2027. Two questions for you on D4: a $300 paper balance, and whether to run a simple end-to-end version on paper much earlier.
- **2026-10-12:** Read your 6 comments. D17 is recorded as approved and moved to Done; finished cards now always move to Done in the same session. On D14 I proposed one score standard for Codex (SI2601 and SF2601 out of 10, S2601 and S2602 out of 100, scale always shown) and compared the two SF2601 formulas: keep the latest, add the older code's two hard caps. AGENTS.md was never moved; I left ARCHIVE_NOTE_2026-10-11.md in the Drive folder so Codex can find the moved files. CI2601/C2601 stays on the research side (deferred), as you said. The IB Gateway download steps are on your Inbox card. Still open: 4 old Drive items to drag into the archive folder.
- **2026-10-11:** S01-P05 done: I searched GitHub systematically (25 searches plus 24 known projects; 207 repositories logged and scored) and read the old bot's RAP research folder. Velocity will use a few proven free tools (exchange calendars, DuckDB as its research database, a purged cross-validation library), build its own overfitting checks, and try NautilusTrader for 2-3 days before the backtest sprint. Your idea for Velocity's own research database and CI2601/C2601 is now in the plan as S06-P05 and S06-P06; you review the design before anything is built.

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- D14 · Answer the SI2601 scoring questions (asked 2026-10-12)
- D4 · IBKR paper account with API access and a second username for Velocity (asked 2026-10-12)

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · IN PROGRESS · 3/9 done

| Package | Status | Owner |
|---|---|---|
| S00-P01 Velocity host machine inventory (read-only) | NOT STARTED | AI dev |
| S00-P02 V1 repository discovery | IN PROGRESS | AI dev |
| S00-P03 Obsidian vault discovery | IN PROGRESS | AI dev |
| S00-P04 SI2601 / Google Drive access discovery | DONE | AI dev |
| S00-P05 Runtime and service discovery | NOT STARTED | AI dev |
| S00-P06 Data, log and model artifact discovery | IN PROGRESS | AI dev |
| S00-P07 Initialize the Velocity repo | DONE | AI dev |
| S00-P08 Initialize Scrum files and the Trello board | DONE | AI dev + Operator |
| S00-P09 Connect the IBKR account (read-only API) | IN PROGRESS | Operator + AI dev |

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | IN PROGRESS | 3/9 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | IN PROGRESS | 1/5 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | IN PROGRESS | 0/6 done |
| S03 Requirements | 2026-11-02 → 2026-11-08 | 1 Foundation | NOT STARTED | 0/3 done |
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | NOT STARTED | 0/7 done |
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | NOT STARTED | 0/5 done |
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | NOT STARTED | 0/6 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | NOT STARTED | 0/5 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | NOT STARTED | 0/7 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | NOT STARTED | epic |
| S10 Rule locking and model governance | 2027-01-25 → 2027-02-14 | 4 Orchestrator & risk | NOT STARTED | epic |
| S11 Orchestrator | 2027-02-08 → 2027-02-21 | 4 Orchestrator & risk | NOT STARTED | epic |
| S12 Portfolio and independent risk | 2027-02-15 → 2027-02-28 | 4 Orchestrator & risk | NOT STARTED | epic |
| S13 IBKR adapter (live account, read-only first) | 2027-02-22 → 2027-03-14 | 5 Prove it runs safely | NOT STARTED | epic |
| S14 Reconciliation and recovery | 2027-03-08 → 2027-03-21 | 5 Prove it runs safely | NOT STARTED | epic |
| S15 Operator dashboard | 2027-03-15 → 2027-03-28 | 5 Prove it runs safely | NOT STARTED | epic |
| S17 Paper trading on IBKR's paper account | 2027-03-22 → 2027-04-18 | 5 Prove it runs safely | NOT STARTED | epic |
| S16 Small-dollar live test (replaces shadow) | 2027-04-19 → 2027-06-27 | 5 Prove it runs safely | NOT STARTED | epic |
| S18 Hardening and operations | 2027-03-29 → 2027-05-09 | 5 Prove it runs safely | NOT STARTED | epic |
| S19 Live-readiness review | 2027-06-28 → 2027-07-04 | 6 Readiness & pilot | NOT STARTED | epic |
| S20 Scale up beyond test dollars | 2027-07-05 → 2027-07-28 | 6 Readiness & pilot | NOT STARTED | epic |

## Gates

| Gate | Due | Status |
|---|---|---|
| Gate A: discovery complete | 2026-11-01 | NOT STARTED |
| Gate B: architecture coherent | 2026-11-15 | NOT STARTED |
| Gate C: backtest trustworthy | 2027-01-03 | NOT STARTED |
| Gate D: GO / NO-GO, does the logic beat simple controls? | 2027-01-24 | NOT STARTED |
| Gate E: research contract validated | 2027-01-24 | NOT STARTED |
| Gate F: risk tests pass | 2027-02-28 | NOT STARTED |
| Gate G: reconciliation tests pass | 2027-03-21 | NOT STARTED |
| Gate H: small-dollar test complete | 2027-06-27 | NOT STARTED |
| Gate I: paper trading runs smoothly | 2027-04-18 | NOT STARTED |
| Gate J: operator approves scaling beyond test dollars | 2027-07-11 | NOT STARTED |
