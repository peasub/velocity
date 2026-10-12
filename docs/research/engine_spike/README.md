# Engine spike: NautilusTrader vs a home-built daily engine (S07-P06, 2026-10-12)

**Authors:** 📐 Rowan (architect) and 🔧 Kai (senior developer), Dream Team.

**Question (ADR-006):** should Velocity adopt NautilusTrader, or build a small daily engine of its own?

## Setup

- **Rule** (`rule.py`, the same in both): at each close, hold a stock when its close is above its 20-day average, otherwise be flat. Trade at the next open.
  - Size: floor(10,000 / close) shares.
  - Costs: IBKR Fixed, USD 0.005 a share, at least USD 1.00, at most 1% of the trade value.
- **Data:** daily IBKR bars from the local store (`export_bars.py`) for LHX, VRT, ETN and PACB, 2025-09-01 to 2026-10-09; trading from 2025-10-01.
- **Engines:**
  - `home.py`: one loop with Decimal throughout;
  - `nt.py`: NautilusTrader 1.231.0 (LGPL-3.0), cash account, NETTING.

## Results (PROVEN, both runs on 2026-10-12)

| | Home-built | NautilusTrader |
|---|---|---|
| Fills | 159 | 159, **identical** (date, stock, side, quantity, price, commission) |
| Commissions | USD 1,100.35 | USD 1,100.35 |
| Final cash | USD 83,714.61 | USD 83,714.61 |
| Lines of code | 38 | 90 |
| Run time | 3 ms | 215 ms (plus engine start-up) |
| Install size | nothing new | 760 MB virtual environment |

## What the spike found

1. **Parity is possible.** With care, NautilusTrader reproduces the home-built engine to the cent.
2. **Next-open fills need a workaround in NautilusTrader.** On daily bars, a market order sent at the close fills at that close. Filling at the next open needed an extra trade tick at each open.
3. **Hidden fill traps.** The first NautilusTrader run gave a one-tick slippage and doubled the minimum commission on every trade. Only 1 share was offered at the open tick, so each order filled in two parts and paid the USD 1 minimum twice. Nothing warned about it. A home-built engine states its fill rule in a few lines that are easy to review.
4. **NautilusTrader's real strength is its live path:** an IBKR adapter, an order state machine and reconciliation. Velocity needs these in S13–S14, and that is where its value would show. A daily strategy with a few orders a week does not need its event machinery.
5. **Costs of adopting it:** a 760 MB dependency, a Rust/Cython core that is hard to debug, the LGPL-3.0 licence, and pandas deprecation warnings on Python 3.14.

## Verdict

**Build the home-built daily engine (S07)**, as ARCHITECTURE §1 planned. Keep NautilusTrader as:
- an optional, local cross-check of S07's fill rules (`nt.py` is the starting point);
- a candidate again in S13-P01, the order-path decision.

Recorded in `docs/DECISIONS.md` (ADR-006).

**To reproduce:**

```
python docs/research/engine_spike/export_bars.py <folder>
python docs/research/engine_spike/home.py <folder>
<venv with nautilus_trader==1.231.0>/bin/python docs/research/engine_spike/nt.py <folder>
```

Copy `rule.py` into `<folder>` first. The bars come from the local store and never go to git.
