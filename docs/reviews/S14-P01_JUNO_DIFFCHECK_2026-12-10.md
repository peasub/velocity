# S14-P01 diff-check: Kai's fixes for Juno's follow-ups (P3-1 to P3-5, P3-7, P2-2 (c))

Reviewer: Juno (by `juno`), 2026-12-10, cloud cycle. Author: Kai (commits 260d0cd and 0d6697b on `wip/S14-P01`; diff `main...origin/wip/S14-P01`). I am read-only on code. This file is my only change, on branch `wip/S14-P01-review`. This is review round 2 of 2 for these follow-ups (round 1: `docs/reviews/S14-P01_JUNO_REVIEW_2026-12-09.md`).

## Verdict: PASS WITH FIXES

There are no P0 or P1 findings.
- **Code fixes: all correct.** P3-1 to P3-5 and P3-7 are fixed, tests pin them, and 10 of 11 mutants are killed. The one survivor is equivalent.
- **ADR-002 rule 3 doc updates: correct.** Dropping "PROPOSED until Juno's check" is justified.
- **One P2 fix before merge (F1).** The new P2-2 (c) sentence in DATA_CONTRACTS §3, and the same idea in ADR-002 rule 6, says the six `KNOB_DEFAULTS` knobs run as recorded. That is false for three of them. It is a doc fix with exact text below, and it needs no third review round: Nova can check it by grep.
- **Kai's recommendation (a) for Rowan is sound, but its scope needs one correction (F2).**

## What I checked, and the evidence

1. **Suites (PROVEN, this host, Python 3.12, branch at 0d6697b).**
   - `pytest tests/`: 5073 passed, 14 skipped, 1 xfailed. This matches Kai's 5073.
   - `pytest resources/`: 297 passed, 1 skipped.
   - The four config test files: 248 passed.
   - `py_compile` is clean on the six changed Python files.
   - `trello_sync.py --check`: backlog OK.
2. **Independent recomputation (PROVEN; my own scratch script, with its own canonical JSON and SHA-256, never `loader._sha`).**
   - My own classification of the raw `knobs.toml` (owner RISK, or section `risk`/`portfolio`) equals `Settings.risk_knob_names`: the five `live_*` knobs and `pending_result_alert_minutes`.
   - None of them is in `knob_values`, which holds the other 18.
   - `risk_hash` recomputed from `{risk, portfolio, risk_knobs}` matches in PAPER. Round 1 covered all five modes; this diff does not change the hash.
3. **Mutation run (PROVEN; 11 mutants on an exported copy, never in the repo).**
   - Killed (10):
     - `_flat` keeps a previous record's `risk` section, or its RISK knobs;
     - `startup_records` passes no names;
     - `Settings` carries no names;
     - owner-only, section-only, or `risk`-section-only classification;
     - hiding by a `live_` prefix, or by absence from the registry;
     - dropping `portfolio` along with `risk`.
   - Survived (1), equivalent: hiding only on the previous side. `Settings.loaded_record()` never puts a `risk` section or a RISK knob in the current record, so the current side has nothing to hide.
4. **Each round-1 item.**

   | Item | Status | Evidence |
   |---|---|---|
   | P3-1 | Fixed | `loader.py:292-299` drops a `risk` section and `risk_knob_names` on both sides. The test is `test_config_startup_s14p01.py:253`. The residual is P3-B below. |
   | P3-2 | Fixed | §3 says exactly what stays out and what is listed. `:273` tests both halves: `portfolio.max_positions` is listed and flips the flag; `live_max_positions` shows as the flag only. |
   | P3-3 | Fixed | `engine.py:362` and `:470`, and `DECISIONS.md` rule 5's main bullet. A repo-wide search finds no other stale definition: the remaining "risk and portfolio sections" phrases are LIVE_READ_ONLY's equality check, which uses the same `risk_knobs` and stays correct, and old review files. |
   | P3-4 | Fixed | The sentence is in §3's "RISK knobs" bullet. |
   | P3-5 | Fixed | `:294` is parametrized over OPERATOR in `risk`, RESEARCH in `portfolio`, and RISK in `execution`. Both halves are killed (M5, M6, M7). |
   | P3-7 | Fixed | `startup.py:98` has the space, and the backlog status is IN PROGRESS. |

5. **"PROPOSED until Juno's check" removals: justified.**
   - Round 1 allowed them for the rule 3 point "once P3-2 and P3-3 are applied", and both are applied.
   - The "In code" heading's tasks 1-6 passed round 1.
   - The record headers (`(PROPOSED; S12, …)`) and ADR-002 itself stay PROPOSED, which is correct because ADR-002 covers operator-reserved subjects.
