# V1 lessons learned (S01-P02)

**Format:** each lesson cites its evidence in the research pack (`docs/research/V1_RESEARCH_2026-10-04/`, mainly `01_…` §9) and names the Velocity rule it creates. Rule IDs refer to `docs/VELOCITY_REQUIREMENTS.md`.

| # | Category | V1 lesson (evidence) | Velocity rule |
|---|---|---|---|
| 1 | Alpha / model | No intraday ETH edge: direction information was about 14 bps against 16–30 bps of costs. The only pass was daily long/flat momentum (`01_…` §9.1; `04_…`). | Daily swing horizon (SC-7); all results net of costs; long or flat (SC-1) |
| 2 | Features | Most features were noise at the decision horizon. 45 features missing at serve time made models unusable (`01_…` §9.2; `07_…`). | Known-at timestamps (DE-1); no model without purged walk-forward; ML only with enough data |
| 3 | Strategy | Results were made or lost after entry; exits mattered more than entry filters (`01_…` §9.3). | Default ATR trail plus time stop (OR-3); entry rules must beat "buy at next open" (OR-4) |
| 4 | Risk | Loss halts bound damage but create no skill. Hard gates never caused a loss (`01_…` §9.4). | Halts are protections, not strategy; risk is final (RK-1, RK-3) |
| 5 | Portfolio | A single symbol gave no diversification evidence (`01_…` §9.5). | Sector and portfolio limits are designed fresh (RK-2; requirements §7) |
| 6 | Execution | Partial fills, late fills and retries caused every P0; two fills on one exit must be impossible (`01_…` §9.6; `05_…`). | Intent written before every send; never re-send an unknown order; reconcile first (EX-1 to EX-3; ARCHITECTURE §5) |
| 7 | Data | 10% of ledger MFE rows were corrupt; P&L was not rebuilt from fills; a version bump lost history (`01_…` §9.7). | P&L from exact executions and commissions; an append-only, hashed ledger (ADR-001) |
| 8 | Monitoring | Silent degradation was worse than known degradation; frozen inputs looked alive; alarm fatigue (`01_…` §9.8). | Health states, freshness checks (`data.freshness`), the daily stop-presence check, few and meaningful alerts (DE-3, RK-4) |
| 9 | Infrastructure | A reboot wiped a temporary virtual environment; worktrees filled the disk; a process sweeper killed tests by name (`01_…` §9.9). | A pinned, persistent environment (hash-pinned requirements); a supervised runtime (`ops.process_supervisor`); no name-based process killing |
| 10 | Operations | Cut over only when flat; SIGINT left resting orders; the operator cleared remainders by hand (`01_…` §9.10). | Kill-switch policies (RK-3); startup reconciliation; exact, named instructions to the operator |
| 11 | Engineering | Giant files hid coupling; telemetry had side effects; a green gate was not full testing; settings sprawled (`01_…` §9.11). | Small typed modules; telemetry with no side effects; every test suite in CI; the knob budget (DE-4, ADR-002) |

**Also from the RAP folder** (`docs/research/GITHUB_AND_RAP_REVIEW.md` §5):
- V1's daily habit of "same-day changes … to improve tomorrow's live result" is not repeated. Settings change only with evidence (ADR-002).
- "ML only after 500+ ledger entries" is kept as a floor.
