# VH-06 pre-registration: an earnings blackout (S11-P05; run in S08-P09)

**Registered:** 2026-10-13, before any outcome, by 📊 Quinn with 🔎 Sage. Shared design: `docs/studies/VH_COMMON.md` (universe, weekly signals, costs, periods, statistics, caveats). Protocol: `docs/studies/PROTOCOL.md`.

- **Why:** Remy's review (`docs/reviews/S11-P08_TRADER_REVIEW_2026-10-12.md`, a description, not a test) found that in the small SI2601 names, 13.5% of earnings sessions opened 10% or more lower, against 0.5% of other days. Under D18 one such gap costs more than the $15 daily halt. ADR-019 blocks entries before earnings until this study decides.
- **Hypothesis:** dropping entries whose 20-session hold contains an expected earnings release cuts the share of trades hit by a 10%+ overnight gap down by at least half, at a cost of at most 10 bps of mean net return per trade.
- **Entries:** the VH_COMMON signals: every eligible stock at each Friday close, bought at the next open, held 20 sessions.
- **The expected release, point in time:**
  - Use `velocity.data.earnings.estimated_next`, from SEC 8-K item 2.02 acceptance times public at the signal close. Alpha Vantage's calendar has no history before 2026-10-12, so the backtest uses the estimate only.
  - The live rule also uses scheduled dates, so this is the conservative case.
  - A signal whose company has no release history counts as "date unknown". It is kept in every arm, and the unknown share is reported.
- **Outcome, measured with the actual releases:**
  - a held session's gap is its open over the previous close, minus 1;
  - a trade is "hit" when any overnight gap during its hold is 10% or more down.
- **Arms** (one portfolio each, built from the same signals: equal weight, IBKR Fixed costs and 10 bps slippage a side on USD 10,000):
  - **A (control):** all signals.
  - **B (blackout):** drop a signal when its expected release reacts on or before the 20th session of its hold. This is ADR-019 with the window set to the hold.
  - **C (exit before):** keep every signal, but sell at the open of the last session before the expected reaction session.
- **Primary metrics** (out of sample, B against A and C against A):
  1. the hit rate (share of trades hit), relative reduction;
  2. the mean net return per trade, difference in basis points, with its 95% week-clustered interval.
- **PASS** (per arm): the hit rate falls by 50% or more, and the mean net return is no more than 10 bps lower (point estimate). Both hold at 2× slippage.
- **FAIL:** the hit rate falls by less than 25%, or the return is more than 30 bps lower.
- **Otherwise:** INCONCLUSIVE. ADR-019 then stays as a risk rule, not an edge claim.
- **Secondary** (Holm; trial budget 3 in total, failures included):
  - B with a 10-session window, the knob's interim value;
  - the hit rate at a 5% gap;
  - the share of "date unknown" signals.
- **Also reported:** how far the estimated reaction session fell from the actual one (median and 90th percentile, in sessions). The rule is only as good as the estimate.
- **Data needed before the run** (S08-P09):
  - the broad universe's bars (S08-P08);
  - SEC 8-K item 2.02 times for every broad-universe company that files with the SEC.
- **Caveats:** VH_COMMON's (survivorship, price returns only, split basis). In addition, 8-K item 2.02 marks the release filing, so a company that announces results only by press release, with a late 8-K, is dated late (INFERRED, measured by the estimate-error report above).

## Changes

- **2026-10-13, before any outcome was computed (clerical):** the interim rule's decision record is ADR-019, not ADR-018. ADR-018 already named the order-safety decision (S04-P09). Only the number changed: the hypothesis, arms, metrics and pass/kill bars are as registered (original SHA-256 c34256c77e0f3a91d5e5cf0da5d774cc0c4912b908978d5232018a8b61530f0f).
