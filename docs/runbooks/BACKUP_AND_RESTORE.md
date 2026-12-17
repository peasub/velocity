# Runbook: backups, the rehearsal restore, log rotation, and restoring (S18-P05)

**Status:** PROPOSED until Juno's check; Juno's round 1 fixes added 2026-12-16, round 2 P3 fixes, round 3's R3-P3-1 and R3-P3-2, round 4's R4-P3-1 to R4-P3-3, and its diff check's R4D-P3-1 to R4D-P3-3 2026-12-17 (below, "Fixes after review"). Code: `velocity/runtime/backup.py`, `velocity/runtime/logrotate.py`, `scripts/velocity_backup.py`. Job: `ops/imac/com.velocity.housekeeping.plist` (installed by S18-P08). Decision record: ADR-001's change of 2026-12-16.

**Who:** the job runs by itself every day. `status`, `rehearse`, `backup` and `rotate` may be run by anyone, Claude included. **A restore is the operator's own step, on a terminal, never automatic**: nothing in Velocity calls it, and the command refuses when stdin is not a terminal.

## What is backed up, where, how often

| Part | From | In the set | Restored by |
|---|---|---|---|
| Each connected mode's ledger, log and `.head` together | `~/velocity-data/ledger/<mode>` (`persistence.ledger_path`) | `ledger/<mode>`, `ledger/<mode>.head`, cut at the anchor | the operator: `restore-ledger` (below), then IBKR reconciliation |
| The stores | `~/velocity-data/bars.duckdb`, `broad.duckdb`, `fundamentals.duckdb` | `stores/` | the operator, by hand, with every job stopped (below) |
| The research archive | `~/velocity-data/botdata/archive` | `archive/` (`manifest.jsonl` first) | the operator, by hand, with the mirror stopped |
| The machine-local settings | `~/velocity-data/settings.toml` | `settings/settings.toml`, **account ids masked** | the operator, by hand: type the account ids again |
| The halt files | `~/velocity-data/halts/<mode>.json` | `halts/` | never by this tool: `KILL_COMMAND.md` step 4, one mode's file only |
| The intent allocator's high-water marks | `~/velocity-runtime/allocator/<mode>.json` | `allocator/`, kept apart | **never**: the mark only moves forward |

- **Never in a set:** secrets (they stay in the Keychain), the code, the venv, the logs, the locks, the restart records, the alert outbox.
- **Where:** `~/velocity-backups` on the iMac's own disk by default, or a folder on an external drive (`--to /Volumes/<drive>/velocity-backups`). The command refuses a folder inside git, inside `~/Documents`, `~/Desktop`, `~/Downloads`, iCloud or `~/Library/CloudStorage` (no paid service, D6), any folder that holds or lies in one of the folders above or the runtime folder `~/velocity-runtime`, and a `/Volumes/<drive>` that is not mounted (the set would land on the iMac's own disk under the drive's name). A copy on the iMac's own disk protects against a damaged file or a mistake, not against losing the disk: an external drive does both.
- **How often:** every day at 18:15 on the iMac's clock (20:15 to 22:15 US/Eastern), after the decision window and 45 minutes before the research loads. If the iMac slept and the job runs late inside the window (07:00 to 20:00 US/Eastern, Monday to Friday), the stores are skipped that day so the engine is never blocked; the rest is still copied.
- **How many:** the newest 14 sets, and always the newest good copy of each part (a ledger that became damaged never costs its last good backup). Unchanged files are hard links to the previous set's, so 14 sets cost little more than one (not on exFAT drives, which have no hard links). The copies in a set are read-only; `MANIFEST.json` is yours alone (0600). Opening a set in Finder leaves a `.DS_Store` there: it is ignored, never restored.
- **Disk:** a backup refuses to start if it would leave less than 5 GB free on its disk, since the ledger may share that disk.

## Reading what the job did

```
.venv/bin/python scripts/velocity_backup.py status                  # the sets, their parts, the newest complete one and its age, scratch left behind
.venv/bin/python scripts/velocity_backup.py rehearse                # restore the newest set into a scratch folder and check it
.venv/bin/python scripts/velocity_backup.py rehearse --set 20261216T011500Z --scratch ~/velocity-rehearsal   # keep the restored copy
```

