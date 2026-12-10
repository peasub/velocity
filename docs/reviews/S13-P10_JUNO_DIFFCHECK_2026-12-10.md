# Diff check: S13-P10, the round-2 fixes (`e072c6d`)

- **Reviewer:** Juno (velocity-reviewer), 2026-12-10. I wrote none of the code under review. No IBKR connection, no orders, no network beyond `git fetch` and `git push`, no Trello writes, no secrets, no V1. I changed no code, test or plan file; I wrote only this file. My `team.log` line and card note go in through the session that records this check (Nova), as in round 2.
- **Under review:** `git diff main origin/wip/S13-P10-r2`, one commit, `e072c6d` (Kai), on top of `d719757`. That is `origin/main` now, so the merge can fast-forward. 7 files: `velocity/engine/executions.py`, `velocity/engine/live_exposure.py`, `tests/velocity/test_executions_s13p10.py`, `docs/ARCHITECTURE.md` §4.2, `docs/DATA_CONTRACTS.md` §4, `planning/backlog.json` and `SPRINT_DASHBOARD.md`.
- **Against:** my round 2 (`docs/reviews/S13-P10_JUNO_ROUND2_2026-12-10.md`), findings R2-P3-1 to R2-P3-5. This is a diff check, not a new round.
- **Method:** my own scripts in this session's scratchpad (`juno_dc/`), outside the repo, run on a copy made with `git archive origin/wip/S13-P10-r2`. I wrote each expected number by hand before the run.
  - `mutants.py`: 18 mutants of my own, plus a baseline. Each one is applied to a fresh copy, never to the worktree. Each runs 5 test files: S13-P10's own tests, the S13-P07 live-exposure tests, and the S14-P09 kill-command, S12-P05 halts and S12-P06 guards tests (259 tests at baseline).
  - `probe.py`: 4 probes on the fake broker, a fake Flex and a real `HaltFile`. For probe C, `session_start` follows the New York date, as production's would.

## Tests (PROVEN, run 2026-12-10, `.venv`, Python 3.12)

| Check | Result |
|---|---|
| `pytest tests/velocity/test_executions_s13p10.py -q` | **40 passed**: 34 at round 2, plus 2 new tests and 4 new parametrized cases |
| `pytest tests/velocity -q` | **4856 passed, 12 skipped, 1 xfailed** (385 s), on the clean worktree at `e072c6d` |
| `pytest tests -q --ignore=tests/velocity` | 402 passed, 2 skipped |
| `scripts/trello_sync.py --check` | backlog OK, 210 cards; the dashboard is current |
| `py_compile` (`executions.py`, `live_exposure.py`, the test file) | clean |
| My mutants | **16 of 18 killed**. M6 is equivalent in practice: the ledger's own check refuses it. M18 is a control outside the diff (DC-2) |
| Weakened tests | none. The one test changed (`test_a_later_commission_in_another_currency_is_never_a_sales_usd_fee`) keeps its two round-2 cases at the same expected values (97.50 and 96.63) and adds four. No test was removed or loosened |
| Diff scan | no order call, no network call, no account number, no token |

## Verdict: PASS WITH FIXES (no P0, P1 or P2)

All five round-2 findings are closed. Each of the three code fixes (R2-P3-1, 2 and 3) has a test that fails without it: I removed each fix, or turned it back to the pre-fix form, and a named S13-P10 test went red each time. Every change moves toward the safe side:
- `anchor_read` refuses more;
- a non-USD fee is no longer netted;
- a commission record is written that was missing.

Money stays `Decimal` throughout, and nothing loosens a halt. The fixes are small:
- DC-4 is one line of this diff's own backlog text; fix it at the merge.
- DC-1 and DC-2 are older than this diff, and the fix did not cause them. They are follow-ups to land before task 9 wires this reader in, like R2-P3-1 and R2-P3-3 were.
- DC-3 is a note for task 9.

Round 1's P3-6 still stands and is outside this diff: tasks 9, 11 and 12 need a home before S13-P10 is DONE.

## Round-2 findings, checked

