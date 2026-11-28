# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-11-25) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-11-27:** Cloud cycle: one more small follow-up on account-number masking is done and reviewed (risk's veto text). One left, the log filter, for before paper day. S08-P07's re-run still waits for the Mac. Nothing needs you.
- **2026-11-27:** Cloud cycle: the four small follow-ups on account-number masking are done (ids stay unique, request list masked, fail-closed test added). Juno passed them. Two small follow-ups are queued for before paper day. Nothing needs you.
- **2026-11-27:** Cloud cycle: account-shaped text in decision records is now masked, and two leftover test gaps in the entry rules are closed. Juno passed it with 4 small follow-ups (now a task). Nothing needs you.

## Breakthroughs

Special findings, newest first, each with its evidence label and plain meaning first, then the finding and source (5 of 6; see the board's 'Breakthroughs' card and `planning/backlog.json`).

- **2026-10-15** · Quinn · PROVEN: Not buying a stock whose earnings fall inside its 4-week hold avoids most big earnings drops; today's 2-week rule catches about half. Cost: not clear yet. (Not buying when an expected earnings release reacts within the 20-session hold cut the earnings-hit rate (a 10%+ down gap at an earnings reaction) by 93% (2019-2026, broad universe); the cost, -15.4 bp, falls between the 10 and 30 bp bars, so the verdict is INCONCLUSIVE. Source: `docs/studies/VH06_VERDICT_READING_2026-10-15.md`)
- **2026-10-14** · Quinn · PROVEN: Four ideas that sound smart were not shown to beat simply buying and holding each pick; the simple entry stays the plan, and Velocity still needs a real edge. (In the one 2019-2026 test, none of four rules (uptrend filter, trailing exit, buying lower, market pause) beat buying at the next open and holding 20 sessions: two INCONCLUSIVE, two FAIL; the baseline itself trailed SPY. Source: `docs/studies/VH_VERDICT_READING_2026-10-14.md`)
- **2026-10-14** · Quinn · PROVEN: Leaving out stocks that later disappeared barely moves our baseline's average; whether it flatters a rule's edge is not measured yet. (In our design, leaving out delisted stocks shifted the 20-session control's mean by only -0.046 percentage points a trade (400 sampled delisted stocks, 2019-2026): within about ±0.1 points, sign not established. It covers the control's mean, not a rule's excess over it. Source: `docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md:27-38`)
- **2026-10-14** · Quinn · INFERRED: IBKR seems to count volume in round lots whose size changed in 2025; we convert it, and the liquidity filter now errs on the safe side. (Since November 2025 a round lot depends on the stock's price (100, 40, 10 or 1 shares). Converted with the lot in force at each pull, IBKR's stored volume ran 1.04 to 2.69 times below Nasdaq's share count (each stock's median day, 48 stocks, 2026-09-14 to 10-12). That IBKR counts in these lots is inferred. Source: `docs/research/VOLUME_UNITS_2026-10-14.md:109`)
- **2026-10-12** · Rowan · PROVEN: Our own small backtest engine matched a big professional one to the cent on a 4-stock test, and the comparison exposed a hidden double fee in its setup. (A 38-line home-built daily engine and NautilusTrader 1.231.0 gave identical results on a year of real bars for 4 stocks (159 fills, same commissions, same final cash). NautilusTrader's first run silently doubled the minimum commission on every trade: a thin opening tick split each order in two. Source: `docs/research/engine_spike/README.md:21-23,32`)

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- S08-P06 · Study VH-05: does SI2601 pick better stocks? (start) (asked 2026-11-19)

## Project manager's report

- **Done:** 7 of 21 sprints · 111 of 167 planned packages
- **Activity** (finished steps in team.log): Nova 220 · Atlas 56 · Sage 10 · Quinn 45 · Rowan 48 · Kai 123 · Vera 25 · Juno 168 · Piper 15 · Finch 2 · Orion 3 · Iris 31 · Ari 37 · Ellis 9 · Remy 9
- **Blocked (1):** S06-P12 (Kai (senior developer) + Quinn (thinker) + Operator): The SHA-256 match needs a Drive listing with checksums from a local tool (the AI's Drive connector gives none); the next re-run needs prices after 2026-10-09 (IBKR Gateway; see the S08-P06 question)
- **Waiting on you (1):** S08-P06 (asked 2026-11-19)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-11-28 · S00-P11: Stand-up: yesterday S11-P03 rounds 9-10 closed and merged; today pick next ready package; blockers S06-P12 (Mac, Drive checksums) and S08-P06 (operator answer). Blocker meeting: S06-P12 owner Kai, next step a local Drive checksum listing; S08-P06 stays on 'Your decisions', Quinn works around it; WIP over limit for Quinn (7) and Remy (2) noted, no new claims for them beyond one at a time. |
| 📅 Atlas | Project manager | 2026-11-26 · S11-P12: Board check: 18 cloud packages ready with owners (target 3); board and backlog match; Quinn WIP 7 flagged, S11-P03 and S09-P04 to be offered to Rowan and Ellis next cycle |
| 🔎 Sage | Researcher | 2026-10-28 · S00-P01: Host and runtime sections of PROJECT_MAP.md from the operator's paste: never sleeps; autorestart 0 (D9 asks restart after power loss: asked on D9); Python on *:8501; no cron; no old-bot job in the operator's account. macOS/CPU/RAM/disk missing (paste cut): S18 item. S00-P01 and S00-P05 DONE. |
| 📊 Quinn | Quant | 2026-11-20 · S13-P02: Confirmed tolerances, 1.5, R3-2 fallback (sharpened), P2-1, P2-5 (+Change 2); count design D3 pre-registered, SHA-256 767a653567d611eeb25d4ca1b6d69f11521bc3e1599d9757173c740fe427246a |
| 📐 Rowan | Architect | 2026-11-25 · S11-P12: DE3-2 (b) design round-1 fixes (Juno PASS WITH FIXES): P2-1 HOLD path ends at the plan's time limit, plan in snapshot; P2-2 splits stated in basis plus a routed task; P2-3 snapshot never raises, WorkingOrder.level defaults None, K2 test; P3-1..P3-4, P3-6..P3-8; P3-5 to Quinn (§5); dated Changes §9; new known answers 0.007970 and -0.051970 |
| 🔧 Kai | Senior developer | 2026-11-27 · S11-P03: R8-1 to R8-4 closed (5dee486): masked ids unique via unmatched_id, runner checks the recorded id, collision report keyed by run_id+sha256, request-list reason masked, fail-closed test; 3,540 velocity tests pass. |
| 🧪 Vera | Tester | 2026-11-07 · S08-P06: Added tests killing mutants N12, N16, N17 (3f1007e). |
| ✅ Juno | Reviewer | 2026-11-28 · S14-P09: Review round 1 of b01c63b (the kill command tool, R3-P3-1..4, P3-8): PASS WITH FIXES, no P0/P1. Tool never reaches IBKR or the network (audit hook), says recorded only after a fresh read, exit codes as documented; R3-P3-1..4 closed with tests; P3-8 guard right and tested at the Risk level. Six P2s: runbook says FLATTEN sells 'at the next open' and skips the resting stop in a hand sale (P2-1); a kill after the close reaches a resting GTC entry only after the opening auction, no pre-open cancel task (P2-2); restoring an older copy loosens the total halt (P2-3, probe); a wrong-venue per-stock kill is recorded and does nothing (P2-4, probe); release runs for anyone as 'operator' (P2-5); P3-4 ledger record, halt_path wiring and the S13 reader contract have no task, PendingCancel unpinned (P2-6). 21 mutants: 17 caught, 1 equivalent, 3 survive. Suites 3,972 passed, 13 skipped, 1 known failure. docs/reviews/S14-P09_REVIEW_2026-11-28.md |
| 📋 Piper | Board keeper | 2026-11-04 · S00-P28: Recorded the operator's Inbox idea (model choice to make the weekly budget last) and their chat words as S00-P28 (Atlas). Cloud stalled 10-29 18:00 to 11-04 05:00 UTC on the weekly limit (run log: rate_limit rejected seven_day). |
| 📦 Finch | Code curator | 2026-11-14 · S12-P08: closed Juno's review: exit_accounting row and ed25d9b4 reference copy, M2 and S4 wordings, S5 design note, spot-check of V1 citations at ed25d9b4 |
| 👔 Orion | CEO | 2026-11-05 · S00-P28: CEO check of the effort table (operator: "double check the work with the ceo"): ACCEPT WITH CHANGES, four lines (pre-registrations under the floor, Piper steps up for the operator's words, Juno checks money-path fix diffs, the budget lever never cuts a step-up job); all applied. |
| 📝 Iris | Secretary | 2026-11-28 · S00-P11: Minutes: decisions none new; action items: Nova claims S08-P07 (cloud); Kai S06-P12 Drive checksum on the Mac; Atlas keeps 3+ packages ready (18 cloud-ready now); operator S08-P06 answer still open. |
| 🤝 Ari | Agent Resources | 2026-11-28 · S00-P12: Activation check: 9 idle. Quinn gets S08-P07 this cycle; Rowan S14-P09 design next; Vera S15-P01 test task; Remy S11-P08 review; Sage S13-P06; Piper, Finch, Orion, Ellis have no ready package (Orion waits for the weekly review, Piper/Finch/Ellis wait for new packages from Atlas). No role-file lessons added today (no new evidence). |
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
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | IN PROGRESS | 8/12 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | DONE | 6/6 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 9/12 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | IN PROGRESS | 5/6 done |
| S10 Rule locking and model governance | 2027-01-25 → 2027-02-14 | 4 Orchestrator & risk | NOT STARTED | epic |
| S11 Orchestrator | 2027-02-08 → 2027-02-21 | 4 Orchestrator & risk | IN PROGRESS | 8/12 done |
| S12 Portfolio and independent risk | 2027-02-15 → 2027-02-28 | 4 Orchestrator & risk | IN PROGRESS | 6/8 done |
| S13 IBKR adapter (live account, read-only first) | 2027-02-22 → 2027-03-14 | 5 Prove it runs safely | IN PROGRESS | 2/12 done |
| S14 Reconciliation and recovery | 2027-03-08 → 2027-03-21 | 5 Prove it runs safely | NOT STARTED | 0/9 done |
| S15 Operator dashboard | 2027-03-15 → 2027-03-28 | 5 Prove it runs safely | NOT STARTED | 0/8 done |
| S17 Paper trading on IBKR's paper account | 2027-03-22 → 2027-04-18 | 5 Prove it runs safely | NOT STARTED | 0/8 done |
| S16 Small-dollar live test (replaces shadow) | 2027-04-19 → 2027-06-27 | 5 Prove it runs safely | NOT STARTED | epic |
| S18 Hardening and operations | 2027-03-29 → 2027-05-09 | 5 Prove it runs safely | NOT STARTED | 0/9 done |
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
