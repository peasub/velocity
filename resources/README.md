# velocity-resources

Proven, tested, asset-independent building blocks extracted from the V1 crypto bot
(KuCoin ETH-USDT, repo `~/Documents/kucoin_bot_project`, commit `a454538f`) for
**Velocity 2.0** (daily-bar swing trading of SI2601-listed stocks through Interactive Brokers).

> **The rule: only proven, tested code lives here.** A module is admitted only if it ran in V1
> (live or in V1's research loop), its V1 tests passed on the unchanged V1 code, it was ported
> without V1/KuCoin/ETH coupling, and it passes this package's own tests, including
> known-answer and edge-case tests. Everything else is either in `reference_only/` (patterns,
> not importable) or excluded (see `EXTRACTION_REPORT.md`). V1 is evidence, not architecture:
> nothing here decides what Velocity trades.

286 tests pass (`python -m pytest tests -q`). Nothing in this package contacts a broker, an
exchange or the network.

## Catalogue

Status: **PORTED+TESTED** = proven in V1, ported, and covered here. "V1 proof" says what proved it.

| Module | Purpose | V1 provenance (a454538f unless noted) | V1 proof | Tests | Deps | Attach |
|---|---|---|---|---|---|---|
| `stats.study_stats` | Cluster (day/week/industry) bootstrap CI; Holm adjustment; anytime-valid betting e-process and sequential benefit/harm monitor (alpha/2 per side since 0.1.1) | `sidecar/trade_quality/study_stats.py` | V1 S183 tests (51 checks in file) + Audit+ use | 35 | stdlib | `from velocity_resources.stats import cluster_bootstrap_ci, holm, sequential_ship_monitor` |
| `stats.signal_combination` | Kakushadze-Yu signal-combination diagnostic with diagonal-shrinkage and equal / inverse-vol controls; future rows excluded before fitting | `research/signal_combination.py` | V1 tests 4/4 | 19 | numpy | `from velocity_resources.stats.signal_combination import diagnose` |
| `ml.walk_forward_gate` | Purged, embargoed, expanding walk-forward promotion gate (Brier skill vs base rate, pooled AND fold-mean AUC, stability); null-control model | `sidecar/ml_rebuild/walk_forward_gate.py` @ `1f63d70d` (deleted in `b6eeb764`, recovered from history) | V1 tests 10/10 on recovered code; V1's only ML promotion path | 26 | stdlib | `from velocity_resources.ml import evaluate_walk_forward, constant_base_rate_fit` |
| `indicators` | Decimal EMA, Wilder RSI (+ Cutler RSI), Wilder ATR (+ SMA ATR), true range, Bollinger bandwidth, Kaufman efficiency ratio, Wilder ADX/DI; float series (ER, BBW, ADX/DI), z-score, sigmoid | `indicators.py` (+ D0/D1 from `utils.py`) | live regime classifier; V1 math auditor 14 PASS (property checks only) | 28 | stdlib | `from velocity_resources.indicators import ema, rsi_wilder, atr_wilder, adx_wilder` |
| `data.closed_bars` | Closed-bar snapshots (look-ahead protection): closure judged at request start, contiguity, OHLCV sanity, tamper digest, identity/age checks; fixed-interval AND daily session bars with optional exchange calendar | `closed_candles.py` + `ox09_adaptive.assess` pre-checks | V1 tests 7/7 (+6 subtests) | 30 | stdlib | `from velocity_resources.data import build_snapshot, snapshot_usable` |
| `data.freshness` | Finite, non-future timestamp freshness (bad clock/budget never validates) | `sidecar/cache_freshness.py` | V1 tests 5/5 (+12 subtests) | 22 | stdlib | `from velocity_resources.data import cache_freshness, timestamp_freshness` |
| `persistence` | Atomic fsync'ed JSON writes (file + directory; `F_FULLFSYNC` on macOS since 2026-11-06), strict reader, and a durable store with an ENTRY FENCE (persistence failure blocks new risk) | `durable_json.py` + `state.py` (RNA-B03) | V1 tests 11/11 | 38 | stdlib | `from velocity_resources.persistence import DurableJsonStore, write_json` |
| `identity` | Canonical immutable ids (`ns-T003`, `ns-20261009-D001`), idempotent allocator with persisted high-water, never-renumber opportunity-window registry with integrity checker | `trade_identity.py`, `opportunity_identity.py` | V1 tests 13/13 + 12/12 | 36 | stdlib | `from velocity_resources.identity import SequenceAllocator, DaySequenceAllocator` |
| `money.quantize` | Decimal floor/ceiling to tick or lot; clean order strings | `utils.py` (q_down, q_up, to_str_q) | every V1 order price/size | 11 | stdlib | `from velocity_resources.money import q_down, q_up, to_str_q` |
| `ops.process_supervisor` | Managed child processes: spawn in own group, respawn with backoff, give-up, health census, clean shutdown, PID-reuse-safe recovery; opt-in duplicate sweep | `sidecar/process_supervisor.py` | V1 tests 50/50 | 20 | stdlib (POSIX) | `from velocity_resources.ops import ProcessSupervisor, ChildSpec, SupervisorPolicy` |
| `ui` (+ `examples/ui_demo.py`) | V1 dashboard design tokens + CSS, pills, bars, section/chart headers, stat-chip rows, context cards, hero card, metric-with-help, Altair theme and line / multi-line / signed (P&L) charts | `dashboard/dashboard.py` | months as the live operator desk | 26 (incl. headless run of the demo) | streamlit, altair, pandas | `from velocity_resources.ui import inject_css, hero_html, HeroPanel` |

Every module's docstring carries **PROVENANCE**, **CHANGES MADE IN EXTRACTION**, **KNOWN
LIMITATIONS** and its status. `CHANGELOG.md` lists every behaviour change; each bug fix names the
test that fails on the original V1 code.

## Install / attach

Python >= 3.11. The core has **no required dependencies**.

```bash
# from the Velocity project (editable, so fixes here are picked up):
pip install -e "~/Documents/velocity/resources"            # stdlib modules only
pip install -e "~/Documents/velocity/resources[stats]"     # + numpy for signal_combination
pip install -e "~/Documents/velocity/resources[ui]"        # + streamlit, altair, pandas
pip install -e "~/Documents/velocity/resources[dev]"       # everything needed to run the tests
```

Or copy the `velocity_resources/` folder into the new project; the stdlib modules are
self-contained (no V1 imports, no global state, no I/O at import time).

Run the tests and the demo from this folder:

```bash
python -m pytest tests -q
streamlit run examples/ui_demo.py      # sample data only
```

## Usage sketches

```python
from decimal import Decimal
from velocity_resources.data import build_snapshot, snapshot_usable
from velocity_resources.indicators import rsi_wilder, atr_wilder, adx_wilder

snap = build_snapshot(rows, "AAPL", as_of=request_started_epoch, limit=250,
                      session_starts=nyse_session_starts)        # daily bars, rows carry end_ts
ok, reason = snapshot_usable(snap, symbol="AAPL", now=now, max_snapshot_age_s=300,
                             max_close_age_s=4 * 86400)
closes = [b.close for b in snap.bars]
rsi = rsi_wilder(closes, 14)

from velocity_resources.stats import cluster_bootstrap_ci, sequential_ship_monitor
lo, hi, n_days = cluster_bootstrap_ci(trades, lambda r: sum(t["net_bps"] for t in r) / len(r),
                                      cluster_key="entry_date")
read = sequential_ship_monitor(net_bps_per_trade, baseline=-5.0, lo=-500.0, hi=500.0)

from velocity_resources.persistence import DurableJsonStore
from velocity_resources.identity import SequenceAllocator
store = DurableJsonStore("state/ids.json")
state = store.load()
if store.entry_blocker():                      # unreadable state: recover first, never overwrite
    raise SystemExit(store.entry_blocker())
alloc = SequenceAllocator.from_state(state, namespace="velocity") if state else SequenceAllocator("velocity")
trade_id = alloc.assign(order_ref)             # same order_ref -> same id, even after a restart
if not store.save(alloc.to_state()):
    ...  # do NOT submit the order: its identity is not durable yet
```

## Safety notes

- `ops.process_supervisor.sweep_unmanaged_duplicates` signals processes by command-line marker.
  It is opt-in, needs explicit markers of >= 12 characters, and should include a
  deployment-unique token. V1's automatic version killed unrelated processes (RNA-S07).
- `persistence.DurableJsonStore` refuses to overwrite a file it could not read; recover with
  `quarantine_unreadable()` (renames, never deletes).
- `stats` results are evidence, not permission: `signal_combination` always returns a HOLD
  verdict, the walk-forward gate is necessary but not sufficient, the sequential monitor never
  acts.

## Layout

```
velocity_resources/   stats/ ml/ indicators/ data/ persistence/ identity/ money/ ops/ ui/
tests/                286 pytest tests (V1 ports + known answers + regressions)
examples/ui_demo.py   Streamlit demo of the UI kit on sample data
reference_only/       verbatim V1 files kept for their patterns (not importable), one README each
CHANGELOG.md          every change vs V1, bug fixes with their failing-before tests
EXTRACTION_REPORT.md  what was included/excluded and why, V1 test results, follow-ups
```
