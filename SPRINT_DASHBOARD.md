# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-12) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-12:** Rowan fixed Juno's 3 must-fix order-safety holes: a stale stop change is now refused, share counts Velocity can't explain are never sold, and a stop is never put back above the market after a split. Back to Juno for a second look.
- **2026-10-12:** Kai finished the decision ledger's safety fixes (a damaged or rolled-back ledger stops new orders; an order needs a recorded risk approval first). The cloud team is on the order-safety fixes. Still waiting: the IB Gateway login for the big stock download.
- **2026-10-12:** Rowan wrote the order-safety rules into the design: a stop can always be placed or raised, and anything Velocity did not create in your dedicated account is reported, never traded. Juno found 3 must-fix holes (stale stop changes, unexplained share counts, re-placed stops after a split); Rowan fixes them next.

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- S04-P06 · ADRs and authoritative AGENTS.md (asked 2026-10-12)
- S04-P07 · Dashboard shell, started early (your Inbox idea) (asked 2026-10-12)
- S08-P08 · Broad research universe: every current US common stock, rules-based (asked 2026-10-12)

## Project manager's report

- **Done:** 4 of 21 sprints · 56 of 86 planned packages
- **Activity** (finished steps in team.log): Nova 22 · Atlas 13 · Sage 3 · Quinn 5 · Rowan 13 · Kai 32 · Vera 14 · Juno 20 · Piper 4 · Finch 0
- **Blocked (2):** S00-P01 (Sage (researcher) + Operator): Needs a Claude session opened on the iMac (read-only); it cannot be done from the laptop or the cloud; S00-P05 (Sage (researcher)): Laptop part done; the iMac part needs a Claude session opened on the iMac
- **Waiting on you (3):** S04-P06 (asked 2026-10-12), S04-P07 (asked 2026-10-12), S08-P08 (asked 2026-10-12)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-10-12 · S04-P09: Rowan closed the 3 must-fix and should-fix 4-8; all suites pass on Python 3.12 (velocity 463, tests 67+16, resources 286); back in REVIEW for Juno. Flag for Atlas/Quinn: TRIM as market-on-open narrows OR-1 (PROPOSED). |
| 📅 Atlas | Project manager | 2026-10-12 · S11: Split sprint S11 (Orchestrator) into 6 packages; the entry and exit rules wait for their study verdicts. |
| 🔎 Sage | Researcher | 2026-10-12 · S00-P10: Gave every member its skills and tools; vendored Anthropic's catalyst-calendar skill (Apache-2.0) and wrote the velocity-study skill. |
| 📊 Quinn | Quant | 2026-10-12 · S05-P08: Pre-registered the survivorship measure; 400 delisted stocks downloading from Tiingo (fixed seed sample). |
| 📐 Rowan | Architect | 2026-10-12 · S04-P09: Applied Juno's S04-P09 review: M1 UNEXPLAINED_QTY + security block, M2 stop price rule P with escalation, M3 amend compare-and-set (AMEND_STALE, from_stop/from_quantity) with Juno's reproduction as a test; F4-F8 and nits 9-11, 13 closed, nit 12 planning parts to Atlas; broker fake tests 33 -> 39; back to REVIEW. |
| 🔧 Kai | Senior developer | 2026-10-12 · S11-P07: Ledger head anchor, intent/approval/fill cross-checks, account and time guards, one-file layout, repair runbook. |
| 🧪 Vera | Tester | 2026-10-12 · S11-P01: 11 seam tests (veto path, approvals only, stub never on an account, import and approval-builder AST checks); parity still to the cent. |
| ✅ Juno | Reviewer | 2026-10-12 · S04-P09: Reviewed S04-P09: PASS WITH FIXES, 3 must-fix (unexplained quantity adopted/REDUCEd, no stop price sanity after corporate actions, stale amend re-send oversizes the stop: reproduced on the fake), 5 should-fix, 5 nits; status back to IN PROGRESS with 3 tasks. |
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
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | IN PROGRESS | 11/12 done |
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
