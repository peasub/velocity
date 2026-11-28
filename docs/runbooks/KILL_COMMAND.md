# Runbook: the operator's kill command, and what to do when it says NOT recorded (S14-P09)

**Status:** PROPOSED, until Juno's check. Kai wrote the first draft with the tool (2026-11-28). Rowan owns the runbook and revised it for Juno's S14-P09 review, P2-1 and P2-3 (2026-11-28).

**When:**
- you want Velocity to stop new entries, cancel its pending entries, sell part of one position, or get flat;
- the tool printed **NOT recorded**;
- `status` printed **PROBLEM**, or Velocity alerted "the halt state cannot be read or kept".

**Who:** the operator. Claude may run `status` for you; a kill or a release is recorded only in your own words.

**What the tool does and does not do.** `scripts/velocity_kill.py` writes your command into the mode's halt file. It never connects to IBKR, and never places, changes or cancels an order. The engine reads the file at its next check and acts through risk: it cancels working entries, and for FLATTEN or REDUCE it sells, but not at the next open ("When a sale goes", below). Protective stops keep resting at IBKR whatever you send (RK-4).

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
| `REDUCE` (needs `--security` and `--quantity`) | sells that many shares of that stock once, at the open after the engine's next close decision |
| `FLATTEN` | no entries, working entries cancelled, any resting exit that is not market-on-open cancelled, and every share in scope sold at the open after the engine's next close decision, again after each close until flat |

**When a sale goes** (FLATTEN and REDUCE; Juno's S14-P09 review P2-1):
- **Not at the next open.** The engine decides a kill's sales only at its close decision, which runs after the market closes. At the open it only cancels. The sale goes at the open after that close decision.
  - Sent on day T before the engine's close decision: it sells at T+1's open.
  - Sent after it (that evening, the next morning before the open, or during T+1): it sells at T+2's open. The position stays one more whole session, with only its stop to protect it.
  - Example: a FLATTEN sent at 08:00 ET sells at the next day's open, not today's.
- **Later when a Velocity exit already works on the stock** (one that is not market-on-open): FLATTEN cancels it first, and sells at the first close decision after it is gone. That can be one more session.
- **In LIVE (PAPER runs the same rules), later still while:**
  - a reverse split is suspected in the stock: no Velocity sell goes there until it ends. Your answer to that alert ends it, and can come in the same message as the FLATTEN;
  - the cancel hold lasts: after IBKR cancels a Velocity sell order that Velocity did not ask to cancel, no Velocity sale goes there until Velocity has checked the first regular-hours trade;
  - Velocity is not running before the open: planned sales, FLATTEN's included, go to IBKR only from its pre-open run, so the sale misses that open and waits for the next one.
- **To get out sooner, act in TWS** (section 2).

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

## 2. A kill that is NOT recorded, or getting out sooner

The engine does not see your command, or its sale would come too late for you. Act at IBKR yourself:

1. **Stop the engine** on the iMac, so it sends nothing more and does not re-place or resize a stop while you act.
2. **Act in TWS by hand** (or the Client Portal, or the mobile app). Cancel Velocity's working entry orders. Then sell with **one seller at a time**: a position's protective stop already offers its shares for sale, so a second sell beside it could sell them twice. In the cash account IBKR may refuse your sale or the stop (UNVERIFIED which; an S17 paper check).
   - **A whole position, one of two ways:** change its stop into a market order, same quantity (if TWS will not change the type, use the other way); or cancel the stop, wait until TWS shows it cancelled, and sell that quantity at market at once.
   - **Part of a position:** first lower the stop's quantity to the shares you keep, wait until TWS shows the change, then sell the rest at market.
   - Do it in regular hours (09:30 to 16:00 ET), when a market order fills at once.
   - Never leave a stop resting on shares already sold, or a sale resting beside the stop.
3. **Repair the halt file** (step 4), when the tool said NOT recorded.
4. Start the engine again only after the repair. Its start-up reconciliation with IBKR must be CLEAN before any new entry (S14); a sale you made by hand shows there as a sale Velocity did not make.

**A limit sell left resting** (one you placed by hand, a limit above the market, say, while Velocity runs or when it starts): Velocity never cancels or changes your order. It counts it and shrinks its own stop by those shares, so the shares your order covers have **no stop below them**. Its urgent alert says: "N shares are covered by your LMT at $P and have no stop below them; Velocity's stop covers M. To restore it, cancel your order; Velocity resizes its stop at the next read." (ARCHITECTURE §5.2, "A sell order Velocity cannot match"; S13 builds it.)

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
   - **An older copy loosens the total loss halt** (Juno's S14-P09 review P2-3). It holds a lower peak, and no total loss halt that tripped after it was made. Steps 6 and 8 cover that.
4. **Run `status`.** It must show no PROBLEM.
5. **Send again every kill and release you gave after that copy was made.** The restored file does not have them. The hash-chained ledger does not hold the halt history yet (Juno's S12-P05 review P3-4, a follow-up of S14-P09), so check your own records and Velocity's alerts.
6. **Before you start the engine, stop new entries:** `kill STOP_ENTRIES --words "restored <file> from <date>; review"`, with the mode named as always. It must print `recorded`.
   - If TWS shows a Velocity entry order still working, send `CANCEL_PENDING_ENTRIES` in place of `STOP_ENTRIES`: a total loss halt cancels working entries too.
7. Start the engine. A close the restored copy lacks makes the next close a daily halt (a gap is unknown, so fail closed), which costs one session's entries.
8. **Check the total loss halt against IBKR's statements** (Client Portal, Statements): the account's value at each close, from the start or from your last release of a total loss halt.
   - A total loss halt was lost if a close after the copy's date is the total loss limit or more below the highest close before it (LIVE: $50, `live_total_halt_usd`; PAPER: 10% of that peak; requirements §7), or if an alert after the copy's date said TOTAL_LOSS.
   - Example (Juno's probe, LIVE): 300, then 310 (the copy is made), 330 (the peak), and 279 now. The real drop is 51 from 330, so the $50 halt binds. The restored copy's peak is 310, so it counts 31 and binds nothing.
   - **None lost:** release step 6's kill (`status` shows its id).
   - **One lost, or you are not sure:** keep the kill. It blocks new entries as that halt would. Release it only after the review a total loss halt needs, and ask Claude and Juno first.

If no good copy exists, keep the engine stopped and ask Claude and Juno before anything else. Nothing here is a reason to trade by hand beyond section 2.

## Not built yet

- A ledger record for each halt and release (Juno's S12-P05 review P3-4): until it exists, a restored older copy loses the halts, releases and peak after it, and steps 4.5 to 4.8 are how they come back.
- A dated copy of the halt file after each close: nothing makes one yet, and whether Time Machine covers `~/velocity-data` on the iMac is UNVERIFIED (Juno's S14-P09 review P2-3).
- S13's `cancel()` must send nothing for an order already `CANCEL_PENDING`, and its reader must list such an order until IBKR confirms the cancel (Juno's S12-P05 round 3 and review P3-8). Until S13's executor and the engine's PAPER and LIVE wiring exist, nothing outside the tests reads the halt file.
