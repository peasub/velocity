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


def ticker_of(security_id: str) -> str:
    """The ticker in a seam security id (``Listing.security_id``: ``NYSE:LHX`` -> ``LHX``). Anything else raises, so an
    id that cannot key per-ticker data (the earnings calendar) never reads as "nothing known" (Juno's S11-P11 review,
    J7)."""
    venue, sep, ticker = str(security_id).partition(":")
    if not sep or venue not in US_VENUES or not ticker or ticker != ticker.strip().upper() or ":" in ticker:
        raise ValueError(f"not a US security id (VENUE:TICKER): {security_id!r}")
    return ticker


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


def _tokens(name: str) -> list[str]:
    return "".join(ch if ch.isalnum() else " " for ch in name.upper()).split()


def _words(name: str) -> frozenset[str]:
    """Company-name words without legal suffixes or share-class letters ("VERTIV HOLDINGS CO-A" -> {VERTIV})."""
    return frozenset(w for w in _tokens(name) if w not in _NOISE and len(w) > 1)


def name_key(name: str) -> str:
    """A company name as a key: the same words as ``_words``, in order and once each ("Telix Pharmaceuticals
    Limited" -> "TELIX PHARMACEUTICALS"); "" when no word is left. Research runs without an ISIN carry it in their
    company key, so two companies on one ticker stay apart (Juno's S06-P01 review, finding 7)."""
    words: list[str] = []
    for w in _tokens(name):
        if w not in _NOISE and len(w) > 1 and w not in words:
            words.append(w)
    return " ".join(words)


IBKR_NAME_CUTOFF = 28  # IBKR cuts long names at 28 characters (PROVEN: Juno's S05-P12 review, 5,068 broad-universe names)


def _cut_word(ibkr_name: str) -> str | None:
    """The last word of an IBKR name cut at the cutoff ("PACIFIC BIOSCIENCES OF CALIF" -> CALIF), when it has 4+
    letters and so may be a truncation; None for a name below the cutoff, which IBKR never cut."""
    if len(ibkr_name.strip()) < IBKR_NAME_CUTOFF:
        return None
    tokens = _tokens(ibkr_name)
    return tokens[-1] if tokens and len(tokens[-1]) >= 4 and tokens[-1] not in _NOISE else None


def _same_name(name: str, ibkr_name: str) -> bool:
    """Whether ``name`` (a report's, or another listing's) and ``ibkr_name`` name the same company (ADR-009, SC-2).

    One name's words must all be in the other's. The only exception is IBKR's truncation: when ``ibkr_name`` is at
    the 28-character cutoff, its LAST word may be a 4+ letter prefix of a word of ``name``, and every other IBKR word
    must still be in ``name`` ("PACIFIC BIOSCIENCES OF CALIF", "HUNTINGTON INGALLS INDUSTRIE"). No other prefix
    counts: "Intel Corporation" is not "AXIOM INTELLIGENCE-CL A" (Juno's S05-P12 review, finding 1). A wrong-company
    match is worse than a miss."""
    wa, wb = _words(name), _words(ibkr_name)
    if not (wa and wb):
        return False
    if wa <= wb or wb <= wa:
        return True
    cut = _cut_word(ibkr_name)
    return cut is not None and all(w in wa or (w == cut and any(o.startswith(w) for o in wa)) for w in wb)


def resolve(symbol: str, listings: Iterable[Listing], isin: str | None = None, name: str | None = None) -> Resolution:
    found = tuple(listings)
    if not found:
        return Resolution("NOT_FOUND", None, f"IBKR has no stock listing for {symbol}")
    same_company = found
    if isin:
        exact = [x for x in found if x.isin == isin]
        if exact:  # the same company's other listings share its name (an ADR has its own ISIN)
            same_company = tuple(x for x in found if x.isin == isin or any(  # both are IBKR names: either may be cut
                _same_name(x.long_name, e.long_name) or _same_name(e.long_name, x.long_name) for e in exact))
    elif name:
        same_company = tuple(x for x in found if _same_name(name, x.long_name)) or found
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
