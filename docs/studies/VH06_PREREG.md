# VH-06 pre-registration: an earnings blackout (S11-P05; run in S08-P09)

**Registered:** 2026-10-13, before any outcome, by 📊 Quinn with 🔎 Sage. Shared design: `docs/studies/VH_COMMON.md` (universe, weekly signals, costs, periods, statistics, caveats). Protocol: `docs/studies/PROTOCOL.md`.

- **Why:** Remy's review (`docs/reviews/S11-P08_TRADER_REVIEW_2026-10-12.md`, a description, not a test) found that in the small SI2601 names, 13.5% of earnings sessions opened 10% or more lower, against 0.5% of other days. Under D18 one such gap costs more than the $15 daily halt. ADR-019 blocks entries before earnings until this study decides.
- **Hypothesis:** dropping entries whose 20-session hold contains an expected earnings release removes at least half of the trades hit by a 10%+ down gap **at an earnings reaction session**, at a cost of at most 10 bps of mean net return per trade.
- **Entries:** the VH_COMMON signals: every eligible stock at each Friday close, bought at the next open, held 20 sessions.
- **The expected release, point in time:**
  - Use `velocity.data.earnings.next_release` with no calendar rows, from SEC 8-K item 2.02 acceptance times public at the signal close: the estimate, kept OVERDUE for up to 20 sessions when a release is late (ADR-019). Alpha Vantage's calendar has no history before 2026-10-12, so the backtest uses the estimate only.
  - **The estimator is pinned** by the SHA-256 of each function's source (S11-P05; the commit that adds this line):
    - `reaction_session`: `bd3f3fc80f7db68b67d2361c33553e7687474d3a10ebeb73c2ca227a6d7b6cc3`;
    - `scheduled_reaction`: `103dc5595a9b25b3caf86e8691391eaa66efe4a6fbcb1629f4020aebabb6b98d`;
    - `estimated_next`: `ae57395157788984ba159643b4047724aa9f105fafa9bd7a765cc4eb204adeec`;
    - `expected_after_last`: `b1e1992aaab34b40bd6f602d89b74c295fdf9420c8483faccb04efd2a8d17eb4`;
    - `_overdue`: `db15da266027cf98e98f911b5449d08da1a496f1757d6462fb84622b4be79ef2`;
    - `next_release`: `ec1882740e23317309664616aef7e554bf3d619679ae30fda7c695e282eb39c5`;
    - with `YEAR` 364 days, `QUARTER` 91 days, `SAME_QUARTER` 45 days and an overdue cap of 20 sessions.
  - The study runs only with these hashes; any later change is a dated entry under Changes before any outcome.
  - The live rule also uses scheduled dates, so this is the conservative case.
  - A signal whose company has no release history counts as "date unknown". It is kept in every arm, and the unknown share is reported.
