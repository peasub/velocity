# input_signal_meter.py (V1 `sidecar/trade_quality/input_signal_meter.py`, commit a454538f) - REFERENCE ONLY

Verbatim copy (327 lines). Imports V1 `audit_discipline` and `preship_replay`.

**What it is.** "Signal or noise?" for every directional input (S171/S173): forward returns at
fixed horizons on non-overlapping samples (spaced one horizon apart), Spearman IC overall and in
both chronological halves, the mean return of following the sign with its standard error, and
an IC z-score that must clear the **Bonferroni critical value for the whole family**
(inputs x horizons). SIGNAL also needs |mean| > 2 SE with the same sign in both halves;
`CLEARS_FEE` marks a signal whose gross effect exceeds the measured round-trip cost.

**Pattern worth reusing.** The family correction was added after a random synthetic input passed
the uncorrected rule - keep the synthetic negative control. Non-overlapping sampling, both
halves, and "below the fee cannot pay for a trade however it is weighted". Velocity: run it on
daily features with 1/5/10-day horizons and cluster by date.

**V1-specific - do not copy.** The 9 V1 inputs (MiroFish, PSYCH, MTF bias...), V1 telemetry bus
schema, 15m/60m/4h horizons.
