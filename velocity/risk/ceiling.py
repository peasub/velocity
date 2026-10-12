"""The D18 test-dollar ceiling: code, not configuration (ADR-002 rule 3; requirements §7, RK-1 to RK-3).

The operator's words (D18): the test budget is $300 ("you decide on that but the test buget is only $300").
The other numbers were set by Claude as delegated and are recorded on the D18 card (`planning/backlog.json`, the
decision's ``answer``); `tests/velocity/test_config.py` ties every number here to that record. Configuration may only
tighten them. A LIVE or LIVE_READ_ONLY settings file with a larger value refuses to start (velocity.config).

``max_position_pct`` is not a separate choice: it is derived as $150 of $300 (0.50), so it cannot drift from D18.
The $150 cap still binds on a larger account, and after losses the share is the tighter limit (the smaller wins).
"""

from __future__ import annotations

from decimal import Decimal
from types import MappingProxyType

_TOTAL = Decimal("300")
_POSITION = Decimal("150")

D18 = MappingProxyType({
    "total_capital_usd": _TOTAL,
    "max_position_usd": _POSITION,
    "max_position_pct": _POSITION / _TOTAL,
    "planned_loss_per_trade_usd": Decimal("5"),
    "daily_halt_usd": Decimal("15"),
    "total_halt_usd": Decimal("50"),
    "max_positions": 2,
})
