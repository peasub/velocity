# Velocity data contracts (S04-P02)

**Status:** draft 2026-10-12, reviewed by Juno with mechanical fixes (`docs/reviews/S04-P02_REVIEW_2026-10-12.md`). Storage is ADR-001 (DuckDB over Parquet; append-only JSON Lines for the ledger and journal). Money and time follow ADR-007 and ADR-008.

**Rules for every record:**
- Times are UTC `timestamp`. Each record has `known_at`: the moment Velocity could first have used it. Backtests and live code read with `as_of` and never see a record whose `known_at` is later (no look-ahead, DE-1). Exception in code today: a backtest on history loaded later reads with the load time as its vintage (`MarketView(vintage=…)`, `velocity/studies/panel.py`), because earlier versions were never recorded; that limitation is stated with its results (`velocity/engine/view.py`).
- Money and quantities are `Decimal`, stored as DuckDB `DECIMAL(18,6)` or as strings in JSON Lines; never floats.
- Corrections never overwrite: a new row with a later `known_at` supersedes the old one. In `daily_bar` this is implicit (the newest `known_at` per security and session wins; there is no `supersedes` column); research runs use the report's own `supersedes_run_id`. Nothing is deleted (ADR-001).
- Every record has `schema` (name and version, for example `velocity.bar.v1`) and `source`. In code today `daily_bar` has `source` but no `schema` column; the version is the table's contract.
- Symbols are US-listed only (D1). The key is `security_id` = `<primary exchange>:<symbol>` (`Listing.security_id`, `velocity/data/universe.py`; ADR-009), with the IBKR conId recorded beside it in the universe file (`docs/research/UNIVERSE_CHECK_2026-10-12.csv`). Tickers change, so bars loaded since S05-P09 also carry the IBKR `con_id`: the stable key that matches IBKR holdings (ADR-009). The column is nullable: rows loaded before S05-P09, and bars fetched with an unqualified contract, read `NULL`. Those bars are never rewritten; their conId is in the append-only `security_map` table from its `known_at` (S05-P11, `scripts/backfill_con_ids.py`).

## 1. Market data (DuckDB; one file, default `~/velocity-data/bars.duckdb`, `velocity/data/store.py`)

### `daily_bar` · `velocity.bar.v1`
| Field | Type | Notes |
|---|---|---|
| security_id, symbol | text | symbol as traded that day |
| session | date | XNYS session date (ADR-003) |
| open, high, low, close | DECIMAL(18,6) | as IBKR `TRADES` gives them: split-adjusted by IBKR, not dividend-adjusted (`velocity/data/sources/ibkr_history.py`); more than 6 decimals is refused |
| volume | bigint | IBKR's daily `TRADES` round-lot count × 100, the size every round lot had before November 2025 (×100 in `ibkr_history.to_bars`; rows loaded up to 2026-10-14 00:35:26 UTC converted by `scripts/migrate_volume_lots.py`; `volume_scale_error` stops a load about 100 times off). **Read share volume through `velocity.data.volume.shares`**, which rescales each pull's rows by the round lot in force when it was pulled (the SEC's price tiers since 2025-11-03: 100, 40, 10 or 1 shares, reset in May from March's average close and in November from September's; IBKR counts a pull's whole history in that lot, INFERRED). IBKR leaves out odd lots, so it still runs below the consolidated tape: 1.04 to 2.69 times below on a 48-stock sample, 2026-09-14 to 2026-10-12 (S08-P10) |
| source | text | free source name (D5, D6), for example `IBKR:TRADES`. Adjusting prices needs the label in `SPLIT_ADJUSTED_SOURCES` or `RAW_SOURCES` (`velocity/data/corporate.py`); any other label is refused |
| known_at | TIMESTAMPTZ (UTC) | after the session close; when the row was fetched (bars of unclosed sessions are dropped) |
| quality | text | `OK` or `SUSPECT`, set by the quality gates (`velocity/data/quality.py`); `MISSING` is allowed but never set (a missing session has no row) |
| con_id | bigint, nullable | IBKR contract id (ADR-009), from the qualified contract at fetch (`ibkr_history.fetch`); `NULL` for rows loaded before S05-P09 or without a qualified contract |

