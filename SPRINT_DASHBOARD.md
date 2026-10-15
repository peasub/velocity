# Velocity sprint dashboard

Generated from `planning/backlog.json` (updated 2026-10-15) by `python scripts/trello_sync.py --dashboard`. Do not edit by hand.
Board: https://trello.com/b/tDdOy0Ng/velocity-bot

## Latest session notes

- **2026-10-14:** The earnings-blackout test (VH-06) ran once on 2019-2026 data. Not buying before an expected earnings date avoided 93% of the trades hit by a big earnings drop, but it cost about 0.15% per trade, which is between the study's pass and fail lines, so the verdict is 'inconclusive'. The blackout stays as a safety rule, not as a way to make more money. Juno checks the result next.
- **2026-10-14:** Your 'breakthroughs' idea is done: special findings now have their own card under Notes from Claude, each with its evidence label. Juno caught one finding that claimed too much; it was reworded before it ever reached the board.
- **2026-10-14:** Correction to my last note, after Juno's check: the four results are right, but I put them too strongly. Two rules show no proven edge (that is not the same as no edge), and the two that failed did so by their own pass/fail rules, not by a clear loss. Most of each average comes from the 2020 crash weeks. The simple 'buy at the next open' baseline itself did worse than SPY. So nothing has a proven edge yet; the next rules are written to be safe, not to promise profit.

## Breakthroughs

Special findings, newest first, each with its evidence label and source (4 of 4; see the board's 'Breakthroughs' card and `planning/backlog.json`).

- **2026-10-14** · Quinn · PROVEN: In our design, leaving out delisted stocks shifted the 20-session control's mean by only -0.046 percentage points a trade (400 sampled delisted stocks, 2019-2026): within about ±0.1 points, sign not established. It covers the control's mean, not a rule's excess over it. (source: `docs/studies/S05-P08_SURVIVORSHIP_RESULT_2026-10-14.md:27-38`)
- **2026-10-14** · Quinn · INFERRED: Since November 2025 a round lot depends on the stock's price (100, 40, 10 or 1 shares). Converted with the lot in force at each pull, IBKR's stored volume ran 1.04 to 2.69 times below Nasdaq's share count (each stock's median day, 48 stocks, 2026-09-14 to 10-12). That IBKR counts in these lots is inferred. (source: `docs/research/VOLUME_UNITS_2026-10-14.md:109`)
- **2026-10-12** · Rowan · PROVEN: A 38-line home-built daily engine and NautilusTrader 1.231.0 gave identical results on a year of real bars for 4 stocks (159 fills, same commissions, same final cash). NautilusTrader's first run silently doubled the minimum commission on every trade: a thin opening tick split each order in two. (source: `docs/research/engine_spike/README.md:21-23,32`)
- **2026-10-12** · Quinn · INFERRED: On the 23 hand-picked names, which all still trade, even buying at every next open and holding 20 sessions beat SPY by 1.32% a trade after costs (95% interval 0.56% to 2.14%, likely too narrow). That is mostly hindsight in the choice of stocks, not skill, so edge tests need a broad, rules-based universe. (source: `docs/studies/S08-P01_BASELINES_2026-10-12.md:26`)

## Project manager's report

- **Done:** 5 of 21 sprints · 71 of 100 planned packages
- **Activity** (finished steps in team.log): Nova 50 · Atlas 29 · Sage 9 · Quinn 26 · Rowan 21 · Kai 60 · Vera 23 · Juno 54 · Piper 7 · Finch 1 · Orion 1 · Iris 4 · Ari 7 · Ellis 4 · Remy 1
- **Blocked (2):** S00-P01 (Sage (researcher) + Operator): Needs a Claude session opened on the iMac (read-only); it cannot be done from the laptop or the cloud; S00-P05 (Sage (researcher)): Laptop part done; the iMac part needs a Claude session opened on the iMac
- **Waiting on you (0):** nothing

## Dream Team

