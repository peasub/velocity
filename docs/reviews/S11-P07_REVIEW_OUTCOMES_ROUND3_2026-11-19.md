# Review: S11-P07 task 5, outcome records (DE-3), round 3 (diff only)

- **Reviewer:** Juno (velocity-reviewer), 2026-11-19. I did not write the change. No IBKR, no orders, no Trello writes, no secrets, no V1.
- **Under review:** `origin/wip/S11-P07-r2` at `43e3f6a` (one commit, by Kai), against `main` at `30e04f0`, which is also the merge base.
- **Round 2:** `docs/reviews/S11-P07_REVIEW_OUTCOMES_ROUND2_2026-11-19.md`: PASS WITH FIXES, findings R2-1 to R2-5.
- **Files in the diff:**
  - `velocity/engine/outcomes.py`: `_trade` with unknown sessions, `_orders`, `_kept`, `censor`;
  - `velocity/ledger/outcome.py`: `censored.decision`, `_censored`, `_kept`, `_costs`, `_fits`, `_gapped`;
  - `velocity/ledger/log.py`: the floor for a kept path, the `_measured` index and the R2-4 refusal;
  - `docs/DATA_CONTRACTS.md` §3 `outcome`;
  - three test files, one of them new (`tests/velocity/test_outcome_review_round2_s11_p07.py`, 49 tests).
- **Repo changes:** this file only, on branch `wip/S11-P07-r2-review` (from `43e3f6a`).

## Verdict: PASS

- **All four code findings of round 2 are closed** (below):
  - R2-1 by Kai's fix (a);
  - R2-2 by a third option, which I accept over my own two;
  - R2-3 and R2-4 as asked.
  - I checked each with my own fuzz, mutants and probes, not with Kai's scripts.
- **R2-5 is a plan item.** It is outside this diff and still open (Atlas).
- **No P0, no P1, no P2.**
  - Nothing in `velocity/` or `scripts/` calls `censor` or appends an outcome (PROVEN, `git grep` at `43e3f6a`).
  - Outcomes feed no decision, size, level or veto.
  - `net_return` and `velocity/engine/costs.py` are unchanged.
  - `_trade` is unchanged for a window with no gap: its two new branches run only on a `None` session (PROVEN, read `outcomes.py:151-152`, `:161-162`).
