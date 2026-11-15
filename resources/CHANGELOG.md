# Changelog

All extracted code starts from V1 commit `a454538f` (branch `codex/imac-v8.42-candidate-9a9afcb8`)
unless a module says otherwise. Each **bug fix** below names the test that fails on the
unchanged V1 code and passes on the port; the V1 outputs quoted here were reproduced by
running the original V1 functions in an isolated scratch copy (V1 itself was never touched).

## 0.1.3 - 2026-11-14 - S12-P08 closure (reference only)

- `reference_only/exit_accounting/` gains `exit_accounting_ed25d9b4.py` (V1 commit `ed25d9b4`, 490 lines,
  verbatim, not imported) and an addendum in its README: what changed since `a454538f`, and the pattern
  S13 (executions, commissions, Flex) and S12-P05 (loss halts) take from it. No package code changed.

## 0.1.2 - 2026-10-10 - Linux portability fix (found by CI)

### ops.process_supervisor

- **Bug fix - truncated command lines on Linux.** `_pid_cmdline` used
  `ps -p PID -o command=` (as V1 did). Linux procps truncates piped output to 80 columns, so a
  safety marker at the end of a long command line was cut off. The PID-reuse guard then
  correctly refused to reap a genuine stale child: `reap_stale_children()` returned 0 instead
  of 1 on GitHub Actions (Ubuntu), Python 3.11 and 3.12. macOS `ps` does not truncate piped
  output, so the bug was invisible locally and in V1, which ran only on macOS.
  - The port now reads the exact argv from `/proc/<pid>/cmdline` on Linux and uses
    `ps -ww` (unlimited width) elsewhere.
  - `iter_processes` (the opt-in duplicate sweep) also uses `ps -ww`.
  - Tests: `test_pid_cmdline_is_not_truncated_for_long_command_lines`,
    `test_pid_cmdline_unknown_pid_is_empty`; the failing CI test
    `test_v1_pid_reuse_guard_and_stale_reap` now passes on Linux.

## 0.1.1 - 2026-10-10 - review fix

### stats.study_stats

- **Bug fix - two-sided false-alarm level of `sequential_ship_monitor`.** V1 compared BOTH
  the benefit e-process and the harm e-process to `1/alpha` (20 at alpha=0.05). Each one-sided
  test was valid at alpha, so the chance of *either* verdict firing falsely was bounded by
  `2*alpha` (10%), not alpha. Each side now spends `alpha/2` (threshold `2/alpha` = 40), so the
  combined bound is alpha. The output now also reports `alpha` and `alpha_per_side`.
  Found by the sidecars/tooling review (`docs/research/V1_RESEARCH_2026-10-04/06_V1_SIDECARS_AND_TOOLING_REFERENCE.md`, finding 8) and
  verified against the code. V1's own detection tests still pass at the stricter threshold.
  Tests: `test_monitor_spends_half_alpha_per_side`,
  `test_monitor_combined_false_alarm_rate_under_exact_null_with_peeking`; updated thresholds in
  `test_monitor_empty_input_collects` and `test_monitor_threshold_follows_alpha`.

## 0.1.0 - 2026-10-09 - first extraction pass

### stats.study_stats (V1 `sidecar/trade_quality/study_stats.py`)

- **Bug fix - Holm with an invalid member.** V1 `holm([nan, 0.01, 0.03])` returned
  `[1.0, 1.0, 1.0]` and `holm([0.01, nan, 0.03])` returned `[0.03, 1.0, 1.0]`: one NaN
  silently pushed valid hypotheses to 1.0, and `holm([0.01, 1.5])` accepted an impossible
  p-value. The port raises `ValueError` for NaN, infinite or out-of-range p-values.
  Test: `tests/test_study_stats.py::test_holm_rejects_invalid_pvalues`.
- **Bug fix - e-process on a non-finite observation.** V1
  `betting_eprocess([0.1, nan, 0.2], 0.5, lo=0, hi=1)` returned `wealth=nan` with `n=3`.
  The port raises `ValueError`. Test: `test_eprocess_rejects_invalid_input`.
