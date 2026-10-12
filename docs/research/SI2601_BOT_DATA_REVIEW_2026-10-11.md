# SI2601 BOT DATA review (2026-10-11)

**Why this exists:** research `09_…` (2026-10-04) said Stock Bro keeps only the PDF. That was true of the newest script copy on the Mac (v5.10, Aug 28), but the operator has run a JSON companion since 2026-09-26. This page records what was checked in Google Drive and what it means for Velocity. It supersedes the "PDF only" statements in `09_…`.

## What exists (PROVEN, read through the Drive connector on 2026-10-11)

- **Folder:** `BOT DATA` (Drive ID `1IKJoUkXlxLYcq0RXKY885Knwk4QuxYjM`), inside "Stock Bro Research Reports" (`1pDUcXdubutif-5GhbYt3On3mLGXEa-uE`). Created 2026-09-26.
- **Contract:** `BOT_DATA_CONTRACT_v1.md`, status LOCKED, schema `stockbro.botdata.v1`, with addenda for S2601 v1.2 → v1.4.2 and S2602 v1.1. Key rules:
  - one PDF and one JSON from the same frozen analysis;
  - immutable files, with reruns linked by `supersedes_run_id`;
  - `null` for unknown values, never placeholders;
  - every file marked `reference_only: true` and `do_not_treat_as_direct_order: true`.
- **Schema and template:** `BOT_DATA_SCHEMA_v1.json` and `BOT_DATA_TEMPLATE_v1.json`.
- **Reports:** 16 S2601 JSON files for 11 tickers, from 2026-09-26 to 2026-10-08.

| Ticker | Runs (UTC dates) |
|---|---|
| TLX | 09-26, 09-30 |
| UMAC | 09-29 |
| ATLX | 09-30 (two runs) |
| PACB | 10-02, 10-05 (two runs) |
| RKV | 10-02, 10-04 |
| DFLI | 10-05 |
| ARRY | 10-07 |
| CODX | 10-07 |
| METX | 10-07 |
| ABUS | 10-07 |
| AIRO | 10-08 |

- No SF2601 or S2602 JSON files yet.

## What one report contains (AIRO, 2026-10-08, engine S2601 v1.4.2)

- **Identity:** ticker, exchange, ISIN and CUSIP. These are enough to find the IBKR contract.
- **Point in time:** `generated_at_utc`, `source_cutoff_utc`, price and price timestamp.
- **Scores:** Gem 62.85, verdict `WATCH`, risk, confidence, and the 11-factor breakdown with weights and rationales.
- **Technicals:** MA20/50/200, RSI, ATR, realized volatility, numeric support and resistance levels, Fibonacci levels, invalidation.
- **Forecasts:** 14-day, 6-month and >6-month bull/base/bear scenarios, each with a probability and a numeric target range. Probabilities sum to 100 in every horizon.
- **Tactical plan:** entries, targets (numeric prices), stop logic, sizing and a no-chase zone. **The entry zone and stop are text**, for example "Observational reset $5.72-$6.35".
- **Also:** catalysts with probability and timing, risks, sources (tiered, with URLs), and data-quality notes.

## What it means for Velocity

- **Contract (S06-P01):** Velocity adopts `stockbro.botdata.v1` as its research contract instead of the draft `09a_…schema.json`. INFERRED: this saves work and keeps one source of truth.
- **Evidence clock (S06-P03):** SI2601's structured track record began 2026-09-26, not at kickoff. Velocity mirrors each JSON into its own archive with a hash on arrival, because the files carry no embedded hash by design.
- **Comparing scores:** the engine version changed five times in two weeks (v1.2 → v1.4.2). Velocity compares scores only within one engine version and records the version as a study variable.
- **Reruns:** the same ticker sometimes has two runs on one day (ATLX, PACB). Velocity must pick the active run by `supersedes_run_id` or by latest timestamp. To be checked on ingest.

## Questions for the operator (posted on card D13)

1. Files after 2026-10-05 are named `BOT_DATA_<TICKER>_S2601_v1.4.2_<time>.json`. The contract's §4 pattern is `<TICKER>_S2601_BOTDATA_<time>.json`. Velocity reads both; is the new pattern the standard now?
2. Entry zone and stop are prose. Typed fields such as `entry_low`, `entry_high` and `stop_price`, in a future schema version per the contract's §12, would let the Orchestrator use them without parsing text.
3. AIRO's Gem score is 62.85 (two decimals). The contract's §§14 and 16 say it equals the one-decimal PDF headline. UNVERIFIED: the PDF was not opened, so this may be fine.

## Operator's answer (D13, Trello, 2026-10-11)

> "since codex is preparing these files i am not sure how we can standarize this. i would say feel free to use any format and gret creative on this but all reports are good and other improvements may be implemneted i will let codex know about this"

**What this means for Velocity's ingest (S06-P01). PROPOSED, following the operator's answer:** read BOT DATA as it comes, and never require a format change.
- Accept both file-name patterns, `<TICKER>_S2601_BOTDATA_<time>.json` and `BOT_DATA_<TICKER>_S2601_v<version>_<time>.json`, and identify a file by its content (`run_id`, ticker, `generated_at_utc`), not by its name.
- Parse numeric levels out of the text fields (entry zone, stop). Keep the original wording next to the parsed numbers, and mark a level UNVERIFIED when parsing is ambiguous.
- Keep scores exactly as given, with any number of decimals. Compare scores only within one engine version.
- When Codex adds typed fields such as `entry_low`, `entry_high` or `stop_price` in a later schema version, use them first and fall back to parsing.

- **Scores (operator decision, D14, 2026-10-12):** every score is converted to out of 10 (S2601 and S2602 ÷ 10). The original value and scale are kept next to it.
