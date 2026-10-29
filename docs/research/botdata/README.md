# BOT DATA run history (S06-P04, 2026-10-12)

**Files:**
- `DRIVE_MANIFEST_2026-10-12.json`: every run file in the BOT DATA Drive folder, with its Drive ID, creation time and size. It was listed read-only through the Drive connector.
  - No script made it, and it does not record the query or the listing time in UTC. The template and schema files were left out by hand. ARRY's time is the only one without milliseconds (INFERRED: the listing was retyped or reformatted, not saved as received). This file stays as it is.
  - The next listing is a new dated manifest, saved as received with its query and UTC time, and with each file's checksum and `modifiedTime` (S06-P09).
- `RUN_HISTORY_2026-10-12_REBUILT_2026-10-29.csv`: one row per run of that listing, built with the review fixes (Juno's S06-P04 review). `RUN_HISTORY_2026-10-12.csv` is the first build, kept as it was: its `known_at` is cut to the second, so 15 of 16 times are up to 0.945 s early; do not read it as input.
  - `known_at` is the Drive creation time: when the file reached Drive, the earliest proof that the report existed. Velocity's own copy comes later, through the mirror (`archived_at`).
  - Columns `sha256`, `contract` (ok or rejected) and `errors` are empty unless the files were read (`--reports`, below). `known_from` is `velocity_seen` for a file that is not the bytes Drive listed: it counts from the mirror's first-seen record and is flagged `DRIVE_MISMATCH`.
  - Rebuild it with `python scripts/botdata_history.py docs/research/botdata/DRIVE_MANIFEST_2026-10-12.json --out docs/research/botdata/RUN_HISTORY_2026-10-12_REBUILT_2026-10-29.csv`. On the Mac, add `--reports ~/velocity-data/botdata/archive` to read the archived files the way a replay does; write that table to a new dated file. The script prints `listed = runs + excluded`, with each excluded entry's reason. A listed file that is in the archive but gets no time from the provider (not the listed bytes and no first-seen record, or unreadable) is excluded as NOT_DATED, never given the Drive time.
  - Against the first build, `known_at` keeps its milliseconds and the three content columns are new. Reruns, delays and flags are the same.

**Rules for using it** (Juno's S06-P04 review):
- **One point-in-time path.** Replays read research only through `FileResearchProvider` (`ResearchView` in the engine), with `published=history.published(history.load_manifest(<manifest>))`. `history.known_by` lists the files published by a time, not the runs a decision may use: it includes superseded reruns, rejected files and clock errors.
- **A Drive time belongs to the bytes Drive listed, not to the name.** `history.published` refuses a name listed twice and a time without a zone. The provider applies a Drive time only to a file of the listed size; a file changed under the same name counts from the mirror's record, which is later. So does an archived copy renamed `<name>__<sha8>.json`, even when it holds the listed bytes. Today only the size is checked, so other bytes of exactly the same size would still get the Drive time; the checksum check comes with the next listing (S06-P09).
  - Drive keeps a file's `createdTime` when the file gets a new version, and a listing shows the newest version's size. A file corrected in place after its upload would therefore get its first upload's time. The 10-12 listing has no `modifiedTime` to catch this; S06-P09 adds it.
  - Assumed, UNVERIFIED: each of the 16 files was created directly in BOT DATA and never corrected in place. A file created elsewhere and moved in keeps its `createdTime` too. The operator or Drive's activity history can confirm it.
  - UNVERIFIED: whether the uploading app can set Drive's `createdTime`. If it can, the time is the uploader's word, not a receipt from Drive.
- **A run feeds the first close at or after its `known_at`, never the close before it** (`history.first_decision(known_at, calendar, generated_at)`; with the run's generated time when known, since the provider also waits for it); the trade is at the next session's open. That is the engine's own timing: it decides at each close. A run that reached Drive during a session feeds that day's close; one that came after the close, overnight or at a weekend feeds the next session's close. S08-P01 §4 took the last close before each upload instead, so it bought before 4 of the 16 runs existed (must-fix 2; its re-run is S06-P09's task O1).
- **One clock-error rule.** CLOCK_ERROR is the provider's BAD_TIME rule (`botdata.clock_error`): a report generated more than `CLOCK_TOLERANCE_MINUTES` (5) after it was known.

**What it shows** (PROVEN from the manifest):
- **Runs:** 16 runs for 11 tickers, uploaded from 2026-09-26 to 2026-10-08 UTC (10-07 in New York). All are S2601. There are no SI2601-weekly, SF2601 or S2602 JSON files yet.
- **Upload delay:** usually 0–11 minutes after the run's own timestamp. One exception is DFLI on 2026-10-05, uploaded 80 minutes later (flagged SLOW_PUBLISH).
- **Same-day reruns** (New York dates, in generation order): ATLX (2026-09-30) and PACB (2026-10-04 in New York, 10-05 UTC). The later run is active unless `supersedes_run_id` says otherwise (ADR-010). Since 2026-10-29 a link counts only towards an older run, so it can no longer make the earlier run active (ADR-010 amendment, S06-P11).
- **Clock errors:** none. No file reached Drive before its own timestamp.
- **Weeks without a run:** 2026-W42, the week of the listing. The listing ends on 2026-10-12, so it shows nothing about later weeks; the script counts up to today.

**Gaps:**
- **The table is still built from the Drive listing alone.** The 16 files have been on disk since S06-P03, archived with their SHA-256s (`VALIDATION_2026-10-12.md`). But nothing yet ties the 16 Drive times to those 16 hashes, and the generated time comes from the file name.
  - A local `--reports` run fills in each file's own clock, hash and contract result.
  - S06-P09 matches every Drive entry to one archived SHA-256 by name, size and checksum, adds `modifiedTime`, and keys `published` by SHA-256.
- **A replay over the real archive is not safe until S06-P09 is done.** The replay is built and tested on fixture files: each run is invisible before its Drive time, and other bytes under a listed name count from the mirror's record. S11-P03 counts no replay result that uses SI2601 research until then (its task).
- The weekly SI2601 tabs in the workbook (7 runs, 2026-08-26 to 10-04) are older than BOT DATA and are not in this table. They are covered by `docs/research/SI2601_ARCHIVE_AUDIT.md`.
- Every run so far was chosen by the operator (RI-5), so it is not a random sample of the market.
