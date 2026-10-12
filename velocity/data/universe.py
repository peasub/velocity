"""Security identity and the US-listed universe (S05-P02; SC-2, DE-2, D1).

A ticker is not an identity: "TLX" is Talanx (Xetra) and Telix (ASX, plus a NASDAQ ADR). Resolution
prefers the research's ISIN, then the company name, and only then the ticker alone (flagged).
Only US listings in USD can be traded; Canadian-only and other non-US-only names never reach an order (D1).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Iterable

US_VENUES = frozenset({"NYSE", "NASDAQ", "AMEX", "ARCA", "BATS"})
CANADIAN_VENUES = frozenset({"TSE", "VENTURE", "CSE", "NEO", "OMEGA", "PURE"})


@dataclass(frozen=True)
class Listing:
    con_id: int
    symbol: str
    primary_exchange: str
    currency: str
    stock_type: str
    long_name: str
    isin: str | None = None

    @property
    def is_us(self) -> bool:
        return self.currency == "USD" and self.primary_exchange in US_VENUES

    @property
    def security_id(self) -> str:
        return f"{self.primary_exchange}:{self.symbol}"


@dataclass(frozen=True)
class Resolution:
    status: str  # US, CANADIAN_ONLY, NON_US_ONLY, AMBIGUOUS, NOT_FOUND
    listing: Listing | None
    reason: str
    candidates: tuple[Listing, ...] = field(default=())

    @property
    def tradable(self) -> bool:
        return self.status == "US"


_NOISE = frozenset({"INC", "CORP", "CORPORATION", "LTD", "LIMITED", "PLC", "CO", "COMPANY", "THE", "HOLDINGS", "HOLDING",
                    "GROUP", "AG", "SA", "NV", "CL", "CLASS", "ADR", "OF"})


def _words(name: str) -> frozenset[str]:
    """Company-name words without legal suffixes or share-class letters ("VERTIV HOLDINGS CO-A" -> {VERTIV})."""
    raw = "".join(ch if ch.isalnum() else " " for ch in name.upper()).split()
    return frozenset(w for w in raw if w not in _NOISE and len(w) > 1)


def _covers(small: frozenset[str], large: frozenset[str]) -> bool:
    """Every word of ``small`` is in ``large``, or is a truncation (4+ letters) of one of its words: IBKR cuts long
    names ("PACIFIC BIOSCIENCES OF CALIF", "HUNTINGTON INGALLS INDUSTRIE"; Juno's S05-P11 review, F7)."""
    return all(w in large or (len(w) >= 4 and any(o.startswith(w) for o in large)) for w in small)


def _same_name(a: str, b: str) -> bool:
    wa, wb = _words(a), _words(b)
    return bool(wa and wb) and (_covers(wa, wb) or _covers(wb, wa))


def resolve(symbol: str, listings: Iterable[Listing], isin: str | None = None, name: str | None = None) -> Resolution:
    found = tuple(listings)
    if not found:
        return Resolution("NOT_FOUND", None, f"IBKR has no stock listing for {symbol}")
    same_company = found
    if isin:
        exact = [x for x in found if x.isin == isin]
        if exact:  # the same company's other listings share its name (an ADR has its own ISIN)
            same_company = tuple(x for x in found if x.isin == isin or any(_same_name(x.long_name, e.long_name) for e in exact))
    elif name:
        same_company = tuple(x for x in found if _same_name(x.long_name, name)) or found
    us = [x for x in same_company if x.is_us]
    if len(us) == 1:
        how = "by ISIN" if isin else ("by name" if name else "by ticker only: check the company")
        return Resolution("US", us[0], f"US listing {us[0].security_id} matched {how}", same_company)
    if len(us) > 1:
        return Resolution("AMBIGUOUS", None, f"{len(us)} US listings match {symbol}; give the ISIN", tuple(us))
    if any(x.primary_exchange in CANADIAN_VENUES for x in same_company):
        return Resolution("CANADIAN_ONLY", None, "listed only in Canada: no automated orders (D1)", same_company)
    return Resolution("NON_US_ONLY", None, "no US listing: not tradable (D1)", same_company)


MIN_PRICE = Decimal("5")  # knob liquidity.min_price (config/knobs.toml; ADR-002), PROPOSED
MIN_DOLLAR_VOLUME_20D = Decimal("5000000")  # knob liquidity.min_dollar_volume_20d, PROPOSED


def eligible(last_close: Decimal, avg_dollar_volume_20d: Decimal,
             min_price: Decimal = MIN_PRICE, min_dollar_volume: Decimal = MIN_DOLLAR_VOLUME_20D) -> tuple[bool, str]:
    """Minimum price and liquidity (DE-2). The defaults are PROPOSED knobs (ADR-002 registry), not tested limits."""
    if last_close < min_price:
        return False, f"price {last_close} below {min_price}"
    if avg_dollar_volume_20d < min_dollar_volume:
        return False, f"20-day average dollar volume {avg_dollar_volume_20d} below {min_dollar_volume}"
    return True, "ok"


def listings_from_ib(contract_details: Iterable[Any]) -> list[Listing]:
    """Converts ib_async ContractDetails (read-only reqContractDetails) into Listings."""
    out = []
    for cd in contract_details:
        c = cd.contract
        isin = next((t.value for t in (cd.secIdList or []) if t.tag == "ISIN"), None)
        out.append(Listing(c.conId, c.symbol, c.primaryExchange, c.currency, cd.stockType or "", cd.longName or "", isin))
    return out
