# Review: S11-P07 task 5, outcome records (DE-3), round 1 (full)

- **Reviewer:** Juno (velocity-reviewer), 2026-11-19. I did not write the change. No IBKR, no orders, no Trello, no secrets, no V1.
- **Under review:** `origin/wip/S11-P07-de3` at `4404b14`, against `main` (`e15644c`, the merge base). Three commits: `fdd276e`, `935f6bf` and `4404b14`.
- **Files:**
  - `velocity/ledger/outcome.py` (new): `check_outcome`, `net_return`, `notional_shares`;
  - `velocity/engine/outcomes.py` (new): `measure`;
  - `velocity/ledger/log.py`: `REQUIRED["outcome"]`, `_check_outcome`, the `(decision_id, horizon)` index;
  - `tests/velocity/test_outcomes_s11_p07.py` and `tests/velocity/test_outcome_ledger_s11_p07.py` (new), `tests/velocity/test_ledger.py`;
  - `docs/DATA_CONTRACTS.md` §3 `outcome`, and the one-time-id and cross-record bullets.
- **Repo changes:** this file only.

## Verdict: PASS WITH FIXES

- **No P0 and no P1.** Nothing in `velocity/` or `scripts/` appends an outcome yet. Outcomes feed no decision, size, level or veto. So no order path changes (PROVEN, grep: the only `"outcome"` uses are in `log.py` and the docstring at `outcomes.py:192`).
- **The money is right (PROVEN).**
  - I recomputed every hand-worked return in the tests with my own Decimal cost code: 12 of 12 match.
  - On 1,400 random cases, `measure()` matched my own fill-and-cost simulator with 0 mismatches. `check_outcome` accepted all 1,400 records.
  - On 600 random BUYs, the decision path matched `run()` + `SimExecutor` + `ExitRules`, fill for fill, with 0 mismatches. That covers stops, trailing stops, `exit.v1` time limits, GTC and DAY limits, and buy stops.
- **Two P2s:**
  - DE3-1: a decision whose window has a missing bar is never measured and leaves no trace;
  - DE3-2: no task owns the job that writes outcomes, or the HOLD, TRIM and EXIT outcomes.
- **Six P3s** (DE3-3 to DE3-8).
- **Ticking the DE-3 task:** it may be ticked once DE3-2 has its tasks and the tick's note says what was built: the record, the builder and the ledger check, not the job.

## Findings

### DE3-1 (P2, research validity: censoring and survivorship): a window with a missing or not-OK bar can never be measured, and nothing records that

- **Where:**
  - `velocity/engine/outcomes.py:220-229`: any missing or not-OK bar in the window raises `OutcomeRefused` ("measured again once repaired, never filled in");
  - `docs/DATA_CONTRACTS.md:168`: "so a batch can skip and count the decision".
  - The record has no state for "cannot be measured". The ledger cannot hold a refusal either.
- **Evidence (PROVEN, probe `juno_probes.py` P6):** NYSE:LHX has no bar on 2026-10-19. Measured ten weeks later, on 2026-12-31, the refusal is the same: "no bar on 2026-10-19: measured again once repaired".
- **Failure scenario (INFERRED; the writer job is not built):**
  1. A stock is halted for a session, or delisted (a bankruptcy, or a cash buyout) inside a decision's horizon.
  2. That bar will never exist, so no repair comes.
  3. The decision gets no outcome, ever. OR-6's "every decision … the later outcome" fails for it, without a trace.
  4. Every summary built from the ledger's outcomes then drops exactly the tail cases: wipe-outs and buyout premiums.
  5. That is the survivorship bias AGENTS.md says every result must state. Here nothing in the ledger shows it happened. Included + excluded + censored cannot be reconciled with the decisions.
- **Fix:**
  - Give the not-measurable case a place in the ledger. Either:
    - an outcome `status` (`MEASURED` or `CENSORED`), with a reason, the last session with a bar, and null returns; or
    - a small `outcome_refused` record kind.
  - The job (DE3-2) must append one for each refusal it gives up on, so that every decision past its horizon has exactly one current outcome or one censoring record.
  - A rule for delisted names (for example, the last close, or the cash-out price when known) can come later as a dated change. Recording the censoring cannot wait for it.

### DE3-2 (P2, requirements and plan): no task owns the outcome writer or the HOLD, TRIM and EXIT outcomes, so OR-6 stays open with no task behind it

- **Where:**
  - `docs/DATA_CONTRACTS.md:169` says it plainly: "Nothing appends outcomes yet", and the job "is not built";
  - `ARCHITECTURE.md:94` puts it at "T+1 after close: … outcomes incl. NO TRADE";
  - `outcomes.py:201-203` and `velocity/ledger/outcome.py:252-253`: the ledger refuses any outcome for HOLD, TRIM or EXIT, and the docstring at `outcomes.py:41-47` leaves it open "for Rowan and Juno";
  - the task, `planning/backlog.json:7326`: "Outcome records later fill each decision's return and its controls' (DE-3)".
