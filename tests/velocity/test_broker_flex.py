"""Flex execution history (S13-P04; ARCHITECTURE §4.2, EX-2; ADR-016 rule 6, ADR-002 rule 7).

The statement is a saved fixture with made-up ids; the HTTP opener is a fake, so nothing connects. The token is a
fake value and the tests check it never reaches an error text or the object.
"""

from __future__ import annotations

import datetime as dt
import io
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from velocity.broker import flex
from velocity.broker.flex import ExecutionHistory, FlexUnavailable, OutsideStatement, parse_statement
from velocity.broker.types import BrokerDataError
from velocity.reporting import redact

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 10, 14, 12, 0, tzinfo=UTC)
FIXTURE = Path(__file__).parent / "fixtures" / "flex" / "statement_2026-10-09_2026-10-13.xml"
TOKEN = "fake-flex-token-0123456789abcdef"
SENT = ('<FlexStatementResponse timestamp="14 October, 2026 08:00 AM EDT"><Status>Success</Status>'
        '<ReferenceCode>1111111111</ReferenceCode>'
        '<Url>https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService/GetStatement</Url>'
        '</FlexStatementResponse>')
NOT_READY = ('<FlexStatementResponse><Status>Warn</Status><ErrorCode>1019</ErrorCode>'
             '<ErrorMessage>Statement generation in progress. Please try again shortly.</ErrorMessage>'
             '</FlexStatementResponse>')


class Opener:
    """A fake urlopen: answers in order and records the URLs asked."""

    def __init__(self, *answers: str | Exception) -> None:
        self.answers, self.urls = list(answers), []  # type: ignore[var-annotated]

    def __call__(self, request: Any, timeout: float) -> Any:
        self.urls.append(request.full_url)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer.encode("utf-8"))


def history(opener: Opener, token: str | None = TOKEN, **kw: Any) -> ExecutionHistory:
    kw.setdefault("sleep", lambda seconds: None)
    return ExecutionHistory("000000", now=lambda: NOW, secret=lambda name: token if name == flex.FLEX_TOKEN else None,
                            urlopen=opener, **kw)


def test_the_polls_really_wait_by_default() -> None:
    """Review (S13-P04): a no-op default would run every poll at once and never get a statement."""
    assert ExecutionHistory.__dataclass_fields__["sleep"].default is flex.time.sleep


def test_the_fixture_parses_to_api_shaped_executions() -> None:
    st = parse_statement(FIXTURE.read_text(), known_at=NOW, account_id="DU0000001")
    assert (st.from_date, st.to_date, st.other_rows, st.unreadable) == (dt.date(2026, 10, 9), dt.date(2026, 10, 13),
                                                                         1, ())
    first, sale, other = st.executions
    assert (first.exec_id, first.order_ref, first.side, first.quantity, first.price, first.commission) == (
        "0000f1a1.0001.01.01", "velpaper-I000", "BOT", 50, Decimal("100.10"), Decimal("1.00"))
    assert first.executed_at == dt.datetime(2026, 10, 9, 13, 30, 1, tzinfo=UTC)  # 09:30:01 New York (EDT)
    assert first.broker_ref.perm_id == 1000001 and first.source == "FLEX" and first.known_at == NOW
    assert first.currency == first.commission_currency == "USD"
    assert (sale.side, sale.quantity) == ("SLD", 20)  # Flex writes a sale as a negative quantity
    assert other.order_ref == "" and other.con_id == 5151  # a row without Velocity's orderRef is kept, not dropped


def test_an_order_level_row_is_not_counted_twice() -> None:
    st = parse_statement(FIXTURE.read_text(), known_at=NOW)
    assert [e.exec_id for e in st.executions].count("0000f1a1.0001.01.01") == 1 and st.other_rows == 1


def test_another_account_is_refused() -> None:
    with pytest.raises(BrokerDataError, match="another account"):
        parse_statement(FIXTURE.read_text(), known_at=NOW, account_id="DU0000002")


