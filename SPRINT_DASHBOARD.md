# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-22) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-22:** S04-P11 done: your puzzle picture is on the dashboard's Development progress tab. Each sprint is a piece that fills in as its work finishes, and each stage shows its gates (all 'not passed' today). Juno passed it after two rounds of fixes. Please take a look and say if it is easy to read.
- **2026-10-22:** S04-P09 done: the order-safety design passed Juno's sixth and last check. Velocity's rules now never sell the same shares twice, even when IBKR's answer is unclear or a sell order Velocity did not place is working, and a stock is not left without a stop for days. Leftover small points wait in the S13 broker build.
- **2026-10-22:** S00-P24 done: the last small fixes to the team's checking tools; Juno passed it with nothing left to fix. No more follow-up packages for these tools: the team goes back to the real work (risk checks, the edge-test verdict, the order-safety design).

## Breakthroughs

Special findings, newest first, each in plain words first, then its evidence label, finding and source (5 of 6; see the board's 'Breakthroughs' card and `planning/backlog.json`).

- **2026-10-14** · Quinn · Skipping stocks with earnings coming up avoids most big earnings drops; it stays a safety rule, as its cost in profit is not clear yet. (PROVEN: Not buying when an expected earnings release reacts within the 20-session hold avoided 93% of the trades hit by a 10%+ earnings gap (2019-2026, broad universe); the cost is not settled, so the verdict is INCONCLUSIVE. Source: `docs/studies/VH06_VERDICT_READING_2026-10-15.md`)
- **2026-10-14** · Quinn · Four ideas that sound smart did not beat simply buying and holding, so Velocity keeps the simple entry and still needs a real edge. (PROVEN: In the one 2019-2026 test, none of four rules (uptrend filter, trailing exit, buying lower, market pause) beat buying at the next open and holding 20 sessions: two INCONCLUSIVE, two FAIL; the baseline itself trailed SPY. Source: `docs/studies/VH_VERDICT_READING_2026-10-14.md`)
- **2026-10-14** · Quinn · Leaving out stocks that later disappeared barely changes our baseline numbers, so this common backtest trap is small for us. (PROVEN: In our design, leaving out delisted stocks shifted the 20-session control's mean by only -0.046 percentage points a trade (400 sampled delisted stocks, 2019-2026): within about ±0.1 points, sign not established. It covers the control's mean, not a rule's excess over it. Source: `docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md:27-38`)
- **2026-10-14** · Quinn · IBKR counts trading volume in lots that changed size in 2025; we now convert them, so the liquidity filter picks the right stocks. (INFERRED: Since November 2025 a round lot depends on the stock's price (100, 40, 10 or 1 shares). Converted with the lot in force at each pull, IBKR's stored volume ran 1.04 to 2.69 times below Nasdaq's share count (each stock's median day, 48 stocks, 2026-09-14 to 10-12). That IBKR counts in these lots is inferred. Source: `docs/research/VOLUME_UNITS_2026-10-14.md:109`)
- **2026-10-12** · Rowan · Our own small backtest engine gives the same answers as a big professional one, and it caught a hidden cost bug in that one. (PROVEN: A 38-line home-built daily engine and NautilusTrader 1.231.0 gave identical results on a year of real bars for 4 stocks (159 fills, same commissions, same final cash). NautilusTrader's first run silently doubled the minimum commission on every trade: a thin opening tick split each order in two. Source: `docs/research/engine_spike/README.md:21-23,32`)

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- S04-P11 · Puzzle picture of build progress (your Inbox idea) (asked 2026-10-22)

## Project manager's report

- **Done:** 6 of 21 sprints · 83 of 111 planned packages
- **Activity** (finished steps in team.log): Nova 76 · Atlas 39 · Sage 9 · Quinn 27 · Rowan 26 · Kai 73 · Vera 24 · Juno 80 · Piper 9 · Finch 1 · Orion 2 · Iris 7 · Ari 13 · Ellis 4 · Remy 1
- **Blocked (2):** S00-P01 (Sage (researcher) + Operator): Needs a Claude session opened on the iMac (read-only); it cannot be done from the laptop or the cloud; S00-P05 (Sage (researcher)): Laptop part done; the iMac part needs a Claude session opened on the iMac
- **Waiting on you (1):** S04-P11 (asked 2026-10-22)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-10-22 · S04-P11: Took over the stale S04-P11 claim from wip/S04-P11; Kai fixed Juno's S1-S5 then R2-1 to R2-5; Juno: round 2 PASS WITH FIXES, closing check PASS. Closed DONE (merged), asked the operator if it is easy to read (needs_reply), planned S00-P25 (a gate DONE only with a recorded GO) for Atlas. Rebuilt the cloud .venv on Python 3.12. |
| 📅 Atlas | Project manager | 2026-10-22 · Board check: 0 cards differ, 0 waiting on the operator (BOARD_REPORT.md from 2026-10-21 10:42 UTC); queue: 16 ready cloud packages (>= 3), owners set; no PLAN NEEDED |
| 🔎 Sage | Researcher | 2026-10-14 · S08-P10: IBKR docs (Historical Volume Scaling, via search summary): historical volume in round lots while 'Send market data in lots for US stocks for dual-mode API clients' is on; shares when off. |
| 📊 Quinn | Quant | 2026-10-15 · S08-P09: Fixes: dated correction notes; docs/studies/VH06_VERDICT_READING_2026-10-15.md; ADR-019's VH-06 verdict section (PROPOSED window 21, unknown blocked, sell before for held names); S11-P03 task added. S08-P09 DONE. |
| 📐 Rowan | Architect | 2026-10-22 · S04-P09: R11-R14 (Juno round 5). R11: a sell order Velocity cannot match (FOREIGN_ORDER: a manual order, or Velocity's lost order) is subtracted from Invariant S (a) and every Velocity sell (nothing sent at 0; a larger working stop amended down, cancelled at 0); rule 2 (c) keeps a sell intent UNKNOWN while one is open; the guard's read lifts on no matchable sell (unmatched ones subtracted); escalation names it; re-read every risk.unprotected_alert_minutes and at reconciliation; Remy's pick (subtract or send nothing) an open item before S13; one §5.4 row, §5.3 FOREIGN_ORDER, ADR-018 rules 1, 3, 4, DATA_CONTRACTS §4-5. R12 settle period from the later of reconnect and the last Unknown send; R13 held must agree with today's executions before a guarded send and in rule 2 (c)'s position check (UNVERIFIED, S17); R14 TRIM clause aligned in (c) and two rows. tests/ 1150 passed, resources/ 291 |
| 🔧 Kai | Senior developer | 2026-10-22 · S04-P11: Juno's round 2 on wip/S04-P11: R2-1 one line in docs/TEAM.md beside the Definition of Done (a gate is DONE only when passed; a NO-GO stays BLOCKED with its blocked_reason and a signed verdict note), pinned in the gates test; R2-2 both real-backlog gate oracles use one helper, _gate_line (gate_name), and the headless one escapes with the page's _esc: Juno's GATE-J and GATE-H retitles pass (old head: 2 fail); R2-3 the apptest fixture imports only AppTest and the test body imports the UI kit under the guard: cold cache (caches purged, fresh PYTHONPYCACHEPREFIX) 1 passed alone and 30 for the file, the swapped-order control fails on pytest's .pyc, a planted import-time write is caught cold and warm with no file written (old head: not caught; a whole-file run still imports the kit unguarded through the ui fixture, Juno's stated limit); R2-4 build_progress.by_due shared by Next gates and each stage's gates (stage 5 G, I, H), with a known-answer test; R2-5 two comments now say added or renamed; 10 of 10 mutants caught on scratch clones (7 order and rule, 3 gate_name); code-review 7 findings: the oracle's order now comes from by_due and the R2-3 comment states its scope, 5 left (2 wrong or invalid-plan only, 3 beyond scope; a --check rule for DONE gates PROPOSED for Atlas); simplify: one shared test helper; tests/ 1163 passed, 1 skipped, 1 xfailed; test_dashboard 30; resources 291; roster 181; --check OK |
| 🧪 Vera | Tester | 2026-10-21 · S00-P23: Read Juno's own-file lines :45 and :49 (Kai built, Ari drafted): PASS; own Perl hasher 588/588 role pins, 303/303 config; roster tests 176 passed |
| ✅ Juno | Reviewer | 2026-10-22 · S04-P11: Closing check of S04-P11 (9b97a84..25f1b73): PASS, no must-fix. R2-1 to R2-5 fixed (PROVEN): R2-1 TEAM.md:167 gate rule pinned (K11-K13 caught), its reasons hold (board Done, team_queue DONE-only dependencies, S16 needs GATE-D), --check allows BLOCKED with a blocked_reason; R2-2 my two retitles: new head 30 passed, old head 2 failed; R2-3 a planted UI-kit write is caught alone, cold and warm, no file written (old head and import back in the fixture: passes, written; swapped fixture order errors; whole-file run is the stated limit); R2-4 stage 5 G, I, H = my own recount = guarded render, Next gates identical at both heads incl. no-date, same-day and DONE cases; R2-5 comments. Numbers 82/109, 5/21, legend 5/7/9/1; 0 writes and 0 connections in the warm run; own mutants 14 of 14 caught, 2 controls pass. P3 for the follow-up: CC-1 the line does not name who decides (Gate D and J: the operator), CC-2 the gate card has no 'Blocked because'. Agree with Kai's --check proposal for Atlas (a structured verdict, the operator's words for D and J, tests that fail without it). tests/ 1163 passed, 1 skipped, 1 xfailed; dashboard 30; resources 291; roster 181; --check OK |
| 📋 Piper | Board keeper | 2026-10-28 · S06-P02: Recorded the operator's two comments (S06-P02, phone number masked; Pouria Notes) verbatim; S06-P02 task added; S00-P26 planned for Ari; comments_read_through moved. |
| 📦 Finch | Code curator | 2026-10-12 · S12-P08: First job: read-only scout of V1 safety code (risk_engine, protections, release_startup_guard, order_manager, execution reconciliation, state fence, margin cleanup): no extraction (all coupled to BotState/CFG/KuCoin; Velocity's design covers it); 6 lessons, 3 new ones added to S12-P05. |
| 👔 Orion | CEO | 2026-10-21 · S00-P12: Chaired the 2026-W43 weekly review; top 3: (1) reopen the operator's channel (Piper; S00-P18, S00-P17, S00-P19); (2) reviews before builds (Juno; S12-P01, S12-P08, S04-P09); (3) Gate D on evidence (Quinn; S08-P07); keep one-shot verdict runs; change: a stale board report is a blocker |
| 📝 Iris | Secretary | 2026-10-22 · Minutes 2026-10-22: decisions: Nova resumes S00-P24 now; Kai's next is S11-P07, no new build before it; team-tool nits go to a parking list, not new packages (PROPOSED, Orion to confirm); actions: Quinn S08-P07; Rowan S06-P07; Ellis S06-P08; Remy S11-P08; Finch S12-P08; Sage hypotheses literature; Piper board report (local); skills step: no lesson edits today (role files are hash-pinned; the four W43 corrections still wait on their owners and Juno's re-pin) |
| 🤝 Ari | Agent Resources | 2026-10-22 · S00-P12: Activation: Sage -> sourced literature for Quinn's next pre-registered hypotheses (training, W43 #3); Quinn -> S08-P07 (Gate D trial count, DSR/PBO); Rowan -> S06-P07 must-fix; Piper -> refresh BOARD_REPORT.md at the next local session and check it for key-like text; Finch -> S12-P08 M1-M2; Ellis -> S06-P08 must-fix; Remy -> S11-P08 M1-M3 |
| 💹 Ellis | Financial analyst | 2026-10-14 · S11-P05: F1: page check of 7,622 filings (each filer's newest and oldest): 1,488 filers +240/300 min in every check, 2,378 on time, 0 mixed, 0 other; sec_time_shift table (scripts/sec_accept_check.py --apply); sec.true_acceptance and FundamentalsStore.release_times correct 79,455 of 212,319 earnings times; known_at unchanged (late is safe); the weekly view uses true times. |
| 🎯 Remy | Senior trader | 2026-10-12 · S11-P08: First job: trader's review of fills.py, costs.py and Leg/Proposal: 6 findings with owners (earnings gaps vs D18, $1 minimum commission = 46% of planned loss, half-tick/stop slippage, native TRAIL mismatch, MOO capacity, halts/corporate actions) and a PROPOSED playbook; measured earnings-session gaps on 21 names. |

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · IN PROGRESS · 20/26 done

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
| S00-P13 Team queue follow-ups from Juno's S00-P12 round 2 | DONE | Kai (senior developer) |
| S00-P14 Breakthrough notes (your Inbox idea) | DONE | Atlas (project manager) |
| S00-P15 Team queue follow-ups from Juno's S00-P13 review | DONE | Kai (senior developer) |
| S00-P16 Keep GitHub's automatic checks inside the free minutes | DONE | Kai (senior developer) |
| S00-P17 Breakthroughs in plain words (your comment) | REVIEW | Kai (senior developer) |
| S00-P18 Update the stored cloud routine (F2, local) | NOT STARTED | Nova (scrum master) |
| S00-P19 Juno's S00-P15 round-2 follow-ups (keys in board text, role-file pins) | DONE | Kai (senior developer) |
| S00-P20 Juno's S00-P19 follow-ups (account numbers and other secrets in board text) | DONE | Kai (senior developer) |
| S00-P21 Juno's S00-P20 follow-ups (hidden ids stay hidden; wording nits) | DONE | Kai (senior developer) |
| S00-P22 Juno's S00-P21 follow-ups (who checks Juno's own changes) | DONE | Kai (senior developer) |
| S00-P23 Juno's S00-P22 follow-ups (one answer on who re-pins; test the --pin command) | DONE | Kai (senior developer) |
| S00-P24 Juno's S00-P23 follow-ups (one answer for TEAM.md:44; the roster test's own advice) | DONE | Kai (senior developer) |
| S00-P25 A gate can only be DONE with a recorded GO (Juno's S04-P11 follow-up) | NOT STARTED | Atlas (project manager) |
| S00-P26 Team check-in (your Pouria Notes idea) | NOT STARTED | Ari (agent resources) |

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | IN PROGRESS | 20/26 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 4/5 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 6/6 done |
| S03 Requirements | 2026-11-02 → 2026-11-08 | 1 Foundation | DONE | 3/3 done |
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | DONE | 12/12 done |
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | DONE | 12/12 done |
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | IN PROGRESS | 2/9 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | DONE | 6/6 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 8/10 done |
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
