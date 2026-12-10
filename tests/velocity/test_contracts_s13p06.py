"""S13-P06: an ISIN or a CUSIP to exactly one US-listed IBKR contract, and the conId map (ADR-009, ADR-017 rule 3, D1;
ARCHITECTURE §3.1 check 3, §4.2, §4.3; DATA_CONTRACTS §1 ``security_map``).

Acceptance: a US stock qualifies by ISIN and by CUSIP to one conId; a Canadian listing, a non-USD contract and an
ambiguous match are refused; the map stays append-only. Also: the market rule on ``ContractDetails`` (S13-P08's tick),
the live ``ContractSource`` (an unknown or unreadable contract is a veto), following a ticker change through
``security_map``, and the session's research provider giving the IBKR listing name (Juno's S11-P03 round 4, R4-4).

Fakes only: nothing opens a connection or sends an order. LHX's ISIN, CUSIP and conId are public reference data (the
conId from ``docs/research/UNIVERSE_CHECK_2026-10-12.csv``); every other conId is made up, and so is every ISIN not
named as a company's.
"""

from __future__ import annotations

import ast
import csv
import dataclasses
import datetime as dt
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fake_ib import API, Contract as IbContract, FakeIB, RequestError
from test_botdata_s06_p11 import TALANX, TALANX_ISIN, TELIX, TELIX_IBKR, TELIX_ISIN, feed, tlx
from test_risk_engine import SID, Account, buy, clock_at, codes, risk

from velocity.broker import contracts as q
from velocity.broker import types as t
from velocity.broker.fake import FakeAccount, FakeReader
from velocity.broker.ibkr import IbkrReader
from velocity.data.bars import Bar
from velocity.data.store import QUALIFIED_SOURCES, BarStore, SupersededByIbkr
from velocity.data.universe import ticker_of
from velocity.engine.view import ResearchView
from velocity.engine.wiring import qualified_contracts, research_provider
from velocity.research.provider import FileResearchProvider, securities_from_universe
from velocity.research.botdata import normalize_isin
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.sources import Contract, QualifiedContracts

UTC = dt.timezone.utc
ROOT = Path(__file__).resolve().parents[2]
NOW = dt.datetime(2026, 10, 12, 15, 0, tzinfo=UTC)
OPEN = dt.datetime(2026, 10, 12, 13, 30, tzinfo=UTC)
LHX_ISIN, LHX_CUSIP, LHX_CON = "US5024311095", "502431109", 371886040  # L3Harris (NYSE:LHX)
SHOP_ISIN = "CA82509L1076"  # Shopify, listed in Toronto and in New York under one ISIN
CA_ONLY_ISIN = "CA1234567826"  # made up, valid: a company listed only in Canada
LHX = t.ContractDetails(LHX_CON, "LHX", "STK", "USD", "NYSE", D("0.01"), NOW, isin=LHX_ISIN,
                        long_name="L3HARRIS TECHNOLOGIES INC", stock_type="COMMON", category="Aerospace/Defense")


def details(con_id: int, symbol: str, venue: str, currency: str = "USD", *, isin: str | None = None,
            sec_type: str = "STK") -> t.ContractDetails:
    return t.ContractDetails(con_id, symbol, sec_type, currency, venue, D("0.01"), NOW, isin=isin)


def account(*listed: tuple[str, str, list[t.ContractDetails]], account_id: str = "DU0000001") -> FakeAccount:
    book = FakeAccount(account_id=account_id)
    for id_type, value, found in listed:
        for d in found:
            book.contracts[d.con_id] = d
        book.listed[(id_type, value)] = [d.con_id for d in found]
    return book


def reader(*listed: tuple[str, str, list[t.ContractDetails]]) -> FakeReader:
    return FakeReader(account(*listed), now=lambda: NOW)


# --------------------------------------------------------------------------------------------- identifiers


def test_cusip_check_digits_known_answers() -> None:
    """Apple 037833100, Microsoft 594918104, L3Harris 502431109, Shopify 82509L107 (a letter in it); each is the
    middle of its company's ISIN (ISO 6166: country code, CUSIP, check digit)."""
    for cusip, isin in (("037833100", "US0378331005"), ("594918104", "US5949181045"), (LHX_CUSIP, LHX_ISIN),
                        ("82509L107", SHOP_ISIN)):
        assert q.normalize_cusip(cusip) == cusip and normalize_isin(isin) == isin and isin[2:11] == cusip
    assert q.normalize_cusip(" 82509l107 ") == "82509L107"  # stripped, upper case
    for bad in ("037833101", "03783310", "0378331000", "03783310*", "03783@100", "", None, 37833100):
        assert q.normalize_cusip(bad) is None, bad
    assert q.normalize_id("ISIN", " us5024311095 ") == LHX_ISIN and q.normalize_id("ISIN", "US5024311096") is None
    with pytest.raises(ValueError):
        q.normalize_id("SEDOL", "2046251")


# --------------------------------------------------------------------------------------------- qualification


def test_a_us_stock_qualifies_by_isin_to_one_con_id() -> None:
    found = q.qualify(reader(("ISIN", LHX_ISIN, [LHX])), "ISIN", f" {LHX_ISIN.lower()} ")
    assert found.qualified and found.code == q.QUALIFIED and found.refused == ()
    assert found.details is not None and (found.details.con_id, found.details.security_id) == (LHX_CON, "NYSE:LHX")
    assert found.source == f"IBKR:ISIN:{LHX_ISIN}" and "NYSE:LHX" in found.reason


def test_a_us_stock_qualifies_by_cusip_to_the_same_con_id() -> None:
    found = q.qualify(reader(("CUSIP", LHX_CUSIP, [LHX])), "CUSIP", LHX_CUSIP)
    assert found.qualified and found.details is not None and found.details.con_id == LHX_CON
    assert found.source == f"IBKR:CUSIP:{LHX_CUSIP}"
    no_isin = dataclasses.replace(LHX, isin=None)  # IBKR lists no ISIN: its answer to the lookup stands
    assert q.qualify(reader(("CUSIP", LHX_CUSIP, [no_isin])), "CUSIP", LHX_CUSIP).qualified


def test_a_canadian_only_listing_is_refused() -> None:
    tse = details(2001, "XYZ", "TSE", "CAD", isin=CA_ONLY_ISIN)
    venture = details(2002, "XYZ", "VENTURE", "CAD", isin=CA_ONLY_ISIN)
    found = q.qualify(reader(("ISIN", CA_ONLY_ISIN, [tse, venture])), "ISIN", CA_ONLY_ISIN)
    assert not found.qualified and found.code == q.NO_US_LISTING and found.details is None
    assert [(r.details.con_id, r.code) for r in found.refused] == [(2001, q.CANADIAN_VENUE), (2002, q.CANADIAN_VENUE)]
    assert "D1" in found.reason
    usd_in_toronto = details(2003, "XYZ.U", "TSE", "USD", isin=CA_ONLY_ISIN)  # a USD line on a Canadian exchange
    found = q.qualify(reader(("ISIN", CA_ONLY_ISIN, [usd_in_toronto])), "ISIN", CA_ONLY_ISIN)
    assert found.code == q.NO_US_LISTING and found.refused[0].code == q.CANADIAN_VENUE


def test_an_interlisted_stock_qualifies_only_to_its_us_listing() -> None:
    """One ISIN, two listings (made-up conIds): the Toronto line is refused and named; the New York one qualifies."""
    tse, nyse = details(1001, "SHOP", "TSE", "CAD", isin=SHOP_ISIN), details(1002, "SHOP", "NYSE", isin=SHOP_ISIN)
    found = q.qualify(reader(("ISIN", SHOP_ISIN, [tse, nyse])), "ISIN", SHOP_ISIN)
    assert found.qualified and found.details == nyse
    assert [(r.details.con_id, r.code) for r in found.refused] == [(1001, q.CANADIAN_VENUE)]
    assert "TSE:SHOP" in found.reason


@pytest.mark.parametrize("contract, code", [
    (details(3001, "LHX", "NYSE", "EUR", isin=LHX_ISIN), q.NOT_USD),
    (details(3002, "LHX", "LSE", "GBP", isin=LHX_ISIN), q.NOT_US_VENUE),
    (details(3003, "LHX", "", isin=LHX_ISIN), q.NOT_US_VENUE),  # no primary exchange named
    (details(3004, "LHX", "NYSE", isin=LHX_ISIN, sec_type="WAR"), q.NOT_A_STOCK),
    (details(3005, "LHX", "NYSE", isin="US0378331005"), q.ID_MISMATCH),  # IBKR lists another ISIN for it
])
def test_a_contract_that_is_not_a_usd_stock_on_a_us_venue_is_refused(contract: t.ContractDetails, code: str) -> None:
    found = q.qualify(reader(("ISIN", LHX_ISIN, [contract])), "ISIN", LHX_ISIN)
    assert found.code == q.NO_US_LISTING and [r.code for r in found.refused] == [code] and found.matches == ()


