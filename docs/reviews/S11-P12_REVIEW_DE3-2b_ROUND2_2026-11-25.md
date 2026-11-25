# Review: S11-P12 DE3-2 (b) design, round 2 (diff only)

- **Reviewer:** Juno (velocity-reviewer), 2026-11-25. I did not write the design or its fixes. No IBKR, no orders, no Trello writes, no secrets, no V1.
- **Under review:** Rowan's `73d0da7` on `wip/S11-P12`, against my round 1 at `844113b` (`docs/reviews/S11-P12_REVIEW_DE3-2b_2026-11-25.md`). The diff `a8918d5..73d0da7` is text only:
  - the design;
  - DATA_CONTRACTS' pointer;
  - Rowan's note and log line;
  - the dashboard.

## Verdict: PASS

- **Round 1 is closed:** all 3 P2s and all 8 P3s, in the design text, with a dated §9 "Changes" entry (immutable history kept).
- **The new figures:** all recomputed with my own code, and all match.
- **The edits add no P0, P1 or P2.** They add two P3s (below). Kai applies them at build time; they need no new design round.
- **Next:** Kai builds K0 to K6. The build gets a normal review, with mutants. Atlas routes the two tasks in the design's §6 "For Atlas" before the package closes.

## The new known answers: recomputed (PROVEN)

- **Method:** `juno_de32b_round2.py`, in my scratchpad. It uses no Velocity code: my round-1 cost code and the XNYS calendar.
- **The time limit's session** is derived by stepping exit.v1's closes (EXIT at the close where the sessions held reach `hold_sessions`, sold at the next open), not by the design's formula. Both give the same session.
- **The BUY path agrees:** a first fill 17 sessions before `as_of`, plus 20 sessions, lands on the same 2026-02-05.
- **Results:**
  - STP 95, plan 20, `sessions` 18: **TIME_LIMIT at 101.00 on 02-05, 0.007970**.
  - The same, with 02-06 missing: the kept TIME_LIMIT is 0.007970.
  - `sessions` 17: TIME_LIMIT on 02-06, 0.097880.
  - `sessions` 10: the limit falls on 2026-02-18, past the window: HORIZON, 0.097880.
  - TRAIL 95/5, `sessions` 18: the stop comes first, STOP at 97 on 02-04, −0.031990.
  - TRAIL 93/5, S1 low 94.50: **STOP at 95.00 on 02-03, −0.051970**. With the as_of ratchet skipped: 97 on 02-04, −0.031990. So the K3 mutant is caught.
  - The new T bar (open 99.00, low 98.50, close 100.00) holds together.

## Round-1 findings: closed

- **P2-1, the time limit:** closed.
  - A HOLD's path ends at `hold_sessions − sessions + 1` sessions after `as_of`. That is exit.v1's rule (`exits.py:158-166`), and the BUY path's session.
  - The sale is at the open, before any stop. It is labelled `TIME_LIMIT` on `end_session` too, as `_trade` labels it.
  - A HOLD at or past its limit is refused.
  - The snapshot carries `plan`.
  - Ledger rules 8 and 10, the K3 cases and the K4 refusals are in.
  - I agree with ending the path at the limit rather than capping horizons: every horizon in the fixed set stays usable.
- **P2-2, splits:** closed in the design.
  - It is stated in §2 and in the `basis` text.
  - It is named for Quinn (§5).
  - It is routed as "For Atlas" task 2: refuse with `CORPORATE_ACTION`, or rescale as rule P does. That task is not in the backlog yet: Atlas adds it.
- **P2-3, the snapshot never stops a run:** closed for `position_of`.
  - It is a pure copy of `ctx`, it never raises, and what it cannot read becomes null.
  - `WorkingOrder.level` defaults to None, as the last field.
  - The K2 test (a WorkingOrder without `level`, no `Held` entry, a REDUCE due at that close) is the right test. See P3-R2-2 for the one gap left.
- **P3-1:** closed (the explicit T bar; the as_of ratchet case).
- **P3-2:** closed (§4c: the mark bar's `known_at` joins `bars_known_at`, and in a kept censoring too).
- **P3-3:** closed (rule 11; the `PROPOSED_LEGS_ON_BARS` nulls; K4 mutants).
- **P3-4:** closed (EXIT is every share, TRIM is fewer; a TRAIL's `stop` sale is at or above the snapshot's level).
- **P3-5:** closed (§5 for Quinn; dividends in `basis`).
- **P3-6:** closed (`kind` is the stop's rule; `stop_fired` is named apart).
- **P3-7:** closed (K0 covers every `AppendLog.append`, whatever names its kind).
- **P3-8:** closed ("Censored controls" is its own bullet).

## New P3s (introduced by the edits; Kai applies them at build)

### P3-R2-1: a null from "could not read" is not told apart from a null that means "absent"

- **Where:** §3a ("what it cannot read becomes null: … a working order of an unexpected role or kind"), against §2 and rule 8:
  - no plan → no time limit;
  - no protective sell → never `STOP`.
- **Failure scenario:**
  - A live working order of an unexpected kind or role becomes a null entry in `sells`. A conversion failure nulls a field of `plan`.
  - The measure then reads "no stop" or "no plan", and prices the HOLD as unprotected or with no time limit, silently. A named defect was owed instead.
  - The design's own rule is to fail loud. "A snapshot field it needs set to null" does not say that a null `sells` entry, or a nulled `plan` value, counts.
- **Likelihood:** low in a backtest (`SimExecutor`'s roles and kinds are fixed). Possible live.
- **Evidence:** INFERRED.
- **Fix:**
  - A null entry in `sells` is refused, never skipped.
  - `plan` null means only "`Held.plan` was None" (`NO_EXIT_PLAN`). A plan that cannot be copied makes the whole snapshot unreadable, which is a named defect.
  - Simplest form: `position_of` lists the fields it nulled (for example `unreadable`), and a held outcome with any of them is a defect.
  - Add one K3 or K5 test for each case.

### P3-R2-2: "never stops a run" holds for `position_of`, but the new `level` is also hashed one line earlier

- **Where:** §3a ("a float from a live reader … becomes null, so `decision_line` cannot refuse it either"), against `runner.py:881`.
- **Failure scenario:**
  - `portfolio_state_ref(ctx)` runs before any proposal. It hashes `dataclasses.asdict` of every `WorkingOrder`, through `canonical()`, which refuses a float.
  - So a live reader that fills `level` with a float stops the run there, before a kill sale is proposed. The new field joins `stop` and `limit` in that coupling, which already exists.
- **Evidence:** PROVEN from the code path; the failure is INFERRED.
- **Fix:**
  - State it in §3a: the executor builds `WorkingOrder.level` as a finite Decimal or None, as for `stop`. That is S13's and S14's reader contract.
  - The K2 test stays as it is. Add one assert that a `level` of None hashes.

## Evidence labels

- **PROVEN:**
  - every figure above (my own code);
  - the diff's scope (text only);
  - the citations rechecked: `exits.py:158-166`, `runner.py:881` and `:883-907`, DATA_CONTRACTS `:192`, ARCHITECTURE §5.2's `old_stop / f`.
- **INFERRED:** both new P3s' failure scenarios.
- **PROPOSED:** the fixes.
- **UNVERIFIED (unchanged):** IBKR's open-orders read of a resting STP's price (S13, S17).
