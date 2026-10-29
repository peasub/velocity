# Velocity decisions (ADRs)

Every lasting choice is recorded here (master prompt §§77-78); a material change follows §88. The operator's own decisions (D1–D19) live in `planning/backlog.json` in the operator's own words: an ADR quotes them, never restates them in other words. Deferred decisions are listed at the end.

**Template** (ADR-012 onward in full; ADR-001 to ADR-011 carry the same parts more briefly):
- **Context:** the question, and what forced it.
- **Decision:** what is chosen. An item still open inside an ADR is marked PROPOSED and names the package that settles it.
- **Alternatives:** what else was considered, and why not.
- **Consequences:** affected sprints, gates, interfaces and data, migration, and risks (§88).
- **Evidence:** each claim labelled PROVEN (with its source), INFERRED, PROPOSED or UNVERIFIED.
- **Rollback:** how to undo it, and at what cost.
- **Status:** one of the three below, with who decided and when.

**Status rules** (AGENTS.md points here):
- **PROPOSED:** the team's proposal, until Juno (`velocity-reviewer`) has reviewed it with no open must-fix.
- **ACCEPTED:**
  - by the team, after that review, only when no operator-reserved subject is involved (requirements §8: any move toward real money, the mode included; a risk number for real money; new markets or instruments; anything that spends money);
  - for an operator-reserved subject, only as far as the operator's own words reach, quoted with date and place; Juno's review checks the quote and its scope.
  - An ADR may be accepted in part; its status line then names the accepted items.
- **SUPERSEDED by ADR-0xx:** it names its successor, and its text stays.
- "In use" is not a status. Code may run on a PROPOSED ADR in DEV, BACKTEST and PAPER, but before real money every ADR on the order and risk path must have passed Juno's review with no open must-fix (ADR-012).

## ADR-001 · Storage (S04-P02; revised in S05-P09 after Juno's review) · ACCEPTED in part

