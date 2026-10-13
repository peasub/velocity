# Velocity decisions (ADRs)

**Format:** each record has a status, the decision, the reason, and its rollback.

**Statuses:** PROPOSED (by Claude, for review), ACCEPTED (by the operator, or by the rules in AGENTS.md), or SUPERSEDED.

The operator's own decisions (D1–D19) live in `planning/backlog.json`. These records cover the engineering choices that follow from them.

## ADR-001 · Storage (S04-P02) · PROPOSED (bars, fundamentals and the BOT DATA archive in use since 2026-10-12; revised after Juno's review, S05-P09)

- **Built today:**
  - **Market data:** daily bars in a single DuckDB file (`velocity/data/store.py`, `~/velocity-data/bars.duckdb`; the broad universe in `broad.duckdb`).
    - Inserts are append-only and atomic per batch.
    - Bars loaded since S05-P09 carry their IBKR `con_id`; the column is nullable. Older bars stay `NULL` (never rewritten); their conId is in the append-only `security_map` table from its `known_at` (`scripts/backfill_con_ids.py`, S05-P11).
    - Every point-in-time read refuses a naive time through `as_utc` (S05-P10, S05-P11):
      - the bar and fundamentals stores, which also run their DuckDB sessions in UTC;
      - `MarketView`, the research provider's `candidates`, `research_features`;
      - the calendar's `last_closed_session`;
      - `corporate.adjustment_factors` and `history.known_by` (S05-P12): with these, every point-in-time read is covered.
    - Loads are full pulls of `--years` per security (`scripts/load_history.py`, with `--skip-loaded`); there is no incremental mode yet.
  - **SEC facts and events:** `velocity/data/fundamentals.py`, `~/velocity-data/fundamentals.duckdb`.
  - **Research:** BOT DATA files are copied byte for byte into `~/velocity-data/botdata/archive/`, with an append-only `manifest.jsonl` of hashes and `arrivals.json`, Velocity's first-seen times (`velocity/research/archive.py`).
  - All of this is outside git.
