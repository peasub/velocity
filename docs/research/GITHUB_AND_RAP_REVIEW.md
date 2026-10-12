# GitHub and RAP review (S01-P05)

**Why:** the operator's Inbox idea of 2026-10-11, "research on git hub repositories and also the RAP folder on the old kukoin bot project. use a systematic approach". A second idea arrived the same day and shapes question Q5: "working on further development of the framworks and maybe develop you own database and research based on the reports. elevate the Si2601 and S2601 maybe call it CI2601 and C2601 this is specially backend engine setup".

**Method, fixed before any search (2026-10-11):**
1. Write down the questions and the rubric (§§1–2).
2. Run a fixed list of GitHub searches through the GitHub API (`gh search repos`, top 15 by stars per query), and log every result in `github_review/candidates_2026-10-11.csv`.
3. Screen every candidate on the automatic rubric items. Score the shortlist on all items, and read the best few in depth.
4. Read the RAP folder (read-only) and map its lessons to Velocity packages.

This review does not redo research 10, which already covers the IBKR API choice and the broader stack (`V1_RESEARCH_2026-10-04/10_…` §§2, 12). It checks those choices against fresh repository data and fills the gaps.

## 1. Questions

- **Q1. IBKR connectivity.** Does anything maintained change research 10's proposal (official `ibapi` behind a thin adapter; `ib_async` optional)?
- **Q2. Backtest and live engine.** S07 can build a small daily event-driven engine or adopt one (NautilusTrader, LEAN, Lumibot, backtrader, zipline-reloaded …). Which, under the rule "one engine for backtest and live"?
- **Q3. Validation statistics.** Are there maintained, permissively licensed implementations of the deflated Sharpe ratio, PBO/CSCV and purged or combinatorial purged cross-validation (master prompt: "deflated Sharpe / PBO", "purged walk-forward only")?
- **Q4. Data plumbing.** Exchange calendars, free daily-bar loaders, and point-in-time storage for Velocity's own research database (the CI2601/C2601 idea).
- **Q5. Report-driven research.** Are there open projects that turn analyst-style reports, human or LLM, into structured, dated signals and score them afterwards? This informs the S06 ingest and the CI2601/C2601 design.
- **Q6. Swing baselines.** Which well-tested open implementations of simple daily swing rules could serve as controls (master prompt: controls are "buy at next open" and "hold to horizon")? They are not candidates for adoption as strategies.
- **Q7. Risk and reconciliation.** What patterns exist for broker reconciliation, idempotent orders and kill switches?

## 2. Rubric (PROPOSED; fixed before scoring)

Each item scores 0, 1 or 2. Items A–C are automatic and applied to every candidate; D–G need reading and apply to the shortlist only.

| Item | 2 | 1 | 0 |
|---|---|---|---|
| A. License | MIT, BSD, Apache-2.0, ISC | LGPL, MPL, EPL: use only as an unmodified dependency, never copy into `resources/` | GPL, AGPL, none, unknown, proprietary: learn only |
| B. Maintenance (last push vs 2026-10-11) | ≤ 6 months | ≤ 18 months | older, or archived |
| C. Adoption (stars; a weak signal, never decisive) | ≥ 5,000 | ≥ 500 | < 500 |
| D. Fit to the question | direct | partial | none |
| E. Tests and CI | a test suite and CI | tests only | none visible |
| F. Fit with Velocity's rules: Decimal money, UTC plus exchange calendars, deterministic replays, one engine for backtest and live | good | partial | conflicts |
| G. Cost of use: size, lock-in, learning curve | small and readable | moderate | a large framework that takes over the design |

**Decision rule:**
- **Adopt:** total ≥ 11, with A ≥ 1 (an LGPL-type license only as a dependency) and D = 2.
- **Learn from:** total ≥ 7, or a GPL/AGPL project with D = 2 (ideas only, no code).
- **Ignore:** everything else.

Every adoption still passes the `resources/` rules (copied, decoupled, tested, provenance recorded) or becomes a pinned dependency through an ADR (S04-P06).

## 3. Search log (2026-10-11)

**Keyword searches (25, fixed above):**
- Q1: `"interactive brokers" language:python`, `ib_async`, `ibapi tws`
- Q2: `backtesting engine language:python`, `"algorithmic trading" backtest live language:python`, `nautilus_trader`, `lean algorithmic trading engine`, `lumibot`, `zipline backtester`
- Q3: `"deflated sharpe"`, `"backtest overfitting"`, `purged cross validation finance`, `"combinatorial purged"`
- Q4: `exchange calendars`, `market calendar trading days language:python`, `stock price data download free language:python`, `point-in-time financial database`, `arcticdb`
- Q5: `llm equity research`, `stock research agent llm`, `financial analyst report llm`
- Q6: `swing trading strategy backtest`, `momentum mean reversion stocks backtest`
- Q7: `trading risk management kill switch`, `order reconciliation broker trading`

