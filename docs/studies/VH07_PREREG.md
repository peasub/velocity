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

- **2026-11-18, before any VH-07 outcome, design or verdict (after Juno's review, `docs/reviews/S08-P12_REVIEW_2026-11-18.md`: P2-1 and P3-1 to P3-8; by 📊 Quinn):** no loss sequence, book or pause has been computed on market data, and the cloud has no price store. This entry is made over the registered body, SHA-256 `2f82c0f752302ca491648ac60b883f6f9d5adb527408ab831f221adb4a3df035`. Unchanged: the hypothesis, the arms C, P and R, N = 3 and K = 20, the secondaries, the books, the sizing, the costs, the unit, the periods, the trial budget (3 trials, 14 left) and the PASS bar's shape; the kill bar changes only as item 3 says. After this entry, the design-period rule under "Periods" (:86) governs: only a bug fix or a change in the stricter direction.
  - **1. d is centred (P2-1).**
    - **Why.** k_b is set by P's own losses, so a book whose kept trades lose more pauses more. R's exact mean removes k_b / n_b of every entry, including the losses that set off the pauses, which P could never remove. So d leans against the pause even when losses predict nothing. On Juno's synthetic nulls the lean is −0.33 to −0.38 in EWC t, and FAIL comes in about 60% of null paths, not 50%. The lean cannot pass a false pause, but it can kill a real, modest one, and it blunts the null guard.
    - **The fix: centre each book on its own results in random order (Juno's option a), by blocks.**
      - **Blocks.** Before permuting, the book's C trades are grouped. Going through slot 1's trades in entry order, each is paired with the slot-2 trade, not yet paired, whose hold shares the most sessions with its own (a trade holds from its entry session to the session before its exit; ties go to the earlier entry). A slot-1 trade that shares no session with any unpaired slot-2 trade stays single, as does any slot-2 trade left over.
      - **Why blocks.** Two trades held at the same time share the market's move, so a book's results are not exchangeable, and a plain shuffle breaks that link too. In my scratch simulation (below) a plain shuffle left part of the lean. The two trades of a pair overlap, so neither's result can block the other. Permuting whole pairs breaks every link between earlier losses and later entries, and keeps most of the shared market move.
      - **The blocks depend only on the schedule,** never on results.
      - **Permutations.** For m = 0 to M − 1, with M = 200: seed = SHA-256("VH07|b|shuf|m") read as an integer (encodings in item 6); one `random.Random(seed)` shuffles, in this order, a copy of the list of pairs (in order of their slot-1 entry), of the single slot-1 trades and of the single slot-2 trades (each in entry order). The i-th pair in entry order then takes the two results of the i-th pair in the shuffled list, each result staying in its slot; singles likewise. Entry and exit sessions, slots and the schedule never move.
      - **The centring term.** On each permuted book, the pause runs exactly as on the real one (the streak over the trades it takes, triggers, windows), giving k′ and X′. The book's term is c_b = the mean over the M permutations of (k′ / n_b) × S_b − X′. S_b does not change under a permutation.
      - **The centred weekly value:** d^c_w = d_w − c̄ / W, where c̄ is the mean of c_b over the 1,000 books and W the number of values in the weekly series (one per signal week of the period). A constant shift leaves the EWC se unchanged: the interval of d^c is d's, moved by c̄ / W.
      - **Each variant and each reading** gets its own c̄, from the same permutations: at 20 bps the losses, streaks, k′ and X′ come from the 20 bps results; for the secondaries, from their own N and K.
    - **What d^c means:** P beats random removal by more than the same book's results in a random block order would. When the order of a book's blocks carries no information (exchangeable blocks), E[d^c] = 0 exactly, because c_b is then the mean of d_b over the book's equally likely orders (PROVEN by that argument). For market data with overlapping holds and changing volatility it is INFERRED, and item 2 checks it.
    - **From here on, d in "Pass and kill", "What the verdict decides" and "Secondaries" means d^c:** PASS (1), FAIL on mean d^c ≤ 0, the deflated Sharpe ratio, PBO, the design period's agreement, and Holm.
    - **e is not centred.** It compares P with C. On a book that loses on average, removing entries gains even when losses predict nothing; that gain is real money, and it is why R exists.
    - **Reported beside it:** the raw d as registered, c̄, and the mean k′ against k, for each variant and reading. "d per removed entry" (Also reported) is shown for d and d^c.
    - **Scratch check (INFERRED: synthetic, my own code, not committed, `vh07_centre_check.py` and `vh07_block_check.py` in this session's scratchpad).** 1,000 books with random phases, 400 weeks, positions of $40 to $150, a 20-session hold of a market return plus an idiosyncratic one with sd 2.5% a session, and $1 plus 10 bps a side. 1,000 paths per null (numpy seeds, not the hashed ones):

      | Null (item 2's models) | Mean EWC t of d: raw | plain shuffle | blocks | sd of t, blocks | mean d^c ≤ 0, blocks | two-sided size, blocks |
      |---|---|---|---|---|---|---|
      | I, independent normal market | −0.45 | −0.07 | −0.03 | 0.96 | 50.2% | 3.2% |
      | G, GARCH(1,1) with t(5) | −0.48 | −0.07 | −0.03 | 0.94 | 50.6% | 2.1% |

      The Monte Carlo SE of each mean t is 0.03, and M was 40 there. An earlier run with other seeds gave the plain shuffle −0.11 and −0.07. So the blocks centre d within Monte Carlo error on both nulls, and a plain shuffle leaves 15% to 23% of the lean. My raw lean is larger than Juno's (−0.33 to −0.38), with different settings; the sign and the fix agree. The EWC test was cautious on these paths (sd of t below t_22's 1.049, size 2% to 3%), which costs power, not safety.
  - **2. The null guard is re-aimed at d^c (P2-1).** This replaces the last bullet of "N and power".
    - **When:** before the verdict run, before any verdict-period number exists. The null code is committed with the runner, and Juno checks it with the runner (:164).
    - **The null models, pinned.** Synthetic books with the real run's mechanics: 1,000 books, their hashed phases, 2 slots, 5-session weeks, as many signal weeks as the verdict period has, 20-session holds, no refill, and the centring of item 1 with M = 200. A trade's result is V × R − costs:
      - V, the position, is uniform on $40 to $150, independent of everything else;
      - R is the sum over the hold's 20 sessions of the market's return plus an idiosyncratic return (normal, sd 2.5% a session, independent across trades and sessions);
      - the market's return has a constant mean of 0.04% a session, with **(G)** GARCH(1,1) volatility: α = 0.10, β = 0.88, a long-run sd of 1.2% a session, and Student-t innovations with 5 df scaled to variance 1; or **(I)** independent normal returns with sd 1.2%;
      - costs are $1 of commission a side plus 10 bps (or 20 bps) of slippage a side, on V;
      - path p of model G or I is seeded from SHA-256("VH07|null|G|p") or SHA-256("VH07|null|I|p"); 1,000 paths per model.
    - **Not an AR(1) in the mean.** Juno suggested an AR(1) market factor. A mean that persists lets a book's losses predict the next 20 sessions, which is the timing effect H looks for, not its absence. So persistence enters through the GARCH volatility and the overlap of holds, and the mean stays constant.
    - **The checks, on each model (checks 1 and 2 at 10 bps):**
      1. **centring:** the mean EWC t of d^c over the paths is within 2 Monte Carlo SE of 0 (SE = sd of t / √1,000, about 0.033);
      2. **size:** the share of paths with |t of d^c| > t(0.975, B) is at most 5% + 2 Monte Carlo SE (6.4% at 1,000 paths). Below 5% − 2 Monte Carlo SE (3.6%) it is reported as lost power (fallbacks below);
      3. **the whole rule:** the share of paths that the full PASS rule (d^c and e, at 10 and 20 bps) passes is at most 2.5% + 2 Monte Carlo SE (3.5%).
    - **Fallbacks, named now, so none is chosen after a look:**
      - **Check 1 fails:** every d^c_w also has the failing model's mean weekly d^c over its paths subtracted (Juno's option b, on top of the blocks); if both models fail, the one with the larger |mean t|. Checks 1 to 3 then run again on 1,000 fresh paths per model, seeded from SHA-256("VH07|null2|G|p") and ("VH07|null2|I|p"). If they still fail, VH-07 can at most be INCONCLUSIVE.
      - **Check 2 or 3 fails high:** B steps down from ewc_df(W) to 16, then 11, then 8. The first B at which both models pass checks 2 and 3 is used for every EWC interval and p in the study. If none does, VH-07 can at most be INCONCLUSIVE.
      - **Size below 3.6%** (the test is too cautious; my scratch paths gave 2% to 3%): nothing is loosened. Juno checks the null code for a bug; if there is none, the test stands and its size is reported. A larger B would fit the synthetic null, and if the market data carries more dependence than the model, it would make the real test too lax.
    - **Reported:** each check's numbers, the share of entries removed on the null paths, and the raw d's mean t beside d^c's.
  - **3. e's kill is aligned with PROTOCOL (P3-1).**
    - **FAIL (kill), at 10 bps,** when either holds: mean d^c ≤ 0; or mean e ≤ 0, the pause did no better than not pausing. This replaces "e's interval lies wholly below 0", which was laxer than PROTOCOL §1 ("mean ≤ 0, or the interval is entirely below 0") with no reason given. An interval wholly below 0 has a mean below 0, so it is still covered. The change only moves INCONCLUSIVE to FAIL; both build nothing.
    - **The runner implements "Pass and kill" itself,** not through `velocity.studies.stats.verdict`, with a test for each branch: PASS; FAIL on d^c; FAIL on e; PASS at 10 bps only (INCONCLUSIVE); and INCONCLUSIVE otherwise.
  - **4. The deflated Sharpe ratio is pinned (P3-2).**
    - The weekly Sharpe ratio of d^c is mean / (se × √W), with se the `se` field of `ewc_test` on the weekly d^c, at the B in use. It is not backed out of the interval's width with 1.96, which overstates se by about 6% at 22 df.
    - DSR ≥ 0.95 is required under both choices of V that S08-P07 §1 uses: the null V, 1 / (W − 1); and the empirical V, the spread of the effective weekly Sharpe ratios of every registered trial with a verdict-period number, as `scripts/run_overfit_checks.py` computes it, VH-07's three included. N is the trial count of the day (16 once VH-07 has run).
    - "About |ρ| ≥ 0.43" under "N and power" is the correlation for 80% power at that bar: (3.41 + 0.84) / √98.
  - **5. Power is restated (P3-3; INFERRED).** This replaces the "For PASS" figure.
    - The verdict test is a t with 22 df, so 80% power needs |ρ| ≥ (2.074 + 0.858) / √98 ≈ 0.30, not 0.28 (which used 1.96 + 0.84).
    - With d centred, P2-1's lean no longer adds to this (it would have raised it to about 0.33).
    - Two things lower power further, unquantified: the pause adds about 4 weeks of dependence, so the effective n is below 98; and PASS needs d^c and e at 10 and 20 bps together.
    - The conclusion stands, more strongly: only a large timing effect is detectable.
    - **Removal shares.** The registered figures came from scratch code of the registering session, which no longer exists. Juno's re-implementation reproduces them, and its figures stand beside them: the primary removes 13.1%, 18.5% and 23.3% of entries at p = 0.55, 0.65 and 0.75 (registered: 14%, 19%, 23%); N = 2 removes 25.9% to 37.4%; K = 10 removes 10.8% to 19.0%. The committed null code (item 2) reports the shares on its paths.
  - **6. The book mechanics are pinned (P3-4).**
    - **Pick:** a free slot picks from that week's tradable signals that the book neither holds nor has picked at this close. So slot 2 never draws the stock slot 1 picked at the same close, and the security-id order is never tied.
    - **"The next close"** (:45) is the next signal close: the next week's last close.
    - **Hash encodings:** each text is UTF-8, its fields joined by "|" with no spaces; b is the book number in decimal without padding (0 to 999); j is 1 or 2; the signal date is YYYY-MM-DD; <draw> runs from 0 to 999; m (item 1) from 0 to 199. "Read as an integer" is `int(hexdigest, 16)`: the 32-byte digest as an unsigned big-endian integer.
    - **R's draws** (the descriptive percentile): draw <draw> of book b removes `random.Random(seed).sample(range(n_b), k_b)`, indices into the book's C entries in entry-session order with slot 1 before slot 2, with seed = SHA-256("VH07|b|rr|<draw>") read as an integer. The run records the Python version.
    - **"Its exit falls inside the data"** (:46): the trade's exit session is on or before the last session that had closed at the store's vintage, which is recorded before any data is read. The run counts the signals and the book entries this drops, by period. The verdict run needs a vintage whose last closed session is on or after the exit session of an entry made at the period's last signal close, so the rule drops nothing there.
  - **7. "No other variant" is reworded (P3-5):** no other N, K, sizing, cost rule or book design is run without a new pre-registration, except the descriptive looks under "Other looks, not trials".
  - **8. The 2× reading departs from S08-P07 §5.4 (P3-6).**
    - §5.4's dated entry, population (c), sizes "at the reading's slippage". Here q is fixed at 10 bps for both readings, so the 2× reading re-prices the same trades: it changes the costs, not which trades exist, and the books stay the same. This is a stated departure; "the primary reading of S08-P07 §5.4" (:78) covers the 10 bps reading only.
    - **Also reported (added):** the tradable signals per week (median and range); the signals with q = 0, in total and per week (median and range); and the control's mean net per trade on the q = 0 signals at VH_COMMON's $10,000, beside the same for the tradable signals.
  - **9. Holm gates a secondary (P3-7):** a secondary's PASS also needs its Holm-adjusted two-sided EWC p of d^c at 10 bps below 0.05. A secondary still never passes alone.
  - **10. Commit (P3-8):** the registered text and its first note were committed together in VEL-S08-P12's first commit, before any run. This entry and its new hash are committed together. After the commit, the committed file's SHA-256 is checked against the newest S08-P12 note.
  - Previous SHA-256 `2f82c0f752302ca491648ac60b883f6f9d5adb527408ab831f221adb4a3df035`.
- **2026-11-18, second entry, before any VH-07 outcome, design or verdict (after Juno's round 2, `docs/reviews/S08-P12_REVIEW_ROUND2_2026-11-18.md`: R2-P2-1, R2-P3-1 and R2-P3-2; by 📊 Quinn):** still no loss sequence, book or pause has been computed on market data, and no runner or null code exists. This entry is made over the file as amended by the first entry, SHA-256 `793be1d4a8ded6f92b95447fdccba1b68f96a61b79f677adb7d93c423282251e`.
  - **What changes:** check 1 of the null guard and its fallback (first entry, item 2: :217 and :221); the pairing rule (item 1: :188); one sentence of the first entry's opening line (:184), corrected here.
  - **Unchanged:** everything else as amended, including checks 2 and 3 and the B step-down, the PASS and kill bars, M = 200, the null models and their seeds, and the trial budget (3 trials, 14 left).
  - **Why a change is allowed now.** The first entry put the rule at :86 in force: only a bug fix or a change in the stricter direction. The two rule changes are bug fixes found in review, made before any design or verdict number exists:
    - check 1 as pinned fails on a residual that points the safe way, and its fallback can move d^c toward the pause;
    - the pairing order misses its own aim (the most shared sessions) for 2 of the 25 phase pairs.

    Making check 1 one-sided removes a cap. It loosens no bound on a false PASS: check 3 bounds that directly, and the fallback can now only move d^c against the pause.
  - **1. Check 1 is one-sided (R2-P2-1).**
    - **Why.** Juno resampled the cascade as pinned (INFERRED):
      - check 1 failed in 29% of path sets, mostly on G's residual of −0.040 in t, which points against the pause;
      - the fallback then subtracted that negative lean from every d^c, so model I's d^c and the real one moved toward the pause by about 0.1 in t;
      - about 1 path set in 5 capped VH-07 at INCONCLUSIVE before any data.
    - **Check 1 now reads** (replaces :217): **centring:** on each model, the mean EWC t of d^c over its 1,000 paths is at most +2 Monte Carlo SE (SE = that model's sd of t / √1,000). It fails only on a lean toward the pause.
    - **A mean below −2 Monte Carlo SE** is a residual lean against the pause: lost power, not a failure, as item 2 already treats a size below 3.6%. Nothing is loosened for it; it is reported.
    - On Juno's pooled paths the one-sided check fails in 1.7% of path sets (Juno's figure, INFERRED).
  - **2. The fallback subtracts only a lean toward the pause (R2-P2-1).** It replaces "Check 1 fails" (:221).
    - **The lean of a model:** the mean over its 1,000 paths of each path's mean weekly d^c, primary, 10 bps, in dollars per book per week.
    - **L** is the largest of 0 and the leans of the models that failed check 1. When both fail, it is the larger lean, so neither model is left leaning toward the pause.
    - **L is subtracted from every d^c_w,** real and null, as at :221. Every d^c moves against the pause or stays put; none moves toward it.
    - **Then checks 1 to 3 run again** on 1,000 fresh paths per model, seeded from SHA-256("VH07|null2|G|p") and ("VH07|null2|I|p"), with L subtracted on those paths too and check 1 as in item 1. If they still fail, VH-07 can at most be INCONCLUSIVE, as before. There is no second subtraction.
    - **Expected effect (INFERRED, normal approximation to the mean t):** a cap through check 1 now needs two things:
      - a round-1 failure: at most about 4.5% over two centred models, and 1.7% on Juno's paths;
      - then a fresh mean t above +2 Monte Carlo SE after L is removed: about 4 SE above its true mean for the model that set L, and at most its own 2.3% for the other.

      That is well under 1% of path sets (about 0.1% at most), against about 20% as pinned. Juno's round 3 can check it on the pooled paths.
  - **3. Reported (R2-P2-1, Juno's fix 4),** whatever check 1 gives:
    - both models' mean t of d^c, with its Monte Carlo SE;
    - L, if the fallback ran, in dollars per book per week and in t on each model;
    - a residual lean against the pause, beside the verdict, in t, as lost power.
  - **4. The pairing rule (R2-P3-1).** It replaces the pairing sentence of item 1 (:188), from "Going through slot 1's trades" to "(… ties go to the earlier entry)".
    - **The rule:** list every pair of a slot-1 trade and a slot-2 trade whose holds share at least one session (a hold runs from the entry session to the session before the exit, as before). Take them in order of shared sessions, most first; ties go to the earlier slot-1 entry, then the earlier slot-2 entry. A listed pair is formed when neither of its trades is already in a pair. Trades left over stay single.
    - **Why.** Going through slot 1 in entry order locks every pair at 5 shared sessions when slot 2 first enters 3 weeks after slot 1 ((u1, u2) = (0, 3) or (1, 4), about 8% of books). Pairing each slot-1 trade with the slot-2 trade before it shares 10. Juno measured no effect (+$0.03 ± $0.47 per locked book, against a raw −$2.60), so this serves the blocks' stated aim, not a measured lean.
    - **Unchanged:** the blocks depend only on the schedule, never on results, so item 1's argument (E[d^c] = 0 with exchangeable blocks) still holds; the shuffle's list order stays pairs in order of their slot-1 entry, then single slot-1 trades, then single slot-2 trades.
    - The runner's tests include the (0, 3) schedule (Juno's runner-check list).
  - **5. One sentence corrected (R2-P3-2).** In the first entry's opening line (:184), "the kill bar changes only as item 3 says" should read "as items 1 and 3 say": item 1 also puts d^c in place of d in the kill line. That line stays as written; this note is the correction.
  - **6. Commit:** this entry and its new hash, in a new S08-P12 note, are committed together. After the commit, the committed file's SHA-256 is checked against the newest S08-P12 note (the first entry's item 10). Juno checks this diff in a round 3 before the design run.
  - Previous SHA-256 `793be1d4a8ded6f92b95447fdccba1b68f96a61b79f677adb7d93c423282251e`.
- **2026-12-04, third entry, before any VH-07 outcome, design or verdict (whether VH-07 adopts VH05_PREREG Changes #8's two rules: the S08-P12 task; Juno's round 9, `docs/reviews/S08-P06_REVIEW_ROUND9_2026-12-03.md` §7, R9-3 and R9-4; by 📊 Quinn):** no VH-07 design, verdict or null-guard report exists, in `docs/studies` or in the repo's history, and no loss sequence, book or pause has been computed on market data. The one design run tried (local, 2026-12-03, vintage 2026-12-01) stopped at the refusal check before any outcome and wrote nothing (S08-P12 note, 2026-12-03). This entry read no store: the real inputs it rests on are the counts in `docs/research/BROAD_REFUSALS_CONFIRMED_2026-12-03.md`. It is made over the file as amended by the second entry, SHA-256 `9daef03e854638ec2eb8b035c54b2547533d6079693e1b435f694f8187adc71c`.
  - **Unchanged:** the hypothesis, the arms, N and K, the books, the sizing, the costs, the unit, the periods, the null guard, the PASS and kill bars, the trial budget (3 trials, 14 left), and presence as :136 states it.
  - **The question.** `scripts/run_vh07.py` has applied VH-05's refusal stop (`run_vh05.check_refusals`: the cap and the 10-in-a-row stop, VH05_PREREG Changes #5 and #6) since its build, though :136 names only VH-05's presence rule. This entry writes the stop down. VH05_PREREG's eighth entry (2026-12-03; Juno's round 9, PASS WITH FIXES; merged) changed it for VH-05 in two ways and left VH-07 on the old reading until VH-07 decides here:
    1. **Two caps, by what a refused stock can touch.** The stocks with no bar read at the vintage keep the fifth entry's cap: 1% of the universe file for each 30 days from 2026-10-12. The stocks with an OK bar read at the vintage, refused after their newest pull with bars, get their own: 4% for each 30 days from 2026-11-13.
    2. **R8-1: the answers known at run time.** The stop also reads every answer known when the run is made, on the run's UTC date, against each stock's newest pull with bars read at the vintage. It only stops: it feeds no number.

    VH-07 reads one cap over every confirmed refusal, on the answers known at its vintage only.
  - **The decision: VH-07 adopts both rules, as VH-05's code reads them.** `run_vh07.py` gives `check_refusals` the universe stocks with an OK bar read, then runs the same stop on the answers known at run time. VH-07 has no knob of its own here: the caps, their starts, the confirmation, the supersession, the 10-in-a-row stop and their knobs are VH-05's, in `scripts/run_vh05.py`, pinned at `c84f405c4f551531b227008fea7a9af2b35ade56daf441824149417bc3d5b478`.
  - **Why.**
    - **What a refusal touches in VH-07** (PROVEN from `run_vh07.py`). The confirmed refusals feed the stop and presence only, and presence leaves out only the refused stocks with no bar read. A refused stock with bars keeps every bar, signal and trade. VH-07 has no reach, cut or stale guard: its verdict window ends with the exit of 2026-10-26, before the rebuild's pulls (2026-11-13 to 11-16). So a refusal of a stock with bars moves no VH-07 number; only the stop reads it.
    - **The single cap would likely stop VH-07 on those refusals** (INFERRED; VH05_PREREG's seventh entry, its model). The 116 without a bar use up the cap's allowance until 2026-12-15. That leaves room for 1 refused stock with bars on 2026-12-15, 4 on 2026-12-17 and 43 on 2027-01-07. A pass over every stock at the rebuild's rate (1.7 to 1.9% of the file ended for each 30 days) would add about 110 by mid-December. VH-05's later runs need bars newer than the rebuild's, and only a pass that asks the stocks with bars brings them. If such a pass fell between VH-07's design and verdict runs, the verdict would stop for good. Any change then would be chosen with a design report in hand (Juno's R9-4).
    - **The cap still bounds the refusals that move a VH-07 number.** The stocks with no bar read, the only ones that change presence's denominator, keep the registered 1%.
    - **R8-1 only adds a stop.** Without it, a vintage inside a loader pass reads only the refusals confirmed by then. In Juno's arithmetic, about 81 of the 116 were confirmed at 2026-11-29 18:45 UTC, against that day's cap of 87.
    - **One store, one reading.** VH-05 and VH-07 read the same `broad.duckdb` and its `pull_log`. Under the old reading a store VH-05 accepts could stop VH-07, on refusals that move no VH-07 number.
    - **Not fitted to a count.** VH05_PREREG fixed the second cap while its count was 0. As far as the repo records, no pass has asked a stock with bars since the rebuild: the three later passes ran `--skip-loaded`. On the answers known now (116 without a bar, 0 with bars), both readings give the same answer at every date: the 116 stop every VH-07 run before 2026-12-15 (UTC), and pass from that date (cap 117). So this choice changes nothing for the counts known now.
  - **Allowed under :86?** Since the first entry, a change must be "a bug fix or a change in the stricter direction".
    - **R8-1** is in the stricter direction: it adds a stop and changes no number.
    - **The two caps are not stricter for the stocks with bars.** Their bound moves from what the single cap leaves after the stocks without a bar (1 to 43 stocks from 2026-12-15 to 2027-01-07) to the second cap (234 to 402). The stocks without a bar keep the registered cap. The single cap was tighter for them only while stocks with bars were refused too; on the store as it stands, that is at most the 17 stocks that answer empty (INFERRED).
    - **I count the two caps as a bug fix.** The single cap is read over contracts that IBKR ends at about four times the delisting rate the cap was built on (VH05_PREREG #8, "Why 4%"). So it flags the base rate as a fault, and it would end VH-07 on a data check that moves no VH-07 number, not on evidence. VH05_PREREG #8 fixed the same defect for VH-05, and Juno reviewed it. The fix comes before any VH-07 number. It changes none of them, nor N, K, the books, the costs or the bars that :86 protects.
    - **Juno rules on this reading.** If she finds the two caps not allowed under :86, the fallback is named now: VH-07 adopts R8-1 only and keeps the single cap. Its design and verdict runs then both come before the next pass over every stock, or wait until the single cap covers that pass's refusals. The fallback needs a further dated entry and its code, both before the design run.
  - **What it gives up (INFERRED).** A fault could refuse live stocks with bars, scattered, on two passes a day apart. While their count stays within the second cap, it no longer stops VH-07. In VH-07 those stocks keep their bars, so no number moves; only the fault signal is weaker. VH05_PREREG #8 puts that room at about 140 stocks if passes over every stock ran on 2026-12-16 and 12-17, and about 430 by 2027-02-28. A fault that hits an exchange, a type of stock or a span of the pull order still makes 10 in a row, and the run stops.
  - **Juno's R9-3, for VH-07.**
    - a. Under the run-time reading, a refusal confirmed after a vintage counts against that vintage for good, even when a later pull with bars supersedes it. Once a pass confirms a fault, every earlier vintage stops. VH-07 then runs at a later vintage: any vintage whose last closed session is on or after 2026-10-26 serves (first entry, item 6).
    - b. Run only from the live store, never from a copy made during a loader pass. A copy's "answers known now" end where the copy was made.
    - c. The second cap's margin over the rebuild's rate is 2.1 to 2.3 times, not the "2.1 to 2.4" that VH05_PREREG #8 states.
  - **Later changes to `scripts/run_vh05.py`.** VH-07 reads these rules through VH-05's code, so any change there moves VH-07's pin.
    - A change to a rule VH-07 reads needs a VH07_PREREG dated entry before VH-07 uses it. Those rules are presence, the refusal stop and its knobs, and the thin-signal rule.
    - A re-pin that changes none of them needs Juno's check, like the re-pins with VH05_PREREG #7 and #8.
    - Either way, VH-07's design and verdict runs come under one set of pins.
  - **Order of work (R9-4).** This entry comes before VH-07's design run, not only before its verdict.
    - It is committed with its code on `wip/S08-P12-c26`, and merged into `main` only after Juno's review.
    - Until then, no VH-07 run on real bars, design or verdict. `main`'s runner reads the old way and pins the second entry's text, so a design report from it could not serve the verdict.
    - The 116 stop every VH-07 run before 2026-12-15 under either reading, so the review costs no run before then.
  - **Code** (PROVEN by its tests).
    - `run_vh07.py` gives `check_refusals` the stocks with an OK bar read, then runs the same stop on the answers known at run time, and the report adds a line for it.
    - `PREREG_SHA256` moves to this text.
    - `scripts/run_vh05.py` and VH-07's pin of it (`c84f405c…`) do not change.
  - Previous SHA-256 `9daef03e854638ec2eb8b035c54b2547533d6079693e1b435f694f8187adc71c`.
