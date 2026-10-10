# loss_forensics.py (V1 `sidecar/trade_quality/loss_forensics.py`, commit a454538f) - REFERENCE ONLY

Verbatim copy (893 lines). Imports several V1 sidecar modules (fees, opportunity miner, trade
log, evidence time).

**What it is.** Beat-by-beat autopsy of taken losers (and dissection of missed windows): event
study aligned at the entry beat, MAE/MFE excursion with the peak reconstructed from the price
path (never from a known-corrupt ledger field), give-back fraction and peak-to-exit LATENCY,
read against a same-family winner control, with a pre-registered cause taxonomy. It locates and
measures; it never promotes.

**Pattern worth reusing.** Exit research judged against "hold to plan" and against winners of
the same setup; latency of protective exits relative to the favourable peak; corrupt-field
guard (recompute from raw path). For daily swing trades use daily/hourly bars as the path.

**V1-specific - do not copy.** Heartbeat CSV parsing, V1 ledger field names, ETH bps thresholds,
EXPL/OX07 exit names.
