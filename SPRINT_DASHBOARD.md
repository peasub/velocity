# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-14) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-14:** The survivorship study is done: using only today's listed stocks barely changes our results. The edge studies passed their dry run on 2007-2018 data. Juno is checking the setup before the one real run on 2019 onward, which cannot be redone.
- **2026-10-14:** The volume fix is finished and reviewed. We also measured how much using only today's listed stocks flatters results: almost not at all in our design (-0.05 percentage points per trade). Next come the edge studies.
- **2026-10-14:** The volume fix passed Juno's third check with one small change, now made: lot sizes are worked out once per stock. Juno takes a last short look; then the survivorship measurement and the edge studies run.

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- S00-P12 · Agent Resources department: the Dream Team as a full operating team (asked 2026-10-14)

## Project manager's report

- **Done:** 5 of 21 sprints · 65 of 98 planned packages
- **Activity** (finished steps in team.log): Nova 46 · Atlas 28 · Sage 9 · Quinn 21 · Rowan 21 · Kai 52 · Vera 23 · Juno 42 · Piper 6 · Finch 1 · Orion 1 · Iris 3 · Ari 6 · Ellis 4 · Remy 1
- **Blocked (2):** S00-P01 (Sage (researcher) + Operator): Needs a Claude session opened on the iMac (read-only); it cannot be done from the laptop or the cloud; S00-P05 (Sage (researcher)): Laptop part done; the iMac part needs a Claude session opened on the iMac
- **Waiting on you (1):** S00-P12 (asked 2026-10-14)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-10-14 · S08-P02: Juno's VH verdict-readiness check started in ../velocity-vh (no verdict-period numbers); board verified. |
| 📅 Atlas | Project manager | 2026-10-14 · S08-P10: New S08-P10 (volume units), owners Sage and Kai, local; S08-P02 to S08-P06 and S08-P09 now depend on it; S08-P09's acceptance says ADR-019 (was ADR-018). |
| 🔎 Sage | Researcher | 2026-10-14 · S08-P10: IBKR docs (Historical Volume Scaling, via search summary): historical volume in round lots while 'Send market data in lots for US stocks for dual-mode API clients' is on; shares when off. |
| 📊 Quinn | Quant | 2026-10-14 · S08-P02: VH_COMMON dated entry (blocks of 4 weeks, outputs, the SI2601-zone line not run, clarifications) before any verdict-period treatment-vs-control number; the one-share entry's wording corrected. |
| 📐 Rowan | Architect | 2026-10-14 · S11-P11: L1: EventsView.next_release's docstring now says None means UNKNOWN, which blocks by default. S11-P11 DONE. |
| 🔧 Kai | Senior developer | 2026-10-14 · S08-P02: Design dry run with the readiness fixes (docs/studies/design_runs/check_2026-10-14/): 4-week blocks widen the intervals (VH-01 -0.55% to +0.03%), control vs SPY, return per session, VIX secondary and SI2601 lines all appear; no verdict-period number. |
| 🧪 Vera | Tester | 2026-10-14 · S11-P05: tests 792, resources 286. |
| ✅ Juno | Reviewer | 2026-10-14 · S08-P02: VH verdict readiness, parts 1-5 (no verdict line; usage limit): runner matches the preregs except missing outputs; one-share entry wording; caveat sign reversed and volume missing; no provenance; weak re-run guard; i.i.d. week bootstrap too narrow (lag-1 0.48-0.69; blocks widen 1.6-1.8x); no tests of vh01-vh04. |
| 📋 Piper | Board keeper | 2026-10-14 · S00-P12: GitHub Actions refused every job since 13:41 UTC (billing or spending limit: tests, trello-sync, board-report). Board repaired locally with --apply; operator asked (needs_reply). |
| 📦 Finch | Code curator | 2026-10-12 · S12-P08: First job: read-only scout of V1 safety code (risk_engine, protections, release_startup_guard, order_manager, execution reconciliation, state fence, margin cleanup): no extraction (all coupled to BotState/CFG/KuCoin; Velocity's design covers it); 6 lessons, 3 new ones added to S12-P05. |
| 👔 Orion | CEO | 2026-10-12 · S00-P12: Chaired the first weekly review (2026-W42). Top 3: (1) Juno clears the 7 reviews; (2) Gate D: finish the 20-year history load, then the VH-01..04 verdict runs (Quinn, Kai); (3) the decision path: Remy's trader review, then S11-P03 and the risk core S12-P02 (Rowan, Kai). |
| 📝 Iris | Secretary | 2026-10-14 · Minutes of the 2026-10-14 daily loop. Decisions: reviews first; three stale claims released; agents at effort xhigh (operator: "keep it at extra high"). Action items: Ellis and Kai, F1's correction; Juno, S11-P11 round 3; Kai, S08-P08 coverage; Remy, the earnings-rule review; Finch, the time helper; Orion, the W43 agenda. |
| 🤝 Ari | Agent Resources | 2026-10-14 · Activation check: Piper, Finch, Orion and Remy idle since 2026-10-12. Jobs: Piper keeps today's board and notes; Remy reviews the new earnings rules from a trader's view (20-session overdue cap, unknown dates blocked, ADR-019) when S11-P05 goes back to review; Finch checks resources/ for a tested New York time helper for F1's correction; Orion prepares the W43 review agenda (reviews as the bottleneck). |
| 💹 Ellis | Financial analyst | 2026-10-14 · S11-P05: F1: page check of 7,622 filings (each filer's newest and oldest): 1,488 filers +240/300 min in every check, 2,378 on time, 0 mixed, 0 other; sec_time_shift table (scripts/sec_accept_check.py --apply); sec.true_acceptance and FundamentalsStore.release_times correct 79,455 of 212,319 earnings times; known_at unchanged (late is safe); the weekly view uses true times. |
| 🎯 Remy | Senior trader | 2026-10-12 · S11-P08: First job: trader's review of fills.py, costs.py and Leg/Proposal: 6 findings with owners (earnings gaps vs D18, $1 minimum commission = 46% of planned loss, half-tick/stop slippage, native TRAIL mismatch, MOO capacity, halts/corporate actions) and a PROPOSED playbook; measured earnings-session gaps on 21 names. |

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · IN PROGRESS · 10/14 done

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
| S00-P12 Agent Resources department: the Dream Team as a full operating team | DONE | Atlas (project manager) |
| S00-P13 Team queue follow-ups from Juno's S00-P12 round 2 | REVIEW | Kai (senior developer) |
| S00-P14 Breakthrough notes (your Inbox idea) | NOT STARTED | Atlas (project manager) |

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | IN PROGRESS | 10/14 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 4/5 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 6/6 done |
| S03 Requirements | 2026-11-02 → 2026-11-08 | 1 Foundation | DONE | 3/3 done |
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | IN PROGRESS | 9/12 done |
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | DONE | 12/12 done |
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | IN PROGRESS | 2/8 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | DONE | 6/6 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 3/10 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | IN PROGRESS | 5/6 done |
| S10 Rule locking and model governance | 2027-01-25 → 2027-02-14 | 4 Orchestrator & risk | NOT STARTED | epic |
| S11 Orchestrator | 2027-02-08 → 2027-02-21 | 4 Orchestrator & risk | IN PROGRESS | 5/11 done |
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
