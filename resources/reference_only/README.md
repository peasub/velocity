# reference_only/

V1 code kept for its **patterns**, not attachable to Velocity. Each folder holds a verbatim copy
from V1 commit `a454538f` (`exit_accounting/` also holds the 2026-10-10 revision, `ed25d9b4`) and a short README: what the code does, the pattern worth reusing,
and what is V1/KuCoin-specific. Nothing here is imported by `velocity_resources`, and pytest
does not collect it. Do not run these files: several import V1 modules that are not present and
some would act on a trading host.

| Folder | V1 path | Lines | Pattern worth reusing |
|---|---|---|---|
| `release_manager/` | scripts/release_manager.py | 2915 | build -> stage -> stopped activation -> start -> verify -> arm, with sealed hashed bundles |
| `runtime_evidence_sync/` | scripts/runtime_evidence_sync.py | 2227 | pull-only, receipt-bound evidence mirror with identity cross-binding |
| `ops/` | scripts/ops/ (4 tools, redacted host/user/key) | 523 | managed cutover chain, strict preflight, quiet window, independent raw recount |
| `preship_replay/` | sidecar/trade_quality/preship_replay.py | 669 | four pre-ship questions with a compulsory opposite-side control |
| `worker_block_grade/` | sidecar/trade_quality/worker_block_grade.py | 296 | grade what a filter refuses, with mirror, baseline and a pre-registered bar |
| `input_signal_meter/` | sidecar/trade_quality/input_signal_meter.py | 327 | IC per input with family-wise correction, halves and a fee bar |
| `loss_forensics/` | sidecar/trade_quality/loss_forensics.py | 893 | MAE/MFE autopsy of losers against a winner control; exit latency |
| `exit_accounting/` | exit_accounting.py (a454538f, 429; ed25d9b4, 490) | 429 / 490 | durable exactly-once exit outbox reconciled to physical fills |
| `margin_debt_cleanup/` | margin_debt_cleanup.py | 275 | journalled broker mutation; never retry an ambiguous submission |
| `audit_loop_census/` | scripts/audit_loop_census.py | 176 | the review process measuring itself |
| `fill_simulator/` | fill_simulator.py (+ its V1 test) | 315 | excluded from the package; README specifies a daily-bar fill model instead |