`--scratch` keeps the restored copy in `<scratch>/rehearsal-<set>/`. It must be a new or empty folder apart from the live folders: never `~/velocity-data` or anything in it (the ledger's folder, `halts/`), never `~/velocity-runtime` or anything in it (`allocator/`), never the backup folder, never a folder that holds one of them (your home folder), never in git. A rehearsal lays its copy out under the live names, so restored into a live folder it would put an older ledger, halt file or high-water mark back outside the operator's restore; the command refuses, and writes nothing.

Each part's status:
- `OK`: copied and rehearsed;
- `ABSENT`: nothing to copy (no paper ledger before S17, for example);
- `BUSY`: a store a writer had open; it is never copied mid-write and comes at the next backup;
- `SKIPPED`: a store inside the decision window;
- `FAILED`: read the detail. **A ledger part that FAILED means the ledger itself is damaged**: follow `LEDGER_REPAIR.md`.

A set is "complete" when every part is OK or ABSENT. Exit codes: 0 done, 1 a part failed or a rehearsal found a problem, 2 refused, 3 incomplete. A `<time>.partial` folder is a set that never finished, and a hidden `.rehearsal-…` or `.restore-check-…` folder is a rehearsal's scratch left by a crash, or by a restore's check whose folder could not be removed (it may hold a copy of the ledger; `status` lists them under `scratch_left_by_a_crash`, and also one in use while a backup, rehearsal or restore runs): when none runs, look at them, then delete them by hand. Nothing else in the backup folder is ever deleted except sets the pruning rule above lets go.

**The rehearsal** copies each part into a scratch folder and reads it with Velocity's own readers: every file against its SHA-256, the ledger with `AppendLog.open` (the whole hash chain and the anchor) at the backed-up `seq`, each store with DuckDB read-only, the archive as the research provider reads it, the settings as TOML. Every backup is rehearsed before it counts. Run one by hand at least each month, and before any restore.

## Restoring the ledger (LEDGER_REPAIR.md step 3)

Only when `LEDGER_REPAIR.md` sends you here: a broken chain, a log behind its anchor, a lost or unreadable anchor. The command checks this itself: it copies the ledger aside and opens the copy as a start would, and **refuses a ledger that opens cleanly** ("not damaged"), so a wrong `--mode` or a restore "to be safe" never rolls a sound ledger back. Only if a sound ledger must be replaced anyway (a whole folder was put back by hand or by Time Machine, or Velocity began a new, empty ledger after the data folder was lost) add `--not-damaged`; `RESTORE.json` records it.

1. **Stop the service:** `launchctl bootout gui/$(id -u)/com.velocity.paper`. The restore refuses while any Velocity process holds the runtime lock, or while anything holds the ledger.
2. **Pick the newest good set:** `status`, then `rehearse --set <name>`; it must say PASS.
3. **Restore**, on the iMac, in Terminal:
   ```
   ~/velocity-runtime/venv/bin/python ~/velocity-runtime/app/scripts/velocity_backup.py restore-ledger --mode PAPER --set <name> --words "<why, in your words>"
   ```
   It asks you to type the set's name again. It then:
   - copies the damaged log and `.head` to `~/velocity-backups/before-restore/<time>-<mode>/` (never deleted);
   - writes `RESTORE.json` beside them, with `"state": "started"`: your words (masked), the restored `seq`, what the damaged files still show (the damaged anchor's `seq`; the first `seq` at or below the restored one whose line differs, if the damaged log is another history; the `order_intent` ids in readable lines after the restored `seq`), whether the ledger was damaged, and the next steps;
   - puts the set's log, then its `.head`, in their place (a power cut between the two leaves a ledger that refuses to open, and `RESTORE.json` still says `started`: run the restore again; the lost range is in that first `RESTORE.json`, since the second one sees the half-restored files);
   - opens the restored ledger to check it, and sets `RESTORE.json`'s state to `done`, or to `incomplete` with the problem ("NOT COMPLETE" on the terminal: no orders; ask Claude and Juno).
4. **It never touches the intent allocator's high-water mark** (`~/velocity-runtime/allocator/<mode>.json`). The restored ledger is older than what was lost, and the hash chain cannot see that a whole folder went back (DATA_CONTRACTS §3); the mark, kept apart, still knows how far the ids went. Do not copy the set's `allocator/` file back, ever.
5. **Then, before any order** (`LEDGER_REPAIR.md` step 3.5):
   1. list the lost range from `RESTORE.json` (and any newer copy);
   2. check IBKR for every `order_intent` in it by `orderRef`, and look for any Velocity `orderRef` IBKR shows that the restored ledger lacks;
   3. move the allocator's high-water mark **forward** past every intent id found (S13-P08 builds the tool; until then, ask Claude and Juno);
   4. start the service; no new order until its start-up reconciliation with IBKR is CLEAN.
6. **The halt file is not restored with the ledger.** Check it: `scripts/velocity_kill.py --mode PAPER status` (`KILL_COMMAND.md`).
7. Write a note on the card of the package in progress: what happened, the set used, the lost range, what IBKR showed, what reconciliation found.

## Restoring the other parts (by hand)

Stop every job that writes the part first (the service, the research loads, the mirror), restore into a scratch folder with `rehearse --set <name> --scratch <folder>` (a folder apart from the live ones, above), and copy the one part you need from `<folder>/rehearsal-<name>/`. Never open a set's files in place, and never copy `ledger/` or `allocator/` from there: the ledger comes back only through `restore-ledger`, the allocator never.
- **A store:** copy `stores/<name>` (and its `.wal`, if there is one) over the damaged store. An older store only lacks recent rows; the next loads pull them again with new `known_at` times.
- **The archive:** copy the missing report files and `manifest.jsonl` back. Never edit `manifest.jsonl`: its `archived_at` times are Velocity's first-seen times.
- **The settings:** the copy's account ids are masked (`DU*****67`); the loader refuses them, so type the full ids again.
- **A halt file:** `KILL_COMMAND.md` step 4, never with the ledger.

## Log rotation

- **Which logs:** `~/velocity-runtime/logs/paper.log`, `rehearsal.log`, `research-load.log`, `housekeeping.log`, and the paper Gateway's `~/velocity-ibc/logs/paper-gateway.log`. Never the ledger: rotation refuses a log in the ledger's folder or the data folder, a link, a file with a second name (a hard link), or anything not named `*.log`. A log that cannot be rotated says `FAILED` with its reason (exit 1); the others are still rotated.
- **How:** every day with the backup (or `scripts/velocity_backup.py rotate`), each log is copied to `<log>.<YYYY-MM-DD>` (UTC date) through `velocity.reporting.redact`, so the copies hold no account id or token, then cut to zero in place (launchd keeps writing to the same file). Copies older than 14 days are deleted.
- **Limits:** a line written in the instant between the copy and the cut is lost. If the output says "NUL bytes at its start", the log's writer does not append: tell Claude (S18-P08 checks this in its drill).
- **The live log is not masked** until it is rotated, so it stays on the iMac: mask any `DU…` id before a line goes into a note, a chat or the repo.

## Fixes after review (2026-12-16, Juno's round 1)

Finch, on `wip/S18-P05` (`docs/reviews/S18-P05_JUNO_REVIEW_2026-12-16.md`):
- P1-1: `rehearse --scratch` refuses a live folder, the backup folder or a folder holding one, and keeps its copy under `rehearsal-<set>/`.
- P2-1: set names print as they are, not `[token]`; the text around them still passes `redact`.
- P2-2: the restore refuses a ledger that opens cleanly unless `--not-damaged`.
- P2-3: Finder files are ignored; a ledger's restore lists only the ledger's folder.
- P2-4: rotation refuses a log with a second name.
- P3s: `RESTORE.json` is written before the ledger is touched (`started`, then `done` or `incomplete`); disk errors print through `redact` with exit 1; the destination stays out of the runtime folder and off an unmounted drive; a manifest path outside its part's folder is refused; `RESTORE.json` records a damaged log's other history; one log's failure stops no other.

## Fixes after review (2026-12-17, Juno's round 2)

Kai, on `wip/S18-P05`:
- R2-P3-1: a ledger line that is JSON but not an object, or nested too deeply, is damage: `restore-ledger` repairs it without `--not-damaged`, and the daily backup marks only the ledger `FAILED` and still copies the rest. If the restore's check of the current ledger fails for a reason that shows no damage (out of memory, a defect), the ledger's state is unknown: refused unless you add `--not-damaged`, which is recorded. Any other error prints through `redact` with exit 1, never a traceback. The ledger's own reader still raises a plain Python error for such a line, not `LedgerCorrupt` (`velocity/ledger/log.py`, `_verify`): that fix is the ledger owner's.
- R2-P3-2: a set's name inside a labelled value (`token=…`) stays hidden with the value.
- R2-P3-3: tests for rotation's exit 1 (`rotate` and `daily`), a PAPER restore from a set holding both ledgers, an unknown dotfile, an old copy that cannot be deleted, a non-empty scratch folder, and this machine's own folders as a destination.
- R2-P3-4: the folder guards (scratch, destination, the restore's allocator check, rotation) compare names without case, as the iMac's disk does: `~/Velocity-Runtime` is `~/velocity-runtime`.

## Fixes after review (2026-12-17, Juno's round 3)

Kai, on `wip/S18-P05`:
- R3-P3-1: the restore's check reads the current ledger first; a read error there is still damage, unless it is the restore's own (no file descriptor or memory left). A disk error while it writes and opens its work copy next to the backups (a full drive, no file descriptor left) says nothing about the ledger. In those cases the state is unknown, and the restore refuses unless you add `--not-damaged`. Free space on the backup drive, or close other programs, and run it again. One case remains: if the work copy's `.head` cannot be read, the ledger's own reader reports it as an unreadable anchor, which counts as damage (`velocity/ledger/log.py`, the ledger owner's).
- R3-P3-2: a test pins a `.head` nested too deeply to read: the restore completes, writes `RESTORE.json` and repairs the ledger.

## Fixes after review (2026-12-17, Juno's round 4)

Kai, on `main`:
- R4-P3-1: a lock that fails in the check's work folder on the backup drive (a passing `ENOLCK` or `EIO`, or a lock file that cannot be read) says nothing about the ledger: its state is unknown, and the restore refuses unless you add `--not-damaged`. Before, it counted as damage and replaced a sound ledger. Two cases still count as damage, both inside the ledger's own reader as it opens the work copy (`velocity/ledger/log.py`, the ledger owner's): the copy's `.head` cannot be read, or the caught-up anchor it writes for the copy is cut short. Both are disk errors on the backup drive, not the ledger's. If you suspect one (the backup drive reports errors), check the drive before you restore.
- R4-P3-2: when no file descriptor is left, the restore now shows its refusal ("it could not be checked (OSError: [Errno 24] …)"), not "NOT COMPLETE". Its check may then leave a `.restore-check-…` folder beside the sets, holding a copy of the ledger: delete it by hand. Close other programs and run the restore again.
- R4-P3-3: tests for `ENFILE` and `ENOMEM` while the live files are read.

## Fixes after review (2026-12-17, Juno's round-4 diff check)

Kai, on `main` (`docs/reviews/S18-P05_R4_DIFFCHECK_2026-12-17.md`):
- R4D-P3-1: the restore's first check, which copies the set's ledger into a hidden folder beside the sets to read its mode, now refuses on any error there (a full backup drive, no file descriptor left, a lock that fails): "the set's ledger could not be checked in the backup folder (…); nothing was changed", exit 2. Before, a full drive printed "NOT COMPLETE", though nothing had changed. A folder it cannot remove no longer stops the restore. Free space on the backup drive, or close other programs, and run it again.
- R4D-P3-2: "the set's ledger is not a PAPER ledger" now appears only when the set holds another mode's records, and it names that mode. A lock error in that folder used to show this message and send you to stop a writer of the live ledger.
- R4D-P3-3: `status` lists hidden `.rehearsal-…` and `.restore-check-…` folders under `scratch_left_by_a_crash`.
