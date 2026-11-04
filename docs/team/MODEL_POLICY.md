# Model policy: which model each job uses, and how the team paces the weekly budget

**Signed:** Atlas (project manager), 2026-11-03. **Status:** ACTIVE once Nova's routine uses it; Juno to check it (the policy changes how every member works).
**Why:** the weekly limit ran out after about 1.5 of 7 days (work stopped 10-29 17:59 UTC; every hourly run since ended with "rate_limit: rejected (seven_day)"). The week before it stopped 10-22 to 10-28. The operator cannot buy a bigger plan (2026-10-28: "we dont have money to buy a better plan").

## Who decides what
- **Model choice is delegated.** Operator, 2026-11-03: "maybe ask the project manager Juno to decide which model to use to be more effiecnt with the token usage" and, in the Inbox, "get one of the team memeber like juno to select the right model to use the weekly token more effeicntly. is this possible". The project manager (Atlas) took it; Juno reviews it. Atlas may change this page; the weekly review (below) is when.
- **Effort is not delegated.** The operator's standing words are "keep it at extra high" (2026-10-13). Until the operator answers section 4, every agent still runs at `xhigh`. Section 4 is only a proposal.
- **Nothing here lowers a safety rule.** Risk stays independent and final; money-path work gets the strongest model and an independent reviewer who is never on a weaker model than the author.

## 1. The routine's main model (Nova)
**Sonnet 5.5** (was Opus 5.5). Nova's session reads state, claims work with `team_queue.py` (the script does the claiming), starts agents, runs checks and commits. That is routing, not deep reasoning, and it runs every cycle, so it is the biggest steady cost. Sonnet is half the price of Opus (INFERRED from the API price list: Opus $4/$20, Sonnet $2/$10 per million tokens). Nova starts any agent that needs deep reasoning on Opus (section 2), so the thinking still happens on the stronger model. The routine's model is set on the routine itself (not in a role file); Nova's caller changes it.

## 2. Model per member
How to apply: Nova passes `model` (and `effort`) on every Agent start. Role files get no model key (`tests/test_team_roster.py` pins their four frontmatter keys), so this page is where the choice lives.