def test_a_cusip_lookup_refuses_a_contract_whose_isin_does_not_carry_it() -> None:
    other = dataclasses.replace(LHX, isin="US0378331005")
    assert q.qualify(reader(("CUSIP", LHX_CUSIP, [other])), "CUSIP", LHX_CUSIP).refused[0].code == q.ID_MISMATCH
    canadian = dataclasses.replace(LHX, isin=SHOP_ISIN)  # a Canadian ISIN carries its CUSIP too: compared
    assert q.qualify(reader(("CUSIP", LHX_CUSIP, [canadian])), "CUSIP", LHX_CUSIP).refused[0].code == q.ID_MISMATCH


@pytest.mark.parametrize("cusip, isin, sid", [
    ("G5960L103", "IE00BTN1Y115", "NYSE:MDT"),  # Medtronic: an Irish ISIN carries an Irish number, not the CUSIP
    ("H2906T109", "CH0114405324", "NYSE:GRMN"),  # Garmin: a Swiss ISIN
])
def test_a_cusip_lookup_does_not_compare_another_countrys_isin(cusip: str, isin: str, sid: str) -> None:
    """Kai's self-review: only a US or Canadian ISIN carries the CUSIP (ISO 6166), so a US-listed stock of a foreign
    issuer still qualifies by CUSIP (made-up conIds)."""
    venue, symbol = sid.split(":")
    listing = details(5001, symbol, venue, isin=isin)
    found = q.qualify(reader(("CUSIP", cusip, [listing])), "CUSIP", cusip)
    assert found.qualified and found.details == listing


def test_an_ambiguous_match_is_refused_never_picked() -> None:
    nyse, nasdaq = details(4001, "ABC", "NYSE", isin=LHX_ISIN), details(4002, "ABC", "NASDAQ", isin=LHX_ISIN)
    found = q.qualify(reader(("ISIN", LHX_ISIN, [nyse, nasdaq])), "ISIN", LHX_ISIN)
    assert not found.qualified and found.code == q.AMBIGUOUS and found.details is None
    assert found.matches == (nyse, nasdaq) and "never a pick" in found.reason
    with pytest.raises(ValueError, match="only a qualified contract"):
        q.record(BarStore(), found, now=lambda: NOW)
    # two records of one conId that differ are not one contract either
    twin = SimpleNamespace(contracts_by_id=lambda *a: [nyse, dataclasses.replace(nyse, symbol="ABD")])
    assert q.qualify(twin, "ISIN", LHX_ISIN).code == q.AMBIGUOUS  # type: ignore[arg-type]


def test_the_same_record_twice_is_one_contract() -> None:
    lookup = SimpleNamespace(contracts_by_id=lambda id_type, value: [LHX, LHX])
    assert q.qualify(lookup, "ISIN", LHX_ISIN).qualified  # type: ignore[arg-type]


def test_a_bad_identifier_is_refused_before_ibkr_is_asked() -> None:
    asked: list[tuple[str, str]] = []
    lookup = SimpleNamespace(contracts_by_id=lambda id_type, value: asked.append((id_type, value)) or [LHX])
    for id_type, value in (("ISIN", "US5024311096"), ("ISIN", "N/A"), ("CUSIP", "502431108"), ("ISIN", None),
                           ("ISIN", "XYZ")):  # a ticker is never an identifier
        found = q.qualify(lookup, id_type, value)  # type: ignore[arg-type]
        assert found.code == q.BAD_ID and found.matches == () and not found.qualified
    assert asked == []
    with pytest.raises(ValueError):
        q.qualify(lookup, "TICKER", "LHX")  # type: ignore[arg-type]


def test_nothing_listed_is_not_found() -> None:
    found = q.qualify(reader(), "ISIN", LHX_ISIN)
    assert found.code == q.NOT_FOUND and not found.qualified


def test_an_unreadable_lookup_raises_never_answers() -> None:
    """No link: the lookup raises, so a failed read is never a refusal or a qualification (fail closed)."""
    r = reader(("ISIN", LHX_ISIN, [LHX]))
    r.book.lose_link(NOW)
    with pytest.raises(ConnectionError):
        q.qualify(r, "ISIN", LHX_ISIN)
    with pytest.raises(TypeError):
        q.qualify(SimpleNamespace(contracts_by_id=lambda *a: [object()]), "ISIN", LHX_ISIN)  # type: ignore[arg-type]


@pytest.mark.parametrize("account_id", ["DU0000001", "U0000001"])  # made up: a paper and a live account
def test_the_refusal_is_the_same_in_every_mode(account_id: str) -> None:
    """D1, ADR-017 rule 3: qualification takes no mode; a Canadian listing is refused on paper as on live."""
    tse = details(2001, "XYZ", "TSE", "CAD", isin=CA_ONLY_ISIN)
    book = account(("ISIN", CA_ONLY_ISIN, [tse]), account_id=account_id)
    found = q.qualify(FakeReader(book, now=lambda: NOW), "ISIN", CA_ONLY_ISIN)
    assert found.code == q.NO_US_LISTING and found.refused[0].code == q.CANADIAN_VENUE


def test_the_qualification_record_holds_its_own_rules() -> None:
    with pytest.raises(ValueError):
        q.Qualification("ISIN", LHX_ISIN, q.QUALIFIED, "x")  # qualified without a contract
    with pytest.raises(ValueError):
        q.Qualification("ISIN", LHX_ISIN, q.AMBIGUOUS, "x", (LHX,))  # ambiguous with one
    with pytest.raises(ValueError):
        q.Qualification("ISIN", LHX_ISIN, q.NOT_FOUND, "x", (LHX,))
    with pytest.raises(ValueError):
        q.Qualification("TICKER", "LHX", q.NOT_FOUND, "x")


@pytest.mark.parametrize("match", [
    details(3001, "LHX", "NYSE", "EUR", isin=LHX_ISIN),  # the review's case: a EUR contract on NYSE
    details(3002, "LHX", "TSE", "CAD", isin=LHX_ISIN),
    details(3003, "LHX", "LSE", isin=LHX_ISIN),
    details(3004, "LHX", "NYSE", isin=LHX_ISIN, sec_type="WAR"),
    details(3005, "LHX", "NYSE", isin="US0378331005"),  # another ISIN than the one asked for
])
def test_a_hand_built_qualification_holds_the_contract_rules(match: t.ContractDetails) -> None:
    """Juno's S13-P06 round 1, P3-5: a QUALIFIED or AMBIGUOUS record built by hand cannot carry a contract `qualify`
    refuses, so `record` can never write one to the map."""
    with pytest.raises(ValueError, match="refused"):
        q.Qualification("ISIN", LHX_ISIN, q.QUALIFIED, "x", (match,))
    with pytest.raises(ValueError, match="refused"):
        q.Qualification("ISIN", LHX_ISIN, q.AMBIGUOUS, "x", (LHX, match))
    with pytest.raises(ValueError, match="ContractDetails"):
        q.Qualification("ISIN", LHX_ISIN, q.QUALIFIED, "x", (SimpleNamespace(**vars(LHX)),))  # type: ignore[arg-type]
    assert q.Qualification("CUSIP", LHX_CUSIP, q.QUALIFIED, "x", (LHX,)).qualified  # LHX's ISIN carries its CUSIP


@pytest.mark.parametrize("id_type, value", [
    ("ISIN", "not-an-isin"),  # the review's case
    ("ISIN", "US5024311096"),  # LHX's ISIN with a wrong check digit
    ("ISIN", "us5024311095"),  # valid once upper-cased, but not the form IBKR is asked for
    ("ISIN", " US5024311095"),
    ("CUSIP", "ZZZ"),
    ("CUSIP", "502431108"),  # LHX's CUSIP with a wrong check digit
    ("CUSIP", "502431109 "),
    ("ISIN", None),
])
def test_a_hand_built_qualification_names_a_valid_identifier(id_type: str, value: Any) -> None:
    """Juno's S13-P06 round 2, R2-2: risk trusts a map row by its ``IBKR:ISIN:`` or ``IBKR:CUSIP:`` source, so a
    record with a contract must name a valid identifier in the form `qualify` asks IBKR for. A contract whose ISIN
    IBKR does not list passes the contract rules, so only this check refuses it; `record` never writes its source."""
    unlisted = details(LHX_CON, "LHX", "NYSE")  # no ISIN listed: `_id_refusal` has nothing to compare
    for code, matches in ((q.QUALIFIED, (unlisted,)), (q.AMBIGUOUS, (unlisted, details(4001, "LHXX", "NYSE")))):
        with pytest.raises(ValueError, match="not a valid"):
            q.Qualification(id_type, value, code, "x", matches)
    assert q.Qualification(id_type, value, q.BAD_ID, "x").code == q.BAD_ID  # no contract: `qualify`'s own BAD_ID form


