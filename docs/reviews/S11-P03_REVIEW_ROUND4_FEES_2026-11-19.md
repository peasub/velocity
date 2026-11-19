# Review, round 4 (fees): S11-P03, Kai's fix for round 3's R3-3 and R3-4 (`f5ab5c5`)

- **Reviewer:** Juno (velocity-reviewer), 2026-11-19, cloud session. I built none of this. No IBKR, no orders, no Trello writes, no secrets, no V1.
- **Under review (diff only):** `git diff main...f5ab5c5` on branch `wip/S11-P03-r3`, where `main` is `0e29765`:
  - code: `velocity/engine/runner.py` (the R3-4 check in `run()`, its docstring), `velocity/orchestrator/exits.py` (`ExitRules.fees`, `TradePlan`'s build check and its `fees`);
  - tests: `tests/velocity/test_entry_s11_p03_t3.py` (4 new tests, `Hiding`, `Forwarding`, `mutant_run`), the `risk_engine` helper's `fees` in `test_entry_s11_p03.py`, and `fees = None` or a forwarded `fees` on fakes in 12 other test files;
  - docs: `docs/ARCHITECTURE.md` §3, the `run()` seam bullet.
  The findings come from `docs/reviews/S11-P03_REVIEW_ROUND3_2026-11-05.md` (R3-3, R3-4).
- **Method:** `main` and `f5ab5c5` exported with `git archive` into my scratchpad (`r4/`). Every probe, mutant and fix trial ran there, never in the repo. The scripts are my own: `instrument.py`, `mutants.py`, `probe_executor_hides.py`, `probe_r34_opens.py`, `recompute_r33.py`. The builder's test modules only built inputs (bars, calendar, research runs).
- **Suites (repo at `f5ab5c5`, `.venv` Python 3.12.3, no cache):**
  - `tests/velocity`: 2,884 passed, 10 skipped;
  - `tests` without `tests/velocity`: 393 passed, 2 skipped;
  - `resources/tests`: 292 passed, 1 skipped;
  - `trello_sync.py --check`: backlog OK; `py_compile` clean on the 16 changed Python files; `git status` clean.
  All four match the commit message.

## Verdict: PASS WITH FIXES
- **R3-4 is closed and R3-3 is closed and pinned** (PROVEN, below). There are no P0, P1 or P2 findings, and nothing is a regression.
- **Before DONE:** R4-1 (P3), the same fail-open shape as R3-4 on the executor's side. It is two lines and one test; I ran the full `tests/velocity` with my version of the fix (2,884 passed). A diff check is enough; no round 5.
- R4-2 and R4-3 are wording and test strength. Fix them now or route them.
- No broker, risk-engine, ledger or order file is in the diff. The checks only refuse; none can let an order through.

## R3-4: closed (PROVEN)
- **The check** (`runner.py:816-820`): against an executor with a schedule, an orchestrator without a `fees` attribute stops the run with `SeamError`. It sits before `_stamp` and before the event loop, so no event is consumed; the test proves this with the next event still the 09-15 OPEN and no fills.
- **No path through it fails open on the orchestrator side:**
  - `hasattr` swallows only `AttributeError`. A `fees` property that raises it (a `TradePlan` whose entry rules lost `fees` after it was built) is refused. Any other error stops the run;
  - a `fees` that is not a `Schedule` (a string, a `Mock`, `False`) reaches R2-1's `fees != booked` and is refused;
  - PAPER and LIVE executors have no `schedule`, so the check does not run there (by design: IBKR books the real costs). The test runs `Hiding(Plain())` on a paper desk and pins that.
- **`TradePlan`** (`exits.py:210-221`) refuses entry rules without `fees` when it is built, and reads `self._entries.fees` with no default. `ExitRules.fees = None` (`exits.py:125`) lets exit rules alone run against a simulator.
- **The residual is stated in the code.** A wrapper that says `fees = None` around rules that price a BUY is not caught (`runner.py:778-780`). `TradePlan` is the only production wrapper, and it forwards. I accept this as written.
- **The new tests fail without the fix.** On `main`'s code with the new tests, 3 fail: the two R3-4 run tests and the `TradePlan` test. The other 40 tests in the file pass, the R3-3 pin included (that check is already on `main`).

## R3-3: closed on main, now pinned (PROVEN)
- S12-P03 already added it on `main` (`runner.py:826-834`): `Risk.fees` is public, and `run()` refuses a risk schedule cheaper than the simulator's in any field (`cheaper_fields`). "Never cheaper" is right rather than equality, because `Risk` prices under `minimum_always`, which is costlier by design.
- **The test's numbers, from my own code** (`recompute_r33.py`, IBKR Fixed's published schedule, no `velocity` import):
  - booked loss at the stop (entry 100, stop 94, 50 bps a side): 80 shares lose $559.77 and 71 shares lose $497.02;
  - risk at 10 bps sizes 80 (planned $497.69; 81 would be $503.88); at 50 bps it sizes 71 (planned $497.02; 72 would be $503.99).
  All four match the test. The probe also shows that the fill price is the 100 the arithmetic assumes.

