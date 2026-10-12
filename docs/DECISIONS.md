# Velocity decisions (ADRs)

**Format:** each record has a status, the decision, the reason, and its rollback.

**Statuses:** PROPOSED (by Claude, for review), ACCEPTED (by the operator, or by the rules in AGENTS.md), or SUPERSEDED.

The operator's own decisions (D1–D19) live in `planning/backlog.json`. These records cover the engineering choices that follow from them.

## ADR-001 · Storage (S04-P02) · PROPOSED (daily bars in use since 2026-10-12, `velocity/data/store.py`)

- **Decision:**
  - research data, market data and the SI2601 archive go in **DuckDB** tables backed by **Parquet** files;
  - the decision ledger and the order/fill journal are **append-only JSON Lines**, each record hashed and written atomically (`resources/persistence`);
  - state snapshots use atomic JSON.
- **Why:** one local file and plain SQL, with no server and no cost; Parquet keeps the data portable. DuckDB scored 13/14 in the S01-P05 review.
- **Retention:** everything is kept (the data is small). Superseded records are marked, never deleted.
- **Backup:** Time Machine on the iMac, plus a weekly copy of the ledger and archive to a second disk. Runtime data never goes to git.
- **Rollback:** Parquet files can be read without DuckDB.

## ADR-002 · Settings, knob budget and secrets (S04-P05) · PROPOSED

- **Decision:**
  - one TOML file per mode (dev, backtest, paper, live), loaded into typed, validated settings;
  - LIVE needs an explicit flag and a matching account check (RK-5);
  - every knob is registered with its **owner, evidence, default and rollback**, and a knob without evidence cannot change in PAPER or LIVE;
  - secrets (Trello, Telegram, IBKR usernames) live **only in the macOS Keychain** and are never in settings files or logs.
- **Why:** AGENTS.md (knob budget; no secrets in files). This also guards against V1's habit of same-day tuning (S01-P05 §5).
- **Rollback:** each knob has a recorded default.

## ADR-003 · Exchange calendars · ACCEPTED (in use since 2026-10-12, `velocity/data/calendar.py`)

- **Decision:** `exchange_calendars` (Apache-2.0) with the XNYS calendar, pinned by hash.
- **Why:** UTC plus exchange calendars (DE-1); it scored 13/14 in S01-P05.
- **Rollback:** `pandas_market_calendars` exposes the same calendars.

## ADR-004 · Validation statistics · PROPOSED

- **Decision:**
  - cross-validation splitters come from **`purgedcv`** (MIT), cross-checked against **skfolio** (BSD);
  - the deflated Sharpe ratio, the probabilistic Sharpe ratio and PBO (CSCV) are built in-house, with known-answer tests from the published papers and `pypbo`'s outputs (AGPL, used as a reference only);
  - `resources/stats.study_stats` provides the clustered statistics.
- **Why:** the master prompt requires purged walk-forward, DSR/PBO and clustered statistics (S01-P05 §6).
- **Rollback:** the splitters are thin and easy to replace.

## ADR-005 · IBKR client for reads · ACCEPTED (in use since 2026-10-12)

- **Decision:** `ib_async` 2.1.0 for read-only connections, pinned by hash in `requirements/ibkr.txt`. It connects with `readonly=True` and has a 20-second limit per request.
- **Why:** it is BSD-licensed and maintained, and it passed on the paper account (S00-P09).
- **Open:** on Python 3.14 it emits a DeprecationWarning; the asyncio API it uses is removed in Python 3.16.
- **Order path:** decided in S13-P01 (official `ibapi` or `ib_async`).
- **Rollback:** the `Broker` interface hides the client.

## ADR-006 · One engine for backtest and live · ACCEPTED (team decision on the S07-P06 evidence, 2026-10-12; the operator can overrule)

- **Decision:** a home-built, daily, event-driven engine shared by backtest, paper and live (`docs/ARCHITECTURE.md` §1).
- **Evidence:** the S07-P06 spike (`docs/research/engine_spike/README.md`).
  - NautilusTrader 1.231.0 and a 38-line home-built loop produced **identical** results on one year of real bars for 4 stocks: 159 fills, the same commissions and the same final cash.
  - In NautilusTrader, next-open fills needed an extra tick at each open.
  - A thin book silently caused one-tick slippage and a double minimum commission.
  - It costs a 760 MB dependency, under the LGPL-3.0 licence.
- **Kept open:**
  - NautilusTrader's IBKR adapter and order state machine are reconsidered in S13-P01 (the order path);
  - `nt.py` can cross-check S07's fill rules locally.
- **Rollback:** the interfaces in ARCHITECTURE §4 keep the engine replaceable.

## ADR-007 · Money · ACCEPTED (AGENTS.md)

