# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-11) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-11:** Checked your BOT DATA folder in Drive. It holds 16 JSON reports for 11 stocks since Sep 26, plus a locked contract, schema and template. Velocity will use your contract as its research input, and SI2601's track record counts from Sep 26. I asked three small questions on card D13. My replies now also appear as comments on the cards (marked 🤖 Claude).
- **2026-10-11:** Read your 4 comments. Recorded D11 (Drive authorized), D12 (no shadow: test with a few dollars first), D13 (Stock Bro JSON, to be checked in Drive), and answered D16 (yes, I can still access a private board). New decision D18: the test-dollar cap. The plan changed: the shadow stage is gone; a 2-week paper check (proposed) then a small-dollar live test from about April 5, 2027. Every session now posts its notes here and on the dashboard.

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · IN PROGRESS · 2/8 done

| Package | Status | Owner |
|---|---|---|
| S00-P01 iMac environment inventory (read-only) | NOT STARTED | AI dev |
| S00-P02 V1 repository discovery | IN PROGRESS | AI dev |
| S00-P03 Obsidian vault discovery | IN PROGRESS | AI dev |
| S00-P04 SI2601 / Google Drive access discovery | IN PROGRESS | AI dev |
| S00-P05 Runtime and service discovery | NOT STARTED | AI dev |
| S00-P06 Data, log and model artifact discovery | IN PROGRESS | AI dev |
| S00-P07 Initialize the Velocity repo | DONE | AI dev |
| S00-P08 Initialize Scrum files and the Trello board | DONE | AI dev + Operator |

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|
| D16 | Make this Trello board private | 2026-10-11 | - |
| D15 | Does the old bot keep running on the iMac during the build? | 2026-10-18 | S00-P01, S18 |
| D1 | Canadian-only SI2601 stocks: skip them or manual order tickets? | 2026-11-08 | S05-P02, S06 |
| D2 | Account set-up: cash or margin, base currency, taxable or registered | 2026-11-08 | S03-P03 |
| D14 | Answer the SI2601 scoring questions | 2026-11-08 | S02-P03, S06-P01 |
| D6 | Choose and buy the research data | 2026-11-16 | S05-P01, S08 |
| D3 | Commit to a weekly 2-minute Sunday login for IBKR | 2027-02-22 | S13, S17 |
| D4 | IBKR paper account with API access and a second username for Velocity | 2027-02-22 | S13 |
| D5 | Market-data subscription | 2027-02-22 | S13, S16 |
| D7 | FX policy | 2027-02-22 | S17 |
| D8 | Commission plan: Fixed or Tiered | 2027-02-22 | S17 |
| D10 | Paper account size equal to the planned live capital | 2027-02-22 | S17 |
| D18 | Test-dollar cap: how much money, per trade and in total? | 2027-03-01 | S16 |
| D9 | iMac policy: never sleep, restart after power loss, OS-update window, optional UPS | 2027-03-29 | S18 |
| D17 | Approve (or not) scaling beyond the test dollars, with written risk limits | 2027-06-13 | S20 |

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | IN PROGRESS | 2/8 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | NOT STARTED | 0/4 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | NOT STARTED | 0/5 done |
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
| S13 IBKR adapter (paper) | 2027-02-22 → 2027-03-14 | 5 Prove it runs safely | NOT STARTED | epic |
| S14 Reconciliation and recovery | 2027-03-08 → 2027-03-21 | 5 Prove it runs safely | NOT STARTED | epic |
| S15 Operator dashboard | 2027-03-15 → 2027-03-28 | 5 Prove it runs safely | NOT STARTED | epic |
| S16 Small-dollar live test (replaces shadow) | 2027-04-05 → 2027-05-30 | 5 Prove it runs safely | NOT STARTED | epic |
| S17 IBKR paper check (2 weeks, before real money) | 2027-03-22 → 2027-04-04 | 5 Prove it runs safely | NOT STARTED | epic |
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
| Gate I: paper check passed (before real money) | 2027-04-04 | NOT STARTED |
| Gate J: operator approves scaling beyond test dollars | 2027-06-13 | NOT STARTED |
