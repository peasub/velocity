# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-14) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-14:** Your two answers are in: the Gateway is back and the price download is almost done, and agents now run at 'extra high'. The earnings rules were fixed after Juno's review: a late release keeps new buys blocked, a stock with no known date is blocked, and 79,455 SEC times that EDGAR stores 4-5 hours late are corrected. The code check that keeps trading rules from seeing the future was tightened twice. Juno is rechecking both now.
- **2026-10-13:** Trading rules can now use only approved code, and see earnings dates only as of the engine's clock (S11-P11; Juno is checking it). Juno's second look at the order-safety design found one more problem: a stop that should have fired could be moved 8% lower instead of selling; Rowan fixes that before the broker work. The usage limit cut off two of Juno's reviews at 15:00 UTC; both restarted at 19:30. The price download still waits for the Gateway login on the iMac.
- **2026-10-13:** The backtest's handling of stop orders passed Juno's final check: stops behave like a real broker's. Next is the last safety step before the trading rules (S11-P11); the rules themselves (S11-P03, S11-P04) also wait for the edge studies, which need the IB Gateway login.

## Project manager's report

- **Done:** 4 of 21 sprints · 59 of 94 planned packages
- **Activity** (finished steps in team.log): Nova 40 · Atlas 27 · Sage 5 · Quinn 9 · Rowan 20 · Kai 40 · Vera 22 · Juno 29 · Piper 5 · Finch 1 · Orion 1 · Iris 3 · Ari 6 · Ellis 4 · Remy 1
- **Blocked (2):** S00-P01 (Sage (researcher) + Operator): Needs a Claude session opened on the iMac (read-only); it cannot be done from the laptop or the cloud; S00-P05 (Sage (researcher)): Laptop part done; the iMac part needs a Claude session opened on the iMac
- **Waiting on you (0):** nothing

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-10-14 · S00-P11: Blocker meeting: S00-P01 and S00-P05 still need a Claude session on the iMac (not on the critical path). Stale claims: S00-P12 (answered by the operator), S04-P06 (cloud; resumes from wip/S04-P06) and S08-P09 (waits on S11-P05 and the prices) released; S08-P08's load is running, so Kai's claim stays. Over the WIP limit: Quinn (S08 studies waiting on data), Rowan and Kai (packages waiting on review): the queue is Juno's, so reviews keep first place. |
| 📅 Atlas | Project manager | 2026-10-14 · Board check: board and backlog match (137 cards). Assigned: Ellis and Kai on S11-P05 F1; Juno on S11-P11 round 3; Kai on S08-P08 coverage after the load; the cloud on S04-P09 (Rowan) and the review queue. |
| 🔎 Sage | Researcher | 2026-10-13 · S11-P05: F2-F4: OVERDUE for up to 20 sessions (expected or scheduled date passed, no 8-K), SAME_QUARTER guard, stale calendar (3 days) loses to an earlier estimate; F3: Blackout BLOCKED/CLEAR/UNKNOWN, UNKNOWN fails closed; two PROPOSED knobs registered; ADR-019 rewritten to match. |
| 📊 Quinn | Quant | 2026-10-14 · S11-P05: VH-06 Changes (F1): actual reaction sessions from release_times, pinned by true_acceptance and release_times hashes and the accept_check.csv SHA-256; the pin test now covers 8 functions; ADR-019 points at the new hash. No outcome existed. |
| 📐 Rowan | Architect | 2026-10-14 · S11-P11: Round 2 fixes: K1 wording (ADR-019, ARCHITECTURE §4) and S11-P03's wiring rule; K2 rules (frame and annotation routes, file-method references, module chains link by link, assignments to module attributes, setattr/delattr, _calendar) and §4.4's out-of-scope sentence; K3 (ticker_of, LookAheadError, __class__, __init__, rebound names). |
| 🔧 Kai | Senior developer | 2026-10-13 · S11-P05: F9: FundamentalsStore(read_only=True) for the weekly view; fetch time stamped after the response; --fetch-if-due for every local cycle; the system certificate store (Python had none); today's calendar fetched (2026-10-13T20:00:17Z) and EARNINGS_WEEK_2026-10-13 regenerated. |
| 🧪 Vera | Tester | 2026-10-14 · S11-P05: Tests: the Apple case (summer and winter), an unchecked filer kept as stored, publicity from the stored time, an on-time filer unchanged, filer classing only when checks agree; tests 790, resources 286. |
| ✅ Juno | Reviewer | 2026-10-13 · S11-P11: Round 2 review: PASS WITH FIXES. J1, J2, J4, J6-J9 closed; J3 and J5 closed as reported, leftovers in K2. K1 (P2): an empty EventsView blocks nothing; K2-K4 (P3). Tests 766, resources 286; 20 of 22 mutants killed. |
| 📋 Piper | Board keeper | 2026-10-12 · Recorded 4 operator comments word for word (S04-P06 no separate go; S04-P07 dashboard accepted, now DONE; Inbox 'good'; Pouria Notes 'done'); withdrew S08-P08's moot Gateway questions; comments read through 21:12 UTC. |
| 📦 Finch | Code curator | 2026-10-12 · S12-P08: First job: read-only scout of V1 safety code (risk_engine, protections, release_startup_guard, order_manager, execution reconciliation, state fence, margin cleanup): no extraction (all coupled to BotState/CFG/KuCoin; Velocity's design covers it); 6 lessons, 3 new ones added to S12-P05. |
| 👔 Orion | CEO | 2026-10-12 · S00-P12: Chaired the first weekly review (2026-W42). Top 3: (1) Juno clears the 7 reviews; (2) Gate D: finish the 20-year history load, then the VH-01..04 verdict runs (Quinn, Kai); (3) the decision path: Remy's trader review, then S11-P03 and the risk core S12-P02 (Rowan, Kai). |
| 📝 Iris | Secretary | 2026-10-14 · Minutes of the 2026-10-14 daily loop. Decisions: reviews first; three stale claims released; agents at effort xhigh (operator: "keep it at extra high"). Action items: Ellis and Kai, F1's correction; Juno, S11-P11 round 3; Kai, S08-P08 coverage; Remy, the earnings-rule review; Finch, the time helper; Orion, the W43 agenda. |
| 🤝 Ari | Agent Resources | 2026-10-14 · Activation check: Piper, Finch, Orion and Remy idle since 2026-10-12. Jobs: Piper keeps today's board and notes; Remy reviews the new earnings rules from a trader's view (20-session overdue cap, unknown dates blocked, ADR-019) when S11-P05 goes back to review; Finch checks resources/ for a tested New York time helper for F1's correction; Orion prepares the W43 review agenda (reviews as the bottleneck). |
| 💹 Ellis | Financial analyst | 2026-10-14 · S11-P05: F1: page check of 7,622 filings (each filer's newest and oldest): 1,488 filers +240/300 min in every check, 2,378 on time, 0 mixed, 0 other; sec_time_shift table (scripts/sec_accept_check.py --apply); sec.true_acceptance and FundamentalsStore.release_times correct 79,455 of 212,319 earnings times; known_at unchanged (late is safe); the weekly view uses true times. |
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