Key: (security_id, session, known_at); `con_id` (IBKR) is stored with bars loaded since S05-P09 (see the table).
- A batch is atomic: all of it or none of it.
- A key already stored fails the whole batch; it is never overwritten.
- A session repeated inside one pull keeps its first row and is reported as `DUPLICATE_DROPPED`.
- Reads refuse a time without a time zone and cut at the UTC instant (`BarStore.bars`, `MarketView`, `studies.panel.load_panel`, `FundamentalsStore`; each DuckDB connection runs with its session zone set to UTC; S05-P10).

### `security_map` · append-only conId map (S05-P11)
| Field | Type | Notes |
|---|---|---|
| security_id | text, not null | `<primary exchange>:<symbol>` (ADR-009) |
| con_id | bigint, not null | IBKR contract id |
| source | text, not null | where the mapping came from, for example `universe:UNIVERSE_CHECK_2026-10-12.csv` |
| known_at | TIMESTAMPTZ (UTC), not null | when Velocity recorded the mapping; never visible to an earlier `as_of` |

Key: (security_id, con_id, known_at). Written only by `BarStore.add_mapping` (`velocity/data/store.py`), which inserts and never updates or deletes; a mapping that is already current is not written again, so a re-run of `scripts/backfill_con_ids.py` adds nothing. `BarStore.con_id(security_id, as_of)` returns the newest conId known at `as_of` from `daily_bar` or this table. Because a backfill is stamped with the time it ran, historical replays before that time get no conId from the map.
- Sources: `docs/research/UNIVERSE_CHECK_2026-10-12.csv` (the read-only paper-account check of 2026-10-12, ADR-009). The conIds in `docs/research/ETF_UNIVERSE_2026-10-12.csv` are **UNVERIFIED**: the repo records no IBKR qualify run or date for them.

Split handling depends on the source: `IBKR:TRADES` is already split-adjusted, so only dividends are applied on read (ADR-001). Adjustment factors and adjusted prices are computed on read (`velocity/data/corporate.py`, `adjustment_factors`), never stored.

### `corporate_action` · `velocity.corpaction.v1`
security_id · type (`SPLIT`, `DIVIDEND`, `SYMBOL_CHANGE`, `DELIST`) · ex_date · ratio or amount (decimal) · currency · announced_at · known_at · source.
In code today (`velocity/data/corporate.py`, `CorporateAction`): `security_id`, `kind` (`SPLIT` or `DIVIDEND` only), `ex_date`, `value` (new shares per old share, or cash per share; Decimal), `known_at`. There is no table and no loader yet. A `DIVIDEND.value` is cash per share as paid on its ex-date; on split-adjusted bars `corporate.py` puts it on the bars' split scale before use (S05-P10).

### `security` · `velocity.security.v1`
security_id · symbol · name · exchange (US venues only) · currency (`USD`) · listed_on · delisted_on (null if listed) · sector · known_at. Not built yet: today the universe CSV (`scripts/resolve_universe.py`: symbol, status, security_id, con_id, type, ibkr_name, reason) stands in for it. Survivorship: free history lacks delisted stocks, so every backtest states that bias (AGENTS.md).

## 2. Research (raw files kept as received)
In code today research is not in DuckDB. `velocity/research/provider.py` reads the raw files from the archive folder, and writes nothing (S06-P02; Juno's review, must-fix 1). Two append-only JSON Lines files go with it (`velocity/research/jsonl.py`: one locked writer, one fsynced write per append, an unreadable line skipped and named, never raised):
- **First-seen times:** the mirror's `manifest.jsonl` in the archive (`velocity/research/archive.py`), one line per file: sha256 · file · source_name · size · source_mtime · `archived_at` (UTC, the first-seen time) · run_id · ticker · ok · issues (· `adopted` for a file found in the archive without a record).
  - The mirror job is the only writer: under `manifest.jsonl.lock`, stamping with the wall clock only. `mirror` takes no clock, so a replay's clock cannot write a first-seen time (Juno's S06-P02 round-2 review, must-fix 1). A naive time, or a wall clock behind the newest valid record (a system clock set back), is refused before anything is copied (`ClockBehind`, exit 4 in `scripts/mirror_botdata.py`). Each file is copied through a hidden `.part` file, renamed into place once it matched its hash, then stamped. The writer and the readers parse the manifest by one rule, so a file whose only line is unusable is recorded again.
  - A reader takes the earliest valid `archived_at` per sha256 (`archive.first_seen`). A file with no valid record is not a candidate; it is listed in the provider's `unrecorded`.
  - The provider-written `arrivals.json` of S06-P02's first build is retired: never read or written, kept as evidence if one exists.
