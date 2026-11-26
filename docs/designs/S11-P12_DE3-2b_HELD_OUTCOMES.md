# S11-P12 · DE3-2 (b): outcomes for HOLD, TRIM and EXIT (design)

- **Status, 2026-11-26:** Juno's round 2 gave PASS at `188975e` (`docs/reviews/S11-P12_REVIEW_DE3-2b_ROUND2_2026-11-25.md`). Kai built it at `8755df3`. Juno's build review round 1 (`docs/reviews/S11-P12_REVIEW_DE3-2b_BUILD_2026-11-26.md`) gave PASS WITH FIXES; its five P3s are applied in fix round 1 (§9), and her diff check is pending. The two lines below are the design's first status, kept as written.
- **By:** Rowan (architect), 2026-11-25. **Status: PROPOSED.** Juno's round 1 (`docs/reviews/S11-P12_REVIEW_DE3-2b_2026-11-25.md`) gave PASS WITH FIXES. Its fixes are applied in this text and listed in §9 "Changes"; her diff check is pending. Nothing here is built.
- **Scope:** design only. No production code changes in this commit; Kai builds from §6.
- **Inputs read:** backlog S11-P12 task DE3-2 (b); `docs/DATA_CONTRACTS.md` §3 `outcome`; `velocity/engine/outcomes.py`; `velocity/ledger/outcome.py`; `velocity/engine/outcome_writer.py`; Juno's `docs/reviews/S11-P07_REVIEW_OUTCOMES_2026-11-19.md` DE3-2 and `docs/reviews/S11-P12_REVIEW_2026-11-25.md` P3-4, P3-5; requirements OR-3, OR-4, OR-6.
- **Decision rights:** an outcome is a research record. This is an engineering choice inside the requirements (requirements §8), so the team may accept it after Juno's review. No operator decision is needed (INFERRED; Juno checks).

## 1. What happens today (PROVEN, read at `4867211`)