- **Decision:** prices, quantities and cash are `Decimal`, rounded through `resources/money.quantize`. Floats are used only inside statistics.

## ADR-008 · Time · ACCEPTED (AGENTS.md)

- **Decision:** UTC everywhere. Sessions come from the exchange calendar. Every record carries the time it became known; nothing is used before that time.

## ADR-009 · Security identity and the US universe (S05-P02) · PROPOSED

- **Decision:**
  - a security is identified by its **IBKR conId** and the US listing `<primary exchange>:<symbol>`, never by the ticker alone;
  - resolution uses the research's ISIN first, then the company name (ignoring legal suffixes and share-class letters), then the ticker alone, which is flagged;
  - only USD listings on NYSE, NASDAQ, AMEX, ARCA or BATS are tradable;
  - Canadian-only and other non-US names are flagged and never ordered (D1).
- **Default liquidity floor:** price ≥ $5 and a 20-day average dollar volume ≥ $5M (DE-2). These are knobs (ADR-002), to be tested in S08.
- **Evidence:** a read-only check of 27 SI2601 names on the paper account (2026-10-12), in `docs/research/UNIVERSE_CHECK_2026-10-12.csv`:
  - 23 resolve to US listings;
  - GREY, METX and RKV are Canadian-only; OBI is London-only;
  - the "TLX" ticker is shared by Talanx and Telix; it resolves to Telix's NASDAQ ADR;
  - VRT has a Canadian depositary receipt beside the NYSE share; it resolves to the NYSE share.
- **Rollback:** the rules are one pure function (`velocity/data/universe.py`), so they are easy to change.

## ADR-010 · Research contract: BOT DATA as it comes (S06-P01) · ACCEPTED (follows the operator's D13 answer)

- **Operator (D13, 2026-10-11):** "feel free to use any format and gret creative on this but all reports are good".
- **Decision:**
  - Velocity's research contract is the operator's `stockbro.botdata.v1` (BOT DATA folder). The draft `09a_…` schema is retired.
  - `velocity/research/botdata.py` reads both file-name patterns and identifies a run by its content.
  - **Rejected (errors):** the wrong schema, missing identity or clocks, a missing "reference only" flag, an evidence cutoff after generation (look-ahead), and out-of-range scores.
  - **Kept with a warning:** a provisional status, an unknown engine version, forecast probabilities that do not sum to 100, and a file name that disagrees with the content.
  - Scores are stored out of 10, with the raw value and scale (D14).
  - **Engine key:** the framework and the first version in the engine string's leading part. Older files say "S2601 Math & Validation Core v1.2 + …", which gives "S2601 v1.2" (INFERRED: the leading layer's version marks the release). Scores are compared only within one key.
  - Entry and stop levels are parsed from the plan's text, keeping the original wording. A level whose text names more than one price is marked uncertain and needs the Orchestrator's own check.
  - **The active run per ticker and framework:**
    1. a run named in another run's `supersedes_run_id` is set aside;
    2. otherwise the latest `generated_at_utc` wins;
    3. a copy of an already-seen `run_id` is a duplicate.
- **Knob (ADR-002):** a report older than 14 days does not support a new entry (`STALE_DAYS`). PROPOSED; to be tested in S08.
- **Evidence:**
  - the operator's template from Drive, kept byte for byte as a test fixture;
  - a test report filled with the real AIRO run's values (2026-10-08).
  - All 16 real files are checked once they are mirrored to disk (S06-P03).
- **Rollback:** a single module; the raw files are kept unchanged.

## ADR-011 · SEC EDGAR through its own JSON APIs (S05-P07) · ACCEPTED (team decision; the operator allowed the SEC contact on S05-P06, 2026-10-12: "yes you have full permission")

- **Decision:** `velocity/data/sources/sec.py` reads `data.sec.gov` directly over HTTPS. It uses submissions for filing times and items, and companyfacts for every us-gaap and dei fact. It adds **no new dependency**. `edgartools` (MIT, scored 8/10 in S05-P06) stays an option for parsing filing text, such as the security class named in a Form 25.
- **Point in time:** a fact is known from its filing's EDGAR acceptance time, or else from the start of the next New York day. The store is `velocity/data/fundamentals.py` (append-only DuckDB at `~/velocity-data/fundamentals.duckdb`).
- **Fair access:**
  - a contact User-Agent from `~/velocity-data/settings.toml` (never in git);
  - about 8 requests a second, with back-off on 429, 403 and 5xx.
- **Evidence:** 23 of 23 US names loaded on 2026-10-12, about 345,000 facts (`docs/research/SEC_COVERAGE_2026-10-12.md`). Tests run on recorded responses.
- **Rollback:** one module; the raw JSON can be fetched again at any time.

