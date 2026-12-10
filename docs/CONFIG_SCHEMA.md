# Configuration schema (ADR-002; S04-P10)

**Status:** PROPOSED. The loader and its tests are built in S12 (`velocity.config`). Revised 2026-10-12 after Juno's S04-P10 review (`docs/reviews/S04-P10_REVIEW_2026-10-12.md`: M1, M4, S1, S3, N1). Revised 2026-10-28 by Rowan (shared `data_dir`, fixed machine-local path, allow-list split by kind; PROPOSED until Juno reviews).

**Rules:**
- every key below is required unless it says "default";
- an unknown key, a wrong type or an out-of-range value refuses to start;
- money is a Decimal written as a string; every money limit and count is **> 0**;
- times are UTC.
- money must be finite: `Infinity` and `NaN` refuse to start, naming the key;
- paths are absolute or start with `~`;
- a mode file may not set a key whose "may differ by mode" is no and that has a `config/knobs.toml` default (`universe.*`, `research.stale_days`, `execution.*`): it refuses to start (ADR-002 rule 6).
- every start, in every mode, refuses when a `config/knobs.toml` knob with a `code` reference has a value not numerically equal to the constant it names, with one error naming every such knob, its value, the constant and its reference; a knob with neither a `code` nor a `ceiling` reference, or both, or a `code` reference that is not `velocity.<module>:<attribute>` (no part starting with `_`) or cannot be read, or a constant that is not a number (text included), refuses too. The `ceiling` knobs (`live_*`) are not compared; only those five carry a `ceiling`, each exactly `velocity.risk.ceiling:D18.<name>`, and any other `ceiling` refuses (Juno's S14-P01 K1 review, F1). A knob therefore changes only with its constant, in one commit; nothing turns the check off (ADR-002 rule 6, change of 2026-12-10; built in S14-P01: `_check_code_knobs` in `velocity.config.loader`, tests in `tests/velocity/test_config_code_knobs_s14p01.py`).
- a key whose "may differ by mode" is no and that has no knob default (today only `environment.data_dir`) must be equal in all five committed mode files: at every start the loader reads that key from each `config/<mode>.toml` and refuses to start, naming both files and the key, when any differs or is missing. Paths are compared after `~` expansion, not as text (Rowan, 2026-10-28; PROPOSED until Juno reviews; built in S12-P02: `SHARED_ACROSS_MODES` in `velocity.config.loader`, tests in `tests/velocity/test_config_s12p02.py`). So **every start reads all five mode files**: a missing or broken `config/dev.toml` also stops PAPER and LIVE from starting. That fails closed on purpose; fix the named file (Juno's S12-P02 review, N5).
- **Applies in:** the `broker`, `account` and `notify` sections apply only in PAPER, LIVE_READ_ONLY and LIVE. They are **forbidden** in `config/dev.toml` and `config/backtest.toml`: a mode file for DEV or BACKTEST that contains one refuses to start (those modes construct no broker object, ARCHITECTURE §2.1). The DEV and BACKTEST loader does not read `[account]` from the machine-local file.
- **Read-only is wiring, not a setting.** There is no `broker.read_only` key (ADR-016: "a flag is one setting away from sending"). LIVE_READ_ONLY is read-only because its wiring constructs no `BrokerWriter`; a `read_only` key in any file is an unknown key and refuses to start.
- **Broker ids are wiring identities, not tunable knobs** (PROPOSED): `broker.host`, `port` and `client_id` are OPERATOR settings checked by this schema, and are not counted in `config/knobs.toml` or its budget. `client_id = 17` is reserved for the read-only checks (`scripts/ibkr_check.py` `CLIENT_ID`).

## Mode files (`config/<mode>.toml`, committed)

| Section | Key | Type, unit | Range | Owner | Default | Applies in | May differ by mode |
|---|---|---|---|---|---|---|---|
| environment | mode | DEV, BACKTEST, PAPER, LIVE_READ_ONLY, LIVE | must equal the file and the command line | OPERATOR | none | all | yes, it is the mode |
| environment | data_dir | path | outside the repo; the shared market-data and research stores (`DATA_CONTRACTS.md` §1) | OPERATOR | none | all | no: one value, equal in all five mode files (loader check) |
| broker | host | text | a loopback IP literal (127.0.0.0/8 or `::1`, such as `127.0.0.1`; not a name such as `localhost`) in PAPER, LIVE_READ_ONLY and LIVE (loader check, S13-P04; PAPER since S13-P05, Juno's S13-P04 review R2-5; ADR-014 rule 3, ADR-017 rule 1). The read-only research scripts never read it: they take their own `--host` | OPERATOR | none | PAPER, LIVE_READ_ONLY, LIVE | yes |
| broker | port | integer | 4002 in PAPER; 4001 in LIVE_READ_ONLY and LIVE | OPERATOR | none | PAPER, LIVE_READ_ONLY, LIVE | yes |
| broker | client_id | integer | 1–999, never 17 (read-only checks) | OPERATOR | none | PAPER, LIVE_READ_ONLY, LIVE | yes |
| market_data | delayed_ok | boolean | — | RESEARCH | default true | all | yes |
| universe | min_price, min_dollar_volume_20d | USD | > 0 | RESEARCH | `config/knobs.toml` | all | no |
| research | stale_days | days | 1–60 | RESEARCH | `config/knobs.toml` | all | no |
| strategy | (rules locked in S10) | — | — | RESEARCH | none until a study passes | all | no |
| portfolio | max_positions | integer | 1–20; ≤ 8 in DEV, BACKTEST and PAPER (requirements §7); in LIVE and LIVE_READ_ONLY ≤ the knob `live_max_positions` ≤ 2 (D18) | RISK (in LIVE: the knob, D18 split) | none | all | yes |
| risk | max_position_pct | fraction | > 0 and ≤ 0.10; in LIVE and LIVE_READ_ONLY ≤ 0.50, derived in the D18 constant as $150 of $300 (`velocity.risk.ceiling`); the $150 ceiling still binds (S12-P01, accepted in Juno's review) | RISK (in LIVE: derived from the two dollar ceilings, not a knob) | none | all | yes |
| risk | max_position_usd | USD | > 0; ≤ `total_capital_usd`; DEV, BACKTEST, PAPER ≤ 10% of `total_capital_usd` (requirements §7); LIVE ≤ the knob `live_max_position_usd` ≤ $150 (D18) | RISK (in LIVE: the knob, D18 split) | none | all | yes |
| risk | planned_loss_per_trade_usd | USD | > 0; ≤ `max_position_usd`; DEV, BACKTEST, PAPER ≤ 0.5% of `total_capital_usd` (§7); LIVE ≤ the knob `live_planned_loss_per_trade_usd` ≤ $5. In PAPER risk also caps it at 0.5% of the account's equity at each review (S12-P03, Juno's S12-P02 review N4), and in DEV and BACKTEST at 0.5% of the simulated equity when the limits are paper-shaped (`velocity.risk.limits.paper_shaped`; Juno's S12-P03 review, P2-2); the smaller wins. Never in LIVE or LIVE_READ_ONLY | RISK (in LIVE: the knob, D18 split) | none | all | yes |
| risk | daily_halt_usd | USD | > 0; ≤ `total_halt_usd`; DEV, BACKTEST, PAPER ≤ 2% of `total_capital_usd` (§7); LIVE ≤ the knob `live_daily_halt_usd` ≤ $15 | RISK (in LIVE: the knob, D18 split) | none | all | yes |
| risk | total_halt_usd | USD | > 0; DEV, BACKTEST, PAPER ≤ 10% of `total_capital_usd` (§7); LIVE ≤ the knob `live_total_halt_usd` ≤ $50 (D18) | RISK (in LIVE: the knob, D18 split; OPERATOR until 2026-10-29, Juno's S12-P02 review S3) | none | all | yes |
| risk | total_capital_usd | USD | > 0; LIVE ≤ $300 (D18) | OPERATOR (the $300 in LIVE is the operator's own number) | none | all | yes |
| execution | slippage_bps, stop_slippage_bps, participation | bps, bps, fraction | 0–100; 0–100 and ≥ `slippage_bps` (a stop's fill pays the larger; a lower value refuses to start: Juno's S12-P03 review, P3-5); > 0 and ≤ 1 | RESEARCH | `config/knobs.toml` | all | no |
| logging | level | DEBUG, INFO, WARNING | — | RESEARCH | default INFO | all | yes |
| persistence | ledger_path, journal_path | path | outside the repo, on the runtime host; one ledger file holds every record kind, `journal_path` is reserved and unused (S11-P07) | OPERATOR | none | all | yes |
| notify | telegram | boolean | a **check, not a knob**: must be true in PAPER and LIVE (D19); either value in LIVE_READ_ONLY | OPERATOR | none | PAPER, LIVE_READ_ONLY, LIVE | yes |

**The D18 ceiling** (`velocity.risk`, code): a LIVE value above any of the D18 numbers refuses to start, whatever the file says. Configuration may only tighten it.

**The D18 split** (S12-P02; PROPOSED until Juno reviews). Asked whether the team may adjust the numbers Claude set inside the $300, the operator answered on 2026-10-12: "it needs to be dynamic. right we are doin paper to test the fucntions there do learning".
- **OPERATOR** (`velocity.risk.ceiling.D18_OPERATOR`): only the $300 total, the operator's own number. `live.toml` must equal the recorded answer (CI: `test_operator_values_match_the_recorded_answers`); only a reviewed commit citing the operator's words changes it.
- **RISK, the team's** (`D18_TEAM`): every other number, all set by Claude as delegated (the D18 answer): `max_positions`, `max_position_usd`, `planned_loss_per_trade_usd`, `daily_halt_usd` and `total_halt_usd`. Each is a RISK knob `live_<key>` in `config/knobs.toml` (owner, evidence, rollback, review date; PROPOSED), tuned from paper evidence. In LIVE and LIVE_READ_ONLY the loader refuses a knob that is missing, malformed or above its D18 ceiling, a mode-file value above its knob, and knobs that contradict each other (`live_planned_loss_per_trade_usd` above `live_max_position_usd`, `live_daily_halt_usd` above `live_total_halt_usd`). The committed `live.toml` and `live_read_only.toml` carry exactly the knob's value (`tests/velocity/test_knobs.py`), so a live number never changes without its record.
- **The $50 total halt** was listed OPERATOR, "kept OPERATOR as the stricter choice", until 2026-10-29. Juno's S12-P02 review (S3) found that label wrong: the operator never gave the number (the D18 answer: "rules set by Claude as delegated"), and the operator's "it needs to be dynamic" covers it. It is now the fifth knob, `live_total_halt_usd`, held at the $50 ceiling by team choice; CI accepts any value at or under $50, and a lower halt is the safe direction.
- `max_position_pct` is neither: it is derived from the two dollar ceilings ($150 of $300).
- The code ceilings do not move with the knobs: the team may only tighten them, and any number above the D18 ceiling needs Gate J (ADR-012 rule 5). The risk engine checks the code ceiling again on its own (`velocity.risk.limits`).

**Requirements §7 outside the live test** (`velocity.risk.ceiling`, code; S12-P02, Juno's S12-P01 review round 2, S-R2-1): in DEV, BACKTEST and PAPER, each risk number is bounded relative to `total_capital_usd` by §7's paper column (one position 10%, planned loss 0.5%, daily halt 2%, total halt 10%, at most 8 positions), so a one-zero typo refuses to start instead of switching a halt off. The committed files sit exactly on these bounds. §7 is a PROPOSED draft; the team may set paper numbers inside it (requirements §8). The risk engine checks D18 again in LIVE and LIVE_READ_ONLY and §7 again in PAPER (`velocity.risk.limits`); in DEV and BACKTEST it takes any consistent limits, so a backtest wired in code (`Risk(limits=...)`) can model the $300 test; a mode file cannot, because the loader keeps it inside §7.

**LIVE_READ_ONLY uses LIVE's risk contract** (S1): in LIVE_READ_ONLY the `risk` and `portfolio` sections obey the D18 ceiling and must hash equal to `config/live.toml`'s (identical `risk_hash`); otherwise it refuses to start. Its recorded risk reviews then check the contract S16 will run, not a paper one.

**`data_dir` is one shared value** (Rowan, 2026-10-28; PROPOSED until Juno reviews; Juno's S12-P01 review round 2, data_dir). It names the shared market-data and research stores (bars, the broad universe, SI2601 and research files; `DATA_CONTRACTS.md` §1). Backtest, paper and live are one engine and must read the same data (replay↔live parity), so a per-mode data folder would let paper be checked on data that live never sees. Paper and live **state** is kept apart elsewhere: in `persistence.ledger_path` and `journal_path`, which may differ by mode (each committed file has its own folder), and by the agreement checks of ADR-002 rule 4 (port, account kind, allow-list). Going live stays several separate changes and checks, never one switch, and it moves no data folder.

## Machine-local settings (`~/velocity-data/settings.toml`, never in git)

**Its path is fixed in code** (`velocity.config.loader.LOCAL_SETTINGS`; the research readers `velocity.data.sources.sec` and `scripts/mirror_botdata.py` use the same path, and a test keeps them equal). It does **not** follow `environment.data_dir`: a committed mode file must never be able to change where the account allow-list is read from, because the allow-list changes only on the runtime host (ADR-002 rule 2). One file serves every mode (Rowan, 2026-10-28; PROPOSED until Juno reviews).

The same closed-schema rule applies: an unknown section or key, for example a typo `[botdat]`, refuses to start the process that reads the file; it never falls back silently (S3).

| Section | Key | Type | Range | Owner | Read by | When missing |
|---|---|---|---|---|---|---|
| sec | user_agent | text | must contain a contact email | OPERATOR | `velocity.data.sources.sec` (research) | that source is skipped |
| botdata | source | path | an existing folder | OPERATOR | `scripts/mirror_botdata.py` (research) | the single Drive folder found, else none |
| account | paper_allow_list | list of **full** paper account ids | each matches `^DU\d+$`; may be empty or absent | OPERATOR | `velocity.config`; handed to `velocity.risk` only in PAPER | PAPER loads, and risk accepts any `DU…` account |
| account | live_allow_list | list of **full** live account ids | each matches `^U\d+$`; non-empty in LIVE_READ_ONLY and LIVE | OPERATOR | `velocity.config`; handed to `velocity.risk` only in LIVE_READ_ONLY and LIVE | LIVE_READ_ONLY and LIVE refuse to start |

**The account allow-list** (M1, ADR-002 rules 1, 2, 4, 7):
- **Split by account kind** (Rowan, 2026-10-28; PROPOSED until Juno reviews; Juno's S12-P01 review round 2, S2). The single key `account.allow_list` is gone: it is an unknown key and refuses to start, in every mode; rename it to the key of its kind (built in S12-P02, tests in `tests/velocity/test_config_s12p02.py`).
  - Whenever PAPER, LIVE_READ_ONLY or LIVE reads the file, **both** keys are checked, whatever the mode: a `U…` id in `paper_allow_list`, a `DU…` id in `live_allow_list`, or any other shape refuses to start. The message names the file and key, never the id.
  - PAPER hands risk only `paper_allow_list`; LIVE_READ_ONLY and LIVE hand risk only `live_allow_list`. The masked form, the HMAC and the receipt-key rule cover only the list handed to risk.
  - An empty PAPER list is allowed: paper moves no money, and the paper Gateway (port 4002) plus risk's `DU…` check at connect are the guard. A non-empty one pins the exact paper account.
  - Why two keys rather than one list: one list cannot both pin a paper account and pass LIVE_READ_ONLY's "no `DU…` id" rule, so the operator would edit it at every switch between paper and live. Each edit would fire the allow-list Telegram alert, and an alert that fires on routine switches gets ignored.
- risk checks the connected account against the list it was handed, for every review (`velocity.risk.account`, S12-P02): PAPER needs a `DU…` account, and one of the listed ids when the list names any; LIVE_READ_ONLY and LIVE need a `U…` account on the list;
- full account ids, held only here; **compared exactly** with `BrokerReader.account()` (never by a masked form, which keeps only the last digits and would let a second account under the same login pass);
- shown masked everywhere else (logs, ledger, Telegram, dashboard);
- never in git, so it is exempt from the CI check of OPERATOR values. Instead each start records its masked form (`redact.mask_account`) and an HMAC-SHA256 of the sorted list, keyed by the machine-local secret `velocity-receipt-key` (32+ characters; a non-empty allow-list without it refuses to start), in `config_loaded` (`docs/DATA_CONTRACTS.md` §3), and a change since the previous start writes `config_changed` and sends a Telegram alert.

**`config/*.local.toml`** is in `.gitignore` only as a mistake guard: the loader never reads it (ADR-002 rule 8).
