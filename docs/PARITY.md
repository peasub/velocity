# Backtest, paper and live parity (S07-P05)

**Why:** V1's replay results drifted from live behaviour (research `01_…` §9.6, §9.11). Velocity runs **one strategy object through one loop** in every mode (ADR-006), so the modes can differ only where the outside world differs.

## What is shared

- `velocity/engine/runner.py` `run()`:
  - at each OPEN, the executor works the orders decided at the previous close;
  - at each CLOSE, the strategy decides from what `MarketView` shows;
  - every decision is journaled before it reaches the executor.
- The strategy depends only on:
  - `Context`: session, time, `MarketView`, holdings and cash;
  - `OrderRequest`: side, kind, quantity, limit, stop or trail, and a reason.
  It never sees which executor it runs on.

## What differs by mode

| | Backtest | Paper (S17) | Live (S16) |
|---|---|---|---|
| Clock | `SimClock`: forward only | `RealClock` | `RealClock` |
| Market view | stored bars, stated vintage | fresh bars, strict (versions known by now) | same as paper |
| Executor | `SimExecutor`: fills.py, costs.py, portfolio.py | IBKR paper (S13) | IBKR live (S13), under risk and the dollar cap |
| Holdings and cash | the simulated portfolio | **IBKR** (EX-1: IBKR is the truth for holdings) | **IBKR** |

## Parity tests

1. **Engine against an independent loop:** `tests/velocity/test_engine_runner.py`. The same rule, written as a plain loop, gives the same fills and the same cash to the cent. The S07-P06 spike did the same against NautilusTrader on real bars.
2. **Replay against paper (S17, daily):** the next morning, replay the paper day's inputs through `SimExecutor`:
   - inputs: the bars and research known at each close, taken from the decision ledger's `inputs`;
   - compare: the decision journals line by line (security, side, kind, quantity, limit or stop, reason);
   - expected: identical decisions. Fills may differ only in price and partial quantity, and every difference is listed with its cause (a real fill against the simulated one, a reject, a partial fill).
   - A decision mismatch is a defect. It stops promotion to S16 until explained.
3. **Fill realism (S17, weekly):** compare paper fills with `fills.py` and `costs.py` on the same orders. The gap feeds the slippage knob (ADR-002), which is changed only with this evidence.

## Rules that keep parity

- The strategy never reads the clock, files, the network or the broker directly. Everything comes through `Context`.
- Decisions are made only at the CLOSE event; orders are only worked at the OPEN.
- A `LookAheadError` in any mode is a defect, never caught and ignored.
