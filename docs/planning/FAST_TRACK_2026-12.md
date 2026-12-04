# Fast track to paper and the $300 test (December 2026)

**By:** Atlas (project manager), 2026-12-03, revised 2026-12-04 with the operator's answers; Opus `xhigh` (a money-path re-plan, MODEL_POLICY §2). **Status:** section 6 applied to `planning/backlog.json` on 2026-12-04, except the items marked "held". The ADR-012 amendment is PROPOSED until Juno's review. No safety floor changes here, and no approval is claimed beyond the operator's quoted words.

**Why.** The operator, 2026-12-03: "haha we cant wait till dec 15 we gotta use the token run keep runing do not stop" and "you are taking your time with this project we need to wrap it up its been 3 months..,, there is a new tab on s2601 called ticker repository that can help you see all the tickers intirudcued in the sheet study and research that tab. keep pushing we need to depoly this project before end of this month. we need to go live i am tierd of waiting".

## Operator answers (2026-12-04, the local session's question dialog; recorded on the cards in these words)
- **Q1**, run paper on this Mac instead of waiting for the iMac? "No, wait for iMac" (S17-P05).
- **Q2**, how many smooth paper trading days before the $300 test (rule was 20; all drills still must pass)? "10 days" (GATE-I).
- **Q3**, should the $300 test go ahead after paper as a real-money plumbing check, not a profit test, although Gate D is "no go" (loss capped at $300; expect a small loss)? "Yes, test plumbing" (GATE-D).
- **Q4**, may paper use the existing IBKR paper login until Velocity's own username exists? "Yes, use existing (Recommended)" (S17-P05).
- **Also recorded, not acted on** (S17-P05): "can you log in to my imac and refresh the paper ibkr. i can you permission and user pass" and "ibkr does not ask for approval for paper traing its simple login and differnet from my main account its a fake accoutn you can use it. the old bot is off/retired but the imac is available." AGENTS.md and every role file's safety boundaries still forbid reaching V1's iMac by ssh, so this needs the operator's own change to those files (through the permission prompt) and Juno's review first. Passwords never go into a chat, a file or a log.

**Short answer.** Paper can start in January on the iMac. Real money is possible about two weeks after paper starts, as a plumbing test inside the $300 cap. Nothing real-money happens in December: the paper run itself takes trading days.

## 1. Earliest dates (all INFERRED)

| Path | (a) Paper day 1 | (b) Gate I | (c) First $300 order |
|---|---|---|---|
| Before the answers | about 2027-02-01 | about 2027-03-03 | no date (Gate D) |
| **With the answers** (iMac, 10 days, Q3 and Q4 yes) | **about 2027-01-11** (best case 2027-01-04) | **about 2027-01-27** (best case 2027-01-19) | **about 2027-02-02** (best case 2027-01-25) |

Assumptions:
- Pace: about 5 packages DONE a week over W44-W49 (13, 4, 6, 4, 2, 2 by last-note date). The fast track assumes about 8 a week from section 4's fixes. The weekly budget, not the hourly cadence, is the limit (hourly Opus used a week's budget in 1.5 days in October).
- The longest code chain is S13-P02, S13-P07, S13-P08, S13-P09, S14-P06, S14-P07, S14-P08, S17-P03: about 3 weeks. The iMac chain (S18-P01 to P09, then S17-P05) runs beside it and adds about a week at the end: the operator runs every iMac step from written instructions, since no session may run there.
- NYSE holidays: 2026-12-25, 2027-01-01, 2027-01-18. Day 10 from 2027-01-11 is 2027-01-25; Gate I's review takes about 2 days; the first order needs about 4 more trading days (the readiness report, funding by hand (D7), the Read-Only API switch turned off by the operator, the live read-only runs).
- Paper trades the control ("buy at the next open" with the risk stops; S11-P03: "Every rule used cites its study verdict, or the control"), so it proves plumbing, not profit (D4).
- Risks: Gate E needs S06-P12, which is BLOCKED (a local SHA-256 route and prices after 2026-10-09); S13-P13's IBKR username has an unknown lead time (UNVERIFIED); few fresh US names may mean few paper orders in 10 days (S06-P13 counts the names with levels).

