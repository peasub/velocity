# V1 safety code: what Velocity can reuse (2026-10-12)

- **By:** 📦 Finch (code curator), S12-P08.
- **V1 commit read:** `ed25d9b4` (2026-10-10, branch `codex/imac-v8.42-candidate-9a9afcb8`), named 2026-11-14 (Juno S1). Every V1 line number below is that commit's. Later V1 commits move them: V1's HEAD on 2026-11-14 was `1da6cf4b`, where `execution.py` has 6,512 lines.
- **Question:** before S12-P05 (loss halts, kill switch) and S14 (reconciliation), which proven V1 code can come into `resources/`?
- **Method:**
  - a read-only scan of `~/Documents/kucoin_bot_project`, searching the code for halts, kill switches, loss limits, duplicate-order guards and reconciliation;
  - each candidate was read, and V1's tests for it were looked up. Nothing in V1 was run or changed.
  - Line numbers below are V1's at commit `ed25d9b4`.
- Corrected and extended 2026-11-14 after Juno's review (`docs/reviews/S12-P08_REVIEW_2026-10-21.md`): see "Additions 2026-11-14" at the end. In-place fixes are tagged `[2026-11-14]`.

## Verdict
No new code comes in. Six of the seven candidates are tied to V1's single-coin `BotState`, its `CFG` settings and KuCoin's payloads (`state.py` is already ported; `margin_debt_cleanup.py` is already in `reference_only/`) [2026-11-14, Juno S6], and Velocity's own design already covers the same ground with different types: risk-issued approvals (ADR-016), the decision ledger, and reconciliation classes (ARCHITECTURE §5.3). Copying the code would mean rewriting it, which is S12's job.

What does transfer is **six lessons**, three of them missing from S12-P05 until now (added there today).

## Candidates
| V1 module | What it does | V1 tests | Coupling | Fit with Velocity | Verdict |
|---|---|---|---|---|---|
| `risk_engine.py` (194 lines) | Pre-entry and pre-submission checks: any doubt (invalid flag, deadline, clock, mode) refuses new risk | through `engine` tests | `BotState` modes, tp1/tp2 orders, `CFG` | ADR-016's risk review covers it with Proposal and Approval types | pattern only |
| `protections.py` (400) | Loss-streak pause, daily-loss halt with "tiered recovery", exit P&L accounting | `test_s116_hygiene_live_era_protection.py` | `BotState` fields, `CFG`, basis points, Vancouver day | Velocity's LIVE halts are dollars (D18) across several positions; PAPER halts are percentages of equity (requirements §7) [2026-11-14] | pattern only; three lessons added to S12-P05 |
| `release_startup_guard.py` (1,470) | Entry quarantine after a start: exits may run, but no new entry until an arm request and a fresh read-only exchange check | `test_release_startup_guard.py` | KuCoin env, commit, PID and nonce receipts | ARCHITECTURE already requires startup reconciliation before any order | pattern only (confirms the design) |
| `order_manager.py` (452) | Order-lifecycle state machine | `test_order_manager_shadow.py` | KuCoin status payloads | Never authoritative in V1 ("SHADOW-ONLY"), so not proven; S13's IBKR adapter defines its own states | not admitted |
| `execution.py` reconciliation (`reconcile_orders` l.4972, `_position_truth_conflict` l.2585) | Tracked orders against the exchange; ghost exits; local-versus-exchange position conflicts | `test_s190_ghost_partial_exit.py`, `test_s194_execution_faults.py` | 6,238-line module (at `ed25d9b4`), KuCoin margin | ARCHITECTURE §5.1 and §5.3 cover it (settle period, positive evidence, `UNEXPLAINED_QTY`, `FOREIGN_ORDER`) | pattern only |
| `state.py` entry fence | A failed state write blocks new risk | `test_state_durability.py` | none left | already in `resources/` (`persistence`, RNA-B03) | done earlier |
| `margin_debt_cleanup.py` (275) | Repays crypto margin debt | — | KuCoin margin | Velocity is a cash account (D2), so no job here. Already a verbatim copy in `reference_only/margin_debt_cleanup/`; its pattern, never retry an ambiguous submission, is ADR-016 rule 5 [2026-11-14, Juno S6] | not relevant; pattern already held |

## Lessons for Velocity (each PROVEN as V1's own record, at the line given)
1. **Halts count net money (after commissions and fees).**
   - `protections.py` l.262-268: "the true day crossed the −200 halt line at −236 net after 4 trades while the gross counter read −116 and never halted" (2026-07-20).
   - Added to S12-P05.