def test_a_valid_identifier_still_qualifies_a_contract_whose_isin_ibkr_does_not_list() -> None:
    """R2-2 refuses only the form: a valid ISIN or CUSIP still qualifies, and `qualify` asks in that form."""
    unlisted = details(LHX_CON, "LHX", "NYSE")
    for id_type, value in (("ISIN", LHX_ISIN), ("CUSIP", LHX_CUSIP)):
        found = q.Qualification(id_type, value, q.QUALIFIED, "x", (unlisted,))
        assert found.qualified and found.source == f"IBKR:{id_type}:{value}"
    lookup = SimpleNamespace(contracts_by_id=lambda id_type, value: [unlisted])
    assert q.qualify(lookup, "ISIN", " us5024311095 ").source == f"IBKR:ISIN:{LHX_ISIN}"  # type: ignore[arg-type]


def test_record_stamps_the_later_of_the_answer_and_the_write() -> None:
    """Juno's S13-P06 round 1, P3-3: one meaning of ``known_at`` (when Velocity had the mapping). A qualification
    written an hour after IBKR answered is not visible to a replay of that hour; a write clock behind the answer never
    back-dates the row before the answer; a naive write time is refused."""
    found = q.qualify(reader(("ISIN", LHX_ISIN, [LHX])), "ISIN", LHX_ISIN)
    store, written = BarStore(), NOW + dt.timedelta(hours=1)
    assert q.record(store, found, now=lambda: written)
    assert store.con_id("NYSE:LHX", written - dt.timedelta(microseconds=1)) is None
    assert store.con_id("NYSE:LHX", written) == LHX_CON
    behind = BarStore()
    assert q.record(behind, found, now=lambda: NOW - dt.timedelta(minutes=5))
    assert behind.con_id("NYSE:LHX", NOW - dt.timedelta(microseconds=1)) is None
    assert behind.con_id("NYSE:LHX", NOW) == LHX_CON
    with pytest.raises(ValueError):
        q.record(BarStore(), found, now=lambda: NOW.replace(tzinfo=None))


# --------------------------------------------------------------------------------------------- the IBKR reader


def ib_details(con_id: int, symbol: str, venue: str, currency: str = "USD", *, isins: tuple[str, ...] = (),
               **kw: Any) -> SimpleNamespace:
    """ib_async's ContractDetails as the reader reads it (field names as in ib_async 2.1.0)."""
    fields: dict[str, Any] = dict(
        contract=IbContract(conId=con_id, symbol=symbol, secType="STK", currency=currency, exchange="SMART",
                            primaryExchange=venue),
        minTick=0.01, longName=f"{symbol} INC", stockType="COMMON", category="Test category",
        secIdList=[SimpleNamespace(tag="ISIN", value=i) for i in isins], validExchanges="SMART,NYSE,ARCA",
        marketRuleIds="26,26,239")
    fields.update(kw)
    return SimpleNamespace(**fields)


def ibkr_reader(ib: FakeIB, api: Any = API) -> IbkrReader:
    return IbkrReader(ib, now=lambda: NOW, session_start=lambda: OPEN, connected=lambda: True, api=api)  # type: ignore


def test_the_ibkr_lookup_asks_by_isin_for_stocks_at_any_venue_and_reads_no_market_rule() -> None:
    ib = FakeIB(by_id={("ISIN", LHX_ISIN): [ib_details(LHX_CON, "LHX", "NYSE", isins=(LHX_ISIN,))]},
                rules={26: [SimpleNamespace(lowEdge=0.0, increment=0.01)]})
    found = ibkr_reader(ib).contracts_by_id("ISIN", f" {LHX_ISIN.lower()}")
    sent = ib.asked[-1]
    assert (sent.secIdType, sent.secId, sent.secType, sent.exchange, sent.currency, sent.conId) == \
        ("ISIN", LHX_ISIN, "STK", "SMART", "", 0)  # no currency: Canadian and other listings are seen too
    assert found == [t.ContractDetails(LHX_CON, "LHX", "STK", "USD", "NYSE", D("0.01"), NOW, isin=LHX_ISIN,
                                       long_name="LHX INC", stock_type="COMMON", category="Test category",
                                       market_rule_id=26)]
    assert ib.rule_calls == []  # a lookup reads no market rule's bands


def test_a_lookups_known_at_is_when_the_answer_arrived() -> None:
    """Kai's self-review: the mapping's known_at is the time after the answer (the stricter time: a mapping is never
    visible before Velocity had it), and the link must still be up then."""
    times = iter([NOW, NOW + dt.timedelta(seconds=25)])
    ib = FakeIB(by_id={("ISIN", LHX_ISIN): [ib_details(LHX_CON, "LHX", "NYSE", isins=(LHX_ISIN,))]})
    r = IbkrReader(ib, now=lambda: next(times), session_start=lambda: OPEN, connected=lambda: True, api=API)
    found = q.qualify(r, "ISIN", LHX_ISIN)
    assert found.details is not None and found.details.as_of == NOW + dt.timedelta(seconds=25)
    store = BarStore()
    q.record(store, found, now=lambda: NOW)
    assert store.con_id("NYSE:LHX", NOW + dt.timedelta(seconds=24)) is None
    linked = iter([True, False])  # the link drops while IBKR answers
    lost = IbkrReader(ib, now=lambda: NOW, session_start=lambda: OPEN, connected=lambda: next(linked), api=API)
    with pytest.raises(ConnectionError):
        lost.contracts_by_id("ISIN", LHX_ISIN)


def test_qualification_through_the_ibkr_reader_keeps_the_us_listing_only() -> None:
    ib = FakeIB(by_id={("CUSIP", "82509L107"): [ib_details(1001, "SHOP", "TSE", "CAD", isins=(SHOP_ISIN,)),
                                                ib_details(1002, "SHOP", "NYSE", isins=(SHOP_ISIN,))]})
    found = q.qualify(ibkr_reader(ib), "CUSIP", "82509l107")
    assert found.qualified and found.details is not None and found.details.security_id == "NYSE:SHOP"
    assert [r.code for r in found.refused] == [q.CANADIAN_VENUE]


def test_a_lookup_with_a_bad_argument_asks_nothing() -> None:
    ib = FakeIB()
    for id_type, value in (("TICKER", "LHX"), ("ISIN", ""), ("ISIN", "  "), ("ISIN", None)):
        with pytest.raises(ValueError) as caught:
            ibkr_reader(ib).contracts_by_id(id_type, value)  # type: ignore[arg-type]
        assert type(caught.value) is ValueError  # the caller's argument, not IBKR's data
    with pytest.raises(ValueError):
        FakeReader(FakeAccount()).contracts_by_id("TICKER", "LHX")
    assert ib.asked == []


def raising(error: BaseException) -> FakeIB:
    """A client whose contract request ends with ``error``."""
    ib = FakeIB()

    def answer(contract: IbContract) -> list[Any]:
        ib.asked.append(contract)
        raise error

    ib.reqContractDetails = answer  # type: ignore[method-assign]
    return ib


