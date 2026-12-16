# Extraction report - velocity-resources 0.1.0 (2026-10-09)

## Summary

- **Included:** 11 attachable modules in 9 subpackages (`stats`, `ml`, `indicators`, `data`,
  `persistence`, `identity`, `money`, `ops`, `ui`) plus a Streamlit demo.
  **286 tests pass**; all 54 Python files in the folder compile (`py_compile`).
- **Bugs fixed:** 19 behaviour defects, every one reproduced by running the original V1 code
  in a scratch copy before it was fixed, and each guarded by a test that fails on the V1
  behaviour (list below and in `CHANGELOG.md`).
- **Recovered from history:** V1's ML walk-forward promotion gate (deleted from V1 HEAD in the
  September cleanup) - its V1 tests pass on the recovered code; ported with new null-control
  and leakage tests.
- **Reference only:** 16 V1 files (15 Python files plus V1's ops README) in 11 folders, each
  folder with a README (pattern worth reusing, V1-specific parts). All are byte-identical to V1
  except three ops scripts and the ops README, where only the runtime host, user name and SSH
  key file name were replaced by placeholders.
- **Excluded:** V1's fill simulator and backtest (no proven daily-bar or limit-order fill model
  exists in V1), V1-ledger-specific identity matching, crypto/intraday helpers, dashboard data
  panels.

## How the work was done (safety)

- V1 repo (`~/Documents/kucoin_bot_project`, branch `codex/imac-v8.42-candidate-9a9afcb8`) was
  only read: `git show` / `git archive` / `git log` at `a454538f` (HEAD) and `1f63d70d`. Nothing
  was modified, staged, committed or checked out. No SSH, no access to `~/kucoin-runtime-mirror`,
  no exchange or broker contact, no bot code started.
- V1 tests ran in an isolated scratch copy with a separate virtualenv holding V1's own
  dependencies (certifi, requests, websockets, numpy, pandas, pytest). V1's process-supervisor
  tests sweep the whole process table by command-line marker, so they were run only after
  confirming no process on this Mac matched those markers.
- No secrets were copied. V1 `config.py` reads credentials from the environment only (checked);
  no `.env`, token or account file was exported. In `reference_only/ops` the runtime host's IP,
  user name and SSH key file name were replaced by placeholders.
- The scratch area was partly removed by a temp-directory cleanup between working sessions; it
  was rebuilt from git. The V1 baseline below was recorded on 2026-10-04 before that; every
  regression reproduction quoted here was run after the rebuild on 2026-10-09.

## V1 baseline - V1 tests on UNCHANGED V1 code

