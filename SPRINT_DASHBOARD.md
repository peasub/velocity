# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-12-09) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-12-09:** Cloud cycle: Juno reviewed the new spread-check and no-cancel-of-hand-orders design: pass with fixes. One blocker, a few text fixes. Rowan fixes them, then Kai builds. Nothing needed from you.
- **2026-12-09:** Cloud cycle: Rowan designed two open risk rules for S13-P07 (no code yet). Entries get a spread check from closed bars (no new setting), and risk never cancels a hand-placed order, it alerts instead. Needs Juno's review, then Kai builds. Nothing needed from you.
- **2026-12-09:** Cloud cycle: Kai's S14-P02 is finished and Juno passed it with small follow-ups. A restart in the middle of a hold now rebuilds each position's exit plan from its buy record, never loosens a stop, and fails closed with an urgent alert if the record is missing. The ledger now refuses a bad leg when it is written. I fixed the one alert wording Juno flagged (do not sell by hand while the engine runs). Six small follow-ups are one open task. Nothing needed from you.

## Breakthroughs

Special findings, newest first, each with its evidence label and plain meaning first, then the finding and source (5 of 9; see the board's 'Breakthroughs' card and `planning/backlog.json`).

- **2026-11-12** · Nova · PROVEN: Our first check of SI2601's picks used prices from before some reports existed; those numbers are withdrawn. (For 4 of 16 SI2601 runs, the first baseline bought 3.2 to 6.1 hours before the run existed; 3 of its H=5 results (ATLX -1.80% twice, TLX -2.24%) were leaked and are withdrawn. The re-run buys only after the first close at or after a run's own time. Source: `docs/studies/S08-P01_BASELINES_SECTION4_RERUN_2026-11-12.md:79`)
- **2026-11-12** · Nova · INFERRED: At the $300 test's small trade sizes, IBKR's minimum fees would turn even the simple control from a small gain into a loss. (At D18's $150 trades a round trip costs 1.12 to 2.60 points more than at the studies' $10,000, so the buy-next-open control's +0.48% to +0.62% a trade would become a loss of about 0.5% to 2.1%. The cost arithmetic is exact; the price mix of real signals is not known. Source: `docs/studies/S08-P07_OVERFIT_GO_NO_GO_2026-11-12.md:27-31`)
- **2026-11-12** · Nova · PROVEN: After allowing for how many ideas we tried, none of our rules so far looks better than luck. (Across the 13 rule variants tested so far, the best (a side test) has a deflated Sharpe ratio of 0.54 against the 0.95 bar for use; of the 6 main results none passed (4 INCONCLUSIVE, 2 FAIL). Source: `docs/studies/S08-P07_OVERFIT_GO_NO_GO_2026-11-12.md:14-18`)
- **2026-10-15** · Quinn · PROVEN: Not buying a stock whose earnings fall inside its 4-week hold avoids most big earnings drops; today's 2-week rule catches about half. Cost: not clear yet. (Not buying when an expected earnings release reacts within the 20-session hold cut the earnings-hit rate (a 10%+ down gap at an earnings reaction) by 93% (2019-2026, broad universe); the cost, -15.4 bp, falls between the 10 and 30 bp bars, so the verdict is INCONCLUSIVE. Source: `docs/studies/VH06_VERDICT_READING_2026-10-15.md`)
- **2026-10-14** · Quinn · PROVEN: Four ideas that sound smart were not shown to beat simply buying and holding each pick; the simple entry stays the plan, and Velocity still needs a real edge. (In the one 2019-2026 test, none of four rules (uptrend filter, trailing exit, buying lower, market pause) beat buying at the next open and holding 20 sessions: two INCONCLUSIVE, two FAIL; the baseline itself trailed SPY. Source: `docs/studies/VH_VERDICT_READING_2026-10-14.md`)

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- S06-P10 · Switch on report requests, and S06-P02's follow-ups (Juno's round 2) (asked 2026-12-09)

## Project manager's report