- **New findings:** four P3s (R3-1 to R3-4). None blocks the merge.
- **Merge and tick:**
  - The branch may merge.
  - The DE-3 task (`backlog.json:7585`) may be ticked after the merge. Its note says what was built, as R2-5 asked: the record (measured, and censored with or without a kept path), `measure` and `censor`, the ledger's checks with the cost floor, and that the job and the HOLD, TRIM and EXIT outcomes are DE3-2 (a) and (b).
  - Fix timing for the new findings:
    - R3-1 (one assertion) and R3-4 (wording): at the next touch of these files;
    - R3-2: before any writer other than `scripts/load_history.py` stores bars (S14's daily pull);
    - R3-3: goes into task DE3-2 (a).
  - A code fix for R3-1 or R3-2 needs a diff-only check, by Vera's mutants or by me. Text-only fixes need none.

## Round-2 findings

### R2-1 (P2), a censoring dropped a decision return the bars already fix: CLOSED by fix (a)

- **What was built:** a censoring keeps the decision's own path in `censored.decision` (`end`, `entry`, `exit`, `return`) with `quantity`, `quantity_basis` (`DECISION`) and `costs`. It does so when the path ended before the window's first missing or not-OK session (`outcomes.py:214-228`, `:393-402`).
  - The one fill walk, `_trade`, treats a missing or not-OK session as unknown. It returns `None` when the path waits to buy or holds there (`outcomes.py:131-171`).
  - The ledger prices the kept path again with `net_return`, under the run's cost floor outside DEV and BACKTEST (`log.py:650-658`, `outcome.py:405`).
  - It also refuses kept paths that no genuine `censor` builds (`outcome.py:388-429`).
  - The controls stay null (`UNPRICED`, `outcome.py:98`).
- **Does `_trade` with unknown sessions match `measure` on whole data?** Yes (PROVEN, my fuzz `juno_r3_fuzz.py`).
  - My oracle does not call `_trade`. It takes the decision path `measure` finds on the whole data, then applies my own rule for when that path is already fixed before the first gap index `g`:
    - `STOP` or `TIME_LIMIT`: its exit session's index is below `g`;
    - `NOT_FILLED`: `g >= 1` for a DAY or market-on-open entry, and `g >= last` for a GTC entry (every session before the last is known);
    - `HORIZON`: never fixed.
  - The window gaps are of six kinds: halts (one or two sessions), delistings, bars flagged SUSPECT, pre-close (LOOK_AHEAD) pulls, and mixes.
  - 3,300 cases (seeds 31, 32 and 33): 2,854 censored, 373 measurable (correctly refused by `censor`), 73 proposals the types refuse.
  - **946 kept paths** (STOP 551, NOT_FILLED 292, TIME_LIMIT 103). Each equals `measure`'s whole-data decision path and return exactly.
  - **1,908 censorings keep nothing**, each correctly:
    - 605 held to the horizon, and 752 STOP, TIME_LIMIT or NOT_FILLED paths that reached the gap first;
    - 330 NO TRADEs;
    - 110 refused brackets and 111 trailing stops with a flagged first close.
  - 0 kept where my rule says not fixed, and 0 dropped where it says fixed.
  - All 2,854 censorings appended to a real BACKTEST `AppendLog`, and passed `check_outcome` with their own schedule as a PAPER floor.
  - A costlier floor refused all 946 kept paths and none of the 1,908 censorings that keep nothing.
  - `censored.reason` always equals `measure`'s own refusal. `last_bar_session` and `bars_known_at` always equal my own recomputation over the bars known at or after their close.
  - The oracle has teeth: on engine mutants E1 and E3 below it reports 69 and 73 failures in 300 cases.
- **Known answer by my own arithmetic (probe Q1):** buy 100 at 50.00 (outlay 5,001.00); the stop sells at 45.00 on S1; fees 1.00 + (0.0927 + 0.0003 → 0.09); cash 4,498.91. Net = -502.09 / 5,001 = **-0.100398**. The kept path says -0.100398.
- **Can a kept path misstate a return or hide a loss?**
  - Not from a genuine `censor` (fuzz above).
  - The ledger prices every kept return again, and the floor holds (mutants L2 and L3 caught).
  - What remains is what the ledger cannot see (bars), plus one new case (R3-3).
- **My mutants:** E1 to E11 (engine) and L1 to L16 (ledger), 27 in all, all caught by the tests.

### R2-2 (P3), `censor` could build a censoring the ledger refuses: CLOSED; Kai's third option accepted

- **What was built:** a bar stored before its own session's close no longer counts for `last_bar_session` or `bars_known_at` (`outcomes.py:391-392`, `:402`). The ledger's rule is unchanged: at or after that session's close (`outcome.py:377-380`).
- **Judged against my options (INFERRED unless marked):**
  - **(ii), "not yet", fails exactly the delisted case.** The loader stops asking IBKR for a conId it no longer knows (PROVEN, read `scripts/load_history.py:67-77`). So a pre-close pull of a delisted stock's last day is never followed by a pull after the close, and the decision would stay "not yet" forever.
  - **(i), dropping the lower bound for a censoring, gives up a check that now matters.** A kept sale must be at or before `last_bar_session` (`outcome.py:426`). The lower bound then ties that session to a bar known after its close. It checks the newest session, not every bar the path read, so Kai's "guards a kept path's prices" holds only in that narrow sense.
  - **(iii) keeps the ledger's rule and is always buildable** from bars that passed the loader's gate.
    - Its cost: `last_bar_session` can be one session earlier than the vendor's last (partial) row.
    - The record still names that session: `detail` says "bars not OK on 2026-10-19 (SUSPECT)" (probe Q2).
- **Evidence (PROVEN):**
  - **Probe Q2:** a stock delisted at S2's close, with only a pre-close pull of S2. Censored at END and again a week later: `MISSING_BAR`, `last_bar_session` S1, the stop-out on S1 kept, ACCEPTED both times.
  - **Probe Q2b:** a path held at S2 keeps nothing and is ACCEPTED.
  - **Fuzz:** every case with a pre-close pull appended.
  - **Mutants:** E12, E13 and E14 caught. E15 survives the tests (R3-1).

### R2-3 (P3), no test pinned `_agree` on the hold control alone: CLOSED

- The new `MUTANTS` line (`test_outcome_ledger_s11_p07.py:316-320`) catches my round-2 mutant L5 (`_agree` checks the decision path only): "paths.hold_to_horizon sells at 2026-10-21's open at 70; the next-open control's open is 55".

### R2-4 (P3), a `MISSING_BAR` censoring over a measured outcome: CLOSED

- **What was built:** `_measured` holds every (decision, horizon) with a `MEASURED` outcome in its chain (`log.py:471`, `:512-513`). It is filled by the shared `_index`, so a reopen rebuilds it (`:473-476`). Outside DEV and BACKTEST, a `MISSING_BAR` censoring of a pair in it is refused (`:685-692`).
- **Evidence (PROVEN, probe Q6; local temp ledgers only):**

  | Route | PAPER | LIVE_READ_ONLY | LIVE | DEV, BACKTEST |
  | --- | --- | --- | --- | --- |
  | measured → `MISSING_BAR` | refused | refused | refused | accepted |
  | measured → `BAR_NOT_OK` | accepted | accepted | accepted | |
  | measured → `BAR_NOT_OK` → `MISSING_BAR` | refused | refused | refused | |
  | the same after a reopen | refused | refused | refused | |
  | … → measured again → `MISSING_BAR` | refused | refused | refused | |
  | `MISSING_BAR` → `MISSING_BAR`, never measured | accepted | accepted | accepted | |

  - **Probe Q7:** a kept-path `MISSING_BAR` censoring over a measured stop-out in PAPER passes the floor and is then refused by R2-4.
  - `BRACKET_REFUSED` over a measured outcome stays allowed (Kai's test).
  - **Mutants:**
    - R1 (no check) is caught;
    - R2 (only the current outcome counts, so the two-step route passes) is caught;
    - R3 (the index lost on reopen) is caught;
    - R4 (applied in DEV and BACKTEST too) is caught;
    - R5 and R6 (`BAR_NOT_OK` or `BRACKET_REFUSED` refused too) are caught.

### R2-5 (P3), plan routing: open, outside this diff

- Both DE3-2 tasks still sit in S11-P07 (`backlog.json:7617`, `:7621`).
- The round-2 entry (`backlog.json:7624`) is a bare string, not a task. It also words R2-3 as "so _agree must check the decision path"; R2-3 is about the hold control.
- Whoever closes this round should rewrite that entry as a task and tick it.

## New findings

### R3-1 (P3, tests): no test pins that a flagged bar known after its close still counts for `last_bar_session`

- **Where:** `velocity/engine/outcomes.py:391`. `settled` keeps a bar by its clock (`known_at` at or after its close), not by its flag. So a bar flagged SUSPECT for another reason (IMPOSSIBLE, DUPLICATE, NEGATIVE_VOLUME) still marks where the data stops. That is the contract (`DATA_CONTRACTS.md:172`).
- **Evidence (PROVEN):**
  - Mutant E15 (`settled` by `quality == "OK"`) passes all 430 outcome and ledger tests.
  - My fuzz catches it: 34 failures in 400 cases. Example: `last_bar_session 2026-11-24 != mine 2026-11-25`, where 11-25's bar is flagged but known after its close.
  - `test_a_suspect_bar_and_a_refused_bracket_are_censored` (`test_outcome_review_s11_p07.py:87-97`) asserts only the reason.
- **Failure scenario (INFERRED):** a later change counts only OK bars. A stock whose last bars were flagged then reports its data stopping earlier than it does, and the ledger cannot tell.
- **Fix:** one test. END's bar is flagged SUSPECT but known after its close, and S3 is missing. The censoring names `last_bar_session` END, with `bars_known_at` that bar's `known_at`.

### R3-2 (P3, hardening): `censor` relies on the loader's gates in two new places

- **Where:**
  - `settled` reads the clock and the calendar (`outcomes.py:391`);
  - `_kept`'s `usable` reads the flag (`:227`), as `measure` does (`:322`).
- **Evidence (PROVEN, probes on `43e3f6a`):**
  - **Q3, a pre-close pull stored with quality OK** (the store accepts it).
    - Setup: the S1 bar is pulled two hours before its close, the data stops after S1, and the stop at 45 is hit in that partial bar.
    - `censor` keeps a `STOP` on S1 with `last_bar_session` 2026-10-15. The ledger refuses it: "last_bar_session is at or after entry_session".
    - It fails closed, but this is R2-2's class again: a record `censor` built that the ledger refuses. Its price also came from a bar that had not closed.
  - **Q4, a bar dated on a non-session day** (Saturday 2026-10-10) in the month before the decision, with a halt in the window.
    - `censor` raises `NotSessionError` from `calendar.close_utc` at `:391`.
    - `main`'s `censor`, on the same store, built the censoring (`MISSING_BAR`, `last_bar_session` 2026-10-21).
- **Reachable today?** No (PROVEN, read).
  - The only code that stores bars is `scripts/load_history.py:95-96`.
  - It runs `check_bars` with the XNYS calendar: a pre-close pull is marked SUSPECT (`quality.py:42-43`, `:62`), and a bar on a non-session date raises before anything is stored.
- **Risk (INFERRED):** another writer (S14's daily pull, a repair tool) that skips that gate.
- **Fix:**
  - One predicate for a usable bar (quality OK and known at or after its session's close), used by `measure`'s window check, `_kept` and `settled`.
  - `settled` skips bars whose date is not a session (`calendar.is_session`), or `BarStore.add` refuses them and early bars marked OK.
  - A test for each.

### R3-3 (P3, research validity, for task DE3-2 (a)): a censoring can now carry a decision return, so a hand-built one can replace a measured loss with 0

- **Evidence (PROVEN, probe Q5, PAPER with the run's `config_loaded` floor):**
  1. A DAY limit at 50 fills at S1's open. Its stop at 48 gaps on S2's 47 open: measured `STOP`, **-0.062285**.
  2. A hand-built `BAR_NOT_OK` censoring supersedes it. It keeps `NOT_FILLED` with return 0.000000 and `last_bar_session` END.
  3. The ledger ACCEPTS it.
- **Why the ledger cannot simply refuse it (INFERRED):**
  - A genuine `censor` cannot build this record: the fuzz finds every kept path equal to the whole-data path, or none.
  - The one legitimate way to a kept path that differs from the superseded measured one is a corrected earlier bar together with a later flag. A hard ledger rule would block that.
- **What changed:**
  - Before R2-1, a wrong censoring could only drop a loss (null returns).
  - Now it can carry a substitute return, which a summary reading `censored.decision.return` would count as a result.
- **Still open by design** (DATA_CONTRACTS `:174`, `:190`):
  - a path held into the gap keeps no return, for example a stock delisted while held, the case with the largest moves;
  - controls are never kept, so a decision-against-control summary covers measured outcomes only.
- **Fix (task DE3-2 (a), the writer's counts and summary rules):**
  - show apart the censorings that supersede a measured outcome with a kept return different from its measured decision return;
  - count censorings with and without a kept path, by reason;
  - never pool kept returns into a decision-against-control figure.
  - A ledger guard is optional. I do not ask for one.

### R3-4 (P3, docs): two phrases say more than the code

- **`DATA_CONTRACTS.md:172` and `censor`'s docstring (`outcomes.py:365`):** "a bar known after its close". The code and the ledger use "at or after" (`outcomes.py:391`, `outcome.py:378`). A bar stamped exactly at the close counts, as in every test fixture.
- **`DATA_CONTRACTS.md:174`:** the ledger "refuses … an unfilled GTC entry without a bar on the session before `end_session`".
  - It checks only that `last_bar_session` is at or after that session (`outcome.py:418-421`). It cannot see whether that session had a bar.
  - Better words: "whose newest bar is before the session before `end_session`".

## Nothing regressed

- **Full suite**, `pytest tests resources -q` (2026-11-19, cloud, Linux, `.venv`, Python 3.12):
  - branch `43e3f6a` (this checkout): **3802 passed, 13 skipped**, 0 failed. This matches Kai's count.
  - `main` `30e04f0` (detached worktree, since removed): **3752 passed, 13 skipped**.
  - The difference is +50 tests (49 new and 1 `MUTANTS` line), and no test was removed.
  - A `git archive` copy fails 26 tests in `resources/test_team_roster.py` and `resources/test_trello_sync.py`, because they need a git checkout. That is my setup, not the code.
- **Outcome and ledger tests, by file:**

  | File | `main` | `43e3f6a` |
  | --- | --- | --- |
  | `test_outcomes_s11_p07.py` | 41 | 41 |
  | `test_outcome_ledger_s11_p07.py` | 103 | 104 |
  | `test_outcome_review_s11_p07.py` | 38 | 38 |
  | `test_outcome_review_round2_s11_p07.py` | (new) | 49 |
  | `test_ledger.py` | 198 | 198 |
  | **Total** | 380 | **430** |

- **Edited tests:** the edits in `test_outcome_review_s11_p07.py` only pass the schedule that `censor` now requires.
  - The PAPER no-config test still proves its point: a censoring that keeps nothing needs no floor.
- **`py_compile`** of the six changed Python files is clean.
- **Fresh imports** of `velocity.ledger`, `velocity.ledger.outcome`, `velocity.engine.outcomes`, `velocity.engine.runner`, `velocity.risk` and `velocity.broker` work.
- **`trello_sync.py --check`:** "backlog OK: 204 cards, 10 labels".
- **CI** collects the new file through `pytest tests/velocity` (`.github/workflows/tests.yml:98`).
- **`asdict(schedule)`** replaces the field loop. It is the same for `Schedule`'s flat Decimal and bool fields (`costs.py:61-72`).

## Probes (scratchpad, not committed)

- **`juno_r3_fuzz.py`:** seeds 31 (300 cases), 32 (1,500) and 33 (1,500), with the oracle above.
  - Decisions are random: market-on-open, limit and stop entries, DAY or GTC; STP, trailing or no stop; plans of 1 to H+1 sessions; horizons of 1 to 8.
  - Decision dates span the Thanksgiving and Christmas early closes.
- **`juno_r3_mutants.py`:** 38 mutants of my own, each applied to a copy of the tree.
  - 37 are caught by the 430 outcome and ledger tests: E1 to E14, L1 to L16, R1 to R6, and R2-3's L5.
  - E15 survives the tests and is caught by the fuzz (R3-1).
- **`juno_r3_probes.py`:**
  - Q1: the known answer;
  - Q2 and Q2b: a delisting after a pre-close pull;
  - Q3: an unmarked early bar;
  - Q4: a non-session bar, also run on `main`;
  - Q5: a hand-built kept 0 over a measured loss;
  - Q6: the R2-4 routes in five modes;
  - Q7: a kept path and R2-4.
  - The LIVE_READ_ONLY and LIVE ledgers were local temp files, removed after the run. Their `config_loaded` record was the PAPER one with only `mode` changed: no account, no allow list, no broker.
- I did not use Kai's scratch scripts in the shared scratchpad (`fuzz_kept.py`, `mutate_r2.py`, `probe_ledger.py`, `probe_r2.py`, `probe_r24.py`).

## Evidence labels

- **PROVEN:** every command, probe, mutant, fuzz count, grep and line named above, run or read by me at `43e3f6a` (and at `main` `30e04f0` for the baseline and probe Q4).
- **INFERRED:**
  - that (ii) would stall a delisted stock forever;
  - what the lower bound guards for a kept path;
  - R3-1's and R3-2's failure scenarios;
  - why the ledger cannot refuse R3-3's record;
  - the bias of the paths still unpriced.
- **PROPOSED:** the fixes for R3-1 to R3-4, and the tick note.
