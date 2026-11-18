# VH-07 pre-registration: a loss-streak pause against random removal (S08-P12)

**Registered:** 2026-11-18, before any outcome, by 📊 Quinn (quant). Shared design: `docs/studies/VH_COMMON.md` (universe, weekly signals, the 20-session hold, the week as the unit, caveats), except where this file says otherwise. Protocol: `docs/studies/PROTOCOL.md`.

The SHA-256 of this file at registration is recorded in the S08-P12 backlog note. Any later edit is a dated entry under "Changes".

- **The name:** VH-07 is the next free number in `docs/studies/`. It is not the research plan's "VH-07" (SI2601 industry rank, `docs/research/V1_RESEARCH_2026-10-04/11_SWING_TRADING_STRATEGY_RESEARCH.md`), which was never registered. The registered numbers already differ from that plan: the registered VH-06 is the plan's VH-09.

## Why

- **V1 paused entries after 3 losing trades** (for 45 to 120 minutes). Its one measured version, the S190 fee safety net, cut 34% of the loss but sat at the 35th percentile against random removal of entries: "a loss cap while the bot has no edge, not an edge". PROVEN as V1's own study (`docs/research/V1_SAFETY_CODE_SCOUT_2026-10-12.md`, S3).
- **On a book that loses on average, removing any entries loses less.** So a pause must beat random removal of the same number of entries, not only lose less (Juno's S12-P08 review, S3, and round 2, P3-1; Juno's S12-P05 review, P3-10).
- **D18 has no streak rule, and neither does `velocity.risk`.** PROVEN: no "streak" or "consecutive" rule in `velocity/` or `config/` (grep, 2026-11-18). Nothing is built into `velocity.risk` unless this study passes.

## What existed when this was written