def test_an_identifier_ibkr_does_not_know_is_not_found_on_the_gateway_too() -> None:
    """Juno's S13-P06 round 1, P3-1: the Gateway connection sets ``RaiseRequestErrors``, so IBKR's error 200 (no
    security definition, INFERRED; Sage, task 7) raises ib_async's ``RequestError``; an ISIN lookup reads it as
    "none", so `qualify` says NOT_FOUND, while any other request error still raises (unreadable, never a refusal). A
    CUSIP lookup's 200 still raises: a missing CUSIP data entitlement may give the same code (UNVERIFIED, task 7) and
    must not read as "no such stock" (Kai's self-review)."""
    ib = FakeIB(RaiseRequestErrors=True)
    found = q.qualify(ibkr_reader(ib), "ISIN", LHX_ISIN)
    assert found.code == q.NOT_FOUND and ib.asked[-1].secId == LHX_ISIN
    with pytest.raises(RequestError):
        q.qualify(ibkr_reader(FakeIB(RaiseRequestErrors=True)), "CUSIP", LHX_CUSIP)
    # request errors ib_async raises (504 "Not connected", 10197): 321 is in its warning list, so it never raises
    for error in (RequestError(7, 504, "Not connected"), RequestError(7, 10197, "x"), TimeoutError()):
        with pytest.raises(type(error)):
            q.qualify(ibkr_reader(raising(error)), "ISIN", LHX_ISIN)
    with pytest.raises(RequestError):  # a client library without RequestError: nothing is read as none
        ibkr_reader(FakeIB(RaiseRequestErrors=True), SimpleNamespace(Contract=IbContract)).contracts_by_id(
            "ISIN", LHX_ISIN)
    with pytest.raises(RequestError):  # the send-time read by conId is left as it was: a raise, CONTRACT_UNREADABLE
        ibkr_reader(FakeIB(RaiseRequestErrors=True)).contract(LHX_CON)
    lost = FakeIB(RaiseRequestErrors=True)
    linked = iter([True, False])  # the link drops while IBKR answers "none": no answer is taken
    with pytest.raises(ConnectionError):
        IbkrReader(lost, now=lambda: NOW, session_start=lambda: OPEN, connected=lambda: next(linked),
                   api=API).contracts_by_id("ISIN", LHX_ISIN)


@pytest.mark.parametrize("change", [
    dict(minTick=0.0),  # a tick Velocity cannot use
    dict(isins=(LHX_ISIN, "US0378331005")),  # two ISINs for one contract: the ISIN is evidence in a lookup
    dict(contract=IbContract(conId=0, symbol="LHX", secType="STK", currency="USD", primaryExchange="NYSE")),
])
def test_a_lookup_answer_velocity_cannot_represent_fails_the_whole_lookup(change: dict[str, Any]) -> None:
    fields = {"isins": (LHX_ISIN,), **change}
    ib = FakeIB(by_id={("ISIN", LHX_ISIN): [ib_details(LHX_CON, "LHX", "NYSE", isins=(LHX_ISIN,)),
                                            ib_details(LHX_CON + 1, "LHX", "NYSE", **fields)]})
    with pytest.raises(t.BrokerDataError):
        ibkr_reader(ib).contracts_by_id("ISIN", LHX_ISIN)


def test_the_send_time_read_is_one_request_and_never_blocked_by_an_auxiliary_field() -> None:
    """Kai's self-review: ``contract(con_id)`` is the writer's and risk's send-time read, so it reads no market rule's
    bands, and two ISINs read as none there instead of failing it."""
    ib = FakeIB(details={LHX_CON: [ib_details(LHX_CON, "LHX", "NYSE", isins=(LHX_ISIN, "US0378331005"))]},
                rules={26: [SimpleNamespace(lowEdge=0.0, increment=0.01)]})
    got = ibkr_reader(ib).contract(LHX_CON)
    assert got is not None and got.isin is None and got.market_rule_id == 26 and got.price_increments == ()
    assert ib.rule_calls == [] and len(ib.asked) == 1


def test_the_lookup_and_the_market_rule_fit_ib_async_s_own_classes() -> None:
    """With ib_async's own ``Contract``, ``ContractDetails``, ``TagValue`` and ``PriceIncrement`` (dataclasses and named
    tuples: a misspelt field fails here, not on the Gateway). Runs where ib_async is installed (CI's last step)."""
    ib_async = pytest.importorskip("ib_async")
    import inspect

    answer = ib_async.ContractDetails(
        contract=ib_async.Contract(conId=LHX_CON, symbol="LHX", secType="STK", currency="USD", exchange="SMART",
                                   primaryExchange="NYSE"),
        minTick=0.01, longName="L3HARRIS TECHNOLOGIES INC", stockType="COMMON", category="Aerospace/Defense",
        secIdList=[ib_async.TagValue("ISIN", LHX_ISIN)], validExchanges="SMART,NYSE", marketRuleIds="26,26")
    ib = FakeIB(by_id={("ISIN", LHX_ISIN): [answer]}, details={LHX_CON: [answer]},
                rules={26: [ib_async.PriceIncrement(0.0, 0.0001), ib_async.PriceIncrement(1.0, 0.01)]})
    r = IbkrReader(ib, now=lambda: NOW, session_start=lambda: OPEN, connected=lambda: True, api=ib_async)
    found = q.qualify(r, "ISIN", LHX_ISIN)
    assert found.qualified and type(ib.asked[-1]) is ib_async.Contract and found.details is not None
    assert found.details == dataclasses.replace(LHX, market_rule_id=26)
    got = r.contract(LHX_CON)
    assert got is not None
    ruled = q.with_market_rule(r, got)
    assert ruled.tick_at(D("0.5")) == D("0.0001") and ruled.tick_at(D("50")) == D("0.01")
    assert list(inspect.signature(ib_async.IB.reqMarketRule).parameters) == ["self", "marketRuleId"]
    # P3-1: ib_async's own RequestError, as its wrapper raises it under RaiseRequestErrors (reqId, code, message)
    none = ib_async.RequestError(9, 200, "No security definition has been found for the request")
    assert q.qualify(ibkr_reader(raising(none), ib_async), "ISIN", LHX_ISIN).code == q.NOT_FOUND
    with pytest.raises(ib_async.RequestError):
        q.qualify(ibkr_reader(raising(ib_async.RequestError(9, 504, "Not connected")), ib_async), "ISIN", LHX_ISIN)


def test_the_lookup_needs_the_link() -> None:
    ib = FakeIB(connected=False)
    with pytest.raises(ConnectionError):
        ibkr_reader(ib).contracts_by_id("ISIN", LHX_ISIN)
    with pytest.raises(ConnectionError):
        ibkr_reader(ib).market_rule(26)
    assert ib.asked == [] and ib.rule_calls == []


# --------------------------------------------------------------------------------------------- the market rule


def test_the_smart_routes_market_rule_gives_the_tick_at_a_price() -> None:
    """Rule 26 is the SMART route's (the first pair), never ARCA's 239; ``with_market_rule`` reads its bands, which
    give the tick at a price."""
    rule = [SimpleNamespace(lowEdge=1.0, increment=0.01), SimpleNamespace(lowEdge=0.0, increment=0.0001)]  # unsorted
    ib = FakeIB(details={LHX_CON: [ib_details(LHX_CON, "LHX", "NYSE", isins=(LHX_ISIN,))]}, rules={26: rule})
    r = ibkr_reader(ib)
    plain = r.contract(LHX_CON)
    assert plain is not None and plain.market_rule_id == 26 and plain.tick_at(D("100")) is None
    got = q.with_market_rule(r, plain)
    assert ib.rule_calls == [26] and got.market_rule_id == 26
    assert got.price_increments == (t.PriceIncrement(D("0.0"), D("0.0001")), t.PriceIncrement(D("1.0"), D("0.01")))
    assert [got.tick_at(D(p)) for p in ("0.5", "0.9999", "1", "1.00", "250.37")] == \
        [D("0.0001"), D("0.0001"), D("0.01"), D("0.01"), D("0.01")]
    assert (got.isin, got.long_name, got.category, got.min_tick) == (LHX_ISIN, "LHX INC", "Test category", D("0.01"))
    book = FakeAccount(contracts={LHX_CON: LHX}, market_rules={26: got.price_increments})
    fake = FakeReader(book)
    assert q.with_market_rule(fake, dataclasses.replace(LHX, market_rule_id=26)).price_increments == \
        got.price_increments
    assert fake.market_rule(99) == ()  # a rule IBKR does not answer


@pytest.mark.parametrize("answer", [None, [], [SimpleNamespace(lowEdge=0.0, increment=0.0)],
                                    [SimpleNamespace(lowEdge=0.0, increment=0.01),
                                     SimpleNamespace(lowEdge=0.0, increment=0.0001)],
                                    [SimpleNamespace(lowEdge="x", increment=0.01)], [object()]])
def test_a_market_rule_that_cannot_be_read_leaves_the_tick_unknown(answer: Any) -> None:
    """None is ib_async's answer when IBKR does not answer in its 1-second wait; a zero step, two bands at one edge, a
    value that is not a number: the bands are ``()`` and ``tick_at`` is None (S13-P08 rounds nothing)."""
    ib = FakeIB(details={LHX_CON: [ib_details(LHX_CON, "LHX", "NYSE")]}, rules={26: answer})
    r = ibkr_reader(ib)
    got = q.with_market_rule(r, r.contract(LHX_CON))  # type: ignore[arg-type]
    assert got.market_rule_id == 26 and got.price_increments == () and got.tick_at(D("100")) is None