- **Outcome, measured with the actual releases:**
  - a held session's gap is its open over the previous close, minus 1;
  - a release's **actual reaction session** is `reaction_session` of its corrected release time: `FundamentalsStore.release_times`, which undoes the New York offset EDGAR's JSON carries for 1,488 of 3,866 filers (S11-P05, Juno's review F1). The correction is pinned:
    - `true_acceptance`: `b55306bf3966c734effd2f8d5dc75f64e2598aa55d8edca4af1f2f8e87a93f9e`;
    - `release_times`: `3f8f7c0361c1b69fcaba5cf89227255cc890391b9c095f44485cd268e3a305c0`;
    - the filer classes from `~/velocity-data/sec/accept_check.csv`, SHA-256 `aed4109d534efd869988148cd613d38c11c1f997034805f47c783c6c0a50c6fd` (each filer's newest and oldest release checked against its filing page; every filer's two checks agreed);
  - a trade is **earnings-hit** when the gap at an actual reaction session inside its hold is 10% or more down. Gaps at other sessions are not counted in the primary metric (they are reported, below).
- **Arms** (one portfolio each, built from the same signals: equal weight, IBKR Fixed costs and 10 bps slippage a side on USD 10,000):
  - **A (control):** all signals.
  - **B (blackout):** drop a signal when its expected release reacts on or before the 20th session of its hold. This is ADR-019 with the window set to the hold.
  - **C (exit before):** keep every signal, but sell at the open of the last session before the expected reaction session.
  - **B\* (ceiling, not tradable):** drop a signal when an *actual* release reacts inside its hold. It shows the most any blackout could remove, and B is read against it.
  - **C′ (placebo for C):** among trades with no actual or expected release in the hold, exit at the open of session k, drawn with a fixed seed (20261013) from C's distribution of exit sessions. It separates "avoid earnings" from "hold fewer sessions".
  - B\* and C′ are controls, not variants of the rule: they spend no trial.
- **Primary metrics** (out of sample, B against A and C against A):
  1. the earnings-hit rate (share of trades earnings-hit), relative reduction, with B\*'s reduction shown beside it as the ceiling;
  2. the mean net return per trade, difference in basis points, with its 95% week-clustered interval; for C, also net of C′'s difference.
- **PASS** (per arm): the earnings-hit rate falls by 50% or more, and the mean net return is no more than 10 bps lower (point estimate). Both hold at 2× slippage.
- **FAIL:** the earnings-hit rate falls by less than 25%, or the return is more than 30 bps lower.
- **Otherwise:** INCONCLUSIVE. ADR-019 then stays as a risk rule, not an edge claim.
- **What the verdict decides:** the blackout is a risk rule resting on the tail evidence (Remy's rates). VH-06 sets its window, the exit policy for held names and its cost. A FAIL on the earnings-hit rate means the dates are not good enough: the date source is fixed first, and the rule stays. A FAIL on cost goes back to ADR-019 with the numbers.
- **Secondary** (Holm; trial budget 3 in total, failures included):
  - B with a 10-session window, the knob's interim value;
  - the hit rate at a 5% gap;
  - the share of "date unknown" signals.
- **Also reported:**
  - how far the estimated reaction session fell from the actual one (median and 90th percentile, in sessions). The rule is only as good as the estimate;
  - the any-gap hit rate (the share of trades with any 10%+ down gap in the hold, the original primary metric) for every arm, B\* included.
- **Data needed before the run** (S08-P09):
  - the broad universe's bars (S08-P08);
  - SEC 8-K item 2.02 times for every broad-universe company that files with the SEC.
- **Caveats:** VH_COMMON's (survivorship, price returns only, split basis). In addition, 8-K item 2.02 marks the release filing, so a company that announces results only by press release, with a late 8-K, is dated late (INFERRED, measured by the estimate-error report above).

## Changes

- **2026-10-13, before any outcome was computed (clerical):** the interim rule's decision record is ADR-019, not ADR-018. ADR-018 already named the order-safety decision (S04-P09). Only the number changed: the hypothesis, arms, metrics and pass/kill bars are as registered (original SHA-256 c34256c77e0f3a91d5e5cf0da5d774cc0c4912b908978d5232018a8b61530f0f).
- **2026-10-13, before any outcome was computed (design; Juno's S11-P05 review, F5 and F6; by 📊 Quinn):**
  - **Why:** the registered "hit" counted any 10%+ down gap in the hold. From Remy's published rates (a description, not this study's data), a *perfect* blackout would cut that rate by only about 27-33%, against a 50% PASS bar, because most such gaps are not at earnings. The study leaned toward FAIL by construction, and ADR-019 let its verdict remove the rule.
  - **Changed:** the primary hit metric is now the earnings-hit rate (a 10%+ down gap at an actual reaction session in the hold), with the actual reaction session defined; B\* (the actual-date ceiling) and C′ (a placebo for C) are added as controls; "What the verdict decides" is added; the any-gap rate moves to "Also reported"; the estimator is pinned by commit and source hash.
  - **Unchanged:** the entries, arms A to C, the 50% and 25% bars and the cost bars, the secondaries and the trial budget (3).
  - **No outcome existed:** S08-P09 has not started (the broad universe's prices are still loading), and Juno ran nothing on price data for the review.
  - Previous SHA-256 `9021df3ede03ebf4db79e3b170a235354c62b3425a80e5597ef35a4f8c6dccca`.
- **2026-10-13, before any outcome was computed (estimator; Juno's S11-P05 review, F2 and F6; by 📊 Quinn):** the expected release is now `next_release` with no calendar rows, which keeps a late release OVERDUE for up to 20 sessions instead of jumping past it. The pin moves from `estimated_next` alone (commit `b0bf70c`) to the six function hashes above. Nothing else changed, and no outcome existed.
- **2026-10-14, before any outcome was computed (actual release times; Juno's S11-P05 review, F1 and F6; by 📊 Quinn with 💹 Ellis):** the actual reaction session now uses the corrected release times, pinned above, instead of the interim "that day's session" rule. Nothing else changed, and no outcome existed (the broad universe's prices are still loading).
