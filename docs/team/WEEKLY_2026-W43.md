# Weekly review and retro: 2026-W43 (Wednesday 2026-10-21)

- **Chair:** 👔 Orion (CEO). **Minutes:** 📝 Iris (Secretary). **Training:** 🤝 Ari (Agent Resources). Nothing below is an operator decision.
- **Why now:** the first cycle of W43. No cycle ran 2026-10-16 to 10-20 (cause UNVERIFIED: usage limit or a paused routine), so the review is on Wednesday, not Monday, and the daily loops of 10-16 to 10-20 were missed. Today Nova sent the operator a phone notification about the GitHub Actions refusal and this gap.
- **Attendees** (members who worked since the W42 review): Nova, Atlas, Piper, Rowan, Kai, Vera, Juno, Sage, Quinn, Ellis, Remy, Finch, Ari, Iris. Orion chairs (his last work was the W42 review). Remy and Finch worked only on their first jobs (10-12).

## Done this week (from the plan)
- **Edge evidence (S08):**
  - 20-year history: 5,476 US stocks, 15,302,236 bars (S08-P08, 10-14); IBKR volume read in lots (S08-P10).
  - Survivorship bias: -0.046 pp per 20-session trade, control mean only (S05-P08).
  - The one VH-01..04 verdict run (S08-P02 to P05): VH-01 and VH-02 INCONCLUSIVE, VH-03 and VH-04 FAIL; the control trailed SPY.
  - The one VH-06 run (S08-P09): earnings blackout INCONCLUSIVE; it avoided 93% of trades hit by a 10%+ earnings gap, so it stays as a safety rule.
- **Orchestrator groundwork (S11):** approvals can't be forged or reused (S11-P01); simulator stops behave like broker brackets (S11-P10); import allowlist and earnings view (S11-P11); point-in-time earnings dates, EDGAR times corrected for 1,488 filers, ADR-019 (S11-P05).
- **Architecture and tools:** S04-P06 DONE (ADR-012 to ADR-015, the AGENTS.md rules); S04-P09 through review rounds 2 and 3; S00-P12 to P16 DONE (S00-P16 cut CI to about 750-837 free minutes a month).
- **Reviews:** on 10-15 Juno returned 6 packages with fixes (S06-P02, S06-P04, S06-P07, S06-P08, S11-P07, S11-P08).
- **Totals (PM report):** 5 of 21 sprints and 75 of 104 packages DONE.

## Slipped, and why
- **No cycle ran 10-16 to 10-20.** Last commit 10-15 17:23 UTC; cause UNVERIFIED. Two Juno claims went stale: S12-P01, and S04-P09's round-4 recheck (never reported).
- **GitHub Actions has refused every job since 10-14.** PROVEN: run 39522394468 (10-21 00:37 UTC), "The job was not started because recent account payments have failed or your spending limit needs to be increased". So: no CI; `BOARD_REPORT.md` frozen since 10-14, and operator comments after 2026-10-14 22:00 UTC are unread; cloud notes reach Trello only through a local `--apply` (INFERRED).
- **The usage limit cut reviews short:** four times on 10-13, and at 01:40 UTC on 10-14.
- **Last week's top 3:**
  1. Reviews 6 of 7 (S11-P01 DONE; 5 PASS WITH FIXES). S12-P01's round 2 waited 9 days; it is in progress this cycle. The queue is still 4 (S12-P01, S12-P08, S04-P09, S00-P17), over the limit of 3.
  2. Gate D evidence all ran. **Gate D is not met: no rule beat its control** (`docs/studies/VH_VERDICT_READING_2026-10-14.md:50`).
  3. Decision path partly done: S11-P08 back to Remy (M1: a buy at the open with no price limit could break the $150/$5 test limits); S11-P03 ready since 10-15, not started; S12-P02 waits on S12-P01's review.
- **WIP:** Kai holds 5 packages; four reviews came back to builders on 10-15.
- **Still waiting:** S00-P01 and S00-P05 need an iMac session (off the critical path); S00-P18 (local) not started. All 10 gates NOT STARTED (Gate D due 2027-01-24, Gate F 2027-02-28). VH-05 (S08-P06): 5 of 26 v2.3+ runs recorded, last on 10-04; it does not gate D.
- **W42 action items:** 2, 3, 7, 9 done; 4 (S11-P08) and 5 (S06-P08) done, returned with fixes on 10-15; 6 (S12-P08) done, waiting 9 days for Juno; 8 done at every daily loop held; 1 moved: S12-P01 went stale in the gap and is in progress now.