6. **Acceptance test's "changed knob" (P2-2 (c)): correct.** `slippage_bps` runs from Settings. My probe shows `EntryRules.from_settings(s).fees.slippage_bps == 8` after the edit. `Risk.from_settings` builds the same `Schedule` (`engine.py:435`), and a mode file may not set it (`loader.py:375-377`), so `values` and `knob_values` cannot disagree.
7. **Secrets and order paths (PROVEN, scan of the 143 added lines and both commit messages).**
   - No account-shaped string, token, key or password.
   - No `placeOrder`/`cancelOrder`, no IBKR client import, no `connect(`.
   - `risk_knob_names` holds names only, which are already public in `knobs.toml`, and it is not in `loaded_record()`.
   - All `changed_record` callers pass the new keyword-only `risk_knobs`: 1 in code and 6 in tests.

## Findings

### F1 (P2): the new §3 sentence says three knobs run as recorded, but they run as code constants
- **Where:**
  - `docs/DATA_CONTRACTS.md:196` says: "The loader reads six knobs into `values` (`loader.KNOB_DEFAULTS`: the liquidity floors, `research_stale_days`, the two slippages and `fill_participation`), so their recorded value is the one that runs".
  - `docs/DECISIONS.md:116` (rule 6, Precedence) says the same by implication: "the default of the settings it reads (`loader.KNOB_DEFAULTS`); every other knob still runs as its code constant".
- **Evidence (PROVEN, grep and probe):** nothing in `velocity/` calls `settings.get("universe", …)` or `settings.get("execution", "participation")`.
  - **Liquidity floors.** The entry rules filter with the constants `velocity.data.universe.MIN_PRICE` and `MIN_DOLLAR_VOLUME_20D` (`velocity/orchestrator/entry.py:463-467`), and every decision names those constants (`:253-254`). `universe.eligible`, which takes the floors as parameters, has no caller.
  - **`fill_participation`.** Fills use `velocity.engine.fills.PARTICIPATION` (`fills.py:32, 95, 132`).
  - **`research_stale_days`.** It runs from Settings only in risk's own window (`risk/engine.py:436`). The research view's window comes from the provider (`engine/view.py:159`), whose wiring defaults to `botdata.STALE_DAYS` (`engine/wiring.py:141`), until S14-P07's wiring passes it.
- **Failure scenario (PROVEN, probe):**
  1. Someone makes an uncommitted edit of `knobs.toml`: `liquidity_min_dollar_volume_20d` from 5000000 to 1000000, and `fill_participation` from 0.10 to 0.05.
  2. `config_changed` lists `universe.min_dollar_volume_20d`, `knobs.liquidity_min_dollar_volume_20d`, `execution.participation` and `knobs.fill_participation` with the new values, and §3 now tells the reader those values run.
  3. Every entry still filters at $5,000,000 and names 5000000, and every fill still takes 10%.
  4. A study grouping runs by `config_hash` would credit outcomes to settings that never ran.
- **My own share:** round 1 said "12 of the 18 listed knobs have no loader read path", which framed the six `KNOB_DEFAULTS` knobs as safe. The correct count is 15 of 18 that run as code constants, with `research_stale_days` only partly from Settings. Kai's wording inherited my framing.
- **Fix (before merge; doc only).**
  1. In §3, replace the sentence from "The loader reads six knobs" through "(Juno's S14-P01 review, P2-2)" with: "The loader reads six knobs into `values` (`loader.KNOB_DEFAULTS`), but only the two slippages run from there (`Schedule.from_settings`), and `research_stale_days` only in risk's own window (`Risk.from_settings`). The liquidity floors, `fill_participation`, the research provider's window and every other knob run as their code constants. Those equal the registry value at a clean commit (`tests/velocity/test_knobs.py`), but not after an uncommitted edit of `knobs.toml`, and the same holds for the `universe` and `execution.participation` entries in `values` (Juno's S14-P01 review, P2-2; diff-check F1))". The double `)` also closes P3-A.
  2. In `DECISIONS.md:116`, replace "the default of the settings it reads (`loader.KNOB_DEFAULTS`); every other knob still runs as its code constant" with "the default of six settings (`loader.KNOB_DEFAULTS`), but only the slippages and risk's research window run from them; the liquidity floors, `fill_participation` and every other knob still run as their code constants".
  3. Pin it in `test_every_field_the_test_checks_is_named_in_data_contracts`: `assert "so their recorded value is the one that runs" not in loaded`.