- The ledger refuses any outcome whose action is not NO_TRADE, WATCH or BUY (`velocity/ledger/outcome.py:467`). The builder refuses HOLD, TRIM and EXIT with no `reason`, so they are never censored (`velocity/engine/outcomes.py:329-332`). The writer counts their pairs apart, in `Tally.held` (`velocity/engine/outcome_writer.py:72`, `:354-356`).
- **A HOLD carries no legs** (`velocity/orchestrator/exits.py:147-149`; entry.v1's `ALREADY_HELD` HOLD, `velocity/orchestrator/entry.py:283-286`). So a HOLD's own record never states its size.
- **Every EXIT and TRIM made today is one market-on-open (MOO), DAY exit leg:**
  - exit.v1 sells every share held (`exits.py:164`);
  - risk's kill sales sell the free shares, or REDUCE's excess (`velocity/risk/engine.py:557-559`);
  - a TRIM must be MOO (`velocity/orchestrator/types.py:192-196`).
  - The `Leg` type also allows a limit (LMT) exit, but no rule set proposes one.
- **The decision record has no position:**
  - `journal.decision_record` writes no holding, stop or opening BUY (`velocity/engine/journal.py:96-114`);
  - `portfolio_state_ref` only hashes them (`:73-80`).
- **A trailing stop's level is invisible outside the simulator:**
  - `WorkingOrder` has `stop` and `trail` but no high-water mark or current level (`types.py:203-217`);
  - `SimOrder.stop_level` is `high_water - trail` (`velocity/engine/fills.py:74-81`).
- **A decision sees the stop before that close's ratchet.** At a close, `run()` builds the context and journals the decisions (`velocity/engine/runner.py:879-894`), then calls `submit`, then `on_close`, where the ratchet happens (`:907-908`).
- **Nothing appends an outcome or a decision outside tests.**
  - Only `outcome_writer.py:222` calls `append("outcome", ...)`, and nothing calls `write_outcomes` except its test (grep, today).
  - DATA_CONTRACTS `:126` says nothing writes decisions to a ledger yet.

## 2. The measure (settles question 1)

**One principle.** A decision on a held position is measured on the shares it is about, over the usual window: from the open of `entry_session` to the open of `end_session`.
- The decision's path is **its own legs, plus the orders already resting at the broker, plus the plan's time limit**, exactly as a BUY's path is (`outcomes.py:17-18`). Nothing else the future may decide is included.
- The protective stop rests at the broker and fires with no new decision, so it is in a HOLD's path.
- **The time limit is in it too** (changed after Juno's P2-1). A BUY's own path already sells at `plan.hold_sessions`, which in the account is exit.v1's later EXIT. Without the limit, a HOLD at session 18 of 20 would be measured as held for a whole 20-session horizon, a hold Velocity never makes, since it sells 2 sessions later.
  - So a HOLD now follows the plan made at entry, as the BUY did (PRODUCT §6).
  - BUY and HOLD are then priced the same way, so the asymmetry is gone.
  - The cost: the time-limit EXIT is also measured in every HOLD before it. Each outcome answers its own question (§5), and outcomes are never summed.
- **Still left out, for BUY and HOLD alike:** the sale before an earnings release (it depends on calendar data learned later; `outcomes.py:66-67`, DATA_CONTRACTS `:192`), risk's kill sales, and any new opinion.

**Three returns for HOLD, TRIM and EXIT.** All three are on one quantity and one base (§3b). Each is net of the sale's costs, by `held_return`.

| return | path | end |
|---|---|---|
| `sell_next_open` (Juno's "sold at the next open") | the shares sold at `entry_session`'s open (MOO) | `NEXT_OPEN` |
| `hold_to_horizon` (OR-3's control) | the shares held, with no stop, and sold at `end_session`'s open | `HORIZON` |
| `decision`, for EXIT or TRIM | its exit leg on the bars: today always the MOO, so it equals `sell_next_open` fill for fill | `NEXT_OPEN` |
| `decision`, for HOLD | held under the position's resting protective stop (below), ratcheted by the engine's close rule, and sold at the open of the plan's time limit or of `end_session`, whichever comes first, unless the stop fired before. With no plan there is no time limit. With no stop and no limit inside the window, it equals `hold_to_horizon` | `STOP`, `TIME_LIMIT` or `HORIZON` |

**The HOLD path, step by step** (the engine's rules, as `_trade` applies them to a BUY's stop):
1. Start from the stop in the decision's `position` (§3a). For a TRAIL: high-water = `level + trail`, then apply `trail_after_close` with the decision session's own bar. The simulator ratchets after the decision (`runner.py:907-908`). Applying it again is harmless if the stop had already been raised for that close (`max` is idempotent).
2. **The time limit** (P2-1): with `position.plan` set, the plan sells at the open of the session `hold_sessions − sessions + 1` sessions after `as_of`.
   - This is exit.v1's rule: an EXIT at the close where the sessions held reach `hold_sessions`, sold at the next open (`exits.py:158-166`).
   - It is the same session a BUY's path uses: the open `hold_sessions` sessions after the first fill's session.
   - That sale is made at the open, before any stop (as `_trade` does). It is labelled `TIME_LIMIT`, on `end_session` too, as a BUY's path labels it.
   - A limit that falls after `end_session` does not apply.
3. On each session from `entry_session` to the session before the sale (the time limit's or `end_session`'s): check `fill_price(stop, bar)`. A hit sells at the stop, or at the open when the price gaps through it (`gap`), at the stop slippage. If it does not fire, ratchet at the close.
4. At `end_session` (when no time limit came first): whatever is still held is sold at the open, before any stop (DE3-3).

**What the differences say.** Compare only within one decision (DE3-6):
- EXIT or TRIM, `decision − hold_to_horizon`: the value of selling now against holding to the horizon. This is OR-3's judgement of the exit rules (TIME_LIMIT, EARNINGS_AHEAD, KILL_*).
- HOLD, `decision − sell_next_open`: the value of going on with the plan (its stop and time limit) against selling at the next open (Juno's starting point).
- HOLD, `decision − hold_to_horizon`: what the stop and the time limit did on this stretch.

**Compared with Juno's starting point (PROPOSED changes, for her review):**
- I keep her two measures.
- I add a third return to each record, so every held decision has the same three keys.
- The HOLD's own path keeps the resting stop and the plan's time limit. Without the stop, a HOLD would be measured as if its stop did not exist. Without the limit, it would be held past the sale Velocity makes (P2-1).

**Where the rule stops** (refused with no reason: a defect the tally names, never a censoring; fail loud):
- an exit leg that is not MOO (no rule set proposes one; designed when one does);
- more than one exit leg;
- an EXIT that is not every share held, or a TRIM that is not fewer (`Proposal` and `kill_sales` define them so; Juno's P3-4). A mismatch between `ctx.holdings` and risk's exposure shows here, and only the outcome is refused;
- a HOLD whose snapshot shows a stop that does not cover exactly the shares held, more than one stop, or any other sell working (an anomaly for reconciliation, not a measurable hold);
- a HOLD while a `stop_fired` sale is working (ARCHITECTURE §5.2 rule P; Juno's P3-6). This is a documented live state, not an anomaly: the stop has fired and its sale stands for it. The tally names it apart from the anomalies;
- a HOLD at or past its plan's time limit (`sessions ≥ hold_sessions` with no exit working; exit.v1 would have sold);
- a held decision with no `position`, with 0 shares, or with a snapshot field it needs set to null (§3a);
- a stop whose rule or level is unknown.

**Left out, and stated in `basis`:**
- the risk verdict (measured as proposed, as for a BUY);
- the 10% volume cap;
- the account's own fills;
- the sale before an earnings release, and risk's kill sales (above);
- **dividends:** the measure is price only (bars are not dividend-adjusted, DATA_CONTRACTS `:19`), so a dividend inside the window biases `HOLD − sell_next_open` down (Juno's P3-5);
- **splits** (Juno's P2-2): `IBKR:TRADES` bars are split-adjusted by IBKR when they are pulled (DATA_CONTRACTS `:19`, `:54`), and no corporate-action table or loader exists yet (`:58`).
  - So after a split inside the window, or after a re-pull restates history before a re-measure, the mark and the bars are on the new scale while `position.sells[].level` is on the old one.
  - At 2:1 the stop "gaps" at once, and the outcome books a loss of about 50%.
  - The ledger holds no bars and cannot see this. The builder cannot either, until corporate actions load.
  - This is pre-existing for a BUY's leg prices. HOLDs multiply the exposure: every held close, over windows of weeks.
  - Until the routed task (§6, "For Atlas") lands, a summary must flag or exclude windows with a split (§5).
- A HOLD and a TRIM, or a HOLD and a FLATTEN EXIT, at the same close (exit.v1 and risk's kill sale) are each measured on their own shares, so they overlap (§5).

## 3. The two open questions (settles question 2)

### 3a. The position's own stop and size: a snapshot on the decision record

- **The outcome never rebuilds a position.** It reads what the decision saw, which was known at `created_at` (no leakage). It gets that from a new `position` field on the decision record. The engine writes the field; decision code is unchanged.
- `position` is null when the security is not held at the close. Otherwise it holds:
  - `quantity`: shares held at the close (`ctx.holdings`);
  - `opened_by`, `opened`, `sessions`: from `Held` (the opening BUY, the session of its first fill, the sessions held), or null when the executor cannot place the position;
  - `plan` (P2-1): `Held.plan` as the BUY carried it (`version`, `hold_sessions`, `exit_before_release`), or null when it carried none (`NO_EXIT_PLAN`) and not named in `unreadable`. It sets a HOLD's time limit (§2), and a study can filter on it (§5: a field named in `unreadable` is unknown, never absent);
  - `sells`: every working sell in the security. Each has:
    - `leg`: `protective`, `exit` or `stop_fired`;
    - `kind`: **the stop's rule in both sim and live** (Juno's P3-6). `TRAIL` means raised at each close to the highest close less `trail`; `STP` means fixed. Live, the order at IBKR is a SELL STP that stands for a TRAIL, so its `kind` is `TRAIL`. A non-stop sell has its order type (`MOO`, `LMT`);
    - `quantity`;
    - `level`: a stop's trigger price resting at the close, before that close's ratchet;
    - `limit` and `trail`.
- **Where the snapshot comes from:**
  - **DEV and BACKTEST:** `SimExecutor`. It needs one new field, `WorkingOrder.level`, filled from `SimOrder.stop_level`. `portfolio_state_ref` then covers it too.
  - **PAPER and LIVE: S14's job.** S14 rebuilds positions from the ledger.
    - The stop's rule (`kind`, `trail`) is the opening BUY's protective leg as approved. The live order is a SELL STP that Velocity raises daily by amend (ADR-017 rules 4 and 6), which is the TRAIL rule on closes, so sim and live stay at parity.
    - `level` is the STP price IBKR holds, from the open-orders read. IBKR is truth for what rests.
  - Until S14 builds this, a PAPER or LIVE HOLD's stop rule or level is null, so its outcome is a defect, never measured with a guessed stop.
- **Size:**
  - HOLD: `position.quantity` (`quantity_basis` `HELD`).
  - TRIM and EXIT: the exit leg's quantity (`DECISION`). An EXIT's is `position.quantity`, a TRIM's is fewer (P3-4). This is "for the shares it sold", Juno's words.
- **Safety: the snapshot can never stop a run** (Juno's P2-3). `journal.position_of(ctx, sid)` runs inside the loop before `risk.review`, so a raise there would stop the close's decision lines and every submit, a kill switch's FLATTEN or REDUCE sale included (`runner.py:883-907`). So:
  - **It never raises.** It is a pure copy of `ctx`: it reads only the frozen fields of `ctx.holdings`, `ctx.positions` and `ctx.working`, and it never calls the executor or a view.
  - **What it cannot read becomes null:** a missing `Held`, a working order of an unexpected role or kind, or a `level` the executor did not give. Every value it writes is one the ledger's `stored()` takes (`int`, `str`, date, finite `Decimal`, `bool`, None). A value of any other type (a float from a live reader, say) becomes null, so `decision_line` cannot refuse it either. A null the measure needs makes the outcome a named defect, later.
  - **`WorkingOrder.level` defaults to None**, as the last field, so every existing constructor, a live reader's included, still works and gives a null level.
  - **The decision record is never refused over `position`.** It is not added to `REQUIRED["decision"]`, and there is no new decision-level check. Only the later outcome is refused.
  - K2 tests this (§6).

### 3b. The base: the decision close's mark

- **Base** = `q ×` the close of `as_of` (`mark: {session: as_of, price: close}`): the value at stake when the decision was made. The mark's bar must be usable (`usable_bar`). A missing one is `MISSING_BAR`, a flagged one `BAR_NOT_OK`, both censorable.
- **Formula** (new, in `velocity/ledger/outcome.py`, one formula for builder and ledger):
  - `held_return(q, mark, sell_session, sell_price, schedule, *, stop)` = (q × the sale price after slippage − the sale's fees) / (q × mark) − 1, rounded half up to 6 places;
  - the sale half is `net_return`'s own, shared as one helper; `net_return` is unchanged.
- **Why not `net_return` as it stands** (Juno said "the same net_return"; this is the one departure): its denominator is a buy's outlay, and a held position buys nothing in the window. A phantom buy would charge every held return a commission and slippage that never happen.
  - At D18 size this is not small. A 3-share round trip at $100.00 on one session returns −0.008662 with the default `Schedule` (PROVEN, run today).
  - The buy half is $1.30 on $300 (0.43 percentage points: the $1.00 minimum and 10 bp slippage; PROVEN by arithmetic from `costs.py`).
- **Alternatives rejected:**
  - **The position's cost basis:** it mixes P&L from before the decision into the decision's outcome. It also needs fills, which a backtest journal does not hold.
  - **The next open:** within one decision it changes only the scale of the differences, so it is equivalent there. But it is not known when the decision is made, and it hides the overnight gap that a decision at the close always takes.

## 4. Record, ledger, builder and writer changes (settles question 3)

### 4a. Schema: a dated v1 amendment, not v2

- **Reason:** no ledger outside tests holds an outcome or a decision (§1). The 2026-11-19 amendment set the precedent: `status` and `censored` were added to v1 before anything appended (DATA_CONTRACTS `:172`). A v2 would add a reader branch for a v1 that no file contains.
- **Precondition, checked when built** (K0, widened after Juno's P3-7: a search for the literal strings alone misses `append(KIND, …)` and `append(journal.KIND, …)`):
  - no caller of `write_outcomes` outside tests;
  - no `.append(` on an `AppendLog` outside tests that can write a `decision` or an `outcome`: whatever its first argument is (a literal, `KIND`, `journal.KIND`, any name), in every file under `velocity/` and `scripts/` that imports or receives an `AppendLog`. Each hit is read by hand and listed in the build note.
  - If S14-P01's wiring lands first, the change becomes `velocity.outcome.v2` (and `velocity.decision.v2` if needed). Kai stops and tells Rowan and Juno.
- **`velocity.decision.v1`, amended 2026-11-25 (PROPOSED):** adds `position` (§3a).
- **`velocity.outcome.v1`, amended 2026-11-25 (PROPOSED):**
  - New fields, added to `FIELDS` (= `REQUIRED["outcome"]`):
    - `mark`: `{session, price}`. Set exactly when the record prices a return (MEASURED, or a censoring that keeps a path); null otherwise and for every NO_TRADE, WATCH or BUY. It joins `MONEY`.
    - `position`: the decision's `position`, copied (the record names what it was priced with, as it does with `costs`). Null for NO_TRADE, WATCH and BUY.
  - New values:
    - `action`: all six;
    - `basis`: `HELD_ON_BARS` for HOLD, TRIM and EXIT, and `PROPOSED_LEGS_ON_BARS` as today for the others. `HELD_ON_BARS` means: "the shares the decision is about, from its close's mark. For an EXIT or TRIM its exit leg; for a HOLD the position's resting stop and its plan's time limit. Worked on the bars by the engine's fill rules, prices only. Not the sale before a release, a kill sale, dividends or splits (§2)";
    - `quantity_basis`: `HELD`;
    - `returns` and `paths` keys for `HELD_ON_BARS`: `decision`, `sell_next_open`, `hold_to_horizon`;
    - path end: `NEXT_OPEN` (a HOLD also uses the existing `STOP`, `TIME_LIMIT` and `HORIZON`).
  - A held path has `entry` null and an `exit` fill.
  - `notional` is null.

### 4b. Ledger checks (`check_outcome`, a `HELD_ON_BARS` branch)

**The decision:**
1. The action is HOLD, TRIM or EXIT, and `basis` is `HELD_ON_BARS`. Any other pairing is refused both ways.
2. `position` is not null and equals the decision's `position`, compared in stored form. `position.quantity` is an int of at least 1.

**The mark and the size:**

3. `mark.session` is `as_of`, and `mark.price` is a finite Decimal above 0.
4. Quantity:
   - HOLD: `quantity` is `position.quantity` with basis `HELD`;
   - TRIM and EXIT: `quantity` is the one exit leg's quantity, with basis `DECISION`. The leg is MOO. An EXIT's quantity equals `position.quantity`; a TRIM's is below it (P3-4).
   - `notional` is null.

**Costs and returns:**

5. `costs` is no cheaper than the run's schedule outside DEV and BACKTEST (DE3-5, unchanged).
6. Each return is exactly 6 places and equals `held_return` of its own path's `exit` fill, at `quantity`, `mark.price` and `costs` (stop slippage for `STOP`).

**The paths:**

7. `sell_next_open` ends `NEXT_OPEN`, sold at `entry_session`'s `open`. `hold_to_horizon` ends `HORIZON`, sold at `end_session`'s `open`.
8. The decision path:
   - EXIT and TRIM: equal to `sell_next_open`, path and return.
   - **HOLD, the time limit** (P2-1). With `position.plan` set, the limit's session is `hold_sessions − sessions + 1` sessions after `as_of`. `sessions` must be below `hold_sessions`.
     - The path ends `TIME_LIMIT`, at that session's `open`, when that session is at or before `end_session`.
     - It may end `HORIZON` only when that session is after `end_session`, or when there is no plan.
     - A `STOP` sale comes before the limit's session.
   - **HOLD, the stop.** With no protective sell in `position.sells`, the path is never `STOP`.
     - A `STOP` sale has `how` `stop` or `gap`, and comes from `entry_session` to before `end_session` (and before the limit).
     - For a STP: at or under its level, and exactly at it for `how` `stop`.
     - For a TRAIL with `how` `stop`: at or above the snapshot's level, since the level never falls (P3-4). A TRAIL's `gap` price is not bounded: the ledger cannot see the closes; a replay re-checks it.
   - HOLD with neither a stop nor a limit inside the window: equal to `hold_to_horizon`. A `HORIZON` end is always equal to `hold_to_horizon`, path and return.
9. Paths that read one open agree (DE3-4):
   - a sale at `entry_session`'s open (`open` or `gap`) has `sell_next_open`'s price;
   - a sale at `end_session`'s open has `hold_to_horizon`'s price.

**Censorings:**

10. A censoring that keeps a path: for EXIT and TRIM, `NEXT_OPEN`, with `last_bar_session` at or after `entry_session`; for a HOLD, `STOP` or `TIME_LIMIT`, sold before `end_session` and at or before `last_bar_session`, by the rules of 8. `mark`, `quantity`, `quantity_basis` and `costs` are set. A HOLD never keeps `HORIZON`.
11. **Every held censoring keeps `position`** (P3-3), whether or not it keeps a path: `position` is not in `MONEY`. It is set and equals the decision's, as in rule 2. `mark` is null exactly when no path is kept.

**The `PROPOSED_LEGS_ON_BARS` branch** (P3-3): today's checks, plus `mark` null and `position` null, measured or censored.

**Unchanged:** the window, the times, `vintage`, `supersedes`, and the R2-4 refusal of `MISSING_BAR` after a measured outcome. `bars_known_at` follows today's rules, with the mark bar among the bars read (§4c).

### 4c. Builder (`velocity/engine/outcomes.py`)

- `MEASURED` covers all six actions. `measure` and `censor` send HOLD, TRIM and EXIT to a new `_measure_held`, and censorings to a new `_kept_held`, with the stops of §2.
- `_read` reads `position`, its `plan` included.
- The "not measured here" refusal goes. The §2 limits raise `OutcomeRefused` with no reason.
- Bars are read as today: one read from `as_of − TRAIL_LOOKBACK` to `end_session`, which includes the mark's bar. `last_bar_session` follows today's rules.
- **The mark bar's `known_at` joins `bars_known_at`** (Juno's P3-2), stated because "as today" does not cover it: today's `used` holds only the window's bars and a trailing stop's first close. So a corrected mark bar shows in the record. In a kept censoring the mark bar counts as a settled bar read, as every bar does there.

### 4d. Writer counts (`velocity/engine/outcome_writer.py`)

- HOLD, TRIM and EXIT pairs are measured, waited for, censored or named as defects like any other. The `HELD` skip goes.
- `Tally.held` is replaced by `by_action`: for each action, `past`, `before`, `measured`, `censored`, `not_yet` and `defects`.
- `reconciles` checks the totals and each action. With Juno's P3-5, `total` = `past + before`, since `held` is gone.
- `END_BAR_PENDING` also needs a usable mark bar for a held decision; otherwise the pair is `AWAITING_REPAIR`.
- Defect texts name the §2 limit they hit. A HOLD while a `stop_fired` sale works is named as that documented live state (ARCHITECTURE §5.2 rule P), apart from the anomalies (P3-6).
- The tally still pools no returns. `over_measured` works unchanged, since `returns.decision` exists in both bases.

```mermaid
flowchart LR
  ctx["close T: ctx.holdings, positions, working (+ level)"] --> rec["decision record: position snapshot"]
  rec --> ledger[(ledger)]
  ledger --> writer["write_outcomes after end_session closes"]
  bars[(bars via MarketView)] --> writer
  writer --> measure["measure: mark = close T; sell_next_open, hold_to_horizon, decision"]
  measure --> check["check_outcome: held_return, paths, position = decision's"]
  check --> ledger
```

## 5. Statistics notes for Quinn (PROPOSED)

- A HOLD is decided at every close of every position, so 20-session HOLD outcomes overlap heavily. For any summary, the independent unit is the position: cluster by `position.opened_by`, or by `security_id` when it is null.
- Never add held outcomes to BUY outcomes, or to one another. A BUY's own path already contains its plan's stop and time limit, and so does each HOLD's from its own close on (P2-1).
- Any summary of held outcomes is a study: Quinn pre-registers it, naming its horizon from the fixed set (Juno's S11-P12 review, P3-4).
- **A field named in `position.unreadable` is unknown, never absent** (Juno's build review, P3-B3). A TRIM or EXIT is measured with `opened_by`, `sessions` or `plan` unreadable (a PAPER executor before S14), each null there. So clustering falls back to `security_id` for such a record, and a filter on `plan` or `sessions` excludes or flags it: a null named in `unreadable` is never read as `NO_EXIT_PLAN` or as "not known to the rules".
- **For Quinn, from Juno's DE3-2 (b) review P3-5** (his to weigh in the pre-registration; not built here):
  - A FLATTEN EXIT or a REDUCE TRIM can share a close with exit.v1's HOLD, since `run()` builds `ctx` before `submit`. That HOLD is measured as held although the account sold, so flag those HOLDs.
  - Weight by position: long-lived positions give more HOLDs (survivorship inside positions).
  - Cluster by time as well as by position: one market day moves every HOLD.
  - The measure is price only: a dividend in the window biases `HOLD − sell_next_open` down (stated in `basis`, §2).
  - Flag or exclude windows with a split until the split task lands (P2-2; §2, §6).

## 6. Tasks for Kai (one session; acceptance tests with known answers)

Known-answer fixture for all tasks: `as_of` 2026-02-02, horizon 3, so `entry_session` 2026-02-03 and `end_session` 2026-02-06 (PROVEN with `outcomes.window`). Default `Schedule()`. `mark` 100.00. Bars:
- T 2026-02-02: close 100.00 (open 99.00, low 98.50; an explicit bar, the mark's and the ratchet's, P3-1);
- S1 2026-02-03: open 98.00, low 96.00, close 102.00;
- S2 2026-02-04: open 99.00, low 96.50, close 100.00;
- S3 2026-02-05: open 101.00, low 99.00, close 104.00;
- 2026-02-06: open 110.00 (low 108.00; a variant with a low under the stop for the `HORIZON` test).

Every bar is OK and known at or after its close. Highs are any value at or above both the open and the close.

Every figure below was hand-computed and checked against `costs.cost` today.

**K0. Precondition (§4a, widened for P3-7).** There is no non-test caller of `write_outcomes`. No `.append(` on an `AppendLog` outside tests can write a `decision` or an `outcome`, whatever names its kind: `"decision"`, `KIND`, `journal.KIND` or another name. Each hit is read by hand and listed in the build note. Otherwise stop: the change becomes v2.

**K1. `held_return`**, sharing the sale half with `net_return`.
- q 10, sold at 110.00 on 02-06: **0.097880**.
- At 98.00 on 02-03: **−0.022000**.
- At the stop, 97.00 on 02-04: **−0.031990**.
- Through a gap at 93.00 on 02-03: **−0.071950**.
- q 4: **−0.023505** at 98.00, **0.096375** at 110.00.
- A mark of 0 or below is refused.
- Every existing `net_return` test still passes.

**K2. The snapshot** (`WorkingOrder.level`, `journal.position_of(ctx, sid)`, `decision_record(..., position=)`, passed by `run()`).
- In a backtest where a BUY fills under a TRAIL, the next HOLD's `position` has the quantity, the opening BUY, `opened`, `sessions`, the BUY's `plan` and one protective sell. Its `level` equals `SimOrder.stop_level` before that close's ratchet.
- A security not held has `position` null.
- A kill-switch TRIM at the same close carries the same snapshot.
- `json.dumps(journal)` works.
- Any test that pins a state-ref hash is updated (no production ledger holds one).
- **The snapshot never stops a run** (P2-3). An executor double gives a `WorkingOrder` built without `level` (the default None), and a held security with no `Held` entry. At that close a kill switch REDUCE is due.
  - The decision lines are still written, with the unreadable fields null.
  - The REDUCE sale is still reviewed and submitted.
  - The HOLD's outcome is later a named defect.
  - A mutant that makes `position_of` raise fails this test.

**K3. The builder** (fixture above).
- EXIT of 10: decision −0.022000 (`NEXT_OPEN`), `sell_next_open` −0.022000, `hold_to_horizon` 0.097880, `quantity_basis` `DECISION`.
- TRIM of 4 of 10: −0.023505 / −0.023505 / 0.096375.
- HOLD of 10, TRAIL level 95.00, trail 5.00: the stop rises to 97.00 after S1's close and fires on S2. Decision **STOP at 97.00 on 02-04, −0.031990**; −0.022000; 0.097880; `quantity_basis` `HELD`.
- The same HOLD under a fixed STP at 95.00: no hit, decision `HORIZON` 0.097880. This shows the ratchet is the TRAIL's only.
- HOLD with no stop and no plan: decision equals `hold_to_horizon`.
- **The as_of ratchet** (Juno's P3-1; her figures, recomputed by me): a HOLD of 10, TRAIL level 93.00, trail 5.00, with S1's low at 94.50.
  - Step 1 lifts the level to 95.00, from T's close of 100.00, so the stop sells **at 95.00 on 02-03: STOP, −0.051970**.
  - A mutant that skips step 1 would leave it at 93.00 and sell at 97.00 on 02-04 (−0.031990); it must fail this test.
- **The plan's time limit** (P2-1): the STP 95.00 HOLD with `plan.hold_sessions` 20.
  - `sessions` 18: sold at 02-05's open, 101.00, **`TIME_LIMIT` 0.007970**.
  - `sessions` 17: sold at 02-06's open, `TIME_LIMIT` 0.097880. The label is `TIME_LIMIT` on `end_session` too.
  - `sessions` 10: the limit is past the window: `HORIZON` 0.097880.
  - `sessions` 20: refused with no reason (at its time limit, exit.v1 would have sold).
  - The TRAIL 95/5 HOLD with `sessions` 18: the stop on 02-04 comes first: STOP −0.031990.
- S1 opening at 93.00 (low 92.00): the HOLD's stop gaps at 93.00 (−0.071950), the same fill price as `sell_next_open`, whose return is also −0.071950 (both slippages are 10 bp by default).
- The STP 95.00 HOLD with 02-06's low at 94.00: sold at that open, `HORIZON` 0.097880, never at the stop (DE3-3).
- Each §2 limit is refused with no reason.
- Censorings:
  - EXIT with 02-05 missing: CENSORED `MISSING_BAR`, keeping `NEXT_OPEN` −0.022000;
  - HOLD stopped on S2, then 02-05 missing: keeps `STOP` −0.031990;
  - the STP 95.00 HOLD with `sessions` 18, and 02-06 missing: keeps `TIME_LIMIT` 0.007970;
  - HOLD with S1 missing: keeps nothing;
  - mark bar missing: keeps nothing, and `mark` is null.
- Before 02-06's close: `OutcomeNotYet`.

**K4. Ledger checks (§4b).**
- Each K3 record appends, and reads back unchanged after a reopen.
- For each of rules 1 to 11, a one-field edit is refused: mark price or session; quantity; quantity basis; `basis`; `position` differing from the decision's; a return off by 0.000001; `NEXT_OPEN` on another session; an EXIT whose path differs from `sell_next_open`; a STP sale above its level; a `STOP` on `end_session`; a price disagreeing at an open; cheaper costs in PAPER; a kept `NEXT_OPEN` with `last_bar_session` before `entry_session`.
- Also refused:
  - an EXIT of fewer shares than `position.quantity`, and a TRIM of all of them (P3-4);
  - a TRAIL `stop` sale below the snapshot's level (P3-4);
  - a `TIME_LIMIT` on any session but the plan's, a `HORIZON` when the limit falls inside the window, and a `STOP` after the limit's session (P2-1);
  - a held censoring without `position`, or whose `position` differs from the decision's (P3-3);
  - a `PROPOSED_LEGS_ON_BARS` outcome, measured or censored, with a `mark` or a `position` (P3-3).
- A mutant that removes any one check fails a test.

**K5. The writer.**
- Held pairs are measured and censored. `by_action` reconciles per action and in total.
- The mark bar counts for `END_BAR_PENDING`.
- `test_held_position_decisions_are_counted_apart_never_as_defects` is replaced by one where they are measured.
- A held decision with no `position` is a named defect.

**K6. Docs.**
- DATA_CONTRACTS §3: the decision's `position`, the outcome bullets (amended v1, dated), and "Not measured yet" rewritten.
- The module docstrings of `outcomes.py`, `outcome.py` and `outcome_writer.py`.
- `docs/PARITY.md`: the live snapshot source is S14's.

**For Atlas** (not Kai's in S11-P12; two tasks to route):
1. **S14-P01:** S14's position rebuild gives each held position its stop rule (the opening BUY's protective leg) and its resting level (IBKR's open-orders read), so PAPER and LIVE HOLDs can be measured. Until then they are named defects.
2. **Splits in outcome windows** (Juno's P2-2): for the package that builds the corporate-action loader (DATA_CONTRACTS §1 `corporate_action`; none is built). Once splits load, the outcome measure does one of two things, for BUY and held decisions alike:
   - refuses a window with a split ex-date inside it (from `as_of` to `end_session`) with a censorable reason, `CORPORATE_ACTION`, a new entry in `CENSOR_REASONS`; or
   - rescales the snapshot's levels and the trail, and a BUY's leg prices, onto the bars' scale, as ADR-018 rule P rescales a live stop (`old_stop / f`, the trail too).
   - The choice is that task's, with Quinn. A restatement before a re-measure, history re-pulled on the new scale, is covered the same way.
   - Until then the gap is stated in `basis`, and summaries flag or exclude such windows (§5).

## 7. Evidence labels

- **PROVEN:**
  - everything in §1 (read and grep at `4867211`);
  - the window dates and every K1 and K3 figure (computed with `outcomes.window` and `costs.cost` today);
  - the round-1 figures: the time-limit sale at 101.00 on 02-05, 0.007970, which I checked by hand, and the as_of-ratchet stop at 95.00, −0.051970, which Juno recomputed with code of her own and I recomputed;
  - the phantom-buy figure in §3b;
  - exit.v1's time-limit rule (`exits.py:158-166`) and the loop order the P2-3 rule rests on (`runner.py:883-907`), both read today.
- **INFERRED:**
  - in the simulator the stop covers exactly the shares held at each close (from `SimExecutor.modify`'s Invariant S rule), so the §2 stop limit should not fire in a backtest;
  - applying the decision close's ratchet again is harmless (`max`);
  - live, a daily-amended STP follows the TRAIL rule on closes, so sim and live agree to within a tick's rounding (until S17's paper runs; re-check against S13-P02's final stop practice when it closes, per Juno);
  - Juno's P2-1 and P2-2 failure scenarios, and the P2-3 hazard (a raising snapshot), which is a hazard and not an observed defect;
  - no operator-reserved subject is involved.
- **PROPOSED:** every rule in §§2 to 6: the measure (the time limit included), the snapshot (with `plan`, total and never raising), the base and `held_return`, the v1 amendments, the ledger checks, the builder and writer changes, Quinn's notes, and the two tasks for Atlas. Until Juno's checks, the ledger keeps refusing held outcomes, as today.
- **UNVERIFIED:** whether IBKR's open-orders read gives a STP's resting price as the snapshot needs (S13's reader; Sage/S17).

## 8. Rollback

Text only until K1 to K6 are built. Once built, reverting the change restores today's refusal: held outcomes are refused, the tally counts them apart, and decisions carry no `position`. No ledger outside tests holds the new fields (precondition K0), so nothing written has to change.

## 9. Changes

Dated entries, oldest first. The text above is the current design. Each entry lists every change made to it, so nothing is edited silently.

- **2026-11-25, first version** (Rowan, `a8918d5`).
- **2026-11-25, round 1 fixes** (Rowan, after Juno's `docs/reviews/S11-P12_REVIEW_DE3-2b_2026-11-25.md`, PASS WITH FIXES at `844113b`; text only; PROPOSED until her diff check):
  - **P2-1, the time limit:**
    - a HOLD's path now ends at the plan's time limit (`TIME_LIMIT`), as a BUY's does: §2's principle, the table, step 2, "what the differences say", the limits (a HOLD at or past its limit), and §5's "never add";
    - the snapshot gains `plan` (§3a);
    - ledger rules 8 and 10;
    - K3 gains the limit cases (0.007970) and a kept `TIME_LIMIT`; K4 gains its refusals.
    - I chose ending the path at the limit over capping the horizons: a BUY's path already does it, and every horizon in the fixed set then stays usable.
  - **P2-2, splits:**
    - stated in §2's "Left out, and stated in `basis`" and in the `basis` text (§4a);
    - one task routed to Atlas (§6, "For Atlas" 2): refuse with `CORPORATE_ACTION` or rescale, for BUY and HOLD alike;
    - named for Quinn's summaries (§5).
  - **P2-3, the snapshot never stops a run:** `position_of` is a pure copy of `ctx` that never raises; what it cannot read becomes null, in values the ledger stores; `WorkingOrder.level` defaults to None, as the last field (§3a); one K2 test with a kill sale at the same close.
  - **P3-1:** an explicit 2026-02-02 bar in the fixture, and the as_of-ratchet case (TRAIL 93/5, S1 low 94.50: −0.051970) in K3.
  - **P3-2:** the mark bar's `known_at` joins `bars_known_at` (§4c; §4b "Unchanged").
  - **P3-3:** the `PROPOSED_LEGS_ON_BARS` branch checks `mark` and `position` are null; every held censoring keeps `position` (rule 11); K4 mutants for both.
  - **P3-4:** an EXIT is every share held and a TRIM is fewer (§2, §3a, rule 4); a TRAIL's `stop` sale is at or above the snapshot's level (rule 8).
  - **P3-5:** sent to Quinn as notes in §5 (shared closes with kill sales, weighting by position, clustering by time, dividends). The dividend line is also stated in `basis`.
  - **P3-6:** `sells[].kind` is the stop's rule in sim and live (§3a); `stop_fired` is a `leg` value, and a HOLD beside a working `stop_fired` sale is named apart in the tally, not as an anomaly (§2, §4d).
  - **P3-7:** K0's precondition is widened to every `AppendLog.append` that can write a decision or an outcome, whatever names its kind (§4a, K0).
  - **P3-8:** DATA_CONTRACTS' "Apart from that design" line moves out of the design's "In short" list. Its summary also now names the time limit.
- **2026-11-26, built** (Kai, on `wip/S11-P12`, after Juno's round 2 PASS at `188975e`; the text above is unchanged). K0 to K6 are built as written. Juno's two round-2 P3s are applied in code, as she asked, with no new design round:
  - **P3-R2-1:** `journal.position_of` lists every field it could not read in a new snapshot key, `unreadable` (each such field null). A held outcome whose snapshot names a field its measure needs (§2: "a snapshot field it needs"), or lists a null working sell, is refused with no reason (`SNAPSHOT_UNREADABLE`), in the builder and in the ledger. A HOLD needs every field (its plan, sessions and each working sell); a TRIM or EXIT reads only its shares, so a stop level a PAPER executor does not give yet does not refuse it (as §3a's "Until S14 builds this" names HOLDs only). A missing `Held` makes `opened_by`, `opened`, `sessions` and `plan` unreadable, so `plan` null means only that the BUY carried none.
  - **The ledger holds a HOLD to the builder's limits too** (fail closed; my self-review): one protective STP or TRAIL for exactly the shares held, with its level, or none, and no other sell; under a plan, fewer sessions than its limit. A hand-built record cannot measure a HOLD the builder refuses.
  - **P3-R2-2:** `WorkingOrder.level` is a finite Decimal or None, as `stop` is: S13's and S14's reader contract, stated in its docstring and in `docs/PARITY.md`. A K2 test asserts that a `level` of None hashes in `portfolio_state_ref`, and that a float is refused there.
  - **The limits are named** (§2, "Where the rule stops"; §4d): `OutcomeRefused.limit` and the writer's `Defect.limit` carry one of `velocity.engine.outcomes.HELD_LIMITS`, so `STOP_FIRED_WORKING` is told apart from the anomalies by code, not only by text.
  - **K0's hand-read list** (the precondition held, so the change is the dated v1 amendment): `write_outcomes` has no caller outside tests; the `AppendLog.append` calls outside tests are `velocity/risk/engine.py:407` (`KIND` from `velocity/risk/record.py`, `"risk_review"`), `velocity/ledger/log.py:550` (`"ledger_adopted"`) and `velocity/engine/outcome_writer.py:240` at `8755df3` (`"outcome"`, inside `write_outcomes`); nothing under `scripts/` appends to an `AppendLog`. The journal's `decision` lines are an in-memory list (`run()`), not a ledger.
- **2026-11-26, build review fix round 1** (Kai, after Juno's `docs/reviews/S11-P12_REVIEW_DE3-2b_BUILD_2026-11-26.md` of `8755df3`, PASS WITH FIXES, committed at `731fe58`; no design round, as she asked):
  - **P3-B1:** the ledger checks a TRIM's or EXIT's exit leg (one market-on-open leg; an EXIT's of every share held, a TRIM's of fewer) in `_position`, for every held record, a censoring that keeps no path too. `_held_size` keeps only the record's own quantity and basis. One test with her four cases, and a leg quantity that is not a whole number.
  - **P3-B2:** the six tests she listed: `held_return` of a bool quantity; a HOLD whose one working sell is an `exit` or `stop_fired` STP; a STP's `stop` sale under its level; a mark bar corrected later, named in `bars_known_at`; an EXIT censored with `entry_session`'s bar missing; and a trailing stop raised above the mark's close (TRAIL 97.50/5.00: STOP at 97.50 on 02-03, −0.026995, a K3 case).
  - **P3-B3:** §3a's `plan` is null for "none" only when it is not named in `unreadable`, and §5 gains the rule for Quinn: a field named in `position.unreadable` is unknown, never absent. DATA_CONTRACTS §3 says the same.
  - **P3-B4:** the dated status line under the title; the K0 hand-read list now cites `outcome_writer.py:240` at `8755df3` (it said `:222`, the line before the build); the long docstring lines are rewrapped, with no change of meaning.
  - **P3-B5:** no change here. `docs/PARITY.md` now says the S17 replay recomputes `portfolio_state_ref` with each `level` nulled before it calls a mismatch a defect; the backlog note is Atlas's.
- **2026-11-26 (Nova, cloud; Juno's build review round 2, P3-R2-1 and P3-R2-2):** the ledger's leg check in `_position` now counts the decision's raw legs (a null leg beside the exit leg is refused, not filtered away), wants 1 share or more, the SELL side and the `exit` role, for every held record, a censoring that keeps no path too. One test with her cases (`test_a_leg_the_builder_cannot_read_is_refused_by_the_ledger_too_p3_r2_1`). Rule 4 and rule 11 apply the leg limits to every held record (as P3-B1 said); DATA_CONTRACTS §3 already names them. The root fix (the decision ledger checks each leg through `Leg` on append) stays with Atlas.