@pytest.mark.parametrize("exchanges, rules, rule", [
    ("NYSE,SMART,ARCA", "26,239,26", 239),  # Juno's S13-P06 round 1, P3-2 (mutant M27): SMART's own pair, not the first
    ("NYSE,ARCA,SMART", "26,26,239", 239),
    (" SMART , NYSE", " 239 , 26", 239),  # spaces around the entries
])
def test_the_market_rule_is_the_smart_routes_wherever_it_is_listed(exchanges: str, rules: str, rule: int) -> None:
    ib = FakeIB(details={LHX_CON: [ib_details(LHX_CON, "LHX", "NYSE", validExchanges=exchanges,
                                              marketRuleIds=rules)]})
    got = ibkr_reader(ib).contract(LHX_CON)
    assert got is not None and got.market_rule_id == rule


@pytest.mark.parametrize("exchanges, rules", [
    ("NYSE,ARCA", "26,239"),  # SMART not listed
    ("SMART,NYSE", "26"),  # the lists do not pair
    ("SMART,NYSE", "x,26"),  # not a whole number
    ("SMART", "\u00b2"),  # a digit that int() refuses
    ("", ""),  # IBKR gave none
])
def test_no_market_rule_is_read_when_the_smart_route_has_none(exchanges: str, rules: str) -> None:
    ib = FakeIB(details={LHX_CON: [ib_details(LHX_CON, "LHX", "NYSE", validExchanges=exchanges,
                                              marketRuleIds=rules)]})
    r = ibkr_reader(ib)
    got = r.contract(LHX_CON)
    assert got is not None and got.market_rule_id is None and q.with_market_rule(r, got) is got
    assert ib.rule_calls == []


def test_the_contract_details_record_checks_its_bands() -> None:
    bands = (t.PriceIncrement(D("0"), D("0.0001")), t.PriceIncrement(D("1"), D("0.01")))
    rule = dataclasses.replace(LHX, market_rule_id=26, price_increments=bands)
    assert rule.tick_at(D("0.42")) == D("0.0001") and rule.tick_at(D("1")) == D("0.01")
    assert dataclasses.replace(rule, price_increments=bands[1:]).tick_at(D("0.5")) is None  # below the first band
    for bad in (dict(price_increments=bands[::-1]), dict(price_increments=(bands[0], bands[0])),
                dict(market_rule_id=None), dict(price_increments=[*bands]), dict(isin=""), dict(category=""),
                dict(market_rule_id=-1), dict(long_name=None)):
        with pytest.raises(ValueError):
            dataclasses.replace(rule, **bad)
    for price in (D("0"), D("-1"), D("NaN"), 1):
        with pytest.raises(ValueError):
            rule.tick_at(price)  # type: ignore[arg-type]
    for edge, step in ((D("-1"), D("0.01")), (D("0"), D("0")), (D("0"), D("Infinity"))):
        with pytest.raises(ValueError):
            t.PriceIncrement(edge, step)
    assert t.ContractDetails(1, "X", "STK", "USD", "NYSE", D("0.01"), NOW).price_increments == ()  # S13-P04's form


# --------------------------------------------------------------------------------------------- the conId map


def test_a_qualified_contract_is_appended_to_the_map_with_its_known_at() -> None:
    store = BarStore()
    found = q.qualify(reader(("ISIN", LHX_ISIN, [LHX])), "ISIN", LHX_ISIN)
    assert q.record(store, found, now=lambda: NOW) is True
    rows = store._db.execute("SELECT security_id, con_id, source, epoch_us(known_at) FROM security_map").fetchall()
    assert rows == [("NYSE:LHX", LHX_CON, f"IBKR:ISIN:{LHX_ISIN}", int(NOW.timestamp() * 1_000_000))]
    assert store.con_id("NYSE:LHX", NOW) == LHX_CON and store.con_id("NYSE:LHX", NOW - dt.timedelta(seconds=1)) is None
    later = q.qualify(FakeReader(reader(("CUSIP", LHX_CUSIP, [LHX])).book, now=lambda: NOW + dt.timedelta(days=1)),
                      "CUSIP", LHX_CUSIP)
    assert q.record(store, later, now=lambda: NOW + dt.timedelta(days=1)) is False  # already current: not written
    assert store._db.execute("SELECT count(*) FROM security_map").fetchone() == (1,)


def test_following_a_ticker_change_through_the_map() -> None:
    """ADR-009 (PROPOSED for S13/S14): a ticker change is a new name for the same conId; the old name keeps its
    conId, the conId's newest name is the new one, and a change back is recorded again. Append-only throughout."""
    store, con = BarStore(), 107113386  # Meta's conId, renamed from FB to META in 2022 (dates made up here)
    t1, t2, t3 = (dt.datetime(2022, m, 1, tzinfo=UTC) for m in (1, 6, 9))
    assert store.add_mapping("NASDAQ:FB", con, "universe:old.csv", t1)
    assert store.add_mapping("NASDAQ:META", con, f"IBKR:ISIN:US30303M1027", t2)
    assert store.security_id(con, t1) == "NASDAQ:FB" and store.security_id(con, t2) == "NASDAQ:META"
    assert store.security_ids(con, t2) == [("NASDAQ:FB", t1), ("NASDAQ:META", t2)]
    assert store.con_id("NASDAQ:FB", t2) == con  # old bars still join to the conId
    assert store.current_security_id("NASDAQ:FB", t2) == "NASDAQ:META"
    assert store.current_security_id("NASDAQ:FB", t1) == "NASDAQ:FB"
    assert store.current_security_id("NYSE:NONE", t2) == "NYSE:NONE"  # no conId: its own name
    assert store.security_id(con, t1 - dt.timedelta(days=1)) is None
    assert not store.add_mapping("NASDAQ:META", con, "again", t3, reassert=True)  # current both ways: not written
    assert not store.add_mapping("NASDAQ:FB", con, "universe:old.csv", t3)  # a replayed old file never undoes it
    assert store.security_id(con, t3) == "NASDAQ:META"
    assert store.add_mapping("NASDAQ:FB", con, "IBKR:ISIN:US30303M1027", t3, reassert=True)  # IBKR says FB again
    assert store.security_id(con, t3) == "NASDAQ:FB"
    assert store._db.execute("SELECT count(*) FROM security_map").fetchone() == (3,)


def test_record_reasserts_ibkrs_answer_after_a_change_back() -> None:
    """``contracts.record`` is IBKR's answer read now, so it reasserts; the backfill (no reassert) cannot."""
    store, t1 = BarStore(), NOW - dt.timedelta(days=60)
    store.add_mapping("NYSE:LHX", LHX_CON, "universe", t1)
    store.add_mapping("NYSE:LHXW", LHX_CON, "IBKR:ISIN:x", t1 + dt.timedelta(days=1), reassert=True)
    assert q.record(store, q.qualify(reader(("ISIN", LHX_ISIN, [LHX])), "ISIN", LHX_ISIN), now=lambda: NOW) is True
    assert store.security_id(LHX_CON, NOW) == "NYSE:LHX"


def test_the_map_checks_values_where_they_enter() -> None:
    """Kai's lesson (S08-P08): check value ranges where data enters a store."""
    store = BarStore()
    for sid, con, source, at in (("TSE:SHOP", 1, "s", NOW), ("LHX", 1, "s", NOW), ("NYSE:lhx", 1, "s", NOW),
                                 ("NYSE:LHX", 0, "s", NOW), ("NYSE:LHX", True, "s", NOW), ("NYSE:LHX", "1", "s", NOW),
                                 ("NYSE:LHX", 2**63, "s", NOW), ("NYSE:LHX", 1, " ", NOW),
                                 ("NYSE:LHX", 1, "s", NOW.replace(tzinfo=None))):
        with pytest.raises(ValueError):
            store.add_mapping(sid, con, source, at)  # type: ignore[arg-type]
    assert store.add_mapping("NYSE:LHX", 2**63 - 1, "s", NOW)  # the largest BIGINT fits
    with pytest.raises(ValueError, match="one name per conId"):
        store.add_mapping("NYSE:OTHER", 2**63 - 1, "s", NOW)  # a conId has one name at a time
    with pytest.raises(ValueError, match="one conId per name"):
        store.add_mapping("NYSE:LHX", 7, "s", NOW)  # and a name one conId at a time
    store._db.execute("INSERT INTO security_map VALUES ('NYSE:TWIN', 5, 's', ?), ('NYSE:TWIN2', 5, 's', ?), "
                      "('NYSE:TWO', 8, 's', ?), ('NYSE:TWO', 9, 's', ?)", [NOW] * 4)  # as an older store might hold
    with pytest.raises(LookupError):
        store.security_id(5, NOW)  # never a pick
    with pytest.raises(LookupError):
        store.con_id("NYSE:TWO", NOW)  # never a pick either way
    assert store.con_id("NYSE:TWO", NOW - dt.timedelta(seconds=1)) is None