- **Report requests** (RI-7, D19; `velocity/research/requests.py`), outside the archive, written only in PAPER and LIVE (DEV and BACKTEST get `NoRequests`, which records nothing). Two kinds of line:
  - `request`: request_id (`<requested_at, compact>_<SYMBOL>`) · symbol (stripped, upper case, in the US universe) · reason · requested_at (UTC). A symbol asked for in the last 24 hours is not written again. Lines written before S06-P02's fix (no `kind`, a `status`) are still read as requests.
  - `delivered`: request_id · channel (`telegram`) · delivered_at (UTC), written only after the message was accepted, so a failed send leaves the request pending.
  - A reader ignores lines dated after its `as_of`.

The tables below are the planned shape.

### Input: BOT DATA (`stockbro.botdata.v1`, the operator's contract; ADR-010)
- **Read by:** `velocity/research/botdata.py`, as the files come (D13).
- **Identity:**
  - `run.run_id`, `run.framework` and `instrument.ticker`, plus `isin` for security resolution (ISIN only; `cusip` is passed through as given, never validated or used, ADR-010);
  - clocks `run.generated_at_utc` and `run.source_cutoff_utc`;
  - `run.engine_version`, whose first part ("S2601 v1.4.2") is the comparison key (RI-6).
- **Scores:** every `*_0_100`, `*_0_10` and factor score that is a JSON number from 0 to its scale becomes a `Score` (out of 10, raw value and scale, D14). A score written as text (`SCORE_TEXT`) or out of range (`SCORE_RANGE`) rejects the report; a key on another scale (`UNKNOWN_SCALE`), or with spaces before or after it or any character outside ASCII (`SCORE_KEY`; a leading space too, S06-P11; a zero-width space, Juno's S06-P11 review) is not read, with a warning; a factor named twice, in any letter case, is kept twice with `SCORE_DUPLICATE`, and one with no text name is read as `factor.?` with `SCORE_KEY` (ADR-010).
- **Levels:** entries and the stop are parsed from the `tactical_plan` text and keep their wording, or used as given when they are a JSON number above zero; targets and support/resistance must be JSON numbers above zero. Any other price is dropped with `BAD_LEVEL`; an empty (null) one is skipped. A text naming another currency gives no price, and a report whose `instrument.currency` is not USD gives only uncertain levels (ADR-010).

### `research_run` · `velocity.research_run.v1`
| Field | Type | Notes |
|---|---|---|
| run_id | text | the report's `run.run_id` (the file's hash is `raw_sha256`) |
| framework | text | SI2601, S2601, S2602 … |
| engine_version, engine_key | text | the report's `run.engine_version`, and its first part ("S2601 v1.4.2"); scores compare only within one `engine_key` (RI-6) |
| price_basis, price_timestamp | text, timestamp (UTC) | `CLOSE`, `INTRADAY`, or null (RI-6). Read from `market_snapshot.price_timestamp_utc` against the NYSE session (inside it: `INTRADAY`; within a minute after the close: `CLOSE`) and from the `price_basis` wording by whole words (a negated word such as "not live" does not count). One that says nothing defers to the other; both kinds of word, or a time and words that disagree, give null. The timestamp is kept as given |
| run_status | text | the report's `run.analysis_status` as given; anything but `FULL_REPORT`, `FULL_VALIDATION` or `FINAL` is provisional evidence (RI-4; `botdata.FINAL_STATUSES`) |
| operator_selected | bool | one-off reports are not a random sample (RI-5) |
| started_by | text | who started the run (operator, 2026-10-16: "clairfy if this cluade run report or user ran"): `REQUESTED_BY_VELOCITY` when Velocity requested a report for its ticker before the run was generated, and at most 7 days before (`REQUEST_ANSWER_DAYS`); else `RUN_BY_OPERATOR`. INFERRED from the request list: the report itself does not say. It reads the request, never its delivery, so whether a Telegram message got through never changes a candidate (telemetry has no side effects). Without a request list (DEV, BACKTEST, and every run before S06-P02) it is `RUN_BY_OPERATOR`. A provenance label for reports and research evaluation (RI-5); decision code does not use it |
| generated_at, source_cutoff | timestamp (UTC) | the report's `run.generated_at_utc` and `run.source_cutoff_utc`; a cutoff after generation is rejected |
| known_at | timestamp (UTC) | when Velocity first had the file: the mirror's first `archived_at` for its sha256 (`manifest.jsonl`), or, when replaying the past, the file's Drive creation time (`published`, built only by `history.published`; S06-P04). A Drive time applies only to the bytes Drive listed: the listed size today, and the SHA-256 once a listing gives it (S06-P09). A file changed under the same name counts from the mirror's record instead (Juno's S06-P04 review, must-fix 1) |
| raw_path, raw_sha256 | text | the original file, unchanged |

