# Backtest, paper and live parity (S07-P05)

**Why:** V1's replay results drifted from live behaviour (research `01_…` §9.6, §9.11). Velocity runs **one Orchestrator through one loop, with one risk step**, in every mode (ADR-006, ADR-016), so the modes can differ only where the outside world differs.

## What is shared

- `velocity/engine/runner.py` `run()`:
  - at each OPEN, the executor works the orders decided at the previous close;
  - at each CLOSE, the strategy decides from what `MarketView` shows;
  - every decision is journaled before it reaches the executor.
- The Orchestrator depends only on:
  - `DecisionContext`: session, time, `MarketView`, `ResearchView`, holdings and cash;
  - `Proposal`: action, reasons and legs (side, kind, quantity, limit, stop or trail).
  It never sees which executor or risk engine it runs with.
- Every proposal with legs goes through `risk.review`. Only approvals reach the executor (S11-P01). A backtest passes the risk engine (`velocity.risk.engine.Risk`, S12-P02, with `SimExposure` as its exposure) or the `ApproveAllRisk` stub, and the journal names which.
- **Where a trailing stop starts** (S11-P10 review, R3 and R6): at the newest close at or before the decision session, less the trail. This is ADR-017's daily-amended GTC stop, which Velocity sets from the decision close. An IBKR native TRAIL order would start from its fill price; Velocity does not use one (S11-P08 review, finding 4).
  - A trailing stop needs a close in the month before the decision; without one, the run stops (S11-P10 review round 2, N5). S11-P03's rules should not bracket a stock without a recent bar.
  - A trail that starts at or above its limit entry's price round-trips at the entry, as a STOP there would (refused in `Proposal`); `submit` refuses the trail, since only it knows the starting close (S11-P11; S11-P10 review round 2, N4).
  - **A protective TRAIL is the backtest's model of ADR-017's one SELL STP, amended after each close.** The simulator raises the stop's high-water mark with each close (`fills.trail_after_close`), and the new level works from the next session. Live (S13) sends a SELL STP at the decision close less the trail and amends it after each close, because `OrderIntent` takes only a STP as a protective order. Same level, same timing, as long as live amends every session; a missed amend leaves the live stop lower than the backtest's (Juno's S11-P01 review round 2, N7).
  - **While its entry waits, a protective trail keeps the level it started with.** The simulator trails only working orders, so a bracket child waiting on an unfilled entry is not raised by later closes. Live amends the stop only after the entry fills, never while it waits: a stop raised while the entry waits could sit above the entry's fill and sell at once (Juno's S11-P11 review, J4).
  - On a BUY STOP entry's bar, the entry's stop fills whenever the bar's low reaches it, by the "worse outcome" convention, even if the low came before the breakout. Studies with breakout entries and tight stops report entry-bar stop-outs separately (N6).
- **Which evidence goes through the engine** (Juno's S11-P01 review, F8):
  - The engine path (`run()`, `SimExecutor`, `fills.py`, `costs.py`, the risk step) prices the parity tests and every future Orchestrator.
  - The pre-registered VH studies (Gate D evidence) price their trades in `velocity/studies/paths.py`: numpy, with their own hold, trailing, bracket and limit-entry rules, not through `run()`.
  - No study strategy used the old `Strategy` interface, so none was ported.
  - S11-P06 replays a sample of each VH rule's trades through `run()` and reports the difference before Gate D relies on `paths.py`.

## What differs by mode

| | Backtest | Paper (S17) | Live (S16) |
|---|---|---|---|
| Clock | `SimClock`: forward only | `RealClock` | `RealClock` |
| Market view | stored bars, stated vintage | fresh bars, strict (versions known by now) | same as paper |
| Executor | `SimExecutor`: fills.py, costs.py, portfolio.py | IBKR paper (S13) | IBKR live (S13), under risk and the dollar cap |
| Holdings and cash | the simulated portfolio | **IBKR** (EX-1: IBKR is the truth for holdings) | **IBKR** |
| Earnings dates (ADR-019) | estimated from SEC 8-K releases only: no calendar before 2026-10-12 was saved | the saved calendar, counted from each fetch, else the estimate | same as paper |
| Prices | adjusted history, any decimal: no tick rounding | rounded to the contract's minimum tick at send (S13, PROPOSED; round 2, N7) | same as paper |
| Research known from (S06-P02) | the run's Drive upload time (`published` from `history.published`, S06-P04) when the file's bytes match the Drive listing, else the mirror's first-seen record | the mirror's first-seen record (`manifest.jsonl`, the mirror is its only writer) | same as paper |
| Fresh-report requests (RI-7) | none written (`NoRequests`) | written to the request list, delivered by Telegram (D19) | same as paper |

Research timing (INFERRED; Juno's S06-P04 review, should-fix 8): a replay counts a run from its Drive upload and decides at the close instant, so a run feeds the first close at or after its upload (`history.first_decision`). Paper and live count it from the mirror's record and decide after the close, once the research intake has run (`ARCHITECTURE.md` §3). So a replay is not early as a rule; the two differ both ways:
- **Later in a replay:** a run that reaches Drive between the close and the live intake is used that day live, but the next day in a replay. DFLI on 2026-10-05 (16:15 New York time) would be one. The intake's time is not fixed yet.
- **Earlier in a replay:** a run uploaded before the close that reaches the mirror only after the live intake is used a day earlier in a replay. TLX on 2026-09-30, 25 minutes before the close, is the one real run where this can matter.

Replay results state it.

## Parity tests

1. **Engine against an independent loop:** `tests/velocity/test_engine_runner.py`. The same rule, written as a plain loop, gives the same fills and the same cash to the cent. The S07-P06 spike did the same against NautilusTrader on real bars.
2. **Replay against paper (S17, daily):** the next morning, replay the paper day's inputs through `SimExecutor`:
   - inputs: the bars and research known at each close, taken from the decision ledger's `inputs`;
   - compare: the decision journals line by line (each `decision` line's action, legs and reasons, and each `risk_review` verdict);
   - expected: identical decisions. Fills may differ only in price and partial quantity, and every difference is listed with its cause (a real fill against the simulated one, a reject, a partial fill).
   - A decision mismatch is a defect. It stops promotion to S16 until explained.
3. **Fill realism (S17, weekly):** compare paper fills with `fills.py` and `costs.py` on the same orders. The gap feeds the slippage knob (ADR-002), which is changed only with this evidence.

## Rules that keep parity

- The strategy never reads the clock, files, the network or the broker directly. Everything comes through `Context`.
- Decisions are made only at the CLOSE event; orders are only worked at the OPEN.
- A `LookAheadError` in any mode is a defect, never caught and ignored.