def run_backfill(tmp_path: Path, rows: list[dict[str, str]], db: Path, name: str = "u.csv") -> int:
    import importlib.util

    spec = importlib.util.spec_from_file_location("backfill_con_ids", ROOT / "scripts" / "backfill_con_ids.py")
    script = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(script)  # type: ignore[union-attr]
    path = tmp_path / name
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["symbol", "status", "security_id", "con_id"])
        writer.writeheader()
        writer.writerows(rows)
    return int(script.main([str(path), "--db", str(db)]))


def test_the_backfill_skips_and_counts_a_bad_row(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Kai's S08-P08 lesson: one bad row never ends a batch job. A conId listed under two names (AXNX and MIMI in
    BROAD_UNIVERSE_2026-10-12.csv) is skipped for both, never picked; a refused row is named and the exit code is 1."""
    db = tmp_path / "bars.duckdb"
    rows = [{"symbol": "AXNX", "status": "US", "security_id": "NASDAQ:AXNX", "con_id": "879861364"},
            {"symbol": "BAD", "status": "US", "security_id": "TSE:BAD", "con_id": "11"},
            {"symbol": "NUM", "status": "US", "security_id": "NYSE:NUM", "con_id": "x12"},
            {"symbol": "LHX", "status": "US", "security_id": "NYSE:LHX", "con_id": str(LHX_CON)},
            {"symbol": "MIMI", "status": "US", "security_id": "NASDAQ:MIMI", "con_id": "879861364"},
            {"symbol": "GREY", "status": "CANADIAN_ONLY", "security_id": "", "con_id": ""}]
    assert run_backfill(tmp_path, rows, db) == 1
    out = capsys.readouterr().out
    assert "recorded 1 new conId mappings" in out and "skipped 1 conId(s)" in out and "refused 2 row(s)" in out
    store = BarStore(str(db))
    assert store.con_id("NYSE:LHX", dt.datetime.now(UTC)) == LHX_CON
    assert store.security_id(879861364, dt.datetime.now(UTC)) is None
    store.close()
    assert run_backfill(tmp_path, rows[3:4], db) == 0  # a re-run adds nothing
    assert "recorded 0 new" in capsys.readouterr().out


def test_a_replayed_universe_file_never_undoes_a_rename(tmp_path: Path) -> None:
    """The review's case: FB from the backfill, META from IBKR's qualification, then the old file replayed."""
    db, con = tmp_path / "bars.duckdb", 107113386
    old = [{"symbol": "FB", "status": "US", "security_id": "NASDAQ:FB", "con_id": str(con)}]
    assert run_backfill(tmp_path, old, db) == 0
    store = BarStore(str(db))
    meta = t.ContractDetails(con, "META", "STK", "USD", "NASDAQ", D("0.01"), dt.datetime.now(UTC))
    assert q.record(store, q.Qualification("ISIN", "US30303M1027", q.QUALIFIED, "test", (meta,)),
                    now=lambda: dt.datetime.now(UTC))
    store.close()
    assert run_backfill(tmp_path, old, db) == 0
    store = BarStore(str(db))
    assert store.current_security_id("NASDAQ:FB", dt.datetime.now(UTC)) == "NASDAQ:META"
    store.close()


def test_a_replayed_universe_file_never_renames_a_conid_ibkr_named_first(tmp_path: Path,
                                                                          capsys: pytest.CaptureFixture[str]) -> None:
    """Juno's S13-P06 round 1, P2-2 (her ``repro_replay.py`` R1): IBKR's qualification first, then an old universe file
    whose name has no conId yet (a fresh store). The file's row is skipped and counted apart, IBKR's name stays, and
    the exit code stays 0 (the map is right, no row is bad)."""
    db, con = tmp_path / "bars.duckdb", 107113386
    store = BarStore(str(db))
    meta = t.ContractDetails(con, "META", "STK", "USD", "NASDAQ", D("0.01"), NOW)
    assert q.record(store, q.Qualification("ISIN", "US30303M1027", q.QUALIFIED, "test", (meta,)), now=lambda: NOW)
    store.close()
    old = [{"symbol": "FB", "status": "US", "security_id": "NASDAQ:FB", "con_id": str(con)}]
    assert run_backfill(tmp_path, old, db) == 0
    out = capsys.readouterr().out
    assert "recorded 0 new" in out and "kept IBKR's answer over 1 row(s)" in out and "NASDAQ:FB" in out
    assert "refused" not in out
    store, later = BarStore(str(db)), dt.datetime.now(UTC) + dt.timedelta(seconds=1)
    assert store.security_id(con, later) == "NASDAQ:META"
    assert store.current_security_id("NASDAQ:META", later) == "NASDAQ:META"
    assert store.con_id("NASDAQ:FB", later) is None
    assert store._db.execute("SELECT count(*) FROM security_map").fetchone() == (1,)
    store.close()


def test_only_ibkrs_own_answer_changes_what_ibkr_answered() -> None:
    """P2-2 in the store: without ``reassert`` no row gives a conId another name than IBKR last gave it, or IBKR's
    name another conId, whenever the row is dated; IBKR's own answer (``reassert``) still records a change."""
    store, con = BarStore(), 107113386
    t1, t2 = dt.datetime(2022, 1, 1, tzinfo=UTC), dt.datetime(2022, 6, 1, tzinfo=UTC)
    after = t2 + dt.timedelta(days=1)
    assert store.add_mapping("NASDAQ:META", con, "IBKR:ISIN:US30303M1027", t2, reassert=True)
    with pytest.raises(SupersededByIbkr, match="says NASDAQ:META is conId 107113386"):
        store.add_mapping("NASDAQ:FB", con, "universe:old.csv", after)  # a new name for IBKR's conId
    with pytest.raises(SupersededByIbkr):
        store.add_mapping("NASDAQ:FB", con, "universe:old.csv", t1)  # dated before IBKR's answer: refused too
    with pytest.raises(SupersededByIbkr, match="NASDAQ:META is conId 107113386"):
        store.add_mapping("NASDAQ:META", 7, "universe:old.csv", after)  # IBKR's name to another conId
    assert issubclass(SupersededByIbkr, ValueError)  # every caller that skips a refused row skips it
    assert not store.add_mapping("NASDAQ:META", con, "universe:new.csv", after)  # agrees with IBKR: already current
    assert store.add_mapping("NYSE:NEW", 8, "universe:new.csv", after)  # IBKR answered neither: written
    assert store.add_mapping("NASDAQ:FB", con, "IBKR:ISIN:US30303M1027", after, reassert=True)  # IBKR itself
    assert store.security_id(con, after) == "NASDAQ:FB"
    assert store._db.execute("SELECT count(*) FROM security_map").fetchone() == (3,)


def test_an_ibkr_answer_ibkr_has_since_moved_on_does_not_block_a_file() -> None:
    """Kai's self-review of the P2-2 fix: only IBKR's answers that still stand block a row. IBKR named conId 107 FB,
    then META (a rename); a new company later took the FB ticker. A file's FB -> 999 is not against IBKR (IBKR no
    longer says FB is 107), so it is written. The other way round: IBKR gave the name XYZ to 501 and later to 502; 501's
    old name no longer blocks a file that names 501 otherwise."""
    store, t1, t2 = BarStore(), dt.datetime(2022, 1, 1, tzinfo=UTC), dt.datetime(2022, 6, 1, tzinfo=UTC)
    after = t2 + dt.timedelta(days=1)
    store.add_mapping("NASDAQ:FB", 107, "IBKR:ISIN:US30303M1027", t1, reassert=True)
    store.add_mapping("NASDAQ:META", 107, "IBKR:ISIN:US30303M1027", t2, reassert=True)
    assert store.add_mapping("NASDAQ:FB", 999, "universe:new.csv", after)
    assert store.con_id("NASDAQ:FB", after) == 999 and store.security_id(107, after) == "NASDAQ:META"
    store.add_mapping("NYSE:XYZ", 501, "IBKR:ISIN:US0378331005", t1, reassert=True)
    store.add_mapping("NYSE:XYZ", 502, "IBKR:ISIN:US5949181045", t2, reassert=True)
    assert store.add_mapping("NYSE:XYZW", 501, "universe:new.csv", after)
    with pytest.raises(SupersededByIbkr):
        store.add_mapping("NYSE:XYZ", 503, "universe:new.csv", after)  # IBKR's answer for XYZ, 502, still stands


