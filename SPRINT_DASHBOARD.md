# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-12) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-12:** Juno found six gaps in the new settings loader (for example, the startup record could reveal your account number); Kai fixed all of them the same hour, with 134 tests. Juno checks the fixes next.
- **2026-10-12:** Rowan wrote down how Velocity talks to IBKR (ADR-017): US stocks only, every stop rests at IBKR, a weekly phone login. It waits for your approval on the S13-P01 card. Also fixed the setup guide: Fixed commissions and a $300,000 paper balance, as you decided.
- **2026-10-12:** Atlas planned the risk engine (S12, 7 packages) and Kai built its first part: settings that stop the bot on any mistake instead of loosening a limit, with your $300 test limits locked in code. Paper trading will also need the Telegram keys later (for halt alerts).

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- D18 · Test-dollar cap: how much money, per trade and in total? (asked 2026-10-12)
- S04-P06 · ADRs and authoritative AGENTS.md (asked 2026-10-12)
- S04-P07 · Dashboard shell, started early (your Inbox idea) (asked 2026-10-12)
- S04-P09 · Order-safety fixes from Juno's S04-P04 review (asked 2026-10-12)
- S13-P01 · IBKR connection decision (TWS API via IB Gateway) (asked 2026-10-12)
- S05-P06 · More free data sources, plugins and skills (asked 2026-10-12)
- S08-P08 · Broad research universe: every current US common stock, rules-based (asked 2026-10-12)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-10-12 · S12-P01: Cloud cycle: S13-P01 to REVIEW (operator approval asked), S12-P01 reviewed by Juno then fixed by Kai, back in REVIEW |
| 📅 Atlas | Project manager | 2026-10-12 · S12: Split sprint S12 (independent risk) into 7 packages with owners and order: config loader, risk core, sizing, limits, halts, guards, mandatory tests. |
| 🔎 Sage | Researcher | 2026-10-12 · S00-P10: Gave every member its skills and tools; vendored Anthropic's catalyst-calendar skill (Apache-2.0) and wrote the velocity-study skill. |
| 📊 Quinn | Quant | 2026-10-12 · S08-P02: Recorded the VH_COMMON.md hash trail on VH-01 to VH-04; result headers now print the registration hashes. |
| 📐 Rowan | Architect | 2026-10-12 · S13-P01: ADR-017 (broker path, PROPOSED) and docs/runbooks/IBKR_WEEKLY_LOGIN.md; evidence labelled from research 10 (live IBKR pages blocked by the network policy); found the missing stop-amend operation in ADR-016 |
| 🔧 Kai | Senior developer | 2026-10-12 · S12-P01: Closed Juno's M1-M6 and S6/S7/S9/S11: RiskContract only for velocity.risk (exact caller, AST test), receipt uses mask_account and a keyed HMAC, finite money, mode files cannot set fixed knobs, every D18 number tied to the D18 record; 134 config tests, all 45 refuse checks killed by mutation |
| 🧪 Vera | Tester | 2026-10-12 · S12-P01: 22 refuse-to-start tests: typos, missing keys, D18 +$0.01, mode matrix, account numbers in files, secrets, receipts. |
| ✅ Juno | Reviewer | 2026-10-12 · S12-P01: Reviewed the config loader: PASS WITH FIXES, 6 must-fix (risk section reachable outside risk, refuse-to-start tests missing, account id recoverable from receipt hash, OPERATOR CI check covers only $300, Infinity disables a paper halt, mode files override fixed knobs); 0.50 live position share accepted |
| 📋 Piper | Board keeper | 2026-10-12 · S08-P02: Recorded the VH_COMMON.md hash chain on S08-P02 to P05; reworded the S04-P02 backup tick; ADR-009 mapping task added to S13. |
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
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | IN PROGRESS | 7/11 done |
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | IN PROGRESS | 9/11 done |
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | IN PROGRESS | 1/6 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | DONE | 6/6 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 1/8 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | IN PROGRESS | 5/6 done |
| S10 Rule locking and model governance | 2027-01-25 → 2027-02-14 | 4 Orchestrator & risk | NOT STARTED | epic |
| S11 Orchestrator | 2027-02-08 → 2027-02-21 | 4 Orchestrator & risk | NOT STARTED | epic |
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