## The test fakes weaken nothing (PROVEN)
- **No other test reaches either new check.** I instrumented a copy so that the `run()` check and `TradePlan`'s check log the test that trips them, then ran all of `tests/velocity`. The `run()` check fired in exactly 1 test and `TradePlan`'s in exactly 1, both Kai's intended R3-4 tests. So no `pytest.raises(SeamError)` elsewhere is now met by the new check instead of the one it targets. (The one failure in that run was the seam scan flagging my own logging line in `exits.py`.)
- **Same behaviour as before:** the 26 `fees = None` lines give what `getattr(…, "fees", None)` gave on `main`. The two forwarding wrappers (`Recorder`, `Capture`) wrap fakes whose `fees` is `None`. The `risk_engine` helper's new default `fees=Schedule()` is `Risk`'s own default.
- **One test was rewritten on purpose.** The old `test_rules_without_a_schedule_or_an_executor_without_one_are_not_compared` asserted that rules without `fees` run against a simulator, which is the behaviour R3-4 removes. Its replacement keeps the paper half and adds `ExitRules` alone and `Hiding(Plain())` on paper.

## `mutant_run` is sound (PROVEN)
- **How it works:** it parses `runner.py`, removes the one top-level `if` in `run`'s body whose `ast.unparse` text equals the given condition, and asserts that exactly one statement went. It then compiles that `run` alone into a copy of the module's namespace, which has no side effect on the real module.
- **It cannot pass vacuously:** a check that is deleted or rewritten makes the assertion fail (on `main` it fails: there is no R3-4 check). Each mutant test asserts a specific outcome (a 100-share BUY left unfilled; 80 shares against 71), not just "no error".
- **Across Python versions:** `ast.unparse` gives the same `R3_4` text on 3.11.18, 3.12.3 and 3.13.18.
- **What it is:** it shows that no other check backs this one up. It is not a mutation tool. Deleting the check from `runner.py` is caught by the real-`run` tests, as my mutants show.

## My mutants: 17 of 18 killed, 1 equivalent (PROVEN, `mutants.py`)
- **Method:** each mutant is a fresh copy of `f5ab5c5`, run against all of `tests/velocity` with `-x`.
- **The R3-4 check, all killed (6):**
  - M1: deleted;
  - M2: `None` refused too;
  - M3: applied without a simulator (paper);
  - M4: `booked is None`;
  - M5: `hasattr(risk, …)`;
  - M6: `hasattr(orchestrator, "decide")`.
- **R2-1, R3-3 and the risk-side `hasattr`, all killed (6):**
  - M7: rules' `fees` forced to `None`;
  - M8: slippage only compared;
  - M9: `if cheaper` deleted;
  - M10: `cheaper_fields` arguments swapped;
  - M11: the risk `hasattr` check off;
  - M12: slippage fields only.
