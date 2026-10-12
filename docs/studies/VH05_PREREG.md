# VH-05 pre-registration: does SI2601 pick better stocks? (S08-P06)

**Registered:** 2026-10-12, before any VH-05 outcome was computed, by 📊 Quinn (quant). Protocol: `docs/studies/PROTOCOL.md`.

The SHA-256 of this file at registration is recorded in the S08-P06 backlog note. Any later edit is a new version, listed under "Changes" at the end.

## Hypothesis

The stocks in SI2601's weekly picks earn a higher net return over the following 20 sessions than matched stocks that were not picked, with the trading rule held constant.

## Data and timing

- **Picks:** every stock in the "GEM" blocks of each SI2601 weekly tab (9 a week), from `docs/studies/VH05_RUNS.csv`.
  - Each run's known time is the end of its run date in Vancouver (23:59 PT); version history is not readable, so this is the conservative choice.
  - New weekly runs are appended as they arrive, each with its known time.
- **Entry and exit:** buy at the first session open after the known time; sell at the open 20 sessions later. No stops and no targets. Net of IBKR Fixed costs and 10 bps slippage a side (`velocity/studies/baselines.py`).
- **Matched controls:** for each pick, 5 stocks drawn with a fixed seed (`hash(run, pick)`) from the broad universe (S08-P08) that, on the signal session:
  - are eligible: price ≥ $5 and 20-day average dollar volume ≥ $5M (ADR-009);
  - are not picked in that run;
  - share the pick's cell of 20-day dollar-volume decile × 60-session return quintile × 20-session volatility tercile, all computed from bars known at the signal close.
  - If a cell has fewer than 5 stocks, neighbouring momentum quintiles are added in a fixed order.
- **Universe caveat:** current listings only (survivorship; S05-P08 measures it). It affects picks and controls alike, because both come from survivors.

## Unit, metric and statistics

- **Unit:** the weekly run, because all picks in one run share the same week. Per run: d = mean net return of the picks − mean net return of their matched controls.
- **Primary metric:** the mean of d across runs at H = 20 sessions.
- **Interval:** 95% bootstrap resampling whole runs (`resources/stats.cluster_bootstrap_ci`).
- **Monitoring:** after each matured run, the anytime-valid `sequential_ship_monitor` (α = 0.05, d clipped to [−0.30, +0.30]) is updated. Looking at it does not inflate errors.
- **Engine versions:** the primary analysis uses SI2601 v2.3 and later only (2026-09-06 onwards). v2.1 runs are reported separately, because the engine change replaced all 9 stocks (archive audit §3.1).

## Decision rules

- **No verdict before 26 matured v2.3+ runs** (about six months), unless the sequential monitor crosses its bound first.
- **PASS:** mean d > 0 and the lower bound of the 95% run-clustered interval > 0, or the monitor crosses for benefit. It must also hold at 2× slippage.
- **FAIL (kill):** mean d ≤ 0 at 26 runs, or the monitor crosses for harm.
- **Otherwise:** INCONCLUSIVE at 26 runs, and the study continues to 52 runs.

## Secondary analyses (Holm-adjusted, never a basis for PASS alone)

1. H = 5 sessions.
2. H = 60 sessions.
3. The same, with controls also matched within the pick's IBKR industry, once industry data is loaded.

**Trial budget:** 4 analyses (1 primary, 3 secondary). No other variant is run without a new pre-registration.

## What a PASS would and would not mean

- **A PASS says:** SI2601 adds stock-selection value at a 1-month horizon over similar stocks.
- **It does not say:** that its entry levels or timing help. VH-03 tests those.

## Changes

None.
