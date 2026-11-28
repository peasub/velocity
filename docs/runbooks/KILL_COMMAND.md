# Runbook: the operator's kill command, and what to do when it says NOT recorded (S14-P09)

**Status:** PROPOSED (Kai, 2026-11-28), until Juno's check. Rowan owns the runbook; this is its first draft, written with the tool.

**When:**
- you want Velocity to stop new entries, cancel its pending entries, sell part of one position, or get flat;
- the tool printed **NOT recorded**;
- `status` printed **PROBLEM**, or Velocity alerted "the halt state cannot be read or kept".

**Who:** the operator. Claude may run `status` for you; a kill or a release is recorded only in your own words.

**What the tool does and does not do.** `scripts/velocity_kill.py` writes your command into the mode's halt file. It never connects to IBKR, and never places, changes or cancels an order. The engine reads the file at its next check and acts through risk: it cancels working entries, and for FLATTEN sells at the next open. Protective stops keep resting at IBKR whatever you send (RK-4).

## Rules for every case

- **Never delete the halt file.** Deleting it erases every halt, the account's peak (from which the total loss halt counts) and every release, and Velocity would start again as if nothing had happened (Juno's S12-P05 review P3-4).
- **Never edit it by hand.** A release written by hand is one of the problems below.
- **Run the tool on the machine the engine runs on.** The file is local: `~/velocity-data/halts/paper.json`, `live_read_only.json` or `live.json` (`velocity.ledger.halt_file.halt_path`). A kill written on another computer does nothing. When the tool says the file "is new", check the machine and the mode.
- **Always name the mode** (`--mode PAPER`, `LIVE_READ_ONLY` or `LIVE`). There is no default.

## 1. Send a command

```
.venv/bin/python scripts/velocity_kill.py --mode LIVE status
.venv/bin/python scripts/velocity_kill.py --mode LIVE kill FLATTEN --words "flatten everything, I want out"
.venv/bin/python scripts/velocity_kill.py --mode LIVE kill STOP_ENTRIES --words "no new trades this week"
.venv/bin/python scripts/velocity_kill.py --mode LIVE kill FLATTEN --security NASDAQ:AAPL --words "sell AAPL"
.venv/bin/python scripts/velocity_kill.py --mode LIVE release OPERATOR_KILL-2026-11-27-4 --words "resume trading"
```

| Policy | What the engine does at its next check |
|---|---|
| `STOP_ENTRIES` | no new entries, in the whole account or the one stock named |
| `CANCEL_PENDING_ENTRIES` | that, and its working entry orders are cancelled (never a stop) |
| `REDUCE` (needs `--security` and `--quantity`) | sells that many shares of that stock once, at the next open |
| `FLATTEN` | no entries, working entries cancelled, any resting exit that is not market-on-open cancelled, and every share in scope sold at the next open, at each close until flat |

- `release` ends a kill or a total loss halt from the next decision session. Until then the halt still binds. A daily loss halt is never released: it ends by itself after its session.
- `status` lists what binds now, with each halt's id for `release`.

The tool prints one of three answers:

| It prints | Exit | Meaning | What to do |
|---|---|---|---|
| `recorded: …` | 0 | a fresh read of the file shows your command (also after a `note: the write reported an error`: the file was written anyway) | nothing. If it also prints `warning: the halt file has a problem`, your command is in the file and binds, but every entry waits until the file is repaired: step 4 |
| `NOT recorded: the halt file cannot be read whole …` | 1 | the file is damaged, so your command could not be checked against it | for a kill, step 2; for a release, step 3 |
| `NOT recorded: … kill command …` | 1 | the file did not keep your kill | step 2 |
| `NOT recorded: … release …` | 1 | the file did not keep your release | step 3 |
| `NOT recorded: refused, nothing was written (…)` | 2 | the command itself was refused, for example a daily halt cannot be released, a REDUCE needs its stock, or the halt id is wrong | read the reason, run `status`, and send the corrected command |

## 2. A kill that is NOT recorded

The engine does not see your command. Act at IBKR yourself:

1. **Stop the engine** on the iMac, so it sends nothing more.
2. **Act in TWS by hand** (or the Client Portal, or the mobile app): cancel Velocity's working entry orders, and for FLATTEN sell the positions you want out of. Leave each position's protective stop resting until you sell that position.
3. **Repair the halt file** (step 4).
4. Start the engine again only after the repair. Its start-up reconciliation with IBKR must be CLEAN before any new entry (S14); a sale you made by hand shows there as a sale Velocity did not make.

## 3. A release that is NOT recorded

Nothing loosened: the halt still binds, so entries stay blocked. That is safe. The tool has also forgotten the release, so it is never written later behind your back (Juno's S12-P05 round 3, R3-P3-3).

1. Repair the halt file (step 4).
2. Run `status`. Release again only when it shows no PROBLEM.

## 4. Repair the halt file

| `status` or the alert says | What happened |
|---|---|
| "cannot be read" | the file is damaged (invalid JSON, a cut-off write, a symlink) |
| "holds a release the table does not allow" | a hand edit or an older tool wrote a release the rules refuse: for example a daily halt released, a total halt released by someone other than you, a release dated before the session it was written in, or one at a time the calendar cannot place |
| "lost or changed N of its records" | records the engine had seen were removed or changed (a mark made to look better included) |
| "backdated releases" | a release written after the newest close that ends before it |
| "did not keep it" with "LockBusy", "OSError" or "not written" | the write failed (a busy lock, a full disk, a failed sync), and the file may be fine. Run `status`; if it shows no PROBLEM, send the command again |

While any of these lasts, **every entry waits** (`HALT_STATE_UNREADABLE`); exits and stops do not. A read keeps every record except a refused or backdated release, so a FLATTEN already in the file still sells (Juno's S12-P05 round 3, R3-P3-1).

Steps:
1. **Stop the engine.** A running engine remembers records the file lost and keeps blocking entries, so it must start again after the repair.
2. **Copy the halt folder** (`~/velocity-data/halts/`, the `.lock` files included) to a dated backup folder. The damaged file stays there as evidence.
3. **Restore the last good copy** of the mode's file from your backup (Time Machine, or a copy you made), into `~/velocity-data/halts/`. Never delete the file to "start fresh".
4. **Run `status`.** It must show no PROBLEM.
5. **Send again every kill and release you gave after that copy was made.** The restored file does not have them. The hash-chained ledger does not hold the halt history yet (Juno's S12-P05 review P3-4, a follow-up of S14-P09), so check your own records and Velocity's alerts.
6. Start the engine. A close the restored copy lacks makes the next close a daily halt (a gap is unknown, so fail closed), which costs one session's entries.

If no good copy exists, keep the engine stopped and ask Claude and Juno before anything else. Nothing here is a reason to trade by hand beyond section 2.

## Not built yet

- A ledger record for each halt and release (Juno's S12-P05 review P3-4): until it exists, a restored older copy loses the halts and releases after it, and step 4.5 is how they come back.
- S13's `cancel()` must send nothing for an order already `CANCEL_PENDING`, and its reader must list such an order until IBKR confirms the cancel (Juno's S12-P05 round 3 and review P3-8). Until S13's executor and the engine's PAPER and LIVE wiring exist, nothing outside the tests reads the halt file.