### F2 (P2, for Rowan's decision): Kai's option (a) is the right fix, but as worded it would miss the same three knobs
- **Kai's words:** "refuse to start in every mode when a knob the loader does not read differs from its code constant (test_knobs' `code` check, run at start)".
- **The gap:** the loader does read the liquidity floors and `fill_participation`, so "a knob the loader does not read" exempts them. They then keep F1's failure even after (a) is built.
- **Fix: scope (a) as test_knobs' check does,** that is, every knob with a `code` reference (`CODE_KNOBS`: 18 today, `pending_result_alert_minutes` included). CI already holds all 18 equal at a clean commit, `slippage_bps` among them, so this refuses nothing that CI allows. Alternatively, wire the floors and participation to Settings first, and exempt only knobs with a real Settings consumer.
- **The rest of Kai's case: AGREE (INFERRED from the code).**
  - It fails closed.
  - It makes `knob_values` and the RISK part of `risk_hash` true by construction.
  - It needs no git on the runtime host.
  - Keeping (b), the dirty-tree flag, for S18-P02 is right: (a) cannot see a code constant edited together with its registry entry.
- **Notes for whoever builds it:**
  - compare as `Decimal(str(code)) == Decimal(str(value))`, as test_knobs does;
  - a `code` module must not need `velocity.config` half-initialized (a lazy import inside `load()` is fine);
  - add a test in which the old acceptance case (an uncommitted `earnings_blackout_sessions` 21 → 10) now refuses to start, naming the knob;
  - record it as a dated sub-bullet of ADR-002 rule 6, which stays PROPOSED until Juno checks it.

### P3-A: unclosed parenthesis in §3's `knob_values` field
- **Where:** `DATA_CONTRACTS.md:196`. The field text from "knob_values (the registry value" to " · allow_list_masked" opens four parentheses and closes three.
- **Fix:** F1's replacement text closes it.

### P3-B: P3-1 hides by today's registry names, so a retired RISK knob in a hand-made previous record is named
- **PROVEN, probe:** a previous record with `knob_values.live_retired_cap_usd = "99"` gives `changed_keys == ["knobs.live_retired_cap_usd"]`.
- **Who could hit it: nobody, short of a hand-written ledger record.** The first build that wrote `knob_values` already split the RISK knobs out (`_is_risk_knob` is in it). A hand-written record would also have to be appended through the hash-chained `AppendLog`.
- Hiding by absence would hide retired non-risk knobs too, which Kai's test deliberately lists.
- **Fix:** accept it. DATA_CONTRACTS already says it drops "the names in `Settings.risk_knob_names`", which is exact. Optionally narrow `startup.py:13-14` to "a RISK knob of today's registry".

### P3-C: P2-1 and P3-6 have no task in S14-P07 yet
- Kai's task note says so, and I confirmed it: S14-P07's seven tasks name neither the alert outbox retry (P2-1) nor appending `config_changed` before `config_loaded` (P3-6).
- They are tracked only in S14-P01's open follow-up task.
- **Fix (Atlas):** add one S14-P07 task carrying both, with round 1's test (Telegram down at start 1, up at start 2, exactly one message), so S14-P01 can close without losing a P2.

## Not found
- No order path, IBKR connection or secret.
- No change to risk's decisions or limits; only an error text and a docstring changed in `velocity/risk/engine.py`.
- No new knob, so the budget is unchanged at 24 of 25.
- No weakened test: every changed assertion is equal or stricter, and the S-R2-5 test now also pins `Settings.risk_knob_names`.

## Recommendation to Nova
- **Merge `wip/S14-P01` after F1 and P3-A.** These are two doc edits and one test line. No third review round is needed. Check them by grep:
  - "so their recorded value is the one that runs" is gone from §3;
  - "but only the two slippages run from there" is in it.
- **Pass F2 to Rowan with Kai's P2-2 (a)** as the decision to take: scope it to every `code` knob.
- **P3-C goes to Atlas.**
- **Tasks 8-10 keep S14-P01 open.**
- Suggested team.log line: `{"date": "2026-12-10", "by": "juno", "item": "S14-P01", "did": "Diff-check of Kai's follow-up fixes: PASS WITH FIXES; P3-1..P3-5, P3-7 correct (10/11 mutants killed, 1 equivalent); F1 §3 wording says 3 knobs run that run as constants; F2 scope (a) to every code knob"}`.