2. **An exit whose P&L is unknown blocks new entries.** It is never booked as zero.
   - `protections.py` l.259-260: an unknown P&L raises (`unknown_exit_pnl`).
   - l.243-246 (`_accounting_failed`; the function that follows, `update_protection_state_on_exit`, is tagged `[RNA-M02]` in V1's code): an accounting failure "keep[s] management running, but never silently approve[s] another entry".
   - Open positions and their stops stay managed meanwhile. Added to S12-P05.
3. **The daily halt's day is a fixed calendar day.**
   - V1 used the operator's local (Vancouver) day.
   - Velocity should use the exchange session (America/New_York), so the halt matches the trading day and the backtest (INFERRED). Added to S12-P05.
4. **Never assume a fill without confirmation; a balance change is not a fill.**
   - `execution.py` l.4975 (`reconcile_orders` docstring: "Never assume fill without confirmation") and l.5961 (V1's own `[DAILY AUDIT FIX][RNA-M06]` comment: "The balance check is not a fill receipt"). Checked against V1's bytes 2026-11-14; the tag is V1's, and the same tag also marks V1's maker-context rule (`exit_accounting.py`).
   - Velocity: fills come only from executions (ARCHITECTURE: `Execution` records). Already covered.
5. **An order nothing tracks is dangerous.**
   - V1's Apr-11 "wrong buy" came from an order "that nothing tracks or cancels" (`execution.py` l.6113).
   - Velocity: `FOREIGN_ORDER` is never adopted, and entries stop account-wide (ADR-018 rule 5 and ARCHITECTURE §5.3) [2026-11-14: was cited as ADR-016]. Already covered.
6. **Over-blocking has a cost, but the fix must not loosen a halt.**
   - V1's daily-loss halt once "blocked 87 profitable short signals for 3+ hours" (`protections.py` l.203, V1's own comment `[PROVEN RC-5] Apr 8`). V1 answered with a reduced-size "recovery" inside the same day.
   - Velocity should **not** copy that. [2026-11-14, Juno M2] This is the team's PROPOSED rule, not D18's text: D18 rule 4 says Velocity stops opening new trades at $15 lost in one day and names no duration.
   - PROPOSED team rule: no in-day recovery; and a halt set by session T's losses blocks session T+1's entries (see the S12-P05 wording below).

## For Quinn and Atlas (PROPOSED, not adopted)
- **A loss-streak pause** (V1: after 3 losing trades, pause entries for 45 to 120 minutes) is not in D18.
- If wanted, it would be a new knob (RISK owner), with a paper study of how often it would have blocked good entries.
- V1 has no clean evidence that its pause helped [2026-11-14: its S190 fee safety net, the one measured version, cut 34% of the loss but sat at the 35th percentile against random removal of entries; see below].

## Additions 2026-11-14 (Finch, answering Juno's S12-P08 review)

Dated addition; the text above stays as written on 2026-10-12 except the tagged fixes.

### Spot-check of the review's UNVERIFIED claims (read-only, `git show` on V1's committed bytes; nothing run)
- **V1 commit the scout read: `ed25d9b4`** (2026-10-10 10:45 PDT). Line counts at that commit match the note exactly: `execution.py` 6,238, `protections.py` 400, `release_startup_guard.py` 1,470, `risk_engine.py` 194, `order_manager.py` 452, `margin_debt_cleanup.py` 275.
- The appendix's 6,181 lines is the older commit `a454538f` (2026-10-04). The two figures are two V1 revisions, not a conflict. (V1's checkout on 2026-11-14 is on a later commit, `1da6cf4b`, 6,512 lines; line numbers have drifted since.)
- **CONFIRMED at `ed25d9b4`:**
  - `protections.py` l.243-246 (`_accounting_failed`), l.259-260 (`unknown_exit_pnl`), l.262-268 (the -236 net / -116 gross comment) and l.203 (`[PROVEN RC-5] Apr 8: blocked 87 profitable short signals for 3+ hours`);
  - `execution.py` l.2585 (`_position_truth_conflict`), l.4972-4975 (`reconcile_orders`, "Never assume fill without confirmation"), l.5961 (`[RNA-M06]`, "The balance check is not a fill receipt") and l.6113 ("that nothing tracks or cancels. Root cause of Apr-11 'wrong buy' incident");
  - all six test files exist in V1's `tests/`: `test_s116_hygiene_live_era_protection.py`, `test_release_startup_guard.py`, `test_order_manager_shadow.py`, `test_s190_ghost_partial_exit.py`, `test_s194_execution_faults.py`, `test_state_durability.py`.