- **API - no hidden constants.** `sequential_ship_monitor` required no bounds in V1 and
  defaulted to ETH per-trade bps bounds (-300/150). `lo` and `hi` are now required
  keywords. Test: `test_monitor_requires_explicit_bounds`.
- Hardening: `alpha` must be in (0, 1) and `n_boot >= 1`; `alternative` must be
  `greater` or `less`.

### ml.walk_forward_gate (V1 `sidecar/ml_rebuild/walk_forward_gate.py`, recovered)

- Recovered from commit `1f63d70d` (the file was deleted from V1 in `b6eeb764`).
- **Bug fix - NaN predictions.** V1 clamped a NaN prediction with `min(1, max(0, nan))`,
  which evaluates to `0.0` in Python, so a broken model's output became a confident
  "no" and was scored. The port raises `ValueError`.
  Test: `tests/test_walk_forward_gate.py::test_nan_prediction_raises`.
- **API - no hidden constants.** `purge_s` / `embargo_s` are required keywords (V1
  defaulted to its ETH label horizon, 480 min + 60 min; kept as `V1_PURGE_S` /
  `V1_EMBARGO_S` for reference).
- `roc_auc` rewritten from O(n_pos x n_neg) pair counting to O(n log n) average ranks;
  identical results including ties (checked against V1's algorithm in
  `test_roc_auc_matches_v1_pairwise_algorithm`).
- Added `constant_base_rate_fit` (the null control) and `GateResult.skipped_folds`.
- Removed the V1 ML25 demo runner and its PRL paths.

### indicators (V1 `indicators.py`; D0/D1 from `utils.py`)

- **Bug fix - ADX seed.** V1 `adx_wilder` updated the Wilder sums before computing the
  first DI, so it skipped the first DX value and its ADX disagreed with V1's own
  `_adx_series_f` on the same bars (24.688260 vs 24.686512 on a seeded random walk).
  Now canonical Wilder and identical to `adx_series(...)[0][-1]`; also checked against an
  independent textbook implementation.
  Tests: `tests/test_indicators.py::test_adx_wilder_agrees_with_adx_series`,
  `test_adx_matches_independent_textbook_implementation`.
- **Bug fix - RSI of a flat series.** V1 `rsi([50]*20, 14)` returned 100 ("maximally
  overbought") - a halted stock would read overbought. Both RSI variants return 50.
  Test: `test_rsi_extremes_and_flat`.
- **Bug fix - mismatched high/low/close lengths.** V1 `atr([1,2,3,4],[1,2,3],[1,2,3,4],2)`
  returned 1: negative indexing silently paired the wrong bars. All H/L/C functions now
  raise `ValueError`. Test: `test_mismatched_hlc_lengths_raise`.
- **Bug fix - Bollinger bandwidth series precision.** V1 `_bbw_series_f` used a running
  sum of squares; at a 1e8 price level with 0.01 noise it returned 2.884e-07 against an
  exact 4.873e-10. Now a two-pass window per bar.
  Test: `test_bollinger_bandwidth_series_is_stable_at_large_price_levels`.
- **Bug fix (minor) - ER series start.** V1 `_er_series_f` returned `[]` for exactly n+1
  closes although one value is defined. Test:
  `test_efficiency_ratio_series_matches_decimal_and_starts_at_n_plus_one_bars`.
- **Honest names.** V1 `rsi` was documented as Wilder but was Cutler's RSI (simple mean of
  the last n changes): renamed `rsi_cutler`; canonical `rsi_wilder` added and checked
  against the published StockCharts example (19 values, 2 dp). V1 `atr` (simple mean of
  TR) renamed `atr_sma`; canonical `atr_wilder` added. `directional_efficiency` renamed
  `efficiency_ratio`. `ema` gained `seed="sma"`; V1's first-value seed stays the default
  and equals pandas `ewm(span=n, adjust=False)`.