- **No VH-07 outcome, on any period.** No loss sequence, book or pause has been computed on market data. This file was written in the cloud, which has no price store.
- **What the author knew:**
  - the VH-01 to VH-06 verdicts on the same verdict weeks (no rule beat the control; VH-04's pause of buys while SPY < SMA200 FAILed);
  - S08-P07's cost arithmetic at D18 size.

  So the verdict weeks are not untouched. This is a further hypothesis on them, and it is counted in the trial budget (below).
- **The only numbers computed:** a synthetic simulation of the book mechanics, with independent trade outcomes and no prices (see "N and power").

## Hypothesis

In a book shaped like D18's test (2 positions, D18 sizing) that buys the control's entries, pausing new entries for 20 sessions after 3 losing trades in a row, net of costs, leaves the book with a higher net result than:
- removing the same number of its entries at random;
- not pausing.

## Entries and books

- **Signals:** VH_COMMON's.
  - Every eligible stock at each week's last close: price ≥ $5, a 20-session dollar volume ≥ $5M as VH_COMMON reads it, and at least 252 sessions of history.
  - The stocks of `docs/research/BROAD_UNIVERSE_2026-10-12.csv` (S08-P08), one id per IBKR contract (`vh._ids`).
  - Each is bought at the next open and sold at the open 20 sessions after the entry. No arm has a stop or a target.
- **D18 sizing** (S08-P07 §5.4, dated entry, population (c)): q is the largest whole number with both:
  - q × close ≤ $150;
  - q × (close − stop) + the buy's and the stop-out sale's costs ≤ $5, with stop = close − 3 × ATR(14) at the signal close (the simple mean of 14 true ranges, as the studies compute it).

  A signal with q = 0 cannot be traded under D18 and is never offered to a book. The stop only sizes the trade; no arm sells at it. Every arm buys the same q at the next open, whatever the gap.
- **Books:** 1,000 simulated books, numbered 0 to 999, each with 2 slots (D18: at most 2 positions of at most $150, within $300).
  - **First entry:** slot j of book b first buys at the signal close of week u of the period, u = SHA-256("VH07|b|phase|j") mod 5 (the text's hash read as an integer). So the books' entries spread over the weeks.
  - **Free slot:** a slot is free at a signal close when its last trade's exit session is on or before that close.
  - **Pick:** a free slot buys one signal from that week's tradable signals the book does not hold, sorted by security id, at index SHA-256("VH07|b|<signal date, ISO>|j") mod their count. Slot 1 picks before slot 2. With no tradable signal, the slot waits for the next close.
  - A trade is entered only if its exit falls inside the data.
- **D18's halts are off in every arm.** At about $2 of costs a round trip, the $50 total halt would end a book after about 22 trades (S08-P07 §5.2), long before a streak rule could be measured. Turning them off isolates the streak rule.

## The pause and its controls

- **Loss:** a trade whose net result in dollars, after all costs at the reading, is below 0. Its result is known at the close of its exit session.
- **Streak:** the count of losing trades in a row among the trades the pause arm actually took, in order of exit session. Two exits on one session count in security-id order. A trade that is not a loss resets the count to 0.
- **Pause:** when the streak reaches N = 3 at session x:
  - no entry is made at sessions x+1 to x+K, with K = 20 market sessions;
  - the streak resets to 0;
  - a new trigger during a pause starts a new window of K sessions from its own session.
- **The arms**, all built from the same books:
  - **C, the control (no pause):** buy at the next open, hold to the horizon. All n_b of book b's entries.
  - **P, the pause:** C's entries, less those whose entry session falls in a pause window: k_b of them in book b.
    - A removed entry's slot stays in cash for that trade's hold. It is not refilled, so P differs from C only by the entries it removes.
  - **R, random removal (the matched control):** C's entries, less k_b of them drawn uniformly at random. That is the same number of entries P removed from that book.
    - The verdict reads R's exact mean over all such draws: each entry is kept with probability 1 − k_b / n_b, so no draw noise enters.
    - 1,000 seeded draws per book, from SHA-256("VH07|b|rr|<draw>"), give the S190-style percentile (descriptive, below).

## Metric, unit and statistics

- **The unit is the signal week of the entry.** The 1,000 books share each week's market, so they are not independent units.
  - n is the number of signal weeks: about 400.
  - The effective independent n is about the number of non-overlapping 20-session spans: about 98 (INFERRED).
- **Weekly values,** in dollars per book, as means over the books. Let S(b,w) be the net dollar result of book b's C entries made in week w, and X(b,w) the result of the entries P removed in that week.
  - **Against random removal:** d_w = mean over b of [(k_b / n_b) × S(b,w) − X(b,w)]. That is P's weekly result minus R's expected one.
  - **Against no pause:** e_w = mean over b of [−X(b,w)].
  - Summed over the weeks, d is the mean gain per book of P over R across the period, and e is the mean gain per book of P over C.
- **Interval:** the 95% two-sided interval of the weekly mean from the EWC test (`velocity.studies.stats.ewc_test`, df = `ewc_df(n)`, 22 at 400 weeks).
  - A 20-session hold spans about 4 signal weeks, and a pause about 4 more, so single weeks are not independent. The EWC variance carries that overlap in its low-frequency terms.
  - S08-P07 §8 and ADR-004 send new studies to `velocity.studies.stats`; VH-05 adopted its EWC test after Juno found a percentile block bootstrap of 26 runs too narrow (S08-P06 review, F2).
  - The 8-week moving-block bootstrap (`week_bootstrap(block=8)`) is shown beside it. It carries no verdict weight.
- **Costs:** IBKR Fixed with the $1 minimum always charged, and 10 bps of slippage a side. This is the primary reading of S08-P07 §5.4 (`velocity.engine.costs`).
- **2× slippage:** the same books and share counts, re-priced at 20 bps a side. Losses, streaks, removals, k_b, d and e are all recomputed. q is fixed at 10 bps, so the 2× reading changes the costs, not which trades exist.

## Periods

- **Verdict:** signal closes from 2019-01-01 to 2026-09-30, read once.
  - The start is VH_COMMON's. The end is fixed now, the window of S05-P08, so the run's date cannot choose it.
- **Design:** signal closes from 2007-01-01 to 2018-12-31. It runs first, only to check the code (VH_COMMON).
  - Its numbers cannot change N, K, the books, the costs or the bars. A change after it is a dated entry, and only a bug fix or a change in the stricter direction.
  - Its d and e are also a condition for building (below), never for the verdict word.

## Pass and kill (the primary: N = 3, K = 20)

- **PASS:** both of these hold, at 10 bps and at 20 bps:
  1. **against random removal:** mean d > 0, and the lower bound of its 95% EWC interval > 0;
  2. **against no pause:** mean e > 0, and the lower bound of its 95% EWC interval > 0.
- **FAIL (kill),** at 10 bps, when either holds:
  - mean d ≤ 0: the pause does no better than random removal (V1's S190 finding);
  - e's interval lies wholly below 0: the entries it removes made money.
- **Otherwise:** INCONCLUSIVE. A PASS at 10 bps only is INCONCLUSIVE.

## What the verdict decides

- **FAIL or INCONCLUSIVE:** nothing is built into `velocity.risk`, and D18 keeps no streak rule. The result is recorded. An INCONCLUSIVE is not a reason to retune and run again.
- **PASS makes the pause a candidate, not a rule.** Building it needs all of these:
  - **the overfitting bars:** PROTOCOL §1's bars for a rule promoted to the strategy, through `velocity.studies.overfit`:
    - a deflated Sharpe ratio of the primary's weekly d of at least 0.95 at the trial count of the day (16 once this study has run: S08-P07's 13 plus 3), backed out of the EWC interval as S08-P07 §1 does;
    - PBO at most 0.2 over the three variants' weekly d. With 3 columns, PBO is coarse (S08-P07 §5.4);
  - **the design period agrees:** mean d > 0 and mean e > 0 at 10 bps (point estimates). A pause rule leans on market regimes, and 2007–2018 holds 2008–09, 2011, 2015–16 and late 2018;
  - **its own package:** with an ADR, a knob entry (owner, evidence, rollback) and Juno's review. The rule may only block entries; it never loosens a D18 limit.

## Secondaries (Holm over 2; never a basis for PASS alone)

1. N = 2, K = 20: both positions of a 2-slot book lost.
2. N = 3, K = 10.

Each is read like the primary (d and e, at 10 and 20 bps). The EWC two-sided p of d at 10 bps is Holm-adjusted over the two (`holm` in `resources/velocity_resources/stats/study_stats.py`).

## Trial budget

- **3 trials:** the primary and the 2 secondaries.
  - S08-P07 §2 left 17 of the 30 that broad history allows (PRODUCT.md). This study uses 3, leaving 14.
  - A trial counts when it runs, failures included.
- **No other variant:** no other N, K, sizing, cost rule or book design is run without a new pre-registration.
- **Other looks, not trials.** These are descriptive and decide nothing. Picking one later would be selection, so the deflated Sharpe ratio is also shown at N = 30, as S08-P07 §3 does.
  - The primary at IBKR's 1%-cap reading (the cheaper commission rule; S08-P07 §5.4): the same picks and share counts, re-priced.
  - The primary at VH_COMMON's $10,000 a trade (at least one share), with the same picks. At that size a loss is mostly the price move, not the costs.
  - "As built": the slot is refilled at the first signal close after the pause, with picks drawn as above, instead of left in cash. Reported: its net per book against C.
  - The S190-style percentile: for each book, the rank of P's gain over C among the gains of its 1,000 random removals. Reported: the median, and the share of books at or above the 95th. The books share weeks, so these are not independent tests.
  - The 8-week block bootstrap interval.

## Also reported

- **The books:** the control's loss rate; the triggers, k_b and the share of entries removed (median and range over books); and d per removed entry, in dollars and in points of the position.
- **The control and SPY:** the control's mean net per trade, beside SPY's return over the same sessions (PROTOCOL).
- **Data:**
  - the store's vintage, the git commit and the tree state, recorded before any data is read;
  - how many of the universe file's stocks have bars, and how many IBKR refused or answered empty (`pull_log`).
  - The verdict run uses the store only when VH-05's presence rule holds at the vintage: at least 99% of the universe file's stocks with an OK bar, with confirmed IBKR refusals left out of the count (`VH05_PREREG.md`, Changes, third and fourth entries).

## N and power (INFERRED)

- **The streak length:** N = 3 is V1's rule (3 real losses). K = 20 sessions is one hold. The secondaries check N = 2 and K = 10.
- **How much the pause removes.** This comes from a synthetic simulation of the mechanics, not market data:
  - **the set-up:** 400 weeks, 2 slots, random phases, 20-session holds and independent trades with loss probability p; 300 books per cell, seed 20261118 (scratch code, not committed);
  - **entries:** about 158 per book;
  - **the primary:** at p = 0.55, 0.65 and 0.75, it removes 14%, 19% and 23% of the entries (22 to 37 per book);
  - **the secondaries:** N = 2 removes 26% to 37%, and K = 10 removes 10% to 19%.

  At D18 sizes a round trip costs about 1.6% to 10% of the position (S08-P07, Changes, P2-2), so most control trades will be losses. The p above is a guess; the run reports the real one.
- **What it can detect.** A random-pick book's losses say nothing about the next stock it picks. So the pause can work only through timing: the book's losses must predict the market's next 20 sessions.
  - **For PASS:** with about 98 non-overlapping 20-session spans, a two-sided 5% test has 80% power only when the share of books paused correlates with the universe's next 20-session return at about |ρ| ≥ 0.28 (2.8 / √98). PASS needs this against R and C, and again at 2× slippage.
  - **For building:** a deflated Sharpe ratio of 0.95 at N = 16 needs a t of about 3.4 (S08-P07 §3's threshold: an expected maximum z of 1.77, plus 1.645). That is about |ρ| ≥ 0.43.
  - **Against what is known:** published predictability of monthly market returns is far smaller, an R² of a few percent at most (general knowledge, UNVERIFIED here).
  - **So** the study can find only a large timing effect. The likely results are INCONCLUSIVE or FAIL, and both leave D18 without a streak rule, which is the default.
- **Before the verdict run:** the runner's decision rule is run on synthetic books with no timing information (independent trades over a persistent market factor). If it PASSes in more than 2.5% of null paths, the interval method is changed by a dated entry before any verdict-period number exists.

## Data and runner

- **Data:** the Mac's broad store (S08-P08; S08-P06's rebuild). The cloud has none.
- **Runner:** 🔧 Kai builds `velocity/studies/vh07.py` and `scripts/run_vh07.py` (names PROPOSED), with VH-06's guards:
  - the pinned SHA-256 of this file;
  - a clean tree, with the commit recorded before any data is read;
  - one verdict run;
  - reports named `VH07_RESULT_<PERIOD>_<date>.md`.

  ✅ Juno checks the runner before the verdict run.

## Caveats on every result

- **Survivorship:** current listings only.
  - S05-P08 measured the control's mean within about ±0.1 pp per 20-session trade, with the sign unclear.
  - For VH-07 the direction is unknown. Delisted losers cluster in bad markets, where streaks start, so the data likely shows fewer streaks there than a live book would have met (INFERRED). P's removed entries and R's draws come from the same survivors.
  - Stocks IBKR no longer knows at the rebuild (delisted after the universe file of 2026-10-12) add to this cut. The report counts them.
- **Price returns only:** no dividends.
- **Split basis:** D18's $150 cap, the $5 planned loss and the per-share commission read split-adjusted prices, so share counts are off by the later split ratio (ADR-001). D18's share counts are small, so this matters more here than at $10,000.
- **Volume:** the $5M floor reads volume as VH_COMMON's Changes state.
- **Not the live book:**
  - the picks are random, from the broad universe, not SI2601's or the Orchestrator's (ADR-013);
  - no arm sells at a stop, while D18 rests a stop on every position. Stops would close losers sooner, so streaks would come sooner (INFERRED);
  - D18's halts are off.

## Changes

Dated entries go below this line. The text above stays as registered.
