# preship_replay.py (V1 `sidecar/trade_quality/preship_replay.py`, commit a454538f) - REFERENCE ONLY

Verbatim copy (669 lines). Imports V1 `sidecar.fee_defaults`; will not run outside V1.

**What it is.** The harness V1 required before any live-path change (S98, after V8.32 shipped
three defects visible in existing data). On the bot's own heartbeat tape it asks four questions:
1. would it ever fire? 2. would it survive the known gate wall? 3. would it have made money under
the live exit contract? 4. is that direction or noise - the **opposite-side control**, which the
API makes compulsory. Failing 1 or 2 is `DEAD_ON_ARRIVAL`; there is deliberately no
"ship as edge" verdict - a pass buys a bounded probe, never a promotion.

**Pattern worth reusing.** The four questions and the compulsory mirror control, for every
Velocity strategy change (equity analogue of the mirror: matched-benchmark and random-entry
controls). Entries only at timestamps the system actually evaluated (no hindsight window opens).
Gate-wall replay is a LOWER bound on blocking.

**V1-specific - do not copy.** 20-second heartbeat parsing, ETH bps constants, OX09/MTF gate
names, the ride contract's exit parameters.