- **Two review readings did not hold against V1's code (S2):**
  - `[RNA-M06]` at `execution.py` l.5961 is exactly the "a balance change is not a fill" rule, so lesson 4's cite is V1's own tag;
  - `update_protection_state_on_exit` (`protections.py` l.250s) is tagged `[RNA-M02]` in V1's source, so the lesson-2 task's "V1 RNA-M02" is V1's tag too. The in-repo research appendix uses M02 for the durable-state fence (`state.py`), so the one tag names two V1 rules. To avoid the clash, cite the file and lines: `protections.py` l.243-260 and `state.py:34-47` (RNA-B03).
- **Caveat:** the "Apr-11 wrong buy" and "Apr 8" are V1 code comments; no in-repo timeline entry matches them (the appendix has the Apr-13 ghost double fill). Label them V1's own comments, not independent evidence.

### M1. New candidate row: `exit_accounting.py`
| V1 module | What it does | V1 tests | Coupling | Fit with Velocity | Verdict |
|---|---|---|---|---|---|
| `exit_accounting.py` (429 lines at `a454538f`; 490 at `ed25d9b4`) | Exit settlement outbox (RNA-B13): a validated `PENDING` record with every related order id; settlement from exact fills and fee receipts (quantity and funds reconcile to the unit); risk state committed once (`APPLIED`); the same frozen ledger row published until acknowledged; uncertainty stays pending and fences new entries. 43 of 43 complete-quantity trades matched exchange fills within 0.1 bps (S194; appendix 05 §7.5) | `test_exit_accounting.py`, `test_s193_settlement_latch.py`, `test_s195_mixed_exit_accounting.py`, `test_s195_exit_retry_lifecycle.py` (V1; not run here) | asyncio, V1 `CFG` and logger, `state_save`, `ml37_fill_evidence`, V1's CSV ledger, KuCoin order and fee fields | Velocity has no equivalent yet: ARCHITECTURE has `Execution.commission (may arrive later)` (l.221) and DATA_CONTRACTS `fill` (`commission`, `exec_id_base`), but nothing says how a halt counter gets each result once, net of fees, or what it does while a commission is pending. It is the mechanism behind lessons 1 and 2 | **pattern, KEEP-REWRITE for IBKR.** Already a verbatim copy in `resources/reference_only/exit_accounting/` (both revisions, with an addendum README); EXTRACTION_REPORT follow-up 7 |

