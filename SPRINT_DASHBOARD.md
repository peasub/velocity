# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-11) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-11:** You said go on D14, so the old framework files are archived. In Drive, 6 of 10 items moved into 'ARCHIVE - old framework versions'; Claude Code's permission check blocked the other 4, so please drag them in (names on D14) or allow Drive moves. All 16 old laptop copies are in Desktop/Files/ARCHIVE_old_frameworks. I recorded your D13 answer (Velocity will read BOT DATA in any format) and your ok on D17. I also opened your SI2601 workbook and answered the D14 questions: SF2601 is out of 10, one-off reports don't feed the weekly list, and there is no Weekly Order tab, so nothing there records real trades. SI2601's own audit says its rankings are for research, not timing (top-3 hit 3 of 18 so far). Package S00-P04 is done.
- **2026-10-11:** The board did update earlier, but your framework list was on card D14, which sat in the Done list, so it was easy to miss. Fixed two ways. First, any card where I need your answer now moves to the top of Your decisions with the Needs you label until your answer is recorded. D14 (say go to move the old framework files) and D13 (three small BOT DATA questions from earlier today that you hadn't seen) are there now. Second, every session now checks the Trello connection at the start and, before it ends, checks that the board really shows the update.
- **2026-10-11:** IB Gateway wasn't confirmed as running, and this session ran on your laptop while the Gateway only accepts connections from the iMac itself, so I started the framework cleanup (S02-P06) instead. I listed every SI2601 framework file in Drive and on your laptop and posted the keep/archive list on card D14. Nothing has been moved: reply "go" on D14 or in chat. Current versions: S2601 v1.4.2 (with its v1.2 to v1.4.1 layers), S2602 v1.1, SI2601 v2.3.

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- D14 · Answer the SI2601 scoring questions (asked 2026-10-11)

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
| D17 | Approve (or not) scaling beyond the test dollars, with written risk limits | 2027-06-13 | S20 |

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | IN PROGRESS | 3/9 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | NOT STARTED | 0/4 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | IN PROGRESS | 0/6 done |
| S03 Requirements | 2026-11-02 → 2026-11-08 | 1 Foundation | NOT STARTED | 0/3 done |
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | NOT STARTED | 0/7 done |
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | NOT STARTED | 0/5 done |
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | NOT STARTED | 0/4 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | NOT STARTED | 0/5 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | NOT STARTED | 0/7 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | NOT STARTED | epic |
| S10 Rule locking and model governance | 2027-01-25 → 2027-02-14 | 4 Orchestrator & risk | NOT STARTED | epic |
| S11 Orchestrator | 2027-02-08 → 2027-02-21 | 4 Orchestrator & risk | NOT STARTED | epic |
| S12 Portfolio and independent risk | 2027-02-15 → 2027-02-28 | 4 Orchestrator & risk | NOT STARTED | epic |
| S13 IBKR adapter (live account, read-only first) | 2027-02-22 → 2027-03-14 | 5 Prove it runs safely | NOT STARTED | epic |
| S14 Reconciliation and recovery | 2027-03-08 → 2027-03-21 | 5 Prove it runs safely | NOT STARTED | epic |
| S15 Operator dashboard | 2027-03-15 → 2027-03-28 | 5 Prove it runs safely | NOT STARTED | epic |
| S16 Small-dollar live test (replaces shadow) | 2027-03-22 → 2027-05-30 | 5 Prove it runs safely | NOT STARTED | epic |
| S18 Hardening and operations | 2027-03-29 → 2027-05-09 | 5 Prove it runs safely | NOT STARTED | epic |
| S19 Live-readiness review | 2027-05-31 → 2027-06-06 | 6 Readiness & pilot | NOT STARTED | epic |
| S20 Scale up beyond test dollars | 2027-06-07 → 2027-06-30 | 6 Readiness & pilot | NOT STARTED | epic |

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
| Gate H: small-dollar test complete | 2027-05-30 | NOT STARTED |
| Gate J: operator approves scaling beyond test dollars | 2027-06-13 | NOT STARTED |