### `research_candidate` · `velocity.candidate.v1`
run_id · security_id · symbol · rank · score_10 (decimal, out of 10, RI-2) · score_raw and score_scale (originals kept) · levels (entry, stop, targets as decimals, each with its original text, RI-1) · industry · notes_raw.
In code today (`velocity/research/provider.py`, `Candidate`): run_id · framework · engine_key · ticker · isin (upper-cased and checksum-valid, else null; `botdata.normalize_isin`) · company_key (that ISIN, else `TICKER:<ticker>:<company name words>`, or `TICKER:<ticker>` without a usable name); runs on one ticker and framework that a `supersedes_run_id` link joins (both without a valid ISIN, or one with and one without) compete as one company, a link counting only towards an older run and never making one company of two valid ISINs, directly or through other links (a key without a valid ISIN holds the ISINs its name words claim); fresh active runs that share a ticker and framework under other company keys, one of the two without a valid ISIN, carry `TICKER_SHARED`, and two with different valid ISINs under names that agree (or one name missing) carry `ISIN_CONFLICT`; a run that such a run, as new or newer, may have replaced reads `AMBIGUOUS` in the research features and is vetoed for a BUY by the risk engine, and so is a BUY while the security's fresh runs on one framework carry two valid ISINs (`RESEARCH_AMBIGUOUS`; `provider.possible_replacements`; ADR-010 and its 2026-10-29 amendment, points 3, 7 and 8); to a lookup by ISIN that gives no company name, and to the risk engine, which compares with none, a run with another valid ISIN on that ticker and framework, as new or newer, counts whatever its name (another company with its own ISIN and name, or a wrong ISIN under a name written another way; point 8 as changed on 2026-11-04, Juno's S06-P11 round-2 review, must-fix 1). Of such a pair, both runs carry `ISIN_CONFLICT` when their names agree or one names no company; when both name companies that do not agree, neither run is warned (wording corrected after her round-3 review, P3 item 4) · security_id (the US listing from the universe file when the company names agree, else null, never guessed; S05-P11) · company_name · exchange · generated_at · source_cutoff · known_at · status · provisional · operator_selected · started_by · price_basis · price_timestamp · verdict · scores (`Score`: name, out_of_10, raw, scale) · levels (`Level`: name, text, low, high, certain) · warnings (issue codes, plus `NEWER_RUN_REJECTED` when a newer run of the same company and framework known by then was rejected) · newer_rejected (those files) · file_name · sha256. There is no rank, industry or notes_raw yet. Beside the candidates the provider lists `rejected` (every known file that cannot be used, whatever time it claims, and `READ_ERROR` for an entry that cannot be read), `set_aside`, `unrecorded`, `unreadable` (the `READ_ERROR` entries of the last scan) and `problems` (unusable lines in the manifest or the request list, and files whose bytes are not the ones Drive listed, so their Drive time is not used); it logs a warning when either changes, so a stalled mirror is visible. The levels are hints, never orders (RI-3). Field names follow `stockbro.botdata.v1` (adopted in S06-P01, ADR-010); the draft `09a_…` schema is retired.