def test_the_map_is_written_only_by_appending() -> None:
    """DATA_CONTRACTS §1: the store's code has no UPDATE or DELETE of the map, and every write is an INSERT."""
    text = (ROOT / "velocity" / "data" / "store.py").read_text(encoding="utf-8").upper()
    assert "UPDATE SECURITY_MAP" not in text and "DELETE FROM SECURITY_MAP" not in text
    assert text.count("INSERT INTO SECURITY_MAP") == 1


NOT_MAP_SOURCES = frozenset({"IBKR:TRADES", "IBKR:DELAYED"})  # a bar's and a delayed price's source, never the map's


def _top_level_name(stmt: ast.stmt) -> str:
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return stmt.name
    if isinstance(stmt, ast.Assign):
        return ",".join(ast.unparse(t) for t in stmt.targets)
    if isinstance(stmt, ast.AnnAssign):
        return ast.unparse(stmt.target)
    return f"line {stmt.lineno}"


def test_only_contracts_record_writes_ibkrs_answer_to_the_map() -> None:
    """Juno's S13-P06 round 2, R2-2: risk trusts a map row whose source starts ``IBKR:ISIN:`` or ``IBKR:CUSIP:``, and
    only ``reassert`` goes against IBKR's standing answer. So in Velocity's code (``velocity/``, ``scripts/``) only
    `velocity.broker.contracts` passes ``reassert=True`` (in `record`) or builds an ``IBKR:`` source
    (`Qualification.source`); the store only names the prefixes it reads. A bar's or a delayed price's ``IBKR:``
    label is not the map's."""
    reasserts: set[tuple[str, str]] = set()
    builders: set[tuple[str, str]] = set()
    for path in sorted([*(ROOT / "velocity").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]):
        name = path.relative_to(ROOT).as_posix()
        for stmt in ast.parse(path.read_text(encoding="utf-8")).body:
            for node in ast.walk(stmt):
                if isinstance(node, ast.keyword) and node.arg == "reassert" and not (
                        isinstance(node.value, ast.Constant) and node.value.value is False):
                    reasserts.add((name, _top_level_name(stmt)))
                if (isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("IBKR:")
                        and node.value not in NOT_MAP_SOURCES):  # an f-string's literal parts are Constants too
                    builders.add((name, _top_level_name(stmt)))
    assert reasserts == {("velocity/broker/contracts.py", "record")}
    assert builders == {("velocity/broker/contracts.py", "Qualification"), ("velocity/data/store.py", "IBKR_SOURCE"),
                        ("velocity/data/store.py", "QUALIFIED_SOURCES")}


def test_only_contracts_record_and_the_backfill_write_the_conid_map() -> None:
    """Vera's check of R2-2: the scan above sees literals only. A new writer that passes ``**{"reassert": True}``, an
    imported `QUALIFIED_SOURCES` or `IBKR_SOURCE` plus an id, or a `Qualification.source` beside another conId would
    pass it, and risk would trust that row. So the writers are pinned too: in Velocity's code only `contracts.record`
    and the backfill reach ``add_mapping``, and the backfill writes a ``universe:`` source with no keyword at all (no
    ``reassert``, no ``**``). Only the store's own code inserts into ``security_map``."""
    writers: set[tuple[str, str]] = set()
    backfill_calls: list[ast.Call] = []
    for path in sorted([*(ROOT / "velocity").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]):
        name = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        if name != "velocity/data/store.py":
            assert "INSERT INTO SECURITY_MAP" not in " ".join(text.upper().split()), name
        for stmt in ast.parse(text).body:
            for node in ast.walk(stmt):
                if ((isinstance(node, ast.Attribute) and node.attr == "add_mapping")
                        or (isinstance(node, ast.Name) and node.id == "add_mapping")
                        or (isinstance(node, ast.Constant) and node.value == "add_mapping")):  # getattr(store, "...")
                    writers.add((name, _top_level_name(stmt)))
                if (name == "scripts/backfill_con_ids.py" and isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Attribute) and node.func.attr == "add_mapping"):
                    backfill_calls.append(node)
    assert writers == {("velocity/broker/contracts.py", "record"), ("scripts/backfill_con_ids.py", "main")}
    (call,) = backfill_calls
    assert len(call.args) == 4 and not call.keywords  # security_id, con_id, source, known_at: positional only
    assert ast.unparse(call.args[2]).startswith("f'universe:")


# --------------------------------------------------------------------------------------------- risk's live source


QUALIFIED_BY = f"IBKR:ISIN:{LHX_ISIN}"  # the source `contracts.record` writes for LHX


def mapped_store(*pairs: tuple[str, int]) -> BarStore:
    store = BarStore()
    for sid, con in pairs:
        store.add_mapping(sid, con, QUALIFIED_BY, NOW - dt.timedelta(days=30))
    return store


def live_source(book: FakeAccount, store: BarStore, at: dt.datetime = NOW) -> QualifiedContracts:
    return QualifiedContracts(con_id_of=lambda sid: store.qualified_con_id(sid, at),
                              details_of=FakeReader(book).contract)


def test_the_live_source_reads_a_qualified_contract_fresh() -> None:
    book = account(("ISIN", LHX_ISIN, [LHX]))
    got = live_source(book, mapped_store(("NYSE:LHX", LHX_CON))).contract("NYSE:LHX")
    assert got == Contract("NYSE:LHX", "STK", "USD", "NYSE", con_id=LHX_CON, industry="Aerospace/Defense")
    book.contracts[LHX_CON] = dataclasses.replace(LHX, symbol="LHXW")  # IBKR's answer now: read at each call
    assert live_source(book, mapped_store(("NYSE:LHX", LHX_CON))).contract("NYSE:LHX").security_id == "NYSE:LHXW"


@pytest.mark.parametrize("case, vetoes", [
    ("approved", set()),
    ("no conId in the map", {"CONTRACT_UNKNOWN"}),
    ("IBKR knows none", {"CONTRACT_UNKNOWN"}),
    ("no link", {"CONTRACT_UNREADABLE"}),
    ("another conId answered", {"CONTRACT_UNREADABLE"}),
    ("the map gives no conId but text", {"CONTRACT_UNREADABLE"}),
    ("the map gives two conIds at once", {"CONTRACT_UNREADABLE"}),
    ("a Canadian listing", {"CONTRACT_MISMATCH", "NOT_US_VENUE", "NOT_USD"}),
    ("the ticker changed", {"CONTRACT_MISMATCH"}),
])
def test_an_unknown_or_unreadable_contract_is_a_veto(tmp_path: Path, case: str, vetoes: set[str]) -> None:
    """S12-P02: risk reviews a BUY of NYSE:LHX through the live source on a PAPER account; each failure is its veto."""
    book = account(("ISIN", LHX_ISIN, [LHX]))
    store = mapped_store(("NYSE:LHX", LHX_CON))
    source: Any = live_source(book, store)
    if case == "no conId in the map":
        source = live_source(book, BarStore())
    elif case == "IBKR knows none":
        book.contracts.clear()
    elif case == "no link":
        book.lose_link(NOW)
    elif case == "another conId answered":
        source = QualifiedContracts(con_id_of=lambda sid: LHX_CON, details_of=lambda c: dataclasses.replace(LHX,
                                                                                                         con_id=7))
    elif case == "the map gives no conId but text":
        source = QualifiedContracts(con_id_of=lambda sid: str(LHX_CON), details_of=FakeReader(book).contract)  # type: ignore
    elif case == "the map gives two conIds at once":
        store._db.execute("INSERT INTO security_map VALUES ('NYSE:LHX', 7, ?, ?)",
                          [QUALIFIED_BY, NOW - dt.timedelta(days=30)])  # beside LHX's own row, at the same time
    elif case == "a Canadian listing":
        book.contracts[LHX_CON] = details(LHX_CON, "LHX", "TSE", "CAD")
    elif case == "the ticker changed":
        book.contracts[LHX_CON] = dataclasses.replace(LHX, symbol="L3H")
    r = risk(tmp_path, mode="PAPER", contracts=source, account=Account("DU0000001"))
    verdict = r.review(buy(SID, con_id=LHX_CON))
    contract_codes = codes(verdict) & {"CONTRACT_UNKNOWN", "CONTRACT_UNREADABLE", "CONTRACT_MISMATCH",
                                       "NOT_US_VENUE", "NOT_USD", "NOT_A_STOCK"}
    assert contract_codes == vetoes
    assert (type(verdict) is Vetoed) is bool(vetoes)
    if not vetoes:
        assert type(verdict) is Approval


