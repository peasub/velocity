# Runbook: the operator's kill command, and what to do when it says NOT recorded (S14-P09)

**Status:** PROPOSED, until Juno's check. Kai wrote the first draft with the tool (2026-11-28). Rowan owns the runbook and revised it for Juno's S14-P09 review, P2-1 and P2-3 (2026-11-28), and for round 2, R2-P2-1 to R2-P2-3 and R2-P3-1, 2 and 4 (2026-11-28, cloud cycle 17). Kai added the ledger's halt history and its check (Juno's S12-P05 review P3-4; Vera's S12-P07 finding F1) on 2026-12-04, and revised steps 3, 5 and 6, the "lacks" row and the release example for Juno's S14-P09 review round 4, P2-1 to P2-3, on 2026-12-05, and the "lacks" row and "Found a newer copy after step 6" for her round 5, R5-P3-3, on 2026-12-09: PROPOSED until Rowan's and Juno's check.

**When:**
- you want Velocity to stop new entries, cancel its pending entries, sell part of one position, or get flat;
- the tool printed **NOT recorded**;
- `status` printed **PROBLEM**, or Velocity alerted "the halt state cannot be read or kept".

**Who:** only the operator runs `kill` and `release`, in the operator's own words. Claude (any agent) runs only `status`, never `kill` or `release`. The tool asks for the halt id again on a terminal and refuses a release without it.