| Finding | Fix | Result |
|---|---|---|
| R2-P3-1: after a restart, a Flex row without `orderReference` writes no `commission` record | `_record` looks up `fills.get(e.exec_id)` first; a recorded fill names its intent (`executions.py:373-382`) | **Fixed** (PROVEN). My probe A: one `commission` record, intent VEL-1, source FLEX, 1.00; result -1.00; cash 7499.00, the fake account's own. Mutants M1 (the pre-fix order) and M2 to M5 and M7 are killed; M1 by the new test `test_after_a_restart_…` (`test_executions_s13p10.py:384`). Residual: DC-1 |
| R2-P3-2: a fill's own CAD commission is netted as USD in `LiveExposure._sales` | a fill's own commission nets only when `commission_currency == "USD"`, else the sale counts gross (`live_exposure.py:304-309`) | **Fixed** (PROVEN). 5 × 19.50 = 97.50 gross; less 0.87 USD, 96.63. Both match the cases. Mutants M8 to M12 are killed, each by its own case of the parametrized test (`:771`), including the unnamed currency (`?`) and the CAD fill paired with a USD later record |
| R2-P3-3: `anchor_read` is allowed after the open | refused when the read's own `as_of` is at or after `session_start()` (`executions.py:461-466`), before the currency check and before `_start` touches anything | **Fixed, fail closed** (PROVEN). My probe C has IBKR's account values lagging a fill: refused at MON 13:32 UTC (2 minutes after the open), at 16:30 New York, and at 23:59 New York. A process restarted at 11:00 has no anchor, and `cash` returns None: an unknown figure, so a daily halt (`halts.py:132-133`, `:1057`). Mutants M13 to M17 are killed: the guard removed, `>` for `>=`, a guard limited to the session, a guard that also refuses the 30 minutes before the open, and a check made after the anchor is set. Notes: DC-3 |
| R2-P3-4: P3-8's facts are not in S17-P07's tasks | one new S17-P07 task lists all eight facts, R2-P3-3's account-value lag, and the `flex.py` `perm_id` note | **Fixed** (PROVEN: read in `planning/backlog.json`; `--check` passes) |
| R2-P3-5: two wording nits in DATA_CONTRACTS §4 | line 272 now names the commission's currency, `known_at` and `source`; line 276 begins "When the execution was pending, …" | **Fixed** (PROVEN: read). The new text also matches the code: the `commission` record's `intent_id` is the recorded fill's (`commission_record`, `executions.py:418`) |

## Findings (new in this diff check)

### DC-1 (P3, older than this diff; the same root cause as R2-P3-1): after a restart, a correction seen only in Flex without `orderReference` writes no `fill`
- **Where:** `executions.py:383-386`. An unrecorded row still takes its intent only from its own `order_ref`, or from its `order_id` and `client_id`. A Flex row has no order or client id (`flex.py:96-97`). When its `orderReference` is empty, `_record` treats the correction as foreign, although the ledger already holds that execution's earlier row as Velocity's fill.
- **Scenario:** on MON, process 1 records `….01.01` (10 at 250.00) with no commission. IBKR then corrects it to `….01.02` at 249.00. The process restarts, and on TUE process 2 sees MON only through Flex, whose rows have an empty `orderReference`.
- **Evidence (PROVEN, probe B):**
  - the halt book resolves the result at -1.00 from the correction's commission;
  - the money is right, 7509.00, the fake account's own;
  - but the ledger holds only `….01.01 @ 250.00`, and `_counted_fills` counts that row.
- **Impact:**
  - Ledger readers (`LiveExposure`'s filled shares, and the proceeds of an earlier day's sale) use the superseded row.
  - For a sale corrected upward, the unsettled proceeds are understated by the correction: the unsafe side, but by cents to dollars.
  - S14's reconciliation catches a changed quantity, not a changed price. S15-P05's report would show the old price.
  - It is not live: nothing writes a `fill` in production yet.
  - Whether Flex fills `orderReference` at all is UNVERIFIED, and not yet on S17-P07's list.
- **Fix (before task 9):**
  - For an unrecorded row, fall back to the intent of the recorded fill of the same `exec_id_base` (`top["intent_id"]`). Do so only when that fill's `con_id`, `side` and `perm_id` match the row (when both have one), which carries P3-7 across a restart; otherwise refuse.
  - Add a test: a restart, then a Flex-only correction with an empty `orderReference` gives one `fill` that supersedes the recorded row.
  - Add "whether Flex's `orderReference` carries the API's `orderRef`" to the S17-P07 task.

