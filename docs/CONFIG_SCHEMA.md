# Configuration schema (ADR-002; S04-P10)

**Status:** PROPOSED. The loader and its tests are built in S12 (`velocity.config`).

**Rules:**
- every key below is required unless it says "default";
- an unknown key, a wrong type or an out-of-range value refuses to start;
- money is a Decimal written as a string;
- times are UTC.

| Section | Key | Type, unit | Range | Owner | Default | May differ by mode |
|---|---|---|---|---|---|---|
| environment | mode | DEV, BACKTEST, PAPER, LIVE_READ_ONLY, LIVE | must equal the file and the command line | OPERATOR | none | yes, it is the mode |
| environment | data_dir | path | outside the repo | OPERATOR | none | no |
| broker | host | text | — | OPERATOR | none | yes |
| broker | port | integer | 4002 (paper) or 4001 (live), matching the mode | OPERATOR | none | yes |
| broker | client_id | integer | 1–999, never 17 (read-only checks) | OPERATOR | none | yes |
| broker | read_only | boolean | must be true in LIVE_READ_ONLY | OPERATOR | none | yes |
| account | allow_list | list of masked ids, kept in machine-local settings | non-empty in LIVE | OPERATOR | none | LIVE only |
| market_data | delayed_ok | boolean | — | RESEARCH | default true | yes |
| universe | min_price, min_dollar_volume_20d | USD | > 0 | RESEARCH | `config/knobs.toml` | no |
| research | stale_days | days | 1–60 | RESEARCH | `config/knobs.toml` | no |
| strategy | (rules locked in S10) | — | — | RESEARCH | none until a study passes | no |
| portfolio | max_positions | integer | 1–20, and ≤ 2 in LIVE (D18) | RISK / OPERATOR in LIVE | none | yes |
| risk | max_position_pct, max_position_usd | fraction, USD | ≤ 0.10; LIVE ≤ $150 (D18 ceiling) | RISK / OPERATOR in LIVE | none | yes |
| risk | planned_loss_per_trade_usd | USD | LIVE ≤ $5 | OPERATOR | none | yes |
| risk | daily_halt_usd, total_halt_usd | USD | LIVE ≤ $15 and ≤ $50 | OPERATOR | none | yes |
| risk | total_capital_usd | USD | LIVE ≤ $300 (D18) | OPERATOR | none | yes |
| execution | slippage_bps, participation | bps, fraction | 0–100, 0–1 | RESEARCH | `config/knobs.toml` | no |
| logging | level | DEBUG, INFO, WARNING | — | RESEARCH | default INFO | yes |
| persistence | ledger_path, journal_path | path | outside the repo, on the runtime host | OPERATOR | none | yes |
| notify | telegram | boolean | true in PAPER and LIVE (D19) | OPERATOR | none | yes |

**The D18 ceiling** (`velocity.risk`, code): a LIVE value above any of the D18 numbers refuses to start, whatever the file says.
