# Free price history: sources and survivorship bias (S05-P01, 2026-10-12)

**Rule:** free data only, no subscriptions (D5, D6).

| Source | Tested 2026-10-12 | History | Delisted names | Verdict |
|---|---|---|---|---|
| **IBKR historical (`TRADES`, `ADJUSTED_LAST`)** through the paper Gateway | PROVEN: works with no data subscription | back to 1980 for LHX; 20 years loaded | **No** (IBKR serves no data for delisted securities) | **Primary source** |
| Stooq CSV | PROVEN: automated download blocked by a browser challenge | – | some | Not used; we do not bypass anti-bot checks |
| Massive (Polygon) free tier | not tested (needs an API key) | 2 years | UNVERIFIED | Too short |
| Alpaca free (IEX feed) | not tested (needs an API key) | 7+ years | UNVERIFIED | Volume is IEX-only; possible cross-check later |
| Yahoo (`yfinance`) | not used | long | partial | Unofficial; terms of use; not for production |

**Loaded with `scripts/load_history.py`** (read-only, paper): 23 US names, coverage in `DATA_COVERAGE_2026-10-12.csv`.
- **Gaps the quality gates found:**
  - **2007-02-08** is missing for six large NYSE names. That is a gap in IBKR's data on a normal trading day, kept and flagged MISSING.
  - **ABUS** has six no-trade days in 2011–12.
  - **CODX** was one day behind (STALE) at load time.
- **The data:** stored outside the repo (`~/velocity-data/bars.duckdb`), append-only, with `known_at` and a checksum per batch.

**Survivorship bias (must be stated in every backtest):**
- IBKR history contains only securities that still trade. Stocks that went bankrupt or were delisted are missing, so backtests on free data look **better than reality**.
- **Mitigation:** test rules on the SI2601 picks as they were at the time (the point-in-time ledger), not on today's list. Report the bias next to every result. Buying survivorship-free data would need a subscription (research 10 §4.3), and that is the operator's call.
