# Runbook: the ledger will not open (S11-P07)

**When:** Velocity stops at start with `LedgerCorrupt`, and halts new orders. That is by design: the ledger is the record of intent, and Velocity never guesses about it.

**Who:** the operator, with Claude's help. Nothing here is automatic.

## 1. Read the message

| Message | What happened | What to do |
|---|---|---|
| "the last line is torn" | a crash or power loss in the middle of a write | step 2 |
| "the hash chain breaks at line N" / "line N is not JSON" | the file was edited, or the disk damaged it | step 3 |
| "behind its anchor" | the file was cut off, emptied, or restored from an older copy | step 3 |
| "no head anchor beside a non-empty log" | the `.head` file is missing (an old ledger, or a copy without it) | step 4 |

## 2. A torn last line

1. Stop Velocity. Keep the file: copy `ledger.jsonl`, `ledger.jsonl.head` and the folder to a dated backup.
2. In IBKR (TWS, the Client Portal or the mobile app), check whether the order in the torn line reached IBKR. Its `orderRef` is the `intent_id`.
3. Remove only the torn last line, using a copy of the file, never the original in place. Then reconcile: Velocity's start-up reconciliation with IBKR (S14) records what IBKR shows.

## 3. A broken chain, or a file behind its anchor

1. Stop. Do not edit lines to make the hashes fit.
2. Find the newest good copy: the backup (ADR-001), or the copy of the previous day.
3. Restore it, with its `.head` file. Then run start-up reconciliation against IBKR, which is the truth for holdings (EX-1). Any order IBKR knows that the ledger does not becomes an "unknown order" record, never a silent change.

## 4. Adopting a log without an anchor

Only when the file itself is verified good (the chain opens, and the last record matches what IBKR shows):

```
.venv/bin/python -c "from velocity.ledger import AppendLog; AppendLog.open('PATH', adopt=True).close()"
```

This writes a new `.head` anchor for the file as it is now.

## After any repair

- Write a short note on the Trello card of the package in progress: what happened, what was restored, and what reconciliation found.
- Velocity then starts normally. New orders resume only after reconciliation is clean.
