# 11 — Swing-trading strategy research for Velocity 2.0

**Prepared:** 2026-10-09, by Claude (Opus 5.5) in the "thinker" role, on the MacBook Air. Read-only: V1 and the iMac were not touched.
**For:** Sprint 5 (data), S7 (backtester), S8 (baselines), S11 (strategy), S12 (portfolio and risk), S16 (shadow), and the operator.
**Replaces:** the planned `11_STRATEGY_AND_MULTI_ASSET_RESEARCH.md`, which was never written. The scope was sharpened on 2026-10-09 to swing trading SI2601 names.
**Read with:** `../../../START_HERE.md` (the goal), `../../instructions/velocity_v2_master_prompt_v3.txt` §§12–13, 17, 21–24, 35–39, 66–67, 72; `01_V1_LESSONS_RESEARCH.md` §§5, 7, 16; `03_ALPHA_COMBINATION_ASSESSMENT.md`; `04_V1_PERFORMANCE_DEEP_DIVE.md` §2; `05_V1_CORE_TRADING_PATH_REFERENCE.md` §7.2; `07_V1_ML_LESSONS_LEARNED.md` §§5–6; `09_SI2601_ECOSYSTEM_DEEP_DIVE.md` §§12–14.

**Evidence labels:**

| Label | Meaning |
|---|---|
| **PROVEN-LIT [Rn]** | Stated in the cited paper, its abstract, or a reputable summary of it. The URL is in §14 under [Rn]. Where only a summary was read, the label says "(summary)". |
| **PROVEN-V1** | Measured in the V1 research pack (file and section cited). |
| **INFERRED** | Reasoning from the evidence; not directly measured. |
| **PROPOSED** | A recommendation for Velocity. Every bar, horizon and parameter in the cards is PROPOSED until ratified in `DECISIONS.md` **before** any result is seen. |
| **UNVERIFIED** | Not checked. This includes anything known only from memory, which is always labelled "(memory)". |

> **This is research for a software project. It is not investment, tax or legal advice.**

---

## 0. Plain-English summary

1. **The swing-horizon edges with the best evidence are all "trend" effects.** These are stock momentum over 3–12 months, industry momentum, time-series trend, nearness to the 52-week high, and the distance between short and long moving averages. PROVEN-LIT [R1, R2, R4, R5, R7, R8, R9].
   - They replicate across decades and countries [R22, R25].
   - But they shrink after publication: on average returns were 58% lower post-publication across 97 predictors [R23].
   - They crash in panic rebounds [R19].
   - Judged market by market, rather than pooled, their statistical evidence is weak [R3].
   - **Treat them as modest tilts and permission filters, not as a money machine.**
2. **Most of the classic swing-trader toolkit has weak or decayed evidence.**
   - Technical-rule profits largely disappear after correcting for data snooping and costs. Park and Irwin found 56 of 95 studies positive, but most with flawed procedures [R29, R30, R32, R36].
   - Post-earnings drift has been absent in large stocks since 2006 [R14].
   - Opening gaps tend **not** to fill [R45].
3. **"Buy at the right level" has no strong stand-alone evidence.**
   - Limit-order (pullback) entries suffer adverse selection: they fill on the stocks that keep falling and miss the ones that run [R43].
   - The one-month reversal effect is mostly a liquidity effect whose profits fall below costs [R12].
   - In liquid, high-turnover stocks the one-month effect is **momentum**, not reversal [R11].
   - **Every level rule must beat "buy at the next open" on an intention-to-treat basis. Candidates the rule never filled count too.**
4. **"Sell at the right levels" favours letting winners run.** The evidence supports a volatility (ATR) trailing stop plus a time limit over fixed profit targets.
   - In a 1950–2024 trend-following study on US stocks, fewer than 7% of trades produced most of the profit [R38].
   - Selling winners early is a documented, costly habit [R42].
   - V1 capped its winners at about +90 bps and lost (PROVEN-V1, `05_…` §7.2).
   - Stops mostly reduce risk rather than add return. They add value only when returns trend [R39, R40].
5. **Market-condition filters can cut drawdowns, but they are over-sold and hard to prove.**
   - Momentum pays after up-markets and crashes in panic rebounds [R19, R20].
   - Volatility scaling improves equities' Sharpe ratio and left tail [R21, R48].
   - But out-of-sample volatility management often fails [R47], and almost no macro predictor beats the historical mean [R46].
   - **Judge these filters as risk controls with a "no worse on return" bar, never as alpha.**
6. **At swing horizons, costs stop being the main enemy, which is the reverse of V1.** INFERRED from [R61] and the V1 pack.
   - A liquid US stock costs roughly 15–30 bps per round trip at IBKR, against expected moves of several percent. Cost is about 0.02–0.05 of the per-trade spread of outcomes; for V1 it was 0.4–0.8.
   - Low-priced stocks, Canadian per-share commissions, the USD 1 minimum per order and CAD→USD conversions can push the round trip to 100–300 bps.
   - **The cost model must work per share and per order.**
7. **THE KEY DESIGN INSIGHT: split the problem in two.** INFERRED / PROPOSED (§8).
   - **(A) "Does SI2601 pick better stocks?"** can only be answered slowly: about 1.7 years of weekly runs for a modest effect (`09_…` §13).
   - **(B) "Do the orchestrator's entry, exit, filter and sizing rules add value on stocks like these?"** can be answered **now**, on 20–30 years of survivorship-free history with tens of thousands of events.
   - Calibrate and lock (B) on broad history. Then run the locked rules on SI2601 names in shadow, and measure (A) with the rules held constant against matched non-SI2601 controls.
8. **The interaction is the hardest question:** do the rules work *better* on SI2601 names? Interactions need about 16 times the sample of a main effect [R60]. Do not wait for it. Use a non-inferiority check instead (the rules must not reverse sign on SI2601 names), with the estimate shrunk toward the broad-history value.
9. **There is a tension to measure early.** INFERRED from `09_…` §2.3:
   - SI2601 rewards "reset" stocks (entry valuation, reset+proof bonus) and penalizes "post-parabolic" ones.
   - The momentum literature says the opposite: buy strength, near highs [R5, R8].
   - A trend-permission rule may therefore reject many SI2601 picks. Velocity must measure what share of SI2601 candidates are in an uptrend when they are published (card VH-01).
10. **The trial budget, not compute, is the binding constraint.**
    - On 20 years of data, the best of 100 strategies with no edge shows a Sharpe of about 0.57 by luck alone.
    - On 1.5 years of SI2601 history, the best of only **10** shows about **1.29**. Computed with the Bailey et al. approximation [R53]; §9.2.
    - PROPOSED budget: at most 30 registered variants on the broad-history tape and at most 5 confirmatory hypotheses on the SI2601 tape in the first 18 months. Deflated Sharpe, PBO and a single-look holdout apply on top.
11. **Live and paper trading can never prove the edge inside the project horizon.**
    - A small account makes perhaps 50–100 swing trades a year (INFERRED).
    - Detecting a +1% per-trade edge with a per-trade SD of 8% needs about 500 independent trades.
    - **Proof must come from long-history backtests plus transfer checks. Live and paper prove parity and operations.** This agrees with `02_…` §2.
12. **Test these five first** (§11):
    1. VH-01 trend permission
    2. VH-02 exit shape (trail and time stop vs targets vs hold)
    3. VH-03 pullback-limit entry vs next open
    4. VH-04 market-condition risk filter
    5. VH-05 SI2601 selection value with the rules held constant. This one is started in shadow from the first archived run, because its clock is the slowest.

---

## 1. Scope, method and limits

- **Method.** About 50 targeted searches of peer-reviewed journals, SSRN/NBER working papers and reputable summaries (Alpha Architect, CXO, AQR, journal and repository pages) on 2026-10-04 and 2026-10-09. Every literature claim cites a source in §14.
  - If only an abstract or summary was read, the label says so.
  - Claims known only from memory are marked **UNVERIFIED (memory)**.
- **Not read in full.** Most papers were checked through their abstracts or summaries. Two examples:
  - Sullivan, Timmermann and White's (1999) out-of-sample detail and rule count could not be extracted from the PDF. Those details are UNVERIFIED (memory).
  - The IBKR pricing pages returned HTTP 403 to the fetch tool. Commission figures come from IBKR fee-page listings surfaced by search, plus one third-party review. They stay **UNVERIFIED** until S13 reads the account's actual schedule and commission reports. V1's lesson applies: the fee was wrong three times (`01_…` §5 R4).
- **Out of scope:**
  - shorting, options, futures and leverage (master prompt §40);
  - non-North-American markets;
  - vendor pricing;
  - tax beyond a flagged note (§7.6).
  - The original brief's multi-asset items (risk parity, hierarchical risk parity, cross-asset trend) matter only through ETF vehicles (VH-11). From memory, hierarchical risk parity is López de Prado's 2016 *Journal of Portfolio Management* method (UNVERIFIED). It adds nothing with 5–8 positions.
- **No backtests were run here.** Every Velocity-specific number is a planning assumption (PROPOSED or INFERRED), to be replaced by measured values in S7/S8.

---

## 2. The design frame

### 2.1 What the orchestrator owns (from `START_HERE.md` and the master prompt)

The operator's goal is: "buy at the right level and sell at the right levels; the orchestrator decides". That breaks into **four separable decisions**, each its own module and test family (master prompt §21: the model is not the strategy; §23: exits are first-class; §24: the portfolio is independent of signals). PROPOSED.

| Decision | Module | Question it answers | Cards |
|---|---|---|---|
| Whether | permission layer | Is this candidate in a state where swing entries have positive expectancy (trend, market, events)? | VH-01, VH-04, VH-09 |
| At what level | entry engine | Next open, a pullback limit, a breakout stop, or the research buy zone? | VH-03, VH-06, VH-08 |
| How much | portfolio / risk | Risk per trade, slots, caps, cash buffer | VH-10, VH-11 |
| When to sell | exit engine | Initial stop, trail, time stop, targets, event exits | VH-02, VH-09, VH-12 |

The independent risk engine can veto or shrink any order (master prompt §25). SI2601 never places an order (§12).

### 2.2 Two questions, one factorial design (the key insight, detailed in §8)

| | **Orchestrator rules ON** (VH-01…04 locked) | **Simple rules** (next open, hold to horizon) |
|---|---|---|
| **SI2601 candidates** | Velocity as designed | "SI2601 alone" |
| **Matched non-SI2601 controls** | "Rules alone" | passive matched benchmark |

- **Column difference = the rules' value (B).** It can be measured on decades of broad history now.
- **Row difference = SI2601's selection value (A).** It can be measured only forward, on archived weekly runs (`09_…` §12–13).
- **Interaction = do the rules add more on SI2601 names?** This needs the most data (§8.4).

PROPOSED; this is the ablation the master prompt §37 asks for.

### 2.3 Expected move ÷ cost, V1's core lesson (R2 in `01_…` §5)

| | V1 (ETH, 15-minute holds) | Velocity (US liquid stock, 2–8-week holds) |
|---|---|---|
| Round-trip cost | 16–30 bps (PROVEN-V1) | ~15–30 bps liquid; 30–300 bps for small/low-priced names (INFERRED, §7.2) |
| Per-trade SD of gross outcome | 39 bps (PROVEN-V1, `04_…` §1) | ~600–1,000 bps (assumption from `09_…` §13; to be measured) |
| Cost ÷ SD | **0.4–0.8** | **~0.02–0.05** liquid; 0.1–0.3 for illiquid Canadian names |

