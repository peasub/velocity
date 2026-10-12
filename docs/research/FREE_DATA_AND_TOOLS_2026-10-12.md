# More free data, tools and plugins (S05-P06, 2026-10-12)

**Author:** 🔎 Sage (researcher), Dream Team.

**Asked by the operator** (S05-P01, 2026-10-12): "find othe plugin and skills to add from other free data on the web too. find anything you can to help you".

**Rules:**
- free only, with no subscriptions (D5, D6);
- no scraping against a site's terms;
- every tool needs a hash pin and an ADR before it enters code (AGENTS.md).

**Labels:**
- **PROVEN:** tested today, or quoted from the provider's own page.
- **UNVERIFIED:** from third-party pages only.

**Score:** one overall mark out of 10. It weighs coverage, history depth, point-in-time quality, licence, reliability and effort.

## Data sources

| # | Source | What it gives Velocity | Access | Evidence | Score |
|---|---|---|---|---|---|
| 1 | **SEC EDGAR APIs** (`data.sec.gov`: submissions, companyfacts XBRL; nightly `submissions.zip`, `companyfacts.zip`) | Fundamentals as filed, with filing dates (point in time); earnings-release dates (8-K item 2.02); insider trades (Form 4); delisting notices (Form 25-NSE) | No key. Max 10 requests a second. Every request must carry a contact email in its User-Agent | PROVEN: the SEC developer page says "These APIs do not require any authentication or API keys". Today's test without an email got HTTP 403 | **9** |
| 2 | **CBOE VIX history** (`VIX_History.csv`) | Daily VIX since 1990-01-02: a market-regime input | Free CSV, no key | PROVEN: downloaded, latest 2026-10-09 | **8** |
| 3 | **FRED / ALFRED** (St. Louis Fed) | Rates, spreads, macro data. ALFRED keeps every past vintage, so the data is point in time | Free API key. Apps must show the notice "This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis". Copyrighted series need the owner's permission beyond personal use | PROVEN (FRED terms of use page) | **8** |
| 4 | **Alpha Vantage `LISTING_STATUS`** | Delisted US stocks and ETFs with delisting dates, as of any date after 2010-01-01 ("travel back in time"). Also an earnings calendar 3–12 months ahead | Free API key; low daily limit (UNVERIFIED). Its adjusted daily prices are premium | PROVEN (official documentation) | **7** |
| 5 | **Tiingo free plan** | 30+ years of daily prices. It may cover delisted names (its ticker list carries end dates; INFERRED from a client library) | Free account: 50 requests an hour, 1,000 a day, 500 symbols a month, "Internal Use Only" (personal use) | PROVEN (Tiingo pricing page) | **7** |
| 6 | **Ken French data library** | Fama-French factors, momentum and industry portfolios, daily and monthly: benchmarks and controls | Free download | PROVEN: downloaded | **7** |
| 7 | **Nasdaq Trader symbol directory** (`nasdaqlisted.txt`, `otherlisted.txt`, HTTPS) | Every US-listed symbol, its exchange, ETF and test-issue flags, and Nasdaq "financial status" (deficient, delinquent, bankrupt). It is today's snapshot only; Velocity would archive it daily to build its own history | Free, no key | PROVEN: downloaded | **7** |
| 8 | **IBKR free API news** (BRFG Briefing.com columns, BRFUPDN analyst actions, DJNL Dow Jones newsletters) | Historical headlines per stock: analyst actions and earnings commentary, for event rules (S11) | Paper or live API, read-only | PROVEN: `reqNewsProviders` and `reqHistoricalNews` worked on paper today (5 AAPL headlines back to 2026-04) | **6** |
| 9 | **FINRA daily short-sale volume** (Consolidated NMS file) | Daily short-sale volume per symbol since 2018-08-01: a candidate feature | Free file, no key | PROVEN: downloaded the 2026-10-09 file | **6** |
| 10 | **US Treasury daily yield curve** (CSV) | Daily yields; FRED carries the same series | Free | PROVEN: HTTP 200 | **5** |

**Skipped:**
- **IBKR fundamentals:** PROVEN not free. Error 10358 "Fundamentals data is not allowed" on paper today.
- **Yahoo (`yfinance`):** unofficial; terms of use.
- **Stooq:** blocks automated download with an anti-bot check (S05-P01).
- **Polygon/Massive free tier:** 2 years only.