## 2. Critical path

Floors kept: risk's veto, at send time too (S12 done, S13-P07); startup reconciliation before any order (S14-P03 to P07); the $300 cap in code (`velocity/risk/ceiling.py`); the mode and account checks (S13-P04, P05 done; S17-P01); no duplicate orders (S13-P08, S14-P05); resting stops (S13-P09); the kill command (S14-P09); the leakage test in CI; Gate F before any paper order, Gate G before unattended paper (§90).

**To Gate I: 36 packages left** (S11-P03, S11-P08 and S12-P03 closed today with their open tasks routed).
- Cloud (26): S13-P02 (Juno's diff check), S12-P07 (Gate F evidence), S18-P02, S18-P03, S18-P05, S18-P06, S13-P06, S13-P10, S14-P09, S14-P01, S14-P02, S17-P01, S17-P02, S13-P07, S14-P03, S14-P04, S13-P08, S13-P09, S14-P05, S14-P06, S14-P07, S14-P08 (with S13-P11; Gate G evidence), S15-P06, S17-P03, S17-P04, S17-P08.
- Local (10): S13-P14 (Kai, now), S18-P01, S18-P04, S18-P07, S18-P08, S18-P09, S13-P12, S17-P05, S17-P07, S17-P06.

**Before the first $300 order: 8 more**: S13-P13, S06-P12 (Gate E), and S16's six pre-order items (config guards, the over-$150 rule, the ADR review, the readiness report, the read-only checks, the first orders). S11-P06 and S16's later items come before Gate H.

Deferred, merged, slimmed or parked (applied):
- S13-P11 merged into S14-P08: same fake broker and tester, one review instead of two; both still before paper day 1.
- S15-P06 slimmed: the daily summary reads the ledger and the reconciliation result, not the dashboard pages.
- S15-P02 to P05 after everything else, as cloud filler; S15-P07, S15-P08 DEFERRED until after the $300 test.
- S08-P06, S08-P07, S08-P12, S09-P04 (now local) parked to 2026-12-15: VH-05 cannot report earlier, and none is on the order path.
- S06-P10 and S11-P06 parked to 2027-01-04; S18-P05 and S18-P06 to 2026-12-14, so S18-P02 and the order path go first.
- S10 unchanged: no model runs until S10; paper and the test use the control.

## 3. Two lanes and the queue

**Cloud lane** (`next --where cloud`; fake brokers only): S13-P02 review, then S12-P07, S18-P02, S13-P06, S13-P10, S14-P09, S14-P01, S14-P02, S17-P01, S17-P02; from 2026-12-14 S18-P05, S18-P06; the order path S13-P07, S14-P03, S14-P04, S13-P08, S13-P09, S14-P05, S14-P06, S14-P07; then S14-P08, S15-P06, S17-P03, S17-P04; filler S15-P02 to P05.

**Local lane** (`next --where local`; this Mac, the paper Gateway, the data store; the operator acts): S06-P13 (the Ticker Repository follow-up to `docs/research/SI2601_TICKER_REPOSITORY_2026-12-04.md`), S18-P01, S18-P04, S13-P12, S13-P13, then S18-P07, S18-P08, S18-P09 as they become ready; 2026-12-15 one Mac data session (VH-05, the D18 re-run, S09-P04); S06-P12; then S17-P05 and the run (S17-P06, with S17-P07's drills inside).

**How the queue picks.** `next --where X` prints the head of `ready()`: it walks `sprints` in array order and each sprint's `packages` in array order, and keeps a package only if its status is NOT STARTED, IN PROGRESS or REVIEW, every `depends` id is DONE (a gate only with a GO), no `needs_reply` question waits, no fresh claim holds it, its `wait_until` is not in the future, and its `where` matches (none means cloud). A stable sort puts reviews Juno can take first (oldest `review_since`), then builds, then reviews of packages Juno built. There is no priority field, so the order comes from array order, `depends`, `wait_until` and status. Applied: S18 moved before S13 and S15 after S16 in `sprints`; S14-P09 first in S14; S13-P02 to REVIEW (`review_since` 2026-11-21); the parking dates above. Heads on 2026-12-04: cloud S13-P02 (review), local S06-P13, then S18-P01.

## 4. Process: what slows us, and the fixes (within MODEL_POLICY's floors)
1. **Review loops.** S11-P03 had 10 review rounds over 7 weeks, S08-P06 9, S13-P02 6; §3 rule 4 allows 2, plus one diff-only round 3 for a floor-1 defect. Fix: every review brief says "round N of 2"; P3 findings become tasks on the next package of the lane, never a new round; a package still failing after round 3 goes BLOCKED to the blocker meeting.
2. **Research ahead of the money path.** The queue walks plan order, so S08 and S09 led it and S13-P02, which gates four builds, waited 12 days for one check. Fixed by section 3's order; a waiting check is REVIEW, so it ranks first.
3. **Whole-sprint and nice-to-have dependencies.** S17-P06 waited on all of S13 and S14, S17-P03 on the dashboard chain, S17-P05 on S13-P13. Fixed with package-level dependencies.
4. **Follow-up sprawl.** Reviews spawned six follow-up packages (S11-P07, S11-P09 to P12, S13-P14). Fix: findings ride on the next package of the lane.
5. **The local lane sits idle.** S13-P12, S13-P13 and S18-P01 sat ready. Fix: each operator brief ends with the local lane's next one or two steps.
6. **Budget, not cadence.** Hourly since 2026-12-04 04:05 UTC (MODEL_POLICY §3, "Push to go live"). The critical lane goes first; a rate-limit rejection stops the cycle with no retry.

Unchanged: money-path work and its reviews on Opus `xhigh`; a reviewer never below the author; at most 2 agents at once; at most 2 packages per cycle, 1 on Opus.

## 5. Backlog edits (applied 2026-12-04, each with a note signed by Atlas)
- Order: S18 before S13, S15 after S16; S14-P09 first in S14; S13-P02 REVIEW since 2026-11-21.
- Closed and routed: S11-P03 DONE (replay trust to S06-P12; O1 and nit 11 to S11-P06; should-fix 4, the split ex-date rule and the tie-breaker to S13-P06; the T3 count to S06-P13; R3-7 to S17-P04; R9-1 to S17-P03). S12-P03 DONE (S4 and the cost-share threshold to S16's items; the $1-minimum question to S17-P07). S11-P08 DONE (M1's priced entries to S13-P08; the 1%-under-$1 rule to S17-P07). S13-P02's open choices to S13-P09.
- Parked, deferred, merged and slimmed as in section 2; S18-P04 no longer waits on S18-P02.
- New S06-P13: Kai (senior developer) + Sage (researcher), local.
- The operator's answers: GATE-I and S17-P06/P08 at 10 trading days (Q2); S16 no longer depends on GATE-D (Q3); S17-P05 and S17-P06 no longer depend on S13-P13 (Q4); the iMac chain stays on paper's path (Q1).
- `docs/DECISIONS.md`: a dated amendment under ADR-012 item 2a, PROPOSED until Juno's review.

**Held** (each needs another owner first):
- **AGENTS.md's real-money bullet** still names Gate D and no paper minimum: a session's edit was refused by the permission system, so the operator's own edit, or a reviewed change, brings it in line with the ADR-012 amendment.
- **S16's split into packages and GATE-D's BLOCKED NO-GO verdict** (docs/TEAM.md's rule): the planning tests (`tests/test_trello_sync.py`, `tests/test_team_queue.py`) read S16 as an epic and GATE-D as unblocked from the live plan. First a small package for Kai (senior developer) moves those tests to fixtures; then Atlas splits S16 (config guards and the over-$150 rule can be built early) and records the verdict.
- **The iMac over SSH**: see "Operator answers" above; nothing in the plan says "over SSH" until AGENTS.md and the role files' boundaries are changed by the operator and reviewed by Juno.