### DC-2 (P3, test gap, older than this diff): nothing pins the USD check on today's API sale fee (`live_exposure.py:288`)
- **Where:** `fee = e.commission if e.commission_currency == "USD" else None`. This is R2-P3-2's twin for today's API rows. The code is right.
- **Evidence (PROVEN):** mutant M18 drops the USD check, so today's sale nets a CAD commission as USD. It survives the 5 test files (259 passed) and the whole of `tests/velocity` on a full copy of the branch: 4855 passed, 12 skipped, 1 xfailed. The one failure, `test_run_vh07.py::test_a_missing_store_is_refused_before_anything_is_read_or_written`, fails the same way on an unmutated copy, as the runner needs a git checkout (`git rev-parse HEAD`) and my copy is an archive. No test anywhere in `tests/velocity` has a non-USD commission on a sale in `_sales`.
- **Fix:** add one case to `test_a_later_commission_in_another_currency_is_never_a_sales_usd_fee`, or to the S13-P07 live-exposure tests: today's API `SLD` row with a CAD commission gives gross proceeds.

### DC-3 (P3, wiring note for task 9): R2-P3-3's guard is only as good as the wiring's `session_start`
- The guard compares the read with `session_start()`, which task 9 builds. Probe C, with a New York-date `session_start`, refuses until midnight New York. The tests' fixture uses the UTC date, so after 20:00 New York it admits a read: hours after the last regular-session fill, still the safe side.
- With that New York-date function, `CAL.open_utc` raises `NotSessionError` on a weekend or holiday (probe C, Saturday): fail closed. Production's function does not exist yet.
- `anchor()`, which takes its `at` from the caller, has no open guard. Its docstring says the wiring uses `anchor_read`, and nothing in production calls either one yet (PROVEN: grep).
- **For task 9:**
  - define and test `session_start` after the close, on a weekend and on a holiday;
  - pin by a test that production calls only `anchor_read`, as `test_halts_s12p05.py` pins that nothing passes `money=`;
  - schedule the pre-open read in the runtime. A runtime that starts after the open has unknown money, a daily halt, every day.

### DC-4 (P3, wording in this diff): the backlog names the wrong branch
- **Where:** `planning/backlog.json`, S13-P10's task "Juno's S13-P10 review P3s": "their round-2 residuals on wip/S13-P10".
- The fixes are on `wip/S13-P10-r2`. `origin/wip/S13-P10` is an older commit (`ed75324`, "VEL-S13-P10: Juno review") that is not on `main`.
- **Fix:** at the merge, say "on main (`e072c6d`; Juno's diff check PASS WITH FIXES)" instead.

## Mutants (all mine; each on a fresh copy)

| # | Mutant | Result |
|---|---|---|
| M1 | R2-P3-1: look up the intent before the recorded fill (the pre-fix order) | killed: `test_after_a_restart_…` |
| M2 | R2-P3-1: the recorded branch writes no `commission` record | killed |
| M3 | R2-P3-1: the recorded branch ignores "already commissioned" | killed |
| M4 | R2-P3-1: the recorded branch ignores the fill's own commission | killed |
| M5 | R2-P3-1: no `continue`, so the row falls through into a second `fill` | killed |
| M6 | R2-P3-1: the `commission` record takes its intent from the row's `order_ref` | survived: equivalent in practice. The ledger refuses a commission whose `intent_id` is not the recorded fill's (`ledger/log.py:847-849`), so a different `order_ref` fails closed |
| M7 | the `commission` record keeps the fill's `source`, not the later row's | killed |
| M8 | R2-P3-2: a fill's own commission nets in any currency | killed: `[CAD-None-97.50]` |
| M9 | R2-P3-2: only CAD is refused, so an unnamed currency nets | killed: `[?-None-97.50]` |
| M10 | R2-P3-2: a non-USD own commission falls back to the later record | killed: `[CAD-USD-97.50]` |
| M11 | the later record is ignored | killed: `[None-USD-96.63]` |
| M12 | later records are no longer filtered to USD | killed: `[None-CAD-97.50]` |
| M13 | R2-P3-3: the guard is removed | killed: `test_the_wirings_anchor_is_refused_…` |
| M14 | R2-P3-3: `>` for `>=`, so a read at the open passes | killed (its 0-minute case) |
| M15 | R2-P3-3: the guard holds only inside the session | killed (its after-the-close case) |
| M16 | R2-P3-3: the guard also refuses 30 minutes before the open (too tight) | killed: `test_the_wirings_anchor_is_a_fresh_account_read_…` |
| M17 | R2-P3-3: the guard is checked after the anchor is set | killed (`anchored is first`) |
| M18 | control outside the diff: today's API sale nets a non-USD commission | survived: DC-2 |

## What I did not check
- Real IBKR or Flex output (S17's paper executions; the S17-P07 task).
- The engine wiring (not built: task 9), Rowan's operator mark (task 11), and task 12's risk-engine fixes. All are outside this diff.
- Kai's own 6 mutants: they are not in the repo. I relied on mine.
- The `resources/` suite: this diff does not touch it.
