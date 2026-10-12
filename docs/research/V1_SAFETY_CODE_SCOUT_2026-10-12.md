# V1 safety code: what Velocity can reuse (2026-10-12)

- **By:** 📦 Finch (code curator), S12-P08.
- **Question:** before S12-P05 (loss halts, kill switch) and S14 (reconciliation), which proven V1 code can come into `resources/`?
- **Method:**
  - a read-only scan of `~/Documents/kucoin_bot_project`, searching the code for halts, kill switches, loss limits, duplicate-order guards and reconciliation;
  - each candidate was read, and V1's tests for it were looked up. Nothing in V1 was run or changed.
  - Line numbers below are V1's at the time of the scan.

## Verdict
No new code comes in. Every candidate is tied to V1's single-coin `BotState`, its `CFG` settings and KuCoin's payloads, and Velocity's own design already covers the same ground with different types: risk-issued approvals (ADR-016), the decision ledger, and reconciliation classes (ARCHITECTURE §5.3). Copying the code would mean rewriting it, which is S12's job.

What does transfer is **six lessons**, three of them missing from S12-P05 until now (added there today).

## Candidates
| V1 module | What it does | V1 tests | Coupling | Fit with Velocity | Verdict |
|---|---|---|---|---|---|
| `risk_engine.py` (194 lines) | Pre-entry and pre-submission checks: any doubt (invalid flag, deadline, clock, mode) refuses new risk | through `engine` tests | `BotState` modes, tp1/tp2 orders, `CFG` | ADR-016's risk review covers it with Proposal and Approval types | pattern only |
| `protections.py` (400) | Loss-streak pause, daily-loss halt with "tiered recovery", exit P&L accounting | `test_s116_hygiene_live_era_protection.py` | `BotState` fields, `CFG`, basis points, Vancouver day | Velocity's halts are dollars (D18) across several positions | pattern only; three lessons added to S12-P05 |
| `release_startup_guard.py` (1,470) | Entry quarantine after a start: exits may run, but no new entry until an arm request and a fresh read-only exchange check | `test_release_startup_guard.py` | KuCoin env, commit, PID and nonce receipts | ARCHITECTURE already requires startup reconciliation before any order | pattern only (confirms the design) |
| `order_manager.py` (452) | Order-lifecycle state machine | `test_order_manager_shadow.py` | KuCoin status payloads | Never authoritative in V1 ("SHADOW-ONLY"), so not proven; S13's IBKR adapter defines its own states | not admitted |
| `execution.py` reconciliation (`reconcile_orders` l.4972, `_position_truth_conflict` l.2585) | Tracked orders against the exchange; ghost exits; local-versus-exchange position conflicts | `test_s190_ghost_partial_exit.py`, `test_s194_execution_faults.py` | 6,238-line module, KuCoin margin | ARCHITECTURE §5.1 and §5.3 cover it (settle period, positive evidence, `UNEXPLAINED_QTY`, `FOREIGN_ORDER`) | pattern only |
| `state.py` entry fence | A failed state write blocks new risk | `test_state_durability.py` | none left | already in `resources/` (`persistence`, RNA-B03) | done earlier |
| `margin_debt_cleanup.py` (275) | Repays crypto margin debt | — | KuCoin margin | Velocity is a cash account (D2) | not relevant |

## Lessons for Velocity (each PROVEN as V1's own record, at the line given)
1. **Halts count net money (after commissions and fees).**
   - `protections.py` l.262-268: "the true day crossed the −200 halt line at −236 net after 4 trades while the gross counter read −116 and never halted" (2026-07-20).
   - Added to S12-P05.
2. **An exit whose P&L is unknown blocks new entries.** It is never booked as zero.
   - `protections.py` l.259-260: an unknown P&L raises (`unknown_exit_pnl`).
   - l.243-246: an accounting failure "keep[s] management running, but never silently approve[s] another entry".
   - Open positions and their stops stay managed meanwhile. Added to S12-P05.
3. **The daily halt's day is a fixed calendar day.**
   - V1 used the operator's local (Vancouver) day.
   - Velocity should use the exchange session (America/New_York), so the halt matches the trading day and the backtest (INFERRED). Added to S12-P05.
4. **Never assume a fill without confirmation; a balance change is not a fill.**
   - `execution.py` l.4975 and RNA-M06 (l.5961).
   - Velocity: fills come only from executions (ARCHITECTURE: `Execution` records). Already covered.
5. **An order nothing tracks is dangerous.**
   - V1's Apr-11 "wrong buy" came from an order "that nothing tracks or cancels" (`execution.py` l.6113).
   - Velocity: `FOREIGN_ORDER` is never adopted, and entries stop account-wide (ADR-016, ARCHITECTURE §5.3). Already covered.
6. **Over-blocking has a cost, but the fix must not loosen a halt.**
   - V1's daily-loss halt once "blocked 87 profitable short signals for 3+ hours" (`protections.py` l.203). V1 answered with a reduced-size "recovery" inside the same day.
   - Velocity should **not** copy that: D18 says halt for the day, and a swing trader loses at most one day of entries.
   - PROPOSED: no in-day recovery.

## For Quinn and Atlas (PROPOSED, not adopted)
- **A loss-streak pause** (V1: after 3 losing trades, pause entries for 45 to 120 minutes) is not in D18.
- If wanted, it would be a new knob (RISK owner), with a paper study of how often it would have blocked good entries.
- V1 has no clean evidence that its pause helped.