## 3. Decision ledger (append-only JSON Lines)

One line per record; each line carries `seq`, `prev_hash` and `hash` (SHA-256 of the line without `hash`), written atomically. Built in S11-P02: `velocity/ledger/log.py` (`AppendLog`).
- One writer per file: `open` holds an exclusive `flock` on a sibling `<name>.lock` until `close`; a second opener gets `LedgerRefused`.
- Each record is appended with `O_APPEND` and fsynced before `append` returns; creating the file (or its folder) also fsyncs the parent folder. After a failed write or fsync the object refuses every later append until the file is reopened and verified.
- Opening the log verifies the whole chain. A torn last line, a bad hash, a `seq` gap or a broken `prev_hash` raises `LedgerCorrupt` and halts new orders. The log is never truncated or repaired silently. Lines are split on `\n` only, so Unicode line separators inside text round-trip.
- What the chain detects: edited, deleted-from-the-middle, inserted or reordered lines, and torn writes. What it does not detect yet: a truncated tail, an emptied file or a restore from an older copy (needs an anchor outside the file; review F4, follow-up). The hash is unkeyed, so it is not proof against a deliberate rewrite.
- A reused `decision_id`, `intent_id` or `exec_id`, or an approval used twice for one leg, is refused before anything is written; these ids must be non-empty strings.
- Floats, bool quantities, NaN/Infinity Decimals, naive or non-UTC times and unknown value types are refused.
- `append` and `records` return deep copies, so readers cannot change ledger state.
Today the engine's journal (`velocity/engine/runner.py`, `run`) is an in-memory list, one entry per order request (session, security_id, side, kind, quantity, limit, stop, reason), returned to the caller and not persisted.

### `decision` · `velocity.decision.v1`
decision_id · as_of (the session decided on) · security_id · con_id · action (`NO_TRADE`, `WATCH`, `BUY`, `HOLD`, `TRIM`, `EXIT`) · reasons (list of codes plus plain text, OR-1..OR-8) · inputs (run_id, bar `known_at`, market-condition id) · levels (Velocity's own, and SI2601's with agree/disagree) · proposed size · mode · engine_version · config_hash · created_at.