## Python tools

All are checked on PyPI today. Each needs a hash pin and an ADR before use.

| Tool | Licence, latest release | Use | Score |
|---|---|---|---|
| **edgartools** 5.62.0 | MIT, 2026-10-11, very active | Parse SEC filings, XBRL facts, Form 4 and 8-K items | **8** |
| **alphalens-reloaded** 0.4.6 | Apache-2.0, 2025-06 | Factor and signal tests (already adopted in S01-P05) | **8** |
| **quantstats** 0.0.86 | Apache-2.0, 2026-09 | Performance reports for backtests and paper results | **7** |
| **empyrical-reloaded** 0.5.12 / **pyfolio-reloaded** 0.9.9 | Apache-2.0, 2025-06 | Risk metrics and tear sheets | **6** |
| **pandas-datareader** 0.11.1 | BSD-3, 2026-06 | Fama-French and FRED readers; thin wrappers | **5** |
| **sec-edgar-downloader** 5.1.0 / **tiingo** 0.16.1 / **fredapi** 0.5.2 | MIT / MIT / no licence on PyPI | Thin clients; direct HTTPS is simpler | **4** |

## Claude plugins, skills and MCP servers

**Rule:** use these for research sessions only, never in Velocity's trading path. Prefer official vendors. An MCP server adds supply-chain risk, so code calls the data APIs directly.

| Candidate | Licence, owner | Use | Score |
|---|---|---|---|
| **Anthropic `financial-services`** (plugins: Market Researcher, Earnings Reviewer, equity-research skills) | Apache-2.0, Anthropic (official) | Earnings-review and sector-research workflows for Sage. Its data connectors (FactSet, S&P, LSEG …) are paid, so only the skills apply | **6** |
| **Alpha Vantage MCP** | MIT, Alpha Vantage (official) | The same data as its API, inside a chat | **5** |
| **sec-edgar-mcp** | AGPL-3.0, individual | EDGAR in chat; edgartools does the same in code | **4** |
| **fred-mcp-server** | AGPL-3.0, individual | FRED in chat | **3** |

## Picks and next steps (PROPOSED)

1. **SEC EDGAR loader** (new **S05-P07**, Kai):
   - fundamentals as filed;
   - earnings dates from 8-K 2.02;
   - delistings from Form 25-NSE;
   - insider trades.
   Needs a contact email for SEC requests (operator).
2. **Measure the survivorship bias** (new **S05-P08**, Quinn and Kai):
   - delisted names and dates from SEC Form 25 and Alpha Vantage;
   - their prices from Tiingo's free plan;
   - compare results with and without them.
   Needs free Alpha Vantage and Tiingo keys (operator).
3. **Regime inputs for S09:** VIX, FRED/ALFRED (free key), Ken French factors.
4. **Event inputs for S11:** IBKR free news headlines; earnings dates from item 1.
5. **Universe history:** archive the Nasdaq symbol directory daily (small; part of S06 or S18).
6. **Research aid:** install Anthropic's `financial-services` equity-research plugin for Sage's notes. This is optional and never in the trading path.

## Sources

- SEC, EDGAR APIs: https://www.sec.gov/search-filings/edgar-application-programming-interfaces
- SEC, accessing EDGAR data (10 requests a second, User-Agent): https://www.sec.gov/os/accessing-edgar-data
- FRED API and terms: https://fred.stlouisfed.org/docs/api/fred/ and https://fred.stlouisfed.org/docs/api/terms_of_use.html
- Alpha Vantage documentation (LISTING_STATUS, EARNINGS_CALENDAR): https://www.alphavantage.co/documentation/
- Tiingo pricing: https://www.tiingo.com/about/pricing
- Nasdaq Trader symbol directory: https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs
- Ken French data library: https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html
- FINRA daily short-sale volume: https://www.finra.org/finra-data/browse-catalog/short-sale-volume-data/daily-short-sale-volume-files
- IBKR API news: https://www.interactivebrokers.com/docs/tws-api/doc/news/introduction
- Anthropic financial-services: https://github.com/anthropics/financial-services
- PyPI JSON for each package (versions, licences), and GitHub for the MCP repositories, checked 2026-10-12.
