# Runbook: the ledger will not open (S11-P07)

**When:** Velocity stops at start with `LedgerCorrupt` (or `LedgerRefused` when opening), and halts new orders. That is by design: the ledger is the record of intent, and Velocity never guesses about it.

**Who:** the operator, with Claude's help. Nothing here is automatic.

## Rules for every case

- **Never delete, edit or rename** `ledger.jsonl.head` or `ledger.jsonl.lock`, and never edit `ledger.jsonl` in place. Work on copies. The originals go into a dated backup folder first and stay there.
- **Use the absolute path** of the ledger in every command (for example `/Users/<name>/velocity-data/ledger/paper.jsonl`), never a relative one.
- **No new orders** until Velocity's start-up reconciliation with IBKR (S14) is CLEAN. IBKR is the truth for holdings (EX-1).
- **What the anchor cannot see** (Juno's S11-P07 review, must-fix 3): the anchor sits beside the log, so a folder restored or lost as a whole, log and `.head` together, opens without a complaint. Every restore in step 3 is such a case by design; that is why step 3 checks IBKR for the lost range.

## 1. Read the message

| Message | What happened | What to do |
|---|---|---|
| "the last line is torn" | a crash or power loss in the middle of a write | step 2 |
| "the hash chain breaks at line N" / "line N is not JSON" | the file was edited, or the disk damaged it | step 3 |
| "behind its anchor" | the log was cut off, emptied or deleted, or restored without its `.head` | step 3 |
| "no head anchor beside a non-empty log" | the `.head` was lost or deleted: handle it as lost lines. Only a log that **never** had an anchor goes to step 4 | step 3 (step 4 only for a log that never had one) |
| "`.head` is unreadable" | the anchor file was damaged | step 3, as for "behind its anchor" |
| "already open for writing" | another process holds the ledger | step 5 |
| "holds PAPER records, not LIVE" (or any two modes) | the run's `persistence.ledger_path` names another mode's ledger: a wrong setting, not damage. Each mode has its own ledger file (one file per mode) | fix `ledger_path` in that mode's settings file so it names the mode's own ledger (`config/<mode>.toml`), then start again. Never edit, rename, copy or merge a ledger to make it fit (Juno's S11-P07 review round 2, R2-5) |
| "its .lock was deleted or replaced while this writer held it" | someone deleted the `.lock` under a running writer; that writer stopped, and another may have opened | step 5, then open the ledger: it must open; if not, the message's row |

## 2. A torn last line

1. Stop Velocity. Copy `ledger.jsonl`, `ledger.jsonl.head` and the whole folder to a dated backup.
2. In IBKR (TWS, the Client Portal or the mobile app), check whether the order in the torn line reached IBKR. Its `orderRef` is the `intent_id`.
3. On a copy, remove only the torn last line. Put the copy and a copy of the `.head` in an empty folder and open it there (the step 4 command without `adopt=`); it must open. The corrected copy then replaces the original; the original stays in the dated backup.
4. Then reconcile: Velocity's start-up reconciliation with IBKR (S14) records what IBKR shows.

## 3. A broken chain, a log behind its anchor, a lost or unreadable anchor

1. Stop. Do not edit lines to make the hashes fit, and do not delete the `.head`.
2. Copy the damaged folder to a dated backup.
3. Find the newest good copy: the daily backup set (`scripts/velocity_backup.py status`, then `rehearse --set <name>`, which must say PASS; ADR-001, `BACKUP_AND_RESTORE.md`), or the copy of the previous day.
4. Restore it, log and `.head` together, in place of the damaged ones: `scripts/velocity_backup.py restore-ledger --mode <MODE> --set <name> --words "<why>"` on the iMac's terminal, with the service stopped (`BACKUP_AND_RESTORE.md`, S18-P05). It refuses a ledger that opens cleanly unless you add `--not-damaged` (a sound ledger is never rolled back by mistake), copies the damaged files aside first, writes `RESTORE.json` before it touches the ledger, writes the log before the `.head`, records the lost range it can still read, and never reads or writes the intent allocator's high-water mark: a restore never rolls the counter back with the ledger (Juno's S11-P07 review round 2, R2-3).
5. The restored copy is older than what was lost. Before any new order:
   1. **List the lost range.** The restored log's last `seq` against what the damaged files reached (the damaged `.head` names its `seq`; the damaged log, or any newer copy, may still hold readable lines). Write down every `order_intent` and `intent_id` in that range.
   2. **Check IBKR for each of them** by `orderRef`: today's orders in TWS or the Client Portal, and the Flex statements for earlier days (IBKR's API only sees today's orders, ARCHITECTURE §4.2). Also look for any Velocity `orderRef` IBKR shows that the restored ledger does not hold.
   3. **Move the intent allocator's high-water mark** past every intent id found in steps 1 and 2, so no `orderRef` is issued twice (ARCHITECTURE §5.1 rule 4).
   4. **No new orders until reconciliation is clean.** Any order IBKR knows that the ledger does not becomes an "unknown order" record, never a silent change.

## 4. Adopting a log that never had an anchor

Only a log that **never** had a head anchor is adopted. No production ledger is such a log: nothing wrote to a ledger before S11-P07, and every ledger since gets its anchor when it is created. A log that had an anchor and lost it is step 3, never this step.

Only when the chain opens (no torn line, no broken chain), and **every** record has been checked against IBKR, not only the last one:

```
.venv/bin/python -c "from velocity.ledger import Adoption, AppendLog; AppendLog.open('/ABSOLUTE/PATH/ledger.jsonl', adopt=Adoption(reason='<why>', operator_words='<the operator\'s own words>')).close()"
```

This writes a new `.head` for the log as it is now and appends a `ledger_adopted` record (the reason, the operator's words, and the `seq` and `hash` adopted), so the chain itself shows the adoption. It refuses a missing or empty log, a log that has its anchor, and a bare `adopt=True`.

## 5. Already open for writing

Another process holds the ledger: normally a second Velocity start, or a manual script. Find it with `lsof /ABSOLUTE/PATH/ledger.jsonl.lock` and stop it, then start again. Never delete the `.lock` to get in: two writers can then both append the same `intent_id` (Juno's S11-P07 review, should-fix 10).

## After any repair

- An adoption is recorded in the ledger itself (`ledger_adopted`). For every repair, also write a short note on the Trello card of the package in progress: what happened, the dated backup's folder, what was restored, the lost `seq` range, what IBKR showed for it, and what reconciliation found.
- Velocity then starts normally. New orders resume only after reconciliation is clean.
