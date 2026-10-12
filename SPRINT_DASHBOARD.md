# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-12) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-12:** Paper is connected and checked: port 4002, USD 300,000 and CAD 572,236 in the paper account, no positions. S00-P09 is done (the live check moves to S13). Your yes to a simple version is now sprint S21. Its one-page design is on card S21-P01 for your OK: SI2601's 2 top US picks each week, bought at the open with a stop resting at IBKR, sold after 10 trading days, small risk limits, and a daily report. One finding: the real $300 test cannot buy most SI2601 picks with $150 positions, so that needs a decision before the real test.
- **2026-10-12:** Connected to IBKR. With your iMac's address, the read-only check passed on the paper account: 1 paper account, 1,000,000 CAD, no positions, and a delayed SPY price; no orders were possible. Two small fixes for you on card S00-P09: move the paper Gateway to port 4002 (keep 4001 for live), and convert some paper CAD to USD for US stocks. Next for IBKR: the live read-only check, run on the iMac.
- **2026-10-12:** Your paper Gateway runs on the iMac, which only lets programs on the iMac connect, so this laptop session could not reach it. Fastest fix for paper: let the Gateway trust this laptop (10.0.0.147) and tell me the iMac's IP; steps are on S00-P09 and your Inbox card. Recorded: every score is now out of 10 (D14), and $300,000 of paper money (D4); Velocity's own limits still set trade sizes.

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- D14 · Answer the SI2601 scoring questions (asked 2026-10-12)
- S21-P01 · Plain-English design of the simple paper version (for your OK) (asked 2026-10-12)

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · IN PROGRESS · 4/9 done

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
| S00-P09 Connect the IBKR account (read-only API) | DONE | Operator + AI dev |

## Current sprint: S21 Simple end-to-end version on paper
2026-10-12 → 2026-11-08 · IN PROGRESS · 0/5 done

| Package | Status | Owner |
|---|---|---|
| S21-P01 Plain-English design of the simple paper version (for your OK) | REVIEW | AI dev + operator review |
| S21-P02 Paper order path with safety checks | NOT STARTED | AI dev |
| S21-P03 Daily prices and the simple rule | NOT STARTED | AI dev |
| S21-P04 Limits, halts, records and the daily match with IBKR | NOT STARTED | AI dev |
| S21-P05 Daily run on the iMac and the 'Paper run' card | NOT STARTED | AI dev |

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | IN PROGRESS | 4/9 done |
| S21 Simple end-to-end version on paper | 2026-10-12 → 2026-11-08 | 1 Foundation | IN PROGRESS | 0/5 done |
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