- Inputs are coerced to finite Decimals (NaN/inf/bool rejected); `length >= 1` enforced;
  `bollinger_bandwidth` uses `Decimal.sqrt`.

### data.closed_bars (V1 `closed_candles.py` + `ox09_adaptive.assess` pre-checks)

- Generalised from KuCoin 5-minute candles (300 s, 512 bars and the KuCoin row order were
  hard-coded) to any fixed interval and to exchange-session bars (daily equity bars) with an
  explicit `end_ts`, allowed weekend/holiday gaps and optional session-calendar
  completeness (`missing_session`). The V1 KuCoin row-order adapter lives only in the ported
  tests; no crypto row format is part of the package API.
- Boolean timestamps are rejected (V1 accepted `True` as 1).
- `snapshot_usable` ports V1's identity / snapshot-age / last-close-age pre-checks with
  explicit budgets.

### data.freshness (V1 `sidecar/cache_freshness.py`)

- Unchanged behaviour; added `timestamp_freshness` for a bare timestamp.

### persistence (V1 `durable_json.py` + the `state.py` entry-fence pattern)

- `durable_json.write_bytes` unchanged (temp file in the same directory, file fsync,
  atomic replace, directory fsync, temp cleanup, symlink refusal, mode 0600).
- `write_json` encodes finite `Decimal` as strings (V1 raised `TypeError`); non-finite
  Decimal raises `ValueError`.
- New `read_json_strict` (NaN/Infinity tokens, duplicate keys, non-object top level and
  symlinks are rejected) - the read-side checks V1 kept inside `state.py`.
- New generic `DurableJsonStore` re-stating V1's RNA-B03 behaviour: latched load failure,
  no overwrite of unreadable state, write failure fences entries until the next durable
  save, caller-supplied `validator`, plus explicit `quarantine_unreadable()` recovery.

### identity (V1 `trade_identity.py`, `opportunity_identity.py`)

- **Bug fix - unparseable ids.** V1 `format_trade_id('line\nbreak', 1)` returned
  `'line\nbreak-T001'`, which its own `parse_trade_id` could not parse. Namespaces are now
  restricted to `[A-Za-z0-9][A-Za-z0-9._:-]*` so every formatted id round-trips.
  Test: `tests/test_identity.py::test_unsafe_namespaces_are_refused`.
- Time zone is an explicit argument (V1 hard-coded America/Los_Angeles); prefix and
  width are parameters.
- Opportunity windows gained an optional `symbol`: different symbols never share a window,
  and the computed legacy alias includes the symbol so two symbols with the same onset do
  not collide (`symbol_conflict` added to the integrity checker). Rows without a symbol
  behave as in V1.
- New `SequenceAllocator` / `DaySequenceAllocator`: business-key idempotency, persisted
  high-water, fail-closed `from_state` (V1 silently reset the sequence on a namespace
  change). V1's ledger fuzzy matcher (side/price over open trades) is not carried over.

### ops.process_supervisor (V1 `sidecar/process_supervisor.py`)

- **Bug fix - respawn after shutdown.** V1 checked the shutdown flag once per monitor
  pass. Reproduced on V1: with a pass mid-spawn when `shutdown()` ran, both children were
  spawned after shutdown began and were still alive afterwards (orphans). Spawn and
  shutdown now share a lock and the flag is re-checked per child.
  Test: `tests/test_process_supervisor.py::test_no_respawn_after_shutdown_race`.
- **Bug fix - `max_restarts=0`.** V1 read it as `int(x or 10)`; reproduced: a child with
  `max_restarts=0` was respawned. Now validated; 0 means never respawn.
  Test: `test_max_restarts_zero_means_never_respawn`.
- **Hygiene (not a leak).** V1 left the parent's log handle to the garbage collector
  (`ResourceWarning: unclosed file`); measured: no descriptors accumulated under CPython.
  Closed explicitly now. Test: `test_parent_closes_its_log_handle_explicitly`.