@pytest.mark.parametrize("answer", [None, "", 7])
def test_a_wired_account_that_names_no_account_refuses_the_statement(answer: object) -> None:
    """S14-P03 K3 (P2-3): an ``account_id`` that answers no account would make ``parse_statement`` skip the comparison
    and accept another account's statement; it fails closed instead. Unwired (None), no comparison is made, as before."""
    with pytest.raises(BrokerDataError, match="account is unknown"):
        history(Opener(SENT, FIXTURE.read_text()), account_id=lambda: answer).executions(
            dt.date(2026, 10, 12), dt.date(2026, 10, 13))
    assert len(history(Opener(SENT, FIXTURE.read_text())).executions(dt.date(2026, 10, 12), dt.date(2026, 10, 13))) == 2


@pytest.mark.parametrize("change", [('buySell="SELL"', 'buySell="SELL (Ca.)"'), ('quantity="-20"', 'quantity="-20.5"'),
                                    ('dateTime="20261013;093000"', 'dateTime="2026-10-13 09:30"'),
                                    ('tradePrice="104.55"', 'tradePrice="x"')])
def test_an_unreadable_row_is_reported_and_blocks_the_answer(change: tuple[str, str]) -> None:
    text = FIXTURE.read_text().replace(*change, 1)
    st = parse_statement(text, known_at=NOW)
    assert len(st.unreadable) == 1 and st.unreadable[0].startswith("0000f1a1.0002.01.01")
    with pytest.raises(BrokerDataError, match="could not be read"):
        history(Opener(SENT, text)).executions(dt.date(2026, 10, 9), dt.date(2026, 10, 13))


@pytest.mark.parametrize("bad", ['<!DOCTYPE x [<!ENTITY a "b">]><x/>', "<FlexQueryResponse>", "not xml"])
def test_untrusted_or_broken_xml_is_refused(bad: str) -> None:
    with pytest.raises(BrokerDataError):
        parse_statement(bad, known_at=NOW)


def test_executions_on_the_trade_dates_asked() -> None:
    opener = Opener(SENT, NOT_READY, FIXTURE.read_text())
    slept: list[float] = []
    h = history(opener, sleep=slept.append, account_id=lambda: "DU0000001")
    got = h.executions(dt.date(2026, 10, 12), dt.date(2026, 10, 13))
    assert [e.exec_id for e in got] == ["0000f1a1.0002.01.01", "0000f1a1.0003.01.01"]
    assert slept == [10.0]  # one wait while IBKR generated the statement
    assert opener.urls[0].startswith(flex.SEND_URL + "?") and "q=000000" in opener.urls[0]
    assert "q=1111111111" in opener.urls[1]


def test_days_outside_the_statement_are_never_none() -> None:
    with pytest.raises(OutsideStatement):
        history(Opener(SENT, FIXTURE.read_text())).executions(dt.date(2026, 10, 8), dt.date(2026, 10, 9))
    with pytest.raises(ValueError):
        history(Opener()).executions(dt.date(2026, 10, 13), dt.date(2026, 10, 12))


def test_the_token_comes_only_from_the_keychain_and_never_shows() -> None:
    asked: list[str] = []
    h = ExecutionHistory("000000", now=lambda: NOW, secret=lambda name: asked.append(name) or None, urlopen=Opener())
    with pytest.raises(FlexUnavailable, match="no Flex token"):
        h.statement()
    assert asked == ["velocity-flex-token"]
    assert ExecutionHistory.__dataclass_fields__["secret"].default is flex.read_secret  # the Keychain reader
    redact.register_secret(TOKEN)  # as the Keychain reader does for every value it returns
    try:
        h = history(Opener(SENT, ConnectionResetError(f"reset while fetching ...?t={TOKEN}")))
        with pytest.raises(FlexUnavailable) as caught:
            h.statement()
        assert TOKEN not in str(caught.value) and TOKEN not in repr(h) and TOKEN not in str(vars(h))
        refused = history(Opener(f"<FlexStatementResponse><Status>Fail</Status><ErrorCode>1012</ErrorCode>"
                                 f"<ErrorMessage>Token {TOKEN} has expired.</ErrorMessage></FlexStatementResponse>"))
        with pytest.raises(FlexUnavailable) as caught:
            refused.statement()
        assert TOKEN not in str(caught.value) and "1012" in str(caught.value)
    finally:
        redact.clear_secrets()