Results: 185 repositories (Q1 29, Q2 69, Q3 40, Q4 33, Q5 11, Q6 3, Q7 0).

**Known-names check (24 direct lookups).** This step was added after the keyword search, because that search missed well-known projects. It is recorded here as a change to the method:
- backtesting.py, backtrader, zipline-reloaded, Lumibot, bt, qlib, PyBroker, freqtrade;
- skfolio, pypbo, Probabilistic-Sharpe-Ratio, mlfinlab, quantstats, alphalens-reloaded, empyrical-reloaded;
- exchange_calendars, yfinance, pandas-datareader, DuckDB, OpenBB;
- TradingAgents, ai-hedge-fund, FinRobot, FinGPT.

Two were already logged; 22 were added.

**Log:** 207 repositories, each with its query, stars, license, last push and the automatic rubric items A–C, in [`github_review/candidates_2026-10-11.csv`](github_review/candidates_2026-10-11.csv).

**Notes:**
- Q6 found only 3 small repositories, none usable. Velocity's controls ("buy at next open", "hold to horizon") are trivial to build in-house.
- Q7 found nothing by keyword. Its answers come from the engines in Q2 (§4).
- **Security warning (PROVEN, 2026-10-11).** `OpenBB-finance/OpenBB` now redirects to `openbq-org/OpenBB`, an organization created 2026-09-11 with no name or profile. This may be a legitimate move or a hijack. Treat it as untrusted: do not install it, and check against OpenBB's official site first. The general rule follows: pin every dependency by version and hash, and check the owning organization before adding it.

## 4. Shortlist scores and decisions

Scores are A–G as in §2. Evidence for E and F comes from the repository (test folders, CI workflows, README) read on 2026-10-11. "Eligible" applies the decision rule mechanically; the last column is the PROPOSED use. Where the two differ, the reason is given.