- **Evidence (PROVEN, grep):** no package or task in `planning/backlog.json` names the outcome writer job, or outcomes for decisions on a held position.
- **Why it matters:**
  - OR-6 ("every decision … the later outcome") cannot be met for HOLD, TRIM and EXIT. The ledger refuses them outright.
  - NO TRADE outcomes (DE-3: "written for NO TRADE too") exist only as a function nothing calls.
- **Fix (Atlas routes):**
  - One task for the writer job (S13, S14 or S17, Atlas's call). It needs:
    - (a) `Schedule.from_settings`, not the default (see DE3-5);
    - (b) a retry policy that treats `OutcomeNotYet` and a missing end bar soon after the close as "not yet", not as a defect. In PAPER and LIVE, the end session's bar is usually ingested after the close event, so a run at that event gets `OutcomeRefused` (`outcomes.py:221-229`);
    - (c) DE3-1's censoring record;
    - (d) a count that reconciles: decisions past horizon = measured + censored + not yet.
  - One design task (Rowan, then Juno) for HOLD, TRIM and EXIT. PROPOSED starting point: an EXIT or TRIM is measured as "sold at the next open" against "held to the horizon" for the shares it sold. A HOLD is measured as "held" against "sold at the next open". Both use the same `net_return`.
  - Until those tasks exist, word the DE-3 tick honestly: "the record, its builder and the ledger's check; the job and held-position outcomes are tasks X and Y".

### DE3-3 (P3, tests): two behaviours are right today but no test pins them

- **What I did:** 18 code mutants of my own, in a detached worktree. 16 are caught and **2 survive** (all 330 outcome and ledger tests pass with each):
  - **M1:** on the end session, the stop is checked before the horizon sale (`outcomes.py:135`). With it, a stop reached on END's bar sells at the stop, not at END's open.
    - No test has a filled position whose stop is reached on END's bar.
    - The ledger accepts such a record too. `outcome.py:165-166` lets a `STOP` sell on `last` (probe P3: ACCEPTED).
  - **M2:** a trailing stop ratchets on closes before its entry fills (`outcomes.py:123-129`).
    - Every trailing-stop test uses a market-on-open entry that fills on S1.
    - No test has a GTC limit or buy-stop entry that fills later under a trailing stop.
- **The current code is right on both (PROVEN):**
  - both of my fuzzers catch both mutants. M1: 10 mismatches on `juno_recompute.py` seed 2 and 9 on `juno_engine_parity.py` seed 11. M2: 2 and 1;
  - the unmutated code has 0 mismatches. Only the test suite misses these two cases.
- **Kai's claim checked:** "54 of 54 code mutants caught" is about Kai's own mutant set, which I did not re-run. It does not include these two.
- **Fix:**
  - Add two tests:
    - (a) a filled position whose stop is reached on END's bar: the path ends `HORIZON` at END's open;
    - (b) a GTC limit that fills on S2 under a trailing stop, with a higher close on S1: the stop level comes from T's close, not S1's.
  - In `_path`, refuse a `STOP` sold on `last` (`sold.session < last` when `end == "STOP"`).

### DE3-4 (P3, hardening): paths that read the same bar's open are not checked to agree

- **Where:** `velocity/ledger/outcome.py:300-319`.
- **Evidence (PROVEN, probes P1 and P2, both ACCEPTED by `AppendLog`):**
  - P1: a DAY limit entry recorded as a `gap` fill on S1 at 40.00, while the next-open control records S1's open as 50.00;
  - P2: the decision and its hold control sold at END's open at 70.00, while the control sells at END's open at 55.00.
- **Failure scenario (INFERRED):** a mis-wired builder, or a hand-edited record, books returns no bar ever gave. Today's builder never does this: 0 of 1,400 records in my fuzz.
- **Fix (cheap):**
  - Every fill with `how` of `open` or `gap` on `first` must equal `paths.buy_next_open.entry.price`.
  - Every exit with `how == "open"` on `last` must equal `paths.buy_next_open.exit.price`.
  - The docstring's "Not checked here: that the prices are the bars'" still holds. This only makes the paths agree with one another.

### DE3-5 (P3, net of costs): a zero-cost schedule is accepted, so gross returns can be stored as net

- **Where:**
  - `velocity/ledger/outcome.py:133-143`: `_schedule` refuses only negative values;
  - `outcomes.py:187`: the default `Schedule()`, not the executor's settings;
  - DATA_CONTRACTS `:159`: "net of commission, regulatory fees and slippage".
- **Evidence (PROVEN, probe P4):** an outcome measured with every `Schedule` field at 0 is appended (ACCEPTED). The docstring says which schedule is used is not checked (`outcome.py:40`), and the record does name it. So this is visible, not hidden.
- **Fix:**
  - The writer job builds the schedule with `Schedule.from_settings` (DE3-2a).
  - Outside DEV and BACKTEST, have the ledger refuse an outcome whose `costs` are cheaper, in any field, than the run's (`cheaper_fields`, as `run()` already does for risk). The run's schedule could come from the `config_loaded` record.

### DE3-6 (P3, research design): a BUY's controls and a NO TRADE's controls are priced at different sizes, so they cannot be compared across decisions

- **Where:**
  - `outcomes.py:233-240`: a BUY's three paths use the decision's quantity. A NO TRADE's or WATCH's controls use the whole shares $10,000 buys.
  - The studies' control (`baselines.round_trip`) always uses $10,000.
- **Evidence (PROVEN, my own cost code, default schedule, a flat price at 100.00 over the window):**
  - 2 shares (a $200 BUY under D18's $300 test cap): `buy_next_open` = **-0.011928**;
  - 100 shares (a NO TRADE's $10,000): **-0.002219**.
  - That is about 0.97 percentage points of cost drag, from size alone.
- **What this means:**
  - Within one decision, the three returns share one size. So decision against control (OR-3, OR-4) is fair.
  - Across decisions it is not. "Did the BUYs pick better stocks than the NO TRADEs passed over?" would wrongly favour the NO TRADEs during S16, where every BUY is small.
  - The test `test_the_next_open_control_is_the_studies_control` checks only a NO TRADE.
- **Fix (either one):**
  - (a) Record a fourth return: the next-open control at the common notional, for every action.
  - (b) State in DATA_CONTRACTS §3 that control returns compare only within a decision, and that across decisions you use differences, such as decision minus `buy_next_open`.

### DE3-7 (P3, hygiene): a mapping with non-text keys raises `TypeError`, not `LedgerRefused`

- **Where:** `velocity/ledger/outcome.py:128-130`. `_keys` sorts the keys, so mixed key types raise.
- **Evidence (PROVEN, probe P5):** `paths` with an extra int key raises "TypeError: '<' not supported between instances of 'int' and 'str'" from `AppendLog.append`. Nothing is written, so it fails closed, but with the wrong exception type.
- **Fix:** compare sets of keys and require `type(k) is str` for each, or catch `TypeError` in `_keys` and raise `OutcomeInvalid`.

### DE3-8 (P3, docs): small mismatches with the code

- **`docs/DATA_CONTRACTS.md:168`** lists what the builder refuses, but not all of it. Two more refusals:
  - a trailing stop with no close in the month before the decision (`outcomes.py:255-257`);
  - a limit-entry bracket whose trailing stop would sell at once (N4, `outcomes.py:263-266`).
- **`docs/DATA_CONTRACTS.md:166`** says `bars_known_at` is "after that close". The code allows "at or after" (`outcome.py:288`), and the tests' bars are known exactly at the close.
- **Optional:** `ARCHITECTURE.md:200` still says only that an outcome needs its decision. Add "and must hold together with it (`velocity.ledger.outcome`)".

## Checks asked for

- **DATA_CONTRACTS §3 and DE-3 (PROVEN, read against the code):**
  - every field in the new bullets (`:156-169`) exists, with the stated type and rule;
  - `REQUIRED["outcome"]` is `outcome.FIELDS`, and a test pins it;
  - the record carries `decision_id`, `horizon`, the three returns net of costs and `measured_at`, as the original contract line asks;
  - exceptions: DE3-8's wording, and DE3-1 and DE3-2 for "every decision".
- **No leakage, `known_at` (PROVEN, read, probes and mutants):**
  - `measure` reads bars only through `MarketView.bars_between`, up to END. END must be at or before the clock's last closed session, or `OutcomeNotYet` is raised.
  - `measured_at` and `known_at` are the view's now.
  - The ledger refuses:
    - `measured_at` before END's close;
    - `written_at` before `measured_at`;
    - `bars_known_at` outside [END's close, `measured_at`], or [END's close, `vintage`] in DEV and BACKTEST;
    - a vintage in PAPER, LIVE_READ_ONLY or LIVE (on both sides).
  - Mutants M11, M12 and M17 are caught. Kai's `test_no_bar_known_after_measured_at_is_used` records every store read and checks its bounds.
  - No code reads outcomes back into a decision yet (grep). A future reader must use a clock-bound view at `known_at` (INFERRED).
- **Decimal (PROVEN):**
  - prices, costs and returns are `Decimal` end to end;
  - shares are `ROUND_FLOOR`, and a return is `ROUND_HALF_UP` to 6 places;
  - the check requires exactly 6 places, and floats are refused (Kai's "float return" mutant);
  - no float appears in `outcome.py` or `outcomes.py`.
- **Net of costs (PROVEN):**
  - commission (the minimum, and the 1% cap), SEC, CAT, TAF outside the holiday, and slippage with the tick floor;
  - a stop's sale pays the stop slippage (mutant M6 is caught);
  - the formula equals `Portfolio.apply`'s booking and `baselines.round_trip`'s;
  - exception: DE3-5 (a zero schedule is not refused).
- **NO TRADE coverage (PROVEN):**
  - NO TRADE and WATCH are measured flat (`NO_ORDER`), with both controls as one next-open trade at the notional's whole shares;
  - the ledger refuses an order path for them, and a `NO_ORDER` path for a BUY;
  - gaps: DE3-1 and DE3-2 (nothing writes them yet).
- **One outcome per decision and horizon, with `supersedes` (PROVEN):**
  - the first outcome must name nothing;
  - a second needs the current outcome's hash and a later `measured_at`;
  - a hash that is no longer current is refused;
  - the index is rebuilt on reopen (M18 is caught), and another horizon is its own chain.
  - Note, no fix needed: a re-measure may use another schedule or notional than the outcome it supersedes. The record names both.
- **XNYS window (PROVEN):**
  - `entry_session` = `next_session(as_of)`, and `end_session` is the `horizon`-th session after it, on both sides;
  - the fuzz drew decision dates from March to November 2026, holidays included, with windows from `CAL.sessions`;
  - a date off the calendar is `OutcomeRefused` in `measure` and `OutcomeInvalid` in the check.
  - Note, no fix: an `as_of` that is not a session (a Saturday) is measured from the next session (probe P7). `run()` only decides at session closes.
- **Parity with the engine (PROVEN):** the decision path is the engine's: R3 intrabar matching, the trailing stop starting from the decision session's close and ratcheting on closes once working, and `exit.v1`'s time limit selling at the open before any stop (600 of 600 random BUYs). The parts the record leaves out are stated in `basis` and DATA_CONTRACTS `:165`: the risk verdict, unpaid gapped entries, the volume cap, and the sale before a release.
- **Imports:** a fresh import of `velocity.ledger`, `velocity.ledger.outcome`, `velocity.engine.outcomes`, `velocity.engine.runner`, `velocity.risk` and `velocity.broker` works, so there is no import cycle. `exchange_calendars` loads lazily.

## Tests (2026-11-19, cloud, Linux, `.venv`, Python 3.12, HEAD `4404b14`, detached worktree)

- `pytest tests resources -q`: **3188 passed, 6 skipped**, 0 failed. This matches Kai's count.
- New tests: `test_outcome_ledger_s11_p07.py` collects 94, of which 69 are record mutants (Kai's 94 and 69 reproduced). `test_outcomes_s11_p07.py` collects 38. With `test_ledger.py`: 330 passed.
- `py_compile` of the six changed Python files is clean.
- `trello_sync.py --check`: "backlog OK: 162 cards, 10 labels".
- CI collects the new files by directory (`.github/workflows/tests.yml:98`).

## Probes (scratchpad, not committed)

- `juno_recompute.py`:
  - my own IBKR Fixed cost code and fill rules;
  - the 12 known answers (12 OK);
  - random cases, seeds 1, 2 and 3: 1,400 measured, 0 refused, 0 mismatches. All five path ends were reached; for seeds 2 and 3, STOP 244, TIME_LIMIT 92, HORIZON 174, NOT_FILLED 101 and NO_ORDER 389.
- `juno_engine_parity.py`: seeds 11 and 12, 600 BUYs compared, 0 mismatches (STOP 321, TIME_LIMIT 97, HORIZON 68, NOT_FILLED 114).
- `juno_probes.py`: P1 to P7, above.
- `juno_mutants.py`: M1 to M18 (16 caught; M1 and M2 survive).

## Evidence labels

- **PROVEN:** every command, probe, mutant, grep and line named above, run or read by me at `4404b14`.
- **INFERRED:**
  - DE3-1's delisting and halt scenario, and DE3-2's PAPER timing of the end bar (the writer job is not built);
  - DE3-4's mis-wiring scenario;
  - that no future reader leaks outcomes.
- **PROPOSED:** the censoring record (DE3-1), the HOLD, TRIM and EXIT measures (DE3-2), the cost guard outside DEV and BACKTEST (DE3-5), and the common-notional control (DE3-6).