def test_only_ibkr_over_https_is_fetched() -> None:
    elsewhere = SENT.replace("https://ndcdyn.interactivebrokers.com", "http://ndcdyn.interactivebrokers.com")
    with pytest.raises(FlexUnavailable, match="outside"):
        history(Opener(elsewhere)).statement()
    lookalike = SENT.replace("ndcdyn.interactivebrokers.com", "interactivebrokers.com.example.net")
    with pytest.raises(FlexUnavailable, match="outside"):
        history(Opener(lookalike)).statement()


def test_a_statement_never_ready_is_unavailable() -> None:
    with pytest.raises(FlexUnavailable, match="not ready"):
        history(Opener(SENT, *[NOT_READY] * 3), polls=3).statement()


# -- Juno's review, round 1 (S13-P04, 2026-11-15) -----------------------------------------------------------------


@pytest.mark.parametrize("rows", [1, 4])
def test_a_row_without_its_level_of_detail_is_unreadable(rows: int) -> None:
    """P2-5: a query set up without Level of Detail would otherwise read every row as an aggregate and answer
    "none" for covered days (ADR-016 rule 6)."""
    text = FIXTURE.read_text().replace(' levelOfDetail="EXECUTION"', "", rows).replace(' levelOfDetail="ORDER"', "",
                                                                                         rows // 4)
    st = parse_statement(text, known_at=NOW)
    assert len(st.unreadable) == rows and all("levelOfDetail" in u for u in st.unreadable)
    with pytest.raises(BrokerDataError, match="could not be read"):
        history(Opener(SENT, text)).executions(dt.date(2026, 10, 12), dt.date(2026, 10, 13))


CONVERSION = ('<Trade accountId="DU0000001" assetCategory="CASH" symbol="USD.CAD" conid="15016062" currency="CAD" '
              'buySell="BUY" quantity="1000" tradePrice="1.3801" ibCommission="-2.00" ibCommissionCurrency="USD" '
              'ibExecID="0000f1a1.0004.01.01" ibOrderID="1000004" orderReference="" dateTime="20261008;101500" '
              'tradeDate="20261008" levelOfDetail="EXECUTION" />')


def test_a_currency_conversion_is_counted_apart_and_blocks_nothing() -> None:
    """P2-6: the operator's own CAD-USD conversion (SC-6) is a CASH Trade row; it never blocks the stock history."""
    text = FIXTURE.read_text().replace("      </Trades>", f"        {CONVERSION}\n      </Trades>")
    st = parse_statement(text, known_at=NOW)
    assert (st.non_stock_rows, st.unreadable, len(st.executions)) == (1, (), 3)
    got = history(Opener(SENT, text)).executions(dt.date(2026, 10, 12), dt.date(2026, 10, 13))
    assert [e.exec_id for e in got] == ["0000f1a1.0002.01.01", "0000f1a1.0003.01.01"]


@pytest.mark.parametrize("category", ['assetCategory="XYZ"', ""])
def test_an_unknown_asset_category_still_blocks(category: str) -> None:
    """Only a known non-stock category is set apart; an unknown one, or none, fails closed as before."""
    text = FIXTURE.read_text().replace(
        'assetCategory="STK" symbol="QQQ"', f'{category} symbol="QQQ"'.strip(), 1)
    st = parse_statement(text, known_at=NOW)
    assert len(st.unreadable) == 1 and st.unreadable[0].startswith("0000f1a1.0003.01.01")
    assert st.non_stock_rows == 0


def test_a_doctype_is_refused_even_in_a_well_formed_statement() -> None:
    """P3-1 (mutant F4): the guard, not a parse failure, refuses it: this document is otherwise a valid statement."""
    text = FIXTURE.read_text().replace("<FlexQueryResponse", "<!DOCTYPE FlexQueryResponse>\n<FlexQueryResponse", 1)
    with pytest.raises(BrokerDataError, match="DOCTYPE"):
        parse_statement(text, known_at=NOW)
    with pytest.raises(BrokerDataError, match="DOCTYPE"):
        history(Opener(SENT, text)).statement()
