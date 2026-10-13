# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-12) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-12:** Remy, the new senior trader, reviewed how the backtest fills trades. It is cautious, but two risks matter for the $300 test: earnings-day price drops (in the smaller stocks, one in seven opens 10% or more lower) and IBKR's $1 minimum fee on small trades. Both are now in the plan. Every team member has now done real work.
- **2026-10-12:** Finch checked the old bot's safety code for anything worth reusing. Nothing to copy, but three lessons are now in the plan for Velocity's loss limits: count losses after fees, stop new trades if a result is unknown, and use the stock market's day for the daily limit.
- **2026-10-12:** Ellis, the new financial analyst, checked your 11 research reports against official SEC filings: the numbers agree, and the four gaps are all explained in the reports (newer events such as a buyback tender and an acquisition). One small formatting bug: CODX's report prints a dollar amount as a very long number.

## Project manager's report

- **Done:** 4 of 21 sprints · 57 of 90 planned packages
- **Activity** (finished steps in team.log): Nova 29 · Atlas 20 · Sage 3 · Quinn 5 · Rowan 14 · Kai 34 · Vera 14 · Juno 20 · Piper 5 · Finch 1 · Orion 1 · Iris 2 · Ari 3 · Ellis 1 · Remy 1
- **Blocked (2):** S00-P01 (Sage (researcher) + Operator): Needs a Claude session opened on the iMac (read-only); it cannot be done from the laptop or the cloud; S00-P05 (Sage (researcher)): Laptop part done; the iMac part needs a Claude session opened on the iMac
- **Waiting on you (0):** nothing

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-10-13 · S00-P11: Blocker meeting:
- S00-P01 and S00-P05 still need a Claude session on the iMac. Not on the critical path; they stay until S18.
- Stale claims: S04-P06 resumes from wip/S04-P06 in the next cloud cycle; S08-P08's claim is refreshed (the load is running, 3,517 of 5,493 stocks).
- Over the WIP limit: Quinn, Rowan and Kai. Mostly packages waiting for review, so reviews stay priority 1. 5 whys: one reviewer, plus a usage limit shared with the builders. The fix is reviews in parallel (a local Juno as well as the cloud's). |
| 📅 Atlas | Project manager | 2026-10-13 · Board check: the board and the backlog agree. Assign: 11 reviews ready for the cloud; the builds wait on reviews (S11-P01, S12-P01) or on the data load (S08-P08). Local cycles now take cloud work when no local work is ready (operator, 2026-10-12: "why did you stop. continue working on the project"). |
| 🔎 Sage | Researcher | 2026-10-12 · S00-P10: Gave every member its skills and tools; vendored Anthropic's catalyst-calendar skill (Apache-2.0) and wrote the velocity-study skill. |
| 📊 Quinn | Quant | 2026-10-12 · S05-P08: Pre-registered the survivorship measure; 400 delisted stocks downloading from Tiingo (fixed seed sample). |
| 📐 Rowan | Architect | 2026-10-12 · S06-P07: Closed S06-P01 review findings 5, 7-11 (name/run_id/engine vs content, clock errors refused, company name in ISIN-less keys, strict score types, BAD_LEVEL, placeholder run_id, BOM, duplicate keys, TIE, copy-on-write active_runs, ISIN prefixes, conflicts in provider.rejected); 54 tests; 16/16 real runs still pass; to REVIEW. |
| 🔧 Kai | Senior developer | 2026-10-12 · S08-P08: Load crash fixed: split-adjusted prices above DECIMAL(18,6) (one stock reached $62 trillion) are flagged OUT_OF_RANGE and left out (quality.storable); the store refuses them with a clear error; 2 tests. The watcher resumes with the fix. |
| 🧪 Vera | Tester | 2026-10-12 · S11-P01: 11 seam tests (veto path, approvals only, stub never on an account, import and approval-builder AST checks); parity still to the cent. |
| ✅ Juno | Reviewer | 2026-10-12 · S04-P09: Reviewed S04-P09: PASS WITH FIXES, 3 must-fix (unexplained quantity adopted/REDUCEd, no stop price sanity after corporate actions, stale amend re-send oversizes the stop: reproduced on the fake), 5 should-fix, 5 nits; status back to IN PROGRESS with 3 tasks. |
| 📋 Piper | Board keeper | 2026-10-12 · Recorded 4 operator comments word for word (S04-P06 no separate go; S04-P07 dashboard accepted, now DONE; Inbox 'good'; Pouria Notes 'done'); withdrew S08-P08's moot Gateway questions; comments read through 21:12 UTC. |
| 📦 Finch | Code curator | 2026-10-12 · S12-P08: First job: read-only scout of V1 safety code (risk_engine, protections, release_startup_guard, order_manager, execution reconciliation, state fence, margin cleanup): no extraction (all coupled to BotState/CFG/KuCoin; Velocity's design covers it); 6 lessons, 3 new ones added to S12-P05. |
| 👔 Orion | CEO | 2026-10-12 · S00-P12: Chaired the first weekly review (2026-W42). Top 3: (1) Juno clears the 7 reviews; (2) Gate D: finish the 20-year history load, then the VH-01..04 verdict runs (Quinn, Kai); (3) the decision path: Remy's trader review, then S11-P03 and the risk core S12-P02 (Rowan, Kai). |
| 📝 Iris | Secretary | 2026-10-13 · Minutes of the 2026-10-13 daily loop. Decisions: reviews first; local cycles take cloud work when idle; lessons added for Kai, Nova (2), Ellis, Remy, Finch and Atlas; Juno checks them at the next review. Action items:
- Juno: S11-P01 review (local, running).
- Sage and Quinn: S11-P05.
- Rowan (cloud): resume S04-P06.
- Kai: S08-P08 coverage once the load ends. |
| 🤝 Ari | Agent Resources | 2026-10-13 · Activation check: nobody idle (every member worked on 2026-10-12). |
| 💹 Ellis | Financial analyst | 2026-10-12 · S06-P08: First job: 11 active runs vs SEC filings, point in time (velocity/research/report_check.py, scripts/check_report_numbers.py, 6 tests). Same-date figures agree within 1%; 4 flags all explained in the reports' own text; 2 non-SEC filers; financing filings per company; 2 hypotheses proposed to Quinn. |
| 🎯 Remy | Senior trader | 2026-10-12 · S11-P08: First job: trader's review of fills.py, costs.py and Leg/Proposal: 6 findings with owners (earnings gaps vs D18, $1 minimum commission = 46% of planned loss, half-tick/stop slippage, native TRAIL mismatch, MOO capacity, halts/corporate actions) and a PROPOSED playbook; measured earnings-session gaps on 21 names. |

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · IN PROGRESS · 9/12 done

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
| S00-P12 Agent Resources department: the Dream Team as a full operating team | REVIEW | Atlas (project manager) |

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | IN PROGRESS | 9/12 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 4/5 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 6/6 done |
| S03 Requirements | 2026-11-02 → 2026-11-08 | 1 Foundation | DONE | 3/3 done |
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | IN PROGRESS | 9/11 done |
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | IN PROGRESS | 11/12 done |
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | IN PROGRESS | 2/8 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | DONE | 6/6 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 1/8 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | IN PROGRESS | 5/6 done |
| S10 Rule locking and model governance | 2027-01-25 → 2027-02-14 | 4 Orchestrator & risk | NOT STARTED | epic |
| S11 Orchestrator | 2027-02-08 → 2027-02-21 | 4 Orchestrator & risk | IN PROGRESS | 1/8 done |
| S12 Portfolio and independent risk | 2027-02-15 → 2027-02-28 | 4 Orchestrator & risk | IN PROGRESS | 0/8 done |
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
