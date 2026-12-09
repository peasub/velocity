# Review: S13-P07 F2 (spread) and F3 (orders Velocity did not place), Rowan's design and ADR-020

- **Reviewer:** Juno (velocity-reviewer), 2026-12-09, cloud cycle, Opus at xhigh. No IBKR connection, no orders, no Trello writes, no secrets, no V1. I changed no code, no backlog entry and no ADR text, and I did not commit.
- **Under review:** `docs/designs/S13-P07_F2_F3_DESIGN_2026-12-09.md` and ADR-020 (`docs/DECISIONS.md:685-725`), at `main` `bbae4e6` (design commit `86c7230`).
- **Checked against:** backlog S13-P07 tasks 10 (F2) and 11 (F3); ARCHITECTURE §3, §3.1, §3.2; DATA_CONTRACTS §3 and the known-at rules; requirements §4, §6 (DE-2, DE-4) and §8; ADR-002 rules 2-3, ADR-018 rules 3 and 5; D18's question and answer in the backlog; master prompt §25, §47, §53; and the code: `velocity/risk/{engine,sellers,halts,stop_price}.py`, `velocity/engine/{costs,view,clock,live_exposure,link_halt,runner}.py`, `velocity/broker/{types,ibkr}.py`, `velocity/data/{bars,store,universe}.py`, `velocity/orchestrator/entry.py`, `config/knobs.toml`.
- **Method.** I read the source, not the design's summary of it. I recomputed every known answer with my own Decimal code, and I ran three Monte Carlo checks of the CHL estimator under its own published model (efficient random walk, prints at mid ± s/2 at random). The scripts are in the session scratchpad: `chl_known.py`, `chl_mc.py`, `chl_split.py`, `chl_lcb.py`. Baseline: `pytest tests/velocity/test_s13_p07_*.py tests/velocity/test_risk_s12p07.py` gives **426 passed** (PROVEN, `.venv`, Python 3.12).

## Verdict: PASS WITH FIXES. ADR-020 stays PROPOSED and is not marked reviewed

