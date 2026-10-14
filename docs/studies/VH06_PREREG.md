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
    - `expected_after_last`: `936c5512f96584ed2e643dc5656d0d3b8a1adbcd3b1711e85618818e81c0a0ab`;
    - `_overdue`: `db15da266027cf98e98f911b5449d08da1a496f1757d6462fb84622b4be79ef2`;
    - `next_release`: `db9ec743df78dc186fc6260afde6fb0688efee6fc70478dc2f98d7b6ce049020`;
    - with `YEAR` 364 days, `QUARTER` 91 days, `SAME_QUARTER` 45 days and `EARLY` 7 days (a release pairs with a year-ago date from 45 days before it to 7 days after it) and an overdue cap of 20 sessions.
  - The estimate reads the corrected release times (`FundamentalsStore.release_times`, below); a release counts as public only from its stored time.
  - The study runs only with these hashes; any later change is a dated entry under Changes before any outcome.
  - The live rule also uses scheduled dates, so this is the conservative case.
  - A signal whose company has no release history counts as "date unknown". It is kept in every arm, and the unknown share is reported.
- **Outcome, measured with the actual releases:**
  - a held session's gap is its open over the previous close, minus 1;
  - a release's **actual reaction session** is `reaction_session` of its corrected release time: `FundamentalsStore.release_times`, which undoes the New York offset EDGAR's JSON carries for 1,488 of 3,866 filers (S11-P05, Juno's review F1). The correction is pinned:
    - `true_acceptance`: `b55306bf3966c734effd2f8d5dc75f64e2598aa55d8edca4af1f2f8e87a93f9e`;
    - `release_times`: `62e098b5c6239653c39ffe7680b8beb55c9260c2354d3395f1cab977cc62f57e`;
    - the filer classes from `~/velocity-data/sec/accept_check.csv`, SHA-256 `aed4109d534efd869988148cd613d38c11c1f997034805f47c783c6c0a50c6fd` (each filer's newest and oldest release checked against its filing page; every filer's two checks agreed);
  - a trade is **earnings-hit** when the gap at an actual reaction session inside its hold is 10% or more down. Gaps at other sessions are not counted in the primary metric (they are reported, below). The entry session's own opening gap is not counted: the trade buys at that open.
- **Arms** (one portfolio each, built from the same signals: equal weight, IBKR Fixed costs and 10 bps slippage a side on USD 10,000):
  - **A (control):** all signals.
  - **B (blackout):** drop a signal when its expected release reacts on or before the 20th session of its hold. This is ADR-019 with the window set to the hold.
  - **C (exit before):** keep every signal, but sell at the open of the last session before the expected reaction session.
  - **B\* (ceiling, not tradable):** drop a signal when an *actual* release reacts inside its hold. It shows the most any blackout could remove, and B is read against it.
  - **C′ (placebo for C):** among trades with no actual or expected release in the hold, exit at the open of session k, drawn with a fixed seed (20261013) from C's distribution of exit sessions. It separates "avoid earnings" from "hold fewer sessions".
  - B\* and C′ are controls, not variants of the rule: they spend no trial.
  - Arm B keeps "date unknown" signals, as registered. ADR-019 now blocks them in live trading, so arm B is also reported with them dropped: descriptive only, no verdict and no trial.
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
- **2026-10-13, before any outcome was computed (estimator; Juno's S11-P05 review, F2 and F6; by 📊 Quinn):** the expected release is now `next_release` with no calendar rows, which keeps a late release OVERDUE for up to 20 sessions instead of jumping past it. The pin moves from `estimated_next` alone (commit `b0bf70c`) to the six function hashes above. Nothing else changed, and no outcome existed. Previous SHA-256 `ee2020e6dda70b5c739d467cff14984bdf00137d346b83f73b835ffe62a52c3a`.
- **2026-10-14, before any outcome was computed (actual release times; Juno's S11-P05 review, F1 and F6; by 📊 Quinn with 💹 Ellis):** the actual reaction session now uses the corrected release times, pinned above, instead of the interim "that day's session" rule. Nothing else changed, and no outcome existed (the broad universe's prices are still loading). Previous SHA-256 `8a6fdeca764b3f86f4d397c23b3de9e8a2aefa76771b145aefcb9f205c42fcac`.
- **2026-10-14, before any outcome was computed (estimator and record-keeping; Juno's S11-P05 review round 2, G1 and G3; by 📊 Quinn with 🔎 Sage):**
  - the estimator pairs each release with at most one year-ago release, so a quarter's second 8-K stays expected (G1); `expected_after_last` and `next_release` are re-pinned above; `release_times` is re-pinned too, because it now catches only the missing-table error (G2; same times);
  - stated: the estimate reads corrected times; arm B also reported with unknown dates dropped (descriptive); the entry session's opening gap is not counted; the two entries above now name their previous hash;
  - nothing else changed, and no outcome existed. Previous SHA-256 `0d289331ff3c37d182d687a64292ede87495b0229243ca7f4d238e17d12539fd`.
- **2026-10-14, before any outcome was computed (estimator; Juno's S11-P05 review round 3, H1; by 📊 Quinn with 🔎 Sage):** a release now pairs only with a year-ago date from 45 days before it to 7 days after it, so a first preliminary no longer uses up the year-ago full results due two weeks later. `expected_after_last` is re-pinned above. The broad prices are loaded, but no VH-06 outcome exists: S08-P09 waits on S11-P05 and on S08-P10 (volume units). Previous SHA-256 `1b172fdffd80c1ccaded02e4c8d1c241ca1769da0d5e17907a7e3c34ec8abf97`.
- **2026-10-14, before any verdict-period number (how the runner reads this design; S08-P09, by 📊 Quinn with 🔧 Kai):** `scripts/run_vh06.py` and `velocity/studies/vh06.py` run VH-06 (not `run_vh_studies.py`). Where the text above leaves a choice, it does this:
  - **The hold** is the 20 sessions after the entry session; the last is the exit, which sells at that open, after its gap. Earnings-hit and any-gap read those 20 opening gaps; the entry session's gap is not counted, as registered.
  - **B** is ADR-019's `blackout` from the signal close with a window of 21 sessions (the entry session plus the hold), so it drops every signal whose expected release reacts by the exit session. OVERDUE is blocked, as in live trading. B10 uses the live 10.
  - **C** sells at the open of the session before the expected reaction when that reaction falls in the hold. When that session is the entry session, C never buys and the signal earns 0. OVERDUE (the release may react at any open) is treated the same way. A reaction expected at the entry session or after the exit leaves the full hold.
  - **B\*** drops a signal when an actual reaction falls in the hold. Its earnings-hit rate is 0 by construction; it is read for the any-gap rate and the cost.
  - **C′** draws from signals with a known date and no actual or expected release in the hold. Its k comes from C's early exits (0 to 19 sessions after the entry; 0 = not bought), seed 20261013, in order of signal session and stock. "C net of C′" is C's difference minus C's share of shortened trades times C′'s mean difference per trade.
  - **Statistics:** a hit-rate reduction is 1 − (the arm's rate over the trades it keeps) / (A's rate). The return difference is per signal week (the arm's mean over its kept signals minus A's mean over every signal); its point estimate, which the bars read, is the mean of the weekly differences, with VH_COMMON's 4-week blocks. "Both hold at 2× slippage" reads the return difference at 20 bps (the hit rate does not depend on slippage); PASS at 1× only is INCONCLUSIVE. The secondary tests are B10's return difference and B's weekly 5%-gap hit-rate difference, Holm over those two; the date-unknown share is descriptive. The trial budget's three are B, C and B10.
  - **Dates:** a release is public from its stored time at or before the signal close (`release_times` at that time). An expected or actual reaction session maps to the stock's first bar on or after it. A stock maps to its SEC CIK through the broad SEC load's table (`~/velocity-data/logs/sec_events.log`, SEC's ticker list of 2026-10). With no CIK, or no release public at the signal close, it is "date unknown".
  - **Estimate error:** the actual reaction of the first release made public after the signal close minus the estimated (or overdue) reaction, in XNYS sessions; the median and 90th percentile of its size, overall and by source.
  - **Guards:** the runner checks the pins above before reading any data. It refuses a verdict run when any filer used has no time-shift check, from a tree that is not clean, or when a VH-06 verdict file exists. Reports are `VH06_RESULT_<PERIOD>_<date>.md`.
  - **No outcome existed** beyond a timing probe on 22 stocks' design-period signals (2007-2018), run while the code was built. No verdict-period number exists. Previous SHA-256 `f704087f3c36991b22c0a36123c640309245ea267f35273e10c394d99a46d618`.
- **2026-10-14, before any verdict-period number (Juno's S08-P09 review, F1, F2, F5, F6; by 📊 Quinn with 🔧 Kai):**
  - **CIKs (F1):** the broad SEC load wrote no table row for the 21 companies the SI2601 load had already stored (PODD, LHX, RTX, TMDX, VG and others), so the design run treated them as "no SEC CIK". A stock now maps to its CIK through the broad load's log first, then the SI2601 load's table, then another id on the same IBKR contract (a rename). The tables are pinned: `sec_events.log`, SHA-256 `7e93859dc22678e3816781ead81da13a5299dfd6762c3f17fdff357f319d6830`; `SEC_COVERAGE_2026-10-12.md`, SHA-256 `e9a6140a2d3343c5df3055987f8b53e9e2bf241edab4358645b6696c6e26d366`. In the design period this moves the date-unknown share from 16.5% to about 15.9% (Juno's measure); no verdict-period number exists.
  - **Arm B's function is pinned (F6),** as the estimator is:
    - `blackout`: `08afe2cd686f81868749a554175cbb83ce35b343fab42aae2066620ff2902b50`;
    - with the study's constants: a hold of 20, a window of 21, B10's window of 10, hits at -10% and -5%, seed 20261013.
  - **Report (F5):** the commit and tree state are recorded before any data is read. Stocks are counted once, with series beside them. The no-CIK stocks are named. The caveat states that the backtest sees estimated dates only, while live trading also uses the calendar (ADR-019).
  - Nothing else changed. Previous SHA-256 `1edb9988e85dd4e754376824fe178a25a41c8be4e4c8dc742de169eaf99ce592`.
