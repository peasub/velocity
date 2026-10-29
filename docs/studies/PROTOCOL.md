# Study protocol: how Velocity tests an idea (S08; AGENTS.md "Evidence before trust")

**Owner:** 📊 Quinn (quant).

**Scope:** every study VH-01 to VH-05, and every later rule change, follows this protocol. A study that skips a step cannot pass.

## 1. Pre-register before looking

- Write `docs/studies/<ID>_PREREG.md` and commit it before any run on the test data. Record its SHA-256 in the study's backlog note.
- **It states:**
  - **Hypothesis:** one sentence, with the direction of the effect.
  - **Universe and period:**
    - the universe is chosen by a rule, never by hand (S08-P08);
    - the period is split into in-sample (design) and out-of-sample (verdict), with the dates fixed now.
  - **Unit and independence:** the trade is the unit. Statistics cluster by entry week (and by stock where it matters).
  - **Control:** the same entries bought at the next open and held to the horizon (`velocity/studies/baselines.py`). The SPY return over the same sessions is reported next to it.
  - **Primary metric:** the mean net excess return over the control at the stated horizon, after IBKR Fixed costs and slippage (`costs.py`).
  - **Pass bar:** the out-of-sample mean net excess is above 0, and the lower bound of the 95% week-clustered interval is above 0. Then:
    - for a rule promoted to the strategy, the deflated Sharpe ratio is ≥ 0.95 and PBO ≤ 0.2 (ADR-004);
    - the result holds at 2× the slippage knob.
  - **Kill bar:** the out-of-sample mean net excess is ≤ 0, or the interval is entirely below 0. Then the idea is dropped and recorded.
  - **Trial budget:** the number of variants allowed (default 5). Every variant run counts against it, failures included, and feeds the deflated Sharpe.

## 2. Run

- Purged walk-forward for anything fitted (ADR-004); otherwise a single out-of-sample pass.
- Look-ahead is prevented by construction: the engine clock (`velocity/engine/clock.py`) and research known-at times. Research enters a study only through the engine's research view at a close event (`ResearchView`, with Drive times from `history.published`), or at the close `history.first_decision` gives: the first close at or after the run's `known_at`, never the close before it. Reworded 2026-10-29: S08-P01 §4 took the last close before each upload, which bought before 4 of 16 runs existed (Juno's S06-P04 review, must-fix 2 and O1).

## 3. Report

- **Verdict:** PASS, FAIL, INCONCLUSIVE or EXPLORATORY, with an evidence label.
- **Caveats:** the survivorship-bias caveat (S05-P01, S05-P08), the price-only caveat (no dividends) and the split-basis caveat (restated history; the $5 floor and per-share costs on split-adjusted prices; ADR-001, `SPLIT_BASIS_CAVEAT` in `velocity/studies/baselines.py`) on every result.
- **What happens to the result:**
  - every run is reported, including failures;
  - a failed idea is not retried with new settings unless the trial budget allows it, and that counts.

## 4. Who decides

The team writes the verdict. The operator decides Gate D from the go/no-go report (S08-P07).