- **F3:** PASS, with one P2 text fix (P2-3). It applies ADR-018 rules 3 and 5 as written. Rule 3 already names "Velocity's own lost order" among the sells it never cancels.
- **F2:** sound in shape. It only shrinks or vetoes, never runs on exits or stops, reads through the clock-bound view, and adds no knob. But it has **one P1**: the send-time re-check is specified two ways that contradict each other (P1-1). Kai must not build F2 until Rowan fixes that in the design text. P2-1 needs Rowan's text, plus Remy's or Quinn's signed acceptance of a cost that is now measured.
- **ADR-020:** needs two text fixes before I can mark it reviewed: the split claim in its Evidence line (P2-2) and the reach claimed in its Status line (P3-2). A short round 2 on the changed text closes it, which is within the two-round pacing limit.
- **No P0.** SPR is never reached by a protective stop, a re-place, an amend, an exit, a TRIM or a kill sale (PROVEN: `confirm`'s STOP and EXIT paths, `engine.py:584-610` and `:649-651`, never call `_size`, and `review` calls `_size` only for a BUY, `:456-460`). F3 only removes cancels; it never adds one, and a protective stop is still never named.

## Findings

### P1-1. The send-time spread check is "cached per close" and also "read fresh at confirm". In one process those two rules contradict each other, and the verdict then depends on whether the process restarted

- **Where:** design §2.2, "Cache: computed once per close per security and reset in `_begin`"; §2.3, "`confirm` already re-runs `_size`, so SPR runs again on bars read fresh for the same decision session"; tests 8 (second bullet) and 10 (second sentence).
- **Code (PROVEN):**
  - `confirm` calls `self._begin(session)` with `session = last_closed_session()` (`engine.py:571`, `:623`).
  - Before T+1's open that session is still T. `_begin` resets only when the session changes (`engine.py:865-866`), so in the process that reviewed at T's close it does nothing: the cache, and today's `_newest` close cache (`:1444-1447`), survive into the confirm.
  - `confirm`'s docstring also says "the decision's own inputs (bars, SI2601 research) are not read again" (`engine.py:530-531`).
- **Failure scenario:**
  1. Review at T's close computes s = 0.8% for X and caches it.
  2. That evening the data refresh restates a bar in X's window (for example the split adjustment of design A2), so a fresh read now gives s = 12%, more than the stop distance.
  3. At the pre-open send, `confirm(ENTRY)` in the same process reuses 0.8% and approves.
  4. A process restarted at 08:00 starts with an empty cache, reads fresh, and vetoes `SPREAD_WIDE`.

  So the same ledger and the same store give two verdicts, decided by process lifetime. Built to the letter, either test 10 fails or the cache is silently dropped.
- **Fix (design text, before Kai builds).** State one rule.
  - My recommendation: `confirm(ENTRY)` always computes SPR from a fresh read. Drop the security's cache entry at confirm, or cache only within a single `review` or `confirm` call. This can only shrink or veto, because `_terms` never enlarges past the approved legs.
  - Update `confirm`'s docstring and ARCHITECTURE §3.1 check 2: "the spread is read again; the other decision inputs are not".
  - Say which close SPR-2's stop `S` uses for a trailing guard (`close − trail` comes from the cached `_newest`, `engine.py:1521-1522`). Use the window's own T bar, so a single check never mixes a fresh read with a cached one.
  - Add the cross-process test (acceptance S9 below).

### P2-1. Measured, not inferred: twenty daily pairs cannot resolve a spread below about 1-2% on a volatile name, so SPR-1 prices noise into about half of all entries

- **Evidence (PROVEN by simulation under the estimator's own model; accuracy on real SI2601 names stays UNVERIFIED).** 4,000 trials, 21 sessions, 390 steps a day, `chl_mc.py`:

  | daily σ | true spread | median estimate | p90 | p95 | share where SPR-1 binds (s/2 > 10 bps) |
  |---|---|---|---|---|---|
  | 2% | 0.05% | 0.00% | 1.19% | 1.33% | 48% |
  | 2% | 1.00% | 0.96% | 1.63% | 1.80% | 77% |
  | 4% | 0.05% | 0.00% | 2.35% | 2.65% | 49% |
  | 4% | 1.00% | 1.04% | 2.64% | 2.94% | 59% |

  - A longer window barely helps, because the error shrinks only as about n^(-1/4) after the square root. At 252 sessions, a 0.05% spread still binds in 43-50% of trials, with p90 0.63% (σ 2%) and 1.26% (σ 4%).
  - SPR-2 does not fire on this noise against entry.v1's 3×ATR stop, about 4.8σ (0 of 4,000 at both σ). Against a 3% stop on a σ 4% name it fires in 2.4% of trials.
- **Why it matters:** design A1 says CHL "overstates small spreads (errs strict)". The table shows something else: about half of all entries get a random extra 20-260 bps of planned stop slippage, and that extra grows with volatility. It is strict, and it only shrinks. At paper scale the cost is a few percent of quantity. At D18's share counts it can be a whole share. The window of 21 was chosen through knob-budget bookkeeping (§2.4), not for precision.
- **Fix (text and record; does not block the build once accepted):**
  1. Rewrite A1 and ADR-020's Evidence with these numbers.
  2. Add `mean_product` (signed, before the `max(0, ·)`) and `se` (the standard error of the 20 products) to the `spread` check, as evidence only, so S17 can calibrate.
  3. The S08/Gate D report shows SPR's shrink and veto counts.
  4. Remy or Quinn signs that the random shrink is accepted as a strict cost, or chooses an alternative. One knob-free alternative I measured (`chl_lcb.py`): price SPR-1 at a one-sided lower bound, `sqrt(max(0, 4·(mean − 2·se)))`.
     - It binds in 2-3% of trials on a 0.05% spread, against 48% for the point estimate.
     - It misses wider spreads: a 3% spread on a σ 4% name binds in only 31% of trials.
     - Neither form is good below about 2-3%. The EDGE estimator (Ardia, Guidotti and Kroencke, 2024) claims lower variance (UNVERIFIED, by citation only) and can be compared in the same script before choosing.

### P2-2. ADR-020 and design A2 say an unadjusted split "inflates the estimate and fails closed". It does that only about half the time

- **Algebra:** the pair across the split adds `(c_t − η_t) · ln(ratio)` to the sum. Its sign is the sign of where session t closed within its own range, so it is positive or negative about equally often.
- **Simulation (PROVEN, `chl_split.py`, 4,000 trials, σ 2%, s 0.2%, split mid-window):**
  - an unadjusted 2:1 split drives the mean negative, which puts the estimate at the tick floor, in **50.3%** of trials, and above 5% in only 4.5%;
  - for a 1:10 split the mean is negative in 49.1% of trials.
- **Why it matters:** SPR is not a split detector. A later reader of the ADR could accept "fails closed" as cover if Sage finds in S17 that the bars are not adjusted.
- **Fix:** ADR-020's Evidence and design A2 say instead: "a split in the window moves the estimate up or down about equally often. SPR does not detect splits; ADR-001's split-basis caveat and Sage's S17 check stay the guard".

### P2-3. The alert for a kept BUY does not tell the operator that filled shares get no Velocity stop

- **Where:** design §3.2 item 3, "for a kept BUY, adds: if it fills, reconciliation reports the shares and entries stop".
- **Rule:** ADR-018 rule 5 says such shares are "never adopted, traded, cancelled or modified". So Velocity places no stop on them (PROVEN by quote, `DECISIONS.md:560`).
- **Scenario:**
  1. A total-loss halt is binding.
  2. An unmatched BUY with Velocity's client id stays working (a ledger restored from an older copy).
  3. It fills at the open.
  4. Its bracket child, if it was sent, is unmatched too and still protects it. A plain BUY has nothing below it.

  The alert reads as if Velocity handles the outcome.
- **Fix:** the kept-BUY text adds: "if it fills, Velocity will not protect or sell those shares: cancel it in TWS, or place its stop there". Pin the wording in acceptance F6.
- **Ruling on A6:** accepted. The skip is ADR-018 rule 3 for sells, which names Velocity's own lost order, and rule 5 for buys. The cost is an unmatched own entry that survives a loss halt, and it is now stated.

### P3-1. Fold the window into its own constant in risk, not into `LIQUIDITY_SESSIONS`

- **`LIQUIDITY_SESSIONS` is not a knob (PROVEN, `orchestrator/entry.py:87-89`).** It is a constant "fixed by the studies these rules come from … changing one is a new rule, with its own study".
- **The two windows differ (PROVEN, `entry.py:455-461`).** The liquidity floor reads the last 20 bars and allows holes. SPR reads 21 whole XNYS sessions, which give 20 pairs. "One definition" is not literal.
- **Coupling:** tying them lets a future entry-rule study change the precision of risk's estimator (P2-1). RK-1 is better served by a separate constant.
- **Recommendation (Rowan's call):** `SPREAD_SESSIONS = 21` in `velocity/risk/spread.py`, cited to Abdi and Ranaldo's monthly window and pinned by a test. Leave `entry.py` alone.
- **Ruling on A4:** the estimator, its rounding, the tick floor and the window are method, not knobs, under either placement. The precedent is `GAP_DAYS` and the 31-day close window.

### P3-2. ADR-020's Status claims a reach the operator's words do not give

- **Text:** "A later numeric cap there would be a RISK knob inside the $300, under the operator's D18 answer".
- **Why it overreaches:** D18's question was "Test-dollar cap: how much money, per trade and in total?". The answers, "you decide on that but the test buget is only $300." and "it needs to be dynamic", delegate money limits inside the $300 (ADR-002 rule 2 names the five). A spread cap is a different kind of limit, and requirements §8 reserves "every risk number for real money".
- **Ruling on A5:** not established.
- **Fix:** delete the sentence. Any later cap gets its own classification when it is proposed.
- **Ruling on §2.5:** confirmed for SPR as designed. It adds no number and only tightens, so it is an engineering choice inside the requirements (INFERRED).

### P3-3. Test 3's "unchanged to the cent at any price" is false where the stop is under $1 and the close is not

- **Recomputation (PROVEN, `chl_known.py`):** close $1.50, stop $0.90.
  - Today the stop's slippage is 0.0009 a share: half of the sub-dollar tick loses to 10 bps.
  - With SPR's floor, it is 0.0030 a share, because the floor uses the close's $0.01 tick and the sale is priced at the stop.
- **Reach:** this cannot happen in PAPER or LIVE (`universe.MIN_PRICE` is $5, and it would need a stop more than 80% below), but DEV fixtures can reach it.
- **Fix:** limit the claim to "stop ≥ $1, or close < $1". The test pins the corner as a documented change.

### P3-4. The raised stop slippage must reach only the stop's sale

- `_size`'s `costs()` prices a DEV or BACKTEST buy-stop entry with `stop=True` (`engine.py:1596`), and `with_slippage` reads `stop_slippage_bps` for any stop fill (`costs.py:151`).
- If the adjusted `Schedule` replaces `self._fees` across the whole closure, it raises the entry side too, against §2.2's "the entry side is unchanged".
- **Fix:** give the adjusted schedule only to the `Side.SELL` call. `cost_share` and `gap_loss` use that same adjusted sale. Pinned in acceptance S6.

### P3-5. SPR-3's early return must still record the `spread` check

- Today's early returns in `_size` record no checks (`return 0, [], [], [...]`, `engine.py:1514-1533`).
- The design's record promises a `spread` check with `result` `UNKNOWN` and `why`.
- **Fix:** return `[spread_check]` with the veto. Pinned in acceptance S4.

### P3-6. Docstrings that go stale

- `halts.HaltCancel` says "an order described oddly is still cancelled" (`halts.py:518-520`). After F3, `cancels()` never names an order without a decision.
- `Risk.confirm`'s "bars … are not read again" (P1-1).
- **Fix:** add both to Kai's docs list.

### P3-7. Wording and arithmetic precision

- **"The floor is kept exact".** `0.01/141` does not terminate. Say "unrounded, at context precision 28", and have test 2 compare against `Decimal("0.01") / Decimal(141)` computed in the same context.
- **Test 6's "priced, approved, shrunk".** It depends on the fixture's limits: with s/2 at 500.5 bps, a share costs about $15.70 of planned loss. State the fixture's planned-loss limit and the hand-computed quantity.

### P3-8. The alert id can collide

- An order with no `permId` is keyed `<client>/<order>` (`sellers.py:104`), and `BrokerRef.perm_id` may be None (`broker/types.py:146`).
- Two hand orders keyed `0/0` would then share `kept-order:0/0:<halt>`, and the second would never be alerted. This is low probability, since IBKR normally gives every open order a `permId`.
- **Fix:** add the security and side to the id.

### P3-9. Build order and fixture churn

- F3's live-path tests review BUYs. Built after F2, their securities need 21 whole sessions, or `SPREAD_UNKNOWN` hides the cap assertions.
- Design A8's mitigation holds for `test_risk_engine.py`, whose `store()` writes flat bars (PROVEN, `:54-57`). Other suites with ranged bars may move.
- **Rule for Kai:** no existing expected value is edited unless the commit body lists it with its hand computation.
- The rate of `SPREAD_UNKNOWN` on SI2601 names (any missing session blocks an entry for about a month) is not estimated. A local session counts it on the store before S17 (UNVERIFIED).

## Claims checked (PROVEN unless labelled)

| Design claim | Result |
|---|---|
| No risk or engine check reads a spread (§2.1) | PROVEN: grep finds the word only in `costs.py:22-27` docstrings |
| LIMIT entry valued at its limit (`engine.py:1494-1495`) | PROVEN |
| The stop's sale priced at `stop_slippage_bps` alone (`:1592-1597`) | PROVEN; floored at half a tick (`costs.py:152`) |
| `confirm` re-runs `_size` (`:639`); STOP and EXIT paths never call it (`:584-651`) | PROVEN |
| `DelayedPrice` has no bid or ask (`types.py:443-458`) | PROVEN |
| `TRADES`, `useRTH=True` (`ibkr_history.py:101-103`) | PROVEN |
| 252 sessions before a BUY (`entry.py:88`) | PROVEN (counted in bars, so holes are possible) |
| `Clock.is_trading_day` exists for the pass-through | PROVEN (`clock.py:61`, `:88-89`) |
| The store gives one version per session, the newest known at `as_of` | PROVEN (`store.py:92-101`); the duplicate check is defensive only |
| Knob budget 24 of 25 | PROVEN (24 `[knobs.*]` entries, `budget = 25`) |
| Unmatched order gets `decision_id ""`; BUY is `entry`; one matched STP is `protective` (`sellers.py:97-109`) | PROVEN |
| `cancels()` picks by leg alone (`engine.py:992-1002`) | PROVEN |
| Writer refuses only another client's order (`ibkr.py:846-847`) | PROVEN for client id; it also refuses when not linked or when a cancel is pending |
| Every cancel source goes through `Risk.cancels()` | PROVEN: the engine loop (`runner.py:832`) and `LinkHalt.observe` (`link_halt.py:87`) |
| Ledger-only intents carry their decision id (`live_exposure.py:262-268`) | PROVEN |
| Simulator orders carry their origin | INFERRED from `runner.py:318`, `:450`, `:494` (the default `("", "")` at `:349` gives role `""`, which `cancels()` skips anyway); acceptance F8 pins it |
| Known answers, tests 1, 2, 5, 6 | PROVEN by my own Decimal code: 0.0201, 0.1001, mean −0.0000534180, 100.5 and 500.5 bps, d = 0.104762, 0.095238, 0.100100 |
| ADR-018 rule 3 and 5 quotes | PROVEN (`DECISIONS.md:558`, `:560`) |
| Master prompt §25 "maximum spread", §47 "spread too wide", §53 "extreme spread" | PROVEN (lines 1340, 2095, 2317) |

## Build-ready acceptance tests (fakes only, no network, no order)

`tests/velocity/test_s13_p07_spread.py`:

- **S1. Known answers** (pure `velocity.risk.spread`).
  - 21 bars of (H 101, L 99, C 101) give estimate `Decimal("0.0201")` and `half_spread_bps` 100.5.
  - (105, 95, 105) gives `0.1001` and 500.5.
  - `raw` equals `ln(101/99)` and `ln(105/95)` at precision 28.
- **S2. Staircase.** H `101+2i`, L `100+2i`, C = H for i = 0..20:
  - `mean_product < 0`, with `raw` 0;
  - the estimate equals `Decimal("0.01") / Decimal(141)` in a precision-28 context (not rounded).
- **S3. Flat bars.**
  - At closes 50, 5 and 0.50, the estimate is the tick divided by the close.
  - Every existing `test_risk_engine.py` sizing answer is unchanged to the cent.
  - The corner close 1.50 / STP 0.90 prices the stop's sale at 0.0030 a share (P3-3).
- **S4. Window.**
  - (a) A bar of T+1 in the store is never read: `last_session` is T, and nothing raises.
  - (b) One missing XNYS session gives `SPREAD_UNKNOWN`, with the session named in `why`.
  - (c) 20 sessions give `SPREAD_UNKNOWN`.
  - (d) `SUSPECT`, `close > high` and `low = 0` each give `SPREAD_UNKNOWN`.
  - (e) A store that raises `OSError` gives `SPREAD_UNKNOWN`. A `LookAheadError` raises out of `review`, and nothing is recorded.
  - (f) A window over an exchange holiday is whole.
  - (g) Every UNKNOWN records a `spread` check with `result` `UNKNOWN` (P3-5).
- **S5. SPR-1 sizing.** One LIMIT BUY with an STP guard, over flat bars and over S1's 2.01% history.
  - With 2.01%, the `planned_loss_per_trade_usd` check records `stop_slippage_bps_used` 100.5.
  - Its `allows` equals a first-principles Decimal computation inside the test (commission under `minimum_always`, regulatory fees for the fixture date, sale at `S − max(S × 0.01005, half tick)`). The test must not call `_size`.
  - `costs`, `cost_share` and `gap_loss` use the same sale (P3-4).
  - Under 10 bps, the record matches the pre-change one.
- **S6. Entry side unchanged** (P3-4). A DEV buy-STOP entry over the 2.01% history keeps its BUY-side cost and the `settled_cash.outlay` it had before the change.
- **S7. SPR-2 boundary** on S1's second history (s = 0.1001, close 105). Fixture limits are stated, with the expected quantity computed by hand.
  - LMT 105 / STP 94: no `SPREAD_WIDE`.
  - LMT 105 / STP 95: `SPREAD_WIDE`, and every limit's check is still recorded.
  - LMT 100 / STP 89.99: d = s, so no `SPREAD_WIDE`.
- **S8. Never on protection or sales**, on the 10% history: a SELL EXIT, a TRIM, a `kill_sales` FLATTEN sale, `confirm(EXIT)` and `confirm(STOP)` carry no `SPREAD_*` reason and no `spread` check.
- **S9. `confirm(ENTRY)` re-runs SPR on a fresh read** (after P1-1).
  - (a) The same bars give the same `spread` check and verdict.
  - (b) A window bar restated after the review and before the send, which takes s past d, gives `SPREAD_WIDE` (or a smaller SHRUNK). This must hold both in the Risk instance that reviewed and in a new Risk built over the same ledger and store, and the two `spread` checks must be equal.
  - (c) A narrowing restatement never approves more than the approved legs.
- **S10. Parity.** The same proposal in BACKTEST (paper-shaped limits, vintage after every bar) and in PAPER (no vintage, clock at the decision event) gives equal `spread` checks and verdicts.
- **S11. Leakage.** A window bar restated with `known_at` after the review's event: review uses the earlier version, and the check's `known_at` is at or before the event. A later confirm uses the new version.
- **S12. Purity.**
  - An AST check that `velocity/risk/spread.py` imports no clock, file, store or network module.
  - `MarketView.is_trading_day` delegates to the view's clock (a fake clock records the call).
- **S13. Record shape.** The `spread` check has exactly the design's fields, plus `mean_product` and `se` if P2-1 is adopted. Values are Decimal, date or UTC datetime. The ledger accepts the review.
- **S14.** `tests/velocity/test_risk_s12p07.py::test_an_extreme_spread_vetoes_the_entry_and_never_an_exit_or_a_stop`.

`tests/velocity/test_s13_p07_foreign_orders.py` (live path only: `FakeAccount` → `LiveExposure` → `working_orders` → `Risk`, reusing `test_s13_p07_live_exposure.py`'s helpers; every security reviewed for a BUY has 21 whole sessions):

- **F1. Labels.** The operator's BUY LMT (client 0, no `orderRef`) is `("entry", "")`. The operator's SELL LMT in a held name is `("exit", "")`. Velocity's matched entry carries its decision id.
- **F2. Caps and cash.**
  - LIVE: 4 BBB at $37.50 beside the operator's 20 CCC at $10 is SHRUNK to 2, with `TOTAL_CAP` binding (`invested` 200).
  - PAPER, with settled cash binding: `committed` includes the operator's BUY outlay, computed independently in the test.
- **F3. Stacking.**
  - Velocity's BUY of CCC is `DUPLICATE_ORDER`.
  - Velocity's exit beside the operator's sell is `DUPLICATE_ORDER` at review, and `STOP_RESTS` or `SHORT_SALE` at `confirm(EXIT)`.
- **F4. `cancels()`.**
  - Under `RECONCILIATION_MISMATCH` it names Velocity's working entry and not the operator's BUY.
  - Under the operator's FLATTEN it names Velocity's non-MOO exit in another name, and neither of the operator's orders.
  - It never names a stop.
  - Every `HaltCancel` it returns has a decision id that is not None.
- **F5. Same client.** Client 21, no `orderRef`, an `order_id` no intent records: skipped and alerted. Under `CONNECTION_LOST`, `LinkHalt.observe` sends no cancel for it (the fake writer records none) and the alert is present.
- **F6. Alerts.**
  - One urgent alert per kept order and halt, naming the order key, security, side, quantity, limit or stop, each halt's trigger and policy, and the ADR-018 rules 3 and 5 action text.
  - A kept BUY's text says filled shares get no Velocity stop (P2-3).
  - A kept sell under FLATTEN says FLATTEN sells nothing there while it works.
  - A second `cancels()` call adds no alert; a new halt adds one.
  - The `redact` pattern finds no account id.
  - With no sink (DEV, BACKTEST), nothing raises.
- **F7. FLATTEN beside the operator's sell.** `kill_sales` proposes nothing for that name. After a fresh read without the sell, the next close proposes the sale.
- **F8. Simulator guard.** In a replay with entries, stops, exits, OCA re-arms and cancels, every `WorkingOrder` from `SimExposure` has a non-blank decision id.
- **F9. Engine loop.** `run()` with a binding halt and a foreign order in the exposure writes no `halt_cancel` journal line for that order.
- **F10.** `_manual`'s docstring in `test_risk_s12p07.py` is rewritten; its assertions stay.

**Global:**
- `tests/`, `tests/velocity` and `resources/` all pass, and `py_compile` is clean.
- No existing expected value is edited unless the commit body lists it with its hand computation (P3-9).
- Docs: the design's lists, plus `Risk.confirm`'s and `HaltCancel`'s docstrings (P3-6).

## Before Kai builds

1. Rowan fixes P1-1, P2-1 (text), P2-2, P2-3, P3-2 and P3-3 in the design and ADR-020, as a dated entry in the design's §6 "Changes".
2. Remy or Quinn signs P2-1's cost, or chooses another form.
3. Round 2 (Juno): the changed text only. Then ADR-020 is marked reviewed, and Kai builds to the acceptance above.