**What the tool does and does not do.** `scripts/velocity_kill.py` writes your command into the mode's halt file. It never connects to IBKR, and never places, changes or cancels an order. The engine reads the file at its next check and acts through risk: it cancels working entries, and for FLATTEN or REDUCE it sells, but not at the next open ("When a sale goes", below). Protective stops keep resting at IBKR whatever you send, save FLATTEN's sale: FLATTEN removes the stop before its sale (RK-4; ARCHITECTURE §3.2 table, §5.2).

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
.venv/bin/python scripts/velocity_kill.py --mode LIVE release OPERATOR_KILL-2026-11-27-4-20261128T013205.123456Z --words "resume trading"
```

A halt id ends with the UTC time the halt was made, so a kill sent after an older copy of the file is put back never takes a lost kill's id (Juno's S14-P09 review round 4, P2-1). Copy it from `status`.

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
- **Later when a Velocity exit already works on the stock** (one that is not market-on-open): FLATTEN cancels it first, and is decided at the first close decision after it is gone, and sells at the open after that. That can be one more session.
- **In LIVE (PAPER runs the same rules), later still while:**
  - a reverse split is suspected in the stock: no Velocity sell goes there until it ends. Your answer to that alert ends it. The tool has no channel for that answer, and the words you pass to `--words` are not read as one: the answer is S14's `operator_confirmation` record (S14-P04), which does not exist yet, so until it does only a confirmed split ends the hold, and the stock has no Velocity stop meanwhile: in LIVE, do not wait: sell by hand in TWS (Juno's S14-P09 round 3, R3-P2-1);
  - the cancel hold lasts: after IBKR cancels a Velocity sell order that Velocity did not ask to cancel, no Velocity sale goes there until Velocity has checked the first regular-hours trade;
  - Velocity is not running before the open: planned sales, FLATTEN's included, go to IBKR only from its pre-open run, so a FLATTEN's sale misses that open and waits for the next one. **A REDUCE does not:** it is decided once (below).
- **A REDUCE is decided once** (Juno's S14-P09 round 2, R2-P2-2). If its shares have not sold after that open (Velocity down in the pre-open run, the cancel hold, a suspected reverse split, a veto), it is **not tried again**, although `status` still lists it. Release it and send a new REDUCE, or sell in TWS (section 2). Only FLATTEN comes back after each close until flat. A task for S13's executor is planned: bring the REDUCE back, or alert when a kill sale's approval expires unsent.
- **To get out sooner, act in TWS** (section 2).

- `release` ends a kill or a total loss halt from the next decision session. Until then the halt still binds. A daily loss halt is never released: it ends by itself after its session.
- `status` lists what binds now, with each halt's id for `release`.

The tool prints one of three answers:

| It prints | Exit | Meaning | What to do |
|---|---|---|---|
| `recorded: …` | 0 | a fresh read of the file shows your command (also after a `note: the write reported an error`: the file was written anyway) | nothing, except for a per-stock kill: it prints a warning that it cannot check the security id, so find the id Velocity uses (the alert or the close's journal text that names the position) and compare it with the one you sent; a wrong id sells nothing. If it also prints `warning: the halt file has a problem`, your command is in the file and binds, but every entry waits until the file is repaired: step 4 |
| `NOT recorded: the halt file cannot be read whole …` | 1 | the file is damaged, so your command could not be checked against it | for a kill, step 2; for a release, step 3 |
| `NOT recorded: … kill command …` | 1 | the file did not keep your kill | step 2 |
| `NOT recorded: … release …` | 1 | the file did not keep your release | step 3 |
| `NOT recorded: refused, nothing was written (…)` | 2 | the command itself was refused, for example a daily halt cannot be released, a REDUCE needs its stock, or the halt id is wrong, or on a terminal the halt id was not confirmed again | read the reason, run `status`, and send the corrected command |

After `recorded`, a last line says whether the mode's ledger (`persistence.ledger_path` in `config/<mode>.toml`) records the command too, as a `halt_event`. `note: … did not record it as well` changes nothing about the command: the halt file holds it and it binds. While the engine runs it holds the ledger (one writer per file), so this note is normal then, and the engine records the command in its ledger itself at its next check.

## 2. A kill that is NOT recorded, or getting out sooner

The engine does not see your command, or its sale would come too late for you. Act at IBKR yourself:

1. **Stop the engine** on the iMac, so it sends nothing more and does not re-place or resize a stop while you act.
2. **Act in TWS by hand** (or the Client Portal, or the mobile app). Cancel Velocity's working entry orders, **and every other Velocity sell order on that stock besides its stop** (a full exit in the stop's OCA group, a TRIM, or, after a stop fired, the collared limit sale that stands for the stop), and wait until TWS shows each one cancelled. Then sell with **one seller at a time**: a position's protective stop already offers its shares for sale, so a second sell beside it could sell them twice. In the cash account IBKR may refuse your sale or the stop (UNVERIFIED which; an S17 paper check).
   - **A whole position, one of two ways:** change its stop into a market order, same quantity (if TWS will not change the type, use the other way); or cancel the stop, wait until TWS shows it cancelled, and sell that quantity at market at once.
   - **Part of a position:** first lower the stop's quantity to the shares you keep, wait until TWS shows the change, then sell the rest at market.
   - **No stop left** (a stop fired and a collared limit stands for it): cancel that limit, wait for TWS to show it cancelled, then sell the shares held at market at once.
   - Do it in regular hours (09:30 to 16:00 ET), when a market order fills at once.
   - Never leave a stop resting on shares already sold, or any other sale resting beside it: a sell left resting on shares already sold could fill as a short sale (SC-1), and IBKR's cash-account refusal is UNVERIFIED and must not be relied on.
3. **Repair the halt file** (step 4), when the tool said NOT recorded.
4. Start the engine again only after the repair (when the tool said NOT recorded; if you only wanted out sooner, start it once TWS shows the position and every order as you left them). Its start-up reconciliation with IBKR must be CLEAN before any new entry (S14); a sale you made by hand shows there as a sale Velocity did not make.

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
| "the halt file lacks N halt(s) the ledger records as binding: id (trigger, policy on scope since session); …" | the file was deleted, or put back from a copy older than those halts. The ledger keeps every halt and release (`halt_event`), and the engine checks the file against it at every read (Vera's S12-P07 finding F1). **A lacking halt only blocks entries: its cancels and sales do not act until the file holds it again** (Juno's S14-P09 review round 4, P2-2). When the alert says so (a lacking CANCEL_PENDING_ENTRIES, FLATTEN, REDUCE or loss halt), **cancel Velocity's working entry orders in TWS by hand now**, and sell there what a lacking FLATTEN or REDUCE would sell (section 2), before the repair below. **A REDUCE sells once:** check in TWS whether its sale already went, or you sell its shares twice (Juno's round 5, R5-P3-3) |
| "did not keep it" with "LockBusy", "OSError" or "not written" | the write failed (a busy lock, a full disk, a failed sync), and the file may be fine. Run `status`; if it shows no PROBLEM, send the command again |

While any of these lasts, **every entry waits** (`HALT_STATE_UNREADABLE`); exits and stops do not. A read keeps every record except a refused or backdated release, so a FLATTEN already in the file still sells (Juno's S12-P05 round 3, R3-P3-1).

Steps:
1. **Stop the engine.** A running engine remembers records the file lost and keeps blocking entries, so it must start again after the repair.
2. **Copy the halt folder** (`~/velocity-data/halts/`, the `.lock` files included) to a dated backup folder. The damaged file stays there as evidence.
3. **Find the newest good copy first, then restore only the mode's halt file** from your backup (Time Machine, or a copy you made), into `~/velocity-data/halts/`. Never delete the file to "start fresh".
   - **Newest first** (Juno's S14-P09 review round 4, P2-1). When the alert names halts the file lacks, look through every copy you have and take the newest one; one that holds every halt the alert names ends that problem. Decide on the copy before step 6: a kill sent on one copy is not in another (see "Found a newer copy after step 6" below).
   - **Only the mode's halt file** (`paper.json`, `live_read_only.json` or `live.json`; round 4, P2-3). **Never restore the ledger (`~/velocity-data/ledger/`) or the whole `~/velocity-data` folder**: the ledger keeps the halt history the engine checks the file against, so a ledger put back with the file loses the same halts, and the check cannot see them. In Time Machine, restore the single file, not its folder.
   - **If the ledger went back too** (a whole-folder restore, or you are not sure): the check cannot see a halt lost with it. Send again every kill you gave after the copy's date (step 5), and keep step 6's kill until you have checked IBKR's statements (step 8), even if `status` and the alerts show no problem.
   - **An older copy loosens the total loss halt** (Juno's S14-P09 review P2-3). It holds a lower peak, and no total loss halt that tripped after it was made. Steps 6 and 8 cover that.
4. **Run `status`.** It must show no PROBLEM.
5. **Send again every kill and release you gave after that copy was made.** The restored file does not have them. Check your own records and Velocity's alerts.
   - **A copy that lacks a halt the ledger records as binding keeps every entry blocked**, whatever you send: the alert and the problem name each one, with its trigger, policy and scope. A kill you send again is a new halt with its own id, so it does not clear it; it does block entries as the lost one did. Put back a newer copy that holds those halts. If none does, keep the engine stopped, cancel and sell in TWS what the lost halts would have (section 2), and ask Claude and Juno: a step that puts the ledger's halts back into the file is not built yet.
   - **Found a newer copy after step 6** (Juno's probe B; round 4, P2-1). The newer copy does not hold step 6's kill, and once it is back no file does, so step 6's kill would be lacking for good. So would any other kill you sent on the restored copy and, if the engine already ran on it (step 7), every halt the engine tripped there that has not ended (Juno's round 5, R5-P3-3). In this order:
     1. On the copy you restored first, release step 6's kill and any other kill you sent on it (`status` shows their ids). A release still binds the decision session in progress. Each must print `recorded` and, on its last line, that the ledger `records it too`. If it prints `note: … did not record it as well` instead, the ledger knows the kill but not its release, and once the newer copy is back that kill is lacking for good. Then do not go on: start the engine on this copy, let it run through its next check (it records the file's releases in its ledger), and stop it again; or ask Claude and Juno.
     2. **If the engine ran on the restored copy:** end there every halt it tripped that `status` still lists. Release a total loss halt only after its review (step 8). A pending result, a lost connection and a reconciliation mismatch end only through their resolver while the engine runs, never by `release`. A daily loss halt is lacking only for its own session, so it needs nothing. If one does not end, keep the restored copy and ask Claude and Juno.
     3. Copy the halt folder aside again (step 2), so the file with step 6's kill and its release stays as evidence.
     4. Put back the newer copy, run `status`, and send step 6's kill again on it (step 6).
     5. Entries wait for the rest of that decision session (step 6's first kill binds it, and the newer copy lacks it). From the next session on, its release has passed, and a lost halt the newer copy holds binds as itself.
     - **If you see the ledger note only after item 4:** stop the engine, copy the halt folder aside again (it holds item 4's kill), put back the halt file you set aside in item 3, and let the engine read it once as in item 1. Then put back the file you just set aside, and run `status`. If unsure, ask Claude and Juno.
6. **Before you start the engine, stop new entries:** `kill CANCEL_PENDING_ENTRIES --words "restored <file> from <date>; review"`, with the mode named as always. It must print `recorded`. Send it on the copy you chose in step 3 (newest first).
   - **Always send `CANCEL_PENDING_ENTRIES`** (never looser than `STOP_ENTRIES`; a total loss halt cancels working entries too), **and cancel any working Velocity entry in TWS by hand** while the engine is stopped. A cancel the restarted engine sends reaches a resting GTC entry only at its first event, which in the evening is the 09:30 OPEN event, after the auction (Juno's round 2, R2-P3-1).
7. Start the engine. A close the restored copy lacks makes the next close a daily halt (a gap is unknown, so fail closed), which costs one session's entries.
8. **Check the total loss halt against IBKR's statements** (Client Portal, Statements): the account's value at each close, from the start or from your last release of a total loss halt.
   - A total loss halt was lost if a close after the copy's date is the total loss limit or more below the highest close before it (LIVE: $50, `live_total_halt_usd`; PAPER: the smaller of `total_halt_usd`, $30,000 in `config/paper.toml`, and 10% of that peak; requirements §7), or if an alert after the copy's date said TOTAL_LOSS.
   - Example (Juno's probe, LIVE): 300, then 310 (the copy is made), 330 (the peak), and 279 now. The real drop is 51 from 330, so the $50 halt binds. The restored copy's peak is 310, so it counts 31 and binds nothing.
   - **Also compare the peaks** (Juno's round 2, R2-P2-1). The restored copy keeps its lower peak, and nothing raises it again. Find the copy's peak (`status` does not show it: read the copy's newest marks, Juno R3-P3-1) and the true highest close from IBKR's statements. If the true one is higher, the total loss halt is looser by the difference, until the account closes above the true peak. Example: the true peak 330 and the copy's 310 leave the halt 20 looser, so a close at 278 trips nothing, where the true peak would trip it.
   - **None lost, and the true peak is not higher than the copy's:** release step 6's kill (`status` shows its id).
   - **None lost, but the true peak is higher:** release step 6's kill only in your own words that name the difference. How much extra loss to allow is your number (requirements §8), not Claude's. A way to put the true peak back is planned (a record that only tightens, or the ledger record of P3-4); until it exists, the looser halt is a risk you accept or avoid by keeping the kill.
   - **One lost, or you are not sure:** keep the kill. It blocks new entries as that halt would. Release it only after the review a total loss halt needs, and ask Claude and Juno first.

If no good copy exists, keep the engine stopped and ask Claude and Juno before anything else. Nothing here is a reason to trade by hand beyond section 2.

## Not built yet

- A step that puts the halts the ledger records (`halt_event`, built 2026-12-04 for Juno's S12-P05 review P3-4) back into the halt file. Until it exists, a copy that lacks one blocks every entry until a copy that holds it is put back (step 5). The ledger does not keep the peak: an older copy still counts from its own lower peak (step 8).
- `status` reads the halt file only, so it does not show that the file lacks a halt the ledger records. The engine's urgent alert does.
- A lacking halt's cancels: the engine does not cancel working entries for a halt the file lacks, so you do it in TWS (section 4, the "lacks" row). Letting the engine cancel on the ledger's facts (a cancel only lowers risk) is a PROPOSED design change for Rowan (DATA_CONTRACTS §3 `halt_event`, choice 1; Juno's S14-P09 review round 4, P2-2).
- A copy of the halt history outside `~/velocity-data`, so that a whole-folder restore cannot lose it too (round 4, P2-3, Rowan's design). Until then, step 3: restore only the halt file.
- A dated copy of the halt file after each close: nothing makes one yet, and whether Time Machine covers `~/velocity-data` on the iMac is UNVERIFIED (Juno's S14-P09 review P2-3).
- S13's `cancel()` must send nothing for an order already `CANCEL_PENDING`, and its reader must list such an order until IBKR confirms the cancel (Juno's S12-P05 round 3 and review P3-8). Until S13's executor and the engine's PAPER and LIVE wiring exist, nothing outside the tests reads the halt file.