What S13 and S12-P05 take from it (details in `resources/reference_only/exit_accounting/README.md`):
- **S13 "Executions, commissions and Flex":** book each trade once, keyed on `exec_id_base` (a correction supersedes); net P&L is complete only when every execution has its commission (`commissionReport`, else Flex); until then it is PENDING, never zero; validate the persisted record strictly; size any per-trade order cap from the order lifecycle (V1 S193); and one accounting owner per fill (V1's S195/FX-24 fix, in the newer revision: a fill booked once must not be booked again by a second path).
- **S12-P05:** the halt counter takes each trade's net result once from a source that distinguishes known from pending. The task must name that money source per mode: backtest `portfolio.py` and `costs.py`; paper and live either booked fills plus commissions (S13) or `AccountSnapshot.net_liquidation`. One must be chosen. S12-P05's paper and live path depends on S13's executions work (a link is missing today).

### M2. Exact new wording for S12-P05's day-boundary task (Atlas applies it)
> Count losses per exchange session (America/New_York), net of costs, on the same basis in the backtest and live (DE-4). A daily halt set by session T's losses blocks every entry sent for session T+1 at least; a counter that resets when T+1 starts must not clear it before those entries are sent. Test: a loss on session T vetoes the entry sent before T+1's open, on the `SimExecutor` (backtest) path and on the live path. "No in-day recovery at reduced size" and "a halt lasts the day" are a PROPOSED team rule inside D18, which names no duration ("stops opening new trades ... if test losses reach ... $15 in one day"); they are not D18's text.

### S3. The halt history V1 went through, and what it proves
- V1 first made the mistake lesson 6 warns about, then fixed it the way the note proposes (appendix 05 §6.3, l.403-411):
  - it answered over-blocking by **loosening** the daily halt from -200 to -600 bps **and** adding a reduced-size recovery after 120 minutes;
  - its S190 fee safety net then put the halt back to -100 bps real net for the rest of the Vancouver day, with **no recovery**, and the loss streak back to 3 real losses and a 120 minute pause.
- **S190 evidence (V1's pre-registered study as quoted in `config.py`, appendix 05):** on 132 realised trades over 32 days the net would have saved 34% of the loss (worst day -486 to -172 bps), but the random-removal percentile was 35: "a loss cap while the bot has no edge, not an edge". Label: PROVEN as V1's own study; it shows the cap limits loss, not that it picks losers.
- **Consequence for Quinn:** any pause or streak study must beat **random removal of entries**, not only lose less.
- **The loss-streak pause is routed nowhere.** Proposed home: S08's study backlog, as a PROPOSED candidate with that control, or Atlas records it as declined (D18 has no streak rule).

### S4. The HALT row and the fail-closed test (wording for Atlas to route)
| V1 module | What it does | V1 tests | Coupling | Fit with Velocity | Verdict |
|---|---|---|---|---|---|
| The HALT state (`HALTED`; appendix 05 l.381 cites `engine.py:717-734` at `a454538f`; at `ed25d9b4` it is `engine.py` l.770-774 and l.2157) | The engine sleeps and takes no new risk. It is set after twice the fatal-error budget (`too_many_errors`), and, per the appendix, auto-recovers after a cooldown; it is **not** the loss halt (that is `protections.py`). The operator-kill-switch path was not searched (UNVERIFIED) | engine tests | `BotState.mode`, V1 engine loop | ARCHITECTURE §3.2: STOP_ENTRIES for the daily halt, the total halt and the kill switch, with protective stops always allowed | pattern only, covered by ARCHITECTURE §3.2 |

Test wording for S12-P07's adversarial list (V1 RNA-B01: "dependency/import/logging failures never authorize entry", appendix 05 §6.2, `engine.py:1786-1843` at `a454538f`, l.1840 at `ed25d9b4`; `protections.py` l.63 "Reject unknown/non-finite protection inputs"):
> A risk check that raises, returns anything but a verdict, or cannot read its inputs, and a halt state that cannot be read or is malformed, are each a veto of every entry (never an approval); protective stops stay allowed (ARCHITECTURE §3.2).

### S5. Design note for Kai (S12-P05): the way out of the unknown-result block
V1's lesson: its S193 latch blocked every entry for 6.5 hours with no money at risk, because the fence had no exit but a manual repair (appendix 05 l.489). At IBKR, "unknown P&L" will routinely mean "execution in, `commissionReport` not yet", so the fence must lift itself when the facts arrive.
1. **State.** A trade's result is `KNOWN` (every execution has a commission), `PENDING` (at least one commission missing) or `UNRESOLVED` (PENDING past its timeout). Entries are fenced while any trade is PENDING or UNRESOLVED. Stops and exits stay allowed.
2. **Sources, in order.** (a) `commissionReport` for that `exec_id` (arrives with or just after the execution); (b) the next day's Flex report for that `exec_id_base`. Nothing else, and never a guess.
3. **Lifting.** The fence lifts when the result becomes KNOWN, and the halt counter takes it **once** (idempotent on `exec_id_base`; a correction supersedes). A test: resolution lifts the fence; the same execution twice counts once; a correction is not booked twice.
4. **Never booked as zero.** A PENDING result is not added to the day's loss as 0. Choice for Kai and Rowan, name it in the code: until KNOWN, count the **worst case** (the planned round-trip costs, $1 minimum commission each side) so the halt can only trip early, never late. A PENDING win is not counted as profit.
5. **Timeout and alert.** Set the timeout in config (PROPOSED default: 30 minutes in regular hours; past that, UNRESOLVED waits for Flex). An UNRESOLVED fence older than the timeout sends an urgent Telegram alert, once, with the trade's id and age (no account number). The alert is the way a person finds a stuck fence; a manual release is never a code path.
**Added 2026-11-15 (Nova, from Juno's S12-P08 round 2, P2-2):** (i) when a PENDING result becomes KNOWN, the real result **replaces** the worst-case estimate in the halt counter, never adds to it (no double count); (ii) a PENDING exit that would be a win counts as **zero gain** until KNOWN, never credited early; (iii) the PENDING state and its timeout are **persisted**, so a restart neither resets the timer nor forgets the result. Each gets a test.
6. **Tests:** pending blocks the entry; known lifts it; the alert fires once past the timeout; the worst-case count can trip the halt early; stops are never blocked by the fence.
7. **Out of scope here:** which store holds the outbox (`velocity.persistence`; ADR-017) and the S13 `commissionReport` plumbing; this note only fixes the behaviour S12-P05 must expose to them.

### S6. Remaining nits
- Fixed in place above: ADR-018 rule 5 for `FOREIGN_ORDER` (was ADR-016); "Velocity's halts are dollars" is LIVE only; the coupling sentence; the `margin_debt_cleanup.py` row; "6,238-line module" now names its commit.
- For Atlas: `backlog.json:5770` should give both numbers in bps: "-116 bps gross while the true net day was -236 bps (halt line -200 bps)".
- For the role file (`velocity-extractor.md`): the lesson says to record V1's file, line **and commit**, and to check `resources/reference_only/` and the extraction report's follow-ups first.
