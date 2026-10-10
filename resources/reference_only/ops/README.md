# scripts/ops (V1 commit a454538f) - REFERENCE ONLY

Copies of four V1 operator tools plus V1's own index (`V1_OPS_README.md`). **Redacted:** the
runtime host's IP address, its user name and the SSH key file name were replaced with
`<runtime-host>`, `<runtime-user>` and `<ssh-key-name>`; nothing else was changed
(`raw_recount.py` is byte-identical to V1). The tools V1's index mentions but which are not
copied (`exchange_truth.py`, `fee_truth_check.py`, `kcs_ledger_check.py`, `process_metrics.py`)
are KuCoin-specific.

## managed_cutover.py (232 lines, stdlib)
The whole managed chain from the dev Mac to a STAGED release: read the running identity ->
optional quiet-window wait -> strict preflight + identity-bound SIGINT of the exact verified
process -> wait for exit -> stopped preflight -> activate -> start in a host-LOCAL terminal (the
24/7 process must never be owned by an SSH session) -> verify-live + arm within 180 s -> verify
armed. Distinct exit codes per failure stage; `--dry-run` only reads.
**Reuse:** the staged chain, identity binding, exit-code contract. **V1-specific:** osascript
Terminal start, V1 paths and log names.

## cutover_preflight.py (112 lines; imports V1 client/config/release_startup_guard)
Strict read-only preflight run ON the runtime host: arm identity, local state FLAT with no
pending settlement, no pause/cooldown/loss latch, fresh FLAT heartbeat, strictly FLAT exchange
truth, funds above dust with no liability. Only with `--stop`, and only after every check
passed, the exact verified PID receives SIGINT. **Reuse:** "check everything, then act once on
the exact identity". **V1-specific:** every KuCoin check.

## quiet_window.py (51 lines, stdlib)
`quiet_verdict(lines, now, window=600, min_beats=5)`: at least 5 heartbeats in the window, all
`mode=FLAT`, no ENTRY_/EXIT_/ACCOUNTING lines -> QUIET. The strict preflight stays the authority;
this only avoids interrupting activity. **Reuse:** for Velocity deploy outside market hours or
when no order is working. **V1-specific:** log line format.

## raw_recount.py (128 lines, stdlib)
Independent recount of the trade scoreboard from raw ledger CSVs, importing NO producer code
(S186: an independent recount caught a counting error in the producer). **Reuse:** every
headline number gets a second, independent implementation. **V1-specific:** ledger columns and
the 90% TP-fill completion rule.