| Member | Normal model | Steps up to Opus when |
|---|---|---|
| Orion (CEO) | Sonnet | the review rules on a gate (D-J), the pre-test readiness report, or a change of priorities on the money path |
| Iris (secretary) | Haiku | minutes record an operator decision or quote (then Sonnet, so the words stay exact) |
| Ari (agent resources) | Haiku for the activation check; Sonnet for the weekly training | never |
| Nova (scrum master) | Sonnet (routine's main model) | never; she starts an Opus agent instead |
| Atlas (project manager) | Sonnet | splitting a money-path epic into packages (S13 broker, S14 reconciliation, S11 Orchestrator rules), because the acceptance criteria drive the tests |
| Piper (board keeper) | Haiku (`--check` catches a bad edit) | never |
| Rowan (designer) | Sonnet | designing or changing risk, broker, orders, reconciliation, Orchestrator rules, or an ADR on a gate or the $300 ceiling (D18) |
| Kai (developer) | Sonnet | code in `velocity/risk`, `velocity/broker`, orders, reconciliation, the D18 ceiling or gate checks; and every fix round on such code (S12-P02 is Opus) |
| Vera (tester) | Sonnet | tests for the same money-path code (the veto and ceiling tests are the safety net) |
| Finch (extractor) | Sonnet | never (Haiku only for listing files, no code moves) |
| Sage (researcher) | Sonnet | a note that a pre-registration or gate depends on |
| Quinn (thinker) | Sonnet for drafts | **always Opus for a study verdict**, overfitting checks and go/no-go (S08-P07), deflated Sharpe / PBO |
| Ellis (financial analyst) | Sonnet | his analysis feeds a study verdict or a gate |
| Remy (senior trader) | Sonnet | desk checks of entry/exit rules and risk limits (S11 and after) |
| Juno (reviewer) | Sonnet for docs, plan and board work | **Opus for every review of money-path code, study verdicts and gates**; rule: the reviewer's model is never weaker than the author's |

**Fable 5.1** ($10/$50, 2.5 times Opus): **not used** by the routine or any member. It could only be started on the operator's explicit request for one named task.

**Tiers move on evidence.** If Juno traces defects to a member's model tier twice in one week, that role moves up one tier for the next week (Haiku to Sonnet, Sonnet to Opus), and Atlas records it here.

## 3. Pacing rules (no token counting needed)
1. **Cadence: every 3 hours, not hourly** (the routine's schedule is set on the routine). Idle runs stay seconds long: read `team_queue.py status`, and stop if nothing is ready or the run is rate-limited (no retry loops).
2. **Packages per cycle: at most 2, and at most 1 of them on Opus.** A third package waits for the next cycle.
3. **Agents: at most 2 at once** (unchanged) and, normally, author then reviewer one after the other. Briefs name the package id, files and acceptance criteria; agents read only what the package names, not the whole repo.
4. **Review rounds: at most 2 full rounds per package.** Round 1 is a full review. Round 2 reviews only what changed. If round 2 says PASS WITH FIXES and the fixes are mechanical (wording, a missing test of a known shape, a doc correction), the author fixes and Nova checks the fix against Juno's list, then closes it: no round 3. A defect on the money path in round 2 gets one diff-only round 3 by Juno on Opus. A package that still fails goes BLOCKED to the blocker meeting; it does not loop.
5. **Nova does a small job herself** instead of starting an agent when it is a single-file edit of roughly 30 lines or fewer, a status or note change, a log line, a claim or a handback fix, and when writing the brief would cost about as much as the job. She never does money-path code, a study verdict or a review herself (it must stay independent).
6. **Late-week priority.** From the fifth day of the window (Sunday), money-path Opus work (risk core, broker, reconciliation, study verdicts) goes first; routine and docs packages wait. This keeps the critical path moving if the budget gets tight.

## 4. Effort proposal: the operator's decision, not the team's
Nothing changes until the operator answers. Until then everything runs at `xhigh`.

> **Question for the operator:** the team spends most of its budget on `xhigh` thinking even for routine jobs (minutes, board updates, docs). May the team run the **routine jobs at `medium`** and keep **money-path code, reviews of it, and study verdicts at `xhigh`**? Reply **split** to say yes, or **keep** to leave everything at extra high.

If "split": every Haiku and Sonnet job runs at `medium`; every Opus job stays `xhigh`. The API guidance is that lower effort cuts tokens a lot and often holds quality for routine work, while `xhigh` repays its cost on hard coding and long agentic work.

## 5. Expected savings (all INFERRED, not measured)
Assumption: about 35% of the work stays on Opus, about 55% moves to Sonnet (half the price), about 10% moves to Haiku (about 1/40 of Opus).
- Model mix alone: about 0.6 of today's spend.
- A 3-hourly cycle with at most 2 packages and the review cap: about a third to a half of today's work volume.
- Together: roughly 0.2 to 0.3 of today's rate, near the one-fifth the week needs. If the operator answers "split", a further cut on the Sonnet and Haiku jobs (size unknown).
Coding speed is not the critical path; the evidence clocks (weekly SI2601 runs, test-dollar samples) are, and they are not slowed by this.

## 6. How we will know it works, and when this is reviewed
- **Main test:** work still landing on day 6 of the window (the window starts Wednesday 05:00 UTC; the first new window starts 2026-11-04, so day 6 is Monday 2026-11-09). At least one package commit that day, and no "rate_limit: rejected (seven_day)" before day 7.
- **Also tracked** (Iris puts them in the weekly minutes): the day and hour of the first rejection or "none"; packages DONE that week; money-path defects Juno traced to a lower-tier model.
- **Check points:** a short look on Saturday 2026-11-07 (day 4); the full review at the weekly review on or after Wednesday 2026-11-11, then every week.
- **If the budget runs out before day 6:** cut once more (cadence to every 4 hours, or 1 package per cycle), and ask the operator again about section 4.
- **If it is not exhausted by day 7 and no run was rejected:** loosen one step (cadence to every 2 hours). Do not loosen two steps at once.