- **Safety - global kill sweep is opt-in.** V1 swept the whole process table at launch for
  hard-coded markers (it killed unrelated dashboard copies, V1 RNA-S07). Now
  `sweep_unmanaged_duplicates(markers)` must be called explicitly with markers of at least
  12 characters; process lister and killer are injectable.
- V1 children, config knobs and env switches removed (`ChildSpec`, `SupervisorPolicy`);
  PID-reuse guard now per child via `ChildSpec.markers` (no markers = never killed on
  recovery); group signals only for real `Popen` children.

### ui (V1 `dashboard/dashboard.py` tokens, CSS and helpers)

V1 outputs below were reproduced by extracting the original helper functions from
`dashboard.py` and running them unchanged (Altair 5.5.0 on Python 3.9 and Altair 6.3.0 on
Python 3.14).

- **Bug fix - chart theme never applied.** V1 `apply_chart_theme` ended with
  `.configure(background=PANEL)`; Altair's `configure` replaces the whole config, so the
  view stroke, axis/grid colours and dashes, fonts and legend styling were discarded
  (config keys after V1's function: `['background', 'view']`). `configure` now runs first.
  Test: `tests/test_ui.py::test_theme_config_survives_and_titles_are_kept`.
- **Bug fix - field names in charts.** V1 `signed_line_chart` produced the Vega condition
  `datum.net bps >= 0` for a column named `net bps` (invalid expression), and dotted names
  such as `ret.5d` are read by Vega-Lite as nested fields. Columns are copied to safe
  internal names; original names stay in titles. Test:
  `test_field_names_with_spaces_and_dots_are_safe`.
- **Bug fix - unknown shown as full.** V1 `bar(nan)` rendered `width:100.0%`. Non-finite
  and `None` now render empty. Test: `test_bar_clamps_and_never_shows_unknown_as_full`.
- **Bug fix - HTML injection.** V1 `pill('<b>x</b>')` returned the markup unescaped (also
  `section`, `stat_chip_row`, and the value/sub of `render_ctx_card`). Text is escaped by
  default; `raw_html=True` opts out. Colours inserted into `style=` are validated.
  Tests: `test_pill_escapes_text_and_validates_class`, `test_stat_chip_row`,
  `test_ctx_card_escapes_by_default`, `test_safe_color`.
- **Bug fix - multi-line colours.** V1 passed a 5-colour range for 7 series (domain 7,
  range 5). Colours now cycle explicitly. Test: `test_multi_line_colours_cycle_for_many_series`.
- `padded_domain`: V1's absolute 0.50 minimum pad (an ETH-price constant) is now an
  explicit `min_pad` (default 0). Time-axis format is a parameter (default `%b %d` for
  daily bars). V1 series-label map replaced by `labels`. Generic `HeroPanel`/`hero_html`
  replaces the bot-specific hero f-string; `metric_with_help` requires the help text.
- CSS for V1-only panels (TQM hero, macro bias bar, Gate 3) dropped; soft/border tokens are
  exposed as CSS variables.

### money.quantize (V1 `utils.py` q_down / q_up / to_str_q)

- **Bug fix - negative inputs.** V1 `q_down(-1.5, 1)` returned `-1` (ROUND_DOWN truncates
  toward zero) although documented as floor; now ROUND_FLOOR / ROUND_CEILING. Identical to
  V1 on all non-negative inputs (500 random cases checked).
  Test: `tests/test_quantize.py::test_negative_inputs_are_true_floor_and_ceiling`.
- **Bug fix - silent bad increment.** V1 returned `x` unchanged when `inc <= 0` (an
  unrounded order price if a tick size was missing). Now `ValueError`.
  Test: `test_bad_increment_raises`.
- Floats are refused (`TypeError`) to keep money math Decimal end to end.

### stats.signal_combination (V1 `research/signal_combination.py`)

- A row without a clock field raised a bare `KeyError` in V1; it now raises
  `ValueError('invalid_row')` like every other invalid panel. Boolean clock values are
  rejected. Test: `tests/test_signal_combination.py::test_malformed_rows_raise_value_error`.