def test_the_wired_source_reads_the_map_at_the_engine_clocks_now() -> None:
    """``engine.wiring.qualified_contracts``: a mapping recorded after the decision event is not seen (fails closed:
    CONTRACT_UNKNOWN), one recorded before it is."""
    clock = clock_at()
    store, book = BarStore(), account(("ISIN", LHX_ISIN, [LHX]))
    source = qualified_contracts(store, clock, FakeReader(book))
    store.add_mapping("NYSE:LHX", LHX_CON, QUALIFIED_BY, clock.now() + dt.timedelta(minutes=1))
    assert source.contract("NYSE:LHX") is None
    store.add_mapping("NYSE:LHX", LHX_CON, QUALIFIED_BY, clock.now() - dt.timedelta(minutes=1))
    got = source.contract("NYSE:LHX")
    assert got is not None and got.con_id == LHX_CON


def bar(security_id: str, con_id: int, known_at: dt.datetime) -> Bar:
    return Bar(security_id, ticker_of(security_id), known_at.date(), D("10"), D("11"), D("9"), D("10"), 1000,
               "test", known_at, "OK", con_id)


def test_risks_live_source_reads_only_conids_ibkr_qualified_by_isin_or_cusip(tmp_path: Path) -> None:
    """Juno's S13-P06 round 1, P2-3 (her recommended option): in PAPER and LIVE, a conId from a universe file (resolved
    by symbol and company name), a bar pull or any other source is never read; the security is CONTRACT_UNKNOWN until
    IBKR has qualified it by ISIN or CUSIP (fails closed)."""
    clock = clock_at()
    earlier = clock.now() - dt.timedelta(days=1)
    store, book = BarStore(), account(("ISIN", LHX_ISIN, [LHX]))
    store.add_mapping("NYSE:LHX", LHX_CON, "universe:UNIVERSE_CHECK_2026-10-12.csv", earlier)
    store.add([bar("NYSE:LHX", LHX_CON, earlier)])
    store._db.execute("INSERT INTO security_map VALUES ('NYSE:LHX', ?, 'IBKR:CONID:1', ?)",
                      [LHX_CON, earlier + dt.timedelta(minutes=1)])  # an IBKR source, but not an ISIN or CUSIP
    assert store.con_id("NYSE:LHX", clock.now()) == LHX_CON  # the unfiltered read sees them
    assert store.qualified_con_id("NYSE:LHX", clock.now()) is None  # risk's read does not
    source = qualified_contracts(store, clock, FakeReader(book))
    verdict = risk(tmp_path, mode="PAPER", contracts=source, account=Account("DU0000001")).review(
        buy(SID, con_id=LHX_CON))
    assert type(verdict) is Vetoed and "CONTRACT_UNKNOWN" in codes(verdict)
    store._db.execute("INSERT INTO security_map VALUES ('NYSE:LHX', ?, ?, ?)",
                      [LHX_CON, f"IBKR:CUSIP:{LHX_CUSIP}", earlier + dt.timedelta(hours=1)])
    assert store.qualified_con_id("NYSE:LHX", clock.now()) == LHX_CON  # a CUSIP qualification counts as well
    assert store.qualified_con_id("NYSE:LHX", earlier) is None  # and only from its known_at
    assert type(risk(tmp_path, mode="PAPER", contracts=source, account=Account("DU0000001")).review(
        buy(SID, con_id=LHX_CON))) is Approval


def test_risks_conid_is_the_newest_qualification_each_from_its_own_known_at() -> None:
    """Juno's S13-P06 round 2, R2-1 (her mutant N18, ``max`` to ``min`` in ``qualified_con_id``): IBKR qualified
    NASDAQ:FB as conId 107 and, a day later, as 999 (a new company on the old ticker; 107 is META by then). Each conId
    is read from its own ``known_at`` on, so risk's fresh read is the FB it asked for, not the oldest qualification."""
    meta_isin, new_isin = "US30303M1027", "US1234567899"  # Meta's ISIN; a made-up valid one for the new company
    day0, day1 = NOW, NOW + dt.timedelta(days=1)
    old, new = details(107, "FB", "NASDAQ", isin=meta_isin), details(999, "FB", "NASDAQ", isin=new_isin)
    book, store = account(("ISIN", meta_isin, [old]), ("ISIN", new_isin, [new])), BarStore()
    for isin, at in ((meta_isin, day0), (new_isin, day1)):
        clock = lambda at=at: at  # noqa: E731
        assert q.record(store, q.qualify(FakeReader(book, now=clock), "ISIN", isin), now=clock)
    tick = dt.timedelta(microseconds=1)
    assert store.qualified_con_id("NASDAQ:FB", day0 - tick) is None
    assert store.qualified_con_id("NASDAQ:FB", day0) == 107
    assert store.qualified_con_id("NASDAQ:FB", day1 - tick) == 107
    assert store.qualified_con_id("NASDAQ:FB", day1) == 999
    assert store.qualified_con_id("NASDAQ:FB", day1 + dt.timedelta(days=30)) == 999
    book.contracts[107] = dataclasses.replace(old, symbol="META")  # IBKR's answer for 107 now
    got = live_source(book, store, at=day1).contract("NASDAQ:FB")
    assert got is not None and (got.security_id, got.con_id) == ("NASDAQ:FB", 999)  # not META: no CONTRACT_MISMATCH


def test_the_qualified_sources_are_the_ones_record_writes() -> None:
    for id_type, value in (("ISIN", LHX_ISIN), ("CUSIP", LHX_CUSIP)):
        found = q.qualify(reader((id_type, value, [LHX])), id_type, value)
        assert found.source.startswith(QUALIFIED_SOURCES)
    assert {s.split(":")[1] for s in QUALIFIED_SOURCES} == set(t.ID_TYPES)


# --------------------------------------------------------------------------------------------- R4-4: listing names


def test_the_sessions_research_view_gives_the_ibkr_listing_name(tmp_path: Path) -> None:
    """Juno's S11-P03 round 4, R4-4: the session builds its provider from the universe file, so its view gives the
    name the research lookups pass with the ISIN; Talanx's run on Telix's ticker gets no listing and is named."""
    feed(tmp_path, [tlx(1, TELIX, TELIX_ISIN), tlx(2, TALANX, TALANX_ISIN)])
    universe = [{"symbol": "TLX", "status": "US", "security_id": "NASDAQ:TLX", "con_id": "1", "ibkr_name": TELIX_IBKR},
                {"symbol": "GREY", "status": "CANADIAN_ONLY", "security_id": "", "ibkr_name": ""}]
    unmatched: list[str] = []
    provider = research_provider(tmp_path, universe, unmatched=unmatched)
    view = ResearchView(provider, clock_at(dt.date(2026, 10, 7)))
    assert view.listing_name("NASDAQ:TLX") == TELIX_IBKR and view.listing_name("NYSE:LHX") is None
    assert {c.isin: c.security_id for c in view.candidates()} == {TELIX_ISIN: "NASDAQ:TLX", TALANX_ISIN: None}
    assert len(unmatched) == 1 and "Talanx" in unmatched[0]


def test_the_universe_file_gives_every_us_row_its_name(tmp_path: Path) -> None:
    feed(tmp_path, [])
    with (ROOT / "docs" / "research" / "UNIVERSE_CHECK_2026-10-12.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    view = ResearchView(research_provider(tmp_path, rows), clock_at())
    assert view.listing_name("NYSE:LHX") == "L3HARRIS TECHNOLOGIES INC"
    assert all(view.listing_name(r["security_id"]) == r["ibkr_name"] for r in rows if r["status"] == "US")


def test_one_malformed_report_never_stops_the_sessions_provider(tmp_path: Path) -> None:
    """Kai's self-review: a report whose company name is not text (or whose instrument is not an object) is rejected
    by the provider, and it no longer crashes the mapping at the session's start."""
    bad_name, bad_instrument = tlx(3, TELIX, TELIX_ISIN), tlx(4, TELIX, TELIX_ISIN)
    bad_name["instrument"]["company_name"] = 123
    feed(tmp_path, [tlx(1, TELIX, TELIX_ISIN), bad_name, bad_instrument])
    universe = [{"symbol": "TLX", "status": "US", "security_id": "NASDAQ:TLX", "ibkr_name": TELIX_IBKR}]
    view = ResearchView(research_provider(tmp_path, universe), clock_at(dt.date(2026, 10, 7)))
    assert view.listing_name("NASDAQ:TLX") == TELIX_IBKR
    reports = [r for r in FileResearchProvider(tmp_path).scan()]
    broken = dataclasses.replace(reports[0], data={**reports[0].data, "instrument": "x"})
    assert securities_from_universe(universe, [broken]) == {}  # no company named: no listing, no crash
