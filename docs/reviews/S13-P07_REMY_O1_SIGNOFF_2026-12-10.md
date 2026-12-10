# S13-P07 · O-1 sign-off: the cost of SPR-1's noise (Remy, trading desk)

- **By:** remy (Remy, senior trader), 2026-12-10, cloud cycle. **Status: PROPOSED** until Juno checks it. This is a review only. I changed no code, design or ADR, made no IBKR connection and placed no order.
- **Read:** design §1, §2.2 SPR-0 to SPR-2, §4 A1 and §4.1 O-1 (`docs/designs/S13-P07_F2_F3_DESIGN_2026-12-09.md`); Juno's round 1, P2-1; `engine.py:1582-1626` (`_size`); `costs.py`; `config/{live,paper}.toml`; `knobs.toml` `stop_slippage_bps`.
- **Method (my own scratch re-run; not committed):** Juno's model, an efficient random walk with 390 trades a day at mid ± s/2, 21 sessions and 4,000 trials a cell. I ran it at σ 1.5%, 2% and 4%, with true spreads from 0.02% to 3%, over three variants:
  - (i) her model as it is;
  - (ii) 25% of the daily variance overnight;
  - (iii) as (ii), with the open and close printed at the mid, as auction crosses are.

  EDGE is the authors' reference code (`bidask/python/bidask/edge.py`; formula PROVEN by citation), signed. My CHL numbers reproduce hers: at σ 2% and 0.05%, p90 is 1.16% against her 1.19%, and SPR-1 binds in 47.8% against her 48%.

## Choice: (b) for SPR-1; SPR-2 keeps the point estimate; (c) run here, EDGE not adopted (PROPOSED)

- **SPR-1** prices the stop's sale from the one-sided lower bound: `lower = sqrt(max(0, 4 × (mean_product − 2 × se)))`. It is rounded up to 0.0001 like `raw`, then floored at one tick. The stop's slippage is `max(stop_slippage_bps, lower / 2 × 10 000)`.
- **SPR-2** stays as designed: the point `estimate > d`. The record keeps both values and says which rule used which.
- **Known answers do not move.** On S1's constant-range bars and on flat bars, every product is equal, so `se = 0` and `lower = estimate`. So S1-S3, S5 and S7 hold as written. Kai adds one test with noisy bars (`se > 0`) showing that SPR-1 uses `lower` and SPR-2 uses `estimate`.

## Evidence (PROVEN by my simulation under the estimators' model; accuracy on real SI2601 names UNVERIFIED)

The two columns are the share of trials in which SPR-1 binds. Variant (ii), at σ 2% / σ 4%:

| form | true spread 0.05% | true spread 1.00% |
|---|---|---|
| (a) CHL point | 47.9% / 49.1%; adds 35 / 79 bps on average when it binds | 75% / 59% |
| (b) CHL lower bound | 2.1% / 2.6% | 9.9% / 3.9% |
| (c) EDGE point | 48.9% / 49.8%; adds 23 / 56 bps | 87% / 64% |
| EDGE lower bound | 4.3% / 5.9% | 25% / 8.9% |

- **EDGE's edge depends on the model.** With no overnight move (variant i) it is much quieter: at 0.05% it binds 30-45% and adds only 5-14 bps. With 25% of the variance overnight, which is typical for US stocks (INFERRED), it is barely better than CHL. It is not worth delaying F2 for.
- **Auction prints blind both estimators.** The high-low midpoint cancels the spread, so the spread is read only from the bounce in the open and close (INFERRED, algebra). In variant (iii):
  - a true 3% spread reads as a median of 0.00-0.18%;
  - every form binds at its noise rate (CHL point about 49%, lower bound about 3%), whatever the true spread.

  Real US opens and closes are auction crosses printed near the mid (INFERRED, market structure). So real data sits somewhere between variants (ii) and (iii) (UNVERIFIED).
- **SPR-2 against entry.v1's 3×ATR stop** (median stop distance 6.9-27%): 0 false vetoes in all 42 cells of every variant.

## Why (desk view)

- **What the universe trades at.** Names priced from $5 with at least $5M of daily dollar volume quote a few bps to a few tens of bps in regular hours. A true spread of 1% or more is rare outside halts and news (INFERRED, practitioner).
- **What a stop really pays.** It is the gap through the stop plus the wide spread of the opening minutes, which is when a gapped GTC STP fills. `stop_slippage_bps` is the right place for that cost, set from S17's trigger-against-fill data (its evidence text already says so).
- **Why not (a).** The point estimate cannot see spreads at this size. It adds a random size cut to about half of all entries, and the cut is larger on more volatile names: a volatility haircut nobody designed or tested. It also runs in every backtest (DE-4).
- **Why (b).** It adds slippage only where the bars show a wide market beyond about 2 standard errors. Otherwise the knob stands.
- **The rule only tightens.** Against today's code (no SPR), every option is stricter, so nothing built is weakened.

## Practical consequence

- **D18 ($5 planned loss), where today's size is 1 share** (σ 2%, $30): (a) pushes 3.9-6.1% of entries to 0 shares, and (b) 0.0-0.1%. At $10 (3 shares), (a) cuts 5-6.5% of entries and (b) 0.1%.
- **Paper ($1,500):** (a) shrinks 45-50% of entries and loses 1.4-1.8% of all shares; (b) shrinks 2-3% and loses at most 0.1%.
- **What (b) gives up.** On a name with a true 1% spread it prices the stop's sale only 4-10% of the time. The planned loss is then about 2-3% low (40 bps of extra half-spread against a 12-18% stop distance; INFERRED arithmetic), which is small next to the gap risk the planned loss already leaves out (my S11-P08 finding 1).
- **Not caused by SPR.** At D18, σ 4% names at $20 or more already size to 0 shares (my S11-P08 finding 2).
- **The largest unknown blocker is SPREAD_UNKNOWN (O-4), which nobody has counted.**

## For Juno, and routed

- **The `2`: method, in my reading; Juno classifies.**
  - It is a fixed one-sided convention (about 97.7%), not tuned. Its measured false-bind rate, 2.0-3.1% on true spreads up to 0.2%, matches that level.
  - It is of the same kind as `SPREAD_SESSIONS`: Juno's A4 ruling makes the estimator and its rounding method.
  - I propose a constant `SPREAD_LOWER_BOUND_SE = 2` in `spread.py`, pinned by a test.
  - If it is ruled a knob, my fallback is (a) as designed (strict, with this cost stated), not the 25th knob slot.
- **Rowan (text):**
  - SPR-1's form and the record's two values;
  - the auction-print caveat in A1 and in ADR-020's Evidence: SPR-2's cover of §53 may be weaker than it reads.
- **Sage (S17):** are IBKR's daily `TRADES` open and close the official auction prints? (UNVERIFIED)
- **S17 calibration:** compute EDGE, signed only, offline from the stored OHLC, beside the quotes. The reference code's default `sqrt(|s2|)` bound 57-88% of trials on a 0.02% spread at σ 2-4%.

Signed: remy (🎯 Remy · Senior trader), 2026-12-10.