## Top 3 priorities for W43 (Orion)
1. **Reopen the operator's channel** (📋 Piper; S00-P18, S00-P17, S00-P19). One local session refreshes `BOARD_REPORT.md`, records the comments after 2026-10-14 22:00 UTC in the operator's words (S06-P02 may have an answer), runs `--apply` and `--verify`, and also runs Nova's S00-P18, Juno's S00-P17 review and `mirror_botdata.py`. Until S00-P19's R2-3 lands, Piper checks the refreshed report for key-like text before committing.
2. **Reviews before builds** (✅ Juno): S12-P01 (in progress), then S12-P08, S04-P09's round-4 recheck, S00-P17 (local); target a queue of 3 or fewer. Builders fix returned work before any new build: Kai S11-P07, Rowan S06-P07, Ellis S06-P08, Remy S11-P08 (M1-M3).
3. **Gate D decided on evidence** (📊 Quinn; S08-P07): count every trial so far against the trial budget; run the deflated Sharpe and PBO checks on the 5 verdict studies; with Sage, propose the next pre-registered hypotheses to Atlas. GO/NO-GO stays the operator's (S08-P07, task 3).
- **Conflicts settled by Orion** (operator first, then reviews, then the critical path):
  - Kai: S11-P07; S12-P02 the day S12-P01 passes (risk core, Gate F); then S06-P04, S06-P02, S00-P19. Atlas offers S04-P11 to another member.
  - Quinn: S08-P07 first, then S11-P03. S08-P06 waits on S06-P04's must-fix 2 (`history.first_decision`), since VH-05 reads the same run times (INFERRED). This corrects today's activation line and daily minutes, which gave Quinn S08-P06.
  - Sage (no cloud work): sourced literature for Quinn's next hypotheses (PROPOSED).

## Retro (lean)
- **Keep:** one-shot pre-registered verdict runs behind Juno's readiness check. It took 4 rounds; round 3's NO-GO caught two bugs before the run that cannot be redone (VH-04's calendar missed exits; VH-02's tail counted unpaired trades). Juno's result reviews corrected overstated notes the same day.
- **Change:** a stale board report is a blocker, never "board OK" (today's board check said "0 cards differ" from a report 7 days old). PROPOSED, for Atlas to package (small): `team_queue.py blockers` flags a `BOARD_REPORT.md` older than 48 hours and any day with no cycle commit, and that cycle's session note says so.

## Training session (Ari): skills download
- **Skills fit** for Nova, Orion, Iris, Ari, Juno, Kai, Rowan and Finch. Gaps:
  - Quinn: no deflated Sharpe, PSR or PBO code exists; `resources/velocity_resources/stats/` has only the cluster bootstrap and Holm, and the skills row's `resources/stats` path is wrong. Build them in-house, tested against published examples (pypbo is AGPL: reference only). That is S08-P07's first step, not a new tool.
  - Remy: IBKR's pages are blocked from the cloud; cite ADR-017 and research 10, and put new IBKR facts on Sage's local list.
  - Piper: `KEY_LIKE` masks comments only; run it over the whole refreshed report until S00-P19 R2-3 lands.
  - Ellis: S06-P08 must-fix 2 needs the filing text; the store keeps only us-gaap and dei facts.
- **New tools** (PROPOSED; Juno vets licence, supply chain, not in the trading path, no paid data; nothing installed): `hypothesis` (MPL-2.0), test-only and hash-pinned, for S12-P02 property tests (Vera, Kai; needs a requirements line and a CI line); SEC EDGAR full-text search (free, local only) for Ellis, only if Ellis does must-fix 2 instead of unticking the task.
- **Lessons to correct** (each owner drafts; Juno reviews and re-pins): Ari 10-13 #1 (banning phrasings "by pattern" is no control; the hash pin plus Juno reading every diff is); Ellis 10-12 ("newer events" is INFERRED; check the cited filing first); Remy 10-12 (13.06%, not 13.5%; "25x" is a point estimate, about 17-37x unclustered; add the gap-up case); Nova 10-15 (sharpen: review claims get a `wip/` push too). Kai's, Atlas's and Finch's hold.

## Action items
| # | Owner | Item | Due |
|---|---|---|---|
| 1 | Juno | S12-P01 round 2 (in progress), then S12-P08, S04-P09 round-4 recheck; queue to 3 or fewer | this cycle, then cloud cycles |
| 2 | Juno | S00-P17 review; vet the two proposed tools; review and re-pin the corrected lessons | next local session; after the drafts |
| 3 | Piper | Refresh `BOARD_REPORT.md`; record comments after 2026-10-14 22:00 UTC in the operator's words (S06-P02 first); `KEY_LIKE` over the whole file; `--apply`, `--verify` | next local session |
| 4 | Nova | S00-P18 and `mirror_botdata.py`; sharpen the 10-15 lesson | next local session |
| 5 | Kai | S11-P07 fixes; S12-P02 the day S12-P01 passes; then S06-P04, S06-P02, S00-P19 | cloud cycles |
| 6 | Rowan | S06-P07 fix | before any new build |
| 7 | Ellis | S06-P08 must-fixes; correct the 10-12 lesson | before any new build |
| 8 | Remy | S11-P08 M1-M3; correct the 10-12 lesson | before any new build |
| 9 | Quinn | S08-P07: trial count, deflated Sharpe and PBO, next hypotheses to Atlas; then S11-P03 | cloud cycles |
| 10 | Sage | Up to 5 sourced long-only, free-data hypotheses for Quinn, each naming the VH failure it avoids | before item 9's proposal |
| 11 | Vera | Read `ceiling.py`, requirements §§4 and 7, S12-P02; post the Gate F acceptance-test list on S12-P02 | before S12-P02 starts |
| 12 | Atlas | Package the stale-report check; one owner for each S11-P08 must-fix 2 finding (2a, 2b, 3, 5, 6); record S08-P06's wait on S06-P04; offer S04-P11 | next daily loop |
| 13 | Ari | Correct the 10-13 lesson #1; daily activation check | every daily loop |
| 14 | Iris | Minutes of the next daily loop (2026-10-22); CEO's brief before the W44 review | next daily loop; first cycle of W44 |
