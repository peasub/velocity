"""Settings that fail closed (S12-P01; ADR-002, docs/CONFIG_SCHEMA.md).

``load(mode, live_flag=...)`` reads ``config/<mode>.toml`` and the machine-local ``~/velocity-data/settings.toml``
and nothing else. It returns frozen ``Settings`` or raises ``ConfigError`` naming the problem:
- unknown, missing, mistyped or out-of-range keys;
- a file whose mode disagrees with the command line, or LIVE without ``--live`` (or ``--live`` without LIVE);
- broker, account or notify sections in DEV or BACKTEST;
- a LIVE or LIVE_READ_ONLY risk value above the D18 ceiling (``velocity.risk.ceiling``), or a DEV, BACKTEST or
  PAPER one outside requirements §7 relative to ``total_capital_usd`` (S12-P02);
- a LIVE or LIVE_READ_ONLY account allow-list that is empty or names a paper (``DU``) account;
- a LIVE_READ_ONLY risk contract that differs from LIVE's;
- an account-number-shaped value in a committed file;
- a path inside the repo, or a relative path;
- a non-finite number (Infinity, NaN), or a mode file setting a knob that may not differ by mode (ADR-002 rule 6);
- an account allow-list without the machine-local receipt key ``velocity-receipt-key``, or a secret that is not
  text. A blank safety secret counts as missing and blocks new entries.

The Gateway port, the account kind at connect and the allow-list match are checked again by risk after connecting
(ARCHITECTURE §2.1). The ``risk`` section and the allow-list are not in ``Settings.sections`` or the receipt; they
are handed only to ``velocity.risk`` through ``Settings.risk_contract_for_risk("velocity.risk")`` (ADR-002 rule 3,
enforced by an AST test in tests/velocity/test_config.py).
"""

from velocity.config.loader import ConfigError, Mode, RiskContract, Settings, load

__all__ = ["ConfigError", "Mode", "RiskContract", "Settings", "load"]