- **Price convention:**
  - IBKR `TRADES` bars are **split-adjusted by IBKR, not dividend-adjusted**. `velocity/data/corporate.py` therefore applies only dividends to them (each put on the bars' split scale first) and refuses to mix conventions. A source must be listed in `SPLIT_ADJUSTED_SOURCES` or `RAW_SOURCES`; any other label is refused (S05-P10).
  - **Known limitation:** after a split, IBKR re-states the whole history. A backtest using the load time as its vintage sees split-scaled prices before the split was announced. That is a small look-ahead in price scale. The $5 floor and the per-share commission are also read on adjusted prices: before a later reverse split a stock can pass the floor while it traded below $5 and its commission is understated; before a later forward split its commission is overstated. There is no simple fix without a raw-price source and split history, so it is not corrected. Since S05-P10 it is stated next to every backtest result (`SPLIT_BASIS_CAVEAT` in `velocity/studies/baselines.py`, used by `scripts/run_vh_studies.py` and `scripts/run_baselines.py`).
- **Not built yet (PROPOSED):**
  - **Parquet:** a weekly `EXPORT DATABASE … (FORMAT PARQUET)` of each closed DuckDB file, for backup and for reading without DuckDB. Until it exists, the rollback is "re-pull from the source".
  - **Ledger and journal:** append-only, hashed JSON Lines (S11). `resources/persistence` has atomic whole-file writes only. The append primitive must:
    - `O_APPEND` and `fsync` each line **before** the broker call;
    - check the hash chain at startup: a torn line or a broken chain stops new entries (fail closed; ARCHITECTURE §3.2), never silently truncated. Protective stops stay allowed: their intents go to a new chain segment whose first line records the break and the last good hash, so the break stays visible;
    - check that each `intent_id` is unused before sending.
  - **Backup (S18 builds it and tests a restore):** the bar and fundamentals databases (copied only while closed, never mid-write), the research archive with `manifest.jsonl` and `arrivals.json`, `requests.jsonl`, the ledger, the journal and the snapshots. The target is a second disk, weekly.
- **Retention and refresh:**
  - built: everything is kept; superseded rows are kept with their `known_at`;
  - PROPOSED (not built): daily incremental pulls, plus a monthly full re-pull to catch IBKR revisions. Each re-pull is a new vintage, about 25M rows for the broad universe, which grows the database. Today every load is a full `--years` pull (`scripts/load_history.py`).
- **Why DuckDB:** one local file and plain SQL, with no server and no cost. It scored 13/14 in the S01-P05 review.

## ADR-002 · Settings, knob budget and secrets (S04-P05; revised in S04-P10 after Juno's reviews) · PROPOSED

**The rules every later package builds on.** The loader is built in S12 (`velocity.config`).

1. **Closed schema; it fails closed** (review F1).
   - The schema is in `docs/CONFIG_SCHEMA.md`.
   - Any of these **refuses to start**, naming the key: an unknown key, a wrong type, an out-of-range value, or a missing required key. It never warns and carries on.
   - **No defaults** for the mode, the account allow-list, the broker port and client ID, any risk limit or the D18 cap. They must be written explicitly: the account allow-list in machine-local settings (rule 8), everything else in the mode's file.
   - The `broker`, `account` and `notify` sections apply only in PAPER, LIVE_READ_ONLY and LIVE; a DEV or BACKTEST file that contains one refuses to start. There is no `read_only` setting: read-only is wiring (ADR-016 rule 2).
   - Defaults exist only for research knobs, and only as registered in `config/knobs.toml`.
2. **Three owner classes** (review F2; `config/knobs.toml`):
   - `OPERATOR`: every LIVE risk number, the D18 cap, the account allow-list and the mode. It changes only by a reviewed commit citing the operator's words in `planning/backlog.json`, and a CI check compares the value with the recorded answer.
     - Exception: the account allow-list is never in git, so CI cannot check it. It holds full account ids, is compared exactly, and changes only on the runtime host. Each start records its masked form (`redact.mask_account`) and an HMAC-SHA256 of the sorted ids in `config_loaded`, keyed by the machine-local secret `velocity-receipt-key` (rule 7). A plain SHA-256 is not used: with the mask it can be brute-forced back to the id in under a second (Juno, S12-P01 review M3). A non-empty allow-list without that key refuses to start. A change writes `config_changed` and sends a Telegram alert.
     - Until the operator answers D18 (Juno's question of 2026-10-12 is open), every D18 number is treated as OPERATOR, the stricter choice.
   - `RISK`: paper limits inside requirements §7.
   - `RESEARCH`: strategy and data knobs, changed only with study evidence (`docs/studies/PROTOCOL.md`).
3. **The D18 ceiling is code, not configuration:** a constant in `velocity.risk` ($300 total, 2 positions, $150 each, $5 planned loss, halts at $15 a day and $50 in total).
   - Configuration may only tighten it. A LIVE file with a larger value refuses to start.
   - In LIVE, every limit is also checked in absolute dollars, and the smaller limit wins.
   - The risk section is loaded, validated and hashed only by `velocity.risk`; `velocity.config` never hands it to any other module. The Orchestrator never gets a copy.
     - In code (S12-P01): the risk section and the allow-list sit in a `RiskContract`, outside `Settings.sections` and the `config_loaded` receipt, returned only by `Settings.risk_contract_for_risk("velocity.risk")` (exact caller match). An AST test in `tests/velocity/test_config.py` fails any module outside `velocity/risk/` and `velocity/config/` that reaches for it.
   - In LIVE_READ_ONLY the risk and portfolio sections must hash equal to `live.toml`'s, under the same ceiling (`docs/CONFIG_SCHEMA.md`).
   - Settings are read once and frozen: no hot reload. A halt may only tighten.
4. **Modes cannot drift into LIVE** (review F3). There are five files, one per mode:
   - `config/dev.toml`, `backtest.toml`, `paper.toml`, `live_read_only.toml` and `live.toml`.

   The process starts only when **all** of these agree:
   - the file's own `mode`;
   - the command-line mode;
   - the `--live` confirmation flag (LIVE only);
   - the Gateway port (4002 paper, 4001 live);
   - the account kind seen at connect (RK-5, `DU` = paper);
   - for LIVE, the account appearing on the allow-list held in machine-local settings.

   Any disagreement refuses to start. Going live is a deliberate change of several settings and checks, never one switch.
   - The agreement check is run by `velocity.risk` after startup reconciliation, using `BrokerReader.account()` (port and account kind); `velocity.config` checks only file against command line and `--live`. An account id with an unknown prefix (neither `DU` nor `U`) refuses, as `scripts/ibkr_check.account_kind` does.
5. **One source per mode, and a receipt** (review F4):
   - Settings come from the mode's TOML plus `~/velocity-data/settings.toml` (with knob defaults from `config/knobs.toml`, rule 6), and nothing else: no environment variables, dashboard files, chat commands, or command-line options other than the mode and `--live`.
   - `config_hash` = the SHA-256 of the effective settings as canonical JSON (sorted keys, Decimals as strings), plus the git commit. The allow-list enters it only as its keyed HMAC (rule 2), never as the ids or their plain hash.
   - Each start writes a `config_loaded` ledger record. A change since the previous start writes a `config_changed` record listing the keys.
   - `risk_review` carries the risk section's own hash.
6. **The knob registry and its budget** (review F5): `config/knobs.toml`.
   - Each knob records: name, section, owner, unit, value, status, evidence, code location, review date, and from S12 the previous value with its commit.
   - The budget is at most 25 tunable knobs before S19.
   - PROPOSED knobs may run in DEV, BACKTEST and PAPER. LIVE needs ACCEPTED status for every knob that moves money.
   - `tests/velocity/test_knobs.py` checks each value against its code constant. One definition per knob: the study panel imports the liquidity floor and the fee holiday from the engine.
   - Reporting counts how often each gate knob fires (V1's census).
   - **Precedence:** until S12 the code constant is the value and `knobs.toml` is its record (the test keeps them equal). From S12 the loader reads `knobs.toml` as the default. A mode file may set a knob only if its "may differ by mode" is yes (`docs/CONFIG_SCHEMA.md`). The effective value goes into `config_hash`.
7. **Secrets and sensitive values** (review F6, F7):

   | Item | Kind | Where | Needed in | When missing |
   |---|---|---|---|---|
   | Trello key and token | secret | Keychain `velocity-trello-key` / `velocity-trello-token` (env in CI) | board tooling | the board sync skips |
   | Telegram bot token, chat id | secret | Keychain | PAPER, LIVE (halt alerts, D19) | **no new entries** |
   | IBKR Flex token | secret | Keychain | PAPER, LIVE (reconciliation history) | **no new entries** |
   | IBKR username | secret | Keychain (Gateway login, never Velocity) | — | — |
   | IBKR account numbers | sensitive | full ids, only in the machine-local allow-list (compared exactly); masked everywhere else | LIVE | **refuses to start** |
   | Receipt key `velocity-receipt-key` | secret, 32+ characters | Keychain (machine-local) | any mode with a non-empty allow-list (keys the allow-list HMAC, rule 2) | **refuses to start** |
   | FRED, Alpha Vantage, Tiingo keys | secret | Keychain `velocity-*-key` | research | that source is skipped |
   | SEC contact, Drive path | personal | `~/velocity-data/settings.toml` | research | that source is skipped |

   - A missing safety secret is never replaced by an empty string. DEV, BACKTEST and CI never need one, so tests never touch the Keychain.
   - Only board tooling may read secrets from the environment.
   - Every **free-text** log line, Telegram message and error text passes through `velocity.reporting.redact` (accounts masked, tokens removed). Its test is `tests/velocity/test_redact.py`.
   - Structured ledger records never hold a secret: they are built from typed fields, with account ids masked at the source (`AccountSnapshot`, ARCHITECTURE §4.1), and are **not** passed through `redact`, so `config_hash`, `risk_hash`, archive SHA-256s and git commits survive.
   - The Keychain reader is the only way to read a secret, and it returns `redact.registered(value)` for every value it reads (which calls `register_secret`); token shapes in `redact` are only a backstop.
   - S18 drill: reboot the iMac without logging in, and check that Velocity fails closed with an alert.
8. **Where settings live:**
   - committed `config/<mode>.toml`, for non-sensitive knobs only;
   - machine-local `~/velocity-data/settings.toml`, never in git;
   - `settings.toml` is in `.gitignore`; `config/*.local.toml` is there only as a mistake guard, and the loader never reads it (two layers, nothing else);
   - the machine-local keys are a closed schema too (`docs/CONFIG_SCHEMA.md`, "Machine-local settings");
   - the loader refuses an account-number-shaped value in a committed file.
   - There is no `.env.example`, because Velocity reads no secrets from the environment.
- **Why:**
  - V1's "single-knob rollback" was silently overridden by a dashboard file for weeks (V8.17.1, research `05_…` §9.3);
  - a typo that drops a risk limit (review F1) must stop the process, not loosen it;
  - master prompt §§31–32 ask that a move from paper to live be difficult and that secrets never be printed;
  - V1's census lesson (`01_…`): knobs that never fire are noise.
- **Review closure (S04-P10, Juno 2026-10-12, `docs/reviews/S04-P10_REVIEW_2026-10-12.md`, PASS WITH FIXES):** M1 (rules 1, 2, 7; schema), M2 (rule 3; ARCHITECTURE §2, §3.1), the M3 text (rule 7), M4 (rule 1; schema), S1 (rule 3; schema), S3 (rule 8; schema), S4 (rule 6), S7 (rules 4, 5), S8 (rule 2), the `config_loaded`/`config_changed` contracts (`DATA_CONTRACTS.md` §3) and the N1 range and account-prefix nits are applied in the docs. The `redact` code and tests (M3, S2, S6) are Kai's; the named S12 tests, the census routing and `CLIENT_ID` registration (S5) are Atlas's; the schema records broker ids as wiring, not knobs.
- **Rollback of this ADR:** the rules live in one loader and one registry. Pydantic settings, or a single settings file, can replace them without changing callers. A knob's own rollback is its previous accepted value and commit.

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
  - a security is identified by its **IBKR conId** (stable across ticker and exchange changes). The US listing `<primary exchange>:<symbol>` is its readable name, never the ticker alone;
  - bars loaded since S05-P09 carry their `con_id` (nullable: older bars stay `NULL`; their conId is in the append-only `security_map` table from its `known_at`, S05-P11). Velocity's positions are matched to IBKR's by conId at reconciliation (EX-1). A ticker change makes a new `security_id` for the same conId; `security_map` (security_id, con_id, known_at) is the dated table that joins them (built in S05-P11; reading it to follow a ticker change is PROPOSED for S13/S14);
  - research runs are matched by company (a checksum-valid, normalized ISIN, then resolution), never by ticker alone across companies (`Report.company_key`, `botdata.normalize_isin`); a feature read by ticker alone is flagged, and a ticker two companies' runs share reads as AMBIGUOUS (`velocity/features/research.py`, S05-P10);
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

- **conId map (S05-P11):** bars stored before conIds were added are never rewritten; the append-only `security_map` table records each security's conId with its `known_at` (`scripts/backfill_con_ids.py`).

## ADR-010 · Research contract: BOT DATA as it comes (S06-P01) · ACCEPTED (follows the operator's D13 answer)

- **Operator (D13, 2026-10-11):** "feel free to use any format and gret creative on this but all reports are good".
- **Decision:**
  - Velocity's research contract is the operator's `stockbro.botdata.v1` (BOT DATA folder). The draft `09a_…` schema is retired.
  - `velocity/research/botdata.py` reads both file-name patterns and identifies a run by its content.
  - **Rejected (errors):**
    - the wrong schema; missing identity or clocks (a blank `run_id`, framework or ticker counts as missing); a missing "reference only" flag;
    - an evidence cutoff after generation (look-ahead), and a report generated more than 5 minutes after Velocity first had the file (`BAD_TIME`, a clock error; S06-P07, finding 5);
    - out-of-range scores, and scores written as text (`SCORE_TEXT`: "62.85" in quotes; finding 8);
    - the template's placeholder `run_id` (`PLACEHOLDER`; finding 10);
    - a wrongly typed section or field, and an object with a key given twice (`MALFORMED`; findings 1 and 11).
    - `read()` never raises: one bad file is rejected on its own and stops neither the archive nor the research feed. A UTF-8 byte-order mark is allowed.
  - **Kept with a warning:**
    - a provisional status; forecast probabilities that do not sum to 100;
    - an unknown engine version, or an engine whose framework is not the run's (`ENGINE_VERSION`: no engine key, so its scores compare with no other run);
    - a file name or `run_id` whose ticker, framework, version or time (more than 5 minutes) disagrees with the content (`NAME_MISMATCH`, `RUN_ID_MISMATCH`), and a `run_id` of another shape (`RUN_ID_FORMAT`). Real runs use `<time>_<TICKER>_<FRAMEWORK>`, some with `_v<version>`;
    - a score key on a scale other than 10 or 100, which is not read (`UNKNOWN_SCALE`), and a factor named twice (`SCORE_DUPLICATE`, both kept);
    - a target or support/resistance price that is not a number above zero, which is dropped (`BAD_LEVEL`; finding 9);
    - an ISIN that is not valid: wrong check digit or an unknown country prefix (`BAD_ISIN`; the run is then matched by ticker, S05-P10). The prefixes are ISO 3166 plus XS, EU, XA to XD, and AN (still on Schlumberger's ISIN).
  - Scores are stored out of 10, with the raw value and scale (D14). Ticker and framework are trimmed and upper-cased; `run_id` is trimmed (finding 10).
  - **Engine key:** the framework and the first version in the engine string's leading part. Older files say "S2601 Math & Validation Core v1.2 + …", which gives "S2601 v1.2" (INFERRED: the leading layer's version marks the release). Scores are compared only within one key.
  - Entry and stop levels are parsed from the plan's text, keeping the original wording. A level whose text names more than one price is marked uncertain and needs the Orchestrator's own check. Parsing fails closed (finding 2): "$1,234.50" is 1234.50; "a - b" is a range only when b is a price too (not "3 weeks" or "10%"); a text naming a currency other than the US dollar (`C$`, `A$`, `€`, `£`, `CAD` …) gives no price; a report whose `instrument.currency` is not USD gives only uncertain levels.
  - **Security resolution uses the ISIN only** (checksum-valid, else the ticker plus company name, ADR-009). The `cusip` field is passed through as given; it is not validated and not used (Juno's S06-P01 review, finding 6).
  - **The active run per company and framework** (company = the valid ISIN, else `TICKER:<ticker>:<company name words>`, so two companies' ISIN-less runs on one ticker never replace each other; finding 7). `active_runs` works on copies and leaves its input unchanged (finding 11):
    1. a run named in another run's `supersedes_run_id` is set aside, but only when both runs are the same company and framework. A link to another company or framework (`SUPERSEDES_OTHER`), to an unknown run (`SUPERSEDES_UNKNOWN`), to itself or around a cycle (`SUPERSEDES_CYCLE`) is ignored with a warning (finding 3);
    2. otherwise the latest `generated_at_utc` wins; two runs generated at the same moment get a `TIE` warning and the larger `run_id` wins;
    3. an identical copy of an already-seen `run_id` is a duplicate; two different files with one `run_id` are a `RUN_ID_CONFLICT` error and both are set aside until the operator resolves it (finding 4).
- **Knobs (ADR-002):** a report older than 14 days does not support a new entry (`STALE_DAYS`), PROPOSED, to be tested in S08; 5 minutes of clock slack between a report's time, its file name and its arrival (`CLOCK_TOLERANCE_MINUTES`), PROPOSED (the 16 real runs reached Drive 0 to 80 minutes after generation).
- **Evidence:**
  - the operator's template from Drive, kept byte for byte as a test fixture;
  - a test report filled with the real AIRO run's values (2026-10-08).
  - all 16 real files, mirrored to disk in S06-P03, pass the contract (`docs/research/botdata/VALIDATION_2026-10-12.md`, 16 of 16; 11 active runs), unchanged after the S06-P07 checks.
- **Rollback:** a single module; the raw files are kept unchanged.

## ADR-011 · SEC EDGAR through its own JSON APIs (S05-P07) · ACCEPTED (team decision; the operator allowed the SEC contact on S05-P06, 2026-10-12: "yes you have full permission")

- **Decision:** `velocity/data/sources/sec.py` reads `data.sec.gov` directly over HTTPS. It uses submissions for filing times and items, and companyfacts for every us-gaap and dei fact. It adds **no new dependency**. `edgartools` (MIT, scored 8/10 in S05-P06) stays an option for parsing filing text, such as the security class named in a Form 25.
- **Point in time:** a fact is known from its filing's EDGAR acceptance time, or else from the start of the next New York day. The store is `velocity/data/fundamentals.py` (append-only DuckDB at `~/velocity-data/fundamentals.duckdb`).
- **Fair access:**
  - a contact User-Agent from `~/velocity-data/settings.toml` (never in git);
  - about 8 requests a second, with back-off on 429, 403 and 5xx.
- **Evidence:** 23 of 23 US names loaded on 2026-10-12, about 345,000 facts (`docs/research/SEC_COVERAGE_2026-10-12.md`). Tests run on recorded responses.
- **Rollback:** one module; the raw JSON can be fetched again at any time.


## ADR-016 · The order path's seams: Executor layering, risk-issued approvals, split broker (S04-P08) · PROPOSED

- **Number:** ADR-012 to ADR-015 are reserved by S04-P06's open tasks.
- **Context:** Juno's S04-P01 and S04-P03 reviews found that risk could be skipped by construction, that LIVE-READ-ONLY relied only on IBKR's switch, that `Broker` and the engine's `Executor` were two unrelated names, and that `place()` had no answer for "sent but not acknowledged" (V1's double-fill class).
- **Decision** (detail in `docs/ARCHITECTURE.md` §§1, 2.1, 2.2, 3.1, 4.2):
  1. **Layering:** `Executor` is the engine's one seam. `SimExecutor` (built) is execution plus a simulated broker; `LiveExecutor` (`velocity.execution`) runs over `BrokerReader` and, where the mode allows, `BrokerWriter`.
  2. **Split broker:** reads and writes are separate objects. In LIVE_READ_ONLY (and DEV, BACKTEST) no writer object is constructed, so read-only does not depend on IBKR's switch alone.
  3. **Risk-issued approvals:** `Executor.submit` accepts only `Approved | Shrunk`, built only inside `velocity.risk` and recorded in the ledger first. Execution re-checks the approval against the ledger before writing an intent, per `(approval_id, leg)`, and refuses an approval issued in another mode (so a LIVE_READ_ONLY approval can never be sent in LIVE). The engine loop is the only coordinator and has a risk step in every mode (an explicit approve-all stub until S12).
  4. **Send-time checks** before every `place()`: account and mode (RK-5), a fresh `risk.confirm` (halt state, exposure, cash, the D18 cap), the conId contract check (US venue, USD, STK), then the fsynced intent.
  5. **`place()` contract:** returns `Acknowledged | Rejected | Refused | Unknown`, never raises for transport errors, is never retried, and refuses (`Refused`, which never changes the named intent's state) an `intent_id` it already sent. `orderRef` = `intent_id`, unique by Velocity's own rule.
  6. **History:** the API reads are today-only and say so (`OutsideApiWindow`); earlier days come from IBKR Flex.
- **Alternatives:**
  - one `Broker` with a `read_only` flag: rejected, a flag is one setting away from sending;
  - risk called by the Orchestrator: rejected, nothing would stop a caller passing an unchecked order;
  - `place()` raising on timeout: rejected, a generic retry wrapper turns it into a duplicate order (research 10 §2.6, [NT-IB]).
- **Evidence:** S04-P01 findings 1-6, S04-P03 findings 1-5, 7-8 (`docs/reviews/`); research 10 §2.6 (today-only executions, no `orderRef` uniqueness); V1 lessons on replay-live drift and double fills (`01_…` §§5-7).
- **Consequences:** S11 changes `runner.run()` (risk step, `Strategy` → `Orchestrator.decide`, `OrderRequest` inside `Proposal`) and migrates the study strategies; S12 builds `velocity.risk` with the approval type and an AST test that no other module constructs it; S13 builds the reader, writer and Flex history; every failure row of §5 becomes a fake-broker test (S04-P09).
- **Rollback:** the seams are Protocols. Merging reader and writer back, or replacing the approval check, changes wiring and one module each, not callers; the data formats that depend on them are `order_intent.approval_id` and `route`, `risk_review.stage` and `mode`, `order_event.place_result` and `fill.source`.

## ADR-017 · Broker path: TWS API through IB Gateway, US-listed only, stops resting at IBKR, weekly login (S13-P01) · ACCEPTED (operator, Trello, 2026-10-12: "yes approved.")

- **Context:** research 10 recommended the TWS API through IB Gateway (§2.7) and left four questions for S13: does the Canadian API ban also bind the paper account, do stops keep working with the Gateway off, how the weekly login runs, and which Python client sends orders (ADR-005 deferred it here; ADR-006 left NautilusTrader's adapter open). ADR-016 already fixes the order path's seams. This ADR fixes the broker underneath them.
- **Evidence and labels.** Re-reading IBKR's and CIRO's pages on 2026-10-12 was blocked: this session's network policy refused `interactivebrokers.com` and `ibkrguides.com` (proxy 403). "PROVEN" below means IBKR's own page, quoted in research 10 on 2026-10-10; it was not re-read today.
  1. **Canadian ban, live accounts. PROVEN** ([T-CA] https://www.interactivebrokers.com/docs/tws-api/doc/notes-limitations/limitations/canadian-residents-restricted-from-programmatically-trading-canadian-products; [W-CA], same text in the Web API docs): IBKR Canada does not allow API orders "for products traded on a Canadian exchange or other marketplace", citing CIRO and IIROC Dealer Member Rule 3200 A.1.(b)(i). US-listed stocks are outside that wording (PROVEN by the wording; community reports agree, [QC-CA]).
  2. **Canadian ban, paper accounts. UNVERIFIED.** IBKR's page does not mention paper. INFERRED both ways: the CIRO rule governs orders reaching a marketplace, which paper orders never do; but IBKR may enforce it per account entity anyway. **It does not change the design:** Velocity refuses any contract that is not `STK`, `USD` and on a US venue, in every mode, before the intent is written (ARCHITECTURE §3.1 check 3; ADR-009; D1). So a paper result can never include a Canadian order, whatever IBKR's paper engine would allow.
  3. **Where stops live. PROVEN** ([IB-ORDERS] https://www.interactivebrokers.com/en/trading/orders/stop.php; [T-STATUS] https://www.interactivebrokers.com/docs/tws-api/doc/order-management/order-status/understanding-order-status-message): an acknowledged stop is held natively by the exchange where it supports the type, otherwise simulated by IBKR "on its books" and sent when triggered; "Submitted" means working at the destination. Only these live on the client: untransmitted (`transmit=False`) orders, "cleared on restart" ([T-PLACE]); orders entered while the Gateway has lost its server link, queued locally and "deleted" if the Gateway closes meanwhile ([T-RESUB]); and TWS-side algos such as Accumulate/Distribute ([IB-ACCDIST]).
  4. **Stops keep working with the Gateway shut down. INFERRED** from 3: a native or IBKR-simulated GTC stop is held on IBKR's side, so neither the Gateway nor the iMac is in its path. Not yet observed: the Gateway-kill test V13-16 is the proof, in paper.
  5. **Paper stops are always simulated. PROVEN** ([PAPER-ABOUT] https://www.ibkrguides.com/clientportal/aboutpapertradingaccounts.htm, page dated 2026-02-11): "stops and other complex order types are always simulated", fills come from the top of the book. INFERRED: a paper Gateway-kill test proves Velocity's plumbing and that IBKR holds the order, not live trigger and fill quality.
  6. **Outside regular hours. PROVEN** ([T-ORDERREF] https://www.interactivebrokers.com/docs/tws-api/ref/order): `outsideRth=false` (the default) triggers and fills only in regular hours. **GTC. PROVEN** ([IB-ORDERS]): GTC orders are auto-cancelled on splits, stock distributions, dividends over 3% or special dividends, after 90 days without a login, and at the end of the calendar quarter after the current one; they are Do-Not-Reduce, so ordinary dividends do not move them. **Native vs simulated per US venue for STP: UNVERIFIED** (V13-07; it can only be seen on live orders).
  7. **Weekly login. PROVEN** ([T-GW] https://www.interactivebrokers.com/docs/tws-api/doc/architecture/the-trader-workstation/the-ib-gateway; [G-AUTORESTART] https://www.ibkrguides.com/tws/usersguidebook/configuretws/auto_restart_info.htm): no headless login; with auto-restart the Gateway runs a week; a manual 2FA login is needed weekly; sleep, power loss and OS-update restarts break auto-restart. **The exact weekly time: UNVERIFIED** (IBKR's pages say Saturday night, Sunday 01:00 ET and Monday; V13-03). IBC, the old auto-login tool, is retired (research 10 §0.4).
  8. **Modify, not cancel-and-replace. PROVEN** ([T-MODIFY], [T-PLACE]): re-sending `placeOrder` with an open order's id modifies it, only from the same client id and username; order ids are bound to the client id that placed them ([T-ACTIVE]).
- **Decision (PROPOSED):**
  1. **Path:** the TWS API through **IB Gateway (Stable channel)** on the iMac, localhost only. Separate paper (port 4002, `DU…` account) and live (port 4001) Gateways, both logged in with Velocity's own username (D4). Velocity reaches them only through ADR-016's `IbkrReader` and `IbkrWriter`.
  2. **Live starts read-only:** IBKR's Read-Only API switch stays on for the live Gateway until the gates pass and the operator approves the test-dollar stage in writing; LIVE_READ_ONLY also builds no writer (ADR-016). Before every send, the account kind and port must match the mode (ARCHITECTURE §3.1 check 1).
  3. **US-listed only, enforced by Velocity:** not by trusting IBKR. Velocity never sends a Canadian-venue order in any mode, paper included. The research step V13-02 ("send a TSX order in paper and record the error") is **dropped**: it would itself be an automated order to a Canadian exchange (AGENTS.md). V13-01 (ask IBKR Canada) stays as a written question the operator may send; its answer is informational only.
  4. **Protective stop:** every open position has exactly one **SELL STP, `tif=GTC`, `outsideRth=false`**, for the quantity IBKR holds, resting at IBKR (RK-4). Not STP LMT (it may not fill on a gap), not a client-side algo, never `transmit=false` left pending.
  5. **Entry:** a bracket: a limit parent (DAY or GTD) and the GTC STP child, so protection exists from the first fill (research 10 §2.5). Partial-fill behaviour of the child is V13-05.
  6. **Daily ratchet by amend:** the stop is raised after the close by modifying the **same IBKR order** (same order id, same client id), never cancel-then-place. A failed or unknown amend leaves the old stop working: alert, never cancel first. **Interface gap found:** ADR-016's `BrokerWriter` has `place` and `cancel` only, and `place` refuses an id it already sent. PROPOSED addition (S13, for Juno's review): `amend(intent) -> PlaceResult` for protective stops only. The amend is its own ledger intent that names the stop it changes and its new stop price; risk may only tighten it; IBKR's `orderRef` stays the original stop's. Unlike `place`, an amend that returned `Unknown` may be sent again under its own id, but only while it is the latest amend for that stop and the shares held are unchanged; otherwise a new amend is computed from a fresh reading. Each amend carries the working values it was computed from (`from_stop`, `from_quantity`), and the writer applies it only when the working stop still equals those or its targets, else `Refused(AMEND_STALE)`. (Amended by Juno's S04-P09 review, finding 3: the earlier wording, "setting the same price twice is harmless", let a stale re-send resize the stop above the shares held.)
  7. **Fixed client id:** the writer always uses the one `broker.client_id` from the mode's file (1–999, never 0 or 17; `docs/CONFIG_SCHEMA.md`), so a restarted Velocity can still amend its own stops (V13-06).
  8. **Python client:** **`ib_async`** (BSD, already hash-pinned in `requirements/ibkr.txt` and proven read-only on paper, ADR-005) for both reader and writer, behind the ADR-016 seams. Switch to the official `ibapi` if `ib_async` stops being maintained, fails a V13 paper test, or before Python 3.16 removes the asyncio API it uses. NautilusTrader's adapter is not used in the order path (ADR-006: the state machine is Velocity's own, ARCHITECTURE §5).
  9. **Gateway down or logged out:** no sends of any kind (entries, amends, re-places), and no new entries until the account check and startup reconciliation are clean; resting stops keep protecting; Telegram alert (D19); CANCEL_PENDING_ENTRIES once connected again (ARCHITECTURE §3.2). Operator steps: `docs/runbooks/IBKR_WEEKLY_LOGIN.md`.
- **Alternatives:**
  - Web API through the Client Portal Gateway: rejected for an individual account (browser login, nightly reset, 60 s keep-alive; first-party OAuth not offered to retail; research 10 §2.3);
  - auto-login tools (IBC, IBeam): rejected (IBC retired; stored passwords; the 2FA step still needs a person);
  - stops held by Velocity (send a market sell when the price crosses): rejected, protection would depend on the iMac and the Gateway being up;
  - STP LMT protection: rejected for now, a gap can leave the position unprotected;
  - ratchet by cancel-and-replace: rejected, it opens a window with no stop or with two;
  - official `ibapi` now: kept as the fallback. It is IBKR-supported but GPL from 10.49, only on IBKR's download page (it cannot be pip hash-pinned), and verbose; one library for reads and writes is simpler.
- **Consequences:** S13's packages build to this ADR; the fake broker (S04-P09, `velocity/broker/fake.py`) has the amend cases, and ARCHITECTURE §4.2 now specifies `amend` (ADR-018); S17 (paper) runs V13-03 to V13-06 and V13-16 before Gate I; the iMac gets never-sleep and no-auto-update settings; the operator logs in weekly.
- **Open questions (to settle in S13 and S17 paper, none needs live orders):** V13-01 (IBKR's written scope of the ban, including paper); V13-03 (exact weekly login time); V13-04 (`orderRef` round-trips on a retail account); V13-05 (bracket child on partial fills); V13-06 (amend after an auto-restart and the weekly login); V13-07 (native or simulated stops per venue; trigger method); V13-08 (GTC expiry date; does API activity count as a login for the 90-day rule); V13-16 (Gateway-kill test). Whether `orderRef` can change on an amend is UNVERIFIED (keep it unchanged).
- **Rollback:** the path sits behind the ADR-016 seams. Changing the client library is one module (`velocity.broker`); dropping the amend falls back to "a new stop, then cancel the old one" under an OCA group, at the cost of a moment with two stops; reverting the paper/live Gateway split changes settings only.

## ADR-018 · Order safety: write-ahead submission, one seller per position, dedicated-account reconciliation (S04-P09) · PROPOSED

- **Context:** Juno's S04-P04 review (`docs/reviews/S04-P04_REVIEW_2026-10-12.md`) found that the §5 design left V1's incident classes open: a crash between the intent and the send (double fill), two sell orders on one position (the V7.4.4 ghost double fill, reproduced in the engine), and broker positions or orders the ledger does not own. The operator answered on S04-P09 (2026-10-12): "this account will be dedicated to this bot".
- **Decision (PROPOSED; detail in ARCHITECTURE §5):**
  1. **Write-ahead.** `SUBMISSION_PENDING` is fsynced immediately before `place()`. At restart, anything at or past it without a broker acknowledgement is `UNKNOWN`. An intent is never sent twice under its own id; a still-wanted trade gets a new decision and a new intent only after the old one is `ABANDONED` on positive evidence (`orderRef`, recorded `order_id` + `client_id`, Flex), read while connected and after a reconnect settle period.
  2. **Identity.** Planned `order_id` and the mode's fixed `client_id` are recorded in the intent; one Velocity process per runtime folder (exclusive lock); the id allocator observes the ledger before its first id; one id namespace per mode.
  3. **One seller per position (Invariant S).** One protective SELL STP GTC per position, in the position's OCA group (`ocaType=1`), sized to the shares held less any working TRIM. A full exit joins that OCA group. A TRIM (and a REDUCE) is a MOO sent before the open, only after the stop has been amended down by its size; if it has not filled by the end of the opening auction, the stop is amended back. The OCA group name is fixed per position. On `FLAT`, any leftover Velocity sell is cancelled and watched for late fills. Stops are raised or resized only by `BrokerWriter.amend` (same IBKR order; never cancel first; never lower; compare-and-set on the working stop, `AMEND_STALE`).
  4. **Protection is never blocked.** Halts, mismatches and disconnects act on entry orders only. Placing or amending a stop to the shares held is always allowed (risk may only tighten), but its price must sit below a fresh reference price; after IBKR cancels a stop on a corporate action the price is adjusted first, and without a fresh price no stop is guessed and the position is escalated (ARCHITECTURE §5.2 rule P). Reconciliation expects split-adjusted quantities.
  5. **Dedicated account.** Reconciliation classifies every item as `KNOWN`, `KNOWN_QTY_DIFF` (explained by Velocity's own executions), `UNEXPLAINED_QTY`, `ORPHAN_POSITION`, `FOREIGN_ORDER`, `DUPLICATE` or `MISSING_AT_BROKER`. Anything Velocity did not create or cannot explain is an anomaly: reported, never adopted, traded, cancelled or modified, and entries stop account-wide until an `operator_confirmation` record in the operator's words and a CLEAN re-check. Velocity never enters a security that holds an orphan, a foreign order or an unexplained quantity, even after a confirmation.
- **Alternatives:**
  - "the exit modifies the stop into the exit": rejected for now, changing an order's type by modify is UNVERIFIED at IBKR;
  - cancel the stop, then send the exit: kept as the fallback (below);
  - OCA type 2 (proportional reduction) for TRIMs: UNVERIFIED behaviour, so not relied on;
  - re-send an `UNKNOWN` intent under its own id once "not found": rejected, a client-side queued order or a non-round-tripping `orderRef` hides it (review F1, F9);
  - shared account with a "never trade a security the operator holds" rule: not needed, the operator chose a dedicated account.
- **Evidence:** OCA groups, modify-by-same-id and client-id binding: PROVEN in IBKR's documentation as quoted in research 10 §2.5-2.6 (not re-read today). OCA joining an existing order, OCA on a partial fill, bracket children on a partial fill (V13-05), `orderRef` round-trip (V13-04): UNVERIFIED, paper tests in S17. The writer rules for `place`, `cancel` and `amend` (including the `AMEND_STALE` compare-and-set) are built and tested on an in-memory fake (`velocity/broker/`, `tests/velocity/test_broker_fake.py`; 39 tests, no connection). The fake tests the writer contract only (one process, no ledger, reconciliation, OCA, fills or 1100 queue): the rest of this ADR is PROPOSED design until S13's tests and the S17 paper runs.
- **Consequences:** S13 builds `IbkrWriter` to this contract and turns each row of ARCHITECTURE §5.4 into a fake-broker test before any paper order (review F13). S14 builds the classes of §5.3. S11 adds `cancel`/`modify` and OCA semantics to the engine's `Executor` seam, so the backtest prices the same one-seller rule (review F3). One new PROPOSED knob, `broker.reconnect_settle_seconds`, is registered in S13.
- **Rollback:** if OCA joining fails in paper, a full exit cancels the stop first and is sent only once IBKR confirms the cancel. Exits, TRIMs and REDUCEs are market-on-open orders sent before the open (ARCHITECTURE §5.2 rule c), and stops trigger only in regular hours (`outsideRth=false`), so the unprotected window should be the pre-open only (INFERRED; UNVERIFIED until the S17 paper runs). An exit that does not fill makes the position `UNPROTECTED`, and the stop is re-placed. Reverting the dedicated-account rule needs a new operator decision.

## ADR-018 · Earnings blackout, interim and fail closed (S11-P05) · PROPOSED (team rule inside D18 and OR-2; study VH-06 decides)

- **Context:**
  - OR-2 lists the earnings calendar as an Orchestrator input.
  - Remy's review (`docs/reviews/S11-P08_TRADER_REVIEW_2026-10-12.md`, finding 1) found that in the small SI2601 names, 13.5% of earnings sessions opened 10% or more lower, against 0.5% of other days (a description on 21 hand-picked names; INFERRED as a risk, not a tested rule).
  - Under D18, one such gap on a $150 position costs more than the $15 daily halt and three times the $5 planned loss.
- **Decision (interim):**
  - No new entry when the stock's next earnings release reacts within `EARNINGS_BLACKOUT_SESSIONS` sessions (10; PROPOSED knob, `config/knobs.toml`) after the deciding close.
  - The next release is the date on Alpha Vantage's free earnings calendar, counted only from the time Velocity fetched it (raw files in `~/velocity-data/earnings/`). Without one, it is the estimate from SEC 8-K item 2.02 release times public at the decision (`velocity/data/earnings.py`: the earliest of each release a year later and the last release plus whole quarters).
  - A release with an unknown time of day counts as before the open (the earlier, safer reaction).
  - A stock with no known or estimated date (foreign filers such as TLX, METX, RKV) is not blocked, but the decision records "date unknown". S11-P03 may size it down (PROPOSED).
  - Open positions get an "earnings ahead" flag. Whether to exit before (PROPOSED default: sell at the open of the last session before the reaction) or hold is S11-P03's rule, set by VH-06.
- **Evidence and test:**
  - the dates are tested point in time (`tests/velocity/test_earnings.py`: a calendar fetched after a decision is never used; a moved date replaces the old one only from its fetch);
  - VH-06 is pre-registered (`docs/studies/VH06_PREREG.md`, SHA-256 `c34256c77e0f3a91d5e5cf0da5d774cc0c4912b908978d5232018a8b61530f0f`) and runs in S08-P09 on the broad universe;
  - the weekly view is `scripts/earnings_calendar.py` (`docs/research/EARNINGS_WEEK_<date>.md`).
- **Alternatives:**
  - no blackout: rejected for the $300 test, because the measured tail can break D18 in one gap;
  - block unknown dates too: rejected for now, because it would bar every foreign filer outright. VH-06 reports how many signals have no date.
- **Rollback:** the knob (0 turns the blackout off), or the one function `in_blackout`. VH-06's verdict replaces this interim rule either way.
