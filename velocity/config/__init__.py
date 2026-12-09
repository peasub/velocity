"""Settings that fail closed (S12-P01; ADR-002, docs/CONFIG_SCHEMA.md).

``load(mode, live_flag=...)`` reads ``config/<mode>.toml``, ``config/knobs.toml``, the other four mode files (for the
shared ``data_dir``) and the machine-local ``~/velocity-data/settings.toml`` (a fixed path), and nothing else. It
returns frozen ``Settings`` or raises ``ConfigError`` naming the problem:
- unknown, missing, mistyped or out-of-range keys;
- a file whose mode disagrees with the command line, or LIVE without ``--live`` (or ``--live`` without LIVE);
- broker, account or notify sections in DEV or BACKTEST;
- a LIVE or LIVE_READ_ONLY risk value above the D18 ceiling (``velocity.risk.ceiling``), or a DEV, BACKTEST or
  PAPER one outside requirements §7 relative to ``total_capital_usd`` (S12-P02);
- in LIVE and LIVE_READ_ONLY, a per-trade limit above the team's RISK knob in ``config/knobs.toml``, or such a knob
  missing, malformed or above its D18 ceiling (the D18 split, S12-P02);
- an ``environment.data_dir`` that differs between the five mode files, or is missing in one (Rowan's rule 1);
- in PAPER, LIVE_READ_ONLY and LIVE, a ``paper_allow_list`` with any id but ``DU…`` or a ``live_allow_list`` with any
  id but ``U…``, whatever the mode; an empty LIVE_READ_ONLY or LIVE ``live_allow_list``; the old single
  ``account.allow_list`` (an unknown key). Each mode hands risk only its own list (Rowan's rule 2);
- a LIVE_READ_ONLY risk contract that differs from LIVE's;
- an account-number-shaped value in a committed file;
- a path inside the repo, or a relative path;
- a non-finite number (Infinity, NaN), or a mode file setting a knob that may not differ by mode (ADR-002 rule 6);
- an account allow-list without the machine-local receipt key ``velocity-receipt-key``, or a secret that is not
  text. A blank safety secret counts as missing and blocks new entries.

A knob in ``config/knobs.toml`` that is not a table with a value, or whose value is not text, a whole number,
true/false or a float, refuses to start too (S14-P01).

Each start's ``config_loaded`` and ``config_changed`` records, with every field of DATA_CONTRACTS §3, are built by
``velocity.config.startup.startup_records`` (S14-P01), imported from there so that loading settings never imports the
notifier. ``knob_values`` lists every knob but the RISK ones, which enter ``risk_hash`` only (ADR-002 rule 3).

The Gateway port, the account kind at connect and the allow-list match are checked again by risk after connecting
(ARCHITECTURE §2.1). The ``risk`` section and the allow-list are not in ``Settings.sections`` or the receipt; they
are handed only to ``velocity.risk`` through ``Settings.risk_contract_for_risk("velocity.risk")`` (ADR-002 rule 3,
enforced by an AST test in tests/velocity/test_config.py).
"""

from velocity.config.loader import ConfigError, Mode, RiskContract, Settings, load

__all__ = ["ConfigError", "Mode", "RiskContract", "Settings", "load"]
