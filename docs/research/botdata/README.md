# BOT DATA run history (S06-P04, 2026-10-12)

**Files:**
- `DRIVE_MANIFEST_2026-10-12.json`: every run file in the BOT DATA Drive folder, with its Drive creation time. It was listed read-only through the Drive connector.
- `RUN_HISTORY_2026-10-12.csv`: one row per run.
  - `known_at` is the Drive creation time: the earliest moment Velocity could have had the report. Backtests use only runs with `known_at` at or before the decision (`velocity/research/history.py`).
  - **A run feeds the first close at or after its `known_at`, never the close before it** (`history.first_decision(known_at, calendar)`); the trade is at the next session's open. That is the engine's own timing: it decides at each close. A run that reached Drive during a session feeds that day's close; one that came after the close, overnight or at a weekend feeds the next session's close. S08-P01 §4 took the last close before each upload instead, so it bought before 4 of the 16 runs existed (Juno's S06-P04 review, must-fix 2; its re-run is S06-P09's task O1).
  - Rebuild it with `python scripts/botdata_history.py docs/research/botdata/DRIVE_MANIFEST_2026-10-12.json --out docs/research/botdata/RUN_HISTORY_2026-10-12.csv`.

**What it shows** (PROVEN from the manifest):
- **Runs:** 16 runs for 11 tickers, from 2026-09-26 to 2026-10-08. All are S2601. There are no SI2601-weekly, SF2601 or S2602 JSON files yet.
- **Upload delay:** usually 0–11 minutes after the run's own timestamp. One exception is DFLI on 2026-10-05, uploaded 80 minutes later (flagged SLOW_PUBLISH).
- **Same-day reruns:** ATLX (2026-09-30) and PACB (2026-10-05). The later run is active unless `supersedes_run_id` says otherwise (ADR-010).
- **Clock errors:** none. No file reached Drive before its own timestamp.
- **Weeks without a run:** 2026-W42 so far, the current week.

**Gaps:**
- The reports' own clocks (`generated_at_utc`, `source_cutoff_utc`) and hashes are read once the files are copied to disk (S06-P03). Until then, the generated time comes from the file name.
- The weekly SI2601 tabs in the workbook (7 runs, 2026-08-26 to 10-04) are older than BOT DATA and are not in this table. They are covered by `docs/research/SI2601_ARCHIVE_AUDIT.md`.
- Every run so far was chosen by the operator (RI-5), so it is not a random sample of the market.
