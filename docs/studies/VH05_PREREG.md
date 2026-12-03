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

- **2026-11-04, before any VH-05 outcome was computed (clarifications while building `velocity/studies/vh05.py`; by 📊 Quinn's package, built by 🔧 Kai):** the hypothesis, controls, pass/kill bars and trial budget are unchanged. The code does this where the text was silent:
  - **Interval:** 95% moving blocks of 4 consecutive weekly runs (`week_bootstrap(block=4)`, as in VH_COMMON, 2026-10-14), not single-run resampling: a 20-session hold spans about four weekly runs.
  - **Looks:** the interval rules (PASS; FAIL on mean d <= 0) are read only at 26 and 52 matured v2.3+ runs, on the first 26 or 52. Between looks only the monitor can decide. A verdict once reached stands. At 52, INCONCLUSIVE stays INCONCLUSIVE.
  - **2x slippage:** PASS needs the 20 bps series to pass too (its own interval and its own monitor); FAIL needs no 2x condition. Passing at 10 bps but not at 2x is INCONCLUSIVE.
  - **Cells:** decile, quintile and tercile cuts are quantiles of the eligible stocks on the signal day; an edge value goes to the upper bin. Picks need not be eligible (only controls must be).
  - **Fallback:** neighbouring momentum quintiles join one at a time by distance, lower first, until the pool holds 5; then 5 are drawn from the whole pool. Decile and tercile are never widened. Fewer than 5 in the widest cell: all are used; none: the pick is dropped and listed.
  - **d per run:** mean over picks of (pick net minus the mean net of its own controls). Seed: SHA-256 of "run|ticker".
  - **Signal session:** the last session closed by 23:59 Vancouver on the run date. If that session is not in the data, the run is unmeasured; it never falls back to an older close.
  - **Holm:** a family of 3, with the industry-matched analysis entered as p = 1 (not run) until industry data is loaded.
- **2026-11-04 (second entry), before any VH-05 outcome was computed (design changes after Juno's S08-P06 round-1 review, `docs/reviews/S08-P06_REVIEW_2026-11-04.md`; by 📊 Quinn):** no d has been computed on real bars; the only inputs seen are the 7 runs' picks and known times. The hypothesis, the matched controls, the 10 bps cost, the unit, the 26-run minimum, the kill bar and the trial budget are unchanged.
  - **Corrections to the entry above.**
    - It was made over the registered body, SHA-256 `a4a8882b8f8589c37a4fab2faacffb2e44c9f5895c656f43fcedefa5dbacc40f`, and did not say so.
    - It called itself clarifications "where the text was silent". The moving blocks of 4 runs changed the registered whole-run resampling: a change, not a clarification. Both are replaced below.
    - "At 52, INCONCLUSIVE stays INCONCLUSIVE" contradicted its code, where the monitor could still decide after 52 runs. The study now ends at 52 (below).
    - Its "Signal session" bullet is replaced by the entry timing below.
  - **Entry timing (review F1, F3): PROTOCOL §2 governs.**
    - A run feeds the first close at or after its known time (`history.first_decision`), never the close before it. The trade buys at the next open. This is the close at which the engine could first act on the run.
    - The code refuses any run whose entry open is not after its known time.
    - For a run known at 23:59 PT on Sunday: Monday's close, bought at Tuesday's open. That is one session later than the entry above, which also bought before the run existed whenever a stated known time fell inside a session.
  - **Known time (F8):**
    - every row of `VH05_RUNS.csv` states its known time with its UTC offset, and a blank one is refused, so the time never depends on a machine's tz database;
    - 23:59 Vancouver on the run date stays the default; a real arrival time may be stated instead and then governs, as the body allows.
  - **Interval and looks (F2): an EWC t test, with the level split between the two looks.**
    - **The test:** the mean of d with the equal-weighted cosine long-run variance, read against t with B degrees of freedom, B = round(0.4 n^(2/3)): 4 at 26 runs, 6 at 52 (Lazarus, Lewis, Stock and Watson 2018; `velocity.studies.stats.ewc_test`). It is exact for independent normal d, and it allows for the overlap of 20-session holds.
    - **Why:** in Juno's simulation the percentile block bootstrap of 26 runs passed 10.5 to 15.8% of null paths.
    - **PASS at a look:** the one-sided p of "mean d ≤ 0" is below 0.002 at the 26-run look and below 0.020 at the 52-run look, on d and on d_2x. That is, the lower bound of the one-sided 99.8% (then 98%) interval is above 0. The two levels sum to 0.022, below 0.025 (O'Brien-Fleming shape: little is spent at 26, where about 6 independent holds exist).
    - **FAIL at a look:** mean d ≤ 0, as before.
    - **What is shown:** the 95% interval in reports is the EWC two-sided interval, descriptive only.
  - **Monitor:**
    - **Harm** is unchanged: every matured run, FAIL when it crosses (the kill bar).
    - **Benefit** reads only runs whose holds do not overlap: the first run, then each run whose entry is on or after the exit of the last run read (about every fourth). Its anytime-valid bound assumes independent values. Read on every run, it gave a false PASS in 1.9% (4-run overlap) and 3.2% (5-run overlap) of null paths at sd 0.08; read on non-overlapping runs, in none (`scripts/vh05_null_sim.py`). As built, it can cross only for very large effects: 10 read runs at the +0.30 clip, so not before run 37.
    - **Each side is read on its own:** the resource's verdict shows BENEFIT once that side has crossed, which would hide a later harm crossing (F9).
  - **2x slippage (F2):**
    - **The old check tested nothing:** with both arms at 20 bps, the slippage nearly cancels in d (|d_2x − d| ≈ 1e-4 in Juno's recompute).
    - **The new check:** d_2x charges the picks 20 bps a side against their controls at 10 bps. So the edge must also pay one more round of slippage on the trades Velocity would place: about 0.2 percentage points per hold.
    - **Effect:** this can only make PASS harder.
  - **The study ends at 52 matured v2.3+ runs (F5).**
    - The walk reads the first 52, and INCONCLUSIVE at 52 is final.
    - Runs after 52 decide nothing, monitors included. Going on needs a new pre-registration.
    - The secondaries read the same window.
  - **Secondaries (F4):**
    - **H = 5** keeps a two-sided p, from the same EWC test (replacing the shifted-null bootstrap p).
    - **H = 60** is reported as a mean and a count only, with no p and no interval. Its holds span about 12 weekly runs, so 52 runs hold about 4 independent ones; the EWC p was below 0.05 in 13.4% of null paths there.
    - **Holm:** a family of 3, with H = 60 and the industry-matched analysis each at p = 1.
  - **Sample rules the entry above left out (F5), as built:**
    - a pick is left out of d at a horizon when it has no return of its own, or when none of its controls has one, and it is listed (`no_result`);
    - a control without a return is dropped from its pick's mean, so that mean can rest on 1 of 5;
    - a pick is dropped and listed (`unmatched`) when its features are undefined (fewer than 61 bars), or when its ticker matches several ids;
    - the secondaries read every matured run in the window, not the decision's sample;
    - a stock with a missing bar enters later as well as exits later (`panel.forward`).
  - **Counts (F6):**
    - a run is pending only while its signal or its H = 20 exit session lies beyond the panel's last session;
    - a hole at the signal session, or a signal before the panel starts, makes the run unmeasured.
  - **Reports (F9):**
    - every evidence line carries the survivorship, price-only, split-basis and volume caveats;
    - a verdict, once reached, is frozen. The runner (not built yet) writes a dated report with the panel's vintage and the git commit, and refuses to recompute a decided study. A later vintage that changes past d is a new dated report, never a new verdict.
  - **Simulated rates of the whole rule** (`scripts/vh05_null_sim.py`, which calls the shipped `vh05._decide`; 20,000 paths each, simulation sd 0.0011; sd of d INFERRED at 0.03 to 0.08):
    - **False PASS under a true mean d of 0, 2x check not counted (gap 0):**
      - independent d: 0.023, 0.022 and 0.021 at sd 0.03, 0.05 and 0.08;
      - 4-run overlap (the design's): 0.027, 0.024 and 0.026;
      - 5-run overlap: 0.027, 0.028 and 0.026;
      - fat tails (t3): 0.024.
    - **With the 2x check as built** (gap 0.002): 0.015 to 0.022 under the 4-run overlap.
    - **No false PASS came through the monitor.**
    - **Not covered:** strongly left-skewed d (a stress case) gave 0.049 (0.032 with the 2x check), so the level is not guaranteed for skewed d.
  - **Power (disclosure; INFERRED from the same models: 4-run overlap, 2x check as built):**

    | sd of d | true mean d per hold | P(PASS by 52) | P(killed) |
    |---|---|---|---|
    | 0.03 | +0.01 | 0.13 | 0.23 |
    | 0.03 | +0.02 | 0.44 | 0.04 |
    | 0.03 | +0.03 | 0.80 | 0.005 |
    | 0.05 | +0.02 | 0.19 | 0.18 |
    | 0.05 | +0.03 | 0.40 | 0.07 |

    So at 52 runs VH-05 can find only a large selection edge. A real edge of 0.01 per hold passes in 7 to 13% of paths and is killed in 23 to 37%, mostly by the mean d ≤ 0 rule at 26 runs. Unless the edge is large, the likely results are FAIL or INCONCLUSIVE.
  - Previous SHA-256 `cda6fa4ed14002b31fae2a93f6b24ea074d5e7f77f190f929cc47b9044c3c6e4`.
- **2026-11-16 (third entry), before any VH-05 outcome was computed (the runner's sample-timing rules and the freeze of measured runs, after Juno's runner reviews: `docs/reviews/S08-P06_RUNNER_REVIEW_2026-11-15.md` F1, F2 and R2-1, and `docs/reviews/S08-P06_RUNNER_REVIEW_ROUND3_2026-11-15.md` R3-1 and R3-2; by 📊 Quinn):** no d has been computed on real bars. `scripts/run_vh05.py` has run only on synthetic stores; the only real inputs seen are the picks and known times in `VH05_RUNS.csv`. The hypothesis, the matched controls, the costs, the unit, the EWC test, the looks and their levels, the monitors, the kill bar, the 52-run end, the trial budget and `velocity/studies/vh05.py` are unchanged.
  - **Why this entry.** The entry above makes a run pending while its signal or exit "lies beyond the panel's last session". The broad store is loaded one stock at a time, each up to its own fetch time (`scripts/load_history.py`), so the panel has no single last session, and the runner chooses each run's panel. Those choices decide which runs enter the first 26 and when: they are sample rules (PROTOCOL §1). Without them a run could be measured on the stocks that happened to load late (F1), wait for good behind stocks that stopped trading (R2-1), or be measured on the few stocks re-pulled after its signal (R3-1).
  - **The panel is the broad universe file.**
    - The runner reads only the stocks of `docs/research/BROAD_UNIVERSE_2026-10-12.csv` (S08-P08), one id per IBKR contract (`vh._ids`), at a stated vintage. Any other id in the store is never a control, fills no gap in a count and holds no run back.
    - A pick that is not in the file is recorded only with an explicit flag, and is then listed as left out. On 2026-11-16 all 63 picks are in the file.
  - **Presence.** No report is written unless at least 99% of the universe file's stocks have an OK bar known at the vintage; below that the store is half-loaded.
  - **Each run's stocks.** The universe stocks with a bar on or before its signal session, less those that stopped trading before it: their last bar is before the signal session, and a pull made after that session's close returned no later bar.
  - **Reach.** A stock reaches the later of its last bar and the last session that closed before its newest pull.
    - A pull stores every bar again, so a pull that returned no later bar shows that the stock had not traded since. It counts as reaching those sessions ("ended").
    - A stock last pulled before its run's signal session closed is "stale". It is unknown from then on, not ended, and it reaches no session at or after the signal.
  - **Each run's cut.** The latest session that at least 99% of the run's stocks reach (the ceil(0.99 n)-th latest reach).
    - `vh05` measures the run on the panel up to its cut, so the run is pending while its signal or its H = 20 exit lies after the cut (the entry above, "Counts").
    - With over 1% of its stocks stale, the cut falls before the signal, and the run waits.
    - Every report prints each run's cut with the count of its stocks reaching it, and its ended and stale counts.
  - **Signal-session holes.** No report is written while a signal session, from the panel's first session to the store's last, has a bar for fewer than 99% of the stocks trading then (a bar on or before it and one on or after it), or no stock trades then. Re-pull, then report. A smaller hole is measured as `vh05` measures it.
  - **Runs in order.** The decision (the monitors and the looks) reads the v2.3+ runs in run order, only up to the first one still pending.
    - A later run measured on its own cut is "held": it counts as pending, and its H = 20 numbers are set aside until every run before it is measured or unmeasured for good.
    - Why: with one panel end, a later run could never mature before an earlier one. With a cut per run it can, and it would then enter the sequence ahead of runs already read.
    - A held run keeps its H = 5 and H = 60 numbers for the secondaries, which are descriptive.
  - **Measured runs are frozen (F2).**
    - A recorded report is one written under `docs/studies` from a clean tree, then committed.
    - A run's status, once it is measured or unmeasured for good, and each of its numbers (entry, exit, picks used, d and d at 2x at H = 20, d at H = 5 and at H = 60), once it exists, are frozen at the first recorded report that shows them. That report's `vh05-runs v1` block holds them at full precision.
    - Every later report reads the decision and the secondaries from the frozen numbers, and adds runs only at the end of the sequence. It may show a later vintage's numbers beside them, with the change, descriptive only.
    - So each look and each monitor value is read once, on numbers that no later vintage moves. A verdict reached on them stands (the entry above, "Reports").
    - **Not built yet.** The runner does not carry frozen numbers forward. Until it does, reviewed and with a new pin, it refuses a second recorded report. A dry run elsewhere records nothing and is not affected.
  - **Known limits, still open (Juno's round 3):**
    - A pull made minutes after a close, answered before IBKR had that session's bar, credits the session to a stock that traded on it (R3-4). The effect lies within the 1% margin, and the next pull corrects it.
    - A stock IBKR no longer knows (R3-3) gets no bar in a fresh rebuild, which lowers presence. In a kept store it gets no new pull, so it looks stale for good: it counts against the 1% margin of every run whose exit lies after its last successful pull. Enough such stocks hold those runs back and, by the order rule, every run after them. Each report shows those runs as pending, with their cut cells, so the study stops visibly. A remedy that changes which stocks count needs its own dated entry before any d.
  - Previous SHA-256 `9a8ae1829f83d3a89a9646782a34e7acb9ca4cb0c6b3eda2a8cba201d53748c4`.
- **2026-11-16 (fourth entry), before any VH-05 outcome was computed (IBKR's refusals and held runs, after Juno's round 4, `docs/reviews/S08-P06_RUNNER_REVIEW_ROUND4_2026-11-16.md` R4-1 and R4-2, and round 3's R3-3; by 📊 Quinn):** no d has been computed on real bars. `scripts/run_vh05.py` has run only on synthetic stores; the only real inputs seen are the picks and known times in `VH05_RUNS.csv`. The hypothesis, the matched controls, the costs, the unit, the EWC test, the looks and their levels, the monitors, the kill bar, the 52-run end, the trial budget, `velocity/studies/vh05.py` and every rule of the entry above that this entry does not name are unchanged.
  - **Why this entry.** The entry above names a known limit: a stock IBKR no longer knows gets no new pull, so in a kept store it is stale for good.
    - Juno's round 4 (R4-1) estimates when it binds (INFERRED): at about 0.4% of listings a month, such stocks fill a run's 1% margin (54 of 5,495) about 2.5 months after the rebuild that started on 2026-11-13. Run 26 (2027-02-28) would then wait for good, and by the order rule so would every run after it, so the first look would never be read.
    - In a fresh rebuild the same stocks get no bar at all and lower presence (R3-3).
    - The entry above says that a remedy that changes which stocks count needs its own dated entry before any d. This is that entry.
  - **The record.** `scripts/load_history.py` stores each pull that stored no bar in the price store's append-only `pull_log` table (`velocity/data/store.py`), with the time its answer came back:
    - `unknown_contract`: IBKR could not qualify the conId;
    - `empty`: the history request returned no bars, after the loader's one retry.
    - The runner reads only the answers known at the vintage. A store made before the table holds no answers, and every rule then reads as in the entry above.
  - **A confirmed refusal.** IBKR refused the stock on two pulls at least one day apart, both after its newest pull with bars (any two, for a stock with no bar read). A pull with bars after a refusal supersedes it.
    - One refusal is not enough. ib_async ends a request with an empty answer on any request error, so a single refusal need not mean that IBKR no longer knows the contract (INFERRED from ib_async's error handling; what IBKR answers for a dead conId is UNVERIFIED).
  - **Reach.** A confirmed refusal counts as a pull that returned no later bar, made at the time of the stock's newest refusal. The stock reaches the later of its reach under the entry above and the last session that closed before that refusal.
    - So a confirmed refusal made after a run's signal session closed shows what such a pull shows. A stock with no bar on or after the signal had stopped trading before it, so it is not one of the run's stocks. A stock with later bars ended at its last bar, so it counts as reaching the run's cut ("ended").
    - A confirmed refusal made before the signal's close says nothing about that run. The stock stays stale for it until a later pull or refusal.
  - **Empty answers are recorded, never counted.** An empty answer, even repeated, never counts as a pull.
    - Live contracts give empty answers too. The loader retries each once and pauses after three in a row, for pacing, and the 2026-11-13 rebuild met IBKR's Error 162 in bursts (`SESSION_HANDOFF.md`, 2026-11-15).
    - So a stock with only empty answers since its newest pull with bars stays stale.
    - This is narrower than the fix R4-1 proposed, which counted empty answers too. It fails closed.
  - **Presence.** The denominator leaves out the universe stocks that have no OK bar known at the vintage and a confirmed refusal: no pull can add them. A stock with bars stays in it.
  - **What each report shows.**
    - Each cut cell adds how many of its ended stocks reach the cut only by a refusal ("N of them refused").
    - The data lines give the stocks left out of presence, the confirmed refusals among stocks with bars, the stocks refused but not yet confirmed, and the stocks with an empty answer.
  - **Held runs (R4-2).** A held run shows no H = 20 exit and no picks used, as it already shows no d at H = 20.
    - They are set aside together, so they are frozen together, at the first recorded report that shows the run measured.
    - Its entry, and its d at H = 5 and at H = 60, stay as the entry above says.
  - **Known limits (INFERRED unless marked).**
    - A stock that traded after its newest pull with bars and then became unknown to IBKR loses those sessions for good: it counts as having ended at its last stored bar. A pick or a control with no exit bar is then left out, under the sample rules of the second entry (F5), for picks and controls alike: the survivorship caveat at work. Re-pulling the store at least weekly keeps the lost span under a week.
    - A conId that IBKR retires while the company trades on under another one (a new listing after a merger, a re-domicile) counts as ended in the same way.
    - A fault that refuses live contracts on two pulls a day apart would count them as ended. The report's refusal counts would show it, as a jump.
    - A delisted stock that IBKR still qualifies but answers with no bars stays stale for good, as in the entry above (UNVERIFIED: how often IBKR answers so). The report counts it among the empty answers.
  - **Knob:** the confirmation gap is 1 day (`CONFIRM` in `scripts/run_vh05.py`; owner Quinn; changed only by a later dated entry).
  - Previous SHA-256 `3fb388dcfa67e64610e5d92bbf5530e8fa8c381992a06aea1185babc89e19eb0`.
- **2026-11-16 (fifth entry), before any VH-05 outcome was computed (a refusal fault that repeats, and later answers, after Juno's round 5, `docs/reviews/S08-P06_RUNNER_REVIEW_ROUND5_2026-11-16.md` R5-1 to R5-3; by 📊 Quinn):** no d has been computed on real bars. `scripts/run_vh05.py` has run only on synthetic stores; the only real inputs seen are the picks and known times in `VH05_RUNS.csv`. The hypothesis, the matched controls, the costs, the unit, the EWC test, the looks and their levels, the monitors, the kill bar, the 52-run end, the trial budget, `velocity/studies/vh05.py` and every rule of the entries above that this entry does not name are unchanged.
  - **Why this entry.** The entry above counts a stock IBKR refused on two pulls a day apart as ended, and nothing bounds how many such stocks there may be.
    - ib_async ends a failed request with an empty answer, so a fault in qualifying contracts is stored as a refusal (INFERRED). A fault that hits the same stocks on two passes a day apart, with no pull with bars between, is then credited for every one of them.
    - In Juno's two demo cases that turned off both guards that keep a run off a thin panel. The half-loaded-store guard passed at "30 of … 300 … (100.0% of 30)", and the stale guard let run 2026-12-06 be measured on "2027-01-15 (30 of 30)", every check reading complete (R3-1's failure).
    - The entry above said the report "would show it, as a jump". One report shows a level, not a jump, and nothing stopped the run.
  - **A refusal fault stops the report.** No report is written while the universe stocks' confirmed refusals known at the vintage, with bars or without, look like a fault rather than delistings:
    - **More than the cap:** 1% of the universe file's stocks for each 30 days from 2026-10-12, the file's date, to the vintage's UTC date, in whole days, rounded down. For 5,495 stocks: 54 at 30 days, 254 on 2027-02-28 (about run 26), 668 at a year.
      - Why that size (INFERRED): S05-P08's population of US common stocks delisted from 2019-01-01 to 2026-09-30 is 2,204 (`SURVIVORSHIP_PREREG.md`), about 24 a month, 0.43% of 5,495. It is a lower bound, since it holds only stocks Tiingo prices; and a stock that moved over the counter may still be qualified. The cap is 2.3 times that rate (round 3 estimated 0.4%).
    - **Or 10 in a row** of the universe file. Its order is the order the loader pulls it (`scripts/broad_rebuild_when_ready.sh`).
      - Delistings are scattered: even at the cap's 12% after a year, 10 in a row by chance has a probability of about 5,495 × 0.12^10 ≈ 3 × 10^-6.
      - A fault that hits an exchange, or a lost connection, comes in a run.
    - A pull with bars or an empty answer supersedes the refusals before it (below), so a re-pull after a fault clears the stop.
    - A cap too low for real delistings stops the study visibly. It never measures a run on the wrong stocks.
  - **A later answer from a qualified contract supersedes earlier refusals (R5-3).**
    - An empty answer means IBKR qualified the conId. Like a pull with bars, it supersedes the refusals before it.
    - So a confirmed refusal needs two refusals at least a day apart, both after the stock's newest pull with bars and after its newest empty answer.
    - An empty answer still never counts as a pull. This can only leave more stocks stale: it fails closed.
  - **Each cut cell shows the stocks a refusal took out of the run's stocks** ("N taken out by refusal"). These are the stocks with a bar on or before the run's signal session that the entry above leaves out because a confirmed refusal after the signal's close shows they had stopped trading before it, and that their pulls alone would leave stale.
  - **"Closed before" is strict (R5-2, a clarification).** A pull or a refusal stamped exactly at a session's close does not count that session, as the code has done since the third entry.
  - **Not done: a loader stop after 10 refusals in a row** (Juno's optional fix). The rebuild resumes with `--skip-loaded`, which pulls only stocks without bars. Once a full pass is done, those are mostly delisted conIds, so they come one after another, and such a stop would halt every restart. The runner reads the universe file's order instead.
  - **Known limits (INFERRED).**
    - A fault that refuses fewer stocks than the cap allows, scattered rather than 10 in a row, on two passes a day apart, is still credited. Each report prints the count of confirmed refusals beside the cap, and each cut cell shows what refusals took out of its run.
    - A restart with `--skip-loaded` pulls only stocks without bars, so a fault during one can only shrink presence's denominator, by at most the cap less the real delistings.
    - Ten adjacent real delistings (a family of related listings) would stop the report until a later dated entry deals with them.
  - **Knobs** (owner Quinn; changed only by a later dated entry): the cap's rate, 1% for each 30 days (`REFUSAL_RATE`, `REFUSAL_DAYS` in `scripts/run_vh05.py`), counted from 2026-10-12 (`REFUSAL_FROM`), and the run of 10 (`REFUSAL_RUN`).
  - Previous SHA-256 `443eadb12651b99dbd03366030dfa03cb62bea09e412d6ab79cf063b7ccdce65`.
- **2026-11-16 (sixth entry), before any VH-05 outcome was computed (the 10-in-a-row stop read inside each exchange and each type of stock, after Juno's round 6, `docs/reviews/S08-P06_RUNNER_REVIEW_ROUND6_2026-11-16.md` R6-1; by 📊 Quinn):** no d has been computed on real bars. `scripts/run_vh05.py` has run only on synthetic stores; the only real inputs seen are the picks and known times in `VH05_RUNS.csv`. The hypothesis, the matched controls, the costs, the unit, the EWC test, the looks and their levels, the monitors, the kill bar, the 52-run end, the trial budget, `velocity/studies/vh05.py` and every rule of the entries above that this entry does not name are unchanged.
  - **Why this entry.** The entry above stops the report at 10 confirmed refusals in a row of the universe file, and says: "A fault that hits an exchange, or a lost connection, comes in a run." For part of the file that is wrong (Juno's R6-1; PROVEN from `docs/research/BROAD_UNIVERSE_2026-10-12.csv`):
    - The file holds NASDAQ first: 3,410 of its 3,412 NASDAQ stocks in one stretch. After them NYSE, AMEX and BATS come mixed, by symbol.
    - The longest stretch of one exchange is 43 for NYSE and 4 for AMEX; of one type (the file's `type` column), 4 for ADRs and 3 for REITs.
    - So a fault confined to AMEX (239 stocks), to ADRs (364) or to REITs (183) never makes 10 in a row of the file. Once the cap reaches the group's size (for REITs on 2027-01-20; Juno's table puts AMEX on 2027-02-20 and ADRs on 2027-04-29), nothing stops it, and the stale guard is off for the stocks it hits, as in R5-1.
    - What would refuse one exchange's or one type's conIds is UNVERIFIED: no such IBKR behaviour is known.
  - **The sentence, corrected.** A fault that hits NASDAQ or NYSE (96% of the file), or every stock pulled over a span of time (a contract-data outage), comes in a run of the file. One confined to a smaller exchange, or to one type of stock, comes in a run only of that exchange's or that type's stocks, read in the file's order. A lost connection (INFERRED; ib_async is not installed in the cloud): a dropped socket stops the loader without writing answers; a Gateway that stays up but answers with errors writes refusals in pull order, a run of the file.
  - **The rule: 10 in a row of the file, or of one exchange's or one type's stocks.** The stop of the entry above at 10 in a row applies also inside each exchange's stocks and inside each type's stocks, each read in the universe file's order.
    - A stock's exchange is its `security_id` before the colon (AMEX, BATS, NASDAQ and NYSE in the file); its type is the file's `type` column (ADR, COMMON, REIT). A universe file without that column, or a stock without a type, stops the report.
    - Every exchange-and-type group of 10 stocks or more, refused whole, then stops the report (PROVEN from the file): AMEX's 226 common stocks make 42 in a row of AMEX's stocks; NASDAQ's 190 ADRs make 190, NYSE's 167 ADRs 48, NYSE's 149 REITs 44 and NASDAQ's 28 REITs 28 in a row of their type's stocks; NYSE's common stocks 37 and NASDAQ's 3,192 in a row of the common stocks. The groups under 10 (AMEX's 7 ADRs and 6 REITs, BATS's 1 stock) cannot make 10 in a row anywhere; the cap bounds them, as it bounds any scattered fault (the known limit of the entry above).
    - The cap, the confirmation, the supersession of refusals and every other rule of the entries above are unchanged.
  - **The chance of a false stop stays small (INFERRED).** The groups of one partition cover the file's 5,495 positions once each, so at the cap's 12% after a year each partition gives about 5,495 × 0.12^10 ≈ 3 × 10^-6, and the three (the file, its exchanges, its types) about 1 × 10^-5.
    - The file's names that look like SPACs, the likeliest to leave together (238 with "ACQ" in IBKR's name, all COMMON), make at most 3 in a row of the file, of any exchange's stocks or of the common stocks (PROVEN from the file).
    - Ten real delistings in a row of one exchange's or one type's stocks stop the report visibly until a later dated entry deals with them, as the entry above says for the file.
  - **What each report shows** (Juno's R6-1 and R6-3 d). The data line on IBKR's answers adds the confirmed refusals by exchange and by type, each as a count of the group's stocks, and the longest stretch of them in a row of the file, of one exchange's stocks and of one type's stocks, with its group and its first and last stock.
  - **Knob:** the partitions read besides the file, by exchange and by type (`PARTS` in `scripts/run_vh05.py`; owner Quinn; changed only by a later dated entry).
  - Previous SHA-256 `a5173429df3be38631a7375e8d46bd5ce417d3eb4f15b668799f7df6a2c3048e`.
- **2026-12-03 (seventh entry), before any VH-05 outcome was computed (IBKR's confirmed refusals above the cap, R7-1's six stocks and R7-1's sentence; after the loader passes of 2026-11-28 and 2026-11-29, `docs/research/BROAD_REFUSALS_CONFIRMED_2026-12-03.md`, and Juno's round 7, `docs/reviews/S08-P06_RUNNER_REVIEW_ROUND7_2026-11-16.md` R7-1; by 📊 Quinn):** no d has been computed on real bars. `scripts/run_vh05.py` has run only on synthetic stores. On the real store a local session ran only the runner's functions that read IBKR's answers without bars (`pull_log`), the times of the newest pulls and the universe file; none reads a price. The real inputs seen are the picks and known times in `VH05_RUNS.csv`, those answers and the counts of stocks with bars. The hypothesis, the matched controls, the costs, the unit, the EWC test, the looks and their levels, the monitors, the kill bar, the 52-run end, the trial budget, `velocity/studies/vh05.py` and every rule of the entries above are unchanged: the cap, the confirmation, the run stop and their knobs included. The only code change is this file's new pin in `scripts/run_vh05.py`.
  - **Why this entry.** The facts (PROVEN; the note above, computed with the runner's own functions):
    - 116 universe stocks carry a confirmed refusal: the rebuild's 110 and 6 of the 23 that answered empty in it. None of the 116 has a bar. The other 17 answered empty again, and none of the 133 stocks without bars returned bars.
    - The fifth entry's cap is 95 on 2026-12-03 and 115 on 2026-12-14. It first reaches 116 on 2026-12-15, when it is 117. Until then the runner writes no report: it fails closed, as the fifth entry meant it to. VH-07's design run stopped on the same check (vintage 2026-12-01, cap 91; S08-P12).
    - The 10-in-a-row stop does not fire: the longest stretch is 2, in the file, in every exchange and in every type.
    - R7-1's condition is met for six stocks (below).
    - The backlog asks for a choice in a dated entry: wait for the cap, map the refused symbols to their current conIds (a new universe vintage), or change the rule.
  - **The choice: wait for the cap.** No rule and no knob changes.
    - **Why not change the rule.** The cap was registered on 2026-11-16, before the rebuild's refusals were counted (2026-11-18). Raising it, or leaving some refusals out of it, now that the count is known would fit the rule to the count. The fifth entry says what a cap too low for real delistings does: it "stops the study visibly. It never measures a run on the wrong stocks." Waiting costs only time. No look is due before 26 matured v2.3+ runs, and `VH05_RUNS.csv` holds 5.
    - **Why not the mapping.** It needs IBKR, so a local session. It makes a new universe vintage, which every study reading `BROAD_UNIVERSE_2026-10-12.csv` would have to adopt, VH-07 included. It splices two contracts' histories, where a reused symbol can join two companies. And it helps only stocks that trade on under a new conId, not delistings. It stays open to a later entry.
    - **What the 116 can touch.** None has a bar, so they bear only on presence's denominator (the half-loaded-store guard, F1). They take no stock out of a run's stocks and give none a reach, so the stale guard (R3-1) is untouched: R5-1's second demo case cannot come from them. With the 116 out, presence needs 5,326 stocks with an OK bar of the 5,379 left; the rebuild loaded bars for 5,362 (the runner counts the OK ones).
    - **Waiting shows nothing about the 116 (INFERRED).** The cap counts days to the vintage, as registered, while the answers stopped on 2026-11-29, when the cap was 87. So the count passes on 2026-12-15 because the cap's allowance grows, not because the refusals look more like delistings. The evidence that they are not a fault is elsewhere: three passes over about 29 hours agree stock by stock, the refusals are scattered (at most 2 in a row in every partition), and the qualified stocks below.
  - **What happens before and after 2026-12-15.**
    - **Before:** with the answers as they are, the runner writes no VH-05 report, recorded or dry. A vintage is never after now, and at any vintage dated before 2026-12-15 (UTC) the cap is at most 115.
    - **From 2026-12-15:** at a vintage dated 2026-12-15 (UTC) or later, the refusal check passes while the confirmed refusals known at the vintage are within the cap: 117 on 2026-12-15, 119 on 2026-12-16, then about 1.8 more a day. Every other guard applies unchanged: the pins, the clean tree, the full clone, presence, the signal-session holes, each run's cut, the order rule and the freeze (F2).
    - **New answers count as they come, with no exception for this entry.** A pass that confirms new refusals raises the count. A stock that answers with bars or empty supersedes its refusals and lowers the count (the fifth entry, R5-3).
    - **The order of work** (not enforced in code; a task in the S08-P06 backlog). No VH-05 report on real bars, recorded or dry, is made before two things:
      - Juno's review of this entry;
      - a further dated entry, reviewed by Juno and pinned, that states how confirmed refusals from later loader passes are bounded. It may keep the cap as it is, but it may not let the 116 known now pass before 2026-12-15. It should also come before the next loader pass over every stock, so that it is not fitted to that pass's answers.
      - Why: the cap is likely to stop the report again after that pass (below), and a rule for later passes must be fixed before any d is seen, as every entry here was.
    - **Why the cap will likely bind again (INFERRED).** The rebuild found 110 contracts ended within 32 to 35 days of the file's date: 2.0% of the file, 1.7 to 1.9% for each 30 days. That is about twice the cap's 1%, and about four times the 0.43% a month of S05-P08's delistings that the cap was built on. Juno's R6-3 (a) foresaw this (de-SPACs, CUSIP changes, ADRs, REITs). The three passes asked only the 133 stocks without bars, so the 5,362 with bars were last asked in the rebuild, and the next pass over every stock meets the contracts that ended since. Such a pass fits under the cap only if contracts end slower than the cap grows, by enough to close today's gap: at 0.43% a month, from about 2027-01-07 on; at 1% a month or more, never. (A model: 116 plus that rate from the rebuild on, against the cap.)
  - **R7-1's six stocks: refusals like the other 110; the Gateway is not ruled faulty.**
    - **The rule.** Juno's R7-1 (the backlog's local task): the stocks that answered empty in the rebuild must be qualified again on the later pass, with bars or an empty answer. A refusal makes the Gateway suspect, and no report is recorded until a clean pass. It is met in letter: DFSC, KALA, NCT, SGRX, TGL and YMT (NASDAQ) were refused on all three passes.
    - **The facts** (PROVEN; the note above, `BROAD_REBUILD_COVERAGE_2026-11-18.md`, `BROAD_COVERAGE_2026-10-14.md`, the universe file and `scripts/load_history.py`):
      - The 23 fall into two groups by their answers before the passes. 17 had no bar in the October load either (its 19 without bars, less INM and IVF). All 17 were qualified on each pass, with Error 162 'No market data permissions': 51 answers of 51. The 6 had bars in the October load and answered empty in the rebuild: each had already changed its answer once before the passes.
      - A `--skip-loaded` pass pulls the stocks without bars in the file's order, here the same 133 each time. Qualified stocks came before and after each of the 6 in every pass. DFSC came right between DEFT and DGXX, both qualified. Qualified stocks span pulls 1 to 122 of 133; the 6 are pulls 26 to 107.
      - Each of the 133 gave the same answer on all three passes: 2026-11-28 at 17:07 UTC, and 2026-11-29 at 18:04 and 22:04.
      - A qualified stock turning refused was seen before: INM and IVF answered empty in October and were refused in the rebuild.
    - **Reading (INFERRED).** The refusals belong to the six contracts, not to the Gateway. A Gateway refusing contracts it knows would have refused qualified stocks in the same passes. It would not repeat stock by stock on three passes over 29 hours. And it would not fall only on stocks whose answer had already changed. Bars, then no data, then no contract fits a contract that IBKR was retiring: a delisting, or a conId replaced. Why each ended is UNVERIFIED.
    - **The ruling.** The 6 are confirmed refusals, as the fourth and fifth entries read them and as the runner already counts them: they count against the cap and leave presence's denominator. This entry lifts R7-1's stop for them. A clean pass in R7-1's sense could never come, since a retired contract is refused on every pass.
    - **It loosens no registered check.** R7-1 is a review's local step, not a registered rule. Counting the 6 makes the cap's check stricter: 116, not 110, so the wait ends on 2026-12-15, not 2026-12-12. Presence passes with them in its denominator or out: it needs 5,332 of 5,385, or 5,326 of 5,379.
    - **What would change it.** If any of the 6 answers with bars or empty on a later pass, that answer supersedes its refusals in the runner (R5-3), and the fault reading gains weight. A local check that maps a symbol to a new conId would show a replaced contract (UNVERIFIED now).
  - **R7-1's sentence, qualified.** The sixth entry says a Gateway that stays up but answers with errors "writes refusals in pull order, a run of the file". That holds for a pass over every stock. A `--skip-loaded` pass pulls only the stocks without bars, which lie scattered through the file. A fault during it writes refusals that the 10-in-a-row stop reads as scattered; only the cap bounds them (the fifth entry's known limit). Such stocks have no bar, so they can shrink only presence's denominator, never a run's stocks or its cut. So for the three passes here, R7-1's check above, not the run stop, was the one that could show a fault.
  - **A known limit, now counted.** 114 of the 116 had bars in the October load (all but INM and IVF), and the rebuild holds none for them (PROVEN). So the store lacks their history, the runs' windows from 2026-08 on included: they can be neither a pick nor a control. This is a survivorship loss on top of the universe caveat (current listings), for picks and controls alike (INFERRED). No pick in `VH05_RUNS.csv` is among the 133 stocks without bars (PROVEN).
  - **VH-07 (S08-P12).** `scripts/run_vh07.py` reuses `check_refusals` unchanged and pins `scripts/run_vh05.py`'s SHA-256.
    - This entry changes `run_vh05.py` only in its pin of this file (`PREREG_SHA256` and its comment). `run_vh07.py` pins the new file, for Juno's check. No rule VH-07 reads from it changes.
    - On the store as it is, VH-07's runs pass this check at a vintage dated 2026-12-15 or later, and stop at an earlier one, as the design run did.
    - The known limit above lies inside VH-07's verdict window too.
    - A design report from other files cannot serve VH-07's verdict (`run_vh07.py`). If the further entry above changes `run_vh05.py` again, VH-07's design and verdict runs should both come before it or both after it.
  - Previous SHA-256 `a760e7c37add2d9429ac32d2f86e3f05f2eecd1cd5de6eae30f010c41fdfeacc`.
- **2026-12-03 (eighth entry), before any VH-05 outcome was computed (how confirmed refusals from later loader passes are bounded, as the seventh entry's order of work requires, and Juno's round 8, `docs/reviews/S08-P06_REVIEW_ROUND8_2026-12-03.md` R8-1 to R8-3; by 📊 Quinn):** no d has been computed on real bars. `scripts/run_vh05.py` has run only on synthetic stores. The real inputs seen are those the seventh entry lists; this entry read no store, only the repo's notes and the universe file. The hypothesis, the matched controls, the costs, the unit, the EWC test, the looks and their levels, the monitors, the kill bar, the 52-run end, the trial budget, `velocity/studies/vh05.py` and every rule of the entries above that this entry does not name are unchanged: the fifth entry's cap for the stocks without a bar, the confirmation, the supersession, the 10-in-a-row stop and their knobs included.
  - **Why this entry.**
    - The seventh entry requires it before any VH-05 report on real bars, recorded or dry, and before the next loader pass over every stock: a rule that bounds the confirmed refusals of later passes. It may keep the cap, but it may not let the 116 known now pass before 2026-12-15.
    - Juno's R8-1 (P2): a vintage inside a loader pass reads only the refusals confirmed by then, so a past vintage inside pass 2 may have passed the refusal check before 2026-12-15.
    - The facts it rests on (PROVEN; `docs/research/BROAD_REFUSALS_CONFIRMED_2026-12-03.md` and `BROAD_REBUILD_COVERAGE_2026-11-18.md`). None of the 116 has a bar. The three passes after the rebuild asked only the 133 stocks without bars (`--skip-loaded`), so none of the 5,362 stocks with bars has been asked since the rebuild (2026-11-13 to 11-16), and none has a counted refusal. As far as the repo records, no pass over every stock has run since.
  - **The rule for later passes: two caps, by what a refused stock can touch.**
    - **Stocks with no bar read at the vintage.** Their refusals bear only on presence's denominator. The fifth entry's cap bounds them, unchanged: 1% of the universe file for each 30 days from 2026-10-12. The 116 are all such stocks, so they stop the report at every date before 2026-12-15 and pass from it (117), whatever later passes add among the stocks with bars.
    - **Stocks with an OK bar read at the vintage, refused after their newest pull with bars.** They are credited as ended at their last bar, so they touch the runs' stocks, reach and the cuts (the stale guard, R3-1). They have their own cap: 4% of the universe file for each 30 days from 2026-11-13, in whole days to the vintage's UTC date, rounded down. For 5,495 stocks it is 0 on 2026-11-13, 234 on 2026-12-15, 249 on 2026-12-17, 402 on 2027-01-07 and 783 on 2027-02-28 (about run 26): about 7.3 more a day.
    - **Unchanged:** the 10-in-a-row stop reads both sets together, in the file, in each exchange and in each type. Either cap exceeded, or such a stretch, stops the report. A stock is "with bars" as presence counts it: an OK bar read at the vintage.
    - **Why from 2026-11-13.** The store was rebuilt from nothing from that day, so every stock with bars had its newest pull with bars on or after it, and a refusal counts only after that pull. The file's date, 2026-10-12, would give these stocks an allowance for the month before that pull, when no refusal of theirs can count.
    - **Why 4% (INFERRED).** The fifth entry set its cap at 1%, 2.3 times its estimate of the base rate (S05-P08's delistings, 0.43% a month). The rebuild measured the rate that matters directly: IBKR stopped knowing 110 of the file's 5,495 contracts in 32 to 35 days, 1.7 to 1.9% for each 30 days, about four times the delisting rate. Contracts end for more reasons than delisting: the 11-18 note's list holds companies that may still trade (ROKU, CBZ, ITGR, ACA, ATKR, WFRD), likely conIds replaced after a corporate action (UNVERIFIED). 4% keeps the fifth entry's margin over the rate it was built on: 2.1 to 2.4 times. It is fixed while the count it bounds is 0, before any pass has asked a stock with bars again, so it is not fitted to that count.
    - **Why not keep one cap (INFERRED; the seventh entry's model).** The 116 hold the cap's allowance to 2026-12-15. A pass over every stock would add about 1.8% of the file for each 30 days since the rebuild, against the cap's 1%. One cap would then stop the report from the first such pass: until about 2027-01-07 if contracts end at 0.43% a month, and for good at 1% or more. A change made then would be chosen with that pass's count known. A cap too low stops the study visibly; one too low for good would end it on a data check, not on evidence.
    - **What it gives up (INFERRED).** A fault that refuses live stocks with bars, scattered, the same stocks on two passes a day apart, with no pull with bars between, is credited while the count stays under the second cap. Its room is the cap less the real ends: about 140 stocks if passes over every stock ran on 2026-12-16 and 2026-12-17 and contracts end at 1.8% a month (249 less about 110), and about 430 by 2027-02-28. Such a fault is unlikely: request errors on one pass do not repeat stock by stock on the next, and a fault that hits an exchange, a type of stock or a span of the pull order makes 10 in a row. Each report prints both counts beside their caps, and each cut cell the stocks that refusals took out of its run.
  - **R8-1: the stop also reads the answers known at run time.**
    - **The rule.** Besides the check on the answers known at the vintage (above), the runner reads every answer in the store's `pull_log` known when the report is made. It counts them against each stock's newest pull with bars read at the vintage, and stops when these confirmed refusals fail the same checks (both caps and the 10-in-a-row stop) on the run's UTC date. Reach, the cuts and presence still read the answers known at the vintage. So this reading feeds no d: it can only stop a report, never let through one that the vintage's reading stops.
    - **The stricter reading.** Here a pull with bars made after the vintage does not supersede a refusal before it: the bars read are the vintage's.
    - **Why this, not refusing a past vintage** (Juno's other option). That would forbid repeating a report at its own vintage after any later pass, or a vintage just before a pass that stopped midway. This reading allows both and still sees everything the passes have confirmed.
    - **A pass in progress.** The loader holds the store open for writing for a whole pass (PROVEN from `scripts/load_history.py`), and DuckDB refuses another process's read-only open meanwhile (PROVEN on DuckDB 1.5.6 in the cloud: "Could not set lock on file"; INFERRED on the Mac). So the runner never reads a store mid-pass: "now" always falls between passes.
    - **Consequence (PROVEN by the code and its tests).** Under this rule, while the 116 stand, the runner writes no VH-05 report, recorded or dry, on any run date before 2026-12-15 (UTC), at any vintage: read on the answers known then, they are 116 confirmed refusals without a bar against a cap of at most 115. They stand unless a later answer, with bars or empty, supersedes some of them (the fifth entry, R5-3).
    - **The seventh entry's "Before" bullet, qualified (R8-1 a).** It held before pass 2, when no refusal was confirmed and presence needed 5,441 of 5,495 stocks against the store's 5,362. It held after pass 2, when the cap stopped the 116. Inside pass 2 it depended on timing. In Juno's arithmetic, on 2026-11-29 from 18:04 UTC about 81 of the 116 were confirmed for at least 10 minutes, against that day's cap of 87; presence then needed 5,360 of 5,414, and at most 5,361 could count (SKK and RNTZ share a conId). Whether such a vintage passed presence is UNVERIFIED (the OK count was not taken). No report was made. Her optional local count (R8-1 c) is no longer needed: the rule above closes the window either way.
  - **The order of work, in code as far as code can (R8-2).**
    - This entry's rules exist only in `scripts/run_vh05.py` pinned to this text. A runner pinned to an earlier text stops under this one, and this runner stops under an earlier one.
    - Code cannot tell whether Juno has reviewed it. So this entry's commit is merged into `main` only after her review. Until the merge, no local session makes a VH-05 report on real bars, recorded or dry: `main`'s runner is the seventh entry's, which writes one from 2026-12-15 (and perhaps, before then, at a vintage inside pass 2), under the single cap and without R8-1's reading. `SESSION_HANDOFF.md` says so.
    - The entry comes before the next loader pass over every stock: as far as the repo records, none has run since the rebuild.
  - **Juno's R8-3: the seventh entry's wording** (that entry stays as written).
    - a. Its header says the only code change was its pin in `scripts/run_vh05.py`. `scripts/run_vh07.py`'s pin of `run_vh05.py` changed too, as its VH-07 bullet says.
    - b. "The longest stretch is 2, in the file, in every exchange and in every type" means at most 2. It is 2 in the file, in NASDAQ's stocks and in the common stocks; 1 in AMEX's, in NYSE's, in the ADRs' and in the REITs'; 0 in BATS's (PROVEN, recomputed for this entry with the runner's `refused_in_a_row`). The facts note has the same wording.
    - c. The 114 that had October bars and have none in the rebuild have no bar at all. So their loss lies in VH-07's design period (2007 to 2018) too, not only in its verdict window: a small selection, on a late-2026 event, across every year.
    - d. Presence passes only because the 116 are credited as gone. With them in the denominator it needs 5,441 of 5,495, and the store has bars for 5,362. So any report rests on reading the 116 as contracts that ended, not as a fault.
  - **VH-07 (S08-P12).**
    - `scripts/run_vh07.py` calls `check_refusals` without the stocks with bars, and reads only the answers known at its vintage. Its reading stays the fifth entry's single cap (a new test checks this), so VH-07's rules do not change here.
    - `run_vh05.py` changes, so `run_vh07.py`'s pin of it moves. A VH-07 design report written under the old pin cannot serve a verdict under the new one (its verdict guard). So VH-07's design and verdict runs both come before this entry's merge, or both after it.
    - R8-1's window, and the single cap binding after a pass over every stock, apply to VH-07 as they did to VH-05 (INFERRED). Adopting this entry's two rules there needs VH-07's own dated entry and a change to `run_vh07.py`: a task on S08-P12.
  - **Known limits (INFERRED unless marked).**
    - **A pass stopped midway** (a crash, a closed window, a Gateway logout) leaves its later stocks refused once: stale, or in presence's denominator. Only what it confirmed counts against the caps, so a report is best made after a pass has finished.
    - **A refusal of a stock with bars needs two passes over every stock**, at least a day apart, to be confirmed. `--skip-loaded`, which the Desktop shortcut always runs, skips every stock with bars (PROVEN from `scripts/broad_rebuild_when_ready.sh` and `scripts/load_history.py`). Until it is confirmed the stock is refused once: stale, and over 1% of a run's stocks holds the run. The shortcut has no way to start a pass over every stock (PROVEN from the script).
    - **A new rebuild from nothing** would leave every contract ended since 2026-10-12 without a bar, counted against the fifth entry's cap, and 2026-11-13 would no longer be when the stocks with bars were last pulled. It needs its own dated entry before a report.
    - **Both caps grow with the calendar, not with the passes**, so a fault's room under the second cap grows with time (above).
  - **Knobs** (owner Quinn; changed only by a later dated entry): the second cap's rate, 4% for each 30 days (`REFUSAL_BARS_RATE`, with `REFUSAL_DAYS`), and its start, 2026-11-13 (`REFUSAL_BARS_FROM`), in `scripts/run_vh05.py`.
  - **What would change it.** If the second cap stops a report after real passes, the study stops visibly, and a later dated entry, made before any d, decides. Juno's review of this entry is due before any VH-05 report on real bars.
  - Previous SHA-256 `e38bb75b42e951f1f8fcfbd209c4cebcca8c66d324d3876c9cc892953b270ce5`.
