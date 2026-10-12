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
