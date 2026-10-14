# Shared design for VH-01 to VH-04 (S08)

**Registered:** 2026-10-12, before any outcome, by 📊 Quinn. Each study's file refers to this one. Protocol: `docs/studies/PROTOCOL.md`.

- **Universe:** the broad universe (S08-P08). A stock counts on a day only when, from bars known at that close:
  - its price is ≥ $5;
  - its 20-session average dollar volume is ≥ $5M (ADR-009).
- **Signals:** at every Friday close (or the week's last session) for each eligible stock. Weekly sampling keeps the 20-session holds from overlapping too much.
- **Trades:** buy at the next session's open. Net of IBKR Fixed costs and 10 bps slippage a side, on USD 10,000 (`velocity/studies/baselines.py`, `velocity/engine/`).
- **Periods:**
  - in-sample (design, never for the verdict): 2007-01-01 to 2018-12-31;
  - out-of-sample (the verdict): 2019-01-01 to the last session whose 20-session hold has finished.
- **Statistics:**
  - clusters are signal weeks, resampled whole for 95% intervals;
  - every pass also holds at 2× slippage;
  - secondary analyses are Holm-adjusted.
- **Caveats on every result:**
  - survivorship: current listings only (S05-P08);
  - price returns only: no dividends;
  - split basis: prices are split-adjusted as of the pull, so the $5 floor and the per-share commission read adjusted prices, not the prices traded that day (ADR-001; added 2026-10-12, see Changes).

## Changes

- **2026-10-12, before any outcome was computed (clarification):** a signal counts only when the stock has at least 252 sessions of history at the signal close. Then every trend and momentum feature in VH-01 to VH-04 is defined, and treatment and control use the same signals.
- **2026-10-12, before any outcome was computed (disclosure only):** Juno's S05-P09 review (N2) found that the split-restatement limitation of ADR-001 was not stated next to results. The split-basis caveat is added to the caveats above and to every report. The universe rule, hypotheses, controls and pass/kill bars are unchanged.
- **2026-10-14, before any outcome was computed (disclosure only):** the stored volume behind the $5M dollar-volume floor is IBKR's daily count, converted from round lots to shares, and it is not the consolidated share volume: on the stocks checked it ran from 0.14 to 2.3 times off Nasdaq's figure, in a direction that depends on the stock (S08-P10; `docs/research/VOLUME_UNITS_2026-10-14.md`). Every report states this beside the floor. Before any verdict run, Quinn decides how the floor reads volume (a consolidated free source, or a floor pre-registered on IBKR's scale), by a further dated entry here (Juno's S08-P10 review, F1 and F4).
- **2026-10-14, before any outcome was computed (the floor's volume; S08-P10, by 📊 Quinn):** the dollar-volume floor reads share volume through `velocity.data.volume.shares`: IBKR's round-lot count, rescaled from 2025-11-03 by the SEC's price-tiered round lot (100, 40, 10 or 1 shares, from the prior month's average close). The $5M threshold is unchanged. On a 48-stock sample the consolidated tape was a median 2.1 times this volume (interquartile range 1.5 to 2.3), so the floor is stricter than $5M of consolidated volume (roughly $10M), the safe direction for a liquidity screen; treatment and control share the same universe. Every report states it. Nothing else changed.
- **2026-10-14, before any outcome was computed (the floor's volume, corrected; S08-P10, Juno's round 2, G1 and G2; by 📊 Quinn):** the entry above read volume with a monthly tier, which was wrong. Round lots are reset twice a year, and IBKR counts a pull's whole history in the lot in force at the pull, so `velocity.data.volume.shares` now rescales each pull by that lot. On the 48-stock sample (2026-09-14 to 2026-10-12 only) the consolidated tape was then 1.04 to 2.69 times this volume (median 2.08): for those stocks and that month the $5M floor was at least as strict as $5M of consolidated volume. That is not verified for other periods; every report states the sample's window. The $5M threshold is unchanged; nothing else changed.
- **2026-10-14, after the design-period run and before any verdict-period treatment-versus-control number (costs; Juno's S05-P08 review, side note; by 📊 Quinn):** a trade buys at least one share. A split-adjusted entry above the $10,000 notional, after a later reverse split, used to buy 0 shares and drop out: 990 signals across 89 stocks in 2019-2026, averaging −9.95% gross. They now count, at one share's costs. The design-period reports of 2026-10-14 (`docs/studies/design_runs/`) predate this change and also carry the old survivorship caveat. Nothing else changed.
- **2026-10-14, before any verdict-period treatment-versus-control number (statistics, outputs and clarifications; Juno's VH verdict readiness review; by 📊 Quinn):**
  - **Intervals:** the weekly differences overlap: a 20-session hold spans about four signal weeks, and on the design data their lag-1 autocorrelation is 0.48 to 0.69. So every week-clustered interval resamples moving blocks of 4 consecutive weeks (`velocity.studies.stats.week_bootstrap(block=4)`), as VH-04 already does with 20-session blocks. This widens the intervals about 1.6 to 1.8 times on the design data: the conservative direction. The pass and kill bars are unchanged.
  - **Outputs the preregs promised and the runner lacked, now added:**
    - the control's mean beside SPY's return over the same sessions (PROTOCOL);
    - an evidence label on each verdict line;
    - VH-01's share of SI2601 picks that were UP;
    - VH-02's return per session held;
    - VH-04's VIX < 25 secondary, from CBOE's free VIX history saved on 2026-10-14 (`~/velocity-data/vix/`).
  - **Not run:** VH-03's SI2601-zone limit (descriptive, no verdict). BOT DATA's 16 runs begin in 2026-08, so too few holds have finished. VH-05 covers SI2601.
  - **Clarifications** (what the code does, as before):
    - VH-03's control sells 20 sessions after the entry (21 after the signal), as every control here does;
    - ATR(14) in the studies is the simple mean of 14 true ranges, not Wilder's average;
    - 12-1 momentum needs 253 closes, so a signal with only 252 sessions counts as not momentum.
  - **Reports** carry the run time (UTC), the git commit, the stores and vintage, and the corrected survivorship and volume caveats. A second verdict run is refused.
  - Previous SHA-256 `a8ed980ee895e5cc143833c5aa8bf51a290c4207cd83d7428e1879d077400ffd`.
- **2026-10-14, before any verdict-period treatment-versus-control number (VH-04 and a record; Juno's VH readiness review, round 2; by 📊 Quinn):**
  - **A heading edited in place:** the one-share entry above first said "before any verdict-period outcome". S05-P08 had already computed 2019-2026 control-arm means, so it now says "before any verdict-period treatment-versus-control number". Only the heading changed; the entry above's "Previous SHA-256" covers the old text.
  - **VH-04 entries that cannot be bought:** VH-04 sizes each entry at one equal-weight slot, so an entry whose split-adjusted price is above a slot buys no shares and is skipped. The one-share minimum does not carry over, because forcing a share breaks equal weight. The report prints, per arm, how many entries were skipped and their mean net return, so the reader can see how far this cuts either way. Sizing is unchanged.
  - **VH-04's VIX < 25 secondary** is the primary's analysis with the VIX rule in place of the drawdown rule: the same two bars at 10 and 20 bps, the same 4-week-block interval, and its own PASS / FAIL / INCONCLUSIVE line. VH-04 has no p-values, so Holm leaves it unchanged; the report says so.
  - **VH-04's calendar:** SPY has no bar on some exchange sessions (2026-10-12 and 2026-10-13 in the store). A position whose exit session falls on such a day is sold on the next day in the calendar at its exit open, not left marked at its last close.
  - Previous SHA-256 `fe4f4684c38322a801be307a3b0a907028140bb65536fa99a3d880cf7462d5a7`.
- **2026-10-14, before any verdict-period treatment-versus-control number (corrections; Juno's VH readiness review, round 3; by 📊 Quinn):**
  - **VH-04's calendar, corrected:** the entry above said a position exiting on 2026-10-12 is sold the next day. That held only inside SPY's bars: SPY's last bar at the vintage is 2026-10-09, so such positions were never sold. The portfolio's days are now SPY's sessions plus every entry and exit session of the signals, so each position is bought and sold on its own days.
  - **VH-02's worst-5% condition** compares A and the control on the same entries (the rows where A has a result), as "the same entries are used in every arm" requires. In the last weeks of a period the control has a result and the 40-session arms do not. The return per session reads each arm over its own trades, and the control over A's.
  - **VH-04's entries not bought** are counted by reason: a split-adjusted price above one slot, or an order and fees above the cash left.
  - **The one-run guard** stops when git cannot answer, and the runner checks all four report names before writing any.
  - Previous SHA-256 `d106f30a7cc27e8d5df650c0c11b76e48870393b54acfb86d59f307968c0b008`.