- **Context:** point-in-time market, research and fundamentals data, plus a durable record of intent, on one Mac, with no server and no cost (D5, D6).
- **Built today:**
  - **Market data:** daily bars in a single DuckDB file (`velocity/data/store.py`, `~/velocity-data/bars.duckdb`; the broad universe in `broad.duckdb`).
    - Inserts are append-only and atomic per batch. **One recorded exception** (S08-P10, 2026-10-14): the IBKR rows loaded up to 2026-10-14 00:35:26 UTC held volume in round lots, and `scripts/migrate_volume_lots.py` multiplied them by 100 in place, once per store, recorded in `store_migration`. It changed volume only. The loader's logged checksums of those batches now verify with volume divided by 100 (Juno's S08-P10 review, F5).
    - Bars loaded since S05-P09 carry their IBKR `con_id`; the column is nullable. Older bars stay `NULL` (never rewritten); their conId is in the append-only `security_map` table from its `known_at` (`scripts/backfill_con_ids.py`, S05-P11).
    - Every point-in-time read refuses a naive time through `as_utc` (S05-P10, S05-P11):
      - the bar and fundamentals stores, which also run their DuckDB sessions in UTC;
      - `MarketView`, the research provider's `candidates`, `research_features`;
      - the calendar's `last_closed_session`;
      - `corporate.adjustment_factors` and `history.known_by` (S05-P12): with these, every point-in-time read is covered.
    - Loads are full pulls of `--years` per security (`scripts/load_history.py`, with `--skip-loaded`); there is no incremental mode yet.
  - **SEC facts and events:** `velocity/data/fundamentals.py`, `~/velocity-data/fundamentals.duckdb`.
  - **Research:** BOT DATA files are copied byte for byte into `~/velocity-data/botdata/archive/`, with an append-only `manifest.jsonl` of hashes (`velocity/research/archive.py`).
    - Its `archived_at` is the one record of Velocity's first-seen time per SHA-256 (S06-P02, P03-10). The mirror job is its only writer: under an exclusive lock, on the wall clock only (`mirror` takes no clock, so a replay's clock cannot write; a wall clock behind the newest record is refused; Juno's S06-P02 round-2 review, must-fix 1), appended in one fsynced write. The provider only reads it, and a file with no record is invisible until the mirror records it.
    - The old provider-written `arrivals.json` is never read or written; one left in an archive is kept as evidence only.
    - Fresh-report requests and their delivery marks are an append-only list outside the archive, written only in PAPER and LIVE (`velocity/research/requests.py`).
  - **Decision ledger** (S11-P02; the head anchor is S11-P07, in review): one append-only, hash-chained JSON Lines file for every record kind (`velocity/ledger/log.py`; `journal_path` is reserved and unused).
    - Each line is written with `O_APPEND` and fsynced before anyone acts on it (before any broker call).
    - `open` checks the whole chain and the head anchor: a torn line, a broken chain or a cut-off file refuses, and new entries stop (fail closed; ARCHITECTURE §3.2). Nothing is truncated silently; repair is an operator step (`docs/runbooks/LEDGER_REPAIR.md`).
    - One-time ids (`decision_id`, `intent_id`, `exec_id`, an approval's leg) can never be used twice.
  - All of this is outside git.
- **Price convention:**
  - IBKR `TRADES` bars are **split-adjusted by IBKR, not dividend-adjusted**. `velocity/data/corporate.py` therefore applies only dividends to them (each put on the bars' split scale first) and refuses to mix conventions. A source must be listed in `SPLIT_ADJUSTED_SOURCES` or `RAW_SOURCES`; any other label is refused (S05-P10).
  - **Known limitation:** after a split, IBKR re-states the whole history. A backtest using the load time as its vintage sees split-scaled prices before the split was announced. That is a small look-ahead in price scale. The $5 floor and the per-share commission are also read on adjusted prices: before a later reverse split a stock can pass the floor while it traded below $5 and its commission is understated; before a later forward split its commission is overstated. There is no simple fix without a raw-price source and split history, so it is not corrected. Since S05-P10 it is stated next to every backtest result (`SPLIT_BASIS_CAVEAT` in `velocity/studies/baselines.py`, used by `scripts/run_vh_studies.py` and `scripts/run_baselines.py`).
- **Not built yet (PROPOSED):**
  - **Parquet:** a weekly `EXPORT DATABASE … (FORMAT PARQUET)` of each closed DuckDB file, for backup and for reading without DuckDB. Until it exists, the rollback is "re-pull from the source".
  - **Protective stops after a broken chain** (S13, with the order path): their intents go to a new chain segment whose first line records the break and the last good hash, so protection is never blocked and the break stays visible (ARCHITECTURE §3.2).
  - **Backup (S18 builds it and tests a restore):** the bar and fundamentals databases (copied only while closed, never mid-write), the research archive with `manifest.jsonl` (the first-seen times), the report request list, the ledger, the journal and the snapshots. The target is a second disk, weekly.
- **Retention and refresh:**
  - built: everything is kept; superseded rows are kept with their `known_at`;
  - PROPOSED (not built): daily incremental pulls, plus a monthly full re-pull to catch IBKR revisions. Each re-pull is a new vintage, about 25M rows for the broad universe, which grows the database. Today every load is a full `--years` pull (`scripts/load_history.py`).
- **Why DuckDB:** one local file and plain SQL, with no server and no cost. It scored 13/14 in the S01-P05 review.
- **Alternatives:** ArcticDB (BSL, not open source; S01-P05); plain Parquet files (no transactions, no SQL); a database server (a service to run and back up). INFERRED: none fits one Mac at no cost as well.
- **Consequences:** every point-in-time read goes through `known_at` and `as_utc` (ADR-008); backups copy closed files only (S18); the split-basis caveat travels with every result.
- **Evidence:** PROVEN: the "Built today" items match the code (Juno, S05-P09 to S05-P12 reviews; S11-P02 review). PROPOSED: the "Not built yet" items.
- **Rollback:** the stores sit behind `BarStore`, `FundamentalsStore` and `AppendLog`, and every source can be read again (IBKR and SEC re-pulls; BOT DATA files kept byte for byte), so another store is a migration, never a data loss. The ledger is the exception: it cannot be re-pulled, so it is backed up (S18).
- **Status:** ACCEPTED by the team for what is built (no operator-reserved subject; Juno's must-fix findings on it closed in S05-P09 to S05-P12 and S11-P02). The "Not built yet" items stay PROPOSED until their packages build them and Juno reviews them.

## ADR-002 · Settings, knob budget and secrets (S04-P05; revised in S04-P10 after Juno's reviews) · PROPOSED

**The rules every later package builds on.** The loader is built in S12 (`velocity.config`).

1. **Closed schema; it fails closed** (review F1).
   - The schema is in `docs/CONFIG_SCHEMA.md`.
   - Any of these **refuses to start**, naming the key: an unknown key, a wrong type, an out-of-range value, or a missing required key. It never warns and carries on.
   - **No defaults** for the mode, the account allow-list, the broker port and client ID, any risk limit or the D18 cap. They must be written explicitly: the account allow-list in machine-local settings (rule 8), everything else in the mode's file.
   - The `broker`, `account` and `notify` sections apply only in PAPER, LIVE_READ_ONLY and LIVE; a DEV or BACKTEST file that contains one refuses to start. There is no `read_only` setting: read-only is wiring (ADR-016 rule 2).
   - Defaults exist only for research knobs, and only as registered in `config/knobs.toml`.
2. **Three owner classes** (review F2; `config/knobs.toml`):
   - `OPERATOR`: the LIVE total capital, the D18 cap, the account allow-list and the mode. It changes only by a reviewed commit citing the operator's words in `planning/backlog.json`, and a CI check compares the value with the recorded answer.
     - Exception: the account allow-list is never in git, so CI cannot check it. It holds full account ids, is compared exactly, and changes only on the runtime host. Each start records its masked form (`redact.mask_account`) and an HMAC-SHA256 of the sorted ids in `config_loaded`, keyed by the machine-local secret `velocity-receipt-key` (rule 7). A plain SHA-256 is not used: with the mask it can be brute-forced back to the id in under a second (Juno, S12-P01 review M3). A non-empty allow-list without that key refuses to start. A change writes `config_changed` and sends a Telegram alert.
     - The operator answered D18's question on 2026-10-12: "it needs to be dynamic. right we are doin paper to test the fucntions there do learning". So the $300 total stays OPERATOR (rule 3), and the per-trade numbers inside it are RISK-owned, tuned with paper evidence. S12-P02 built that split (PROPOSED until Juno reviews; `docs/CONFIG_SCHEMA.md`, "The D18 split"): `max_positions`, `max_position_usd`, `planned_loss_per_trade_usd`, `daily_halt_usd` and `total_halt_usd` are RISK knobs `live_<key>` in `config/knobs.toml`, each tighten-only under its D18 ceiling.
     - 2026-10-29 (Juno's S12-P02 review, S3): the $50 total halt was first kept OPERATOR "as the stricter choice". That label was wrong: Claude set the number as delegated (the D18 answer), and the operator's "it needs to be dynamic" covers it. It is now the knob `live_total_halt_usd`, held at $50 by team choice; only the $300 is in the operator's words.
   - `RISK`: paper limits inside requirements §7, and the $300 test's other limits inside the D18 ceiling, the total halt included (knobs `live_<key>`; the loader refuses a knob above its ceiling and a LIVE value above its knob).
   - `RESEARCH`: strategy and data knobs, changed only with study evidence (`docs/studies/PROTOCOL.md`).
3. **The D18 ceiling is code, not configuration:** a constant in `velocity.risk` ($300 total, 2 positions, $150 each, $5 planned loss, halts at $15 a day and $50 in total).
   - Configuration may only tighten it. A LIVE file with a larger value refuses to start. So may the team's RISK knobs for the per-trade limits (rule 2): they tighten the ceiling, never raise it.
   - In LIVE, every limit is also checked in absolute dollars, and the smaller limit wins.
   - The risk section is loaded, validated and hashed by `velocity.config` and handed only to `velocity.risk`, which never parses it again; no other module gets it. The Orchestrator never gets a copy.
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
   - for LIVE_READ_ONLY and LIVE, the account appearing on `live_allow_list`, and for PAPER on `paper_allow_list` when it names any; both lists are held in machine-local settings.

   Any disagreement refuses to start. Going live is a deliberate change of several settings and checks, never one switch.
   - The allow-list is split by kind (Rowan, 2026-10-28; PROPOSED until Juno reviews): `account.paper_allow_list` holds only `DU…` ids and may be empty, `account.live_allow_list` only `U…` ids and must not be empty in LIVE_READ_ONLY or LIVE. Each mode hands risk only its own list (`docs/CONFIG_SCHEMA.md`).
   - The agreement check is run by `velocity.risk` after startup reconciliation, using `BrokerReader.account()` (port and account kind); `velocity.config` checks only file against command line and `--live`. An account id with an unknown prefix (neither `DU` nor `U`) refuses, as `scripts/ibkr_check.account_kind` does.
5. **One source per mode, and a receipt** (review F4):
   - Settings come from the mode's TOML plus `~/velocity-data/settings.toml` (with knob defaults from `config/knobs.toml`, rule 6), and nothing else: no environment variables, dashboard files, chat commands, or command-line options other than the mode and `--live`.
   - `config_hash` = the SHA-256 of the effective settings as canonical JSON (sorted keys, Decimals as strings), plus the git commit. The allow-list enters it only as its keyed HMAC (rule 2), never as the ids or their plain hash.
   - Each start writes a `config_loaded` ledger record. A change since the previous start writes a `config_changed` record listing the non-risk keys that changed, with true/false flags for the risk section and the allow-list (field names in `docs/DATA_CONTRACTS.md` §3, which the ledger requires).
   - `risk_review` carries `risk_hash`: the SHA-256 of the risk and portfolio sections together, the same value as in `config_loaded`.
6. **The knob registry and its budget** (review F5): `config/knobs.toml`.
   - Each knob records: name, section, owner, unit, value, status, evidence, code location, review date, and from S12 the previous value with its commit.
   - The budget is at most 25 tunable knobs before S19.
   - PROPOSED knobs may run in DEV, BACKTEST and PAPER. LIVE needs ACCEPTED status for every knob that moves money.
     - Not enforced yet: the loader does not read `status`, so LIVE loads today with the PROPOSED `live_*` knobs. S16 enforces it before the first real order; every knob with a `ceiling` field moves money by definition (Juno's S12-P02 review, S5).
   - `tests/velocity/test_knobs.py` checks each value against its code constant. One definition per knob: the study panel imports the liquidity floor and the fee holiday from the engine.
   - Reporting counts how often each gate knob fires (V1's census).
   - **Precedence:** until S12 the code constant is the value and `knobs.toml` is its record (the test keeps them equal). From S12 the loader reads `knobs.toml` as the default. A mode file may set a knob only if its "may differ by mode" is yes (`docs/CONFIG_SCHEMA.md`). The effective value goes into `config_hash`.
7. **Secrets and sensitive values** (review F6, F7):

   | Item | Kind | Where | Needed in | When missing |
   |---|---|---|---|---|
   | Trello key and token | secret | Keychain `velocity-trello-key` / `velocity-trello-token` (env in CI) | board tooling | the board sync skips |
   | Telegram bot token, chat id | secret | Keychain `velocity-telegram-token` / `velocity-telegram-chat` | PAPER, LIVE (halt alerts, report requests; D19) | **no new entries**; report requests stay pending |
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
   - The Keychain reader (`velocity/config/keychain.py`, S06-P02) is the only way to read a secret, and it returns `redact.registered(value)` for every value it reads (which calls `register_secret`); token shapes in `redact` are only a backstop.
   - S18 drill: reboot the iMac without logging in, and check that Velocity fails closed with an alert.
8. **Where settings live:**
   - committed `config/<mode>.toml`, for non-sensitive knobs only;
   - machine-local `~/velocity-data/settings.toml`, never in git;
   - `settings.toml` is in `.gitignore`; `config/*.local.toml` is there only as a mistake guard, and the loader never reads it (two layers, nothing else);
   - the machine-local keys are a closed schema too (`docs/CONFIG_SCHEMA.md`, "Machine-local settings");
   - the loader refuses an account-number-shaped value in a committed file.
   - There is no `.env.example`, because Velocity reads no secrets from the environment.
- **Context (why):**
  - V1's "single-knob rollback" was silently overridden by a dashboard file for weeks (V8.17.1, research `05_…` §9.3);
  - a typo that drops a risk limit (review F1) must stop the process, not loosen it;
  - master prompt §§31–32 ask that a move from paper to live be difficult and that secrets never be printed;
  - V1's census lesson (`01_…`): knobs that never fire are noise.
- **Review closure (S04-P10, Juno 2026-10-12, `docs/reviews/S04-P10_REVIEW_2026-10-12.md`, PASS WITH FIXES):** M1 (rules 1, 2, 7; schema), M2 (rule 3; ARCHITECTURE §2, §3.1), the M3 text (rule 7), M4 (rule 1; schema), S1 (rule 3; schema), S3 (rule 8; schema), S4 (rule 6), S7 (rules 4, 5), S8 (rule 2), the `config_loaded`/`config_changed` contracts (`DATA_CONTRACTS.md` §3) and the N1 range and account-prefix nits are applied in the docs. The `redact` code and tests (M3, S2, S6) are Kai's; the named S12 tests, the census routing and `CLIENT_ID` registration (S5) are Atlas's; the schema records broker ids as wiring, not knobs.
- **Evidence:** PROVEN: V1's settings incidents (V8.17.1, research `05_…` §9.3; the census lesson, `01_…`; cited above); Juno's S04-P05 and S04-P10 reviews (`docs/reviews/`); the loader and its fail-closed tests (`velocity/config/`, `tests/velocity/test_config.py`, S12-P01). INFERRED: the rules close those incident classes.
- **Alternatives:** environment variables or command-line overrides (rejected: invisible, easy to change by accident; rule 5); settings written by a dashboard (rejected: V1 V8.17.1, above); defaults for safety keys (rejected: a typo must stop the process, rule 1); Pydantic settings or one settings file (kept as the rollback).
- **Consequences:** S12-P01 builds the loader (in review); S12-P02 the D18 split and the risk-only contract; S13 registers the broker knob; S15 shows the knob census; S18 runs the Keychain drill.
- **Rollback of this ADR:** the rules live in one loader and one registry. Pydantic settings, or a single settings file, can replace them without changing callers. A knob's own rollback is its previous accepted value and commit.
- **Status:** PROPOSED. It sets who owns real-money numbers and how the mode is chosen, which are operator-reserved; only the $300 total and the per-trade split (D18, quoted above) are in the operator's words. Juno's S04-P10 findings are closed in the docs; Juno's S12-P01 review of the loader is open.

## ADR-003 · Exchange calendars · ACCEPTED

- **Context:** sessions, holidays and early closes must come from the exchange, never from the local clock (master prompt §9; DE-1).
- **Decision:** `exchange_calendars` (Apache-2.0) with the XNYS calendar, pinned by hash (`requirements/data.txt`), behind `velocity/data/calendar.py`.
- **Alternatives:** `pandas_market_calendars` (MIT, also 13/14: one more layer over the same calendars); a hand-kept holiday list (error-prone).
- **Consequences:** every session, close time and "last closed session" in Velocity comes from `MarketCalendar`.
- **Evidence:** PROVEN: it scored 13/14 in S01-P05 (`docs/research/GITHUB_AND_RAP_REVIEW.md` §4); `tests/velocity/test_calendar.py`.
- **Rollback:** `pandas_market_calendars` exposes the same calendars; one module changes.
- **Status:** ACCEPTED by the team (no operator-reserved subject); reviewed by Juno (S04-P06, 2026-10-12).

## ADR-004 · Validation statistics (corrected to the code in S04-P06) · PROPOSED

- **Context:** the master prompt asks for chronological, purged validation and walk-forward testing (§§19, 38); AGENTS.md adds clustered statistics, deflated Sharpe and PBO, and a trial budget (from V1's lessons, research `07_…` V7; S01-P05 §6). The first version of this ADR named tools the studies do not use (Juno's S04-P06 review, finding 4f).
- **Decision: built and used today:**
  - VH-01 to VH-03 and VH-06: `week_bootstrap` in `velocity/studies/stats.py` over one value per signal week, resampled in moving blocks of 4 weeks (`block=4`; VH_COMMON Changes, 2026-10-14: a 20-session hold spans about four signal weeks, so single weeks are not independent), with a seeded percentile interval and a shifted-null two-sided p-value; `verdict()` applies the protocol's pass and kill rules, including the 2× slippage check. VH-06 also reports pooled hit-rate reductions without an interval (`scripts/run_vh06.py`). Used in the verdict runs of 2026-10-14;
  - VH-04: a 20-session moving-block bootstrap of daily portfolio return differences (`block_ci` in `scripts/run_vh_studies.py`);
  - the S08-P01 baselines: `cluster_bootstrap_ci` from `resources/stats` (whole runs or whole weeks resampled). VH-05 pre-registers it and the anytime-valid `sequential_ship_monitor`; VH-05 has not run yet;
  - secondary analyses are Holm-adjusted (`holm` in `scripts/run_vh_studies.py`).
- **Not adopted:** `purgedcv` and skfolio are not installed or pinned anywhere. The first fitted model (S10) chooses between them and the tested purged, embargoed walk-forward splitter already in `resources/ml/walk_forward_gate.py`, through ADR-015's steps.
- **Not built yet (PROPOSED, S08-P07):** the deflated and probabilistic Sharpe ratios and PBO (CSCV), in-house, with known-answer tests from the published papers. `pypbo` (AGPL) is only a source of reference numbers, never copied.
- **The pass bars are not set here.** `docs/studies/PROTOCOL.md` §1 and each pre-registration set them (for a rule promoted to the strategy: DSR ≥ 0.95 and PBO ≤ 0.2). Its citation of this ADR means "computed with these methods".
- **Alternatives:** row-level intervals (rejected: trades in one week are not independent; V1's "cluster-true n", research `01_…` §13.2); random-shuffled cross-validation as primary evidence (rejected: master prompt §19).
- **Consequences:** two week-cluster bootstraps and two Holm helpers now exist (the studies' and `resources/stats`'). INFERRED: one of each should remain; Quinn decides in S08-P07, and a registered study keeps the method it was registered with.
- **Evidence:** PROVEN: the files above; `tests/velocity/test_studies_stats.py` and `resources/tests/test_study_stats.py`; neither `purgedcv` nor skfolio appears in `requirements/`, `resources/pyproject.toml` or the code (searched 2026-10-12).
- **Rollback:** each statistic is a small function and easy to replace, but never for a study already registered.
- **Status:** PROPOSED until Juno re-checks this correction. Research methods are the team's to decide (requirements §8).

## ADR-005 · IBKR client for reads · ACCEPTED

- **Context:** Velocity needs a Python client to read the IBKR account and price history through IB Gateway (S00-P09).
- **Decision:** `ib_async` 2.1.0 for read-only connections, pinned by hash in `requirements/ibkr.txt`. It connects with `readonly=True` and has a 20-second limit per request.
- **Order path:** settled since by ADR-017 rule 8: `ib_async` for reads and writes, behind the ADR-016 seams, with the official `ibapi` as the fallback.
- **Alternatives:** the official `ibapi` (GPL from 10.49, only on IBKR's download page, so it cannot be pip hash-pinned; ADR-017); `ib_insync` (archived; `ib_async` replaces it).
- **Consequences:** on Python 3.14 it emits a DeprecationWarning, and the asyncio API it uses is removed in Python 3.16: re-check it before then (ADR-015).
- **Evidence:** PROVEN: BSD-licensed and maintained, scored 12 in S01-P05 (`docs/research/GITHUB_AND_RAP_REVIEW.md` §4); it passed the read-only check on the paper account (S00-P09, 2026-10-12).
- **Rollback:** the broker interfaces (`BrokerReader`, ADR-016) hide the client; one module changes.
- **Status:** ACCEPTED: the operator approved ADR-017, which adopts this client for reads and writes (Trello, 2026-10-12: "yes approved."); reviewed by Juno (S04-P03, S04-P06).

## ADR-006 · One engine for backtest and live · ACCEPTED

- **Context:** V1's replays drifted from its live behaviour (research `01_…` §§5-7); AGENTS.md asks for one engine for backtest and live.
- **Decision:** a home-built, daily, event-driven engine shared by backtest, paper and live (`docs/ARCHITECTURE.md` §1). Its fill rules are stated line by line in `velocity/engine/fills.py` (l.1-17), and what may differ by mode is in `docs/PARITY.md`.
- **Evidence:** PROVEN: the S07-P06 spike (`docs/research/engine_spike/README.md`).
  - NautilusTrader 1.231.0 and a 38-line home-built loop produced **identical** results on one year of real bars for 4 stocks: 159 fills, the same commissions and the same final cash.
  - In NautilusTrader, next-open fills needed an extra tick at each open.
  - A thin book silently caused one-tick slippage and a double minimum commission.
  - It costs a 760 MB dependency, under the LGPL-3.0 licence.
- **Alternatives:** NautilusTrader as the engine (the spike above); Lean (a .NET platform that would replace Velocity's Python design, S01-P05).
- **Settled since:** ADR-017 rule 8 does not use NautilusTrader's IBKR adapter or its order state machine. `nt.py` can still cross-check S07's fill rules locally.
- **Consequences:** paper and live differ from the backtest only in clock, data freshness and executor; S17 replays each paper day, and an unexplained decision mismatch stops promotion to S16 (`docs/PARITY.md`).
- **Rollback:** the interfaces in ARCHITECTURE §4 keep the engine replaceable.
- **Status:** ACCEPTED by the team on the S07-P06 evidence (2026-10-12; no operator-reserved subject, and the operator can overrule it); reviewed by Juno (S04-P01, S04-P03, S04-P06).

## ADR-007 · Money: Decimal amounts, and only settled cash is spent · ACCEPTED in part

- **Context:** float rounding in prices, sizes and cash breaks reconciliation and to-the-cent tests (AGENTS.md: "Decimal money math"). The account is a cash account (D2: "lets do regular cash account"), where sale proceeds can be spent only after they settle.
- **Decision:**
  1. Prices, quantities and cash are `Decimal`, rounded through `resources/money.quantize`; broker floats are converted at the edge. Floats are used only inside statistics.
  2. **Settled cash (PROPOSED; S12-P04 builds it with a known-answer test):** a buy may spend only settled cash. The proceeds of a sale on session T count from its settlement session, T+1 on the exchange calendar for US stocks. The rule lives in `velocity.risk`, which runs in every mode, so the backtest recycles cash on the same day as the live account; today `velocity/engine/portfolio.py` reuses proceeds at once (a parity gap). In PAPER and LIVE, risk also reads IBKR's own settled-cash figure and uses the smaller (PROPOSED for S13; the exact IBKR field is UNVERIFIED).
- **Alternatives:** floats rounded at the edges (rejected: V1 carried `Decimal` through every order, `resources/money`); spending unsettled proceeds under IBKR's "free-riding" exception (rejected: a violation locks the exception for 90 days, research 10 l.237).
- **Consequences:** with D18's two $150 slots, a sale can delay the next entry by one session (INFERRED: at most one day with T+1 and a daily cadence, research 10 l.239).
- **Evidence:** PROVEN: `resources/money` (11 tests); the ledger refuses floats and non-finite Decimals (`velocity/ledger/log.py`). UNVERIFIED: T+1 settlement for US stocks (research 10 l.238 says "memory; UNVERIFIED"; this session could not reach sec.gov). It fails safe: S17 compares the rule with IBKR's settled-cash figure.
- **Rollback:** rule 1 is not rolled back; rule 2 is one risk check and its settlement lag.
- **Status:** ACCEPTED by the team for rule 1 (an AGENTS.md engineering rule; reviewed by Juno, S04-P06). Rule 2 stays PROPOSED until S12-P04 builds it and Juno reviews it.

## ADR-008 · Time · ACCEPTED

- **Context:** master prompt §9: explicit exchange calendars, never "market open" from the local clock; UTC inside, with exchange time-zone metadata. A look-ahead often starts with an ambiguous time.
- **Decision:** UTC everywhere. Sessions come from the exchange calendar (ADR-003). Every record carries the time it became known (`known_at`); nothing is used before that time. A naive (zone-less) time is refused at every point-in-time read (`as_utc`).
- **Alternatives:** exchange-local time inside (rejected: daylight-saving changes and two time zones, the operator's Pacific and the exchange's Eastern); naive times by convention (rejected: the usual source of look-ahead bugs).
- **Consequences:** stores, views and the ledger refuse naive times; the leakage test perturbs the future and expects no change in any feature (S09-P06).
- **Evidence:** PROVEN: `velocity/data/calendar.py`, `tests/velocity/test_naive_times.py`, `tests/velocity/test_features_leakage.py`; Juno's S05-P09 to S05-P12 reviews.
- **Rollback:** none intended; another calendar library is ADR-003's rollback.
- **Status:** ACCEPTED by the team (an AGENTS.md engineering rule; no operator-reserved subject); reviewed by Juno (S04-P06).

## ADR-009 · Security identity and the US universe (S05-P02) · ACCEPTED in part

- **Context:** a ticker is not an identity (one ticker, two companies: TLX; tickers change), and only US listings can be automated (D1; ADR-017).
- **Decision:**
  - a security is identified by its **IBKR conId** (stable across ticker and exchange changes). The US listing `<primary exchange>:<symbol>` is its readable name, never the ticker alone;
  - bars loaded since S05-P09 carry their `con_id` (nullable: older bars stay `NULL`; their conId is in the append-only `security_map` table from its `known_at`, S05-P11). Velocity's positions are matched to IBKR's by conId at reconciliation (EX-1). A ticker change makes a new `security_id` for the same conId; `security_map` (security_id, con_id, known_at) is the dated table that joins them (built in S05-P11; reading it to follow a ticker change is PROPOSED for S13/S14);
  - research runs are matched by company (a checksum-valid, normalized ISIN, then resolution), never by ticker alone across companies (`Report.company_key`, `botdata.normalize_isin`); a feature read by ticker alone is flagged, and a ticker two companies' runs share reads as AMBIGUOUS (`velocity/features/research.py`, S05-P10);
  - resolution uses the research's ISIN first, then the company name (ignoring legal suffixes and share-class letters), then the ticker alone, which is flagged;
  - only USD listings on NYSE, NASDAQ, AMEX, ARCA or BATS are tradable;
  - Canadian-only and other non-US names are flagged and never ordered (D1).
- **Default liquidity floor:** price ≥ $5 and a 20-day average dollar volume ≥ $5M (DE-2). These are knobs (ADR-002), to be tested in S08.
- **Evidence:** PROVEN: a read-only check of 27 SI2601 names on the paper account (2026-10-12), in `docs/research/UNIVERSE_CHECK_2026-10-12.csv`:
  - 23 resolve to US listings;
  - GREY, METX and RKV are Canadian-only; OBI is London-only;
  - the "TLX" ticker is shared by Talanx and Telix; it resolves to Telix's NASDAQ ADR;
  - VRT has a Canadian depositary receipt beside the NYSE share; it resolves to the NYSE share.
- **Rollback:** the rules are one pure function (`velocity/data/universe.py`), so they are easy to change.

- **conId map (S05-P11):** bars stored before conIds were added are never rewritten; the append-only `security_map` table records each security's conId with its `known_at` (`scripts/backfill_con_ids.py`).
- **Alternatives:** the ticker (rejected: TLX, ticker changes); the ISIN or CUSIP alone (used to match research to a company, not for orders, which IBKR keys by conId).
- **Consequences:** reconciliation matches positions by conId (EX-1, S14); the same liquidity floor defines the broad research universe (ADR-013).
- **Status:** ACCEPTED by the team for identity and resolution (reviewed by Juno in S05-P09 to S05-P12, must-fix findings closed). US-only is the operator's D1: "lets just do us only for now". The floor's values stay PROPOSED (RESEARCH knobs, tested in S08), and following a ticker change through `security_map` stays PROPOSED (S13, S14).

## ADR-010 · Research contract: BOT DATA as it comes (S06-P01) · ACCEPTED

- **Context:** the research pack drafted a candidate contract (`09a_…`), but the operator's Stock Bro already writes a `stockbro.botdata.v1` JSON file next to every report (D13).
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
    - a score key on a scale other than 10 or 100, which is not read (`UNKNOWN_SCALE`), and a factor named twice, in any letter case (`SCORE_DUPLICATE`, both kept);
    - a score key with spaces before or after it, which is not read (a leading space is checked first, so `" gem_score_0_100"` is never read as another score), and a factor whose name is not text, read as `factor.?` (`SCORE_KEY`; S06-P07 review, nit 7; round 2, nit 6);
    - a target or support/resistance price that is not a number above zero, which is dropped (`BAD_LEVEL`; finding 9). So is an entry or stop that is neither text nor a JSON number above zero (`0`, `true`, a list, an object; S06-P07 review, should-fix 4);
    - an ISIN that is not valid: wrong check digit or an unknown country prefix (`BAD_ISIN`; the run is then matched by ticker, S05-P10). The prefixes are ISO 3166 plus XS, EU, XA to XD, and AN (still on Schlumberger's ISIN).
  - Scores are stored out of 10, with the raw value and scale (D14). Ticker and framework are trimmed and upper-cased; `run_id` is trimmed (finding 10). The ticker is read in Unicode NFKC form, then upper case, so a full-width "ＡＩＲＯ" is AIRO. A ticker given with any character outside ASCII gets `TICKER_TEXT`: one read as plain A-Z, 0-9 and "." says what it was read as (NFKC makes "ＡＩＲＯ" plain; upper case makes "ß" into "SS" and "ı" into "I", which NFKC leaves as they are), and one still holding other characters (a zero-width space) is kept and matches no listing (S06-P07 review, nit 7; round 2, nit 7).
  - **Engine key:** the framework and the first version in the engine string's leading part. Older files say "S2601 Math & Validation Core v1.2 + …", which gives "S2601 v1.2" (INFERRED: the leading layer's version marks the release). Scores are compared only within one key.
  - Entry and stop levels are parsed from the plan's text, keeping the original wording; one given as a JSON number above zero is used as given, as a certain level (S06-P07 review, should-fix 4). A level whose text names more than one price is marked uncertain and needs the Orchestrator's own check. Parsing fails closed (finding 2): "$1,234.50" is 1234.50; "a - b" is a range only when b is a price too (not "3 weeks" or "10%"); a text naming a currency other than the US dollar (`C$`, `A$`, `€`, `£`, `CAD` …) gives no price; a report whose `instrument.currency` is not USD gives only uncertain levels.
  - **Security resolution uses the ISIN only** (checksum-valid, else the ticker plus company name, ADR-009). The `cusip` field is passed through as given; it is not validated and not used (Juno's S06-P01 review, finding 6).
  - **The active run per company and framework** (company = the valid ISIN, else `TICKER:<ticker>:<company name words>`, so two companies' ISIN-less runs on one ticker never replace each other; finding 7). Name words are what is left after legal words, case and punctuation are removed: "Telix Pharmaceuticals Limited" and "TELIX PHARMACEUTICALS LTD." are one key, "Pacific Biosciences of California, Inc." and "PacBio Inc." are two. `active_runs` works on copies and leaves its input unchanged (finding 11):
    1. a run named in another run's `supersedes_run_id` is set aside, but only when both runs are the same company and framework. A link to another company or framework (`SUPERSEDES_OTHER`), to an unknown run (`SUPERSEDES_UNKNOWN`), to itself or around a cycle (`SUPERSEDES_CYCLE`) is ignored with a warning (finding 3);
       - **without ISINs, the link decides** (S06-P07 round 2, Juno's S06-P07 review, must-fix 1; PROPOSED until Juno reviews it): two runs with no valid ISIN on the same ticker and framework are one company when one names the other, whatever their name words. The superseding run gets `SUPERSEDES_NAME`, naming both names. The names a link joins compete as one company, so an older run under either name is replaced too. A link to another ticker stays `SUPERSEDES_OTHER` (finding 3's case: a template copied for another ticker). Until 2026-10-29 a link between a run with an ISIN and one without stayed `SUPERSEDES_OTHER` too; the amendment of 2026-10-29 below replaced that clause (`SUPERSEDES_ISIN`), and added that a link counts only towards an older run (`SUPERSEDES_LATER`);
    2. otherwise the latest `generated_at_utc` wins; two runs generated at the same moment get a `TIE` warning and the larger `run_id` wins;
    3. an identical copy of an already-seen `run_id` is a duplicate; two different files with one `run_id` are a `RUN_ID_CONFLICT` error and both are set aside until the operator resolves it (finding 4).
  - **Unlinked ISIN-less runs on one ticker** (S06-P07 round 2, must-fix 1; PROPOSED until Juno reviews it). Two active runs with no valid ISIN on the same ticker and framework, under other name words and with no link between them, stay two companies, and both get `TICKER_SHARED` (in `Candidate.warnings` and the validation report). They may be two companies (Talanx and Telix on "TLX") or one company whose rerun writes its name another way and forgot the link ("PacBio Inc."); Velocity cannot tell which, and ambiguity fails closed:
    - a lookup by the security's name in the ISIN-less fallback (`features/research.py`, `research.v3`) reads `AMBIGUOUS`, with no values, when a run under another name on that ticker and framework is as new as the one it would serve, or newer. The newest run is still served to a lookup whose name agrees with it;
    - **cost:** without ISINs, the older company's research is not served while the other company's run is newer (Telix's run behind Talanx's). The cure is an ISIN in the reports;
    - **alternative, not chosen:** keep serving the older run by name and record the risk, with the trading desk's agreement (Remy). Rejected because it hands S11-P03 an entry level and verdict from a run the producer may have replaced (Juno's probe: the withdrawn PACB BUY at $12 served as FRESH for up to 14 days).
- **Amendment, 2026-10-29 (S06-P11; Juno's S06-P07 round-2 review, `docs/reviews/S06-P07_REVIEW_ROUND2_2026-10-29.md`, findings 1 to 4 and O1 to O3). PROPOSED until Juno re-checks it.** No operator-reserved subject is involved (requirements §8): these rules decide when a research lookup fails closed, inside "ambiguity fails closed".
  - **Context:** a BUY run with an ISIN was still served as FRESH after a rerun that dropped the ISIN, or mistyped it (`BAD_ISIN`), even when the rerun named it in `supersedes_run_id` (finding 1, P2), and after an older run named a later one (finding 2, P3). Both cases are older than S06-P07, and they must be closed before S11-P03 reads candidates for decisions. The clause "between a run with an ISIN and one without, stays `SUPERSEDES_OTHER`" had no reason of its own (its reason, a template copied for another ticker, applies only to another ticker).
  - **Decision:**
    1. **A link counts on one ticker and framework unless both runs carry valid ISINs that differ.** A link between a run with a valid ISIN and one without, or with a mistyped one, joins the two company keys into one company, as a name link does, and the superseding run gets `SUPERSEDES_ISIN`, naming both ISINs and both names. Two valid ISINs that differ are two companies and never join (`SUPERSEDES_OTHER`). A mistaken link (Talanx's run without an ISIN naming Telix's ISIN run) sets a run aside; it never serves the other company's levels: a lookup by Telix's ISIN and name reads `NONE`, and the risk engine finds no Telix run (PROVEN by test, `tests/velocity/test_botdata_s06_p11.py`).
    2. **A link counts only towards an older run.** A run that names a run of the same moment or later is a producer error: the link is ignored with `SUPERSEDES_LATER`, and the latest run wins. Every counted link therefore points back in time, so links can no longer form a cycle (the cycle check is gone; a run naming itself is still `SUPERSEDES_CYCLE`).
    3. **One rule for "a run another run may have replaced"** (`velocity/research/provider.py`, `possible_replacements`, a pure function): a fresh run of another company key on the served run's ticker and framework, generated at the same moment or later, where one of the two carries no valid ISIN. For a served run without an ISIN every such run counts (the round-2 rule). For a served run with an ISIN, an ISIN-less run counts unless it names a company that agrees neither with the lookup's `company_name` nor with the served run's own name; a run that names no company counts, and every such run counts when no `company_name` is given.
       - **The research features** (`research.v4`) read `AMBIGUOUS` when the run they would serve has one, on the lookup by ISIN too (finding 1, fix 2). A newer ISIN-less run under another company's name (Talanx) leaves Telix's ISIN run served to a lookup by Telix's ISIN and name.
       - **The risk engine** vetoes a BUY with `RESEARCH_AMBIGUOUS` while any fresh run carrying the security's id has one (O1). It knows the security only by its id, not the listing's name, so it compares with no name: it is at least as strict as the features. **Cost (INFERRED, bounded by `STALE_DAYS`):** two cases where the features serve a run and the gate still vetoes until the other run is stale (14 days) or the reports carry ISINs or the link: an older ISIN-less run of the company beside its newer ISIN run with no link; and a newer ISIN-less run of another company on the ticker of an ISIN run (Talanx on Telix's "TLX").
       - **Alternative for the gate, not chosen:** check only the run a lookup by the security's ISIN would serve (its newest ISIN run, else its newest run). It removes both costs, but it rebuilds the features' lookup inside the risk engine, and it lets a BUY built on the security's other, doubted run through. For S11-P03 and Remy (trading desk) to revisit once the proposal names the run it was built on.
    4. **`TICKER_SHARED` is warned on both runs of every such pair** (an ISIN run and an ISIN-less run included; two valid ISINs never), **counting only runs fresh at the provider's time** (finding 3): a stale run no longer marks a fresh candidate for good. The validation report, which has no time, counts every active run (the archive's view).
    5. **The "no new run" alarm counts only active runs** of the reports that pass (`archive._newest_run` through `active_runs`), so a `RUN_ID_CONFLICT` pair no longer silences it (finding 4).
    6. **An archived copy `<name>__<sha8>.json` is checked under its source name** (`botdata.original_name`, used by `check`), so the name-against-content checks run on it (O2). `scripts/check_report_numbers.py` and `scripts/earnings_calendar.py` read the archive the way the provider does, each file with its first-seen time (O3).
  - **Alternatives:** keep `SUPERSEDES_OTHER` between an ISIN run and an ISIN-less one and rely only on the `AMBIGUOUS` rule (rejected: the producer's own link then counts for nothing, and the ticker lookup stays `AMBIGUOUS` after an honest linked rerun); count a link to a later run when both runs agree on the company (rejected: an honest run cannot name a run that does not exist yet, and `run_id`s are predictable).
  - **Evidence:** Juno's probes `p1_withdrawn.py`, `p3_ambiguous.py`, `p5_alarm.py` and `p8_forward_and_gate.py` (PROVEN on the code before this amendment); every row of Juno's finding-1 table, the Talanx control, the two finding-2 cases, the known-at boundary and the five surviving mutants are tests in `tests/velocity/test_botdata_s06_p11.py` (PROVEN by test). How often real reports drop or mistype an ISIN: UNVERIFIED (the files are on the operator's Mac; the committed validation report shows no `BAD_ISIN` and no `SUPERSEDES_OTHER`).
  - **Consequences:** `research.v3` becomes `research.v4` (the same inputs can give another answer). S11-P03 should pass the security's ISIN and IBKR name to `research_features`. Four earlier tests changed their expected answer, each with the reason in a comment or docstring: the S06-P01 ATLX case and the two mutual-link cases (finding 2), and the round-2 test that kept the ISIN clause (finding 1); a fifth checks the version string `research.v4`.
  - **Rollback:** revert the S06-P11 commits; no data, ids or history change (reports are read, never written).
- **Knobs (ADR-002):** a report older than 14 days does not support a new entry (`STALE_DAYS`), PROPOSED, to be tested in S08; 5 minutes of clock slack between a report's time, its file name and its arrival (`CLOCK_TOLERANCE_MINUTES`), PROPOSED. The slack absorbs clock differences between Stock Bro and Velocity, and names stamped to the second; no study has measured those (UNVERIFIED). The 0 to 80 minutes the 16 real runs took to reach Drive are measured from the name's stamp: an upload delay, which the slack is not for (Juno's S06-P07 review, nit 6).
- **Evidence** (PROVEN):
  - the operator's template from Drive, kept byte for byte as a test fixture;
  - a test report filled with the real AIRO run's values (2026-10-08).
  - all 16 real files, mirrored to disk in S06-P03, pass the contract (`docs/research/botdata/VALIDATION_2026-10-12.md`, 16 of 16; 11 active runs). Juno recounted the committed documents in the S06-P07 review: no versioned name disagrees with its engine key.
  - **"11 active runs" is UNVERIFIED under today's rules** (Juno's S06-P07 round-2 review, nit 8). It was counted in S06-P03, before the company name entered the key (S06-P07, finding 7), before `TICKER_SHARED`, `SCORE_KEY`, `TICKER_TEXT`, `SUPERSEDES_ISIN` and `SUPERSEDES_LATER` existed, and before the link rules of the 2026-10-29 amendment: one ISIN-less real rerun with other name words would make it 12, with `TICKER_SHARED`. The re-run of `scripts/mirror_botdata.py --report` on the operator's Mac settles it (S06-P11, the Mac task).
  - **Not yet in that evidence: the arrival check.** That report read each file without its arrival time. Since S06-P07 round 2 (Juno's S06-P07 review, should-fix 2), `scripts/mirror_botdata.py --report` reads each file with its first-seen time, as the research provider does, and lists any file the provider cannot see. INFERRED: the 16 are unchanged, because they were first archived after every run's generation time. UNVERIFIED until the report is re-run on the operator's Mac, where the archive is.
- **Alternatives:** Velocity's own draft schema (retired: the operator's files already exist, and D13 asks Velocity to read them as they come); asking for the files to change first (not needed; typed fields such as a numeric stop would be used first if they appear, D13 note).
- **Consequences:** the research provider and `ResearchView` read only this contract; SI2601's levels stay hints that the Orchestrator re-checks (S11-P03).
- **Rollback:** a single module; the raw files are kept unchanged.
- **Status:** ACCEPTED by the team, following the operator's D13 words; reviewed by Juno (S06-P01). The S06-P07 changes (findings 5, 7-11) were reviewed by Juno on 2026-10-15 (PASS WITH FIXES, `docs/reviews/S06-P07_REVIEW_2026-10-15.md`). The round-2 rules for ISIN-less runs (the name link, `TICKER_SHARED` and the unlinked case) were reviewed by Juno on 2026-10-29 (round 2, PASS WITH FIXES): acceptable once the wording fixes of nits 6 to 8 are in, except the ISIN clause, which the amendment of 2026-10-29 replaced. The round-2 rules and the amendment stay PROPOSED until Juno re-checks S06-P11; no operator-reserved subject is involved.

## ADR-011 · SEC EDGAR through its own JSON APIs (S05-P07) · ACCEPTED

- **Context:** fundamentals and filing events must be point in time (known from the filing's acceptance), free (D6) and fetched within the SEC's fair-access rules.
- **Decision:** `velocity/data/sources/sec.py` reads `data.sec.gov` directly over HTTPS. It uses submissions for filing times and items, and companyfacts for every us-gaap and dei fact. It adds **no new dependency**. `edgartools` (MIT, scored 8/10 in S05-P06) stays an option for parsing filing text, such as the security class named in a Form 25.
- **Point in time:** a fact is known from its filing's EDGAR acceptance time, or else from the start of the next New York day. The store is `velocity/data/fundamentals.py` (append-only DuckDB at `~/velocity-data/fundamentals.duckdb`).
- **Fair access:**
  - a contact User-Agent from `~/velocity-data/settings.toml` (never in git);
  - about 8 requests a second, with back-off on 429, 403 and 5xx.
- **Evidence:** PROVEN: 23 of 23 US names loaded on 2026-10-12, about 345,000 facts (`docs/research/SEC_COVERAGE_2026-10-12.md`). Tests run on recorded responses.
- **Alternatives:** `edgartools` (above); paid fundamentals (declined, D6); third-party SEC MCP servers (AGPL and supply-chain risk, `docs/TEAM.md`).
- **Consequences:** features read facts by acceptance time through `fundamentals.py`; the contact lives in machine-local settings (ADR-002 rule 8).
- **Rollback:** one module; the raw JSON can be fetched again at any time.
- **Status:** ACCEPTED by the team (no money involved); reviewed by Juno (S04-P05, S04-P06). Using the operator's email as the SEC contact is the operator's decision: S05-P06, 2026-10-12, "yes you have full permission".

## ADR-012 · The path to real money: paper, then a $300 live test under a cap in code, then Gate J (S04-P06) · ACCEPTED in part

- **Context:**
  - The master prompt's path is research, backtest, out-of-sample, **shadow**, IBKR paper, limited live, controlled scale (§41). Before live mode it asks for `docs/LIVE_READINESS_REPORT.md` and "explicit operator authorization" (§44). Gate J, "Human Live Approval", is "Required before ANY live order" (§90).
  - The operator then decided differently for Velocity. The operator's words, from `planning/backlog.json`:
    - **D12** (2026-10-11): "NO SHADOW WE WILL TEST WITH A FEW TEST DOLLARS FIST".
    - **D18** (2026-10-11): "you decide on that but the test buget is only $300."; and on 2026-10-12: "it needs to be dynamic. right we are doin paper to test the fucntions there do learning".
    - **D4, revised** (2026-10-12): "i think we get started on paper and than move to real money once everything is running smoothly". It replaces "no paper account we go live from begining" (2026-10-11).
    - **D17** (2026-10-11 and 2026-10-12): "approve", and "i can accept loss of $5-10 per trade as start". Its record adds: "the scale-up size and loss limit are set at Gate J after the test results".
    - **On S04-P06** (2026-10-12), asked whether the bot should wait for the operator to type "go" before the first real-money trade: "no bot have full permision to work. dont wait for me to say go you can always go".
  - Juno's S04-P06 review (finding 1): the plan placed the $300 test (S16) before Gate J with no ADR; AGENTS.md and `START_HERE.md` disagreed; and D17's "approve" could be mistaken for the Gate J approval.
  - Requirements §8: any move toward real money is the operator's decision.
- **Decision:**
  1. **The path.** Studies and backtests (Gates C, D, E); the risk and reconciliation tests (Gates F, G: §90 still asks for F before any paper order and G before unattended paper); **IBKR paper** (S17, ends at Gate I); **live read-only** (LIVE_READ_ONLY: IBKR's Read-Only API switch on and no writer object, ADR-016; S13's check, then S16's first runs); the **$300 live test** (S16: LIVE under the D18 ceiling, ends at Gate H "small-dollar test complete"); the **live-readiness report** (S19); **Gate J**; then any scale-up (S20). There is no shadow stage (D12); Gate H's name is reused for the test's exit.
  2. **What authorizes the first $300-test order:** all of the following, and nothing else.
     - a. Gates D, E, F, G and I passed, each with its evidence and Juno's review. (Gate E is added here because the test trades SI2601 picks: §90 requires it "before production SI2601 integration".)
     - b. **A pre-test readiness report:** the first version of `docs/LIVE_READINESS_REPORT.md` (§44's list, short, scoped to the test): the gate results; the D18 ceiling in `velocity.risk` with its refusal tests passing; the paper drills (restart, disconnect, weekly re-login, kill switch, daily and total halts, stale data, stale research, duplicate order); paper results as operational evidence, not profit (D4); the live read-only runs in place of §44's "shadow results" (D12); open risks with their severity; the initial limits, which are the D18 ceiling; and every ADR on the order and risk path reviewed by Juno with no open must-fix. Juno reviews the report. It is sent to the operator (Trello and Telegram) for information; **no reply is awaited**.
     - c. **The operator's written authorization,** given in advance (S04-P06, quoted above). It covers orders inside the $300 ceiling only, once a and b are met.
     - d. **Two set-up steps only the operator can take** (not a further approval): funding the account with the test's US dollars, converted by hand (D7); and turning off IBKR's Read-Only API switch on the live Gateway (ADR-017 rule 2; `docs/runbooks/IBKR_WEEKLY_LOGIN.md`: "Turning it off is your action, never Velocity's").
     - e. At every start and before every order, the existing checks: the mode agreement (ADR-002 rule 4), startup reconciliation, and the send-time checks (ARCHITECTURE §3.1).
     - The operator can stop the test at any time: a "stop" on Trello, the kill switch, or the Read-Only API switch turned back on. New entries then stop; protective stops stay (ADR-018 rule 4).
  3. **Gate I's last line** ("the operator agrees it runs smoothly") was written by the team before the S04-P06 answer. PROPOSED reading: the Gate I review is sent to the operator, and S16 does not wait for a reply. Juno accepted this reading (S04-P06 round 2, 2026-10-15), and GATE-I's criteria say so.
  4. **The $300 is code, not a setting:** a constant in `velocity/risk/ceiling.py`. Configuration may only tighten it, and a LIVE settings file above it refuses to start (ADR-002 rule 3). Inside the $300, the per-trade numbers are the team's to tune from paper evidence (D18, 2026-10-12): S12-P02 built the split as RISK knobs that may only tighten the D18 ceiling (ADR-002 rules 2 and 3). The team never raises the $300.
  5. **Beyond the cap: Gate J and new words from the operator.** Any live total, position size or loss limit above the D18 ceiling needs S19's full `docs/LIVE_READINESS_REPORT.md` (with the test results, reviewed by Juno) and then Gate J: a new, dated, written statement by the operator, given after the test results, naming the risk envelope (the new total and the largest loss the operator accepts), recorded on GATE-J in the operator's own words. Raising the constant is then a reviewed commit that cites that statement.
     - **D17's "approve" is not the Gate J approval.** It was recorded as approval in principle, and its own record leaves the numbers to Gate J.
     - **The S04-P06 answer does not reach beyond the $300 cap.** It answered one question: whether to wait for a "go" before the first test trade. It is not V1's "approve always approved", which does not carry over (AGENTS.md).
  6. **The master prompt is amended, not overridden.** §41 (no shadow; paper before any live order), §44 (a short readiness report before the test, the full one before Gate J) and §90 (Gate H reused; Gate J guards everything beyond the test cap) change only because the operator decided so. The team cannot amend the master prompt by itself; AGENTS.md says when an operator decision does.
- **Alternatives:**
  - the master prompt's order (shadow, paper, then Gate J before any live order): replaced by the operator (D12, D18);
  - no test stage, going from paper straight to a larger allocation at Gate J: rejected; the operator asked for a few test dollars first (D12), and real fills and costs need measuring before any scale-up (Gate H);
  - live from the start, with no paper: the operator's answer of 2026-10-11, replaced by D4 on 2026-10-12;
  - a separate written "go" before the first test order (Juno's proposal): declined by the operator on S04-P06. The readiness report keeps the evidence step, and the Read-Only API switch stays in the operator's hands.
- **Consequences:**
  - **Sprints:** S17 (paper, Gate I), then S16 (the test, Gate H), S19 (the full report), S20 (scale-up after Gate J). S16 gains GATE-E in its `depends` and a readiness-report package of its own; S17 gains GATE-F and GATE-G (§90).
  - **Gates:** GATE-H is the test's exit (§90's "Shadow Complete", renamed); GATE-I's last line per item 3; GATE-J guards everything beyond the cap, and its criteria say D17 does not count.
  - **Interfaces:** none new. The ceiling (`velocity/risk/ceiling.py`), the mode agreement (ADR-002) and LIVE_READ_ONLY's missing writer (ADR-016) carry it.
  - **Documents:** AGENTS.md, `START_HERE.md`, `README.md` and ARCHITECTURE §2.1 cite this ADR; requirements SC-9 already matches.
  - **Risk (INFERRED):** the test can lose at most the $300 in a cash account that cannot borrow (D2); a gap through a stop can lose more than the $5 planned on one trade (D18's own caution).
- **Evidence:** PROVEN: the operator's words above (`planning/backlog.json`: D4, D12, D17, D18 and the S04-P06 notes, 2026-10-12); master prompt l.1907-1923 (§41), l.1987-2014 (§44), l.3680-3689 (§90); the ceiling and its +$0.01 refusal tests (`velocity/risk/ceiling.py`, `tests/velocity/test_config.py`); Juno's review (`docs/reviews/S04-P06_REVIEW_2026-10-12.md`).
- **Rollback:** holding S16 is always allowed (fail closed), for example while a gate is in doubt; restarting it needs a fresh readiness report. Loosening anything here (a larger cap, skipping paper or a gate) needs new words from the operator.
- **Status:** ACCEPTED in part. The path (item 1), no separate "go" (2c), and the $300 cap with team-tuned per-trade numbers inside it (4) are the operator's own decisions, quoted above (Juno recorded the S04-P06 answer on 2026-10-12); the gates along the path are the master prompt's (§90). Item 5 restates the existing rule (AGENTS.md; master prompt §90) and D17's own record, and can only be tightened. The team's additions, 2a's Gate E, 2b (the readiness report), 3 (the reading of Gate I) and 6 (the AGENTS.md exception), were accepted by Juno's review within the reach of the operator's words (S04-P06 round 2, 2026-10-15).

## ADR-013 · Research universe vs trading universe (S08-P08) · PROPOSED

- **Context:** AGENTS.md and SC-2 say Velocity trades only SI2601 stocks, and requirements §9 lists "symbols outside the SI2601 list" as a non-goal. But the edge studies cannot be judged on those names: the 23 resolved SI2601 stocks are 2026 picks that all still trade, so even the unconditional control "beats" SPY on them (S08-P01: a mean excess of 1.32% at 20 sessions, 95% interval 0.56% to 2.14%). S08-P08 therefore built a broad, rules-based universe, and VH-01 to VH-04 are registered on it (`docs/studies/VH_COMMON.md`).
- **Decision:**
  1. **Trading universe:** SI2601 candidates that resolve to a US listing (ADR-009, D1) and pass the eligibility gates. Only these can get a BUY decision, a risk approval or an order, in every mode.
  2. **Research universe:** a rules-based set used only to test the Orchestrator's rules against their controls. Today: every current common stock, ADR and REIT listed on NYSE, NASDAQ, AMEX, ARCA or BATS in the Nasdaq Trader symbol directory and resolved on IBKR paper (`scripts/build_broad_universe.py`; 5,493 stocks on 2026-10-12, 5,495 after the 2026-10-13 rebuild, which added two renamed stocks under their new tickers; 5,476 with bars, 5,474 IBKR contracts), with the liquidity floor applied per day from bars known at that close (ADR-009; S08-P08). The rules leave out symbols with a dotted class suffix (for example BRK.B) and IBKR stock types other than COMMON, ADR and REIT (for example ASML, MT, EPD) (Juno's S08-P08 review, F8). It never feeds the order path, and its bars have their own file (`broad.duckdb`, ADR-001).
  3. **Two separate questions.** The broad universe answers "does this rule beat its control on a fair sample?" (VH-01 to VH-04). Whether SI2601's picks add value is VH-05 (S08-P06), measured on SI2601's own archived runs. A rule that passes on the broad universe applies to SI2601 picks as INFERRED evidence, never PROVEN for them.
  4. **Enforcement:** the Orchestrator enters only on a FRESH SI2601 run (S11-P03, RI-4). Risk independently vetoes an entry in a security with no active SI2601 run at decision time (PROPOSED; built in S12-P02, `velocity/risk/engine.py`: the research view must list a valid, fresh run resolved to that security id, and not only provisional ones); exits are never blocked by this check.
  5. **Survivorship:** the broad universe holds current listings only (free data, D5, D6). Every study says so, and S05-P08 measures the bias with delisted names.
- **Alternatives:**
  - studies on the SI2601 names only: rejected, hand-picked survivors flatter every control (S08-P01);
  - trading the broad universe: rejected, it would change the product's scope (the operator's goal, 2026-10-09: "Select the stock from the SI2601 list"; SC-2), which only the operator can do;
  - a paid survivorship-free universe: declined by the operator (D6: "i am not paying for this or any other fees").
- **Consequences:** S08's studies use the broad universe; S08-P06 measures SI2601's value; S11-P03 and S12-P02 enforce the trading universe. Requirements §9's non-goal means trading symbols; this ADR records the research exception.
- **Evidence:** PROVEN: `docs/studies/S08-P01_BASELINES_2026-10-12.md`; `scripts/build_broad_universe.py` l.1-9; the S08-P08 note of 2026-10-12 (5,493 stocks: 4,946 common, 364 ADRs, 183 REITs); `docs/studies/VH_COMMON.md`. INFERRED: results carry over from the broad universe to SI2601 picks only in part; VH-05 tests SI2601 directly.
- **Rollback:** the research universe is a file of resolved listings, so a study can be re-run on another rules-based list. The trading rule does not change.
- **Status:** PROPOSED until Juno's review. The trading side is already the operator's (the operator's goal of 2026-10-09; D1); the research side is a study design, which the team may decide (requirements §8), so the team may accept it after review.

## ADR-014 · Price history from IBKR paper, and who may reach which Gateway (S05-P01, S00-P09) · PROPOSED

- **Context:** free data only (D5: "no fees will be paid we will use free data"; D6: "i am not paying for this or any other fees. we will use what is avaialbe public for free"). The paper Gateway runs on the iMac, while research sessions run on the operator's laptop. On S00-P09 (2026-10-12) the paper Gateway was set to accept the laptop's address for that (a set-up step of that day; no operator decision is quoted for it, so it is the team's PROPOSED exception); later the same day the operator approved ADR-017, whose rule 1 and runbook (`docs/runbooks/IBKR_WEEKLY_LOGIN.md`) say both Gateways accept their own machine only. The two disagree today (master prompt §77).
- **Decision:**
  1. **Daily bars come from IBKR `reqHistoricalData` (`TRADES`, daily) through the paper account** (`velocity/data/sources/ibkr_history.py`, `scripts/load_history.py`). They are free with the account; split-adjusted by IBKR, not dividend-adjusted (ADR-001); stored per pull with its own `known_at`, because IBKR revises history; paced under IBKR's 60 requests per 10 minutes; current listings only, so every result states its survivorship bias (S05-P08 measures it). Fundamentals come from SEC EDGAR (ADR-011).
  2. **Research tools only read, and only from paper.** They connect with `readonly=True`, call no order method, and stop unless every visible account is a paper account (`scripts/load_history.py` l.61; the same check in `resolve_universe.py`, `build_broad_universe.py` and `sector_map.py`).
  3. **Who may reach which Gateway:**
     - **live Gateway (port 4001):** its own machine only ("Allow connections from localhost only" on, trusted IPs `127.0.0.1` only: `docs/setup/IBKR_CONNECTION.md` step 5; ADR-017 rule 1). `scripts/ibkr_check.py` refuses `--host` with `--live`. Unchanged;
     - **paper Gateway (port 4002), PROPOSED:** the laptop's trusted address stays only for read-only research and only until S17 starts. From S17, when the paper account trades, the paper Gateway follows ADR-017 rule 1 (its own machine only), research runs on the iMac, and `config/paper.toml` names `127.0.0.1` instead of the iMac's address (`10.0.0.238` today). Scripts already default to `127.0.0.1` and take `--host`. Keeping LAN access beyond S17 would change ADR-017 and needs the operator's words;
     - **gap found (PROPOSED fix, S13):** `velocity.config` checks only that `broker.host` is text. LIVE and LIVE_READ_ONLY (and PAPER from S17) must refuse, at load and with a test, any host other than the loopback address.
  4. **From S17 the paper account also trades.** Research loads then share its request pacing, so they run on the iMac outside the daily decision window (INFERRED; S17 checks it). Paper orders come only from Velocity's PAPER process through `velocity.broker` (ADR-016); reconciliation reports any other order as `FOREIGN_ORDER` (ADR-018 rule 5). In PAPER and LIVE, Velocity's own daily bar refresh also reads through `velocity.broker`'s connection, never one of its own (PROPOSED for S13: one connection owner per process, AGENTS.md).
- **Alternatives** (`docs/research/FREE_DATA_SOURCES_2026-10-12.md`): Stooq (automated download blocked by a browser challenge, which Velocity does not bypass); the Polygon free tier (2 years only); Alpaca free (IEX-only volume; a possible cross-check); Yahoo through `yfinance` (unofficial, terms of use; never in production); paid survivorship-free data (declined, D6); history through the live account (rejected: a live login for research, and a reason for research tools to reach the live Gateway); research only on the iMac from today (possible, but it moves the operator's research sessions to the iMac months before paper trading needs it); LAN access to the paper Gateway for good (it would change the operator-approved ADR-017).
- **Consequences:** S05 and S08 data come from this path. S13 adds the loopback check and an import test that keeps IBKR clients inside `velocity.broker` and the read-only research scripts. S17's set-up removes the laptop's trusted address from the paper Gateway and schedules the research loads on the iMac. Every study keeps the survivorship and split-basis caveats.
- **Evidence:** PROVEN: the code above; the S00-P09 notes of 2026-10-12 (the trusted-address set-up for paper; "Paper connection works (read-only, no orders)"); ADR-017 rule 1 and the runbook's step 3 and "Never let the API accept connections from other computers"; the free-source comparison. INFERRED: until S17 the LAN access puts no real money at risk; a program on the trusted address could still send paper orders, which reconciliation would report.
- **Rollback:** the source sits behind `fetch()` and `BarStore`, with a source label (`SPLIT_ADJUSTED_SOURCES` or `RAW_SOURCES` in `velocity/data/corporate.py`), so another free source can be added under its own label. LAN access can be withdrawn at any time, earlier than S17, by removing the trusted address in the paper Gateway (an operator step) and running research on the iMac.
- **Status:** PROPOSED until Juno's review. Free data is the operator's (D5, D6, quoted above), and the live Gateway's rule is ADR-017's, which the operator approved. The paper exception ends at S17, so ADR-017 holds from then on; the loader rules are engineering, which the team may accept after review.

## ADR-015 · Dependencies and the target Python (S04-P06) · PROPOSED

- **Context:** the S01-P05 review says every adopted library "becomes a pinned dependency through an ADR (S04-P06)". The pins exist (`requirements/data.txt`, `requirements/ibkr.txt`, by version and hash), but no ADR states the policy; the dashboard's Streamlit and altair are unpinned extras; and the Python version is stated nowhere (CI uses 3.11 and 3.12; ADR-005 mentions 3.14).
- **Decision:**
  1. **Python 3.12 to 3.14, with 3.12 as the floor for `velocity/`.** The pinned stack needs it: numpy 2.5.4 requires Python 3.12 or later. CI runs `tests/velocity` on 3.12; the runtime host's version is fixed in S18 and added to CI then. `resources/` keeps `>=3.11` (no required dependencies; CI tests it on 3.11 and 3.12). Cloud sessions build `.venv` with `python3.12`.
  2. **Everything `velocity/` imports, and every tool that reaches IBKR, is pinned by exact version and hash** in `requirements/*.txt` (one file per concern), installed with `--require-hashes`, with its dependencies pinned too. Never `>=` there. Today: duckdb 1.5.6 (ADR-001), exchange_calendars 4.13.2 (ADR-003), numpy 2.5.4 and pandas 3.0.6 (the data layer and the studies), ib_async 2.1.0 (ADR-005, ADR-017), and their dependencies; tzdata stays below 2026 to match ib_async.
  3. **Adding or upgrading one** needs a line in an ADR (licence, maintenance and fit, by the S01-P05 rubric), one library per commit, and every suite green locally before the commit and in the next scheduled CI run (S00-P16). Licences: MIT, BSD or Apache-2.0 for anything imported; LGPL only as an unmodified dependency; GPL and AGPL code is never imported or copied (ideas only).
  4. **`resources/` keeps zero required dependencies.** Its extras (`stats`, `ui`, `dev`) serve tests and the read-only dashboard shell, never the trading path. Streamlit and altair get hash pins in a `requirements/ui.txt` before S15 builds the operator dashboard (PROPOSED).
  5. **Not adopted yet** (each needs step 3 first): `purgedcv` and skfolio (ADR-004), alphalens-reloaded (S08-P06), NautilusTrader (ADR-006).
  6. **Tools** (skills, plugins, MCP servers) follow `docs/TEAM.md`: reviewed, free, never in the trading path.
- **Alternatives:** version ranges (rejected: a silent upgrade changes results and breaks replay ↔ live parity); a lock tool such as pip-tools or uv (not needed for two short files; reconsider if they grow); a 3.11 floor (rejected: an older numpy, so a second stack); 3.14 only (rejected for now: CI and the cloud run 3.12, and `ib_async` warns on 3.14, ADR-005).
- **Consequences:** CI runs on a schedule (S00-P16): the `checks` job on 3.12, with hashes. S18 fixes the runtime host's Python and adds it to CI; S15 pins the dashboard; `ib_async` is re-checked before Python 3.16 (ADR-005, ADR-017 rule 8).
- **Evidence:** PROVEN: PyPI's metadata for numpy 2.5.4 says `requires_python >=3.12`, with wheels for CPython 3.12 to 3.15 (read 2026-10-12); `requirements/*.txt`; `.github/workflows/tests.yml`; `resources/pyproject.toml`; `PROJECT_STATE.json` (the suites pass locally on Python 3.14).
- **Rollback:** pins are text files, so one commit reverts a pin. A lower Python floor needs numpy below 2.5 and a change to this ADR.
- **Status:** PROPOSED until Juno's review. No operator-reserved subject is involved (everything is free), so the team may accept it then.

## ADR-016 · The order path's seams: Executor layering, risk-issued approvals, split broker (S04-P08) · PROPOSED

- **Number:** ADR-012 to ADR-015 were reserved for S04-P06's open tasks; they are written above.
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
- **Evidence:** PROVEN (the review files): S04-P01 findings 1-6, S04-P03 findings 1-5, 7-8 (`docs/reviews/`); INFERRED (the design answers them): research 10 §2.6 (today-only executions, no `orderRef` uniqueness); V1 lessons on replay-live drift and double fills (`01_…` §§5-7).
- **Consequences:** S11 changes `runner.run()` (risk step, `Strategy` → `Orchestrator.decide`, `OrderRequest` inside `Proposal`) and migrates the study strategies; S12 builds `velocity.risk` with the approval type and an AST test that no other module constructs it; S13 builds the reader, writer and Flex history; every failure row of §5 becomes a fake-broker test (S04-P09).
- **Rollback:** the seams are Protocols. Merging reader and writer back, or replacing the approval check, changes wiring and one module each, not callers; the data formats that depend on them are `order_intent.approval_id` and `route`, `risk_review.stage` and `mode`, `order_event.place_result` and `fill.source`.
- **Status:** PROPOSED until Juno reviews the S11 and S12 code that builds it; no operator-reserved subject.

## ADR-017 · Broker path: TWS API through IB Gateway, US-listed only, stops resting at IBKR, weekly login (S13-P01) · ACCEPTED in part (operator, Trello, 2026-10-12: "yes approved."; rule 6's `amend` interface PROPOSED)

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
- **Decision (approved by the operator's "yes approved.", 2026-10-12, except where rule 6 names an interface gap):**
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
- **Status:** ACCEPTED in part: rules 1 to 5 and 7 to 9 by the operator ("yes approved.", Trello, 2026-10-12); rule 6's `amend` interface stays PROPOSED until S13 builds it and Juno reviews it. Two cross-references: ADR-014 records the paper Gateway's LAN exception to rule 1 (PROPOSED there); ADR-012 item 2c is the operator's written approval of the test stage that rule 2 waits for.

## ADR-018 · Order safety: write-ahead submission, one seller per position, dedicated-account reconciliation (S04-P09) · PROPOSED

- **Context:** Juno's S04-P04 review (`docs/reviews/S04-P04_REVIEW_2026-10-12.md`) found that the §5 design left V1's incident classes open: a crash between the intent and the send (double fill), two sell orders on one position (the V7.4.4 ghost double fill, reproduced in the engine), and broker positions or orders the ledger does not own. The operator answered on S04-P09 (2026-10-12): "this account will be dedicated to this bot".
- **Decision (PROPOSED; detail in ARCHITECTURE §5):**
  1. **Write-ahead.** `SUBMISSION_PENDING` is fsynced immediately before `place()`. At restart, anything at or past it without a broker acknowledgement is `UNKNOWN`. An intent is never sent twice under its own id; a still-wanted trade gets a new decision and a new intent only after the old one is `ABANDONED` on positive evidence (`orderRef`, recorded `order_id` + `client_id`, Flex), read while connected and after a settle period that runs from the later of the last reconnect and the intent's last send (Juno's S04-P09 round 5, R12); a sell intent stays `UNKNOWN` while a sell order Velocity cannot match is open in the security (R11). A stop re-place, a sale as the stop firing and the operator's FLATTEN wait only for rule 4's one-seller guard, not for `ABANDONED`.
  2. **Identity.** Planned `order_id` and the mode's fixed `client_id` are recorded in the intent; one Velocity process per runtime folder (exclusive lock); the id allocator observes the ledger before its first id; one id namespace per mode.
  3. **One seller per position (Invariant S).** One protective SELL STP GTC per position, in the position's OCA group (`ocaType=1`), sized to the shares held less any working TRIM and less the open quantity of any sell order Velocity cannot match (the operator's, or Velocity's own lost order). Velocity never cancels such an order; every Velocity sell is sized net of it, a larger Velocity stop is amended down (cancelled at 0), and nothing is sent when nothing is left (PROPOSED; Remy confirms, or switches to sending nothing beside it, before S13; round 5, R11). A full exit joins that OCA group. A TRIM (and a REDUCE) is a MOO sent before the open, only after the stop has been amended down by its size; if it has not filled by the end of the opening auction, the stop is amended back. The OCA group name is fixed per position. On `FLAT`, any leftover Velocity sell is cancelled and watched for late fills. Stops are raised or resized only by `BrokerWriter.amend` (same IBKR order; never cancel first; never lower; compare-and-set on the working stop, `AMEND_STALE`).
  4. **Protection is never blocked.** Halts, mismatches and disconnects act on entry orders only. Placing or amending a stop to the shares held is always allowed (risk may only tighten, with one bounded exception: rule P's clamp inside the margin, at most the margin plus a tick, rounded down to the tick), but its price must sit below a fresh reference price; after IBKR cancels a stop on a corporate action the price is adjusted first, and without a fresh price no stop is guessed and the position is escalated (ARCHITECTURE §5.2 rule P). A stop the price has already gone through (on a re-place, on an `UNPROTECTED` position, or on a raise) is sold as the stop firing, for Invariant S (a)'s quantity, never re-placed lower (Juno's S04-P09 rounds 2 and 3, N1, R1 to R3). **One-seller guard:** a stop re-place, that sale and the operator's FLATTEN are never sent beside another Velocity sell order that may still be working (`UNKNOWN`, `CANCEL_PENDING` or `ERROR`). They wait until that order reaches any terminal state, or until a fresh read of all clients' open orders, connected and settled (from the later of the last reconnect and that order's last `Unknown` send; round 5, R12), shows no sell order in the security that Velocity can match (one it cannot match is subtracted, rule 3); then they go, sized from the shares held at that point once those agree with today's executions (R13; UNVERIFIED until S17). `ABANDONED` still gates new decisions and entries, the wait is escalated, and the guard relies on no OCA behaviour (round 4, R7, R8). Reconciliation expects split-adjusted quantities.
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
- **Status:** PROPOSED until S13 builds it and Juno reviews it (S04-P09's review passed the design); the dedicated account is the operator's own choice (S04-P09).

## ADR-019 · Earnings blackout, interim and fail closed (S11-P05) · PROPOSED (team rule inside D18 and OR-2; study VH-06 decides)

- **Context:**
  - OR-2 lists the earnings calendar as an Orchestrator input.
  - Remy's review (`docs/reviews/S11-P08_TRADER_REVIEW_2026-10-12.md`, finding 1) found that in the small SI2601 names, 13.5% of earnings sessions opened 10% or more lower, against 0.5% of other days (a description on 21 hand-picked names; INFERRED as a risk, not a tested rule).
  - Under D18, one such gap on a $150 position costs more than the $15 daily halt and three times the $5 planned loss.
- **Decision (interim):**
  - No new entry when the stock's next earnings release reacts within `EARNINGS_BLACKOUT_SESSIONS` sessions (10; PROPOSED knob, `config/knobs.toml`) after the deciding close.
  - The next release is the date on Alpha Vantage's free earnings calendar, counted only from the time Velocity received it (raw files in `~/velocity-data/earnings/`; local cycles fetch it daily). Without one, it is the estimate from SEC 8-K item 2.02 release times public at the decision (`velocity/data/earnings.py`: the earliest of each release a year later and the last release plus whole quarters). Release times are the true ones (`FundamentalsStore.release_times`): EDGAR's JSON carries 1,488 of 3,866 filers' times shifted by the New York offset, measured against the filing pages; publicity still counts from the stored time (Juno's S11-P05 review, F1).
  - **A release that is late stays expected** (Juno's S11-P05 review, F2, F4): when the expected or scheduled date passes with no release, it is OVERDUE and blocks new entries for up to `EARNINGS_OVERDUE_CAP_SESSIONS` sessions (20; PROPOSED knob), instead of the guess jumping past it. Each release pairs with at most one year-ago release, so a quarter's second 8-K (a preliminary, then full results weeks later) stays expected (round 2, G1). A release pairs with a year-ago date only from 45 days before it to 7 days after it, so a first preliminary does not use up the full results due soon after (round 3, H1). Juno measured this rule on 21 SI2601 names with corrected times: 10.2% of blackout days missed (16.5% before the overdue rule), 24.1% of days blocked. 234 of 621 days before a quarter's second release are still missed, 200 of them when last year's quarter had at most one release (Juno's round 4). The window's 45-day lower edge has no effect on the estimate (Juno, round 4, I3); it stays as pinned. A calendar older than `CALENDAR_MAX_AGE_DAYS` (3; PROPOSED knob) no longer beats the estimate alone: the earlier of the two counts.
  - A release with an unknown time of day counts as before the open (the earlier, safer reaction).
  - Decision code reads all this only through `EventsView` (`ctx.events.in_blackout(security_id)`, S11-P11), on the engine clock, never with a time of its own; the seam scan holds decision code to that (a lint, ARCHITECTURE §4.4).
  - **No earnings data means no new entry:** a run without an `EventsView` gives decisions `NoEarnings`, which puts every new entry in blackout (fail closed; Juno's S11-P11 review, J8). A view that knows nothing about a stock answers UNKNOWN, which blocks too unless a rule sizes it down on purpose; so S11-P03's wiring makes the releases source raise for a security it cannot map, and missing data never reads as "no release" (round 2, K1).
  - **Backtests see estimated dates only:** no calendar fetched before 2026-10-12 was saved, so every historical decision gets the SEC estimate, while paper and live get the calendar too. VH-06 and S11-P03 state this beside their results (J4).
  - **A stock with no known or estimated date** (foreign filers such as TLX, METX, RKV) is UNKNOWN, and blocked by default: ambiguity fails closed (`Blackout.blocks_entry`; Juno's S11-P05 review, F3). S11-P03 may instead buy it at a smaller size, on purpose, reading the three-way answer (`ctx.events.blackout(security_id)`: BLOCKED, CLEAR, UNKNOWN) and recording "date unknown" (PROPOSED).
  - For held names, S11-P03 reads `ctx.events.next_release`. Whether to exit before a release (PROPOSED default: sell at the open of the last session before the reaction) or hold is S11-P03's rule, set by VH-06. No "earnings ahead" flag is built yet.
- **Evidence and test:**
  - the dates are tested point in time (`tests/velocity/test_earnings.py`: a calendar fetched after a decision is never used; a moved date replaces the old one only from its fetch);
  - VH-06 is pre-registered (`docs/studies/VH06_PREREG.md`, SHA-256 `7c2716fe10a58f3f2f8addf0cd112206421cc5d63771485f4aaa186ae77ee6d1` after eight dated changes, none after a verdict-period number, see its Changes) and runs in S08-P09 on the broad universe;
  - the weekly view is `scripts/earnings_calendar.py` (`docs/research/EARNINGS_WEEK_<date>.md`).
- **Alternatives:**
  - no blackout: rejected for the $300 test, because the measured tail can break D18 in one gap;
  - let unknown dates through: rejected (S11-P05 review, F3), because it fails open on the stocks Velocity knows least about. Blocking them bars the foreign filers unless S11-P03 sizes them down on purpose. VH-06 reports how many signals have no date.
- **Rollback:** the knob (0 turns the blackout off), or the one function `blackout`.
- **What VH-06 decides** (its Changes, 2026-10-13; Juno's S11-P05 review, F5): the window, the exit policy for held names and the rule's cost. The blackout itself rests on the tail evidence: if VH-06 shows it does not cut earnings-gap exposure, the date source is fixed first, and the rule stays.
- **VH-06's verdict (2026-10-15; S08-P09):** INCONCLUSIVE for both arms (`docs/studies/VH06_RESULT_VERDICT_2026-10-14.md`, one run at `b18aba3`; reading `docs/studies/VH06_VERDICT_READING_2026-10-15.md`; Juno's review `docs/reviews/VH06_VERDICT_RESULTS_REVIEW_2026-10-14.md`, PASS WITH FIXES).
  - A blackout over the hold (window 21) cut the trades hit by a 10%+ earnings gap by 93.2%; selling before the release cut them by 85.8% (PROVEN on the broad research universe, 2019 onward; INFERRED for SI2601's names).
  - The cost is not settled: -15.4 bp as registered (within week), from about +5 bp to -34 bp per trade depending on the weighting and on date-unknown stocks (post hoc, descriptive).
  - So, by the prereg, the blackout stays a risk rule, not an edge claim.
  - **PROPOSED for S11-P03** (Juno reviews before the knob moves):
    - the window becomes the longest planned hold + 1 (21 for a 20-session hold); at 10 it removes only about half of the earnings-hits (41% to 51%);
    - unknown dates stay blocked;
    - held names sell at the open before the expected release, as a risk rule;
    - the cost is stated as not settled, and about half of the candidate buys are expected to be blocked.
- **Consequences:** S11-P03 wires the blackout through `EventsView` and moves the window knob only with its registry entry (evidence, owner, rollback); the $300 test sees fewer candidates; the weekly earnings view (`scripts/earnings_calendar.py`) keeps the dates current.
- **Status:** PROPOSED: a team rule inside D18 and OR-2 (no operator-reserved subject beyond D18's numbers). VH-06 has decided what it can (a risk rule, not an edge claim); the window and held-name changes wait for Juno's review in S11-P03.

## Deferred decisions

Each has a package that settles it; until then the "meanwhile" rule holds. None blocks today's work.

| Decision | Settled in | Meanwhile |
|---|---|---|
| Model registry, Champion/Challenger records, promotion rules (master prompt §20) | S10, with `docs/MODEL_GOVERNANCE.md` | no model is used; rules only |
| Purged cross-validation for fitted models (`purgedcv`, skfolio or `resources/ml`) | S10, through ADR-015 | ADR-004 |
| Deflated and probabilistic Sharpe, PBO | S08-P07 | ADR-004 (PROPOSED) |
| Raw prices and split history | when a free source exists | ADR-001's split-basis caveat on every result |
| Parquet export, backups and a restore test | S18 | re-pull from the source (ADR-001) |
| Following a ticker change through `security_map` | S13, S14 | ADR-009 |
| IBKR's open questions in ADR-017 (V13-01, V13-03 to V13-08, V13-16) | S13 and the S17 paper runs | ADR-017's fail-closed defaults |
| Scale-up size and loss limit | Gate J, after the test results (D17, ADR-012) | the D18 ceiling |
| Short selling, options, futures, FX trading | only after equities are proven, and only by the operator (SC-1, requirements §9) | long or flat US stocks only |
| The runtime host's Python version | S18 (ADR-015) | 3.12 in CI |
| Hash pins for the dashboard's Streamlit and altair | before S15 (ADR-015) | the dashboard reads only |
| Whether risk may tighten a price at review (a lower BUY limit, a higher SELL stop, a smaller trail) | S12-P02 (Juno's S11-P01 review round 2, N7). **PROPOSED (Kai, S12-P02, 2026-10-28), for Juno's review: no.** Review changes quantities only. (1) Sizing depends on the prices: a risk-chosen limit or stop is a second entry or exit rule that no study priced (OR-3, OR-4), so it would need its own pre-registration. (2) A tighter BUY limit fills less often, and the unfilled trades are part of what the edge test counts (OR-4). (3) The one place a tighter price is needed, a stop re-placed or ratcheted, already goes through `risk.confirm` at send time under rule P (ARCHITECTURE §3.1, §5.2), which may only tighten. | review changes quantities only; `_check_verdict` refuses any price change; `velocity.risk.engine.Risk` passes every price through |
| Rounding prices to IBKR's tick | S13 (N7) | the backtest fills at any decimal (adjusted history); PARITY.md lists the difference |

**Already settled:** the order-path client (ADR-017 rule 8); the modes and the session lifecycle (S04-P08: ARCHITECTURE §2.1 and §3; built in S11 to S14).
