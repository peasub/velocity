# fill_simulator.py (V1 `fill_simulator.py`, commit a454538f) - REFERENCE ONLY (excluded)

Verbatim copy (180 lines) plus its V1 test (`test_fill_simulator.py`, 5 passed on unchanged
code). Stdlib only, never raises.

**What it is.** A Poisson-race estimate of P(a resting maker order fills within T seconds) from a
per-second trade-arrival rate and queue depth, with a crude "probability of reaching our price"
for orders behind the inside. V1 ran it LOG-ONLY (Phase C5); it was never calibrated against
actual fills and never drove a decision.

**Why it is not in the package.** It is an intraday queue model (seconds, level-1 depth) and does
not fit daily limit orders; `lambda * T / (depth / our_qty)` mixes units (trades x seconds divided
by a queue ratio); the "reach" term is a placeholder. V1's `backtest.py` (touch fills at the TP
price, entries at the next bar's open) is untested and coupled to V1 config, so it was not
extracted either.

**Recommended next candidate instead (new build, not extraction): a daily-bar fill model** with
written conservative rules - signals on the close of bar t act at bar t+1 (V1's next-open
convention); a buy limit fills only if the next bar trades THROUGH the limit (low < limit; a
touch is not a fill), at min(limit, open) when the bar gaps through; stops fill at the worse of
the stop and the open; when stop and target are both inside one daily bar, assume the stop hit
first; cap size by a fraction of the bar's volume; costs from IBKR commission reports. Calibrate
against IBKR paper fills before trusting it.