| Repository | Q | A B C | D E F G | Total | Rule | PROPOSED use |
|---|---|---|---|---|---|---|
| ib-api-reloaded/ib_async (BSD-2, 1.8k★) | Q1 | 2 2 1 | 2 2 1 2 | 12 | adopt-eligible | Use for the S00-P09 read-only test and data reads, behind Velocity's own adapter. Keep the order-path choice for S13-P01, as research 10 proposed: it has one maintainer and IBKR does not support it. |
| nautechsystems/nautilus_trader (LGPL-3.0, 29.9k★) | Q2/Q7 | 1 2 2 | 2 2 2 0 | 11 | adopt-eligible (dependency only) | Time-boxed spike before S07, as research 10 proposed. The README says "the same strategy … code can run across backtest and live", uses deterministic event-driven, fixed-point decimals and has a stable IBKR adapter. Risk: a large Rust framework that would shape the design. |
| QuantConnect/Lean (Apache-2.0, 22k★) | Q2/Q7 | 2 2 2 | 2 2 2 0 | 12 | adopt-eligible | **Learn from** (differs from the rule because G = 0: a .NET/Docker platform would replace Velocity's Python design). Use its order model, exchange-hours database and brokerage-sync ideas. |
| Lumiwealth/lumibot (GPL-3.0, 2.1k★) | Q2 | 0 2 1 | 2 2 1 1 | 9 | learn from (GPL) | Ideas only: IBKR backtest/live patterns. |
| stefan-jansen/zipline-reloaded (Apache-2.0, 2k★) | Q2 | 2 2 1 | 1 2 2 1 | 11 | learn from (D = 1, no live) | Its pipeline and calendar handling. |
| pmorissette/bt (MIT, 3k★) | Q2 | 2 2 1 | 1 2 1 2 | 11 | learn from (D = 1) | Portfolio-level backtest structure. |
| kernc/backtesting.py (AGPL-3.0, 9k★) | Q2 | 0 2 2 | 1 2 1 2 | 10 | learn from (AGPL) | Ideas only. |
| polakowo/vectorbt (Apache + Commons Clause, 9.3k★) | Q2 | 0 2 2 | 1 2 1 1 | 9 | learn from | Not open source. Fast sweeps conflict with Velocity's trial budget anyway. |
| microsoft/qlib (MIT, 49k★) | Q2/Q4/Q5 | 2 2 2 | 1 2 1 0 | 10 | learn from | Its point-in-time data design, for Velocity's research database (CI2601/C2601). |
| edtechre/pybroker (Apache + Commons Clause, 3.6k★) | Q2 | 0 2 1 | 1 2 1 1 | 8 | learn from | Walk-forward and bootstrap-metric ideas. |
| freqtrade/freqtrade (GPL-3.0, 55k★, crypto) | Q7 | 0 2 2 | 1 2 1 0 | 8 | learn from (GPL) | Its "protections": cooldowns, stop-loss guard, drawdown halt. Already borrowed in V1 (§5). |
| eslazarev/purged-cross-validation, `purgedcv` (MIT, 51★) | Q3 | 2 2 0 | 2 2 2 2 | 12 | adopt-eligible | Purged k-fold, embargo, walk-forward and CPCV with backtest-path reconstruction; tests, CI, coverage, on PyPI. Young, with one maintainer: pin it, or copy it into `resources/` with provenance and Velocity's own tests. |
| skfolio/skfolio (BSD-3, 2.5k★) | Q3 | 2 2 1 | 2 2 1 1 | 11 | adopt-eligible | `WalkForward` and `CombinatorialPurgedCV`. Use it to cross-check `purgedcv`, or instead of it (decide in S08-P01). |
| esvhd/pypbo (AGPL-3.0, 143★) | Q3 | 0 2 0 | 2 1 1 2 | 8 | learn from (AGPL) | Reference numbers to test Velocity's own PBO and deflated-Sharpe code; never copied. |
| ranaroussi/quantstats (Apache-2.0, 7.7k★) | Q3 | 2 2 2 | 1 2 1 2 | 12 | learn from (D = 1) | Optional performance tear sheets in research reports. |
| stefan-jansen/empyrical-reloaded (Apache-2.0) | Q3 | 2 2 0 | 1 2 1 2 | 10 | learn from | Cross-check metric formulas. |
| stefan-jansen/alphalens-reloaded (Apache-2.0) | Q3/Q5 | 2 2 1 | 2 2 1 1 | 11 | adopt-eligible (research only) | Rank IC and quantile returns for S08-P06, "does SI2601 pick better stocks?". |
| gerrymanoim/exchange_calendars (Apache-2.0) | Q4 | 2 2 1 | 2 2 2 2 | 13 | **adopt** | S05-P03: exchange calendars and UTC session times. |
| rsheftel/pandas_market_calendars (MIT, 1k★) | Q4 | 2 2 1 | 2 2 2 2 | 13 | adopt-eligible | The alternative. Pick one; PROPOSED: `exchange_calendars` directly, which has fewer layers. |
| duckdb/duckdb (MIT, 42k★) | Q4 | 2 2 2 | 2 2 1 2 | 13 | **adopt** | The research database: the S05-P05 daily-bar store, the S06 report archive, and the CI2601/C2601 idea. One local file, SQL, Parquet. |
| ranaroussi/yfinance (Apache-2.0, 25k★) | Q4 | 2 2 2 | 1 2 1 2 | 12 | learn from (D = 1) | An unofficial Yahoo client: subject to Yahoo's terms, and it can break. At most a research-only fallback; research 10 prefers other free sources. |
| man-group/ArcticDB (BSL 1.1) | Q4 | 0 2 1 | 1 2 1 1 | 8 | learn from | Not open source. DuckDB covers the need. |
| TauricResearch/TradingAgents (Apache-2.0, 111k★) | Q5 | 2 2 2 | 1 2 0 1 | 10 | learn from | Its analyst / bull-bear / risk-team design for the CI2601/C2601 research engine. LLM output is not deterministic, so every report must be frozen and hashed, as BOT DATA already does. |
| virattt/ai-hedge-fund (MIT, 64k★) | Q5 | 2 2 2 | 1 0 0 2 | 9 | learn from | Persona agents; no tests; says it is for education only. |
| AI4Finance-Foundation/FinRobot (Apache-2.0, 8.2k★) | Q5 | 2 2 2 | 1 1 0 1 | 9 | learn from | Agents that write equity-research reports. |

Logged but not shortlisted (scores in the log):
- `hudson-and-thames/mlfinlab` is now proprietary, with its last public push in 2023. Its methods are published (López de Prado) and can be implemented directly.
- `Voyz/ibeam` and `Voyz/ibind` target IBKR's Client Portal Web API, which research 10 did not choose.
- `mementum/backtrader` is GPL-3.0, last pushed 2024-08.
- `erdewit/ib_insync` is archived; `ib_async` replaces it.

## 5. RAP folder (`~/Documents/kucoin_bot_project/RAP`, read-only, 2026-10-11)

**Read:** 12 research files (about 35,000 words): the trade-quality research v2 (2026-04-07, with its own GitHub study), prompts for phases A–E, the Phase C session note (2026-04-19), the master and daily prompts, and the architecture mind map.

**Left out:** the `reprint` folder and `reprint.zip`, which hold 7 personal FedEx shipping labels and are unrelated.

| RAP lesson | Source | Velocity package | Label |
|---|---|---|---|
| Log every candidate, entered or rejected, with its "blocker family" (the reason) and its later excursions | research v2 §5 A, C | S04-P02 data contracts (the decision ledger), S07 logging | PROPOSED |
| Protections: a same-direction cooldown after an emergency exit, a halt after consecutive losses, a block on low-conviction entries | §5 B (borrowed from Freqtrade) | S03-P03 risk envelope and the risk engine; D18's halts are the first ones | PROPOSED |
| Order state machine `PENDING → SUBMITTED → OPEN → PARTIAL → FILLED / CANCELLED / REJECTED`, with separate RiskEngine and ExecutionEngine | §5 H; Phase C note | S04-P04 order and position state machine, S04-P01 components | PROPOSED |
| Change code additively behind one switch, with a divergence counter (`OM_DIVERGE`) checked before switching over | Phase C session note | S04-P05 knob budget, S07-P05 backtest/live parity hooks | PROPOSED. This checks code parity during development; it is not a shadow trading stage, which the operator removed (D12) |
| Replay from logs; tune few knobs ("Start with 3 knobs, not 30") | §5 E–F; PROMPT_2 | S07 engine and S08 studies, inside the pre-registered trial budget with deflated Sharpe and PBO | PROPOSED |
| An opportunity-cost register: what the missed moves would have made | §5 G; PROMPT_2 task 3 | S08-P01 baselines and controls | PROPOSED |
| "ML only after 500+ ledger entries" | §9 decision log | Model governance; purged walk-forward only | PROPOSED; agrees with the master prompt |
| A psychology classifier, quantum-inspired search, Fokker–Planck and Hawkes models | §5 K–N; PROMPT_4 | Not planned. Each would need a pre-registered study first | deferred |
| Macro and news context as a separate sidecar, outside the order path | PROMPT_5 | S08-P05 market-condition filter (study VH-04) | PROPOSED |
| The daily prompt asked for "exact same-day changes … to improve tomorrow's live result" | DAILY PROMPT V3.0 | Velocity does the opposite: no same-day changes to settings without evidence (knob budget, trial budget) | a lesson to avoid; INFERRED |
| April's GitHub verdict: keep your own engine; NautilusTrader is "too heavy to adopt; best architectural north star" | research v2 §§6, 9 | Agrees with today's G = 0 for NautilusTrader and with research 10's spike | PROVEN (quoted) |

## 6. What this means for Velocity (PROPOSED)

1. **Adopt as pinned dependencies**, each through an ADR in S04-P06:
   - `exchange_calendars` (S05-P03);
   - DuckDB (S05-P05, and the S06 research database);
   - one purged-CV library, `purgedcv` or skfolio (S08-P01, S08-P07);
   - `alphalens-reloaded` (S08-P06, research only);
   - `ib_async` for the read-only S00-P09 test (the order path is decided in S13-P01).
2. **Build in-house, small and tested:**
   - the deflated Sharpe ratio, the probabilistic Sharpe ratio and PBO (CSCV), checked against published examples and against `pypbo`'s output (AGPL: reference only);
   - the two controls;
   - the protections and the decision-ledger fields from §5.
3. **Spike NautilusTrader for 2–3 days before S07.** Compare it with the home-built daily engine on one strategy, one year of bars, costs, and backtest/live parity.
4. **Learn from, without copying:**
   - Lean: order model, exchange hours, brokerage sync;
   - zipline-reloaded and qlib: pipelines and the point-in-time data design for the CI2601/C2601 research database;
   - TradingAgents, FinRobot and ai-hedge-fund: multi-agent research design, with frozen, hashed outputs;
   - freqtrade: protections.
5. **Avoid in `resources/`:**
   - code under GPL, AGPL, Commons Clause or BSL (backtrader, backtesting.py, Lumibot, vectorbt, PyBroker, ArcticDB, pypbo);
   - `yfinance` in production;
   - `mlfinlab` (proprietary);
   - OpenBB until its new owner is verified.

**Later finding (2026-10-12):**
- `ib_async` 2.1.0 is installed from `requirements/ibkr.txt`, pinned by version and hash.
- On Python 3.14 it emits a DeprecationWarning: `asyncio.get_event_loop_policy`, due for removal in Python 3.16.
- It works today. Watch for an upstream fix before Python 3.16, and weigh it in S13-P01.
