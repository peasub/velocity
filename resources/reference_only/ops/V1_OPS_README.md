# scripts/ops — MacBook operator tools (Claude → Codex handoff, S191)

Reusable, version-free replacements for the per-release helper copies that lived in
`~/kucoin-audit-deliverables/2026-09-27-s175/` (`cutover_preflight_v9xx.py`, `cutover_v9xx.sh`,
`deploy_v9xx_when_quiet.sh`, `quiet.py`). Nothing here is imported by the bot. Full runbook:
vault `other/claude-codex-runbook.md`.

| Tool | Where it runs | What it does |
|---|---|---|
| `managed_cutover.py NEW [--dry-run] [--wait-quiet]` | MacBook | The whole managed chain to a STAGED release: identity → (quiet) → strict preflight + identity-bound SIGINT → stopped preflight → activate → iMac-local Terminal start → verify-live + arm-live (≤180 s) → entry authority → verify-armed. `--dry-run` only reads. |
| `cutover_preflight.py` | iMac (runtime venv, via stdin) | Strict read-only preflight. With `--pid --nonce --stop`, it sends SIGINT only after every check passes. It reads the running release from `current` + `P5/runtime_applied_config.json`. |
| `quiet_window.py` | iMac (via stdin) | 10 quiet FLAT minutes (≥5 FLAT beats, no ENTRY_/EXIT_/ACCOUNTING lines)? |
| `exchange_truth.py` | iMac (runtime venv, via stdin) | Read-only flat truth + every balance the bot's key sees (spot vs isolated margin). |
| `raw_recount.py SNAPSHOT/runtime` | MacBook | Independent scoreboard recount and settlement-stall scan for a raw-verification receipt. |
| `fee_truth_check.py` | iMac (runtime venv, via stdin) | What KuCoin charged on every trade's fills since V9.35 (GET only). |
| `kcs_ledger_check.py` | iMac (runtime venv, via stdin) | KCS wallet + fee ledgers (USDT refunded, KCS at 20% off = 16 bps real), GET only. |
| `process_metrics.py RUNS_DIR` | MacBook | CORE-skip process metric over the archived iMac Audit+ runs (19A process-control input). |

The standing operator authority covers deploys after a passing release gate. It never covers a
failed gate, a widened `--max-age-sec`, or any manual order, cancellation, repayment, transfer or
state edit; those belong to the operator.

## Release sequence

1. Run the release gate:
   `/private/tmp/velocity-dashboard-preview-venv/bin/python3 -I -S scripts/release_gate.py`
2. Build from a clean worktree at the exact commit:
   `<venv> -I -S scripts/release_manager.py build --repo-root <worktree> --output-dir ~/kucoin-release-artifacts/<tag>`
3. Copy the three artifacts to `<runtime-user>@<runtime-host>:/Users/<runtime-user>/kucoin-managed-deploy/incoming/` and compare their sha256.
4. Stage on the iMac:
   `ssh … "/usr/bin/python3 -I -S incoming/kucoin_bot_<SHA>.release_manager.py stage --bundle … --manifest … --manifest-sha256 <M> --deploy-root /Users/<runtime-user>/kucoin-managed-deploy --runtime-root /Users/<runtime-user>/Desktop/kucoin_bot_project"`
5. Check the cutover read-only:
   `python3 scripts/ops/managed_cutover.py <SHA> --dry-run`
6. Cut over under `caffeinate` (the MacBook must stay awake):
   `nohup caffeinate -i -s python3 scripts/ops/managed_cutover.py <SHA> --wait-quiet > cutover.log 2>&1 &`
