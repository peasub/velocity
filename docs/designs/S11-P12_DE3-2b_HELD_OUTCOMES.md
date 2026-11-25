# S11-P12 · DE3-2 (b): outcomes for HOLD, TRIM and EXIT (design)

- **By:** Rowan (architect), 2026-11-25. **Status: PROPOSED** until Juno's review; nothing here is built.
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
- The decision's path is **its own legs plus the orders already resting at the broker.** It never includes a later decision.
- The protective stop rests at the broker and fires with no new decision, so it is in a HOLD's path.
- The plan's time limit and the sale before an earnings release act only through a later EXIT decision, which gets its own outcome. So they are left out. Putting them in would count that EXIT again in every earlier HOLD.

**Three returns for HOLD, TRIM and EXIT.** All three are on one quantity and one base (§3b). Each is net of the sale's costs, by `held_return`.

| return | path | end |
|---|---|---|
| `sell_next_open` (Juno's "sold at the next open") | the shares sold at `entry_session`'s open (MOO) | `NEXT_OPEN` |
| `hold_to_horizon` (OR-3's control) | the shares held, with no stop, and sold at `end_session`'s open | `HORIZON` |
| `decision`, for EXIT or TRIM | its exit leg on the bars: today always the MOO, so it equals `sell_next_open` fill for fill | `NEXT_OPEN` |
| `decision`, for HOLD | held under the position's resting protective stop (below), ratcheted by the engine's close rule, and sold at `end_session`'s open if the stop has not fired. With no stop working, it equals `hold_to_horizon` | `STOP` or `HORIZON` |

**The HOLD path, step by step** (the engine's rules, as `_trade` applies them to a BUY's stop):
1. Start from the stop in the decision's `position` (§3a). For a TRAIL: high-water = `level + trail`, then apply `trail_after_close` with the decision session's own bar. The simulator ratchets after the decision (`runner.py:907-908`). Applying it again is harmless if the stop had already been raised for that close (`max` is idempotent).
2. On each session from `entry_session` to the session before `end_session`: check `fill_price(stop, bar)`. A hit sells at the stop, or at the open when the price gaps through it (`gap`), at the stop slippage. If it does not fire, ratchet at the close.
3. At `end_session`: whatever is still held is sold at the open, before any stop (DE3-3).

**What the differences say.** Compare only within one decision (DE3-6):
- EXIT or TRIM, `decision − hold_to_horizon`: the value of selling now against holding to the horizon. This is OR-3's judgement of the exit rules (TIME_LIMIT, EARNINGS_AHEAD, KILL_*).
- HOLD, `decision − sell_next_open`: the value of holding against selling at the next open (Juno's starting point).
- HOLD, `decision − hold_to_horizon`: what the stop did on this stretch.

**Compared with Juno's starting point (PROPOSED changes, for her review):**
- I keep her two measures.
- I add a third return to each record, so every held decision has the same three keys.
- The HOLD's own path keeps the resting stop. Without it, a HOLD would be measured as if its stop did not exist.

**Where the rule stops** (refused with no reason: a defect the tally names, never a censoring; fail loud):
- an exit leg that is not MOO (no rule set proposes one; designed when one does);
- more than one exit leg;
- an exit quantity above the shares held;
- a HOLD whose snapshot shows a stop that does not cover exactly the shares held, more than one stop, or any other sell working (an anomaly for reconciliation, not a measurable hold);
- a held decision with no `position`, or with 0 shares;
- a stop whose rule or level is unknown.

**Left out, and stated in `basis`:**
- the risk verdict (measured as proposed, as for a BUY);
- the 10% volume cap;
- the account's own fills.
- A HOLD and a TRIM at the same close (exit.v1 and risk's REDUCE) are each measured on their own shares, so they overlap.

## 3. The two open questions (settles question 2)

### 3a. The position's own stop and size: a snapshot on the decision record

- **The outcome never rebuilds a position.** It reads what the decision saw, which was known at `created_at` (no leakage). It gets that from a new `position` field on the decision record. The engine writes the field; decision code is unchanged.
- `position` is null when the security is not held at the close. Otherwise it holds:
  - `quantity`: shares held at the close (`ctx.holdings`);
  - `opened_by`, `opened`, `sessions`: from `Held` (the opening BUY, the session of its first fill, the sessions held), or null when the executor cannot place the position;
  - `sells`: every working sell in the security, each with `leg` (`protective` or `exit`), `kind`, `quantity`, `level` (a stop's trigger price resting at the close, before that close's ratchet), `limit` and `trail`.
- **Where the snapshot comes from:**
  - **DEV and BACKTEST:** `SimExecutor`. It needs one new field, `WorkingOrder.level`, filled from `SimOrder.stop_level`. `portfolio_state_ref` then covers it too.
  - **PAPER and LIVE: S14's job.** S14 rebuilds positions from the ledger.
    - The stop's rule (`kind`, `trail`) is the opening BUY's protective leg as approved. The live order is a SELL STP that Velocity raises daily by amend (ADR-017 rules 4 and 6), which is the TRAIL rule on closes, so sim and live stay at parity.
    - `level` is the STP price IBKR holds, from the open-orders read. IBKR is truth for what rests.
  - Until S14 builds this, a PAPER or LIVE HOLD's stop rule or level is null, so its outcome is a defect, never measured with a guessed stop.
- **Size:**
  - HOLD: `position.quantity` (`quantity_basis` `HELD`).
  - TRIM and EXIT: the exit leg's quantity (`DECISION`), at most `position.quantity`. This is "for the shares it sold", Juno's words.
- **Safety:** the decision record is never refused over `position`. It is not added to `REQUIRED["decision"]`, and there is no new decision-level check. A FLATTEN exit is never blocked by outcome bookkeeping. Only the later outcome is refused.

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
- **Precondition, checked when built:**
  - no caller of `write_outcomes` outside tests;
  - no `append("decision", …)` outside tests.
  - If S14-P01's wiring lands first, the change becomes `velocity.outcome.v2` (and `velocity.decision.v2` if needed). Kai stops and tells Rowan and Juno.
- **`velocity.decision.v1`, amended 2026-11-25 (PROPOSED):** adds `position` (§3a).
- **`velocity.outcome.v1`, amended 2026-11-25 (PROPOSED):**
  - New fields, added to `FIELDS` (= `REQUIRED["outcome"]`):
    - `mark`: `{session, price}`. Set exactly when the record prices a return (MEASURED, or a censoring that keeps a path); null otherwise and for every NO_TRADE, WATCH or BUY. It joins `MONEY`.
    - `position`: the decision's `position`, copied (the record names what it was priced with, as it does with `costs`). Null for NO_TRADE, WATCH and BUY.
  - New values:
    - `action`: all six;
    - `basis`: `HELD_ON_BARS` for HOLD, TRIM and EXIT ("the shares the decision is about, from its close's mark: its exit leg, or for a HOLD the position's resting stop, worked on the bars by the engine's fill rules; no later decision"), and `PROPOSED_LEGS_ON_BARS` as today for the others;
    - `quantity_basis`: `HELD`;
    - `returns` and `paths` keys for `HELD_ON_BARS`: `decision`, `sell_next_open`, `hold_to_horizon`;
    - path end: `NEXT_OPEN`.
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
   - TRIM and EXIT: `quantity` is the one exit leg's quantity, with basis `DECISION`. The leg is MOO, and its quantity is at most `position.quantity`.
   - `notional` is null.

**Costs and returns:**

5. `costs` is no cheaper than the run's schedule outside DEV and BACKTEST (DE3-5, unchanged).
6. Each return is exactly 6 places and equals `held_return` of its own path's `exit` fill, at `quantity`, `mark.price` and `costs` (stop slippage for `STOP`).

**The paths:**

7. `sell_next_open` ends `NEXT_OPEN`, sold at `entry_session`'s `open`. `hold_to_horizon` ends `HORIZON`, sold at `end_session`'s `open`.
8. The decision path:
   - EXIT and TRIM: equal to `sell_next_open`, path and return.
   - HOLD with no protective sell in `position.sells`: equal to `hold_to_horizon`.
   - HOLD with a stop: ends `HORIZON`, equal to `hold_to_horizon`, or `STOP`, with `how` `stop` or `gap`, sold from `entry_session` to before `end_session`, and for a STP at or under its level. A TRAIL's level is not checked: the ledger cannot see the closes; a replay re-checks it.
9. Paths that read one open agree (DE3-4):
   - a sale at `entry_session`'s open (`open` or `gap`) has `sell_next_open`'s price;
   - a sale at `end_session`'s open has `hold_to_horizon`'s price.

**Censorings:**

10. A censoring that keeps a path: for EXIT and TRIM, `NEXT_OPEN`, with `last_bar_session` at or after `entry_session`; for a HOLD, `STOP`, sold before `end_session` and at or before `last_bar_session`. `mark`, `quantity`, `quantity_basis` and `costs` are set. A HOLD never keeps `HORIZON`.

**Unchanged:** the window, the times, `bars_known_at`, `vintage`, `supersedes`, and the R2-4 refusal of `MISSING_BAR` after a measured outcome.

### 4c. Builder (`velocity/engine/outcomes.py`)

- `MEASURED` covers all six actions. `measure` and `censor` send HOLD, TRIM and EXIT to a new `_measure_held`, and censorings to a new `_kept_held`, with the stops of §2.
- `_read` reads `position`.
- The "not measured here" refusal goes. The §2 limits raise `OutcomeRefused` with no reason.
- Bars are read as today: one read from `as_of − TRAIL_LOOKBACK` to `end_session`, which includes the mark's bar. `bars_known_at` and `last_bar_session` follow the same rules as today.

### 4d. Writer counts (`velocity/engine/outcome_writer.py`)

- HOLD, TRIM and EXIT pairs are measured, waited for, censored or named as defects like any other. The `HELD` skip goes.
- `Tally.held` is replaced by `by_action`: for each action, `past`, `before`, `measured`, `censored`, `not_yet` and `defects`.
- `reconciles` checks the totals and each action. With Juno's P3-5, `total` = `past + before`, since `held` is gone.
- `END_BAR_PENDING` also needs a usable mark bar for a held decision; otherwise the pair is `AWAITING_REPAIR`.
- Defect texts name the §2 limit they hit.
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
- Never add held outcomes to BUY outcomes. A BUY's own path already contains its plan's exits.
- Any summary of held outcomes is a study: Quinn pre-registers it, naming its horizon from the fixed set (Juno's P3-4).

## 6. Tasks for Kai (one session; acceptance tests with known answers)

Known-answer fixture for all tasks: `as_of` 2026-02-02, horizon 3, so `entry_session` 2026-02-03 and `end_session` 2026-02-06 (PROVEN with `outcomes.window`). Default `Schedule()`. `mark` 100.00. Bars:
- S1 2026-02-03: open 98.00, low 96.00, close 102.00;
- S2 2026-02-04: open 99.00, low 96.50, close 100.00;
- S3 2026-02-05: open 101.00, low 99.00, close 104.00;
- 2026-02-06: open 110.00 (low 108.00; a variant with a low under the stop for the `HORIZON` test).

Every bar is OK and known at or after its close. Highs are any value at or above both the open and the close.

Every figure below was hand-computed and checked against `costs.cost` today.

**K0. Precondition (§4a).** No non-test caller of `write_outcomes` and no `append("decision"` outside tests. Otherwise stop: the change becomes v2.

**K1. `held_return`**, sharing the sale half with `net_return`.
- q 10, sold at 110.00 on 02-06: **0.097880**.
- At 98.00 on 02-03: **−0.022000**.
- At the stop, 97.00 on 02-04: **−0.031990**.
- Through a gap at 93.00 on 02-03: **−0.071950**.
- q 4: **−0.023505** at 98.00, **0.096375** at 110.00.
- A mark of 0 or below is refused.
- Every existing `net_return` test still passes.

**K2. The snapshot** (`WorkingOrder.level`, `journal.position_of(ctx, sid)`, `decision_record(..., position=)`, passed by `run()`).
- In a backtest where a BUY fills under a TRAIL, the next HOLD's `position` has the quantity, the opening BUY, `opened`, `sessions` and one protective sell. Its `level` equals `SimOrder.stop_level` before that close's ratchet.
- A security not held has `position` null.
- A kill-switch TRIM at the same close carries the same snapshot.
- `json.dumps(journal)` works.
- Any test that pins a state-ref hash is updated (no production ledger holds one).

**K3. The builder** (fixture above).
- EXIT of 10: decision −0.022000 (`NEXT_OPEN`), `sell_next_open` −0.022000, `hold_to_horizon` 0.097880, `quantity_basis` `DECISION`.
- TRIM of 4 of 10: −0.023505 / −0.023505 / 0.096375.
- HOLD of 10, TRAIL level 95.00, trail 5.00: the stop rises to 97.00 after S1's close and fires on S2. Decision **STOP at 97.00 on 02-04, −0.031990**; −0.022000; 0.097880; `quantity_basis` `HELD`.
- The same HOLD under a fixed STP at 95.00: no hit, decision `HORIZON` 0.097880. This shows the ratchet is the TRAIL's only.
- HOLD with no stop: decision equals `hold_to_horizon`.
- S1 opening at 93.00 (low 92.00): the HOLD's stop gaps at 93.00 (−0.071950), the same fill price as `sell_next_open`, whose return is also −0.071950 (both slippages are 10 bp by default).
- The STP 95.00 HOLD with 02-06's low at 94.00: sold at that open, `HORIZON` 0.097880, never at the stop (DE3-3).
- Each §2 limit is refused with no reason.
- Censorings:
  - EXIT with 02-05 missing: CENSORED `MISSING_BAR`, keeping `NEXT_OPEN` −0.022000;
  - HOLD stopped on S2, then 02-05 missing: keeps `STOP` −0.031990;
  - HOLD with S1 missing: keeps nothing;
  - mark bar missing: keeps nothing, and `mark` is null.
- Before 02-06's close: `OutcomeNotYet`.

**K4. Ledger checks (§4b).**
- Each K3 record appends, and reads back unchanged after a reopen.
- For each of rules 1 to 10, a one-field edit is refused: mark price or session; quantity; quantity basis; `basis`; `position` differing from the decision's; a return off by 0.000001; `NEXT_OPEN` on another session; an EXIT whose path differs from `sell_next_open`; a STP sale above its level; a `STOP` on `end_session`; a price disagreeing at an open; cheaper costs in PAPER; a kept `NEXT_OPEN` with `last_bar_session` before `entry_session`.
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

**For Atlas** (not Kai's in S11-P12): one S14-P01 task. S14's position rebuild gives each held position its stop rule (the opening BUY's protective leg) and its resting level (IBKR's open-orders read), so PAPER and LIVE HOLDs can be measured. Until then they are named defects.

## 7. Evidence labels

- **PROVEN:**
  - everything in §1 (read and grep at `4867211`);
  - the window dates and every K1 and K3 figure (computed with `outcomes.window` and `costs.cost` today);
  - the phantom-buy figure in §3b.
- **INFERRED:**
  - in the simulator the stop covers exactly the shares held at each close (from `SimExecutor.modify`'s Invariant S rule), so the §2 stop limit should not fire in a backtest;
  - applying the decision close's ratchet again is harmless (`max`);
  - live, a daily-amended STP follows the TRAIL rule on closes, so sim and live agree to within a tick's rounding (until S17's paper runs);
  - no operator-reserved subject is involved.
- **PROPOSED:** every rule in §§2 to 6: the measure, the snapshot, the base and `held_return`, the v1 amendments, the ledger checks, the builder and writer changes, Quinn's clustering unit and the S14 task. Until Juno's review, the ledger keeps refusing held outcomes, as today.
- **UNVERIFIED:** whether IBKR's open-orders read gives a STP's resting price as the snapshot needs (S13's reader; Sage/S17).

## 8. Rollback

Text only until K1 to K6 are built. Once built, reverting the change restores today's refusal: held outcomes are refused, the tally counts them apart, and decisions carry no `position`. No ledger outside tests holds the new fields (precondition K0), so nothing written has to change.
