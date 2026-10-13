# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-13) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-13:** Trading rules can now use only approved code, and see earnings dates only as of the engine's clock (S11-P11; Juno is checking it). Juno's second look at the order-safety design found one more problem: a stop that should have fired could be moved 8% lower instead of selling; Rowan fixes that before the broker work. The usage limit cut off two of Juno's reviews at 15:00 UTC; both restarted at 19:30. The price download still waits for the Gateway login on the iMac.
- **2026-10-13:** The backtest's handling of stop orders passed Juno's final check: stops behave like a real broker's. Next is the last safety step before the trading rules (S11-P11); the rules themselves (S11-P03, S11-P04) also wait for the edge studies, which need the IB Gateway login.
- **2026-10-13:** Juno found three more problems in how the backtest handles stop orders; Kai fixed them, including one that could make a backtest look better than reality. Juno checks again now.

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- S00-P12 · Agent Resources department: the Dream Team as a full operating team (asked 2026-10-13)
- S08-P08 · Broad research universe: every current US common stock, rules-based (asked 2026-10-13)

## Project manager's report

- **Done:** 4 of 21 sprints · 59 of 94 planned packages
- **Activity** (finished steps in team.log): Nova 38 · Atlas 26 · Sage 5 · Quinn 8 · Rowan 19 · Kai 40 · Vera 20 · Juno 28 · Piper 5 · Finch 1 · Orion 1 · Iris 2 · Ari 4 · Ellis 2 · Remy 1
- **Blocked (2):** S00-P01 (Sage (researcher) + Operator): Needs a Claude session opened on the iMac (read-only); it cannot be done from the laptop or the cloud; S00-P05 (Sage (researcher)): Laptop part done; the iMac part needs a Claude session opened on the iMac
- **Waiting on you (2):** S00-P12 (asked 2026-10-13), S08-P08 (asked 2026-10-13)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-10-13 · S11-P11: S11-P11 to REVIEW; a fresh Juno reviews it (effort max). Juno's S11-P05 review is still running. |
| 📅 Atlas | Project manager | 2026-10-13 · S11-P05: Routed Juno's round 1: S11-P05 back to IN PROGRESS with F1-F9 as tasks (Quinn F5-F6 first, before any VH-06 outcome); S08-P09 now depends on S11-P05. |
| 🔎 Sage | Researcher | 2026-10-13 · S11-P05: F2-F4: OVERDUE for up to 20 sessions (expected or scheduled date passed, no 8-K), SAME_QUARTER guard, stale calendar (3 days) loses to an earlier estimate; F3: Blackout BLOCKED/CLEAR/UNKNOWN, UNKNOWN fails closed; two PROPOSED knobs registered; ADR-019 rewritten to match. |
| 📊 Quinn | Quant | 2026-10-13 · S11-P05: VH-06 Changes (F5, F6), before any outcome: earnings-hit metric at actual reaction sessions, B* ceiling and C' placebo controls, 'what the verdict decides'; estimator pinned by six function hashes (test fails on an unpinned change); ADR-019 points at hash 8a6fdeca…; S08-P09 waits on S11-P05. |
| 📐 Rowan | Architect | 2026-10-13 · S11-P11: Round 1 fixes: seam_scan.py (from-imports only, own names only, no star, no dunders but __name__ and object.__setattr__, file calls only in FILE_READERS, forbidden names as strings, relative imports in the approval scan); EventsView keyed by security id via universe.ticker_of (J7); NoEarnings when no view (J8); verify checks each stub mark (J5); PARITY waiting-stop and earnings rows, ADR-019 lines (J4). |
| 🔧 Kai | Senior developer | 2026-10-13 · S11-P05: F9: FundamentalsStore(read_only=True) for the weekly view; fetch time stamped after the response; --fetch-if-due for every local cycle; the system certificate store (Python had none); today's calendar fetched (2026-10-13T20:00:17Z) and EARNINGS_WEEK_2026-10-13 regenerated. |
| 🧪 Vera | Tester | 2026-10-13 · S11-P05: F7 tests: overdue and cap, passed scheduled date, stale calendar, 09:30:00 and holidays, same-quarter guard, three-way view, the VH-06 pin, fetch_due; 5 of 6 mutants caught, then the 6th tested; tests 772+, resources 286. |
| ✅ Juno | Reviewer | 2026-10-13 · S11-P05: Round 1 review: FAIL (1 P1, 5 P2, 3 P3). Point in time PROVEN sound. F5 (P1): VH-06's hit metric caps a perfect blackout at a 27-33% cut against a 50% PASS bar; F1: 8-K times 4-5 h late for 1,061 filers (10.7% of reaction sessions a session late); F2: the estimate jumps past a missed date (14.9% of blackout days missed); F3 no 'unknown'; F4 one calendar fetch only; F6 estimator not pinned. tests 739. |
| 📋 Piper | Board keeper | 2026-10-12 · Recorded 4 operator comments word for word (S04-P06 no separate go; S04-P07 dashboard accepted, now DONE; Inbox 'good'; Pouria Notes 'done'); withdrew S08-P08's moot Gateway questions; comments read through 21:12 UTC. |
| 📦 Finch | Code curator | 2026-10-12 · S12-P08: First job: read-only scout of V1 safety code (risk_engine, protections, release_startup_guard, order_manager, execution reconciliation, state fence, margin cleanup): no extraction (all coupled to BotState/CFG/KuCoin; Velocity's design covers it); 6 lessons, 3 new ones added to S12-P05. |
| 👔 Orion | CEO | 2026-10-12 · S00-P12: Chaired the first weekly review (2026-W42). Top 3: (1) Juno clears the 7 reviews; (2) Gate D: finish the 20-year history load, then the VH-01..04 verdict runs (Quinn, Kai); (3) the decision path: Remy's trader review, then S11-P03 and the risk core S12-P02 (Rowan, Kai). |
| 📝 Iris | Secretary | 2026-10-13 · Minutes of the 2026-10-13 daily loop. Decisions: reviews first; local cycles take cloud work when idle; lessons added for Kai, Nova (2), Ellis, Remy, Finch and Atlas; Juno checks them at the next review. Action items:
- Juno: S11-P01 review (local, running).
- Sage and Quinn: S11-P05.
- Rowan (cloud): resume S04-P06.
- Kai: S08-P08 coverage once the load ends. |
| 🤝 Ari | Agent Resources | 2026-10-13 · S00-P12: Asked the operator whether to leave max effort: the 5-hour budget ran out within about an hour of heavy work four times (around 21:40, 00:00, 05:00 and 10:10 UTC), pausing every agent for hours each time. |
| 💹 Ellis | Financial analyst | 2026-10-13 · S11-P05: F1 cause PROVEN: EDGAR submissions JSON acceptanceDateTime is +4 h (EDT) for some filers vs the filing index page (Apple, Amazon self-filed; Microsoft agent-filed correct). Accession-prefix split fails (impossible after-17:30 same-day times: 25,551 of 133,925 agent-filed, 16,496 of 78,394 self-filed), so the fix checks filers against index pages. |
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
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 1/9 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | IN PROGRESS | 5/6 done |
| S10 Rule locking and model governance | 2027-01-25 → 2027-02-14 | 4 Orchestrator & risk | NOT STARTED | epic |
| S11 Orchestrator | 2027-02-08 → 2027-02-21 | 4 Orchestrator & risk | IN PROGRESS | 3/11 done |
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
