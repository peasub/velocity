# Configuration schema (ADR-002; S04-P10)

**Status:** PROPOSED. The loader and its tests are built in S12 (`velocity.config`). Revised 2026-10-12 after Juno's S04-P10 review (`docs/reviews/S04-P10_REVIEW_2026-10-12.md`: M1, M4, S1, S3, N1).

**Rules:**
- every key below is required unless it says "default";
- an unknown key, a wrong type or an out-of-range value refuses to start;
- money is a Decimal written as a string; every money limit and count is **> 0**;
- times are UTC.
- money must be finite: `Infinity` and `NaN` refuse to start, naming the key;
- paths are absolute or start with `~`;
- a mode file may not set a key whose "may differ by mode" is no and that has a `config/knobs.toml` default (`universe.*`, `research.stale_days`, `execution.*`): it refuses to start (ADR-002 rule 6).
- **Applies in:** the `broker`, `account` and `notify` sections apply only in PAPER, LIVE_READ_ONLY and LIVE. They are **forbidden** in `config/dev.toml` and `config/backtest.toml`: a mode file for DEV or BACKTEST that contains one refuses to start (those modes construct no broker object, ARCHITECTURE §2.1). The DEV and BACKTEST loader does not read `[account]` from the machine-local file.
- **Read-only is wiring, not a setting.** There is no `broker.read_only` key (ADR-016: "a flag is one setting away from sending"). LIVE_READ_ONLY is read-only because its wiring constructs no `BrokerWriter`; a `read_only` key in any file is an unknown key and refuses to start.
- **Broker ids are wiring identities, not tunable knobs** (PROPOSED): `broker.host`, `port` and `client_id` are OPERATOR settings checked by this schema, and are not counted in `config/knobs.toml` or its budget. `client_id = 17` is reserved for the read-only checks (`scripts/ibkr_check.py` `CLIENT_ID`).

## Mode files (`config/<mode>.toml`, committed)

