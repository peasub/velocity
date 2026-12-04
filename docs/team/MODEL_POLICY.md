# Model policy: which model each job uses, and how the team paces the weekly budget

**Signed:** Atlas (project manager), 2026-11-03; effort added 2026-11-05. **Status:** model rules ACTIVE (the routine has used them since 2026-11-04 06:40 UTC). Effort rules apply now (operator's "split", 2026-11-05); Orion checked the effort choice on 2026-11-05 (ACCEPT WITH CHANGES; his four changes are in); Juno still reviews S00-P28 (the policy changes how every member works).
**Why:** the weekly limit ran out after about 1.5 of 7 days (work stopped 10-29 17:59 UTC; every hourly run since ended with "rate_limit: rejected (seven_day)"). The week before it stopped 10-22 to 10-28. The operator cannot buy a bigger plan (2026-10-28: "we dont have money to buy a better plan").

## Who decides what
- **Model choice is delegated.** Operator, 2026-11-03: "maybe ask the project manager Juno to decide which model to use to be more effiecnt with the token usage" and, in the Inbox, "get one of the team memeber like juno to select the right model to use the weekly token more effeicntly. is this possible". The project manager (Atlas) took it; Juno reviews it. Atlas may change this page; the weekly review (below) is when.
- **Effort is delegated to the project manager, and the CEO checks it.** Operator, 2026-11-05, on the S00-P28 card, answering "split or keep": "split.. use the best model and effort accoridng to the task pm think is best. double check the work with the ceo to make sure we are using the best resources". This replaces the standing "keep it at extra high" (2026-10-13) for agent effort. Atlas sets effort in section 2 within the floors there; Orion checks the choice (section 4).
- **Quote check (UNVERIFIED).** The Inbox quote above and the 2026-11-03 date of the "maybe ask the project manager" comment differ in other copies (the backlog note says 2026-11-04). A local session compares them with the card (`trello_sync.py --report --whole`); then every copy gets one text and one UTC date. The quotes on this page are not edited until then.
- **Nothing here lowers a safety rule.** Risk stays independent and final; money-path work gets the strongest model and an independent reviewer who is never on a weaker model or a lower effort than the author.

## 1. The routine's main model (Nova)
**Sonnet 5.5** (was Opus 5.5). Nova's session reads state, claims work with `team_queue.py` (the script does the claiming), starts agents, runs checks and commits. That is routing, not deep reasoning, and it runs every cycle, so it is the biggest steady cost. Sonnet is half the price of Opus (INFERRED from the API price list: Opus $4/$20, Sonnet $2/$10 per million tokens). Nova starts any agent that needs deep reasoning on Opus (section 2), so the thinking still happens on the stronger model. The routine's model is set on the routine itself (not in a role file); Nova's caller changes it. The routine has no effort setting (its stored settings hold only the model; checked 2026-11-05), so Nova's own session runs at the default and she keeps her own work lean (section 3, rule 5).

## 2. Model and effort per member
How to apply: Nova passes `model` and `effort` from this table on every Agent start. Role files get no model key (`tests/test_team_roster.py` pins their four frontmatter keys), so this page is where the choice lives. Levels: low, medium, high, xhigh, max.

**Fixed floors.** Atlas may change the table, never these:
1. Money-path code (`velocity/risk`, `velocity/broker`, `velocity/engine`, `velocity/ledger`, `velocity/config` limits, orders, reconciliation, Orchestrator rules), its tests, the design and ADRs on a gate or the $300 ceiling (D18), every review of it, pre-registrations, study verdicts, gate rulings and anything on the $300 ceiling: **Opus at `xhigh` at least**. This page calls all of it **floor-1 work**.
2. A reviewer is never on a weaker model or a lower effort than the author of the work reviewed. If the author ran at `xhigh`, so does the reviewer. Anyone who re-pins or edits a reviewer's role file (Ari for Juno's) works at the reviewer's tier or higher.
3. Nothing lowers a safety rule. Fable stays unused.
4. The weekly budget must last 7 days (it ran out in 1.5 days at hourly Opus `xhigh`).
5. Only the operator's own words, or an ADR that Juno has reviewed, may change a floor. Atlas may not.