INFERRED: at swing horizons, costs are a manageable drag. The dominant risks become **selection bias, overfitting and regime dependence**. That is why §9 (trial budget) gets as much weight as the signals.

### 2.4 Payoff shape first

- A trend thesis needs a **wide right tail**: a modest win rate (35–50%) and winners several times the size of losers.
- V1 broke this: a 36% win rate with a payoff ratio of 1.16, and a resting take-profit that cut every TP2 winner at +90 bps (PROVEN-V1, `04_…` §2, `05_…` §7.2).
- PROPOSED: each card declares its intended payoff shape. The backtest must report the **right-tail share** (the fraction of net profit from the top 10% of trades) and the payoff ratio, so a capped tail is visible on day one.

### 2.5 Price every candidate (V1 R3)

- Every SI2601 candidate (and every broad-universe event) is priced daily under every arm, whether or not it is traded. This is the candidate-day panel of `07_…` §5.8.
- That panel is what makes intention-to-treat entry tests, refusal grading and the factorial design possible. PROPOSED.

---

## 3. Literature map: swing-horizon edges, decay and data snooping

### 3.1 Return effects relevant to a days-to-weeks holding period

"Magnitude" means what the source reports for its own sample and construction (often long-short, gross, academic universe). Expect smaller long-only, net, post-publication numbers (§3.2). "Fit" columns are INFERRED.

| # | Effect | Key evidence | Reported magnitude | Robustness / decay | Natural holding | Turnover · cost sensitivity | Fit: small IBKR account | Fit: SI2601 |
|---|---|---|---|---|---|---|---|---|
| 1 | Cross-sectional stock momentum (12-month formation, skip last month) | Jegadeesh & Titman 1993 [R5] | 12-month/3-month decile long-short ≈ 1.49%/month (summary) | Part dissipates over the next 2 years [R5]; crashes [R19]; replicates globally [R22, R25] | 3–12 months | moderate · moderate | good (daily bars, long-only side) | good as a **ranking/tilt** among candidates |
| 2 | Time-series momentum / trend | Moskowitz–Ooi–Pedersen 2012 [R1]; Hurst–Ooi–Pedersen 1880–2016 [R2]; individual US stocks 1927–2017 [R4] | Persistence 1–12 months, partial reversal later [R1] | Asset-by-asset evidence weak; the TSM strategy ≈ a sample-mean strategy [R3] | 1–12 months | low · low | very good (long/flat) | good as a **permission filter**; V1's only passing study (S180, PROVEN-V1) |
| 3 | Industry momentum | Moskowitz & Grinblatt 1999 [R7] | Accounts for much of individual-stock momentum; robust to size, B/M and microstructure controls [R7] (number UNVERIFIED) | General post-publication decay [R23] | 1–12 months | low (ETFs) · low | good via industry ETFs | **must-beat baseline** for SI2601's industry Gem (VH-07) |
| 4 | Nearness to 52-week high | George & Hwang 2004 [R8] | Dominates past returns as a forecaster; no long-run reversal (summary) | Not separately checked here | 6–12 months | low–moderate · moderate | good | breakout context; **conflicts** with SI2601's "reset" preference (§0 item 9) |
| 5 | Moving-average distance (21-day / 200-day) | Avramov, Kaplanski & Subrahmanyam 2021 [R9] | ~9%/year value-weighted alpha, 1977–2018; beyond momentum and 52-week high; survives institutional costs; stronger on the long side | Post-publication decay unknown (sample ends 2018) | ~1 month | moderate · moderate | good | trend-state feature for VH-01 |
| 6 | Continuous-information ("frog in the pan") momentum | Da, Gurun & Warachka 2014 [R10] | Momentum 5.94% for continuous-information stocks vs −2.07% for discrete-information stocks with similar formation returns | No long-run reversal [R10] | ~6 months | low · moderate | good | trend-**quality** feature: smooth trends beat jumpy, news-driven ones |
| 7 | Short-term (1-month) reversal | Jegadeesh 1990 [R6] | ≈ 2%/month gross, 1934–1987 (summary) | Profits below likely costs; concentrated in illiquid stocks [R12]; only the non-news residual reverses [R13]; becomes momentum in high-turnover stocks [R11] | 1 week–1 month | very high · very high | poor as a strategy; possible as an entry tilt | the basis of "buy the pullback"; SI2601 small caps are the illiquid, costly case |
| 8 | Short-term momentum in high-turnover stocks | Medhat & Schmeling 2022 [R11] | "As profitable and persistent as conventional momentum"; survives costs; strongest in the largest, most liquid stocks (summary) | New (2022); decay unknown | 1 month | high · moderate | acceptable | warns against "buying the dip" in liquid leaders |
| 9 | Post-earnings-announcement drift | Bernard & Thomas 1989 (UNVERIFIED, memory); Martineau 2022 [R14] | Non-existent for large stocks since 2006; recently gone for microcaps [R14]; contested [R15] | **Decayed** | 1–3 months | moderate · high | poor | do not build entries on it |
| 10 | Earnings-announcement premium | Frazzini & Lamont 2007 [R16] | > 7%/year in the announcement window (NBER summary) | Not checked here | event days | high · moderate | relevant to the hold-through-earnings policy (VH-09) | fat-tailed gaps on small caps |
| 11 | Analyst / research recommendations | Barber et al. 2001 [R17]; Jegadeesh, Kim, Krische & Lee 2004 [R18] | Most-favoured +4.13%/year vs least −4.91% gross; **no net excess after costs** [R17]. The recommendation level adds value **only** for stocks with favourable value/momentum traits; changes in recommendations predict returns [R18] | — | months | high · high | — | **the closest published analogue to SI2601.** It implies: combine the research rank with trend state, and track changes in rank (Gem Delta Week) |
| 12 | Technical trading rules | Brock, Lakonishok & LeBaron 1992 [R29]; Sullivan, Timmermann & White 1999 [R30]; Lo, Mamaysky & Wang 2000 [R31]; Park & Irwin 2007 [R32] | see §3.3 | data-snooping-sensitive | days–months | varies | — | only trend-encoding rules are worth testing |

### 3.2 Replication and decay: how much of a published edge to expect

| Study | Finding | Label |
|---|---|---|
| McLean & Pontiff 2016 [R23] | Across 97 predictors: returns 26% lower out of sample and 58% lower after publication. Larger declines for predictors with bigger in-sample returns. | PROVEN-LIT |
| Hou, Xue & Zhang 2020 [R24] | With microcaps controlled (NYSE breakpoints, value weighting), 65% of 452 anomalies fail \|t\| ≥ 1.96 and 82% fail a 2.78 multiple-testing hurdle. 96% of "trading frictions" anomalies fail. | PROVEN-LIT |
| Jensen, Kelly & Pedersen 2023 [R25] | With a Bayesian model, most factors **do** replicate. They cluster into 13 themes, work out of sample across 93 countries, and the large number of factors strengthens the evidence. | PROVEN-LIT |
| Harvey, Liu & Zhu 2016 [R26] | 316 factors; a new factor should clear t > 3.0. | PROVEN-LIT |
| Novy-Marx & Velikov 2016 [R27] | Anomalies with turnover below ~50%/month mostly keep significant net spreads when built to mitigate costs; few higher-turnover ones do. A buy/hold spread (stricter to enter than to stay) is the best mitigation. | PROVEN-LIT |
| Frazzini, Israel & Moskowitz 2018 [R28] | Real institutional costs ($1.7T of AQR executions) were an order of magnitude below earlier estimates. This applies to an algorithmic institution, not a retail account. | PROVEN-LIT; applicability INFERRED |

**Reconciliation (INFERRED):**
- Broad, economically motivated themes (momentum/trend, value, profitability, low risk) survive, in diluted form.
- The long tail of small-cap, high-turnover microstructure effects mostly does not.
- **Planning rule (PROPOSED):** assume Velocity realizes at most half of any published magnitude, net. Prefer effects with turnover below ~50%/month. Use a buy/hold buffer (a stricter rule to enter than to stay) in every card.

### 3.3 Technical trading rules and data snooping

- **Brock, Lakonishok & LeBaron 1992** [R29]: moving-average and trading-range-break rules on the Dow, 1897–1986. Returns after buy signals were higher and less volatile than after sell signals, and returns after sell signals were negative. All of this was bootstrap-significant against random-walk, AR(1) and GARCH nulls. PROVEN-LIT.
- **Sullivan, Timmermann & White 1999** [R30]: applied White's Reality Check [R33] to an expanded universe of rules on 100 years of Dow data, adjusting for data snooping across the whole universe the rules came from. PROVEN-LIT (summary).
  - From memory: about 7,800 rules, and the best rule's superiority did not carry into 1987–1996. **UNVERIFIED (memory).**
- **Lo, Mamaysky & Wang 2000** [R31]: kernel-regression pattern recognition on US stocks, 1962–1996. Several patterns shift the conditional return distribution and "may have some practical value". This is distributional information, not net-of-cost P&L. PROVEN-LIT.
- **Park & Irwin 2007** [R32]: of 95 modern studies, 56 were positive, 20 negative and 19 mixed. They were "subject to … data snooping, ex post selection of trading rules … and difficulties in estimation of risk and transaction costs". PROVEN-LIT.
- **White 2000 / Hansen 2005** [R33, R34]: the correct inference when the best of many rules is compared with a benchmark (Reality Check; the Superior Predictive Ability, or SPA, test). PROVEN-LIT.
- **Zakamulin** [R36]: reported moving-average timing performance is overstated once data mining and frictions are handled. The rules give many false signals but tend to outperform in bear states. PROVEN-LIT (summary).
- **Faber 2007** [R35]: a 10-month moving-average filter, 1901 onward, cut volatility and drawdowns with competitive returns. It is a practitioner journal article, widely replicated. PROVEN-LIT (summary). INFERRED: the drawdown reduction is the robust part, not the return.
- **Wilcox & Crittenden 2005; Zarattini, Pagani & Wilcox 2025** [R37, R38]: long-only "buy on an all-time-high close, exit on an ATR trailing stop" across survivorship-free US stocks.
  - Positive expectancy (2005).
  - 15.19% CAGR gross over 1991–2024, with a consistent out-of-sample period 2005–2024 (2025).
  - Fewer than 7% of trades made most of the profit.
  - Costs are "a major challenge"; the strategy is hard to run below $1M AUM.
  - These are **practitioner white papers, not peer-reviewed**. PROVEN-LIT (as reported).

**Verdict (INFERRED):** rules that encode **trend persistence** (moving-average state, breakouts with trailing exits) have the most support. Pattern and oscillator zoos do not survive data-snooping correction. A rule searched from a large family must clear Reality Check/SPA or a deflated Sharpe (§9).

### 3.4 What survives costs and decay: working verdicts (INFERRED → PROPOSED use)

| Verdict | Items |
|---|---|
| **Primary hypotheses** (strong prior, low turnover) | trend-state permission (VH-01); uncapped trailing and time exits (VH-02); momentum/trend ranking among candidates; volatility-aware sizing (VH-10) |
| **Secondary** (plausible, must beat simple entry/hold) | pullback-limit and breakout entries (VH-03, VH-08); market-condition risk filter (VH-04); earnings policy (VH-09); research buy zones (VH-06) |
| **Rejected as stand-alone edges** | PEAD entries; 1-month reversal as a strategy; gap-fill trades; chart-pattern and oscillator triggers; macro/rates timing |

---

## 4. Entry: the "right level" methods