- **Done:** 8 of 21 sprints · 124 of 168 planned packages
- **Activity** (finished steps in team.log): Nova 271 · Atlas 59 · Sage 11 · Quinn 47 · Rowan 50 · Kai 142 · Vera 27 · Juno 192 · Piper 15 · Finch 2 · Orion 5 · Iris 40 · Ari 46 · Ellis 9 · Remy 9
- **Blocked (1):** S06-P12 (Kai (senior developer) + Quinn (thinker) + Operator): The SHA-256 match needs a Drive listing with checksums from a local tool (the AI's Drive connector gives none); the next re-run needs prices after 2026-10-09 (IBKR Gateway; see the S08-P06 question)
- **Waiting on you (1):** S06-P10 (asked 2026-12-09)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-12-10 · S00-P11: Skills update skipped today (budget; no role file changed). Atlas board check: board and backlog match, no new operator comments or Inbox ideas. |
| 📅 Atlas | Project manager | 2026-12-04 · GATE-D: Recorded the operator's Q1-Q4 answers in their own words (S17-P05, GATE-I, GATE-D) and applied them: paper on the iMac, Gate I at 10 trading days, Gate D off the $300 test's path (S16's depends; ADR-012 2a amendment, PROPOSED until Juno's review; AGENTS.md edit refused, left to the operator), paper on the existing login. |
| 🔎 Sage | Researcher | 2026-12-09 · S06-P13: Counted names with levels (15; 11 of the 23), fresh today (0), T3 (0 real; 3 same-company key splits) in a signed note; model sonnet, effort medium. |
| 📊 Quinn | Quant | 2026-12-03 · S08-P06: Changes #8, the rule for later loader passes: stocks with no bar keep the registered cap (the 116 wait for 2026-12-15), stocks with bars get their own (4% per 30 days from 2026-11-13); R8-1 closed in code (stop on the answers known at run time); R8-2 order of work, R8-3 wording, R8-4 handoff. VH05_PREREG 5dfcb2cd (previous e38bb75b); runner c84f405c, VH-07 re-pinned. 6 new tests, 12 of 12 mutants killed. PROPOSED until Juno reviews |
| 📐 Rowan | Architect | 2026-12-09 · S13-P07: Designed F2 (spread from closed bars, ADR-020 PROPOSED, no new knob) and F3 (cancels() skips orders with no Velocity decision and alerts; ADR-018 rules 3 and 5); 18 tests specified for Kai; no operator question |
| 🔧 Kai | Senior developer | 2026-12-09 · S14-P02: Built S14-P02 (earlier cloud cycle, wip/S14-P02): exit plans rebuilt across a restart; ledger checks each leg through Leg; 64 new tests. |
| 🧪 Vera | Tester | 2026-12-04 · S12-P07: Mapped master prompt §53's 16 risk tests and the 6 adversarial cases to tests; added tests/velocity/test_risk_s12p07.py (213 passed, 2 strict xfail = finding F1: a lost or older halt file forgets halts on restart); fail-closed (RNA-B01) tests for raising checks, non-verdicts, unreadable inputs and 25 damaged halt files; F2 extreme spread partial (no quote data); F3 reader label for foreign orders. docs/reviews/GATE_F_EVIDENCE.md. To REVIEW for Juno. tests/velocity: 3882 passed, 11 skipped, 2 xfailed. No production code changed. |
| ✅ Juno | Reviewer | 2026-12-09 · S13-P07: Design review of Rowan's F2/F3 design and ADR-020: PASS WITH FIXES (1 P1: confirm's cached vs fresh spread read; 3 P2; 9 P3); F3 passes; ADR-020 stays PROPOSED pending text fixes; acceptance tests S1-S14, F1-F10 in docs/reviews/S13-P07_JUNO_DESIGN_REVIEW_2026-12-09.md |
| 📋 Piper | Board keeper | 2026-11-04 · S00-P28: Recorded the operator's Inbox idea (model choice to make the weekly budget last) and their chat words as S00-P28 (Atlas). Cloud stalled 10-29 18:00 to 11-04 05:00 UTC on the weekly limit (run log: rate_limit rejected seven_day). |
| 📦 Finch | Code curator | 2026-11-14 · S12-P08: closed Juno's review: exit_accounting row and ed25d9b4 reference copy, M2 and S4 wordings, S5 design note, spot-check of V1 citations at ed25d9b4 |
| 👔 Orion | CEO | 2026-12-09 · S00-P11: Weekly review W50 (chaired by Nova to save budget): top 3 are S18-P02 runtime and restart, the two local Juno diff checks, and the VH-05 / S08-P07 evidence run after 2026-12-15. |
| 📝 Iris | Secretary | 2026-12-10 · S00-P11: Minutes (written by Nova): actions: Rowan fixes the ADR-020 text, Remy and Quinn sign the spread cost, then Juno round 2 (S13-P07); Kai builds S13-P07 after that; Quinn VH-05 from 2026-12-15. |
| 🤝 Ari | Agent Resources | 2026-12-10 · S00-P12: Activation check: 7 idle. Assigned today: Quinn S14-P02 follow-ups when Kai is free (S13-P07 sign-off of the spread cost with Remy); Remy the F2 spread-cost sign-off for S13-P07; Vera S13-P12 (local); Atlas, Piper, Finch, Ellis training-only until new work is planned (no budget spent today). |
| 💹 Ellis | Financial analyst | 2026-11-12 · S06-P08: Local Mac run of check_report_numbers.py (--runs, then without): 11 reports, numbers unchanged since 10-12; 36 language rows classified by hand; 3 store queries (0 two-class rows; PACB full-year revenue under a third tag; UMAC equity tag and accession); METX/RKV Canadian-only; 3 PROPOSED hypotheses to Quinn. New dated note; no code changed. |
| 🎯 Remy | Senior trader | 2026-11-20 · S13-P02: Signed choices (docs/research/S13-P02_REMY_CHOICES_2026-11-20.md): ACCEPT R2-2, R3-3 option 1, P1-2's three choices, P2-2's resting order and the nightly entry stop; CHANGES A-E for Rowan (no sell of any kind during a suspected reverse split; round-up in step 1 (ii); stop-fired limit GTC; SELL STP not a floored limit as the overnight fallback; a named entry-stop trigger); R2-5 card options for Atlas. PROPOSED until Juno's check; no operator approval claimed |

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · DONE · 29/29 done

