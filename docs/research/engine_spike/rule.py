"""The spike's rule, shared wording: at each close, long if close > SMA20, flat otherwise; trade at the next open.
Size: floor(10,000 / close) shares. IBKR Fixed: USD 0.005 a share, at least USD 1.00, at most 1% of trade value."""
from decimal import Decimal, ROUND_FLOOR
START_TRADING = "2025-10-01"
WINDOW = 20
BUDGET = Decimal("10000")

def commission(qty: int, price: Decimal) -> Decimal:
    fee = max(Decimal("1.00"), Decimal("0.005") * qty)
    return min(fee, Decimal("0.01") * qty * price).quantize(Decimal("0.01"))

def shares(close: Decimal) -> int:
    return int((BUDGET / close).to_integral_value(rounding=ROUND_FLOOR))