**Rule of thumb:** strongest where a mistake costs money or evidence and nothing downstream catches it; cheaper where a check does (`--check`, the tests, Juno's review, the board sync).

| Member | Normal (model, effort) | Steps up to Opus `xhigh` when |
|---|---|---|
| Orion (CEO) | Sonnet, high | the review rules on a gate (the team's rulings only; gates D and J stay the operator's), the pre-test readiness report, or a change of priorities on the money path |
| Iris (secretary) | Haiku, low | minutes record an operator decision or quote: then Sonnet, medium (not Opus), so the words stay exact |
| Ari (agent resources) | Haiku, low (activation check); Sonnet, medium (weekly training) | re-pinning Juno's role file: Sonnet, high (Juno's tier, floor 2); otherwise never |
| Nova (scrum master) | Sonnet (the routine's main session; no effort setting, section 1) | never; she starts an Opus agent instead |
| Atlas (project manager) | Sonnet, high | splitting a money-path epic into packages (S13 broker, S14 reconciliation, S11 Orchestrator rules), because the acceptance criteria drive the tests; and recording a team gate verdict |
| Piper (board keeper) | Haiku, low (`--check` catches a bad edit) | the edit records an operator decision or quote, a gate status or a pre-registration hash: Sonnet, medium |
| Rowan (designer) | Sonnet, high | designing or changing risk, broker, orders, reconciliation, Orchestrator rules, or an ADR on a gate or the $300 ceiling (D18) |
| Kai (developer) | Sonnet, high | any floor-1 work (code in `velocity/risk`, `velocity/broker`, orders, reconciliation, Orchestrator rules, the D18 ceiling or gate checks); and every fix round on such code (for example S12-P02 runs on Opus) |
| Vera (tester) | Sonnet, high | tests for any floor-1 work (the veto and ceiling tests are the safety net) |
| Finch (extractor) | Sonnet, medium (the copied module's tests catch a bad copy) | the module is for any floor-1 code (risk, broker, orders, reconciliation, Orchestrator rules) (Haiku, low only for listing files, no code moves) |
| Sage (researcher) | Sonnet, medium | a note that a pre-registration or gate depends on |
| Quinn (thinker) | Sonnet, high (drafts) | **always** for a pre-registration (it is hashed and cannot be silently edited), a study verdict, overfitting checks, go/no-go (S08-P07), deflated Sharpe / PBO |
| Ellis (financial analyst) | Sonnet, high | his analysis feeds a study verdict or a gate |
| Remy (senior trader) | Sonnet, high | desk checks of entry/exit rules and risk limits (S11 and after) |
| Juno (reviewer) | Sonnet, high (docs, plan and board work) | **every review of money-path code, pre-registrations, study verdicts and gates**, and any review of work an author ran at `xhigh` (floor 2) |

**Is `max` worth it anywhere? No.** No job here needs more than `xhigh`, and `max` would spend the week faster for a gain nobody has measured here (INFERRED from the API guidance that `xhigh` is the setting for hard coding and long agentic work; UNVERIFIED for this project). Reconsider only if Juno traces a money-path defect that got past an `xhigh` author and an `xhigh` reviewer, and then for that one package.

**Fable 5.1** ($10/$50, 2.5 times Opus): **not used** by the routine or any member. It could only be started on the operator's explicit request for one named task.

**Tiers move on evidence.** If Juno traces defects to a member's model or effort twice in one week, that role moves up one step for the next week (effort one level first; then Haiku to Sonnet, Sonnet to Opus), and Atlas records it here. Orion sees the change in the weekly review. When a cut is undone, lever cuts (section 4) are restored first.

## 3. Pacing rules (no token counting needed)
1. **Cadence: every 3 hours, not hourly** (the routine's schedule is set on the routine). Idle runs stay seconds long: read `team_queue.py status`, and stop if nothing is ready or the run is rate-limited (no retry loops).
2. **Packages per cycle: at most 2, and at most 1 of them on Opus.** A third package waits for the next cycle.
3. **Agents: at most 2 at once** (unchanged) and, normally, author then reviewer one after the other. Briefs name the package id, files and acceptance criteria; agents read only what the package names, not the whole repo.
4. **Review rounds: at most 2 full rounds per package.** Round 1 is a full review; round 2 reviews only what changed. After a round-2 PASS WITH FIXES, Juno decides what is mechanical (wording, a missing test of a known shape, a doc correction). For mechanical fixes the author fixes and Nova checks them against Juno's list and closes the package. For floor-1 work, a pre-registration, a verdict, a gate ADR, `AGENTS.md` or a role file, Juno checks the fix diff herself instead (a diff check, not a new round), at the author's model and effort. A floor-1 defect found in round 2 gets one diff-only round 3 by Juno on Opus. Nothing else gets a round 3. A package that still fails goes BLOCKED to the blocker meeting; it does not loop.
5. **Nova does a small job herself** instead of starting an agent when it is a single-file edit of roughly 30 lines or fewer, a status or note change, a log line, a claim or a handback fix, and when writing the brief would cost about as much as the job. She never does floor-1 work, a review, or an edit of `AGENTS.md` or a role file herself (it must stay independent). Rule 2 counts build and review of one package as one package.
6. **Late-week priority.** From the fifth day of the window (Sunday), money-path Opus work (risk core, broker, reconciliation, study verdicts) goes first; routine and docs packages wait. This keeps the critical path moving if the budget gets tight.

**Push until the reset (2026-11-15 to 2026-11-18 05:00 UTC).** The weekly limit was reset early, and the operator said on 2026-11-15: "dont wait untill we had a extra reset to use are full 100% lets push till tuesday". Until 2026-11-18 05:00 UTC the routine runs **every hour** (cron `40 * * * *`, set by a local session) and rule 6 (late-week priority) is waived: take the next ready package every cycle. Unchanged: the floors in section 2, at most 2 agents at once, at most 2 packages per cycle (the routine's step 9), the review cap (rule 4), and stopping at once on a rate-limit rejection. At the reset a local session sets the cadence back to every 3 hours (`40 */3 * * *`), and the W47 weekly review decides the pacing for the new window (the budget ran out on day 3 of the last one). **Ended:** a local session set the routine back to every 3 hours (`40 */3 * * *`) at 2026-11-18 05:43 UTC; the next run was 06:40 UTC.

**Push to go live (from 2026-12-04).**
- **The operator's words** (local session, 2026-12-03 local time):
  - "haha we cant wait till dec 15 we gotta use the token run keep runing do not stop";
  - "keep pushing we need to depoly this project before end of this month. we need to go live i am tierd of waiting".
- **The change.** A local session set the routine to **every hour** (cron `40 * * * *`) at 2026-12-04 04:05 UTC. Rule 6 (late-week priority) is waived. Every cycle takes the next ready package on the go-live critical path (`docs/planning/FAST_TRACK_2026-12.md`).
- **Unchanged:**
  - the floors in section 2;
  - at most 2 agents at once and at most 2 packages per cycle;
  - the review cap (rule 4);
  - stopping at once on a rate-limit rejection.
- **The risk** (INFERRED): hourly cycles plus local Opus work can use up the weekly budget before its reset (Wednesday 05:00 UTC). If that happens, work pauses until the reset.
- **When it ends:** when the operator says so, or at the $300 test. The weekly review records how long the budget lasts.

## 4. Effort: the operator's decision (2026-11-05) and how it is applied
The team asked: may routine jobs run at lower effort while money-path work stays at `xhigh`? The operator answered **split** on the S00-P28 card, 2026-11-05, and went further: "split.. use the best model and effort accoridng to the task pm think is best. double check the work with the ceo to make sure we are using the best resources". So the project manager picks, and the CEO checks.

**What runs at which effort** (full table in section 2):
- **Opus, `xhigh`:** money-path code and its tests, every review of them, study verdicts and pre-registrations, gate rulings, the $300 ceiling. Nothing here goes lower.
- **Sonnet, `high`:** everyday engineering, design, planning, drafts and Juno's docs reviews (Kai, Vera, Rowan, Atlas, Quinn, Ellis, Remy, Orion, Juno).
- **Sonnet, `medium`:** routine work (Sage, Finch, Ari's training, Iris and Piper when they record the operator's words); Nova's own session has no effort setting (section 1).
- **Haiku, `low`:** mechanical jobs with a check behind them (Iris's plain minutes, Ari's activation check, Piper's plain board edits).
- **`max`:** not used.

**How Nova applies it.** On every Agent start she passes `effort` and `model` from section 2. The role files keep `effort: xhigh` as the fallback when a start passes none (the tests pin those files, so they do not change); a start that forgets the setting therefore runs at `xhigh` and costs more, so she never leaves it out. The routine's own session has no effort setting (section 1). If a model refuses the effort setting, Nova drops it, adds a `team.log` line, and Atlas fixes the table.

**Tight-budget lever.** If the budget runs short, lower non-floor-1 jobs one level first (high to medium, medium to low), author and reviewer together and never the reviewer lower than the author (floor 2), before any cut to the cadence in section 6. It never lowers a job in the step-up column or any review of floor-1 work. The floors in section 2 never move.

**The CEO's check.** Orion checked this page on 2026-11-05 (ACCEPT WITH CHANGES: pre-registrations under the floor, Piper steps up for the operator's words, Juno checks money-path fix diffs, the budget lever never cuts a step-up job), then at each weekly review: are we using the best resources for the budget? Atlas changes the table when Orion or Juno's evidence says so, and logs it.

## 5. Expected savings (all INFERRED, not measured)
Assumption: about 35% of the work stays on Opus, about 55% moves to Sonnet (half the price), about 10% moves to Haiku (about 1/40 of Opus).
- Model mix alone: about 0.6 of today's spend.
- A 3-hourly cycle with at most 2 packages and the review cap: about a third to a half of today's work volume.
- Together: roughly 0.2 to 0.3 of today's rate, near the one-fifth the week needs.
- Effort split (2026-11-05): Sonnet and Haiku jobs are about 45% of the spend left after the model mix; running them at high, medium or low instead of `xhigh` plausibly trims their tokens by 20% to 40% (a guess from the API guidance, not measured). That is a further 10% to 20% off, so roughly 0.17 to 0.27 of today's rate. The top end (0.27) is above the break-even of about 0.21 (1.5 days of 7), so the week could still end near day 5.6 (price PROVEN; weekly-limit use following price INFERRED). Opus work stays at `xhigh`, so it saves nothing there. Day 4 (Saturday 2026-11-07) is the first look at real numbers.
Coding speed is not the critical path; the evidence clocks (weekly SI2601 runs, test-dollar samples) are, and they are not slowed by this.

## 6. How we will know it works, and when this is reviewed
- **Main test:** work still landing on day 6 of the window (the window starts Wednesday 05:00 UTC; the first new window starts 2026-11-04, so day 6 is Monday 2026-11-09). At least one package commit that day, and no "rate_limit: rejected (seven_day)" before day 7.
- **Also tracked** (Iris puts them in the weekly minutes): the day and hour of the first rejection or "none"; packages DONE that week; money-path defects Juno traced to a lower-tier model.
- **Audit trail (PROPOSED, not built):** record the model and effort of each Agent start in the `team.log` line's `did` text (for example "model opus, effort xhigh"), so floor-1 starts can be audited. A later `--check` could flag a floor-1 package without them; `team_queue.py` is unchanged for now.
- **Check points.** The queue-driven weekly review fires on the first cycle of each ISO week: Mon 2026-11-09 (W46), then Mon 2026-11-16 (W47). So: the look on Sat 2026-11-07 (day 4) and the W46 weekly on 11-09 record the evidence so far; the main-test result is given by an Atlas/Iris check on Wed 2026-11-11, after day 7 ends at 05:00 UTC (not queue-driven); the full review is the W47 weekly review on Mon 2026-11-16, then every week.
- **Day-6 result (Mon 2026-11-09): passed.** 25 commits landed since 2026-11-09 00:00 UTC, package work among them, and no "rate_limit: rejected (seven_day)" was seen (INFERRED from `git log`; rejections are not logged in git). Day 7 is still to come.
- **Day-7 result (Wed 2026-11-11, Nova): passed.** Window 2026-11-04 05:00 to 2026-11-11 05:00 UTC: package commits landed every day through 11-10 22:33 UTC, and cycles still ran after day 7 began. No rejection was seen (INFERRED from `git log`; rejections are not logged in git). Per the rule below, loosening is Atlas's call at the W47 review; no cadence change made today.
- **If the budget runs out before day 6:** cut once more (cadence to every 4 hours, or 1 package per cycle), and ask the operator again about section 4.
- **If it is not exhausted by day 7 and no run was rejected:** loosen one step (cadence to every 2 hours). Do not loosen two steps at once.
