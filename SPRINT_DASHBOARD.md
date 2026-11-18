# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-11-18) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-11-18:** The cloud is back to every 3 hours (the push-till-Tuesday window ended). Your price rebuild finished: 5,362 of 5,495 stocks. 110 stocks IBKR no longer recognises are more than the study's safety limit, so the team needs two short re-checks from you (S08-P06 card) before the SI2601 study can report.
- **2026-11-16:** Today: the loss halts and kill switch (S12-P05) passed Juno's third check and are merged to main. Five small follow-ups went to the kill-command package. Not run on real money or the broker. No decisions needed.
- **2026-11-16:** Today: Juno's last check of the VH-05 runner fix passed (no must-fix items). Three small notes were added as tasks for a Mac session. The study still has not run on real prices. No orders, no decisions needed.

## Breakthroughs

Special findings, newest first, each with its evidence label and plain meaning first, then the finding and source (5 of 6; see the board's 'Breakthroughs' card and `planning/backlog.json`).

- **2026-10-15** · Quinn · PROVEN: Not buying a stock whose earnings fall inside its 4-week hold avoids most big earnings drops; today's 2-week rule catches about half. Cost: not clear yet. (Not buying when an expected earnings release reacts within the 20-session hold cut the earnings-hit rate (a 10%+ down gap at an earnings reaction) by 93% (2019-2026, broad universe); the cost, -15.4 bp, falls between the 10 and 30 bp bars, so the verdict is INCONCLUSIVE. Source: `docs/studies/VH06_VERDICT_READING_2026-10-15.md`)
- **2026-10-14** · Quinn · PROVEN: Four ideas that sound smart were not shown to beat simply buying and holding each pick; the simple entry stays the plan, and Velocity still needs a real edge. (In the one 2019-2026 test, none of four rules (uptrend filter, trailing exit, buying lower, market pause) beat buying at the next open and holding 20 sessions: two INCONCLUSIVE, two FAIL; the baseline itself trailed SPY. Source: `docs/studies/VH_VERDICT_READING_2026-10-14.md`)
- **2026-10-14** · Quinn · PROVEN: Leaving out stocks that later disappeared barely moves our baseline's average; whether it flatters a rule's edge is not measured yet. (In our design, leaving out delisted stocks shifted the 20-session control's mean by only -0.046 percentage points a trade (400 sampled delisted stocks, 2019-2026): within about ±0.1 points, sign not established. It covers the control's mean, not a rule's excess over it. Source: `docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md:27-38`)
- **2026-10-14** · Quinn · INFERRED: IBKR seems to count volume in round lots whose size changed in 2025; we convert it, and the liquidity filter now errs on the safe side. (Since November 2025 a round lot depends on the stock's price (100, 40, 10 or 1 shares). Converted with the lot in force at each pull, IBKR's stored volume ran 1.04 to 2.69 times below Nasdaq's share count (each stock's median day, 48 stocks, 2026-09-14 to 10-12). That IBKR counts in these lots is inferred. Source: `docs/research/VOLUME_UNITS_2026-10-14.md:109`)
- **2026-10-12** · Rowan · PROVEN: Our own small backtest engine matched a big professional one to the cent on a 4-stock test, and the comparison exposed a hidden double fee in its setup. (A 38-line home-built daily engine and NautilusTrader 1.231.0 gave identical results on a year of real bars for 4 stocks (159 fills, same commissions, same final cash). NautilusTrader's first run silently doubled the minimum commission on every trade: a thin opening tick split each order in two. Source: `docs/research/engine_spike/README.md:21-23,32`)

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- S08-P06 · Study VH-05: does SI2601 pick better stocks? (start) (asked 2026-11-18)

## Project manager's report

- **Done:** 7 of 21 sprints · 107 of 165 planned packages
- **Activity** (finished steps in team.log): Nova 181 · Atlas 55 · Sage 10 · Quinn 40 · Rowan 39 · Kai 105 · Vera 25 · Juno 142 · Piper 15 · Finch 2 · Orion 3 · Iris 23 · Ari 29 · Ellis 9 · Remy 6
- **Blocked (1):** S06-P12 (Kai (senior developer) + Quinn (thinker) + Operator): The SHA-256 match needs a Drive listing with checksums from a local tool (the AI's Drive connector gives none); the next re-run needs prices after 2026-10-09 (IBKR Gateway; see the S08-P06 question)
- **Waiting on you (1):** S08-P06 (asked 2026-11-18)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-11-18 · S08-P06: Local: routine back to 40 */3 (05:43 UTC). Rebuild coverage counted (5,362/5,495; 110 unknown_contract, 23 empty; cap 67 today, 110 on 2026-12-12; longest refused run 2); tasks 4 and 10 ticked; operator asked for two loader passes a day apart; Quinn task added |
| 📅 Atlas | Project manager | 2026-11-16 · S00-P11: 19 packages ready for cloud, 2 for local; at least 3 have owners. No PLAN NEEDED |
| 🔎 Sage | Researcher | 2026-10-28 · S00-P01: Host and runtime sections of PROJECT_MAP.md from the operator's paste: never sleeps; autorestart 0 (D9 asks restart after power loss: asked on D9); Python on *:8501; no cron; no old-bot job in the operator's account. macOS/CPU/RAM/disk missing (paste cut): S18 item. S00-P01 and S00-P05 DONE. |
| 📊 Quinn | Quant | 2026-11-16 · S08-P06: VH-05 runner R6-1..R6-3: 10-in-a-row stop also inside each exchange's and each type's stocks (file order), refusals by exchange/type and longest stretch in the report, clear half-loaded message with no universe bar; prereg Changes #6, SHA-256 a760e7c3 (previous a5173429); R6-2 test added; two local tasks (cap margin, second loader pass); runner tests 103; 9 of 9 targeted mutants killed; PROPOSED until Juno round 7 |
| 📐 Rowan | Architect | 2026-11-12 · S11-P09: Juno round 2 P3s: K1 approval mode = run mode, K2 EventMistimed (CLOSE before close, OPEN before open), K3 two S13 tasks (decision writer + J7 scan; MOO after the auction); 2 of 2 mutants killed; still in REVIEW. |
| 🔧 Kai | Senior developer | 2026-11-16 · S12-P05: Juno round 2 fixes: R2-P2-1 (the loss halt's cancel at its own CLOSE event, live-path test), R2-P2-3 (kill and the operator's release raise NOT recorded), R2-P3-1 (no release before the session in progress at its time), R2-P3-2/3 tests, R2-P3-4 docstrings, R2-P3-5 ARCHITECTURE §3.2, R2-P3-7; 8 of 8 mutants caught; R2-P2-2 routed to S13-P03, S13-P10, S12-P06, S14-P03, S18-P06, new S14-P09 and S08-P12 |
| 🧪 Vera | Tester | 2026-11-07 · S08-P06: Added tests killing mutants N12, N16, N17 (3f1007e). |
| ✅ Juno | Reviewer | 2026-11-16 · S12-P05: Review round 3 (diff check of f6b4290): PASS. R2-P2-1, R2-P2-3, R2-P3-1..R2-P3-7 fixed and pinned (10 of 11 mutants caught; probes re-run); R2-P2-2 routing in the backlog with owners. 5 new P3s for S14-P09 and the backlog (restart drops a file with one refused release; trip(OPERATOR_KILL) skips NOT recorded; a raised release's advice and later write; one untested branch; S13-P03 depends). tests 3,222 passed, 12 skipped; resources 292 passed, 1 skipped; --check OK |
| 📋 Piper | Board keeper | 2026-11-04 · S00-P28: Recorded the operator's Inbox idea (model choice to make the weekly budget last) and their chat words as S00-P28 (Atlas). Cloud stalled 10-29 18:00 to 11-04 05:00 UTC on the weekly limit (run log: rate_limit rejected seven_day). |
| 📦 Finch | Code curator | 2026-11-14 · S12-P08: closed Juno's review: exit_accounting row and ed25d9b4 reference copy, M2 and S4 wordings, S5 design note, spot-check of V1 citations at ed25d9b4 |
| 👔 Orion | CEO | 2026-11-05 · S00-P28: CEO check of the effort table (operator: "double check the work with the ceo"): ACCEPT WITH CHANGES, four lines (pre-registrations under the floor, Piper steps up for the operator's words, Juno checks money-path fix diffs, the budget lever never cuts a step-up job); all applied. |
| 📝 Iris | Secretary | 2026-11-18 · S00-P11: Decisions: take S11-P07 over from stale claim; keep at least 3 packages ready (21 ready now). Actions: Kai S11-P07 (today); Quinn trim WIP (next cycle); Ari re-check idle list tomorrow. Skills update skipped: no new evidence-based lessons today |
| 🤝 Ari | Agent Resources | 2026-11-18 · S00-P12: Assignments: Sage S13-P05, Rowan S13-P02, Vera S15-P01, Remy S11-P08 as next cloud packages; Piper, Finch, Orion, Ellis no ready package: training tasks (read ADR-016..018, DATA_CONTRACTS) until Atlas plans more |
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
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 9/12 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | IN PROGRESS | 5/6 done |
| S10 Rule locking and model governance | 2027-01-25 → 2027-02-14 | 4 Orchestrator & risk | NOT STARTED | epic |
| S11 Orchestrator | 2027-02-08 → 2027-02-21 | 4 Orchestrator & risk | IN PROGRESS | 7/11 done |
| S12 Portfolio and independent risk | 2027-02-15 → 2027-02-28 | 4 Orchestrator & risk | IN PROGRESS | 5/8 done |
| S13 IBKR adapter (live account, read-only first) | 2027-02-22 → 2027-03-14 | 5 Prove it runs safely | IN PROGRESS | 1/12 done |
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
