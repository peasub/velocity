from decimal import Decimal

from velocity.data.universe import Listing, eligible, resolve

# Shapes taken from IBKR contract details read on the paper account, 2026-10-12.
LHX = Listing(371886040, "LHX", "NYSE", "USD", "COMMON", "L3HARRIS TECHNOLOGIES INC", "US5024311095")
RKV = Listing(793660328, "RKV", "VENTURE", "CAD", "COMMON", "RAKOVINA THERAPEUTICS INC", "CA75103L3092")
TALANX = Listing(115333930, "TLX", "IBIS", "EUR", "COMMON", "TALANX AG", "DE000TLX1005")
TELIX_ASX = Listing(296304540, "TLX", "ASX", "AUD", "COMMON", "TELIX PHARMACEUTICALS LTD", "AU000000TLX2")
TELIX_ADR = Listing(709603520, "TLX", "NASDAQ", "USD", "ADR", "TELIX PHARMACEUTICALS LTD", "US87961M1053")


def test_us_listing_resolves_and_is_tradable() -> None:
    r = resolve("LHX", [LHX], isin="US5024311095")
    assert r.tradable and r.listing == LHX and r.listing.security_id == "NYSE:LHX" and "by ISIN" in r.reason


def test_canadian_only_names_never_trade() -> None:
    r = resolve("RKV", [RKV])
    assert r.status == "CANADIAN_ONLY" and not r.tradable and "D1" in r.reason


def test_a_shared_ticker_is_resolved_by_isin_or_name_to_the_right_company() -> None:
    every = [TALANX, TELIX_ASX, TELIX_ADR]
    by_isin = resolve("TLX", every, isin="AU000000TLX2")  # the research gives Telix's home-market ISIN
    assert by_isin.listing == TELIX_ADR and by_isin.tradable
    assert resolve("TLX", every, name="Telix Pharmaceuticals Limited").listing == TELIX_ADR
    talanx = resolve("TLX", every, isin="DE000TLX1005")
    assert talanx.status == "NON_US_ONLY" and not talanx.tradable


def test_ticker_only_matches_are_flagged_and_unknowns_are_not_found() -> None:
    assert "ticker only" in resolve("TLX", [TALANX, TELIX_ADR]).reason
    assert resolve("ZZZZ", []).status == "NOT_FOUND"
    twin = Listing(1, "TLX", "NYSE", "USD", "COMMON", "OTHER CO", None)
    assert resolve("TLX", [TELIX_ADR, twin]).status == "AMBIGUOUS"


def test_price_and_liquidity_floor() -> None:
    assert eligible(Decimal("236.60"), Decimal("250000000")) == (True, "ok")
    ok, why = eligible(Decimal("0.25"), Decimal("900000"))
    assert not ok and "price" in why
    ok, why = eligible(Decimal("12"), Decimal("1000000"))
    assert not ok and "dollar volume" in why


def test_share_class_suffixes_and_canadian_receipts_do_not_hide_the_us_listing() -> None:
    # Real shapes, 2026-10-12: NYSE "VERTIV HOLDINGS CO-A" and a TSE Canadian depositary receipt "VERTIV HOLDINGS CO".
    nyse = Listing(402783527, "VRT", "NYSE", "USD", "COMMON", "VERTIV HOLDINGS CO-A", None)
    cdr = Listing(881153050, "VRT", "TSE", "CAD", "CANADIAN DR", "VERTIV HOLDINGS CO", None)
    r = resolve("VRT", [nyse, cdr], name="Vertiv Holdings")
    assert r.tradable and r.listing == nyse
