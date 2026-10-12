# V1 forensic audit (S01-P01, S01-P04)

**What V1 is:** the KuCoin ETH-USDT crypto bot (`~/Documents/kucoin_bot_project`, 650 commits up to 2026-10-10). It is evidence, not code to run (AGENTS.md; D15).

**Sources:** the research pack `docs/research/V1_RESEARCH_2026-10-04/`:
- `01_…` lessons and triage;
- `04_…` performance;
- `05_…` core trading path;
- `06_…` sidecars;
- `13_…` versions and incidents.

**Result** (research `04_…`, PROVEN there): 353 trades, gross −6.6 bps a trade before costs. There was no intraday ETH edge.

**S01-P03:** re-running V1's own audit tool is DEFERRED. AGENTS.md forbids running V1 code, so research `04_…`'s figures stand.

## Component dispositions

**KEEP** = the idea and tested code (through `resources/`). **REWRITE** = the idea, rebuilt for equities. **RESEARCH** = useful concept, parameters unproven. **REMOVE** / **ARCHIVE** = not carried over.

| V1 component | Disposition | Evidence | Velocity home |
|---|---|---|---|
| Study maths: day-cluster bootstrap, Holm, e-process | KEEP | `01_…` §10; ported with tests | `resources/stats.study_stats` → `velocity.studies` |
| Signal-combination diagnostic | KEEP (a challenger diagnostic) | `01_…` §10; `03_…` | `resources/stats.signal_combination` |
| Pre-registration, study, ship, fix and lesson registries | KEEP (simpler schemas) | `01_…` §10 | studies and DECISIONS |
| Canonical trade and opportunity identity | KEEP | `01_…` §10 | `resources/identity` → execution and ledger |
| Durable state store and entry fence | KEEP | `01_…` §10 | `resources/persistence` → ledger |
| 5 hard gates | KEEP (concept) | never caused a loss (`01_…` §5) | risk kill switch and reconciliation gating (RK-3, EX-3) |
| Managed release chain and quiet-window cutover | REWRITE (pattern) | safe cutovers (`06_…`) | operations runbook (S18) |
| Evidence sync (pull-only) | REWRITE | `06_…` | ops tooling |
| Exact-fill settlement and fill reconciliation | REWRITE for IBKR | concept proven (`05_…`) | `velocity.reconcile` |
| Family scoreboard (counterfactual candidate pricing) | REWRITE | the most useful research instrument (`01_…` §10) | the candidate scoreboard; NO TRADE outcomes (OR-6) |
| Exit stack (TP, trail, stall-cut, give-back) | RESEARCH | parameters were ETH-intraday (`05_…`) | S08 exit study (VH-02) |
| Streamlit desk | RESEARCH / REWRITE | design in `12_…` | `resources/ui` → S15 dashboard |
| ORCH V2 EV ranker | REMOVE | learned only from its own fills (`01_…` §10) | none |
| Workers, regime DMI, OX stack | REMOVE | no edge (`04_…`) | none |
| MiroFish, MacroPulse, PSYCH, Hawkes, OU, OBI sidecars | REMOVE | measured noise (`06_…`) | none |
| ML models (reject, PS4d, ML37/39) | REMOVE | never passed the chronological gate (`07_…`) | none |
| KuCoin client, margin, borrow/repay, KCS fees | REMOVE (crypto-only) | `05_…` | none |
| Audit+ contract, 24-agent council, meetings | ARCHIVE | cost more than it gave (`08_…`) | keep the 5 disciplines and the review scorecard |

## Crypto-only assumptions: quarantined, never in Velocity (S01-P04)

- 24/7 sessions. Velocity uses the XNYS calendar, with halts, auctions and holidays (DE-1).
- One symbol with a string ID. Velocity uses contract identity (ISIN/CUSIP to IBKR contract), share classes, corporate actions and ticker changes.
- Isolated margin, borrow/repay, dust, and the KCS fee wallet. Velocity is a cash account, long or flat (SC-1, SC-4).
- Maker/taker fees in bps. Velocity uses IBKR Fixed per-share commissions, the $1 minimum, and spread (SC-4).
- 5-second heartbeats, 15-minute horizons and ETH volatility constants (40/80/200 bps stops). Velocity uses daily bars and volatility-scaled stops (SC-7, OR-3).
- Symmetric short selling. Velocity is long or flat.

## Reuse list (S01-P04)

- **Every `resources/` module is asset-independent:**
  - no V1, KuCoin or ETH imports;
  - no network access;
  - 286 tests pass (`resources/README.md`, `EXTRACTION_REPORT.md`).
- **The modules:** `indicators`, `data.closed_bars`, `data.freshness`, `persistence`, `identity`, `money.quantize`, `stats.*`, `ml.walk_forward_gate`, `ops.process_supervisor`, `ui`. Where each plugs in: `docs/ARCHITECTURE.md` §4.
- **Not ported, schema examples only:** the V1 registries (`STUDY_REGISTRY`, `LOOP_LESSONS`, `FIX_REGISTER`, `SHIP_LEDGER`) and the vault's decision-stage split (`Audit+Core` §3–§6).