| Section | Key | Type, unit | Range | Owner | Default | Applies in | May differ by mode |
|---|---|---|---|---|---|---|---|
| environment | mode | DEV, BACKTEST, PAPER, LIVE_READ_ONLY, LIVE | must equal the file and the command line | OPERATOR | none | all | yes, it is the mode |
| environment | data_dir | path | outside the repo | OPERATOR | none | all | no |
| broker | host | text | — | OPERATOR | none | PAPER, LIVE_READ_ONLY, LIVE | yes |
| broker | port | integer | 4002 in PAPER; 4001 in LIVE_READ_ONLY and LIVE | OPERATOR | none | PAPER, LIVE_READ_ONLY, LIVE | yes |
| broker | client_id | integer | 1–999, never 17 (read-only checks) | OPERATOR | none | PAPER, LIVE_READ_ONLY, LIVE | yes |
| market_data | delayed_ok | boolean | — | RESEARCH | default true | all | yes |
| universe | min_price, min_dollar_volume_20d | USD | > 0 | RESEARCH | `config/knobs.toml` | all | no |
| research | stale_days | days | 1–60 | RESEARCH | `config/knobs.toml` | all | no |
| strategy | (rules locked in S10) | — | — | RESEARCH | none until a study passes | all | no |
| portfolio | max_positions | integer | 1–20; ≤ 8 in DEV, BACKTEST and PAPER (requirements §7); ≤ 2 in LIVE and LIVE_READ_ONLY (D18) | RISK / OPERATOR in LIVE | none | all | yes |
| risk | max_position_pct | fraction | > 0 and ≤ 0.10; in LIVE and LIVE_READ_ONLY ≤ 0.50, derived in the D18 constant as $150 of $300 (`velocity.risk.ceiling`); the $150 ceiling still binds (S12-P01, accepted in Juno's review) | RISK / OPERATOR in LIVE | none | all | yes |
| risk | max_position_usd | USD | > 0; ≤ `total_capital_usd`; DEV, BACKTEST, PAPER ≤ 10% of `total_capital_usd` (requirements §7); LIVE ≤ $150 (D18) | RISK / OPERATOR in LIVE | none | all | yes |
| risk | planned_loss_per_trade_usd | USD | > 0; ≤ `max_position_usd`; DEV, BACKTEST, PAPER ≤ 0.5% of `total_capital_usd` (§7); LIVE ≤ $5 | OPERATOR | none | all | yes |
| risk | daily_halt_usd, total_halt_usd | USD | > 0; `daily_halt_usd` ≤ `total_halt_usd`; DEV, BACKTEST, PAPER ≤ 2% and ≤ 10% of `total_capital_usd` (§7); LIVE ≤ $15 and ≤ $50 | OPERATOR | none | all | yes |
| risk | total_capital_usd | USD | > 0; LIVE ≤ $300 (D18) | OPERATOR | none | all | yes |
| execution | slippage_bps, participation | bps, fraction | 0–100; > 0 and ≤ 1 | RESEARCH | `config/knobs.toml` | all | no |
| logging | level | DEBUG, INFO, WARNING | — | RESEARCH | default INFO | all | yes |
| persistence | ledger_path, journal_path | path | outside the repo, on the runtime host; one ledger file holds every record kind, `journal_path` is reserved and unused (S11-P07) | OPERATOR | none | all | yes |
| notify | telegram | boolean | a **check, not a knob**: must be true in PAPER and LIVE (D19); either value in LIVE_READ_ONLY | OPERATOR | none | PAPER, LIVE_READ_ONLY, LIVE | yes |

**The D18 ceiling** (`velocity.risk`, code): a LIVE value above any of the D18 numbers refuses to start, whatever the file says. Configuration may only tighten it.

**Requirements §7 outside the live test** (`velocity.risk.ceiling`, code; S12-P02, Juno's S12-P01 review round 2, S-R2-1): in DEV, BACKTEST and PAPER, each risk number is bounded relative to `total_capital_usd` by §7's paper column (one position 10%, planned loss 0.5%, daily halt 2%, total halt 10%, at most 8 positions), so a one-zero typo refuses to start instead of switching a halt off. The committed files sit exactly on these bounds. §7 is a PROPOSED draft; the team may set paper numbers inside it (requirements §8). The risk engine checks D18 again in LIVE and LIVE_READ_ONLY and §7 again in PAPER (`velocity.risk.limits`); in DEV and BACKTEST it takes any consistent limits, so a backtest wired in code (`Risk(limits=...)`) can model the $300 test; a mode file cannot, because the loader keeps it inside §7.

**LIVE_READ_ONLY uses LIVE's risk contract** (S1): in LIVE_READ_ONLY the `risk` and `portfolio` sections obey the D18 ceiling and must hash equal to `config/live.toml`'s (identical `risk_hash`); otherwise it refuses to start. Its recorded risk reviews then check the contract S16 will run, not a paper one.

## Machine-local settings (`~/velocity-data/settings.toml`, never in git)

The same closed-schema rule applies: an unknown section or key, for example a typo `[botdat]`, refuses to start the process that reads the file; it never falls back silently (S3).

| Section | Key | Type | Range | Owner | Read by | When missing |
|---|---|---|---|---|---|---|
| sec | user_agent | text | must contain a contact email | OPERATOR | `velocity.data.sources.sec` (research) | that source is skipped |
| botdata | source | path | an existing folder | OPERATOR | `scripts/mirror_botdata.py` (research) | the single Drive folder found, else none |
| account | allow_list | list of **full** IBKR account ids | each matches `^(DU\|U)\d+$`; non-empty in LIVE and LIVE_READ_ONLY; no `DU…` id in LIVE or LIVE_READ_ONLY (S12-P02) | OPERATOR | `velocity.config`, handed only to `velocity.risk`; PAPER, LIVE_READ_ONLY and LIVE only | LIVE and LIVE_READ_ONLY refuse to start |

**The account allow-list** (M1, ADR-002 rules 1, 2, 7):
- risk checks the connected account against it for every review (`velocity.risk.account`, S12-P02): PAPER needs a `DU…` account, and one of the listed `DU…` ids when the list names any; LIVE_READ_ONLY and LIVE need a `U…` account on the list. One file serves every mode today, so the loader does not refuse `U…` ids in PAPER; whether the file follows `data_dir` per mode is Rowan's open item (Juno's S12-P01 review round 2, S2 and data_dir);
- full account ids, held only here; **compared exactly** with `BrokerReader.account()` (never by a masked form, which keeps only the last digits and would let a second account under the same login pass);
- shown masked everywhere else (logs, ledger, Telegram, dashboard);
- never in git, so it is exempt from the CI check of OPERATOR values. Instead each start records its masked form (`redact.mask_account`) and an HMAC-SHA256 of the sorted list, keyed by the machine-local secret `velocity-receipt-key` (32+ characters; a non-empty allow-list without it refuses to start), in `config_loaded` (`docs/DATA_CONTRACTS.md` §3), and a change since the previous start writes `config_changed` and sends a Telegram alert.

**`config/*.local.toml`** is in `.gitignore` only as a mistake guard: the loader never reads it (ADR-002 rule 8).
