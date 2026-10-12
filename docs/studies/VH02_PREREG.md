# VH-02 pre-registration: exit shape (S08-P03)

**Registered:** 2026-10-12, before any outcome. Shared design: `docs/studies/VH_COMMON.md`.

- **Entries:** the VH-01 primary UP signals; the same entries are used in every arm.
- **Arms:**
  - **Control:** hold 20 sessions, exit at the open.
  - **A, the default (OR-3):**
    - a trailing stop at 3 × ATR(14) below the highest close since entry, set at the entry close;
    - a time limit of 40 sessions;
    - the stop level updates at closes and applies from the next session (`velocity/engine/fills.py`).
  - **B, a fixed bracket:** a target at +10% and a stop at −5% from the entry price, with a 40-session limit. When one bar hits both, the stop fills first.
- **Primary metric:** the out-of-sample mean of (A − control) net return per trade, averaged per signal week.
- **PASS:** metric > 0, the 95% lower bound > 0, it holds at 2× slippage, and A's worst 5% of trades is no worse than the control's.
- **FAIL:** metric ≤ 0.
- **Secondary analyses** (Holm; trial budget 3 in total):
  1. B − control;
  2. A with 2 × ATR.
- **Also reported:** the average holding time of each arm, and the return per session held.
