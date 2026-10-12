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
  - price returns only: no dividends.

## Changes

- **2026-10-12, before any outcome was computed (clarification):** a signal counts only when the stock has at least 252 sessions of history at the signal close. Then every trend and momentum feature in VH-01 to VH-04 is defined, and treatment and control use the same signals.
