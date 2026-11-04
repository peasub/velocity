# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-29) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-11-04:** The team ran out of its weekly budget in a day and a half, then stopped for five days. Atlas changed the plan: cheaper models for routine work, the strongest only for money-path code and its checks, and cycles every 3 hours. One question for you on the S00-P28 card: 'split' or 'keep'.
- **2026-10-29:** Juno re-checked the replaced-report fixes: they work, but one rare case is still open (a wrong but valid-looking company ID with a differently written name). A one-line fix exists; back to Rowan. Remy accepts the up-to-14-day pause on buying a stock whose ID just changed; selling is never blocked.
- **2026-10-29:** Rowan closed Juno's fixes on the replaced-report work: a report with a wrong but valid-looking company ID can no longer make an old BUY look current. Back to Juno for a final check.

## Breakthroughs

Special findings, newest first, each with its evidence label and plain meaning first, then the finding and source (5 of 6; see the board's 'Breakthroughs' card and `planning/backlog.json`).

- **2026-10-15** · Quinn · PROVEN: Not buying a stock whose earnings fall inside its 4-week hold avoids most big earnings drops; today's 2-week rule catches about half. Cost: not clear yet. (Not buying when an expected earnings release reacts within the 20-session hold cut the earnings-hit rate (a 10%+ down gap at an earnings reaction) by 93% (2019-2026, broad universe); the cost, -15.4 bp, falls between the 10 and 30 bp bars, so the verdict is INCONCLUSIVE. Source: `docs/studies/VH06_VERDICT_READING_2026-10-15.md`)
- **2026-10-14** · Quinn · PROVEN: Four ideas that sound smart were not shown to beat simply buying and holding each pick; the simple entry stays the plan, and Velocity still needs a real edge. (In the one 2019-2026 test, none of four rules (uptrend filter, trailing exit, buying lower, market pause) beat buying at the next open and holding 20 sessions: two INCONCLUSIVE, two FAIL; the baseline itself trailed SPY. Source: `docs/studies/VH_VERDICT_READING_2026-10-14.md`)
- **2026-10-14** · Quinn · PROVEN: Leaving out stocks that later disappeared barely moves our baseline's average; whether it flatters a rule's edge is not measured yet. (In our design, leaving out delisted stocks shifted the 20-session control's mean by only -0.046 percentage points a trade (400 sampled delisted stocks, 2019-2026): within about ±0.1 points, sign not established. It covers the control's mean, not a rule's excess over it. Source: `docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md:27-38`)
- **2026-10-14** · Quinn · INFERRED: IBKR seems to count volume in round lots whose size changed in 2025; we convert it, and the liquidity filter now errs on the safe side. (Since November 2025 a round lot depends on the stock's price (100, 40, 10 or 1 shares). Converted with the lot in force at each pull, IBKR's stored volume ran 1.04 to 2.69 times below Nasdaq's share count (each stock's median day, 48 stocks, 2026-09-14 to 10-12). That IBKR counts in these lots is inferred. Source: `docs/research/VOLUME_UNITS_2026-10-14.md:109`)
- **2026-10-12** · Rowan · PROVEN: Our own small backtest engine matched a big professional one to the cent on a 4-stock test, and the comparison exposed a hidden double fee in its setup. (A 38-line home-built daily engine and NautilusTrader 1.231.0 gave identical results on a year of real bars for 4 stocks (159 fills, same commissions, same final cash). NautilusTrader's first run silently doubled the minimum commission on every trade: a thin opening tick split each order in two. Source: `docs/research/engine_spike/README.md:21-23,32`)

## Waiting on you

Claude asked on these cards and needs your answer. They lead the 'Your decisions' list on the board.

- S00-P28 · The right model per job, so the weekly budget lasts (your idea) (asked 2026-11-04)
- S04-P12 · Puzzle picture: a better design that fits the page width (your comment) (asked 2026-10-29)

## Project manager's report

- **Done:** 6 of 21 sprints · 96 of 117 planned packages
- **Activity** (finished steps in team.log): Nova 105 · Atlas 47 · Sage 10 · Quinn 27 · Rowan 34 · Kai 88 · Vera 24 · Juno 102 · Piper 15 · Finch 1 · Orion 2 · Iris 10 · Ari 16 · Ellis 8 · Remy 2
- **Blocked (0):** nothing
- **Waiting on you (2):** S00-P28 (asked 2026-11-04), S04-P12 (asked 2026-10-29)

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-11-04 · S00-P28: Applied: the stored routine runs on claude-sonnet-5-5, cron 40 */3 * * * (renamed 'every 3 hours'); MODEL and pacing lines in the routine prompt and its copy; AGENTS.md and TEAM.md cadence lines. Also fixed a time-bomb test (a fixed 'future' date, 2026-10-30, that had passed; now tomorrow). To REVIEW for Juno. |
| 📅 Atlas | Project manager | 2026-11-04 · S00-P28: Model policy (docs/team/MODEL_POLICY.md): Nova on Sonnet; Opus for money-path code, its tests, design and reviews, and study verdicts; Haiku for Iris, Piper and the activation check; Sonnet otherwise; no Fable. Cycles every 3 hours, at most 2 packages (1 on Opus), 2 review rounds. Effort asked of the operator ('split' or 'keep'). |
| 🔎 Sage | Researcher | 2026-10-28 · S00-P01: Host and runtime sections of PROJECT_MAP.md from the operator's paste: never sleeps; autorestart 0 (D9 asks restart after power loss: asked on D9); Python on *:8501; no cron; no old-bot job in the operator's account. macOS/CPU/RAM/disk missing (paste cut): S18 item. S00-P01 and S00-P05 DONE. |
| 📊 Quinn | Quant | 2026-10-15 · S08-P09: Fixes: dated correction notes; docs/studies/VH06_VERDICT_READING_2026-10-15.md; ADR-019's VH-06 verdict section (PROPOSED window 21, unknown blocked, sell before for held names); S11-P03 task added. S08-P09 DONE. |
| 📐 Rowan | Architect | 2026-10-29 · S06-P11: Closed Juno's S06-P11 review: must-fix 1 (gate test on a real provider kills G05), must-fix 2 (three ADR-010 claims corrected), should-fix 1 (two valid ISINs under one name: AMBIGUOUS plus a gate veto, ISIN_CONFLICT, research.v5; cost up to 14 days of blocked entries after an honest ISIN change), should-fix 2-3 and nits 5-7; 26 new tests, 20 mutants killed (G05, C01, R10 both ways and 16 of mine); ADR-010 round-2 rules and amendment points 2, 4, 5, 6 ACCEPTED, points 1, 3, 7, 8 PROPOSED; tests 1877 pass, 3 skipped; resources 286 |
| 🔧 Kai | Senior developer | 2026-10-29 · S06-P04: Fixed Juno's review on wip/S06-P04: must-fix 1 (history.published and DriveTime: a Drive time only for the listed bytes, size now, SHA-256 with the next listing), 2 (history.first_decision), 3 (README gaps; a replay over the real archive waits for S06-P09); should-fix 4-8 and nits 9-12; code-review and simplify fixes; 33 mutants killed; tests 1633 passed (3 skipped), resources 291; back to REVIEW. Corrects my 2026-10-12 line: the provider replays the past in tests only until S06-P09 |
| 🧪 Vera | Tester | 2026-10-21 · S00-P23: Read Juno's own-file lines :45 and :49 (Kai built, Ari drafted): PASS; own Perl hasher 588/588 role pins, 303/303 config; roster tests 176 passed |
| ✅ Juno | Reviewer | 2026-10-29 · S06-P11: Round-2 review: PASS WITH FIXES (1 must-fix P2: point 8 overclaims; X5 residual). Points 1 and 3 can be ACCEPTED; 7 and 8 wait. tests 1877 passed/3 skipped, resources 286; 31 mutants, 28 killed |
| 📋 Piper | Board keeper | 2026-11-04 · S00-P28: Recorded the operator's Inbox idea (model choice to make the weekly budget last) and their chat words as S00-P28 (Atlas). Cloud stalled 10-29 18:00 to 11-04 05:00 UTC on the weekly limit (run log: rate_limit rejected seven_day). |
| 📦 Finch | Code curator | 2026-10-12 · S12-P08: First job: read-only scout of V1 safety code (risk_engine, protections, release_startup_guard, order_manager, execution reconciliation, state fence, margin cleanup): no extraction (all coupled to BotState/CFG/KuCoin; Velocity's design covers it); 6 lessons, 3 new ones added to S12-P05. |
| 👔 Orion | CEO | 2026-10-21 · S00-P12: Chaired the 2026-W43 weekly review; top 3: (1) reopen the operator's channel (Piper; S00-P18, S00-P17, S00-P19); (2) reviews before builds (Juno; S12-P01, S12-P08, S04-P09); (3) Gate D on evidence (Quinn; S08-P07); keep one-shot verdict runs; change: a stale board report is a blocker |
| 📝 Iris | Secretary | 2026-10-29 · S00-P11: Minutes 2026-10-29: decided Kai finishes S12-P02 before any other Kai work; skills lessons skipped today to save the shared budget (no new evidence beyond Juno's review, which the fix round uses); actions: Kai fix M1+S1-S6 (today), Vera test them (today), Juno re-review (next cycle), Quinn S11-P03 (next slot), Piper keeps S04-P12 waiting on the operator. |
| 🤝 Ari | Agent Resources | 2026-10-29 · S00-P12: Activation check: Quinn -> S11-P03/S08-P07 (W44 priority 1, next cloud slot after S12-P02); Vera -> test Kai's S12-P02 fixes (M1 gap-at-open cases) this cycle; Finch -> S12-P08 fixes from its review; Ellis -> S06-P08 SEC check fixes; Remy -> S11-P08 fixes, and read Juno's S12-P02 M1 (market-on-open gap) as the trader's check; Orion -> training: read the S12-P02 review before the W45 review. |
| 💹 Ellis | Financial analyst | 2026-10-29 · S06-P08: Round-3 should-fixes: Sources quote each report field whole with its length (S1, Juno's 284-character probe); '(field does not name it)' mark (S2); one test per surviving mutant J06, J12, J14, J15, J16-J18, J29, J44 (rebuilt from her descriptions), each applied and seen to fail (36 of 36 targeted mutants killed); filing-side denials counted as a hint (S5); 40-F docstring and the unused going-concern term (S6); dated section 9 in the note; 37 new tests. Package set to local: only the Mac run is left |
| 🎯 Remy | Senior trader | 2026-10-29 · S06-P11: Desk check of the ISIN_CONFLICT entry block: ACCEPT. Reverse splits change the ISIN (DFLI x3, CODX on the list); the pause is at most 14 days, about 7 in DFLI's real case, in a weak window; exits never wait. A rerun alone must not clear it; PROPOSED IBKR-ISIN tie-breaker for S11-P03. Gap routed to S11-P03: a pre-split run with no rerun stays FRESH with levels off by the split ratio. |

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · IN PROGRESS · 27/28 done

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
| S00-P28 The right model per job, so the weekly budget lasts (your idea) | REVIEW | Atlas (project manager) |

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | IN PROGRESS | 27/28 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 4/5 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 6/6 done |
| S03 Requirements | 2026-11-02 → 2026-11-08 | 1 Foundation | DONE | 3/3 done |
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | DONE | 13/13 done |
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | DONE | 12/12 done |
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | IN PROGRESS | 5/11 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | DONE | 6/6 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 8/11 done |
| S09 Feature engine | 2027-01-18 → 2027-01-31 | 4 Orchestrator & risk | IN PROGRESS | 5/6 done |
| S10 Rule locking and model governance | 2027-01-25 → 2027-02-14 | 4 Orchestrator & risk | NOT STARTED | epic |
| S11 Orchestrator | 2027-02-08 → 2027-02-21 | 4 Orchestrator & risk | IN PROGRESS | 5/11 done |
| S12 Portfolio and independent risk | 2027-02-15 → 2027-02-28 | 4 Orchestrator & risk | IN PROGRESS | 2/8 done |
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