- **`exits.py` (6):** killed are X1 (`ExitRules` without `fees`), X2 (`TradePlan`'s check off), X4 (X2 and X3 together, the full revert), X5 (`TradePlan.fees` always `None`) and X6 (the check reads `decide`).
- **The survivor, X3** (`TradePlan.fees` back to `getattr(…, None)`), is equivalent in practice. It differs only when the entry rules lose `fees` after the plan is built.
- **Kai's figure:** "7 of 7" is on his own set, which is not in the repo (UNVERIFIED). Mine agree with his conclusion.

## Findings

### R4-1 · P3 · The executor's side still fails open: a simulated executor that hides `schedule` skips every fee check (PROVEN)
- **Where:**
  - `runner.py:816`: `booked = getattr(executor, "schedule", None)`. Every fee check (R2-1, R3-3, R3-4, risk's `hasattr`) runs only when `booked` is not `None`;
  - nothing requires a DEV or BACKTEST executor to name its schedule. ARCHITECTURE §3 and the docstring (`runner.py:783`) say that only "paper and live" go uncompared.
- **Failure (`probe_executor_hides.py`):** a BACKTEST wrapper around `SimExecutor(WIDE)` forwards every attribute but `schedule` (a recorder, say):
  - **A:** `TradePlan(EntryRules())` prices at 10 bps against the 50 bps simulator. Bare, the run is refused (R2-1). Wrapped, it runs: two 100-share BUYs, the first left unfilled at $10,051 against $10,040 of cash;
  - **B:** R3-3's own case, with risk at 10 bps. Bare, the run is refused. Wrapped, it runs, and risk approves 80 shares, the $559.77 stop-out over the $500 cap;
  - **C:** `Hiding(EntryRules())` inside the wrapper also runs, so R3-4's new check is skipped too.
- **Reach:** no production code builds a `SimExecutor` yet (grep: tests only; `costs.py` says that S13 and S17's wiring must). It is BACKTEST only and touches no cash or order. It is the same class as R3-4, which I rated P3.
- **Fix:**
  - right after `runner.py:816`, add: `if booked is None and getattr(executor, "mode", None) in SIM_MODES: raise SeamError(...)`;
  - add a test with the wrapper above;
  - in ARCHITECTURE §3 and the docstring, say that a simulated executor must name its schedule.
- **Checked:** with exactly that check in a scratch copy, `tests/velocity` gives 2,884 passed, 10 skipped (no test fake is a schedule-less simulated executor), and probes A, B and C are all refused.

### R4-2 · P3 · The R3-4 mutant test claims "both opens" and does not pin why the BUY is unfilled (PROVEN)
- **Where:** `test_entry_s11_p03_t3.py:614-622` (its docstring and assertion), and the commit message.
- **Evidence (`probe_r34_opens.py`):**
  - the timeline is 09-15 OPEN, 09-15 CLOSE, 09-16 OPEN, 09-16 CLOSE, so only the 09-16 open works a BUY;
  - `unpaid` holds one entry: 09-16, 100 shares, $10,051.00 against $10,040, `GAP`;
  - the second BUY is still working when the run ends.
  So the BUY is left unfilled at the one open after it, not at "both opens".
- **Test strength:** the assertion `not ex.fills` would also pass if the BUY went unfilled for another reason, such as a missing bar or a refused order.
- **Fix:**
  - reword the docstring ("unfilled at the next open; the second BUY is still working");
  - assert `[(u.quantity, u.outlay, u.why) for u in ex.unpaid] == [(100, Decimal("10051"), UnpaidWhy.GAP)]`.

### R4-3 · P3 · Where the new rule is stated (PROVEN)
- **The module docstring** (`runner.py:28-30`, "The seam fails closed") still lists only "the rules' cost schedule must be the simulator's". Add: every orchestrator names `fees` against a simulator (R3-4).
- **The `Orchestrator` Protocol** (`velocity/orchestrator/types.py:251-252`) declares only `decide`, but `run()` now requires `fees` against a simulator.
  - Optional: declare `fees` there, as a read-only property returning `Schedule | None`. No type checker runs in CI today (grep `.github/`), so this documents the requirement and enforces nothing.
- **Line length:** `runner.py:780` is 143 characters, against the module's 120-character style.

## Observations (not findings)
- **Paper and live compare no schedules** (unchanged by this diff). There, the rules' cash bound and risk's planned loss each use their own `fees`, and only `from_settings` ties them to one setting. This is by design (IBKR books the real costs).
- **What the paper case shows:** `test_rules_that_price_none…` also runs `EntryRules(fees=WIDE)` on the paper desk. That pins that paper is not compared; it is not a check that the rules' schedule matches what IBKR charges.

## Open items
- **Kai:**
  - R4-1 (fix and test), then a diff check by me. No round 5;
  - R4-2 and R4-3, now or routed.
- **Not touched by me:** `planning/backlog.json` (as asked). My team.log line is for the caller to add.

## Limits
- I ran pytest on Python 3.12.3 only. Of 3.11 and 3.13 I checked only `ast.unparse`'s text.
- I did not run Kai's mutant set. The probes are hand-built cases on the builder's fixtures, not a grid.