Also required, per master prompt §46 (S05-P09):
- `research_engine_key` (RI-6);
- `feature_versions`, a map such as `{trend: trend.v1, volatility: vol.v1, strength: strength.v1, research: research.v6}`: the bar groups from `velocity/features/registry.py` (`REGISTRY`), and `research` from `velocity/features/research.py` (`VERSION`), which is not in the registry because it reads a ResearchProvider, not a MarketView;
- `feature_snapshot_ref`, the hash of the feature values used;
- `strategy_version`, `regime`, `portfolio_state_ref` and `risk_state_ref`;
- `model_id`, `model_version`, `prediction` and `calibration`, all explicitly `none` until S10.
- `plan` (S11-P04; OR-1): a BUY's exit plan, `{version, hold_sessions, exit_before_release}` (`velocity.orchestrator.types.ExitPlan`), null for every other action. The engine's journal line carries it today (`runner._decision_line`). **To be built** (S14 task, from Juno's S11-P04 review, P2-4): paper and live rebuild a held position's plan from this record of the BUY that opened it (the decision id the executor's `opened()` names), so the exit rules follow the plan made at entry across a restart. Until then a restart leaves every held position without a plan (`NO_EXIT_PLAN`: held under its trail, past its time limit and through any release).

Together these answer "why did Velocity buy this stock at this time?" after any feature changes.

### `risk_review` · `velocity.risk_review.v1`
decision_id · approval_id (for `APPROVED` and `SHRUNK`; execution checks it exists and is unused for the leg before any intent, ADR-016) · stage (`REVIEW` at T's close, `CONFIRM` at send time) · verdict (`APPROVED`, `SHRUNK`, `VETOED`) · approved quantity per leg · price cap · protective stop · valid_for_session · mode (an approval is refused in any other mode, ARCHITECTURE §2.1) · limits checked with their values · exposure as_of · halt state · risk_hash (ADR-002) · created_at. In the backtest an approve-all stub writes these lines with `verdict` `APPROVED` and reason `STUB` until S12.

In code (S12-P02, `velocity/risk/record.py`; only `velocity.risk` builds or writes this record, an AST test enforces it): `schema` · decision_id · security_id · con_id · action · stage (`REVIEW`; `CONFIRM` comes with S13) · verdict · approval_id (null for a veto) · valid_for_session · mode · risk_hash (the value in `config_loaded`) · risk_engine · reasons (code and text; never an account id) · legs (each with side, kind, tif, `proposed` and `approved` quantity, 0 when vetoed, and its limit, stop or trail: the price cap and the protective stop) · checks (each limit checked: its name, its value and the most shares it allows, with the equity, invested amount, price and planned loss it used) · exposure_session (the session risk's exposure reflected) · halt_state (null until the loss halts exist, S12-P05) · created_at (the decision time, from the engine clock). The ledger adds `written_at`. The risk engine appends it before it returns the verdict. The approve-all stub writes only the engine loop's in-memory journal line (`review_line`), never a ledger record.

### `config_loaded` · `velocity.config_loaded.v1` (PROPOSED; S12, ADR-002 rule 5)
Written once at every start, before any decision. mode · mode_file (path) · git_commit · engine_version · config_hash (SHA-256 of the effective settings as canonical JSON, sorted keys, Decimals as strings, plus the git commit; knob defaults included, ADR-002 rule 6) · risk_hash (SHA-256 of the risk and portfolio sections: `velocity.config` loads, checks and hashes them, then hands the risk section only to `velocity.risk`, ADR-002 rule 3) · knob_values (effective value of every registered knob) · allow_list_masked (list, masked by `velocity.reporting.redact.mask_account`, the same rule as `scripts/ibkr_check.mask`; PAPER, LIVE_READ_ONLY, LIVE only) · allow_list_hmac (HMAC-SHA256 of the sorted full ids, keyed by the machine-local secret `velocity-receipt-key`; never a plain SHA-256, which the mask would let anyone brute-force; null when the list is empty; the ids themselves are never written). The risk values are not in the record: only `risk_hash` is (ADR-002 rule 3) · created_at.
Built from typed fields and **not** passed through `redact` (ADR-002 rule 7), so the hashes and the commit survive.

### `config_changed` · `velocity.config_changed.v1` (PROPOSED; S12)
Written at start when anything differs from the previous `config_loaded`. previous_config_hash · config_hash · previous_git_commit · git_commit · changed_keys (list of `section.key`, with old and new values for non-sensitive keys) · risk_hash_changed (bool) · allow_list_changed (bool; when true, the old and new masked forms and HMACs only) · alert_sent (bool; an allow-list change always sends a Telegram alert) · created_at.

In code (S12-P01, `velocity/config/loader.py`; Juno's round-2 R2-M1):
- `Settings.loaded_record()` writes mode · config_hash · risk_hash · git_commit · entries_allowed · missing_secrets · allow_list_masked · allow_list_hmac · values (the non-risk sections).
- `changed_record(previous, current)` writes mode · previous_config_hash · config_hash · previous_git_commit · git_commit · changed_keys · risk_hash_changed · allow_list_changed. `changed_keys` holds names only, and never a `risk.*` key or the allow-list: those show only as the two booleans. A commit-only change gives `changed_keys: []` with two different commits.
- Both carry the ledger's required fields (`velocity/ledger/log.py` `REQUIRED`); `tests/velocity/test_config.py` appends them to a real `AppendLog`.
- Still to come with the startup wiring (S14; round-2 S5): mode_file, engine_version, knob_values, created_at, alert_sent, the old and new values in `changed_keys`, and the old and new masked allow-list forms and HMACs when `allow_list_changed` is true. Today the record carries only the flag.

### `outcome` · `velocity.outcome.v1`
decision_id · horizon · return of the decision and of the controls ("buy at next open", "hold to horizon"), net of costs · measured_at. Written for NO TRADE too (DE-3).

## 4. Order and fill records (in the same ledger file)

These records are written to the same `AppendLog` file as §3 (`persistence.ledger_path`; S11-P07), so an intent can be checked against its decision and approval, and a fill against its intent. `journal_path` is reserved and unused.

### `order_intent` · `velocity.intent.v1`
intent_id (never reused; IBKR `orderRef`) · approval_id · decision_id · leg · purpose (`ENTRY`, `PROTECTIVE`, `EXIT`; halts act on entries only, ARCHITECTURE §3.2) · security_id · con_id · sec_type (`STK`) · currency (`USD`) · primary_exchange · route (`SMART` or a named US venue; anything else refused, D1) · side (`BUY`, `SELL`) · type (`MOO`, `LMT`, `STP`, `TRAIL`: the engine's set, `velocity/engine/fills.py`; `velocity/broker/types.py` `OrderType`) · quantity · limit/stop/trail price (decimal, quantized) · time in force (`DAY`, `GTC`, `GTD`) · valid_for_session (an intent not sent by that session's cutoff becomes `EXPIRED`, never sent) · mode · client_id (the mode's fixed `broker.client_id`) · order_id (the planned IBKR order id, recorded before the send) · oca_group (the position's one-seller group, ADR-018) · amends (for a stop amend: the intent id of the stop it changes; IBKR's `orderRef` stays the stop's) · from_stop, from_quantity (an amend only: the working stop it was computed from; the writer refuses it as `AMEND_STALE` if the stop no longer equals these or the amend's targets, ARCHITECTURE §4.2) · send-check results (account and mode, risk confirm, contract; for a protective stop also rule P: reference price, its source and time, the cause and factor of any adjustment, margin; for a send that waited under the one-seller guard, how it lifted: the end states of the orders it waited on, or the open-orders read with its time and the settle period's start (the later of the last reconnect and the last `Unknown` send of each order waited on), and the `held` it was sized from with the executions it was checked against; for any Velocity sell, the open sell orders Velocity cannot match that were subtracted (quantity, client id, `permId`); ARCHITECTURE §3.1, §5.2) · created_at. Written **and fsynced** in state `ORDER_INTENT` after the send-time checks; the `intent_id` is checked unused before every send, comes from an allocator that has observed every ledger intent id, and is never sent twice (ARCHITECTURE §5.1 rules 2, 4); a broken hash chain at startup halts new orders (ADR-001).

### `order_event` · `velocity.order_event.v1`
intent_id · broker_ref (order_ref, order_id, client_id, perm_id) · place_result (`ACKNOWLEDGED`, `REJECTED`, `REFUSED`, `UNKNOWN`; ARCHITECTURE §4.2) · state (ARCHITECTURE §5.1: `SUBMISSION_PENDING`, `SUBMITTED`, `ACKNOWLEDGED`, `PARTIALLY_FILLED`, `FILLED`, `CANCEL_PENDING`, `CANCELLED`, `REJECTED`, `EXPIRED`, `UNKNOWN`, `ABANDONED`, `ERROR`) · broker status text · broker_time (IBKR's) · known_at (when Velocity received it) · evidence (for `ABANDONED`: the reconciliation id that proved the intent absent).
- The `SUBMISSION_PENDING` event is appended and fsynced **immediately before** `place()`. At restart, an intent whose last event is `SUBMISSION_PENDING` (no broker acknowledgement) becomes `UNKNOWN`.

### `fill` · `velocity.fill.v1`
intent_id · exec_id (IBKR execution id, as received) · exec_id_base (the id without its correction suffix; the dedup key) · supersedes (the earlier exec_id this correction replaces, or null) · quantity · price · commission · currency · executed_at · known_at · source (`API` for today, `FLEX` for earlier days; ARCHITECTURE §4.2).
- IBKR corrections change only the suffix of `ExecId` (research 10 §2.6, [T-EXECOBJ]). The newest row per `exec_id_base` counts; earlier rows stay (a superseding row, never an overwrite), so a correction is never booked twice. The ledger's unique-id check (§3) applies to `exec_id`; the position math reads one row per base. The exact suffix format is UNVERIFIED (S13, from paper executions).

## 5. Snapshots and reconciliation (atomic JSON)
- `positions_snapshot`: as known to Velocity, with source and time.
- `reconciliation` · `velocity.reconciliation.v1`: reconciliation_id · trigger (`STARTUP`, `RECONNECT`, `DAILY`) · as_of · link state and settle period passed, with its start (the later of the last reconnect and each in-doubt order's last `Unknown` send; ARCHITECTURE §5.1 rule 5) · per security: con_id, `held` (IBKR), `expected` (ledger fills × split ratios known at `as_of`, `velocity/data/corporate.py`), `protected` (`held`, or `min(held, expected)` while an `UNEXPLAINED_QTY` is open), stop quantity and price, reference price for rule P, working sells, the open sell orders Velocity cannot match with their quantities (subtracted from Invariant S (a), ARCHITECTURE §5.2 rule P), Invariant S result, security block (bool, with its reason) · per item: class (`KNOWN`, `KNOWN_QTY_DIFF`, `UNEXPLAINED_QTY`, `ORPHAN_POSITION`, `FOREIGN_ORDER`, `DUPLICATE`, `MISSING_AT_BROKER`; ARCHITECTURE §5.3), broker_ref, matched intent_id (or null), explained_by (the Velocity exec ids that explain a `KNOWN_QTY_DIFF`; empty for `UNEXPLAINED_QTY`), action taken, covered by (operator_confirmation id or null) · intents resolved (`UNKNOWN` → found or `ABANDONED`, with each source searched and its read time: open orders of all clients, completed orders, executions, Flex with the statement's date range covering the send date; and the position check `held` = `expected` for that con_id) · result `CLEAN` or `MISMATCH`.
  - CLEAN: every item `KNOWN` (or covered by an operator confirmation), exact integer quantities, Invariant S holds, no intent `UNKNOWN` or `ERROR`.
  - A MISMATCH applies CANCEL_PENDING_ENTRIES: **entry orders only**. Protective stops are never cancelled by it, and placing or raising one is always allowed (ARCHITECTURE §3.2).
  - The account is dedicated to Velocity (operator, 2026-10-12): an `ORPHAN_POSITION` or `FOREIGN_ORDER` is an anomaly to report and is never traded, cancelled or modified by Velocity.
  - `UNEXPLAINED_QTY` is never adopted, REDUCEd or sold. Velocity never enters a con_id holding an orphan, a foreign order or an open `UNEXPLAINED_QTY`, even after an operator confirmation (ARCHITECTURE §5.3 security block).
- `operator_confirmation` · `velocity.operator_confirmation.v1` (ledger record): confirmation_id · reconciliation_id it answers · words (the operator's own, verbatim) · scope (con_ids and classes it covers; never "everything") · resolution (for `UNEXPLAINED_QTY` only: `CORPORATE_ACTION` with the action named, so Velocity adopts `held`; or `NOT_VELOCITY`, so the extra shares stay outside Velocity; null otherwise) · channel (Trello card, Telegram reply, local command) · received_at · recorded_by. It clears only the account-wide entry stop for its scope, never the security block; entries reopen only when the next reconciliation after it is CLEAN.

## 6. Not in git
Bars, research files, the ledger, the journal and snapshots live outside the repo, default `~/velocity-data/` (`bars.duckdb`, `broad.duckdb`, `botdata/archive`; `scripts/load_history.py` refuses a store inside the repo). On the iMac the runtime folder is outside `~/Documents` (S18). Backups follow ADR-001. Only these contracts and test fixtures are committed.

### Input: earnings dates (S11-P05; ADR-019)
- **Past releases:** SEC 8-K item 2.02 acceptance times (`sec_event`, kind `EARNINGS`, in `~/velocity-data/fundamentals.duckdb`). Each is known from its acceptance time.
- **Scheduled releases:**
  - Alpha Vantage's free EARNINGS_CALENDAR (3-month horizon), saved raw and never changed as `~/velocity-data/earnings/av_calendar_<UTC fetch stamp>.csv`;
  - columns: symbol, name, reportDate, fiscalDateEnding, estimate, currency, timeOfTheDay;
  - a row is known from its file's fetch stamp, and the latest fetch wins for a symbol.
- **Read through** `velocity/data/earnings.py`: `next_release(symbol, releases, calendar_rows, as_of, calendar)` returns the release day, `SCHEDULED` or `ESTIMATED`, and the reaction session (the first open after the release; an unknown time of day counts as before the open).

