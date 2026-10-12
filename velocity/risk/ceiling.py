"""The D18 test-dollar ceiling: code, not configuration (ADR-002 rule 3).

The operator's words (D18): the test budget is $300 ("you decide on that but the test buget is only $300").
The other numbers were set by Claude as delegated and are recorded on the D18 card. Configuration may only
tighten them. A LIVE or LIVE_READ_ONLY settings file with a larger value refuses to start (velocity.config).
"""

from __future__ import annotations

from decimal import Decimal
from types import MappingProxyType

D18 = MappingProxyType({
    "total_capital_usd": Decimal("300"),
    "max_position_usd": Decimal("150"),
    "planned_loss_per_trade_usd": Decimal("5"),
    "daily_halt_usd": Decimal("15"),
    "total_halt_usd": Decimal("50"),
    "max_positions": 2,
})
