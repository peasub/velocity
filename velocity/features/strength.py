"""Relative strength against the market and the stock's sector (S09-P03; OR-2). Version ``strength.v1``.

The sector comes from IBKR's industry and category (contract details), mapped to a SPDR sector ETF. Strength
is the stock's return minus the benchmark's return over the same closed sessions (21, 63 and 126).
"""

from __future__ import annotations

import csv
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from velocity.engine.view import MarketView

VERSION = "strength.v1"
MARKET = "ARCA:SPY"
WINDOWS = (21, 63, 126)
SECTOR_MAPS = (Path(__file__).resolve().parents[2] / "docs" / "research" / "SECTOR_MAP_SI2601.csv",)
_HEALTH = ("health", "pharma", "biotech", "medical", "drug")
_BY_INDUSTRY = {"Industrial": "ARCA:XLI", "Technology": "ARCA:XLK", "Energy": "ARCA:XLE", "Utilities": "ARCA:XLU",
                "Basic Materials": "ARCA:XLB", "Communications": "ARCA:XLC", "Consumer, Cyclical": "ARCA:XLY"}


def sector_etf(industry: str | None, category: str | None) -> str | None:
    """IBKR industry and category to a SPDR sector ETF; None when the mapping is not clear."""
    industry, category = (industry or "").strip(), (category or "").strip()
    if industry == "Consumer, Non-cyclical":
        if any(w in category.lower() for w in _HEALTH):
            return "ARCA:XLV"
        # IBKR files contractors such as Quanta Services (PWR) under consumer "Commercial Services"
        return "ARCA:XLI" if category == "Commercial Services" else "ARCA:XLP"
    if industry == "Financial":
        return "ARCA:XLRE" if "reit" in category.lower() or "real estate" in category.lower() else "ARCA:XLF"
    return _BY_INDUSTRY.get(industry)


# Names IBKR leaves unclassified, mapped by hand (INFERRED from the business; reviewed by Juno).
MANUAL = {"NASDAQ:DFLI": "ARCA:XLI"}  # Dragonfly Energy: lithium batteries, i.e. electrical equipment


@lru_cache(maxsize=1)
def sector_map() -> dict[str, str]:
    out: dict[str, str] = dict(MANUAL)
    for path in SECTOR_MAPS:
        if path.exists():
            out.update({r["security_id"]: r["sector_etf"] for r in csv.DictReader(path.open()) if r["sector_etf"]})
    return out


def _ret(view: MarketView, security_id: str, n: int) -> tuple[Decimal | None, object]:
    bars = view.history(security_id, n + 1)
    if len(bars) < n + 1 or bars[0].close == 0:
        return None, bars[-1].session if bars else None
    return bars[-1].close / bars[0].close - 1, bars[-1].session


def strength_features(view: MarketView, security_id: str, sector: str | None = None) -> dict[str, object]:
    sector = sector or sector_map().get(security_id)
    out: dict[str, object] = {"version": VERSION, "sector_etf": sector}
    session = None
    for n in WINDOWS:
        stock, session = _ret(view, security_id, n)
        market, m_session = _ret(view, MARKET, n)
        out[f"rs_market_{n}"] = stock - market if stock is not None and market is not None and m_session == session else None
        bench, b_session = _ret(view, sector, n) if sector else (None, None)
        out[f"rs_sector_{n}"] = stock - bench if stock is not None and bench is not None and b_session == session else None
    out["session"] = session
    return out