All methods assume a daily decision cycle. Signals are computed after the close from point-in-time data; orders go to the next session. INFERRED: the momentum overnight effect suggests a market-on-close variant, but it adds a trial and is deferred.

| ID | Method | Claimed mechanism | Evidence for | Evidence against / risks | Order type | Label |
|---|---|---|---|---|---|---|
| **E0** | **Buy at the next open** after `known_at` | none; the **control** | — | misses intraday pullbacks; pays the opening spread | MOO, or marketable limit at the open | PROPOSED baseline (`START_HERE.md` proof rule) |
| E1 | Pullback in an uptrend: limit at max(SMA20, close − k·ATR20), good for N sessions | non-news dips revert; a better stop geometry (smaller R) | 1-month reversal [R6]; the non-fundamental part reverses [R13] | adverse selection of limit orders [R43]; misses the few big winners [R38]; liquid stocks show short-term momentum [R11]; V1 entry filters rarely beat simple entry (PROVEN-V1, `01_…` §7) | LMT GTD | PROVEN-LIT (mixed) → test VH-03 |
| E2 | Breakout: buy-stop above the 20-day / 52-week / all-time high | trend persistence; attention near highs | 52-week high [R8]; all-time-high trend following [R37, R38]; trading-range break [R29]; gaps run in their direction [R45] | buys extension; gaps through the stop cause slippage; false breakouts; data snooping [R30]; SI2601 "do not chase" levels (`09_…` L8) | STP or STP LMT (cap +1%) GTD | PROVEN-LIT (practitioner-heavy) → test VH-08 |
| E3 | Oversold in an uptrend (2–5-day decline, RSI-type oversold above the 200-day) | short-term mean reversion | short-term reversal [R6, R13] | profits below costs [R12]; V1 measured RSI as noise (PROVEN-V1, `01_…` §7); heavy practitioner overfitting | LMT or MOO | **not carried** (folded into E1's single definition) |
| E4 | Gap rules (buy gap-ups, fade gap-downs) | gap continuation or gap fill | gaps tend to run, not fill, mostly on the gap day [R45] | effect is short-lived [R45]; day-scale, not swing-scale | MOO / STP | **rejected** as an entry family (it would be day trading) |
| E5 | Research buy zone (S2601 preferred/secondary entry, `09_…` L5) as limit levels | analyst-chosen value areas | the operator's goal; research ratings add value with favourable momentum [R18] | stale reference prices; contradictory levels; LLM-chosen; adverse selection [R43]; slow evidence (`09_…` §13) | LMT GTD inside the validated zone | PROPOSED → VH-06, shadow only |
| E6 | Tranches (1/3 · 1/3 · 1/3, `09_…` L11) | averages the timing risk | none found (UNVERIFIED) | more orders, so the USD 1 minimum bites (§7.2); in a trend the average price drifts up | MOO + LMT | challenger inside VH-03 only if the budget allows |

**Testing protocol for every entry (PROPOSED; V1 parity and full-information lessons):**

1. **Intention to treat.** The unit is the *candidate-day*, not the fill. Each pre-registered variant states what happens to a candidate that never fills:
   - (a) it stays in cash, with a return of 0 and its opportunity cost recorded; or
   - (b) it falls back to a next-open buy at expiry.
2. **Same exit contract on both arms**, counted from the **signal date**, so the horizons match. This is V1's replay ↔ live parity rule.
3. **Conservative fill model.**
   - A limit fills only if the day's low trades **through** the limit by at least one tick.
   - If the open gaps below the limit, the fill is at the open.
   - Stops fill at the worse of the stop price and the open.
   - Paper fills never count as slippage evidence (`01_…` §15).
4. **Report the unfilled.** Print the average return of candidates that never filled. A rule that "wins" only by skipping its best names is the Linnainmaa trap [R43].
5. **Paired statistics.** Per-candidate difference (rule − E0) on the same date, clustered by signal week (§9.1).

---

## 5. Exit: the "right levels"

### 5.1 What the evidence says

| Topic | Evidence | Implication (INFERRED / PROPOSED) |
|---|---|---|
| Stop-losses in theory | Kaminski & Lo 2014 [R39]: under a random walk, 0/1 stop-loss rules always reduce expected return; with momentum they can add value. US equities with bonds as the stop asset: +50 to +100 bps/month during stopped-out periods. | Stops are justified only where returns trend. Pair them with the trend filter (VH-01); never use them as a profit engine. |
| Stops on individual stocks | Lei & Li 2009 [R40]: NYSE/AMEX 1970–2005, random entries; fixed or trailing stops at 5/10/20 daily SDs gave returns **statistically indistinguishable from buy-and-hold**; trailing stops **reduced risk**. | Expect stops to shape risk, not to add return. The bar is non-inferiority on return plus a better tail. |
| Stops on momentum books | Han, Zhou & Zhu [R41]: a 10% stop cut the worst monthly loss of equal-weight momentum (1926–2011) from −49.79% to −11.34%. Robustness is questioned in the summary. | A disaster stop is cheap insurance for a momentum book. Size it in ATR, not a fixed %. |
| Let winners run | Zarattini et al. 2025 [R38]: fewer than 7% of trades produced most of the profit. Odean 1998 [R42]: winners investors sold beat the losers they kept by ~3.4 pp over the next year. V1: TP2 winners capped at +90 bps; no trade closed above +92.5 bps (PROVEN-V1, `05_…` §7.2). | **No fixed profit target on the core position** unless VH-02 says otherwise. Research targets T1/T2 (`09_…` L7) are review or trim points. |
| How long trends last | Jegadeesh & Titman [R5]: momentum profits over 3–12 months, partly dissipating over the next two years. Moskowitz, Ooi & Pedersen [R1]: persistence 1–12 months, then partial reversal. | A **time stop** inside 1–3 months matches both the literature and SI2601's 1W/1M/3M horizons (`09_…` L13). |
| Overnight and event gaps | Gaps tend to continue, not fill [R45]. A resting stop cannot protect across an overnight earnings gap (INFERRED). | Earnings are an explicit policy (VH-09). Size so that a gap through the stop is survivable (§7.4). |
| Earnings | The announcement window carries a positive premium [R16]; post-announcement drift is gone in large caps [R14]. | Holding through earnings has a positive mean but fat tails. Test hold / reduce / exit (VH-09). |
| Judging exits | V1 S186: protective exits look terrible on raw P&L but saved +105 bps/trade against holding (PROVEN-V1, `04_…` §5). | Every exit is judged against **hold-to-plan on the same entries**, never against other exits' raw P&L. |

### 5.2 Default exit contract to test: X1 (PROPOSED)

| Element | Rule | Pre-registered variants (≤ 2 each) |
|---|---|---|
| Initial stop | entry − m·ATR20; or below the lowest low of the prior 10 sessions, if that is tighter but at least 1·ATR | m ∈ {2, 3} |
| Stop type | end-of-day check (exit at the next open if the close < stop), plus a resting disaster stop at entry − 2m·ATR20 | Kaminski & Lo's point that lower-frequency checks can help [R39] motivates the end-of-day form |
| Trail | chandelier: highest close since entry − m·ATR20; ratchets up only | same m |
| Time stop | exit at the next open after H sessions from the signal date, unless the trail is above entry + 1R; then allow up to 2H | H ∈ {21, 63} (≈ 1M, 3M) |
| Profit target | none on the core position | challenger X2: 1/3 at +2R or research T1 |
| Research invalidation (`09_…` L6) | if a validated invalidation level is tighter than the ATR stop, use it and log `LEVELS_INCONSISTENT` when sources disagree | no variant |
| Never-green cut (optional) | VH-12 only | — |
| Event | per VH-09 | — |

**Controls for every exit test:**

- **X0:** hold to horizon H with no stop (pure hold).
- **X2:** stop + fixed target 2R.
- **X3:** the V1-like capped ladder: 20% at +1R, 80% at +2R. This is a **negative control** that should lose its right tail.

---

## 6. Market-condition filters the orchestrator can use

| Filter | Definition (PROPOSED) | Evidence for | Evidence against / when it fails | Recommended use |
|---|---|---|---|---|
| **Index trend** | SPY close vs its 200-day SMA (XIC for Canadian names); variant: Faber's 10-month SMA [R35] | momentum +0.93%/month after up-markets vs −0.37% after down-markets, 1929–1995 [R20]; trend filters cut drawdowns [R2, R35] | false signals and overstated timing gains [R36]; macro predictors fail out of sample [R46] | permission for **new** entries plus a size multiplier; never a forced exit of open winners (an exit is tested in VH-02, not here) |
| **Volatility regime** | SPY 20-day realized vol percentile vs the trailing 5 years (VIX as a variant) | crashes cluster in high-vol panic states after declines [R19]; volatility-scaling momentum ≈ doubles its Sharpe [R21]; vol targeting raises equity Sharpe and shrinks left tails [R48] | out-of-sample volatility-managed portfolios often underperform [R47]; for bonds, FX and commodities, no Sharpe gain [R48] | size multiplier (×0.5 in the top quintile); block new momentum entries in the "panic state" (market down over 12 months **and** top-quintile vol) |
| Breadth | % of the universe above its 200-day SMA; advance–decline | no peer-reviewed evidence found (UNVERIFIED) | — | **log only** until a registered test exists |
| **Sector / industry relative strength** | industry ETF 6–12-month return vs SPY (skip last month) | industry momentum [R7]; Desk Edge "relative-return first" (`09_…` §2.5) | decay [R23] | ranking and tie-breaking among candidates; it is also the **control** SI2601 must beat (VH-07) |
| Rates / credit stress | high-yield spread, term spread, Fed path | — | "Not a single one would have helped a real-world investor out-predicting the then-prevailing historical equity premium mean" [R46] | **log only.** SI2601's qualitative regime engine already uses them (`09_…` §2.7); do not double-count |

**Power caveat (INFERRED).** A market filter acts on *regime episodes*, not trades. A 25-year US sample holds only about 4–6 major bear episodes (for example 2000–02, 2007–09, 2020, 2022; UNVERIFIED count). No return-improvement claim can reach 95% confidence on that few. VH-04 therefore uses a **risk-reduction bar with return non-inferiority** and an "improves in most episodes" check, backed by the economic prior.

---

## 7. Sizing, portfolio limits and costs for a small Canadian IBKR account

### 7.1 Unknowns that set everything below

Account size, cash vs margin, base currency, permissions and the market-data budget are all unknown. They are operator decisions before S3 (`START_HERE.md`).

PROPOSED working assumptions:
- a **cash** account;
- **CAD base** with a USD sub-balance;
- long/flat only;
- capital C of CAD 10,000–50,000 (illustrative; the operator states the real figure).

### 7.2 Cost model (UNVERIFIED pricing; S13 must replace it with the account's commission reports)

**IBKR Pro Fixed** (search-surfaced listing [R61]; pages returned 403 to fetch):
- **US:** USD 0.005/share, min USD 1.00, max 1% of trade value.
- **Canada:** CAD 0.01/share, min CAD 1.00, max 0.5% of trade value.
- **FX through IdealPro:** about 0.2 bps of value, with a USD 2.00 minimum per order [R62]. Third parties report auto-conversion at about 0.03% [R62] (UNVERIFIED).

**Worked commission examples (INFERRED, arithmetic only):**

| Order | Shares | Commission per side | bps per side |
|---|---:|---:|---:|
| US, $2,000 at $20 | 100 | $0.50 → **min $1.00** | 5.0 |
| US, $5,000 at $20 | 250 | $1.25 | 2.5 |
| US, $2,000 at $5 | 400 | $2.00 | 10.0 |
| CA, CAD 2,000 at $20 | 100 | CAD 1.00 | 5.0 |
| CA, CAD 2,000 at $5 | 400 | CAD 4.00 | 20.0 |
| CA, CAD 2,000 at $2 | 1,000 | CAD 10.00 (= the 0.5% cap) | **50.0** |
| FX: convert USD 2,000 | — | **min USD 2.00** | 10.0 (per conversion) |

**Planning round-trip totals (INFERRED; spread and slippage buckets to be measured in S17):**

| Bucket | Commission RT | Spread paid | Slippage (stops, opens) | **Round trip** |
|---|---|---|---|---|
| Liquid US ($20+, 20-day median dollar volume > $50M), $2–5k orders | 5–10 bps | 2–10 bps | 5–10 bps | **~15–30 bps** |
| US small/mid ($5–20, $5–20M/day) | 10–20 bps | 10–40 bps | 10–20 bps | **~30–80 bps** |
| Canadian low-priced (< $5) or thin | 40–100 bps | 40–150 bps | 20–40 bps | **~100–300 bps** |

Regulatory pass-through fees on US sells (SEC fee, FINRA TAF) are small; their current rates are UNVERIFIED.

**PROPOSED cost-model rules:**
- per-share, per-order and per-currency aware;
- a 2× stress scenario on spread and slippage for every card;
- costs versioned (`cost_model_id`, `07_…` T4);
- reconciled monthly against IBKR commission reports and the cash ledger (V1 fee-truth lesson).

**FX policy (PROPOSED; master prompt §64):**
- no automatic per-trade conversion;
- convert in blocks of at least USD 10,000, or keep a standing USD balance, so the USD 2 minimum stays below 2 bps;
- report P&L in both the trade currency and CAD.

### 7.3 Minimum order size and the slot count (INFERRED)

- To keep commission at or below ~5 bps per side under the USD 1 minimum, orders should be at least ~USD 2,000. For Canadian names under $5, per-share costs dominate whatever the size.
- With C ≈ CAD 20,000 and a 5–10% cash buffer, that allows about **6–8 slots** at ~USD 2k each.
- Small-cap single-stock volatility is high (40–80%/year, INFERRED). With 5–8 positions at a pairwise correlation near 0.3, portfolio volatility will be roughly 20–35%/year. The pilot risk envelope must accept that, or use ETF vehicles (VH-11).

### 7.4 Baseline sizing and portfolio limits (PROPOSED; each limit is a damage bound, not a strategy, per `05_…` §6.3)

| Limit | Default | Rationale |
|---|---|---|
| Risk per trade (entry − stop) × shares | **0.5% of equity** (range 0.25–1.0%) | equal-risk baseline; full Kelly bets are "very large … very risky in the short term" [R50]; never more than ¼ Kelly, and only after the edge is measured (INFERRED) |
| Gap allowance | size so that a **2× stop-distance gap** still loses ≤ 1.5% of equity | resting stops cannot protect across gaps [R45] |
| Position notional cap | 20% of equity | concentration |
| Liquidity cap | ≤ 1% of 20-day median dollar volume | exit capacity under stress |
| Max positions | 5–8 (set from C, §7.3) | per-order minimum commission |
| Max per industry (SI2601 industry or GICS) | 2 positions and 35% of gross | SI2601 names in one industry share an ETF factor (`09_…` §12) |
| Total open risk (sum of risk-at-stop) | ≤ 4% of equity | portfolio heat |
| Cash buffer | ≥ 5–10% | fees, FX, T+1 timing |
| Market-regime multiplier | from VH-04 | — |
| Drawdown brakes | new entries halved at −10% from the equity peak and stopped at −15%, pending review | damage bound |

Baselines that every sizing scheme must beat: **equal-dollar** (1/N; hard to beat out of sample, with ~3,000 months of data needed for 25 assets [R49]) and **inverse-volatility**. VH-10 tests them.

### 7.5 Account rules to verify in S3/S13 (UNVERIFIED, memory)

- US and Canadian equity settlement moved to T+1 in May 2024. This affects cash-account reuse of sale proceeds.
- The FINRA pattern-day-trader rule may apply to margin accounts trading US securities. A swing system can still trigger it when a stop fires the same day as the entry. Check how IBKR Canada applies it, and whether the rule itself has since changed.
- Cash-account free-riding and good-faith rules.

### 7.6 Tax flag (not advice; for the operator's accountant)

- **Superficial loss rule:** a capital loss is denied if the same property is bought within 30 days before or after the sale by you or an **affiliated person**. Bank guidance notes say this can include one's own RRSP, RRIF and TFSA [R64]. Velocity must log every lot (ACB, dates, account) so a superficial-loss detector can run.
- **Frequent trading:** it may be treated as business income. The CRA has assessed TFSAs found to be "carrying on a business", making their gains taxable [R65]. A systematic swing bot inside a TFSA is exactly the profile to ask a professional about.
- **US dividends:** in a TFSA they bear US withholding tax, while RRSPs are treaty-exempt. UNVERIFIED (memory).

---

## 8. The key design insight: calibrate the rules on long history, then transfer them to SI2601

### 8.1 Why separate the questions (power, INFERRED; computed in the scratch file `power.py`)

| Question | Unit | Effect | Units needed | Calendar |
|---|---|---|---|---|
| **A.** SI2601 industry-rank IC | weekly run | IC 0.10 | 87 runs | ≈ 1.7 years (`09_…` §13) |
| **A.** SI2601 stock-pick alpha vs industry ETF | weekly run | 10%/year | many decades | not provable in the build window (`09_…` §13) |
| **A.** SI2601 research zone vs next open (paired) | event | 1% | 198–549 events | 28–78 weeks (`09_…` §13) |
| **B.** Any entry, exit or filter rule vs control, paired, on broad history | signal date (clustered, ρ = 0.3, ≥ 20 events/date, per-event SD 4%) | 0.5% / 0.25% | ~150–220 / ~620–880 dates | **available now:** ~5,000+ trading dates since 2005 |
| Live/paper per-trade edge | trade | +1% (SD 8%) | ~500 trades | 5–10 years at 50–100 trades/year |

**Conclusion (INFERRED):**
- For (B), statistical power is **not** the constraint; overfitting and transfer are.
- For (A), power is the constraint, and no amount of coding speeds it up.
- So the orchestrator's rules should be decided on (B) evidence. (A) is monitored with anytime-valid methods.

### 8.2 The calibration pipeline (PROPOSED)

1. **Data (S5).** Survivorship-free US daily OHLCV with delisting returns, corporate actions, point-in-time index membership and a point-in-time earnings calendar. Plus industry ETF histories and SPY.
   - Norgate Data is one candidate: US stocks back to 1950 including delisted names, and historical index constituents (S&P 500 since 1967, Russell 3000 since 1990) [R63].
   - **Canadian coverage is UNVERIFIED** for that vendor. Canadian tests are a later, separately labelled step.
   - If no delisting data exists, every result is labelled `SURVIVORSHIP_BIASED` (master prompt §34; `07_…` §6.1).
2. **Universes.**
   - **U-B (broad):** US common stocks with a point-in-time price ≥ $5, 60-day median dollar volume ≥ $10M and market cap ≥ $300M.
   - **U-L (look-alike):** U-B reweighted by propensity score to match the SI2601 candidate profile measured in S2: price, market cap, volatility, liquidity, theme/industry, drawdown from the 52-week high ("reset" stage) and 6–12-month momentum.
   - **U-S:** SI2601 candidates as published in archived runs (`known_at`).
3. **Time splits.**
   - Development: 2000–2014. Validation: 2015–2019.
   - **Sealed holdout:** 2020-01 → 2026-06. It is opened **once** per locked contract (`07_…` V4).
   - Inside development, use purged and embargoed walk-forward folds plus CPCV paths, with an embargo at least as long as the longest holding period (63 sessions) [R54].
4. **Run the registered cards** VH-01…04 and 08–12 on U-B (confirmatory) and U-L (transfer check). Apply Holm correction within each family, and report the deflated Sharpe and PBO (§9).
5. **Lock "orchestrator contract v1".** Hash the rule set, parameters and cost model, and write a release receipt naming the exact contract validated. This is V1's replay ↔ live parity rule (`01_…` §13.2 rule 1).
6. **Transfer to SI2601 in shadow (S16).**
   - From the first archived run, every SI2601 candidate gets the locked decision plus the E0/X0 arms and matched controls. Shadow sends no orders, so it can start before the broker work finishes (`02_…` §2, proposed change 1).
   - **Before** that run (in S8, with VH-01), measure the share of SI2601 candidates admitted by the trend filter (VH-01, §0 item 9).
7. **Evaluate forward:**
   - **(i) Non-inferiority of the rules on SI2601:** the rule effect on U-S stays ≥ the broad-history estimate − margin. Monitored with a betting e-process [R59].
   - **(ii) The A main effect with the rules held constant** (VH-05).
   - **(iii) The interaction is exploratory.** Report a precision-weighted (shrunk) estimate: broad-history prior plus SI2601 data.

### 8.3 Matched controls for question A (PROPOSED)

- For each SI2601 stock candidate on run date *t*, draw **5 controls** from the same industry (the industry ETF's holdings or GICS industry).
  - They must sit in the same terciles of market cap, 6-month momentum and 60-day volatility.
  - They must not have appeared in SI2601 in the prior 8 weeks.
- Apply **identical** rules (both factorial columns). The selection effect is SI2601 minus the mean of its controls, measured as buy-and-hold abnormal return against matched control firms. This follows Barber & Lyon's finding that index-benchmarked long-horizon tests are misspecified and control-firm matching fixes it [R58].
- At the industry level, compare SI2601's top-3 industries' ETFs with the top-3 by plain industry momentum (VH-07).

### 8.4 The interaction, honestly (INFERRED)

- An interaction half the size of a main effect needs about **16 times** the sample [R60]. On the SI2601 tape that means years.
- So Velocity does **not** gate deployment on proving that the rules work *better* on SI2601 names.
- It gates on: (a) the rules passing on broad history and U-L; and (b) no significant sign reversal on SI2601 names (a sequential non-inferiority check).

### 8.5 What would change the plan

- **If no (B) rule beats next-open + hold-to-horizon on broad history:** the orchestrator ships the simplest contract (E0 entry, trend permission if VH-01 passed, X1 exit if VH-02 passed) and spends no complexity budget elsewhere (master prompt §72).
- **If the trend filter admits under ~25% of SI2601 candidates:** the "buy strength" literature and SI2601's "buy reset" philosophy are in direct conflict. The operator must choose the philosophy before S11 (§13 Q6); Velocity should not paper over it with clever entries.

---

## 9. Backtest-overfitting defences and the trial budget

### 9.1 Toolkit (each is mandatory where marked)

| Tool | What it does | When Velocity uses it | Source |
|---|---|---|---|
| **Deflated Sharpe ratio** | corrects a Sharpe for selection among N trials and for non-normal returns | **every** reported strategy Sharpe, with N = all variants ever run on that tape | [R51] |
| **PBO via combinatorially symmetric cross-validation (CSCV)** | estimates the probability that the in-sample winner underperforms out of sample | whenever ≥ 2 configurations are compared | [R52] |
| **Purged and embargoed k-fold; CPCV** | removes label overlap and leakage; gives a distribution of out-of-sample paths | all walk-forward work on multi-day labels | [R54]; `07_…` V3 |
| **Minimum backtest length** | the number of trials a sample can afford | budget-setting (§9.3) | [R53] |
| **Reality Check / SPA** | tests whether the best of many rules beats a benchmark | any family of more than 3 rules | [R33, R34] |
| **Harvey–Liu haircut** | nonlinear multiple-testing haircut; marginal Sharpes are penalized most | the headline Sharpe in readiness reports | [R55] |
| **t > 3 for factor-like claims** | a higher hurdle for new "factors" | any new cross-sectional signal | [R26] |
| **Multi-signal bias** | combining the best k of n signals ≈ picking the best of nᵏ; random signals combine into "significant" backtests | **no** in-sample-selected signal combinations; combination stays an S10 challenger only (`03_…`) | [R56] |
| **Publication haircut** | post-publication returns ~58% lower | planning: assume ≤ 50% of the published effect | [R23] |
| **Clustered inference** | firm/time correlation biases OLS standard errors | week (and week × industry) clustering; cluster bootstrap | [R57] |
| **Long-horizon abnormal returns** | control-firm matching; skewness-adjusted t or calendar-time portfolios | SI2601 selection tests (VH-05) | [R58] |
| **Anytime-valid monitoring** | betting confidence sequences; peeking is allowed | every shadow and paper read (V1: 0/400 false alarms) | [R59]; PROVEN-V1 `01_…` §6 |

### 9.2 The luck table (computed, INFERRED from [R53]'s approximation)

This is the expected maximum *annualized* Sharpe among **N** strategies with **zero** true edge, observed over **Y** years. A real strategy must clearly exceed it.

| N trials \ Y years | 1 | 1.5 | 2 | 5 | 10 | 20 |
|---|---:|---:|---:|---:|---:|---:|
| 5 | 1.19 | 0.97 | 0.84 | 0.53 | 0.38 | 0.27 |
| 10 | 1.57 | **1.29** | 1.11 | 0.70 | 0.50 | 0.35 |
| 20 | 1.90 | 1.55 | 1.34 | 0.85 | 0.60 | 0.43 |
| 45 | 2.24 | 1.83 | 1.58 | **1.00** | 0.71 | 0.50 |
| 100 | 2.53 | 2.07 | 1.79 | 1.13 | 0.80 | **0.57** |
| 1,000 | 3.26 | 2.66 | 2.30 | 1.46 | 1.03 | 0.73 |

- Sanity check: N = 45 over 5 years gives 1.00. That reproduces the paper's statement that 5 years of data afford no more than 45 variants before a Sharpe of 1 is expected from luck [R53].
- **Reading for SI2601 (INFERRED):** with ~1.5 years of weekly runs and only 10 hypotheses, a Sharpe of about 1.3 is luck. Early SI2601 results are therefore **exploratory by construction**.

### 9.3 Trial budget (PROPOSED; ratify in `DECISIONS.md`)

| Tape | Budget | Consequence |
|---|---|---|
| Broad history, development period (U-B/U-L, 2000–2014) | **≤ 30 registered variants in total** in year 1, across all cards; ≤ 3 per card | the expected best null Sharpe over ~15 years is ≈ 0.48 at N = 30 (computed); the deflated Sharpe uses N = 30 even when fewer were run |
| Validation (2015–2019) | only the variants that pass development; **no new variants** | a failed validation kills the variant |
| Sealed holdout (2020-01 → 2026-06) | **one look** per locked contract | any later change needs a disjoint forward period |
| SI2601 tape (forward) | **≤ 5 confirmatory hypotheses** in the first 18 months (VH-05, VH-06, VH-07, VH-11, and non-inferiority of contract v1) | everything else is exploratory; at ≥ 10 hypotheses on one tape, a pass is exploratory until confirmed forward (V1 S183 rule) |
| Parameter search | **banned**: no optimizers or grid/genetic search over continuous parameters | literature defaults (200-day, 12-1 month, ATR20, 2–3×ATR, 21/63 sessions) with ≤ 3 pre-declared values |

### 9.4 Pre-registration mechanics (PROPOSED, V1 practice)

1. Write the card (§10) and **hash-commit** it to `STUDY_REGISTRY` before any data are touched.
2. Freeze the analysis code and the cost model ID.
3. Record the tape-reuse count.
4. Run once, and record pass **or** fail. A failure stays in the registry, and in the dead-end registry keyed by subject (`01_…` §6).
5. A retrospective or modified study is labelled exploratory.

---

## 10. Pre-registration cards (ranked)

**Common definitions (PROPOSED, apply to all cards unless overridden):**

- **Clock:** decisions after the close on point-in-time daily bars. Orders for the next session. Times are in UTC with exchange-time metadata (master prompt §9).
- **E0 (entry control):** buy at the next session open after `known_at`.
- **X0 (exit control):** hold to horizon H with no stop. **X1:** the exit contract in §5.2.
- **Cost:** model C1 (§7.2) plus a 2× stress.
- **Metric:** *net excess return* = net trade return minus the matched industry ETF (or SPY) return over the same dates.
- **Units and intervals:** the independent unit is the **signal week** unless stated. Intervals use a week-clustered bootstrap with a week × industry robustness check. Both chronological halves must agree in sign.
- **Pass also requires:** a deflated Sharpe ≥ 0.95 at the tape's trial count, and a holdout with the same sign at ≥ 50% of the in-sample effect. Families are Holm-corrected.

---

### VH-01 · Trend-state permission (rank 1)

| Field | Content |
|---|---|
| Hypothesis | Admitting candidates only when the stock is in an uptrend raises net excess return per trade and cuts drawdown, compared with admitting every candidate. |
| Rationale | Time-series momentum [R1, R2], including in single stocks [R4]; moving-average distance [R9]; cross-sectional momentum [R5]. V1's only passing study (daily 28-day trend, S180), and with-trend −7.9 vs counter-trend −53.9 bps (PROVEN-V1, `04_…` §6). Counter-evidence: weak per-asset predictability [R3]. |
| Data | Survivorship-free daily OHLCV; ETF and SPY returns; for U-S, the archived SI2601 runs. |
| Universe | U-B (confirmatory), U-L (transfer); U-S shadow (non-inferiority). |
| Signal | `TREND_UP = close > SMA200 AND return(t−252, t−21) > 0`. Variants: v2 = SMA50 > SMA200 only; v3 (recovery, used only if SI2601 admission < 25%) = close > SMA50 AND SMA50 rising over 20 sessions. |
| Entry order | E0 (MOO), to isolate the filter. |
| Exit | X0 with H = 21 (primary) and 63 (secondary); robustness under X1. |
| Controls | all candidates unfiltered; a **placebo filter** admitting the same fraction at random within each week; SPY; the matched industry ETF. |
| Primary metric | refused-minus-admitted mean net excess return per candidate (a gate stays only if what it refuses is worse; V1 lesson). Secondary: portfolio MaxDD, CVaR5, right-tail share. |
| Independent unit | signal week. |
| Minimum sample and power | U-B: per-event SD ~8% at 21 sessions; week-clustered SD ~2–3% → **~150–220 weeks** for a 0.5% difference (available: ~1,300). U-S: ~200–550 events → 28–78 weeks (`09_…` §13). |
| Pass | admitted − refused ≥ +0.5% per 21-session trade net, CI excludes 0; MaxDD of the filtered book ≥ 20% lower; the placebo shows no effect; halves, holdout and deflated Sharpe as in the common definitions. **Also report the SI2601 admission rate.** |
| Kill | CI includes 0, a half flips sign, or the holdout is negative. |
| Overfitting risk | **LOW**: literature defaults, ≤ 3 variants. |
| Sprint | S8 (broad), S11 (contract), S16 (SI2601 non-inferiority). |

### VH-02 · Exit shape: let winners run vs targets vs hold (rank 2)

| Field | Content |
|---|---|
| Hypothesis | On identical entries, X1 (ATR stop, chandelier trail, time stop, no target) gives higher net expectancy and a fatter right tail than the X2 fixed 2R target, is non-inferior to X0 hold-to-horizon on return, and is better on CVaR. |
| Rationale | Momentum persistence [R1, R5]; profits concentrated in a few trades [R38]; the disposition cost of selling winners early [R42]; stops add value only under trending returns [R39] and mostly reduce risk on stocks [R40]; V1's +90 bps cap (PROVEN-V1, `05_…` §7.2). |
| Data / Universe | as VH-01; U-B and U-L. |
| Signal | entries admitted by VH-01 (if VH-01 fails: all candidates). |
| Entry order | E0. |
| Exit arms | **X1** (m ∈ {2, 3}; H ∈ {21, 63}) · **X0** hold · **X2** stop + 2R target · **X3** V1-like capped ladder (negative control) · X4 stop only, no trail. |
| Controls | X0 (primary); X3 must show a truncated right tail (a positive control that the tail metric works). |
| Primary metric | paired per-trade net return: X1 − X2, and X1 − X0. Secondary: right-tail share, payoff ratio, CVaR5, time in market. |
| Independent unit | entry week. |
| Minimum sample and power | paired SD of the difference 4–8% → 283–1,130 independent trades for 1% / 0.5%; with a design effect of 2–3, ~600–3,400 trades. U-B supplies this within a few years of history. |
| Pass | X1 − X2 ≥ +0.5% per trade with CI excluding 0; X1 ≥ X0 − 0.25% (non-inferior); X1 CVaR5 better than X0; halves, holdout, deflated Sharpe. |
| Kill | X2 beats X1 in both halves (targets are right for these names), or X1 < X0 − 0.25%. |
| Overfitting risk | **MEDIUM**: m and H. Capped at 4 cells (2 × 2). |
| Sprint | S7 (exit engine in the backtester), S8, S11. |

### VH-03 · Pullback-limit entry vs next open (rank 3)

| Field | Content |
|---|---|
| Hypothesis | For trend-admitted candidates, a limit buy at L = max(SMA20, close − 1·ATR20), good for 5 sessions, beats E0 on intention-to-treat net return under the same exit contract. |
| Rationale | Non-news dips revert [R6, R13]; a smaller R improves size efficiency (INFERRED). Counter: limit-order adverse selection [R43]; missed big winners [R38]; short-term momentum in liquid stocks [R11]; V1 entry filters failed (PROVEN-V1). The prior is **genuinely two-sided**. |
| Data / Universe | U-B, U-L; shadow on U-S. |
| Level definition | L as stated. Variant v2: L = SMA20 only. |
| Entry order | LMT GTD 5 sessions. Fill rule: low ≤ L − 1 tick; an open below L fills at the open. |
| Exit | X1 (the VH-02 winner), timed from the **signal date**. |
| Controls | E0 on the same candidate; **E0-delay** (buy at the open 5 sessions later; separates the level from the waiting). ITT arms: unfilled → cash (a) or → MOO at expiry (b). |
| Primary metric | paired ITT net return per candidate (rule − E0). Also print the fill rate and the 21-session return of unfilled candidates. |
| Independent unit | signal week. |
| Minimum sample and power | paired SD 3–5% → 283–785 events for 0.5%; week-clustered ~150–220 weeks on U-B. SI2601: 28–78 weeks for 1%. |
| Pass | ITT gain ≥ +0.3% per candidate net with CI excluding 0 under **both** ITT arms; fill rate ≥ 40% (else it is a filter, not an entry); unfilled candidates do not outperform filled ones by more than the gain. Halves, holdout. |
| Kill | ITT gain ≤ 0 → E0 stays the entry. |
| Overfitting risk | **MEDIUM–HIGH** (level definitions are endless): capped at 2 variants; family {VH-03, VH-08} Holm-corrected. |
| Sprint | S8 (fill model in S7), S11. |

### VH-04 · Market-condition risk filter (rank 4)

| Field | Content |
|---|---|
| Hypothesis | Blocking **new** entries when SPY < its 200-day SMA, and halving size when SPY's 20-day realized vol is in the top quintile of the trailing 5 years, cuts portfolio MaxDD and monthly CVaR5 by ≥ 25% while giving up ≤ 10% of annualized net return. |
| Rationale | Momentum pays after up-markets and loses after down-markets [R20]; panic-state crashes [R19]; volatility scaling [R21, R48]; trend filters [R35]. Counter: [R36, R46, R47]. |
| Data / Universe | U-B portfolio simulation with **fixed slots** (6–8) to mimic a small account; SPY history. |
| Signal | as stated; variant v2 uses VIX in place of realized vol. |
| Entry / Exit | E0 or the VH-03 winner; X1. |
| Controls | the same system unfiltered; a **placebo** blocking the same share of days at random, block-randomized by month. |
| Primary metric | MaxDD, monthly CVaR5, Calmar; annualized net return (non-inferiority); per-episode table. |
| Independent unit | **regime episode** (effective n is small; §6 caveat). |
| Minimum sample and power | low power for return effects (~4–6 bear episodes in 25 years, INFERRED). The bar is therefore risk reduction plus **improvement in ≥ 3 of 4 major episodes** plus the economic prior. |
| Pass | MaxDD and CVaR5 ≥ 25% better; return ≥ 90% of the unfiltered system; placebo worse than the filter; holdout consistent. |
| Kill | risk reduction < 10%, or return < 80% of the unfiltered system. |
| Overfitting risk | **MEDIUM**: thresholds fixed at 200-day and top quintile; ≤ 2 variants. |
| Sprint | S8, S12 (risk engine). |

### VH-05 · SI2601 selection value with the rules held constant (rank 5; start in shadow at once)

| Field | Content |
|---|---|
| Hypothesis | Under the locked orchestrator contract, SI2601 stock candidates earn higher net returns than matched non-SI2601 controls and than their industry ETF. |
| Rationale | Master prompt §37 ablation. Research ratings show gross but not net value [R17], and add value only alongside favourable momentum/value [R18]. The prior is modest. |
| Data | archived weekly runs with `known_at`; control and ETF bars. |
| Universe | U-S vs matched controls (§8.3). |
| Signal | publication in an archived run plus the contract's permission. |
| Entry / Exit | contract v1, and the E0/X0 simple-rules arm (the full 2×2 of §2.2). |
| Controls | 5 matched controls per pick; the industry ETF; SPY. |
| Primary metric | per-run mean of (pick − matched-control mean), net, at a 21-session horizon; 63 secondary. Buy-and-hold abnormal return with skewness-adjusted inference [R58]. |
| Independent unit | weekly run (non-overlapping 1M cohorts, or HAC errors). |
| Minimum sample and power | stock-level alpha needs many years (`09_…` §13). This is an **anytime-valid monitor** [R59] with an exploratory label until 87+ runs. |
| Pass | the e-process for "SI2601 − controls > 0" crosses 20 (α = 0.05), with a stable sign in both halves of the runs. |
| Kill | the e-process against crosses 20, or the interval after 104 runs is ≤ 0. Then SI2601 stays a universe filter with **no** ranking weight. |
| Overfitting risk | **LOW** in design (no tuning); the risk is impatience (peeking without the e-process). |
| Sprint | S6 (contract), S16 (start), S19 (review). |

### VH-06 · SI2601 research buy zone vs next open (rank 6; shadow, paired)

| Field | Content |
|---|---|
| Hypothesis | When a validated S2601/SF2601 entry zone exists (`09_…` §14.3 checks pass), a limit order inside the zone beats E0 on the same candidate, intention to treat, net, under the same exit contract. |
| Rationale | The operator's goal; research ratings help when combined with momentum [R18]; adverse-selection risk [R43]. |
| Data | archived reports with reference price and `as_of`; parsed zones; daily bars. |
| Universe | U-S only (there is no history before the archive). |
| Level definition | zone [low, high] from L5. Order: LMT at the zone midpoint, GTD until guidance expiry (10 sessions, 2×ATR drift or an event; `09_…` §14.3). |
| Exit | contract v1, from the signal date. |
| Controls | E0 on the same candidate; VH-03's L as a second comparator (does the **research** level beat a **mechanical** level?). |
| Primary metric | paired ITT net return per candidate (zone − E0). |
| Independent unit | event, clustered by weekly run. |
| Minimum sample and power | 1% → 198–549 events (**28–78 weeks**); 0.5% → 113–314 weeks (`09_…` §13). |
| Pass | the e-process for "zone − E0 > 0" crosses 20 before week 78, with a stable sign. |
| Kill | it crosses 20 against, or the week-78 interval is centred ≤ 0. Then zones become **features only**, never order prices. |
| Overfitting risk | **LOW** (no tuning), but the evidence is slow; exploratory until n is reached. |
| Sprint | S6 (parser), S16. |

### VH-07 · SI2601 industry rank vs plain industry momentum (rank 7)

| Field | Content |
|---|---|
| Hypothesis | SI2601's weekly industry Gem rank has a positive Spearman IC with next-month industry-ETF excess return over SPY **beyond** 6–12-month industry momentum (partial IC > 0). |
| Rationale | Industry momentum is a free, decades-long baseline [R7]; SI2601 must beat it to earn a ranking role. Desk Edge already says "relative-return first" (`09_…` §2.5). |
| Data | weekly runs; the industry → ETF map (`09_…` §2.5); ETF prices. The historical **baseline** (industry momentum on ETFs, 2006–2026) is testable now. |
| Universe | SI2601 industries with a usable ETF proxy (flag the imperfect ones, `09_…` §2.5). |
| Signal | Gem rank vs momentum rank (6–12-month, skip the last month). |
| Entry / Exit | portfolio test: equal-weight the top-3 ETFs by Gem vs the top-3 by momentum, monthly rebalance, E0/X0. |
| Controls | the industry-momentum top 3; equal-weight all mapped ETFs; SPY. |
| Primary metric | mean partial IC per run; secondary: net return difference (Gem top 3 − momentum top 3). |
| Independent unit | weekly run (non-overlapping 1W cohorts primary). |
| Minimum sample and power | IC 0.10 → **87 runs (~1.7 years)**; IC 0.20 → 22 runs (`09_…` §13). |
| Pass | mean partial IC > 0 with CI excluding 0 at the planned n, or the e-process crosses 20. |
| Kill | partial IC ≤ 0 at 87 runs → industry momentum, not the Gem, drives industry weighting. |
| Overfitting risk | **LOW**. |
| Sprint | S8 (momentum baseline on ETFs), S16 (forward). |

### VH-08 · Breakout stop-entry vs next open (rank 8)

| Field | Content |
|---|---|
| Hypothesis | For trend-admitted candidates, a buy-stop at the 20-session high + 1 tick (STP LMT capped +1%), good for 10 sessions, beats E0 on intention-to-treat net return. |
| Rationale | 52-week high [R8]; all-time-high trend following [R37, R38]; trading-range break [R29]; gaps run in their direction [R45]; short-term momentum [R11]. |
| Data / Universe | U-B, U-L. |
| Level definition | 20-session high; variant v2: 52-week high. |
| Entry order | STP LMT GTD 10 sessions; gap fills at the open if within the +1% cap, else no fill. |
| Exit | X1 from the signal date. |
| Controls | E0; VH-03 (the same family; Holm across {VH-03, VH-08}). Report how often SI2601 marks the name NO_CHASE at the trigger (`09_…` §14.4). |
| Primary metric | paired ITT net return per candidate; fill rate; slippage vs trigger. |
| Independent unit | signal week. |
| Minimum sample and power | as VH-03. |
| Pass / Kill | as VH-03 (+0.3% ITT gain, both ITT arms, halves, holdout). |
| Overfitting risk | **MEDIUM** (data-snooping history [R30]); ≤ 2 variants. |
| Sprint | S11. |

### VH-09 · Earnings-event policy (rank 9)

| Field | Content |
|---|---|
| Hypothesis | Policy P1 (no new entry within 5 sessions before a scheduled earnings date; hold through earnings only if open profit ≥ 1R, else exit at the prior close) beats P0 (ignore earnings) on per-trade CVaR5 with non-inferior mean net return. P2 (always exit before earnings) is the second comparator. |
| Rationale | The announcement-window premium [R16] argues for holding; no drift after it [R14]; gaps defeat stops (INFERRED, [R45]); master prompt §66 requires the explicit test. |
| Data | a **point-in-time** earnings calendar with BMO/AMC timing. Historical availability from the vendor is UNVERIFIED. |
| Universe | U-B, U-L. |
| Signal / Entry / Exit | VH-01 + E0 + X1, with P0/P1/P2 overlays. |
| Controls | P0; P2. |
| Primary metric | CVaR5 per trade; max single-trade loss; mean net return (non-inferiority margin 0.25%). |
| Independent unit | week (earnings seasons cluster; also cluster by quarter). |
| Minimum sample and power | tail metrics need many events: thousands available on U-B. The mean difference is underpowered (event-day SD is large, INFERRED). |
| Pass | CVaR5 ≥ 20% better and mean ≥ P0 − 0.25%. |
| Kill | otherwise. Then the policy is set by risk-engine judgement and labelled as such. |
| Overfitting risk | **LOW–MEDIUM**. |
| Sprint | S5 (calendar data), S11. |

### VH-10 · Position sizing (rank 10)

| Field | Content |
|---|---|
| Hypothesis | Equal-risk sizing (0.5% of equity to the initial stop, 20% notional cap, gap allowance) improves portfolio CVaR and MaxDD, with non-inferior net Sharpe, versus equal-dollar (1/N) and inverse-volatility sizing, given identical signals and 6–8 slots. |
| Rationale | 1/N is hard to beat [R49]; volatility scaling helps risk assets [R48, R21]; Kelly caution [R50]. Equal-risk sizing is practitioner convention (INFERRED). |
| Data / Universe | U-B portfolio simulation with the §7.2 cost model (minimum commissions bind at small sizes). |
| Signal / Entry / Exit | the VH-01/03/02 winners. |
| Controls | 1/N; inverse-volatility. |
| Primary metric | monthly CVaR5, MaxDD; net Sharpe (bootstrap difference); commission drag. |
| Independent unit | month. |
| Minimum sample and power | Sharpe differences are weakly powered (INFERRED); the decision rests on risk metrics. |
| Pass | CVaR5 or MaxDD ≥ 15% better and Sharpe ≥ the 1/N Sharpe − 0.1. |
| Kill | otherwise → 1/N (simplest) wins by default. |
| Overfitting risk | **LOW** (≤ 2 risk levels: 0.5% and 1.0%). |
| Sprint | S12. |

### VH-11 · Vehicle: industry ETF vs SI2601 named stocks (rank 11)

| Field | Content |
|---|---|
| Hypothesis | For SI2601's top-3 industries, trading the industry ETF under contract v1 gives a higher net Sharpe and lower drawdown than trading the 2–3 named stocks, for a 6–8-slot account. |
| Rationale | Industry momentum explains much of stock momentum [R7]; small-cap idiosyncratic risk and per-share costs (§7.2–7.3). The return difference (stocks − ETF) is SI2601's **stock-selection** value, linking to VH-05. |
| Data / Universe | archived runs; ETF and stock bars. |
| Signal / Entry / Exit | contract v1 applied to both vehicles. |
| Controls | SPY; equal-weight industry ETFs. |
| Primary metric | net Sharpe and MaxDD (vehicle comparison); stock − ETF net return (selection value). |
| Independent unit | weekly run. |
| Minimum sample and power | return differences need years; the risk and cost comparison can be decided sooner (INFERRED). |
| Pass | ETF arm Sharpe ≥ stock arm and MaxDD ≥ 20% lower → ETFs are the default vehicle, with stocks admitted only as VH-05 accrues evidence. |
| Kill | the stock arm dominates on both. |
| Overfitting risk | **LOW**. |
| Sprint | S12 (design), S16 (forward). |

### VH-12 · Never-green time cut (rank 12; exploratory)

| Field | Content |
|---|---|
| Hypothesis | Exiting trades that have not reached entry + 0.5·ATR20 within 10 sessions improves net expectancy vs X1 alone. |
| Rationale | V1's STALL-CUT finding: intraday, 8/8 never-green trades lost on pooled June/July data (PROVEN-V1, `04_…` §7). No equity literature was found (UNVERIFIED). Possibly related to continuous-information momentum [R10] (INFERRED). |
| Data / Universe | U-B, U-L. |
| Signal / Entry / Exit | VH-01 + E0 + X1, with the cut overlay. |
| Controls | X1 without the cut (paired, same trades). |
| Primary metric | paired per-trade net return; right-tail share must not fall. |
| Independent unit | entry week. |
| Minimum sample and power | as VH-02 (paired). |
| Pass | ≥ +0.3% per trade, CI excluding 0, halves, holdout, right-tail share unchanged (±10%). |
| Kill | otherwise. |
| Overfitting risk | **HIGH** (threshold × window): **one** variant only; counted against the budget. |
| Sprint | S11. |

---

## 11. Recommended test order

| Order | When (`02_…` schedule) | What | Why first |
|---|---|---|---|
| 0 | S2–S6, weeks 2–9 | Ratify this file's cards, bars and trial budget in `DECISIONS.md`; hash them into `STUDY_REGISTRY` **before** data arrive. Start archiving every SI2601 run byte-for-byte (`09_…` §15). | Pre-registration only counts if it comes first; the SI2601 clock starts at the first archived run. |
| 1 | S7, weeks 9–11 | Backtester with ITT accounting, the §4 fill model, the §7.2 cost model and the X1 exit engine; known-answer tests. | Every card depends on it (Gate C). |
| 2 | S8, weeks 12–14 | **VH-01**, then **VH-02** (on VH-01 entries), then **VH-04**; plus the VH-07 industry-momentum baseline on ETFs and the SI2601 admission rate. | Strongest priors, lowest overfitting risk, and the answer to "is there a simple contract?" (Gate D). |
| 3 | S11, weeks 18–19 | **VH-03** and **VH-08** (entry family, Holm), **VH-09**, **VH-12**. Lock **contract v1**; open the holdout once. | Entries are secondary and riskier; they must beat E0 under the already-chosen exit. |
| 4 | S12, weeks 19–20 | **VH-10**, the **VH-11** design; risk-engine limits from §7.4. | Sizing changes risk, not edge; decide it on the final signals (Gate F). |
| 5 | S16 shadow, from ~week 21 (or as early as the `02_…` proposal allows) | **VH-05**, **VH-06**, **VH-07** forward with e-processes; non-inferiority of contract v1 on SI2601. | Calendar-bound; the earlier the start, the sooner the answer. |
| 6 | S19 readiness, ~week 34 | Report: broad-history results with the holdout, the deflated Sharpe and PBO; SI2601 monitors labelled exploratory unless they have crossed. | Readiness rests on (B) evidence plus (A) monitoring; live P&L cannot decide it (§0 item 11). |

**The five to test first:** VH-01, VH-02, VH-03, VH-04 on broad history, and VH-05 started forward in shadow on day one of S16 (or earlier).

---

## 12. What we will NOT do

| We will not | Because |
|---|---|
| Scalp intraday or day trade; use minute-bar entries | V1's ~14 bps of direction information vs 16–30 bps of cost (PROVEN-V1, `01_…` §5 R1–R2); the operator's goal is swing trading |
| Use ML or deep learning before the baselines and the candidate-day panel exist | `07_…` §5.1 D1–D4; V1's shuffled-CV AUCs collapsed to coin-flip chronologically (PROVEN-V1) |
| Run uncapped parameter searches, optimizers or genetic indicator searches | minimum backtest length [R53]; multi-signal bias [R56]; the luck table (§9.2) |
| Use an indicator or pattern zoo (RSI, MACD, stochastics, candlesticks, chart-pattern libraries) as triggers | data-snooping corrections [R30, R32]; V1 measured RSI and similar inputs as noise |
| Build entries on post-earnings drift or news sentiment | decayed [R14]; V1's news and sentiment inputs were noise (`01_…` §7) |
| Trade SI2601 levels or verdicts directly as orders | master prompt §12; `09_…` §14.2; levels are advisory, stale and sometimes contradictory |
| Put profit-target caps on the core position (unless VH-02 supports them) | V1's +90 bps cap (`05_…` §7.2); [R38, R42] |
| Short, use leverage or margin borrowing, or trade options/futures | master prompt §40; V1's margin incidents (`01_…` §7) |
| Use Kakushadze–Yu or other many-alpha combinations before there are many validated signals | it degenerates to inverse volatility when signals are fewer than periods (`03_…`); [R56] |
| Time the market with rates, credit or valuation predictors | [R46] |
| Judge rules on raw exit-kind P&L, per-version P&L or paper fills | V1 S186; `04_…` §4; `01_…` §15 |
| Re-score past dates with today's LLM, or build "historical" SI2601 proxies and call them SI2601 | look-ahead by construction (`07_…` §6.11; `09_…` §0 item 2) |
| Change more than one strategy rule per measurement window | V1 R5: release cadence outran evidence cadence |

---

## 13. Open questions (for the operator and the next sessions)

1. **Account facts:** size, cash vs margin, base currency, US/CA permissions, the acceptable maximum drawdown. These set slots, sizing and the cost buckets (§7).
2. **Data vendor and budget:** survivorship-free US data with a point-in-time earnings calendar. Is Canadian coverage needed in phase 1?
3. Do ad-hoc single-ticker reports enter the universe, or only the systematic weekly runs (`09_…` §18 Q4)? This decides the U-S population for VH-05 and VH-06.
4. Is the **industry ETF** acceptable as the default vehicle while SI2601 stock-selection evidence accrues (VH-11)?
5. Confirm the holding window: "days to weeks" maps to H ∈ {21, 63} sessions. Is 63 too long for the operator's intent?
6. **Philosophy:** if VH-01's admission rate shows SI2601 mostly names stocks in downtrends ("reset"), does Velocity follow the momentum evidence (wait for the trend to turn) or SI2601's value/reset thesis? This needs an explicit operator decision. It must not be resolved silently by an entry rule.
7. Ratify the trial budget (§9.3) and the pass/kill bars **before** any data are touched.

---

## 14. Source index

URLs as found on 2026-10-04/09. "(summary)" means the claim was checked against a summary, abstract or secondary write-up rather than the full paper.

**Momentum, trend and anomalies**

- [R1] Moskowitz, Ooi & Pedersen (2012), "Time Series Momentum", *JFE* 104(2). https://papers.ssrn.com/abstract=2089463
- [R2] Hurst, Ooi & Pedersen (2017), "A Century of Evidence on Trend-Following Investing", *JPM*. https://www.aqr.com/Insights/Research/Journal-Article/A-Century-of-Evidence-on-Trend-Following-Investing
- [R3] Huang, Li, Wang & Zhou (2020), "Time Series Momentum: Is It There?", *JFE* 135(3):774–794. https://ideas.repec.org/a/eee/jfinec/v135y2020i3p774-794.html
- [R4] Lim, Wang & Yao (2018), "Time-Series Momentum in Nearly 100 Years of Stock Returns", *JBF* 97:283–296. https://ideas.repec.org/a/eee/jbfina/v97y2018icp283-296.html
- [R5] Jegadeesh & Titman (1993), "Returns to Buying Winners and Selling Losers", *JF* 48(1) (summary). https://alphaarchitect.com/momentum-research-summary/ ; https://knowledge.wharton.upenn.edu/article/recognizing-an-investing-signal-that-defied-wisdom-and-endured/
- [R6] Jegadeesh (1990), "Evidence of Predictable Behavior of Security Returns", *JF* (summary). https://alphaarchitect.com/quantitative-momentum-research-short-term-return-reversal/
- [R7] Moskowitz & Grinblatt (1999), "Do Industries Explain Momentum?", *JF* 54(4):1249–1290. https://ideas.repec.org/a/bla/jfinan/v54y1999i4p1249-1290.html
- [R8] George & Hwang (2004), "The 52-Week High and Momentum Investing", *JF* 59:2145–2176 (summary). https://alphaarchitect.com/the-secret-to-momentum-is-the-52-week-high/
- [R9] Avramov, Kaplanski & Subrahmanyam (2021), "Moving Average Distance as a Predictor of Equity Returns", *Review of Financial Economics* 39(2):127–145. https://ideas.repec.org/a/wly/revfec/v39y2021i2p127-145.html
- [R10] Da, Gurun & Warachka (2014), "Frog in the Pan: Continuous Information and Momentum", *RFS* 27(7):2171–2218. https://ideas.repec.org/a/oup/rfinst/v27y2014i7p2171-2218..html
- [R11] Medhat & Schmeling (2022), "Short-term Momentum", *RFS*. https://repec.cepr.org/repec/cpr/ceprdp/DP15857.pdf ; summary https://alphaarchitect.com/short-term-momentum/
- [R12] Avramov, Chordia & Goyal (2006), "Liquidity and Autocorrelations in Individual Stock Returns", *JF* 61(5):2365–2394. https://ideas.repec.org/a/bla/jfinan/v61y2006i5p2365-2394.html
- [R13] Da, Liu & Schaumburg (2014), "A Closer Look at the Short-Term Return Reversal", *Management Science* 60(3):658–674. https://ideas.repec.org/a/inm/ormnsc/v60y2014i3p658-674.html

**Earnings and analysts**

- [R14] Martineau (2022), "Rest in Peace Post-Earnings Announcement Drift", *Critical Finance Review* 11(3–4):613–646. https://cfr.ivo-welch.info/published/papers/martineau2021rest.pdf
- [R15] UCLA Anderson Review, "Is Post-Earnings-Announcement Drift a Thing Again?" https://anderson-review.ucla.edu/is-post-earnings-announcement-drift-a-thing-again/
- [R16] Frazzini & Lamont (2007), "The Earnings Announcement Premium and Trading Volume", NBER w13090. https://www.nber.org/papers/w13090
- [R17] Barber, Lehavy, McNichols & Trueman (2001), "Can Investors Profit from the Prophets?", *JF* 56(2). https://www.gsb.stanford.edu/faculty-research/publications/can-investors-profit-prophets-security-analyst-recommendations-stock
- [R18] Jegadeesh, Kim, Krische & Lee (2004), "Analyzing the Analysts: When Do Recommendations Add Value?", *JF* 59(3):1083–1124. https://law-journals-books.vlex.com/vid/analyzing-analysts-recommendations-add-value-855673441

**Market states, crashes and volatility**

- [R19] Daniel & Moskowitz (2016), "Momentum Crashes", *JFE* 122(2):221–247. https://www.nber.org/papers/w20439
- [R20] Cooper, Gutierrez & Hameed (2004), "Market States and Momentum", *JF* 59(3):1345–1365. https://academicnewsletter.sufe.edu.cn/info/361185
- [R21] Barroso & Santa-Clara (2015), "Momentum Has Its Moments", *JFE* 116:111–120. https://ideas.repec.org/a/eee/jfinec/v116y2015i1p111-120.html
- [R22] Asness, Moskowitz & Pedersen (2013), "Value and Momentum Everywhere", *JF* 68(3). https://pages.stern.nyu.edu/~lpederse/papers/ValMomEverywhere.pdf

**Replication, decay and costs**

- [R23] McLean & Pontiff (2016), "Does Academic Research Destroy Stock Return Predictability?", *JF*. https://ivey.uwo.ca/media/3775549/pontiff.pdf
- [R24] Hou, Xue & Zhang (2020), "Replicating Anomalies", *RFS* 33(5):2019–2133. https://ideas.repec.org/a/oup/rfinst/v33y2020i5p2019-2133..html
- [R25] Jensen, Kelly & Pedersen (2023), "Is There a Replication Crisis in Finance?", *JF* 78(5):2465–2518. https://www.nber.org/papers/w28432
- [R26] Harvey, Liu & Zhu (2016), "…and the Cross-Section of Expected Returns", *RFS* 29(1):5–68 (doi 10.1093/rfs/hhv059). https://academicnewsletter.sufe.edu.cn/info/353765
- [R27] Novy-Marx & Velikov (2016), "A Taxonomy of Anomalies and Their Trading Costs", *RFS* 29(1):104–147. https://ideas.repec.org/a/oup/rfinst/v29y2016i1p104-147..html
- [R28] Frazzini, Israel & Moskowitz (2018), "Trading Costs", SSRN 3229719. https://papers.ssrn.com/abstract=3229719

**Technical rules and data snooping**

- [R29] Brock, Lakonishok & LeBaron (1992), "Simple Technical Trading Rules and the Stochastic Properties of Stock Returns", *JF* 47(5):1731–1764. https://ideas.repec.org/a/bla/jfinan/v47y1992i5p1731-64.html
- [R30] Sullivan, Timmermann & White (1999), "Data-Snooping, Technical Trading Rule Performance, and the Bootstrap", *JF* 54(5):1647–1691. https://researchonline.lse.ac.uk/id/eprint/119144
- [R31] Lo, Mamaysky & Wang (2000), "Foundations of Technical Analysis", *JF* 55:1705–1765. https://www.nber.org/papers/w7613
- [R32] Park & Irwin (2007), "What Do We Know About the Profitability of Technical Analysis?", *Journal of Economic Surveys* 21(4):786–826. https://ideas.repec.org/a/bla/jecsur/v21y2007i4p786-826.html
- [R33] White (2000), "A Reality Check for Data Snooping", *Econometrica* 68:1097–1126. https://www.econometricsociety.org/publications/econometrica/2000/09/01/reality-check-data-snooping
- [R34] Hansen (2005), "A Test for Superior Predictive Ability", *JBES* 23:365–380. The citation was confirmed by search; no direct URL was verified.
- [R35] Faber (2007), "A Quantitative Approach to Tactical Asset Allocation", *Journal of Wealth Management*; revisited in *JPM* 2018 (summary). https://www.etf.com/sections/index-investor-corner/swedroe-why-financial-trends-persist
- [R36] Zakamulin, market timing with moving averages (summary). https://papers.ssrn.com/abstract=2677212 ; https://www.etf.com/sections/index-investor-corner/swedroe-beware-lure-market-timing
- [R37] Wilcox & Crittenden (2005), "Does Trend Following Work on Stocks?" (Blackstar white paper). https://www.cis.upenn.edu/~mkearns/finread/trend.pdf
- [R38] Zarattini, Pagani & Wilcox (2025), "Does Trend-Following Still Work on Stocks?", SSRN 5084316. https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5084316 ; https://concretumgroup.com/does-trend-following-still-work-on-stocks/

**Exits, stops and behaviour**

- [R39] Kaminski & Lo (2014), "When Do Stop-Loss Rules Stop Losses?", *Journal of Financial Markets* 18:234–254. https://dspace.mit.edu/handle/1721.1/114876
- [R40] Lei & Li (2009), "The Value of Stop Loss Strategies", *Financial Services Review* 18(1):23–51. https://openjournals.libs.uga.edu/fsr/article/view/4933
- [R41] Han, Zhou & Zhu, "Taming Momentum Crashes: A Simple Stop-Loss Strategy" (summary and critique). https://alphaarchitect.com/taming-the-momentum-roller-coaster-fact-or-fiction/
- [R42] Odean (1998), "Are Investors Reluctant to Realize Their Losses?", *JF* 53(5) (CFA digest). https://rpc.cfainstitute.org/research/cfa-digest/1999/05/are-investors-reluctant-to-realize-their-losses-digest-summary
- [R43] Linnainmaa (2010), "Do Limit Orders Alter Inferences about Investor Performance and Behavior?", *JF* 65(4):1473–1506. https://ideas.repec.org/a/bla/jfinan/v65y2010i4p1473-1506.html
- [R44] Lou, Polk & Skouras (2019), "A Tug of War: Overnight versus Intraday Expected Returns", *JFE* 134(1):192–213. https://personal.lse.ac.uk/polk/research/TugOfWar.pdf. Cited for the deferred market-on-close variant: momentum's abnormal returns accrue overnight.
- [R45] Plastun et al., "Price Gap Anomaly in the US Stock Market: The Whole Story". https://repository.up.ac.za/handle/2263/78336

**Market prediction, volatility management and sizing**

- [R46] Welch & Goyal (2008), "A Comprehensive Look at the Empirical Performance of Equity Premium Prediction", *RFS* 21(4):1455. https://nber.org/papers/w10483
- [R47] Moreira & Muir (2017), "Volatility-Managed Portfolios", *JF* 72(4):1611–1644, https://www.nber.org/papers/22208 ; Cederburg, O'Doherty, Wang & Yan (2020), *JFE* 138:95–117 (summary), https://alphaarchitect.com/does-portfolio-timing-based-on-volatility-signals-outperform-buy-and-hold/
- [R48] Harvey, Hoyle, Korgaonkar, Rattray, Sargaison & Van Hemert (2018), "The Impact of Volatility Targeting", *JPM* 45(1):14–33. https://people.duke.edu/~charvey/Research/Published_Papers/P135_The_impact_of.pdf
- [R49] DeMiguel, Garlappi & Uppal (2009), "Optimal Versus Naive Diversification", *RFS* 22(5):1915–1953. https://ideas.repec.org/a/oup/rfinst/v22y2009i5p1915-1953.html
- [R50] MacLean, Thorp & Ziemba, "Good and Bad Properties of the Kelly Criterion". https://www.stat.berkeley.edu/~aldous/157/Papers/Good_Bad_Kelly.pdf

**Overfitting and inference**

- [R51] Bailey & López de Prado (2014), "The Deflated Sharpe Ratio", *JPM* 40(5):94–107. https://papers.ssrn.com/abstract=2460551
- [R52] Bailey, Borwein, López de Prado & Zhu (2017), "The Probability of Backtest Overfitting", *Journal of Computational Finance*. https://papers.ssrn.com/abstract=2326253
- [R53] Bailey, Borwein, López de Prado & Zhu (2014), "Pseudo-Mathematics and Financial Charlatanism", *Notices of the AMS*, May 2014. https://scholarworks.wmich.edu/math_pubs/40/
- [R54] López de Prado (2018), *Advances in Financial Machine Learning*, Wiley, ch. 7 (purged k-fold, embargo) and ch. 12 (CPCV). https://www.lehmanns.de/isbn/978-1-119-48208-6
- [R55] Harvey & Liu (2015), "Backtesting", *JPM* 41(1):13–28. https://people.duke.edu/~charvey/Research/Published_Papers/P120_Backtesting.PDF
- [R56] Novy-Marx (2015), "Backtesting Strategies Based on Multiple Signals", NBER w21329. https://www.nber.org/papers/w21329
- [R57] Petersen (2009), "Estimating Standard Errors in Finance Panel Data Sets", *RFS* 22(1):435–480. https://ideas.repec.org/a/oup/rfinst/v22y2009i1p435-480.html
- [R58] Barber & Lyon (1997), "Detecting Long-Run Abnormal Stock Returns", *JFE*, https://academicnewsletter.sufe.edu.cn/info/358067 ; Lyon, Barber & Tsai (1999), "Improved Methods for Tests of Long-Run Abnormal Stock Returns", *JF*, https://academicnewsletter.sufe.edu.cn/info/361738
- [R59] Waudby-Smith & Ramdas (2024), "Estimating Means of Bounded Random Variables by Betting", *JRSS-B*. https://alphaxiv.org/abs/2010.09686
- [R60] Gelman (2018), "You Need 16 Times the Sample Size to Estimate an Interaction than to Estimate a Main Effect". https://statmodeling.stat.columbia.edu/2018/03/15/need16/

**Broker, data and tax (operational)**

- [R61] IBKR commissions (Canada site listing; the page returned 403 to fetch, so UNVERIFIED), https://www.interactivebrokers.ca/en/index.php?f=49761 ; third-party review, https://maplemoney.com/interactive-brokers-canada-review/
- [R62] IBKR FX commissions, https://www.interactivebrokers.com/download/newMark/PDFs/commissionsForex.pdf ; conversion guide (third party), https://www.matchmybroker.com/articles/interactive-brokers-currency-conversion-guide
- [R63] Norgate Data survivorship-free database (practitioner guide). https://concretumgroup.com/how-to-construct-a-survivorship-bias-free-database-in-norgate-using-python/
- [R64] Superficial loss rules (RBC Wealth Management note). https://ca.rbcwealthmanagement.com/documents/1435520/3126711/NAV0072+-+Superficial+loss+rules.pdf/1b4aef6b-ae5f-4125-af6e-e106b1563fee
- [R65] TFSA trading as business income: https://www.moneysense.ca/save/investing/tfsa/day-trading-in-a-tfsa ; https://www.investmentexecutive.com/news/industry/tfsa-holders-ultimately-liable-for-any-tax-on-day-trading-in-an-account/
- [R66] Kakushadze & Yu, "How to Combine a Billion Alphas" (via `03_…`). https://arxiv.org/abs/1603.05937

**Memory-only references (UNVERIFIED):**

- Bernard & Thomas (1989), on PEAD.
- The Sullivan, Timmermann & White rule count and out-of-sample detail.
- López de Prado (2016), hierarchical risk parity.
- The 2024 T+1 settlement dates.
- How the pattern-day-trader rule applies at IBKR Canada.
- US withholding tax inside a TFSA.

**Internal sources:**

- `../../../START_HERE.md`
- `../../instructions/velocity_v2_master_prompt_v3.txt`
- `01_V1_LESSONS_RESEARCH.md`, `02_VELOCITY_DEVELOPMENT_TIMELINE.md`, `03_ALPHA_COMBINATION_ASSESSMENT.md`, `04_V1_PERFORMANCE_DEEP_DIVE.md`, `05_V1_CORE_TRADING_PATH_REFERENCE.md`, `07_V1_ML_LESSONS_LEARNED.md`, `09_SI2601_ECOSYSTEM_DEEP_DIVE.md`
- Scratch files (not part of the deliverable): `power.py` and `notes.md` in the session scratchpad `agent_strategy/`, which hold the power, luck-table and cost arithmetic.