| Package | Status | Owner |
|---|---|---|
| S00-P01 Velocity host machine inventory (read-only) | DONE | Sage (researcher) + Operator |
| S00-P02 V1 repository discovery | DONE | AI dev |
| S00-P03 Obsidian vault discovery | DONE | AI dev |
| S00-P04 SI2601 / Google Drive access discovery | DONE | AI dev |
| S00-P05 Runtime and service discovery | DONE | Sage (researcher) |
| S00-P06 Data, log and model artifact discovery | DONE | AI dev |
| S00-P07 Initialize the Velocity repo | DONE | AI dev |
| S00-P08 Initialize Scrum files and the Trello board | DONE | AI dev + Operator |
| S00-P09 Connect the IBKR account (read-only API) | DONE | Operator + AI dev |
| S00-P10 Dream Team skills and plugins, per member | DONE | Sage (researcher) |
| S00-P11 Project manager's report, sprint meetings and board checks | DONE | Atlas (project manager) |
| S00-P12 Agent Resources department: the Dream Team as a full operating team | DONE | Atlas (project manager) |
| S00-P13 Team queue follow-ups from Juno's S00-P12 round 2 | DONE | Kai (senior developer) |
| S00-P14 Breakthrough notes (your Inbox idea) | DONE | Atlas (project manager) |
| S00-P15 Team queue follow-ups from Juno's S00-P13 review | DONE | Kai (senior developer) |
| S00-P16 Keep GitHub's automatic checks inside the free minutes | DONE | Kai (senior developer) |
| S00-P17 Breakthroughs in plain words (your comment) | DONE | Kai (senior developer) |
| S00-P18 Update the stored cloud routine (F2, local) | DONE | Nova (scrum master) |
| S00-P19 Juno's S00-P15 round-2 follow-ups (keys in board text, role-file pins) | DONE | Kai (senior developer) |
| S00-P20 Juno's S00-P19 follow-ups (account numbers and other secrets in board text) | DONE | Kai (senior developer) |
| S00-P21 Juno's S00-P20 follow-ups (hidden ids stay hidden; wording nits) | DONE | Kai (senior developer) |
| S00-P22 Juno's S00-P21 follow-ups (who checks Juno's own changes) | DONE | Kai (senior developer) |
| S00-P23 Juno's S00-P22 follow-ups (one answer on who re-pins; test the --pin command) | DONE | Kai (senior developer) |
| S00-P24 Juno's S00-P23 follow-ups (one answer for TEAM.md:44; the roster test's own advice) | DONE | Kai (senior developer) |
| S00-P25 A gate can only be DONE with a recorded GO (Juno's S04-P11 follow-up) | DONE | Atlas (project manager) |
| S00-P26 Team check-in (your Pouria Notes idea) | DONE | Ari (agent resources) |
| S00-P27 Board sync reads every page of comments; @mentions in items | DONE | Nova (scrum master) |
| S00-P28 The right model per job, so the weekly budget lasts (your idea) | DONE | Atlas (project manager) |
| S00-P29 A map tree of the project's modules and wiring (your idea) | DONE | Rowan (architect) |

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | DONE | 29/29 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 4/5 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 6/6 done |
| S03 Requirements | 2026-11-02 → 2026-11-08 | 1 Foundation | DONE | 3/3 done |
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | DONE | 13/13 done |
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | DONE | 12/12 done |
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | IN PROGRESS | 8/13 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | DONE | 6/6 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 9/12 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | IN PROGRESS | 5/6 done |
| S10 Rule locking and model governance | 2027-01-25 → 2027-02-14 | 4 Orchestrator & risk | NOT STARTED | epic |
| S11 Orchestrator | 2027-02-08 → 2027-02-21 | 4 Orchestrator & risk | IN PROGRESS | 11/12 done |
| S12 Portfolio and independent risk | 2027-02-15 → 2027-02-28 | 4 Orchestrator & risk | DONE | 8/8 done |
| S18 Hardening and operations | 2027-03-29 → 2027-05-09 | 5 Prove it runs safely | IN PROGRESS | 4/11 done |
| S13 IBKR adapter (live account, read-only first) | 2027-02-22 → 2027-03-14 | 5 Prove it runs safely | IN PROGRESS | 5/13 done |
| S14 Reconciliation and recovery | 2027-03-08 → 2027-03-21 | 5 Prove it runs safely | IN PROGRESS | 0/9 done |
| S17 Paper trading on IBKR's paper account | 2027-03-22 → 2027-04-18 | 5 Prove it runs safely | NOT STARTED | 0/8 done |
| S16 Small-dollar live test (replaces shadow) | 2027-04-19 → 2027-06-27 | 5 Prove it runs safely | NOT STARTED | epic |
| S15 Operator dashboard | 2027-03-15 → 2027-03-28 | 5 Prove it runs safely | IN PROGRESS | 1/8 done |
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
