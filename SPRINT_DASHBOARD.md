# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-12) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-12:** Juno checked Kai's data fixes: all good, a few smaller gaps go to a new package (S05-P10). The dashboard got safer (no usage data sent, only opens on your Mac, never guesses the trading mode). Please open it once and tell us if it is a good start.
- **2026-10-12:** The team now has its skills (each member's list is on the Dream Team card's doc), and Kai fixed the data issues Juno found (no double split adjustment, safer saving, company-based report matching). The stock download still waits for the IB Gateway login.
- **2026-10-12:** The automatic tests on GitHub had been failing since this morning because of a setup mistake. Fixed now. Juno sent the decisions file back for more work (S04-P06), and asks you one question there.

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- D18 · Test-dollar cap: how much money, per trade and in total? (asked 2026-10-12)
- S04-P06 · ADRs and authoritative AGENTS.md (asked 2026-10-12)
- S04-P07 · Dashboard shell, started early (your Inbox idea) (asked 2026-10-12)
- S04-P09 · Order-safety fixes from Juno's S04-P04 review (asked 2026-10-12)
- S05-P06 · More free data sources, plugins and skills (asked 2026-10-12)
- S08-P08 · Broad research universe: every current US common stock, rules-based (asked 2026-10-12)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-10-12 · Cloud cycle: S05-P09 closed after Juno's review; S04-P07 fixed and waits on the operator's look; S05-P10 planned. |
| 📅 Atlas | Project manager | 2026-10-12 · S05-P10: Planned S05-P10 from Juno's N1-N8, owner Kai. |
| 🔎 Sage | Researcher | 2026-10-12 · S00-P10: Gave every member its skills and tools; vendored Anthropic's catalyst-calendar skill (Apache-2.0) and wrote the velocity-study skill. |
| 📊 Quinn | Quant | 2026-10-12 · S08-P02: Pre-registered VH-01 to VH-04 (trend, exits, entry level, market filter) with pass and kill bars, before any data. |
| 📐 Rowan | Architect | 2026-10-12 · S05-P09: Made ADR-001 say only what exists, added conId to ADR-009, and the §46 decision fields and fsync-before-send rule to the data contract. |
| 🔧 Kai | Senior developer | 2026-10-12 · S04-P07: Fixed Juno's dashboard findings: local-only Streamlit config, shared sprint-status rules with the board, UNKNOWN mode, real no-write tests. |
| 🧪 Vera | Tester | 2026-10-12 · S05-P07: 3 SEC tests on recorded responses: contact header, back-off, acceptance-time known_at, restatements invisible before filing. |
| ✅ Juno | Reviewer | 2026-10-12 · S04-P07: Reviewed the dashboard shell: pass with fixes (usage stats off and localhost only, sprint counts match the board, no fixed-text mode). |
| 📋 Piper | Board keeper | 2026-10-12 · S05-P06: Recorded your three answers (names on comments, SEC permission, Drive installed) and the new team asks; posted the key links. |
| 📦 Finch | Code curator | no activity yet |

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · IN PROGRESS · 8/10 done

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

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | IN PROGRESS | 8/10 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | IN PROGRESS | 4/5 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 6/6 done |
| S03 Requirements | 2026-11-02 → 2026-11-08 | 1 Foundation | DONE | 3/3 done |
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | IN PROGRESS | 5/11 done |
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | IN PROGRESS | 8/10 done |
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | IN PROGRESS | 1/6 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | DONE | 6/6 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 1/8 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | IN PROGRESS | 5/6 done |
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