| Member | Role | Latest activity |
|---|---|---|
| 🧭 Nova | Scrum master | 2026-10-15 · Blocker meeting: S00-P01/S00-P05 owner Sage, next step a Claude session on the iMac (operator); stale S00-P15 owner Nova/Kai, taken over this cycle; stale S00-P16 and S08-P09 owner Juno, review by the next free cycle; Kai's 5 packages in REVIEW owner Juno, oldest first. |
| 📅 Atlas | Project manager | 2026-10-15 · Board check: board and backlog match; 19 packages ready for cloud, 1 for local (at least 3 with owners); no PLAN NEEDED. |
| 🔎 Sage | Researcher | 2026-10-14 · S08-P10: IBKR docs (Historical Volume Scaling, via search summary): historical volume in round lots while 'Send market data in lots for US stocks for dual-mode API clients' is on; shares when off. |
| 📊 Quinn | Quant | 2026-10-14 · S08-P09: The one VH-06 verdict run at b18aba3 (clean, 21:12 UTC; 3,910 stocks, 746,865 signals): B INCONCLUSIVE (-93.2% hits, -15.4 bp), C INCONCLUSIVE (-85.8%, -23.0 bp), B10 -51.3% / -4.7 bp (Holm p 0.165). Report committed unedited. S08-P09 to REVIEW. |
| 📐 Rowan | Architect | 2026-10-14 · S11-P11: L1: EventsView.next_release's docstring now says None means UNKNOWN, which blocks by default. S11-P11 DONE. |
| 🔧 Kai | Senior developer | 2026-10-15 · S00-P15: Built Juno's S00-P13 follow-ups F1, F3-F8 and O1 and the S00-P14 follow-ups on wip/S00-P15: review_since recorded and checked; oldest review first; review queue over 3 a blocker; only juno claims a review; roster owners; no future dates; role-file lines pinned by hash; blank-looking minutes refused; unknown ids refused; anchors and line ranges checked; dashboard shows Breakthroughs. F2 left for a local session. In REVIEW. |
| 🧪 Vera | Tester | 2026-10-14 · S11-P05: tests 792, resources 286. |
| ✅ Juno | Reviewer | 2026-10-15 · S00-P15: Review PASS WITH FIXES (docs/reviews/S00-P15_REVIEW_2026-10-15.md): F1, F3-F8, O1 and the S00-P14 follow-ups work; 27 new tests fail on old code; 38/39 mutants caught; review_since backfill 11/11 recomputed; 122 pinned lines read. 1 must-fix (TEAM.md --check wording), 4 should-fix, 7 nits; 'Checked by Juno' left open. |
| 📋 Piper | Board keeper | 2026-10-14 · S00-P12: Recorded the operator's billing comment verbatim; answered with the exact cause (2,000 free private-repo Actions minutes used by ~805 runs, each job billed >= 1 min); S00-P16 planned to trim CI; comments_read_through moved. |
| 📦 Finch | Code curator | 2026-10-12 · S12-P08: First job: read-only scout of V1 safety code (risk_engine, protections, release_startup_guard, order_manager, execution reconciliation, state fence, margin cleanup): no extraction (all coupled to BotState/CFG/KuCoin; Velocity's design covers it); 6 lessons, 3 new ones added to S12-P05. |
| 👔 Orion | CEO | 2026-10-12 · S00-P12: Chaired the first weekly review (2026-W42). Top 3: (1) Juno clears the 7 reviews; (2) Gate D: finish the 20-year history load, then the VH-01..04 verdict runs (Quinn, Kai); (3) the decision path: Remy's trader review, then S11-P03 and the risk core S12-P02 (Rowan, Kai). |
| 📝 Iris | Secretary | 2026-10-15 · Minutes: decisions: Nova takes over stale S00-P15 for Kai this cycle; Juno's review queue goes oldest first (S08-P09, then S12-P08, S11-P08); action items: Nova pushes wip/S00-P15 right after the claim (new lesson, for Juno to check); iMac blockers stay with the operator. |
| 🤝 Ari | Agent Resources | 2026-10-15 · Activation check: no idle members; Finch (S12-P08) and Remy (S11-P08) wait on Juno's review, 3 days: Juno takes them after S08-P09. |
| 💹 Ellis | Financial analyst | 2026-10-14 · S11-P05: F1: page check of 7,622 filings (each filer's newest and oldest): 1,488 filers +240/300 min in every check, 2,378 on time, 0 mixed, 0 other; sec_time_shift table (scripts/sec_accept_check.py --apply); sec.true_acceptance and FundamentalsStore.release_times correct 79,455 of 212,319 earnings times; known_at unchanged (late is safe); the weekly view uses true times. |
| 🎯 Remy | Senior trader | 2026-10-12 · S11-P08: First job: trader's review of fills.py, costs.py and Leg/Proposal: 6 findings with owners (earnings gaps vs D18, $1 minimum commission = 46% of planned loss, half-tick/stop slippage, native TRAIL mismatch, MOO capacity, halts/corporate actions) and a PROPOSED playbook; measured earnings-session gaps on 21 names. |

## Current sprint: S00 Environment discovery & project setup
2026-10-12 → 2026-10-18 · IN PROGRESS · 12/16 done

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
| S00-P15 Team queue follow-ups from Juno's S00-P13 review | REVIEW | Kai (senior developer) |
| S00-P16 Keep GitHub's automatic checks inside the free minutes | REVIEW | Kai (senior developer) |

## Open decisions (soonest first)

| ID | Decision | Decide by | Blocks |
|---|---|---|---|

## Sprints

| Sprint | Dates | Stage | Status | Progress |
|---|---|---|---|---|
| S00 Environment discovery & project setup | 2026-10-12 → 2026-10-18 | 1 Foundation | IN PROGRESS | 12/16 done |
| S01 V1 forensic audit (formal documents) | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 4/5 done |
| S02 SI2601 research archive audit | 2026-10-19 → 2026-11-01 | 1 Foundation | DONE | 6/6 done |
| S03 Requirements | 2026-11-02 → 2026-11-08 | 1 Foundation | DONE | 3/3 done |
| S04 Architecture | 2026-11-02 → 2026-11-15 | 1 Foundation | IN PROGRESS | 9/12 done |
| S05 Data foundation | 2026-11-16 → 2026-12-06 | 2 Research engine | DONE | 12/12 done |
| S06 SI2601 contract and weekly archive | 2026-11-30 → 2026-12-13 | 2 Research engine | IN PROGRESS | 2/8 done |
| S07 Backtest engine | 2026-12-07 → 2027-01-03 | 2 Research engine | DONE | 6/6 done |
| S08 Edge test: does the Orchestrator's logic beat simple controls? | 2027-01-04 → 2027-01-24 | 3 Edge test (go/no-go) | IN PROGRESS | 7/10 done |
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
