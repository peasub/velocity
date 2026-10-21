# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-15) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-21:** No work ran Oct 16-20; we don't know why. GitHub still refuses our automatic jobs (a billing problem), so we cannot see your Trello comments after Oct 14. Please open one Claude session on your Mac this week. This week: finish checks, then the safety limits.
- **2026-10-15:** Juno checked Remy's trading-desk review (S11-P08). The cost numbers are right, but the draft playbook could buy at the open with no price limit, so a jump at the open could break the $150 and $5 test limits. Remy revises it; nothing trades yet.
- **2026-10-15:** Juno checked Kai's fixes to the decision record (S11-P07). A cut-off or emptied record now refuses to open, but a few checks are weaker than claimed, and each order must be tied to its exact risk approval before paper orders start. Kai fixes these; nothing trades yet.

## Breakthroughs

Special findings, newest first, each in plain words first, then its evidence label, finding and source (5 of 6; see the board's 'Breakthroughs' card and `planning/backlog.json`).

- **2026-10-14** · Quinn · Skipping stocks with earnings coming up avoids most big earnings drops; it stays a safety rule, as its cost in profit is not clear yet. (PROVEN: Not buying when an expected earnings release reacts within the 20-session hold avoided 93% of the trades hit by a 10%+ earnings gap (2019-2026, broad universe); the cost is not settled, so the verdict is INCONCLUSIVE. Source: `docs/studies/VH06_VERDICT_READING_2026-10-15.md`)
- **2026-10-14** · Quinn · Four ideas that sound smart did not beat simply buying and holding, so Velocity keeps the simple entry and still needs a real edge. (PROVEN: In the one 2019-2026 test, none of four rules (uptrend filter, trailing exit, buying lower, market pause) beat buying at the next open and holding 20 sessions: two INCONCLUSIVE, two FAIL; the baseline itself trailed SPY. Source: `docs/studies/VH_VERDICT_READING_2026-10-14.md`)
- **2026-10-14** · Quinn · Leaving out stocks that later disappeared barely changes our baseline numbers, so this common backtest trap is small for us. (PROVEN: In our design, leaving out delisted stocks shifted the 20-session control's mean by only -0.046 percentage points a trade (400 sampled delisted stocks, 2019-2026): within about ±0.1 points, sign not established. It covers the control's mean, not a rule's excess over it. Source: `docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md:27-38`)
- **2026-10-14** · Quinn · IBKR counts trading volume in lots that changed size in 2025; we now convert them, so the liquidity filter picks the right stocks. (INFERRED: Since November 2025 a round lot depends on the stock's price (100, 40, 10 or 1 shares). Converted with the lot in force at each pull, IBKR's stored volume ran 1.04 to 2.69 times below Nasdaq's share count (each stock's median day, 48 stocks, 2026-09-14 to 10-12). That IBKR counts in these lots is inferred. Source: `docs/research/VOLUME_UNITS_2026-10-14.md:109`)
- **2026-10-12** · Rowan · Our own small backtest engine gives the same answers as a big professional one, and it caught a hidden cost bug in that one. (PROVEN: A 38-line home-built daily engine and NautilusTrader 1.231.0 gave identical results on a year of real bars for 4 stocks (159 fills, same commissions, same final cash). NautilusTrader's first run silently doubled the minimum commission on every trade: a thin opening tick split each order in two. Source: `docs/research/engine_spike/README.md:21-23,32`)

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- S06-P02 · File-based ResearchProvider (asked 2026-10-15)

## Project manager's report

- **Done:** 5 of 21 sprints · 75 of 104 planned packages
- **Activity** (finished steps in team.log): Nova 61 · Atlas 32 · Sage 9 · Quinn 27 · Rowan 24 · Kai 63 · Vera 23 · Juno 66 · Piper 8 · Finch 1 · Orion 2 · Iris 6 · Ari 9 · Ellis 4 · Remy 1
- **Blocked (2):** S00-P01 (Sage (researcher) + Operator): Needs a Claude session opened on the iMac (read-only); it cannot be done from the laptop or the cloud; S00-P05 (Sage (researcher)): Laptop part done; the iMac part needs a Claude session opened on the iMac
- **Waiting on you (1):** S06-P02 (asked 2026-10-15)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-10-21 · S00-P11: Blocker meeting: review queue 4 > 3 -> Juno, oldest first (S12-P01 this cycle, then S12-P08, S04-P09, S00-P17 local); stale claims S12-P01 and S04-P09 -> taken over/released by Nova this cycle; S00-P01/S00-P05 -> Sage, next step an iMac session (operator-run, local); S06-P02 -> Kai, keep on 'Your decisions', work around; Kai over WIP (5) -> finish S11-P07 fixes before new builds; Rowan over WIP (2) -> S04-P09 waits on Juno, Rowan takes S06-P07. 5 whys on the 6-day gap: no cycle commits -> routine did not run or died before committing -> cause not visible from the repo (usage limit or routine paused); next step: Nova flags it in the session note |
| 📅 Atlas | Project manager | 2026-10-21 · Board check: 0 cards differ (BOARD_REPORT.md dated 2026-10-14; stale, board-report Action not committing since); queue: 6 ready cloud packages (>= 3), owners set; no PLAN NEEDED |
| 🔎 Sage | Researcher | 2026-10-14 · S08-P10: IBKR docs (Historical Volume Scaling, via search summary): historical volume in round lots while 'Send market data in lots for US stocks for dual-mode API clients' is on; shares when off. |
| 📊 Quinn | Quant | 2026-10-15 · S08-P09: Fixes: dated correction notes; docs/studies/VH06_VERDICT_READING_2026-10-15.md; ADR-019's VH-06 verdict section (PROPOSED window 21, unknown blocked, sell before for held names); S11-P03 task added. S08-P09 DONE. |
| 📐 Rowan | Architect | 2026-10-15 · S04-P09: R1-R6 in ARCHITECTURE §3.1, §4.2, §5.1, §5.2 rule P, §5.4 (4 rows) and ADR-018 rule 4; Atlas: S13 tick exception and a Remy/Quinn practice item. Short recheck next. |
| 🔧 Kai | Senior developer | 2026-10-15 · S00-P15: Should-fix 3 (wider guarded words, frontmatter allow-list, 195 pins), nits 6, 8, 9, 11, ROUTINE_PROMPT.md steps 3/5/6; 37 new tests. |
| 🧪 Vera | Tester | 2026-10-14 · S11-P05: tests 792, resources 286. |
| ✅ Juno | Reviewer | 2026-10-15 · S11-P08: Reviewed Remy's trader review: PASS WITH FIXES; 3 must-fix (entry price bound under D18, unrouted findings, playbook vs VH verdicts and OR-1/3/4), 8 should-fix; 10 tests added (tests/velocity/test_trader_review_s11p08.py) |
| 📋 Piper | Board keeper | 2026-10-15 · S00-P14: Recorded the operator's Breakthroughs comment verbatim; S00-P17 planned (plain meaning per breakthrough); comments_read_through moved. |
| 📦 Finch | Code curator | 2026-10-12 · S12-P08: First job: read-only scout of V1 safety code (risk_engine, protections, release_startup_guard, order_manager, execution reconciliation, state fence, margin cleanup): no extraction (all coupled to BotState/CFG/KuCoin; Velocity's design covers it); 6 lessons, 3 new ones added to S12-P05. |
| 👔 Orion | CEO | 2026-10-21 · S00-P12: Chaired the 2026-W43 weekly review; top 3: (1) reopen the operator's channel (Piper; S00-P18, S00-P17, S00-P19); (2) reviews before builds (Juno; S12-P01, S12-P08, S04-P09); (3) Gate D on evidence (Quinn; S08-P07); keep one-shot verdict runs; change: a stale board report is a blocker |
| 📝 Iris | Secretary | 2026-10-21 · S00-P12: Minutes of the 2026-W43 weekly review: docs/team/WEEKLY_2026-W43.md (held Wednesday: no cycle ran 10-16 to 10-20, cause UNVERIFIED, so those daily loops were missed); decisions: top 3 (1) reopen the operator's channel (Piper; S00-P18, S00-P17, S00-P19), (2) reviews before builds (Juno; S12-P01 round 2 in progress, then S12-P08, S04-P09), (3) Gate D on evidence (Quinn; S08-P07); Quinn takes S08-P07 before S11-P03 and S08-P06 waits on S06-P04 must-fix 2 (corrects today's activation line); keep one-shot verdict runs; change: a stale board report is a blocker (PROPOSED); action items: Juno S12-P01, S12-P08, S04-P09, then S00-P17 (local); Piper refresh BOARD_REPORT.md and record comments after 2026-10-14 22:00 UTC (local); Nova S00-P18 and mirror_botdata.py (local); Kai S11-P07, then S12-P02; Rowan S06-P07; Ellis S06-P08; Remy S11-P08 M1-M3; Quinn S08-P07; Sage hypotheses for Quinn; Vera Gate F test list on S12-P02; Atlas stale-report check package; Ari, Ellis, Remy and Nova each correct their own lesson for Juno's re-pin; Iris next daily minutes |
| 🤝 Ari | Agent Resources | 2026-10-21 · S00-P12: W43 training session: skills gaps for Quinn (no DSR/PSR/PBO code yet), Remy (IBKR pages blocked from cloud), Piper (KEY_LIKE masks comments only), Ellis (going concern needs filing text); proposed for Juno to vet: hypothesis (Vera), EDGAR full-text search (Ellis, conditional); 4 lessons to correct (Ari, Ellis, Remy, Nova); training tasks for Sage, Vera, Atlas, Piper; correction: Quinn -> S08-P07 first |
| 💹 Ellis | Financial analyst | 2026-10-14 · S11-P05: F1: page check of 7,622 filings (each filer's newest and oldest): 1,488 filers +240/300 min in every check, 2,378 on time, 0 mixed, 0 other; sec_time_shift table (scripts/sec_accept_check.py --apply); sec.true_acceptance and FundamentalsStore.release_times correct 79,455 of 212,319 earnings times; known_at unchanged (late is safe); the weekly view uses true times. |
| 🎯 Remy | Senior trader | 2026-10-12 · S11-P08: First job: trader's review of fills.py, costs.py and Leg/Proposal: 6 findings with owners (earnings gaps vs D18, $1 minimum commission = 46% of planned loss, half-tick/stop slippage, native TRAIL mismatch, MOO capacity, halts/corporate actions) and a PROPOSED playbook; measured earnings-session gaps on 21 names. |

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · IN PROGRESS · 14/19 done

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
| S00-P19 Juno's S00-P15 round-2 follow-ups (keys in board text, role-file pins) | NOT STARTED | Kai (senior developer) |

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | IN PROGRESS | 14/19 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 4/5 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 6/6 done |
| S03 Requirements | 2026-11-02 → 2026-11-08 | 1 Foundation | DONE | 3/3 done |
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | IN PROGRESS | 10/12 done |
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
