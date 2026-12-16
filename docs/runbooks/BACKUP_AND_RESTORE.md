# Runbook: backups, the rehearsal restore, log rotation, and restoring (S18-P05)

**Status:** PROPOSED until Juno's check. Code: `velocity/runtime/backup.py`, `velocity/runtime/logrotate.py`, `scripts/velocity_backup.py`. Job: `ops/imac/com.velocity.housekeeping.plist` (installed by S18-P08). Decision record: ADR-001's change of 2026-12-16.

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
- **Where:** `~/velocity-backups` on the iMac's own disk by default, or a folder on an external drive (`--to /Volumes/<drive>/velocity-backups`). The command refuses a folder inside git, inside `~/Documents`, `~/Desktop`, `~/Downloads`, iCloud or `~/Library/CloudStorage` (no paid service, D6), and any folder that holds or lies in one of the folders above. A copy on the iMac's own disk protects against a damaged file or a mistake, not against losing the disk: an external drive does both.
- **How often:** every day at 18:15 on the iMac's clock (20:15 to 22:15 US/Eastern), after the decision window and 45 minutes before the research loads. If the iMac slept and the job runs late inside the window (07:00 to 20:00 US/Eastern, Monday to Friday), the stores are skipped that day so the engine is never blocked; the rest is still copied.
- **How many:** the newest 14 sets, and always the newest good copy of each part (a ledger that became damaged never costs its last good backup). Unchanged files are hard links to the previous set's, so 14 sets cost little more than one (not on exFAT drives, which have no hard links). Set files are read-only.
- **Disk:** a backup refuses to start if it would leave less than 5 GB free on its disk, since the ledger may share that disk.

## Reading what the job did

```
.venv/bin/python scripts/velocity_backup.py status                  # the sets, their parts, the newest complete one and its age
.venv/bin/python scripts/velocity_backup.py rehearse                # restore the newest set into a scratch folder and check it
.venv/bin/python scripts/velocity_backup.py rehearse --set 20261216T011500Z --scratch ~/velocity-rehearsal   # keep the restored copy
```

Each part's status:
- `OK`: copied and rehearsed;
- `ABSENT`: nothing to copy (no paper ledger before S17, for example);
- `BUSY`: a store a writer had open; it is never copied mid-write and comes at the next backup;
- `SKIPPED`: a store inside the decision window;
- `FAILED`: read the detail. **A ledger part that FAILED means the ledger itself is damaged**: follow `LEDGER_REPAIR.md`.

A set is "complete" when every part is OK or ABSENT. Exit codes: 0 done, 1 a part failed or a rehearsal found a problem, 2 refused, 3 incomplete. A `<time>.partial` folder is a set that never finished, and a hidden `.rehearsal-…` or `.restore-check-…` folder is a rehearsal's scratch left by a crash: look at them, then delete them by hand. Nothing else in the backup folder is ever deleted except sets the pruning rule above lets go.

**The rehearsal** copies each part into a scratch folder and reads it with Velocity's own readers: every file against its SHA-256, the ledger with `AppendLog.open` (the whole hash chain and the anchor) at the backed-up `seq`, each store with DuckDB read-only, the archive as the research provider reads it, the settings as TOML. Every backup is rehearsed before it counts. Run one by hand at least each month, and before any restore.

## Restoring the ledger (LEDGER_REPAIR.md step 3)

Only when `LEDGER_REPAIR.md` sends you here: a broken chain, a log behind its anchor, a lost or unreadable anchor.

1. **Stop the service:** `launchctl bootout gui/$(id -u)/com.velocity.paper`. The restore refuses while any Velocity process holds the runtime lock, or while anything holds the ledger.
2. **Pick the newest good set:** `status`, then `rehearse --set <name>`; it must say PASS.
3. **Restore**, on the iMac, in Terminal:
   ```
   ~/velocity-runtime/venv/bin/python ~/velocity-runtime/app/scripts/velocity_backup.py restore-ledger --mode PAPER --set <name> --words "<why, in your words>"
   ```
   It asks you to type the set's name again. It then:
   - copies the damaged log and `.head` to `~/velocity-backups/before-restore/<time>-<mode>/` (never deleted);
   - puts the set's log, then its `.head`, in their place (a power cut between the two leaves a ledger that refuses to open: run the restore again);
   - opens the restored ledger to check it;
   - writes `RESTORE.json` beside the damaged copies: your words (masked), the restored `seq`, what the damaged files still show after it (the damaged anchor's `seq`, the `order_intent` ids in readable lines), and the next steps.
4. **It never touches the intent allocator's high-water mark** (`~/velocity-runtime/allocator/<mode>.json`). The restored ledger is older than what was lost, and the hash chain cannot see that a whole folder went back (DATA_CONTRACTS §3); the mark, kept apart, still knows how far the ids went. Do not copy the set's `allocator/` file back, ever.
5. **Then, before any order** (`LEDGER_REPAIR.md` step 3.5):
   1. list the lost range from `RESTORE.json` (and any newer copy);
   2. check IBKR for every `order_intent` in it by `orderRef`, and look for any Velocity `orderRef` IBKR shows that the restored ledger lacks;
   3. move the allocator's high-water mark **forward** past every intent id found (S13-P08 builds the tool; until then, ask Claude and Juno);
   4. start the service; no new order until its start-up reconciliation with IBKR is CLEAN.
6. **The halt file is not restored with the ledger.** Check it: `scripts/velocity_kill.py --mode PAPER status` (`KILL_COMMAND.md`).
7. Write a note on the card of the package in progress: what happened, the set used, the lost range, what IBKR showed, what reconciliation found.

## Restoring the other parts (by hand)

Stop every job that writes the part first (the service, the research loads, the mirror), restore into a scratch folder with `rehearse --set <name> --scratch <folder>`, and copy from there. Never open a set's files in place.
- **A store:** copy `stores/<name>` (and its `.wal`, if there is one) over the damaged store. An older store only lacks recent rows; the next loads pull them again with new `known_at` times.
- **The archive:** copy the missing report files and `manifest.jsonl` back. Never edit `manifest.jsonl`: its `archived_at` times are Velocity's first-seen times.
- **The settings:** the copy's account ids are masked (`DU*****67`); the loader refuses them, so type the full ids again.
- **A halt file:** `KILL_COMMAND.md` step 4, never with the ledger.

## Log rotation

- **Which logs:** `~/velocity-runtime/logs/paper.log`, `rehearsal.log`, `research-load.log`, `housekeeping.log`, and the paper Gateway's `~/velocity-ibc/logs/paper-gateway.log`. Never the ledger: rotation refuses a log in the ledger's folder or the data folder, a link, or anything not named `*.log`.
- **How:** every day with the backup (or `scripts/velocity_backup.py rotate`), each log is copied to `<log>.<YYYY-MM-DD>` (UTC date) through `velocity.reporting.redact`, so the copies hold no account id or token, then cut to zero in place (launchd keeps writing to the same file). Copies older than 14 days are deleted.
- **Limits:** a line written in the instant between the copy and the cut is lost. If the output says "NUL bytes at its start", the log's writer does not append: tell Claude (S18-P08 checks this in its drill).
- **The live log is not masked** until it is rotated, so it stays on the iMac: mask any `DU…` id before a line goes into a note, a chat or the repo.
