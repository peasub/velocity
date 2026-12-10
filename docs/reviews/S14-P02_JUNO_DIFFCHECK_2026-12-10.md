# S14-P02 diff check: Kai's fixes for Juno's round-1 follow-ups (P2-1, P3-1 to P3-4, P3-6)

- **Reviewer:** Juno (by `juno`), 2026-12-10, cloud cycle. I wrote none of the code under review. I made no IBKR connection, placed no orders, used no network, made no Trello writes, and touched no secrets and no V1 files. I changed no production code and no plan file. This file is my only change, on `wip/S14-P02`.
- **Under review:** Kai's `d44b7c4` on `wip/S14-P02`, against its parent `f12f38c`. Round 1 is `docs/reviews/S14-P02_JUNO_REVIEW_2026-12-09.md`. This is a diff check, not a new round.
- **Method:** my own scripts in the session scratchpad, outside the repo. Every record is built by hand, never by the code under check. I ran mutants only on a fresh copy of the tree (`juno_tree`), never on the worktree; I restored each one and compared it with the worktree afterwards. Kai's `mutate.py` and his copy `tree` are in the same scratchpad, and I used neither.
  - `probe_ledger.py`: 32 decision records, each appended to a real PAPER `AppendLog` and read by the outcome reader (`outcomes._read`); 3 more for Kai's question, also read by the restart reader (`EarlierDecisions.plan`).
  - `fuzz_ledger.py`: 6,000 random one- and two-field edits of 6 good records, testing that whatever the ledger accepts, the outcome reader reads.
  - `probe_alert_len.py`: the lost-plan alert for 13 reasons the real restart reader gives, × 4 security ids, through the real `_plan_lost` and a BACKTEST outbox.
  - `juno_mutate.py`, `juno_mutate2.py`: my mutants J1 to J6. `juno_fixnow.py`: Kai's question, measured, and M9 run by me.

## Verdict: PASS WITH FIXES (doc-only; no new round)

There are no P0, P1 or P2 findings. Every claimed fix is correct and tested:
- P2-1: the alert's advice now comes first and cites the runbook.
- P3-1: the ledger reads the whole decision.
- P3-2: a test pins that a BUY approved in the same run is never rebuilt.
- P3-3: `earlier` is redefined, and a replay stopped twice is tested.
- P3-4: the docs are updated.
- P3-6: the outcome reader reads both plans with `ExitPlan.from_record`.

Two P3s remain, both outside the code:
- **DC-1 (fix before merge, doc-only).** The new contract sentence says the ledger refuses "a decision a reader would refuse". That is false for a record with no `schema`, and for a BUY with no `plan` key: Kai's own open question. The exact replacement text is below. Nova can check it by grep, so it needs no third round.
- **DC-2 (at close, planning; Atlas).** P3-5's route to S14-P07 is recorded only on S14-P02's task line. Add it to S14-P07 itself.

**Kai's open question: route it, do not fix it now** (reasons below).

## Tests (PROVEN, run 2026-12-10, `.venv`, Python 3.12, branch at `d44b7c4`)

| Check | Result |
|---|---|
| `pytest tests/velocity -q` | **4850 passed, 12 skipped, 1 xfailed** (387 s). This matches Kai. The one xfail is the existing strict xfail in `test_s13_p07_foreign_orders.py:461`, not from this diff. |
| `pytest tests -q --ignore=tests/velocity` | 402 passed, 2 skipped |
| `resources`: `pytest tests -q` | 292 passed, 1 skipped |
| `tests/velocity/test_exit_plans_s14_p02.py` | 92 passed (17 tests before this commit, 25 after; none removed) |
| `py_compile`, and importing each module alone (the 6 changed modules) | clean. `ledger.log` now imports `Proposal` from the module it already imported `Leg` and `ExitPlan` from, so there is no new import cycle. |
| `trello_sync.py --check` | backlog OK (210 cards) |
| Test files changed by the fixtures (7) | 0 test functions removed. The only `pytest.raises` line removed is the SeamError match, which is replaced by the new wording. No assertion was removed. |
| My mutants | **7 of 7 killed** (table below) |

