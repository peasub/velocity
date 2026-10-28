# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-22) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-28:** S12-P01 (the settings loader) is finished: Juno passed it. Every start and every settings change can now be written to the decision log, and a blank or broken secret stops the bot instead of slipping through. Next on the risk path: S12-P02 (risk core).
- **2026-10-28:** S06-P02 is finished: Juno checked Kai's last fix and passed it. Velocity now dates each report only by when it really arrived, so tests and replays can never peek at reports early. Sending report requests to you by Telegram is built but not switched on yet (S06-P10).
- **2026-10-28:** The gate rule is finished (S00-P25): a stage gate only counts as passed when a 'go' is written down, and for the edge test and real money beyond $300 it must be your own words, which Juno reads herself. One small gap is planned before the edge-test gate (S08-P11). Juno also re-checked S06-P02: it works; one small fix is being made now.

## Breakthroughs

Special findings, newest first, each with its evidence label and plain meaning first, then the finding and source (5 of 6; see the board's 'Breakthroughs' card and `planning/backlog.json`).

- **2026-10-15** · Quinn · PROVEN: Not buying a stock whose earnings fall inside its 4-week hold avoids most big earnings drops; today's 2-week rule catches about half. Cost: not clear yet. (Not buying when an expected earnings release reacts within the 20-session hold cut the earnings-hit rate (a 10%+ down gap at an earnings reaction) by 93% (2019-2026, broad universe); the cost, -15.4 bp, falls between the 10 and 30 bp bars, so the verdict is INCONCLUSIVE. Source: `docs/studies/VH06_VERDICT_READING_2026-10-15.md`)
- **2026-10-14** · Quinn · PROVEN: Four ideas that sound smart were not shown to beat simply buying and holding each pick; the simple entry stays the plan, and Velocity still needs a real edge. (In the one 2019-2026 test, none of four rules (uptrend filter, trailing exit, buying lower, market pause) beat buying at the next open and holding 20 sessions: two INCONCLUSIVE, two FAIL; the baseline itself trailed SPY. Source: `docs/studies/VH_VERDICT_READING_2026-10-14.md`)
- **2026-10-14** · Quinn · PROVEN: Leaving out stocks that later disappeared barely moves our baseline's average; whether it flatters a rule's edge is not measured yet. (In our design, leaving out delisted stocks shifted the 20-session control's mean by only -0.046 percentage points a trade (400 sampled delisted stocks, 2019-2026): within about ±0.1 points, sign not established. It covers the control's mean, not a rule's excess over it. Source: `docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md:27-38`)
- **2026-10-14** · Quinn · INFERRED: IBKR seems to count volume in round lots whose size changed in 2025; we convert it, and the liquidity filter now errs on the safe side. (Since November 2025 a round lot depends on the stock's price (100, 40, 10 or 1 shares). Converted with the lot in force at each pull, IBKR's stored volume ran 1.04 to 2.69 times below Nasdaq's share count (each stock's median day, 48 stocks, 2026-09-14 to 10-12). That IBKR counts in these lots is inferred. Source: `docs/research/VOLUME_UNITS_2026-10-14.md:109`)
- **2026-10-12** · Rowan · PROVEN: Our own small backtest engine matched a big professional one to the cent on a 4-stock test, and the comparison exposed a hidden double fee in its setup. (A 38-line home-built daily engine and NautilusTrader 1.231.0 gave identical results on a year of real bars for 4 stocks (159 fills, same commissions, same final cash). NautilusTrader's first run silently doubled the minimum commission on every trade: a thin opening tick split each order in two. Source: `docs/research/engine_spike/README.md:21-23,32`)

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- S00-P01 · Velocity host machine inventory (read-only) (asked 2026-10-28)

## Project manager's report

- **Done:** 5 of 21 sprints · 89 of 113 planned packages
- **Activity** (finished steps in team.log): Nova 86 · Atlas 44 · Sage 9 · Quinn 27 · Rowan 26 · Kai 79 · Vera 24 · Juno 91 · Piper 12 · Finch 1 · Orion 2 · Iris 9 · Ari 15 · Ellis 4 · Remy 1
- **Blocked (0):** nothing
- **Waiting on you (1):** S00-P01 (asked 2026-10-28)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-10-28 · S00-P27: Found and fixed: the sync read only the newest 1000 board comments (1024 now), so 7 old replies were posted twice; and '@BotFather' flipped an S18 item every sync. 2 tests, each fails without its fix. |
| 📅 Atlas | Project manager | 2026-10-28 · S04-P12: Planned S04-P12 from the operator's puzzle comment: a better design that fits the page width (Kai builds, Rowan designs; local). |
| 🔎 Sage | Researcher | 2026-10-14 · S08-P10: IBKR docs (Historical Volume Scaling, via search summary): historical volume in round lots while 'Send market data in lots for US stocks for dual-mode API clients' is on; shares when off. |
| 📊 Quinn | Quant | 2026-10-15 · S08-P09: Fixes: dated correction notes; docs/studies/VH06_VERDICT_READING_2026-10-15.md; ADR-019's VH-06 verdict section (PROPOSED window 21, unknown blocked, sell before for held names); S11-P03 task added. S08-P09 DONE. |
| 📐 Rowan | Architect | 2026-10-22 · S04-P09: R11-R14 (Juno round 5). R11: a sell order Velocity cannot match (FOREIGN_ORDER: a manual order, or Velocity's lost order) is subtracted from Invariant S (a) and every Velocity sell (nothing sent at 0; a larger working stop amended down, cancelled at 0); rule 2 (c) keeps a sell intent UNKNOWN while one is open; the guard's read lifts on no matchable sell (unmatched ones subtracted); escalation names it; re-read every risk.unprotected_alert_minutes and at reconciliation; Remy's pick (subtract or send nothing) an open item before S13; one §5.4 row, §5.3 FOREIGN_ORDER, ADR-018 rules 1, 3, 4, DATA_CONTRACTS §4-5. R12 settle period from the later of reconnect and the last Unknown send; R13 held must agree with today's executions before a guarded send and in rule 2 (c)'s position check (UNVERIFIED, S17); R14 TRIM clause aligned in (c) and two rows. tests/ 1150 passed, resources/ 291 |
| 🔧 Kai | Senior developer | 2026-10-28 · S12-P01: R2-M1 (6875c96): config_loaded/config_changed use the ledger's names, strict xfail removed; S-R2-2/3/5 (766d251): one _secret helper, blank = missing, non-text = ConfigError, DATA_CONTRACTS §3; R3-M1 (1145a2a): ADR-002 rule 3, ARCHITECTURE :28/:44. S1 not done (needs a 'moves money' field first). tests 1317 passed, 1 skipped |
| 🧪 Vera | Tester | 2026-10-21 · S00-P23: Read Juno's own-file lines :45 and :49 (Kai built, Ari drafted): PASS; own Perl hasher 588/588 role pins, 303/303 config; roster tests 176 passed |
| ✅ Juno | Reviewer | 2026-10-28 · S12-P01: Round 3 (023d561): PASS WITH FIXES, own probe 281/281 vs real AppendLog, 21/22 mutants, 46/46 refuse-to-start branches, D18 6/6; R3-M1 doc drift. Follow-up (30cb7b8): PASS |
| 📋 Piper | Board keeper | 2026-10-28 · S00-P01: Recorded 4 operator comments (S04-P11 puzzle: better design, page width; S00-P25 'go'; S00-P05 'why blocked'; S00-P01 browser on the iMac); comments_read_through 05:46:08Z. |
| 📦 Finch | Code curator | 2026-10-12 · S12-P08: First job: read-only scout of V1 safety code (risk_engine, protections, release_startup_guard, order_manager, execution reconciliation, state fence, margin cleanup): no extraction (all coupled to BotState/CFG/KuCoin; Velocity's design covers it); 6 lessons, 3 new ones added to S12-P05. |
| 👔 Orion | CEO | 2026-10-21 · S00-P12: Chaired the 2026-W43 weekly review; top 3: (1) reopen the operator's channel (Piper; S00-P18, S00-P17, S00-P19); (2) reviews before builds (Juno; S12-P01, S12-P08, S04-P09); (3) Gate D on evidence (Quinn; S08-P07); keep one-shot verdict runs; change: a stale board report is a blocker |
| 📝 Iris | Secretary | 2026-10-28 · S00-P26: Minutes: docs/team/CHECKIN_2026-10-28.md; actions: Kai finishes before starting (WIP 6); Juno reviews oldest first; Sage's S00-P01/P05 wait on an iMac session. |
| 🤝 Ari | Agent Resources | 2026-10-28 · S00-P26: Team check-in from each member's record (role files, open packages, last team.log line, blockers): roles clear; friction: shared usage limit, review wait, Kai's WIP, iMac-only items; requests: none paid (a bigger plan optional), one iMac session; learning item per member. |
| 💹 Ellis | Financial analyst | 2026-10-14 · S11-P05: F1: page check of 7,622 filings (each filer's newest and oldest): 1,488 filers +240/300 min in every check, 2,378 on time, 0 mixed, 0 other; sec_time_shift table (scripts/sec_accept_check.py --apply); sec.true_acceptance and FundamentalsStore.release_times correct 79,455 of 212,319 earnings times; known_at unchanged (late is safe); the weekly view uses true times. |
| 🎯 Remy | Senior trader | 2026-10-12 · S11-P08: First job: trader's review of fills.py, costs.py and Leg/Proposal: 6 findings with owners (earnings gaps vs D18, $1 minimum commission = 46% of planned loss, half-tick/stop slippage, native TRAIL mismatch, MOO capacity, halts/corporate actions) and a PROPOSED playbook; measured earnings-session gaps on 21 names. |

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · IN PROGRESS · 24/27 done

| Package | Status | Owner |
|---|---|---|
| S00-P01 Velocity host machine inventory (read-only) | DEFERRED | Sage (researcher) + Operator |
| S00-P02 V1 repository discovery | DONE | AI dev |
| S00-P03 Obsidian vault discovery | DONE | AI dev |
| S00-P04 SI2601 / Google Drive access discovery | DONE | AI dev |
| S00-P05 Runtime and service discovery | DEFERRED | Sage (researcher) |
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
| S00-P27 Board sync reads every page of comments; @mentions in items | REVIEW | Nova (scrum master) |

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | IN PROGRESS | 24/27 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 4/5 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 6/6 done |
| S03 Requirements | 2026-11-02 → 2026-11-08 | 1 Foundation | DONE | 3/3 done |
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | IN PROGRESS | 12/13 done |
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | DONE | 12/12 done |
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | IN PROGRESS | 3/10 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | DONE | 6/6 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 8/11 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | IN PROGRESS | 5/6 done |
| S10 Rule locking and model governance | 2027-01-25 → 2027-02-14 | 4 Orchestrator & risk | NOT STARTED | epic |
| S11 Orchestrator | 2027-02-08 → 2027-02-21 | 4 Orchestrator & risk | IN PROGRESS | 5/11 done |
| S12 Portfolio and independent risk | 2027-02-15 → 2027-02-28 | 4 Orchestrator & risk | IN PROGRESS | 1/8 done |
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
