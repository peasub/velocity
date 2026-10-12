# Velocity data contracts (S04-P02)

**Status:** draft 2026-10-12, for review. Storage is ADR-001 (DuckDB over Parquet; append-only JSON Lines for the ledger and journal). Money and time follow ADR-007 and ADR-008.

**Rules for every record:**
- Times are UTC `timestamp`. Each record has `known_at`: the moment Velocity could first have used it. Backtests and live code read with `as_of` and never see a record whose `known_at` is later (no look-ahead, DE-1).
- Money and quantities are `Decimal`, stored as DuckDB `DECIMAL(18,6)` or as strings in JSON Lines; never floats.
- Corrections never overwrite: a new row with a later `known_at` supersedes the old one (`supersedes` points to it). Nothing is deleted (ADR-001).
- Every record has `schema` (name and version, for example `velocity.bar.v1`) and `source`.
- Symbols are US-listed only (D1). The stable key is `security_id` (FIGI where free, otherwise `<exchange>:<symbol>` plus listing date), because tickers change.

## 1. Market data (DuckDB / Parquet)

### `daily_bar` · `velocity.bar.v1`
| Field | Type | Notes |
|---|---|---|
| security_id, symbol | text | symbol as traded that day |
| session | date | XNYS session date (ADR-003) |
| open, high, low, close | decimal | raw, unadjusted |
| volume | bigint | shares |
| adj_factor | decimal | cumulative split and dividend factor, from `corporate_action` |
| source | text | free source name (D5, D6) |
| known_at | timestamp | after the session close; when the row was fetched |
| quality | text | `OK`, `SUSPECT` or `MISSING`, set by the quality gates (S05-P05) |

Key: (security_id, session, known_at). Adjusted prices are computed on read, never stored as truth.

### `corporate_action` · `velocity.corpaction.v1`
security_id · type (`SPLIT`, `DIVIDEND`, `SYMBOL_CHANGE`, `DELIST`) · ex_date · ratio or amount (decimal) · currency · announced_at · known_at · source.

### `security` · `velocity.security.v1`
security_id · symbol · name · exchange (US venues only) · currency (`USD`) · listed_on · delisted_on (null if listed) · sector · known_at. Survivorship: free history lacks delisted stocks, so every backtest states that bias (AGENTS.md).

## 2. Research (DuckDB / Parquet; raw files kept as received)

### Input: BOT DATA (`stockbro.botdata.v1`, the operator's contract; ADR-010)
- **Read by:** `velocity/research/botdata.py`, as the files come (D13).
- **Identity:**
  - `run.run_id`, `run.framework` and `instrument.ticker`, plus `isin`/`cusip` for security resolution;
  - clocks `run.generated_at_utc` and `run.source_cutoff_utc`;
  - `run.engine_version`, whose first part ("S2601 v1.4.2") is the comparison key (RI-6).
- **Scores:** every `*_0_100`, `*_0_10` and factor score becomes a `Score` (out of 10, raw value and scale, D14).
- **Levels:** entries and the stop are parsed from the `tactical_plan` text and keep their wording; targets and support/resistance are taken as given.

### `research_run` · `velocity.research_run.v1`
| Field | Type | Notes |
|---|---|---|
| run_id | text | hash of the raw file |
| framework | text | SI2601, S2601, S2602 … |
| engine_version | text | for example v2.3; scores compare only within one version (RI-6) |
| price_basis | text | `CLOSE` or `INTRADAY` (RI-6) |
| run_status | text | `FINAL`, `PROVISIONAL`, `PARTIAL`, `FAILED`, `MINI`; anything but FINAL is provisional evidence (RI-4) |
| operator_selected | bool | one-off reports are not a random sample (RI-5) |
| produced_at | timestamp | from the report |
| known_at | timestamp | when Velocity first saw the file in BOT DATA |
| raw_path, raw_sha256 | text | the original file, unchanged |

### `research_candidate` · `velocity.candidate.v1`
run_id · security_id · symbol · rank · score_10 (decimal, out of 10, RI-2) · score_raw and score_scale (originals kept) · levels (entry, stop, targets as decimals, each with its original text, RI-1) · industry · notes_raw. The levels are hints, never orders (RI-3). Field names follow `stockbro.botdata.v1` (adopted in S06-P01, ADR-010); the draft `09a_…` schema is retired.

## 3. Decision ledger (append-only JSON Lines)

One line per record; each line carries `seq`, `prev_hash` and `hash` (SHA-256 of the line without `hash`), written atomically (`resources/persistence`). A broken chain stops new orders.

### `decision` · `velocity.decision.v1`
decision_id · as_of (the session decided on) · security_id · action (`NO_TRADE`, `WATCH`, `BUY`, `HOLD`, `TRIM`, `EXIT`) · reasons (list of codes plus plain text, OR-1..OR-8) · inputs (run_id, bar `known_at`, market-condition id) · levels (Velocity's own, and SI2601's with agree/disagree) · proposed size · mode · engine_version · config_hash · created_at.

### `risk_review` · `velocity.risk_review.v1`
decision_id · verdict (`APPROVED`, `SHRUNK`, `VETOED`) · approved size · limits checked with their values · halt state · created_at.

### `outcome` · `velocity.outcome.v1`
decision_id · horizon · return of the decision and of the controls ("buy at next open", "hold to horizon"), net of costs · measured_at. Written for NO TRADE too (DE-3).

## 4. Order and fill journal (append-only JSON Lines)

### `order_intent` · `velocity.intent.v1`
intent_id (never reused; IBKR `orderRef`) · decision_id · security_id · side · type (`LMT`, `MKT`, `STP`) · quantity · limit/stop price (decimal, quantized) · time in force · mode · account check result · created_at. Written **before** the broker call (ARCHITECTURE §5).

### `order_event` · `velocity.order_event.v1`
intent_id · broker_ref · state (the §5 order states, incl. `UNKNOWN`) · broker status text · at.

### `fill` · `velocity.fill.v1`
intent_id · exec_id (IBKR execution id; unique) · quantity · price · commission · currency · executed_at · known_at.

## 5. Snapshots and reconciliation (atomic JSON)
- `positions_snapshot`: as known to Velocity, with source and time.
- `reconciliation`: Velocity vs IBKR per security (quantity, open orders, stops), result `CLEAN` or `MISMATCH` with details. A mismatch stops new orders (RK, ARCHITECTURE §5).

## 6. Not in git
Bars, research files, the ledger, the journal and snapshots live on the iMac under the runtime folder (outside `~/Documents`, S18) and are backed up per ADR-001. Only these contracts and test fixtures are committed.