| Mutant (mine, on the copy) | Killed by |
|---|---|
| J1: `as_of` in other ISO text (`20261015`, `2026-W42-4`) accepted | `test_a_decisions_session_is_a_date_or_its_iso_text` (2 cases) |
| J2: `earlier` deduplicated by decision id (it would hide "first-twice") | `…[recorded twice]` and `…stopped_twice_without_every_earlier_journal_once_fails_closed[first-twice]` |
| J3: a BUY's STP at its LMT entry accepted (`>=` → `>`) | `test_the_ledger_refuses_a_decision_proposal_would_refuse…[a BUY whose stop is at its limit entry]` |
| J4: the ledger reads `as_of` cut to 10 characters | `…iso_text[2026-10-15T00:00:00+00:00]` |
| J5: the snapshot's plan read with `ExitPlan(...)` again (P3-6) | `test_the_outcome_reader_reads_both_plans_with_the_restarts_reader` |
| J6: the check that `legs` is a list dropped | `…leg_leg_would_refuse[legs that are a mapping]` |
| M9 (round 1's survivor), run by me | `test_a_plan_less_buy_approved_in_this_run_is_never_looked_up_as_a_lost_plan` |

## Each round-1 item

| Item | Status | Evidence |
|---|---|---|
| **P2-1** (the alert's "sell by hand") | **Fixed** | PROVEN. `runner.py:724-727`: "To sell it yourself, follow docs/runbooks/KILL_COMMAND.md §2: stop the engine, then turn the stop into the sale, one seller at a time; a hand sale beside the resting stop could sell the shares twice." That matches the runbook's §2 steps 1 and 2. "If the plan says so" is gone. The advice now comes before the reason, so the outbox's cut at 600 characters (`alerts.py:93`) shortens only the reason. `probe_alert_len.py` shows two things. First, the advice ends at character 355 to 384, and is first cut only when a security id reaches 257 characters. Second, the longest realistic alert is 600 characters, a plan recorded with three extra fields; there the reason is cut and the advice is whole. Kai's figure of 592 for the longest test case is confirmed: I measured the 19 lost-plan alerts in the package tests in-process. The `§` sign is not new to alerts (`halt_history.py:280`), and Telegram gets UTF-8 (`notify.py:79`). |
| **P3-1** (the ledger stops at the leg) | **Fixed** | PROVEN. `log.py:515-529` runs `Proposal.from_record`, which `outcomes._read` (`outcomes.py:441`) also uses. In `probe_ledger.py`, all 9 of my round-1 shapes are refused, with nothing written, and the outcome reader refuses each one too. They are: a HOLD with a leg; a BUY with an exit leg, with two entries, or with no entry; an EXIT with an entry leg; a BUY whose STP is at its LMT entry, or above it; a BUY whose stop is for fewer shares; a HOLD with a plan; and a TRIM as an LMT. Six more of my own are refused as well: an EXIT with no legs; a TRIM with null legs; a BUY with two stops; a plan with an extra field; a NO_TRADE with a plan; and legs given as a mapping. Seven good shapes are accepted and read back. In the 6,000-record fuzz run, the ledger accepted 306 records and the outcome reader read all 306. Every exception the ledger raised was `LedgerRefused`, except a TypeError at `log.py:785`, which predates this diff (Note 1). |
| `as_of` refusal (new) | **Correct** | PROVEN. 9 forms are refused on append, and the outcome reader refuses each: `20261014`, `2026-W42-3`, `2026-287`, date-time text, a `datetime`, None, an int, and leading or trailing space. A `date` and `YYYY-MM-DD` text pass. It cannot refuse an engine record: `Proposal.session` is exactly a `date` (`types.py:200`), and `decision_record` writes `as_of` from it, so it is stored as `YYYY-MM-DD`. `resume.py:169` compares `as_of` as text, so the rule protects that comparison. As the docs say, older ledgers are not checked again on open. |
| **P3-2** (the M9 test gap) | **Fixed** | PROVEN. My own M9 run is killed by the new test, which asserts `alerts.all() == []` for entry rules run alone with no restart. |
| **P3-3** (`earlier` over two restarts) | **Fixed** | PROVEN. The runner docstrings (`:889-893`, `:1016-1019`), the SeamError (`:898`) and `plans.py:14-16` all say "the journals of every earlier run of this replay, in order, each once". There are three tests of a replay stopped twice, with two recorded 5-session plans and exit.v1's plan, and each equals the run without the stops. Two edge tests fail closed with one alert: the previous journal alone, and the first journal given twice. J2 shows that the edge tests matter. |
| **P3-4** (stale docs) | **Fixed, with DC-1 below** | PROVEN. DATA_CONTRACTS §3 `plan` (`:164`) now describes the rebuild, the reader's refusals, the alert and the S14-P07 route. The §3 "read whole" bullet (`:130`), the `log.py` docstring (`:76-81`) and `EVIDENCE[NO_EXIT_PLAN]` (`exits.py:96-98`) are updated too. A repo-wide grep finds no other stale "to be built" or "S14 task" for the plan, except `service.py:149`, which is P3-5. My round-1 note on old records being checked with today's rules is now in `plans.py:16-17`. |
| **P3-6** (the outcome reader's plan) | **Fixed** | PROVEN. Both places now use `ExitPlan.from_record`: `_typed` (`outcomes.py:320`) directly, and `_read` through `Proposal.from_record`. J5 is killed. |
| **P3-5** (the PAPER start step) | **Routed, but only half recorded** | See DC-2. |

## Findings

### DC-1 (P3, docs; fix before merge): "a decision a reader would refuse is refused" is not true for `schema`, nor for a BUY's `plan` key
- **Where:**
  - `docs/DATA_CONTRACTS.md:130`: "`legs` and `plan` may be missing or null (none). So a decision a reader would refuse is refused before anything is written."
  - `velocity/orchestrator/types.py:249`: "so the ledger refuses any decision a reader would".
  - `velocity/ledger/log.py:77-78`: "is read whole as its readers read it".
- **Failure scenario:** someone writing a tool that appends decisions trusts the contract. Their PAPER ledger then takes a record with no `schema`, or a BUY with no `plan` key. Both readers refuse it later. The outcome reader refuses a record that is not `velocity.decision.v1` (`outcomes.py:436`). The restart reader refuses both shapes (`plans.py:80`, `:98`). So a restart holds that position NO_EXIT_PLAN, with the urgent alert. This fails closed and cannot happen through the engine, but the contract states the opposite.
  - "May be missing or null" is also imprecise. A BUY, TRIM or EXIT whose `legs` are missing or null is refused: my probe's "EXIT with no legs" and "TRIM with null legs" cases.
- **Evidence:** PROVEN (`probe_ledger.py`).
  - No `schema`, or `velocity.decision.v0`: the ledger accepts and writes 1 record; the outcome reader refuses; the restart reader raises `PlanUnreadable` ("not a velocity.decision.v1 record").
  - A BUY with no `plan` key: the ledger accepts; the outcome reader reads it; the restart reader raises `PlanUnreadable` ("has no plan field").
- **Fix (PROPOSED, exact text; doc-only):**
  - `DATA_CONTRACTS.md:130`: replace the two sentences quoted above with: "`legs` may be missing or null only on a `NO_TRADE`, `WATCH` or `HOLD` (a `BUY`, `TRIM` or `EXIT` without its legs is refused); `plan` may be missing or null. So a decision whose legs, plan or action a reader would refuse is refused before anything is written. Two reader checks are not made on append (Juno's S14-P02 diff check, DC-1; routed): the record's `schema`, and a BUY's `plan` key. The outcome reader refuses a record that is not `velocity.decision.v1`, and the restart reader refuses both (`plan`, below), so such a record fails closed with the lost-plan alert. `journal.decision_record`, the one writer, always writes both."
  - `types.py:249`: "so the ledger refuses any decision whose legs, plan or action a reader would refuse (…); the record's ``schema`` and a BUY's ``plan`` key are the readers' own checks (DATA_CONTRACTS §3)".
  - `log.py:77-78`: "and its legs, plan and action are read as its readers read them … (the ``schema`` and a BUY's ``plan`` key are not checked here: DATA_CONTRACTS §3)".
  - No test changes. Nova can check this by grep at close.

### DC-2 (P3, planning; at close, Atlas): P3-5's route is recorded on S14-P02's task, not on S14-P07
- **Where:** `planning/backlog.json`. S14-P02's follow-up task says "P3-5 service.py:149 PAPER start step, to S14-P07". S14-P07's own start-sequence task still lists "the exit plans (S14-P02)", and `velocity/runtime/service.py:149` still says `not_built("the exit plans at start (S14-P02)")`.
- **Failure scenario:** S14-P02 closes, and S14-P07's builder reads only S14-P07's tasks. They expect S14-P02 to have built a start step, which it did not: the rebuild is lazy, inside `run()`. So the stub is either kept, naming a finished package, or retired without the start-time readability check.
- **Evidence:** PROVEN (I read the backlog's S14-P02 and S14-P07 tasks).
- **Fix (PROPOSED):** Atlas adds one task to S14-P07: "From Juno's S14-P02 review, P3-5: `run()` rebuilds plans lazily, at the first close with a holding. Make the start step a readability check (each held position's opener through `EarlierDecisions.plan`, with the alert at start), or retire the stub at `service.py:149` with a pointer to `run()`." This is a backlog edit, not Kai's. I did not edit the plan.

## Kai's open question: the ledger accepts a decision with no `schema`, and a BUY with no `plan` key

**My view: route it (P3); do not fix it in this package. Fix the wording now (DC-1).**
- **It fails closed today** (PROVEN, above). Each reader that needs the field refuses the record. A restart that cannot read the plan holds the position under its stop with NO_EXIT_PLAN and one urgent alert. Nothing is sold on a guessed plan.
- **The engine cannot produce such a record** (PROVEN). `journal.decision_record` is the only writer of `decision` records: I grepped `velocity/` for writers. It always writes `"schema": SCHEMA` (`journal.py:253`) and a `plan` key, null when there is no plan (`:260`). The ledger is append-only, so only a tool or test calling `AppendLog.append` with a hand-built record reaches this.
- **A fix now is wider than this diff** (PROVEN, measured). On the copy I made the ledger also refuse a non-v1 `schema` and a BUY with no `plan` key. 224 tests in 8 files failed:
  - `test_ledger.py`: 146;
  - `test_s13_p07_stop_gate.py`: 47;
  - `test_ledger_review_s11p07.py`: 13;
  - `test_executions_s13p10.py`: 9;
  - `test_ledger_review_s11p07_r2.py`: 5;
  - `test_s13_p07_confirm.py`: 2;
  - `test_run_vh07.py` and `test_s13_p07_live_exposure.py`: 1 each.

  They are mostly fixture constants with no `schema`. That edit is mechanical, but it needs its own check, and this package is at its review-round limit (`docs/team/MODEL_POLICY.md` §3). The 27 failures in `tests/` on the copy were also there without the change: they come from the copy having no `.git`.
- **It needs one small design choice.**
  - `log.py` cannot import `journal.SCHEMA`, because `journal.py:51` imports `velocity.ledger.log` (PROVEN, read). So the ledger needs its own constant, kept equal by a test, as `HALT_TRIGGERS` is.
  - The ledger should accept a set of known decision schemas, so a later `velocity.decision.v2` does not need a ledger change in the same commit (PROPOSED).
- **Route (PROPOSED; Atlas places it):** S14-P07, beside P3-5, since both concern reading a held position's plan at restart, or the next package that touches the ledger's decision checks. Task: "The ledger refuses a decision whose `schema` is not a known decision schema, and a BUY without a `plan` key (null allowed); fixtures carry `schema`. From Juno's S14-P02 diff check, DC-1, and Kai's question."

## Notes (not findings)
1. **This predates the diff and is outside it:** `log.py:785` (`plain["action"] not in ACTIONS`, a frozenset) raises `TypeError`, not `LedgerRefused`, when `action` is a list or a mapping. That was 208 of the 6,000 fuzz records, and all 208 had an unhashable `action`. The base has the same line (`f12f38c`, `log.py:787`). Nothing is written, so it fails closed. It could ride with the route above: check `type(plain["action"]) is str` first.
2. **The fixture changes weaken nothing.** Six files now give hand-built decisions the legs their action needs: a BUY gets an entry (and a stop in `test_ledger.py`), and an EXIT gets an exit leg. `test_risk_engine.py` now builds its record with the real `decision_record`. The ledger's intent checks never read a decision's legs (`log.py:978` reads only its action), so no test's meaning changes. Every refusal a test expected is still raised with the same words.
3. My P3-1 fix text asked to "make the test's good-leg record an EXIT": that is done (`EXIT_RECORD`). The HOLD with a leg is now a refused case in `WHOLE`.

## Suggested team.log line (for Nova to record)

`{"date": "2026-12-10", "by": "juno", "item": "S14-P02", "did": "Diff check of d44b7c4: PASS WITH FIXES (doc-only). P2-1, P3-1 to P3-4, P3-6 fixed and tested; suites 4850/402/292 pass; 7 of 7 own mutants killed (M9 included); 9 round-1 shapes + 6 more refused, 6,000-record fuzz: all 306 accepted records read by the outcome reader. DC-1: narrow 'a decision a reader would refuse is refused' (schema, BUY plan key) in DATA_CONTRACTS §3, types.py, log.py. DC-2: add P3-5 to S14-P07's tasks. Kai's schema/plan-key question: route (fails closed; fix touches 224 tests in 8 files). docs/reviews/S14-P02_JUNO_DIFFCHECK_2026-12-10.md"}`
