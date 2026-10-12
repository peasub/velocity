# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-12) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-12:** New: a one-minute project report on the Dream Team card and the dashboard (sprints done, packages done, each member's activity, what is blocked). The team now holds a short blocker meeting every day, and Atlas checks that the board shows the truth.
- **2026-10-12:** Your Mac's session and the cloud team share one usage budget, and heavy work here used it up twice today. From now on this Mac does only the IBKR, Drive and data jobs, and the cloud team builds the rest, so less work gets lost.
- **2026-10-12:** Your keys are working: 400 stocks that were delisted since 2019 are downloading to measure how much survivor-only data flatters results. The big stock list reached 5,068 names before the IB Gateway disconnected again; please log it in once more and it continues on its own.

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- S04-P06 · ADRs and authoritative AGENTS.md (asked 2026-10-12)
- S08-P08 · Broad research universe: every current US common stock, rules-based (asked 2026-10-12)

## Project manager's report

- **Done:** 4 of 21 sprints · 55 of 86 planned packages
- **Activity** (finished steps in team.log): Nova 17 · Atlas 13 · Sage 3 · Quinn 5 · Rowan 10 · Kai 29 · Vera 13 · Juno 17 · Piper 4 · Finch 0
- **Blocked (2):** S00-P01 (Sage (researcher) + Operator): Needs a Claude session opened on the iMac (read-only); it cannot be done from the laptop or the cloud; S00-P05 (Sage (researcher)): Laptop part done; the iMac part needs a Claude session opened on the iMac
- **Waiting on you (2):** S04-P06 (asked 2026-10-12), S08-P08 (asked 2026-10-12)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-10-12 · S00-P11: Blocker meeting: S00-P01/P05 need a Claude session on the iMac (operator, next step: open one); S08-P08 + S05-P08 wait on the local Gateway/download (Kai, local run resumes); Quinn's S08-P02..P06 wait on S08-P08; Kai holds 4 packages in REVIEW, so Juno clears reviews before new builds (WIP limit). |
| 📅 Atlas | Project manager | 2026-10-12 · S11: Split sprint S11 (Orchestrator) into 6 packages; the entry and exit rules wait for their study verdicts. |
| 🔎 Sage | Researcher | 2026-10-12 · S00-P10: Gave every member its skills and tools; vendored Anthropic's catalyst-calendar skill (Apache-2.0) and wrote the velocity-study skill. |
| 📊 Quinn | Quant | 2026-10-12 · S05-P08: Pre-registered the survivorship measure; 400 delisted stocks downloading from Tiingo (fixed seed sample). |
| 📐 Rowan | Architect | 2026-10-12 · S13-P01: ADR-017 (broker path, PROPOSED) and docs/runbooks/IBKR_WEEKLY_LOGIN.md; evidence labelled from research 10 (live IBKR pages blocked by the network policy); found the missing stop-amend operation in ADR-016 |
| 🔧 Kai | Senior developer | 2026-10-12 · S00-P11: Built the PM report (board card, dashboard, sprint dashboard) and the blocker-meeting agenda (`team_queue.py blockers`); applied Juno's fixes. |
| 🧪 Vera | Tester | 2026-10-12 · S11-P02: 9 ledger tests: torn last line, edited line, reused intent, approval leg, repeated exec, missing §46 fields, floats, naive times. |
| ✅ Juno | Reviewer | 2026-10-12 · S00-P11: Reviewed S00-P11: pass with fixes; recomputed every count independently; must-fix on the WIP limit closed. |
| 📋 Piper | Board keeper | 2026-10-12 · S05-P06: Recorded 9 comments (keys hidden), saved two API keys to the Keychain, and stopped key-like text from reaching the board report. |
| 📦 Finch | Code curator | no activity yet |

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · IN PROGRESS · 9/11 done

| Package | Status | Owner |
|---|---|---|
| S00-P01 Velocity host machine inventory (read-only) | BLOCKED | Sage (researcher) + Operator |
| S00-P02 V1 repository discovery | DONE | AI dev |
| S00-P03 Obsidian vault discovery | DONE | AI dev |
| S00-P04 SI2601 / Google Drive access discovery | DONE | AI dev |
| S00-P05 Runtime and service discovery | BLOCKED | Sage (researcher) |
| S00-P06 Data, log and model artifact discovery | DONE | AI dev |
| S00-P07 Initialize the Velocity repo | DONE | AI dev |
| S00-P08 Initialize Scrum files and the Trello board | DONE | AI dev + Operator |
| S00-P09 Connect the IBKR account (read-only API) | DONE | Operator + AI dev |
| S00-P10 Dream Team skills and plugins, per member | DONE | Sage (researcher) |
| S00-P11 Project manager's report, sprint meetings and board checks | DONE | Atlas (project manager) |

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | IN PROGRESS | 9/11 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 4/5 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 6/6 done |
| S03 Requirements | 2026-11-02 → 2026-11-08 | 1 Foundation | DONE | 3/3 done |
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | IN PROGRESS | 8/11 done |
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | IN PROGRESS | 10/12 done |
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | IN PROGRESS | 2/7 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | DONE | 6/6 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 1/8 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | IN PROGRESS | 5/6 done |
| S10 Rule locking and model governance | 2027-01-25 → 2027-02-14 | 4 Orchestrator & risk | NOT STARTED | epic |
| S11 Orchestrator | 2027-02-08 → 2027-02-21 | 4 Orchestrator & risk | IN PROGRESS | 1/7 done |
| S12 Portfolio and independent risk | 2027-02-15 → 2027-02-28 | 4 Orchestrator & risk | IN PROGRESS | 0/7 done |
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
