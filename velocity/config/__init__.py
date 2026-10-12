"""Settings that fail closed (S12-P01; ADR-002, docs/CONFIG_SCHEMA.md).

``load(mode, live_flag=...)`` reads ``config/<mode>.toml`` and the machine-local ``~/velocity-data/settings.toml``
and nothing else. It returns frozen ``Settings`` or raises ``ConfigError`` naming the problem:
- unknown, missing, mistyped or out-of-range keys;
- a file whose mode disagrees with the command line, or LIVE without ``--live`` (or ``--live`` without LIVE);
- broker, account or notify sections in DEV or BACKTEST;
- a LIVE or LIVE_READ_ONLY risk value above the D18 ceiling (``velocity.risk.ceiling``);
- a LIVE_READ_ONLY risk contract that differs from LIVE's;
- an account-number-shaped value in a committed file;
- a path inside the repo.

The Gateway port, the account kind at connect and the allow-list match are checked again by risk after connecting
(ARCHITECTURE §2.1). The ``risk`` section is exposed only through ``Settings.risk_section_for_risk()``.
"""

from velocity.config.loader import ConfigError, Mode, Settings, load

__all__ = ["ConfigError", "Mode", "Settings", "load"]
