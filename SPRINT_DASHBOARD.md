# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-11-15) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-11-15:** Back at work after the 5-hour usage cap (it paused everything from about 8:30 pm to 12:40 am). The cloud took over the loss halts (S12-P05); Kai continues the IBKR read/order split (S13-P04) on your Mac.
- **2026-11-15:** Atlas split the IBKR connection work (the road to paper trading) into 12 packages; three can start now in the cloud. The review of the old bot's safety code is done. Kai is still building the loss halts.
- **2026-11-15:** Your Mac is working beside the cloud now: Finch closed the review of the old bot's safety code (Juno is checking it), and Kai is building the loss halts and kill switch. The cloud runs every hour.

## Breakthroughs

Special findings, newest first, each with its evidence label and plain meaning first, then the finding and source (5 of 6; see the board's 'Breakthroughs' card and `planning/backlog.json`).

- **2026-10-15** · Quinn · PROVEN: Not buying a stock whose earnings fall inside its 4-week hold avoids most big earnings drops; today's 2-week rule catches about half. Cost: not clear yet. (Not buying when an expected earnings release reacts within the 20-session hold cut the earnings-hit rate (a 10%+ down gap at an earnings reaction) by 93% (2019-2026, broad universe); the cost, -15.4 bp, falls between the 10 and 30 bp bars, so the verdict is INCONCLUSIVE. Source: `docs/studies/VH06_VERDICT_READING_2026-10-15.md`)
- **2026-10-14** · Quinn · PROVEN: Four ideas that sound smart were not shown to beat simply buying and holding each pick; the simple entry stays the plan, and Velocity still needs a real edge. (In the one 2019-2026 test, none of four rules (uptrend filter, trailing exit, buying lower, market pause) beat buying at the next open and holding 20 sessions: two INCONCLUSIVE, two FAIL; the baseline itself trailed SPY. Source: `docs/studies/VH_VERDICT_READING_2026-10-14.md`)
- **2026-10-14** · Quinn · PROVEN: Leaving out stocks that later disappeared barely moves our baseline's average; whether it flatters a rule's edge is not measured yet. (In our design, leaving out delisted stocks shifted the 20-session control's mean by only -0.046 percentage points a trade (400 sampled delisted stocks, 2019-2026): within about ±0.1 points, sign not established. It covers the control's mean, not a rule's excess over it. Source: `docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md:27-38`)
- **2026-10-14** · Quinn · INFERRED: IBKR seems to count volume in round lots whose size changed in 2025; we convert it, and the liquidity filter now errs on the safe side. (Since November 2025 a round lot depends on the stock's price (100, 40, 10 or 1 shares). Converted with the lot in force at each pull, IBKR's stored volume ran 1.04 to 2.69 times below Nasdaq's share count (each stock's median day, 48 stocks, 2026-09-14 to 10-12). That IBKR counts in these lots is inferred. Source: `docs/research/VOLUME_UNITS_2026-10-14.md:109`)
- **2026-10-12** · Rowan · PROVEN: Our own small backtest engine matched a big professional one to the cent on a 4-stock test, and the comparison exposed a hidden double fee in its setup. (A 38-line home-built daily engine and NautilusTrader 1.231.0 gave identical results on a year of real bars for 4 stocks (159 fills, same commissions, same final cash). NautilusTrader's first run silently doubled the minimum commission on every trade: a thin opening tick split each order in two. Source: `docs/research/engine_spike/README.md:21-23,32`)

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- Gate D: GO / NO-GO, does the logic beat simple controls? (asked 2026-11-13)
- S08-P06 · Study VH-05: does SI2601 pick better stocks? (start) (asked 2026-11-15)

## Project manager's report

- **Done:** 7 of 21 sprints · 105 of 130 planned packages
- **Activity** (finished steps in team.log): Nova 170 · Atlas 53 · Sage 10 · Quinn 35 · Rowan 39 · Kai 103 · Vera 25 · Juno 136 · Piper 15 · Finch 2 · Orion 3 · Iris 21 · Ari 27 · Ellis 9 · Remy 6
- **Blocked (1):** S06-P12 (Kai (senior developer) + Quinn (thinker) + Operator): The SHA-256 match needs a Drive listing with checksums from a local tool (the AI's Drive connector gives none); the next re-run needs prices after 2026-10-09 (IBKR Gateway; see the S08-P06 question)
- **Waiting on you (2):** S08-P06 (asked 2026-11-15), GATE-D (asked 2026-11-13)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-11-15 · S12-P05: Local: both local Kai runs stopped at the 5-hour limit; the stale S12-P05 claim was taken by the cloud at 07:42Z; the local draft saved as wip/S12-P05-local (the commit hook also pushed it to wip/S12-P05; deleting that ref was refused by the permission check); S13-P04 re-claimed and Kai resumed. |
| 📅 Atlas | Project manager | 2026-11-15 · S13: Split S13 (IBKR adapter) into 12 packages, S13-P02 to S13-P13, every epic item placed once word for word; F13 is S13-P11's acceptance, ordered after the S13 builds and S14's reconciliation code (Juno's nit 12, N4); P02-P04 ready for the cloud, P12 for a local cycle. |
| 🔎 Sage | Researcher | 2026-10-28 · S00-P01: Host and runtime sections of PROJECT_MAP.md from the operator's paste: never sleeps; autorestart 0 (D9 asks restart after power loss: asked on D9); Python on *:8501; no cron; no old-bot job in the operator's account. macOS/CPU/RAM/disk missing (paste cut): S18 item. S00-P01 and S00-P05 DONE. |
| 📊 Quinn | Quant | 2026-11-12 · S08-P07: Juno's round-1 fixes: cost envelope scanned per cent (1.12-2.60 points, $75.01 under the $1 floor); D18 planned-loss sizing table through the risk engine's rule ($40-$90 on a $10 stock at 3-8% stops); §5.4 dated entry (sized population, primary reading, §7's reading, PBO matrix); rounding ±0.07 (DSR 0.516-0.571); F1 attribution; 'All' row; verdict files pinned by SHA-256; mutants listed; GATE-D question restated with labels (needs_reply); new report SHA-256 in a new note; 96 tests. |
| 📐 Rowan | Architect | 2026-11-12 · S11-P09: Juno round 2 P3s: K1 approval mode = run mode, K2 EventMistimed (CLOSE before close, OPEN before open), K3 two S13 tasks (decision writer + J7 scan; MOO after the auction); 2 of 2 mutants killed; still in REVIEW. |
| 🔧 Kai | Senior developer | 2026-11-15 · S13-P04: Local, Opus xhigh: IbkrReader/IbkrWriter (ibkr.py), BrokerReader Protocol and records, wiring.broker_for per mode, loopback refusal, import test, FakeReader, Flex ExecutionHistory, lazy ib_async (ADR-015 4a PROPOSED); 7 self-review defects fixed; 21 mutants killed; pushed wip/S13-P04 with --force-with-lease after a rebase (rule breach). |
| 🧪 Vera | Tester | 2026-11-07 · S08-P06: Added tests killing mutants N12, N16, N17 (3f1007e). |
| ✅ Juno | Reviewer | 2026-11-15 · S12-P08: Local round 2 (Sonnet high), V1 read only at ed25d9b4: both Finch corrections verified; reference copy byte-identical (cmp), no secrets; resources 293; PASS WITH FIXES (P2-1 S13 routing, P2-2 S5 three lines, P3 loss-streak, nits). |
| 📋 Piper | Board keeper | 2026-11-04 · S00-P28: Recorded the operator's Inbox idea (model choice to make the weekly budget last) and their chat words as S00-P28 (Atlas). Cloud stalled 10-29 18:00 to 11-04 05:00 UTC on the weekly limit (run log: rate_limit rejected seven_day). |
| 📦 Finch | Code curator | 2026-11-14 · S12-P08: closed Juno's review: exit_accounting row and ed25d9b4 reference copy, M2 and S4 wordings, S5 design note, spot-check of V1 citations at ed25d9b4 |
| 👔 Orion | CEO | 2026-11-05 · S00-P28: CEO check of the effort table (operator: "double check the work with the ceo"): ACCEPT WITH CHANGES, four lines (pre-registrations under the floor, Piper steps up for the operator's words, Juno checks money-path fix diffs, the budget lever never cuts a step-up job); all applied. |
| 📝 Iris | Secretary | 2026-11-15 · Minutes: decisions: finish stale S11-P07 first, keep 3+ packages ready; action items: Nova claims S11-P07 (today), Atlas re-spreads Quinn's packages (next planning), Kai/Quinn S06-P12 waits on the operator's local Drive listing. |
| 🤝 Ari | Agent Resources | 2026-11-15 · Activation check: 11 idle; ready work: Kai S11-P07 or S12-P06, Rowan S12-P05, Finch S12-P08, Remy S11-P08, Quinn four packages (over WIP, take one at a time); Atlas, Sage, Vera, Piper, Orion, Ellis have none ready and get training tasks tied to coming work; skills update skipped (nobody worked in the last day). |
| 💹 Ellis | Financial analyst | 2026-11-12 · S06-P08: Local Mac run of check_report_numbers.py (--runs, then without): 11 reports, numbers unchanged since 10-12; 36 language rows classified by hand; 3 store queries (0 two-class rows; PACB full-year revenue under a third tag; UMAC equity tag and accession); METX/RKV Canadian-only; 3 PROPOSED hypotheses to Quinn. New dated note; no code changed. |
| 🎯 Remy | Senior trader | 2026-11-12 · S11-P08: Re-checked my should-fix parts (S1, S2, S5, S6, S7): already in the trader review's 2026-11-10 addenda, no new edit; S3, S4, S8 stay with Rowan, Kai, Vera and Atlas. |

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · DONE · 28/28 done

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

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | DONE | 28/28 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 4/5 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 6/6 done |
| S03 Requirements | 2026-11-02 → 2026-11-08 | 1 Foundation | DONE | 3/3 done |
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | DONE | 13/13 done |
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | DONE | 12/12 done |
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | IN PROGRESS | 8/12 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | DONE | 6/6 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 9/11 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | IN PROGRESS | 5/6 done |
| S10 Rule locking and model governance | 2027-01-25 → 2027-02-14 | 4 Orchestrator & risk | NOT STARTED | epic |
| S11 Orchestrator | 2027-02-08 → 2027-02-21 | 4 Orchestrator & risk | IN PROGRESS | 7/11 done |
| S12 Portfolio and independent risk | 2027-02-15 → 2027-02-28 | 4 Orchestrator & risk | IN PROGRESS | 4/8 done |
| S13 IBKR adapter (live account, read-only first) | 2027-02-22 → 2027-03-14 | 5 Prove it runs safely | IN PROGRESS | 0/12 done |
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