| V1 test file | Result | Ported to |
|---|---|---|
| tests/test_s183_audit_loop_upgrade.py (script) | PASS, 51 checks | `test_study_stats.py` (the study-stats checks) |
| tests/test_signal_combination_research.py | 4 passed | `test_signal_combination.py` (all 4) |
| tests/test_ml26_walkforward_gate.py @ `1f63d70d` | 10 passed | `test_walk_forward_gate.py` (all 10 checks) |
| tests/test_closed_candles.py | 7 passed, 6 subtests | `test_closed_bars.py` (6 of 7; the KuCoin client test is not applicable) |
| tests/test_orch_cache_freshness.py | 5 passed, 12 subtests | `test_freshness.py` (the 3 tests about the function; 2 tested V1 consumers) |
| tests/test_state_durability.py | 11 passed | `test_persistence.py` (7 generic behaviours; 4 tested V1 bot fields) |
| tests/test_opportunity_identity.py | 12 passed | `test_identity.py` (11; the 12th tested V1's trade-to-window matcher) |
| tests/test_trade_identity.py | 13 passed | `test_identity.py` (format contract, high-water, recovery by key) |
| tests/test_process_supervisor.py (script) | 50 passed, 0 failed | `test_process_supervisor.py` (generic behaviours) |
| tests/test_fill_simulator.py | 5 passed | not ported (module excluded; copied to `reference_only/fill_simulator/`) |

V1 had no direct unit tests for `indicators.py`, the `utils.py` quantisers or the dashboard
helpers; those modules get their first known-answer tests here.

## After - this package (`python -m pytest tests -q`: 282 passed at extraction; 286 after the 2026-10-10 fixes)

| Test file | Tests | Highlights |
|---|---|---|
| test_study_stats.py | 33 | Holm textbook values; cluster CI > 3x wider than row CI when 25 rows share a day; e-process hand-computed wealth 2.25; 400-run null simulation with peeking stays <= alpha |
| test_signal_combination.py | 19 | literal weights equal an independent pseudo-inverse implementation of the paper (40 signals x 30 periods) |
| test_walk_forward_gate.py | 26 | base-rate constant model: fold-mean AUC exactly 0.5 and FAIL; pooling-artifact case FAILs; purge = label horizon leaves 0 overlapping train labels (> 0 without purge); O(n log n) AUC equals V1's pairwise AUC including ties |
| test_indicators.py | 28 | Wilder RSI equals the published StockCharts example (19 values, 2 dp); ADX equals an independent textbook implementation; hand-computed EMA/ATR/BBW/ER |
| test_closed_bars.py | 30 | V1 5-minute semantics; daily NYSE bars with weekend, Thanksgiving, partial day, missing-session detection |
| test_freshness.py | 22 | V1 boundary and bad-value cases |
| test_persistence.py | 31 | disk/fsync failure, latched corrupt load, Decimal, duplicate keys, quarantine |
| test_identity.py | 36 | never-renumber reruns, late earlier wave, persisted ids never merged, multi-symbol windows, allocator restart |
| test_process_supervisor.py | 20 | real harmless children spawned/killed; sweep only with injected process list |
| test_quantize.py | 11 | V1 parity on 500 random non-negative cases |
| test_ui.py | 26 | escaping, colour validation, chart spec checks, headless `AppTest` run of the demo |

## Included, and why

| Module | Why it belongs in Velocity |
|---|---|
| stats.study_stats | Day/week/industry-clustered intervals, family-wise correction and an anytime-valid monitor are exactly what swing-trade studies (few, correlated trades) need; asset-independent |
| stats.signal_combination | S10 challenger diagnostic for combining SI2601-derived signals; enforces aligned panels and known-at times |
| ml.walk_forward_gate | The only ML promotion path V1 trusted after shuffled CV promoted a coin-flip model; model-agnostic |
| indicators | Daily-bar EMA/RSI/ATR/ADX for swing logic; Decimal outputs |
| data.closed_bars | Look-ahead protection for daily bars (today's bar is not closed until the session close) |
| data.freshness | Stale or future inputs never grant permission |
| persistence | Crash/restart safety: persist intent before the broker call; failed writes fence entries |
| identity | `decision_id` / `order_ref` / `trade_id` that never renumber across restarts or reruns |
| money.quantize | Tick and lot rounding in Decimal for IBKR order prices and sizes |
| ops.process_supervisor | Supervising data feeds / dashboard beside the engine on the iMac |
| ui | The operator-desk design system the research pack recommends porting as tokens + components |

## Excluded or reference-only, and why

| V1 component | Decision | Reason |
|---|---|---|
| `fill_simulator.py` | reference_only | Intraday Poisson queue model (per-second trade rate, level-1 depth), log-only in V1 and never calibrated; mixes units; not usable for daily limit orders. README specifies a daily-bar fill model instead |
| `backtest.py` (TP touch fills, next-open entries) | excluded | Coupled to V1 config, regime, TP and KuCoin API; no tests of its own |
| `trade_identity.canonicalize_ledger_rows` / `ensure_active_trade_id` fuzzy matching | excluded | Matches V1 ledger rows by side/price/90% TP-fill rules; replaced by the key-idempotent allocator |
| `sidecar/trade_quality/opportunity_entry_match.py` | excluded | V1 trade-to-window matcher (1 V1 test not ported) |
| rest of `utils.py` (inventory skew, adverse-selection EMA, opportunity-cost decay, KuCoin error parsing, maker price) | excluded | crypto/intraday-specific or V1-state-coupled |
| dashboard data loaders and V1 panels (MacroPulse, MiroFish, PSYCH, X-Factor, knobs) | excluded | V1-specific; only the design system and generic components were extracted |
| `scripts/release_manager.py`, `scripts/runtime_evidence_sync.py`, `scripts/ops/` (4) | reference_only | proven patterns, but bound to V1 paths, KuCoin checks and the V1 runtime layout |
| `preship_replay`, `worker_block_grade`, `input_signal_meter`, `loss_forensics` | reference_only | research methods worth copying; implementations parse V1 heartbeat logs and import V1 sidecars |
| `exit_accounting`, `margin_debt_cleanup` | reference_only | broker-mutation and settlement patterns; KuCoin margin specifics throughout |
| `scripts/audit_loop_census.py` | reference_only | useful only if Velocity grows a scheduled audit |

## ML walk-forward gate - recovery record

- `git log --all -- sidecar/ml_rebuild/walk_forward_gate.py`: added in `ee8680da`
  ("V8.8 - DAY ONE OF RESEARCH"), never modified, deleted in `b6eeb764`
  ("V9.40 (S177): measured realized fee; retired studies deleted; plan check binds").
- Recovered from `1f63d70db6fae3aa3ad1b81535b3cfc2344dd898` (the parent of `b6eeb764`, the last
  commit containing the file) together with `tests/test_ml26_walkforward_gate.py`: 10 passed,
  0 failed on the recovered, unchanged code.
- Ported as `velocity_resources/ml/walk_forward_gate.py`. Rules unchanged: purged, embargoed,
  expanding folds; PASS needs pooled Brier skill > 0, pooled AND fold-mean AUC >= 0.55 and
  positive skill in at least half the folds; verdicts PASS / FAIL / INSUFFICIENT_DATA /
  DEGENERATE. V1's 480 min / 60 min purge/embargo defaults (its ETH label horizon) became
  required arguments.

## Bugs fixed (each reproduced on the V1 code first)

| # | Module | V1 behaviour (reproduced) | Fix |
|---|---|---|---|
| 1 | study_stats.holm | `holm([nan, 0.01, 0.03])` -> `[1.0, 1.0, 1.0]`; `holm([0.01, 1.5])` accepted | invalid p-values raise |
| 2 | study_stats.betting_eprocess | NaN observation -> `wealth=nan` | raises |
| 3 | walk_forward_gate | NaN predictions clamped to 0.0 and scored (verdict FAIL computed on a broken model) | raises |
| 4 | signal_combination | missing clock field -> bare `KeyError` | `ValueError('invalid_row')` |
| 5 | indicators.adx_wilder | skipped the first DX; ADX 24.688260 vs V1's own series 24.686512 | canonical Wilder seed |
| 6 | indicators.rsi | flat series -> 100 | 50 |
| 7 | indicators.atr (all H/L/C) | mismatched list lengths returned a value (1) | raise |
| 8 | indicators._bbw_series_f | 2.884e-07 vs exact 4.873e-10 at a 1e8 price level | two-pass window |
| 9 | indicators._er_series_f | `[]` for exactly n+1 closes | first value returned |
| 10 | identity | `format_trade_id('line\nbreak', 1)` unparseable by its own parser | namespace charset enforced |
| 11 | process_supervisor | monitor pass racing shutdown spawned 2 children after shutdown began; both alive afterwards | shared lock, per-child re-check |
| 12 | process_supervisor | `max_restarts=0` read as 10; child respawned | validated policy |
| 13 | ui.apply_chart_theme | final `.configure()` replaced the config: only `background`/`view` survived (Altair 5.5.0 and 6.3.0) | `configure` first |
| 14 | ui.signed_line_chart | condition `datum.net bps >= 0` for a column `net bps`; dotted names read as nested | safe internal field names |
| 15 | ui.bar | `bar(nan)` -> `width:100.0%` | empty |
| 16 | ui.pill/section/chips/card | text inserted unescaped (`pill('<b>x</b>')` -> raw `<b>`) | escaped by default |
| 17 | ui.multi_line_chart | 7 series -> 5-colour range | colours cycle |
| 18 | money.q_down | `q_down(-1.5, 1)` -> -1 (not floor) | ROUND_FLOOR / ROUND_CEILING |
| 19 | money.q_down/q_up | `inc <= 0` returned x unchanged | raises |

**Correction recorded honestly:** reading V1's supervisor suggested a file-descriptor leak (the
parent never closed each child's log handle). Measured on V1: +0 descriptors after 20 spawns,
because CPython's reference counting closes the abandoned handle; V1 only emits a
`ResourceWarning: unclosed file`. It is listed as a hygiene change, not a bug.

## Known limitations carried forward

- `study_stats`: rows missing the cluster key form one `None` cluster; plain percentile interval.
- `walk_forward_gate`: equal-count blocks can split rows sharing one date; binary labels only.
- `indicators`: last-value functions are O(n) per call; ADX computes in float internally.
- `closed_bars`: integer epoch seconds; an exchange calendar must be supplied by the caller.
- `process_supervisor`: POSIX only; give-up lasts until the next `start()`.
- `ui`: dark theme only; CSS targets Streamlit `data-testid` attributes that can change.

## Follow-ups - recommended next extraction candidates (for daily swing on SI2601)

1. **Daily-bar fill model** (new build, not in V1): next-open entries, trade-through limit
   fills, gap handling, stop-before-target within one bar, volume participation cap,
   IBKR commissions; calibrate on IBKR paper fills. Spec in `reference_only/fill_simulator/README.md`.
2. **Candidate scoreboard** from `sidecar/trade_quality/family_scoreboard.py` (473 lines; V1
   tests `test_s169_family_scoreboard.py`, `test_s170_family_challenger.py`): append-only
   pricing of every candidate with its mirror and a forward pre-registered bar. The research
   pack calls it V1's most useful research instrument.
3. **Pre-registration ledger** from `sidecar/trade_quality/audit_discipline.py`
   (`preregistration_ledger` NEW/INTACT/TAMPERED hash-commit, `multiple_testing_ledger`) with
   the `STUDY_REGISTRY.json` schema, as `stats/preregistration.py`.
4. **Profit scoreboard core** from `sidecar/trade_quality/profit_scoreboard.py` (410 lines):
   day-clustered net per trade, fee share, both halves, buy-and-hold benchmark, KILL/KEEP verdicts.
5. **`sidecar/trade_quality/evidence_time.py`** (22 lines): timestamp parser that never guesses
   a time zone; pairs with `data.freshness`.
6. **Release/evidence core** from `release_manager.py` and `runtime_evidence_sync.py`: SHA-256
   manifests, sealed bundle extraction with path checks, snapshot verification, retention.
7. **Exit-accounting outbox** rewritten for IBKR `execDetails` + `commissionReport`.
   (2026-11-14, S12-P08: now `reference_only/exit_accounting/` holds V1's `a454538f` copy and the
   `ed25d9b4` revision with the S195 one-owner-per-fill fix; the pattern for S13 and S12-P05 is in
   its README and in `docs/research/V1_SAFETY_CODE_SCOUT_2026-10-12.md`. Not yet rewritten.)
8. Remaining dashboard components (gauge SVGs, node-flow cards, warning banners, filterable
   event log) into `ui`.

## Environment

Python 3.14.2, numpy 2.5.3, pandas 3.0.6, pytest 9.1.1, altair 6.3.0, streamlit 1.65.0.
Altair 5.5.0 on Python 3.9.6 was used only to reproduce defect 13 under V1-era Altair.
`pip install` of this folder into a clean virtualenv was verified (no required dependencies).

## 2026-11-14 - S12-P08 closure (reference copy, no new module)

- **Added** `reference_only/exit_accounting/exit_accounting_ed25d9b4.py`: V1's `exit_accounting.py` at commit
  `ed25d9b4` (2026-10-10), 490 lines, read with `git show` from committed bytes; verbatim; `py_compile`
  clean (not imported, not run). V1 was not run, edited or staged. No secrets (grepped).
- **Why:** Juno's S12-P08 review (M1) found the scout omitted V1's proven settlement outbox. The older copy
  (`a454538f`) lacks V1's later S195/FX-24 fix (one accounting owner per fill), which is the "applied twice" defect.
- **Spot-check of the scout's V1 citations** at `ed25d9b4`: every cited line, line count and test file confirmed;
  the HALT row's lines differ between V1 commits (see the scout note, S4).
- No code in `velocity_resources/` changed; no test added or removed (nothing was admitted).

## 2026-12-16 - S18-P05 check (backups and log rotation; no new module)

- **Checked first, as the package asks** (Finch): `resources/` holds no backup, restore or log-rotation module, and V1
  has none proven to admit (its `hygiene_curator` was killed, research 08 row 16; its evidence mirror is reference
  only). Nothing was read from V1 for this package.
- **Attached, unchanged:** `persistence` (`write_bytes`, `write_json`, `read_json_strict`, `full_fsync`) carries the
  backup manifest, the restore record and every fsync in `velocity/runtime/backup.py` and `logrotate.py`.
- **Pattern only** (`reference_only/runtime_evidence_sync/README.md`): one-way copies, a manifest that hashes every
  file, a set sealed only after it is verified, bounded retention by count, and a status command that refuses
  unverified evidence. Its code is V1-specific (rsync over SSH, V1 paths and labels) and was not copied.
- **Not used:** `ops.process_supervisor` (the housekeeping job is a plain launchd calendar job; nothing lists or
  signals a process).
- No code in `velocity_resources/` changed; no test added or removed (nothing was admitted).
