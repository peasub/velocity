"""Execution history for the days before today, from IBKR's Flex Web Service (S13-P04; ARCHITECTURE §4.2, EX-2;
ADR-016 rule 6, ADR-002 rule 7). Read by `velocity.reconcile` (S14) and by the halts' money source, which resolves an
earlier day's pending commission from it (`velocity.engine.executions`, S13-P10).

- ``ExecutionHistory.executions(start, end)`` fetches the account's Flex statement and returns its stock executions
  on those trade dates as the same `Execution` records the API reader gives (``source="FLEX"``). It never answers
  "none" for days the statement does not cover (`OutsideStatement`), and a row it cannot read makes the whole answer
  fail (`BrokerDataError`): reconciliation must never count from a partial history. A row without
  ``levelOfDetail`` is unreadable (the query lacks the field, so no row could be told from an aggregate; Juno's
  review, P2-5). A row of a known non-stock asset category (`NON_STOCK`: a currency conversion is ``CASH``, SC-6) is
  counted apart and does not block the stock history (P2-6); a stock row, or a category Velocity does not know, that
  cannot be read still does.
- **The Flex token** is read only from the macOS Keychain (``velocity-flex-token``, through
  `velocity.config.keychain.read_secret`, which registers it with `velocity.reporting.redact`). It is never stored on
  the object, never logged, and no error text carries it (every error text passes through ``redact``). A missing
  token raises `FlexUnavailable`; the loader already blocks new entries without it (ADR-002 rule 7).
- The HTTP opener is injected (``urlopen``), so tests use a fake and open no connection. Only ``https`` URLs on
  ``interactivebrokers.com`` are fetched.
- Untrusted XML: a document with a DOCTYPE or an entity declaration is refused before parsing.

IBKR facts used, all UNVERIFIED until checked against IBKR's Flex guide and a real paper statement (S17; S13-P10, a
cloud session, had neither):
the two-step SendRequest / GetStatement protocol (version 3) and its ``Status``, ``ReferenceCode`` and ``ErrorCode``
elements; the ``Trade`` attributes read below; Flex times in New York time in the default ``yyyyMMdd;HHmmss``
format; ``ibCommission`` negative for a cost; sells with a negative ``quantity``; ``levelOfDetail="EXECUTION"`` for
one row per execution; and ``ibOrderID`` being IBKR's permanent order id (kept as ``perm_id``). Flex has no client id,
so ``order_id`` and ``client_id`` are 0, and the one matcher (``velocity.broker.keys``; S14-P03 design §6.1) matches a
Flex row by its ``orderReference`` alone. Its ``perm_id`` only identifies the intent it probably is: it never matches
and never explains a quantity.
"""

from __future__ import annotations

import datetime as dt
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Callable
from zoneinfo import ZoneInfo

from velocity.broker.types import BrokerDataError, BrokerRef, Execution, decimal_of, utc, whole_shares
from velocity.config.keychain import read_secret
from velocity.reporting.redact import redact

FLEX_TOKEN = "velocity-flex-token"  # the Keychain service (ADR-002 rule 7; velocity.config.loader.SAFETY_SECRETS)
SEND_URL = "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService/SendRequest"
FLEX_VERSION = "3"
FLEX_ZONE = ZoneInfo("America/New_York")  # UNVERIFIED: Flex's default time zone (S17's paper statement)
SIDES = {"BUY": "BOT", "SELL": "SLD"}  # as the API's Execution.side, so both sources read alike
# Flex asset categories that are not stocks (UNVERIFIED names until IBKR's Flex guide is read, S17): never Velocity's
# trades (equities only, SC-1, SC-6), so their rows are counted, never read as stock and never a block.
NON_STOCK = frozenset({"CASH", "OPT", "FUT", "FOP", "WAR", "IOPT", "BOND", "BILL", "CFD", "FUND", "CMDTY"})


class FlexUnavailable(RuntimeError):
    """No Flex answer: no token in the Keychain, IBKR's error, or the statement not ready in time."""


class OutsideStatement(LookupError):
    """The statement does not cover the days asked for; never read as "no executions" (ADR-016 rule 6)."""


@dataclass(frozen=True)
class FlexStatement:
    from_date: dt.date
    to_date: dt.date
    executions: tuple[Execution, ...]
    unreadable: tuple[str, ...] = ()  # one reason per Trade row that could not be read (never silently dropped)
    other_rows: int = 0  # Trade rows of another level of detail (ORDER, SUMMARY): aggregates, not counted
    non_stock_rows: int = 0  # Trade rows of a `NON_STOCK` category (a CASH conversion …): not Velocity's trades


def _date(text: str | None, name: str) -> dt.date:
    try:
        return dt.datetime.strptime(text or "", "%Y%m%d").date()
    except ValueError:
        raise BrokerDataError(f"Flex {name}: not a yyyyMMdd date") from None


def _execution(row: ET.Element, known_at: dt.datetime) -> Execution:
    a = row.attrib
    side = SIDES.get(a.get("buySell", ""))
    if side is None:
        raise BrokerDataError(f"buySell {a.get('buySell')!r} (a cancellation or correction row: UNVERIFIED, S17)")
    if a.get("assetCategory") != "STK":
        raise BrokerDataError(f"assetCategory {a.get('assetCategory')!r}: not a stock, nor a known other category")
    quantity = abs(whole_shares(a.get("quantity"), "quantity"))  # Flex writes a sale as a negative quantity
    try:
        local = dt.datetime.strptime(a.get("dateTime", ""), "%Y%m%d;%H%M%S")
    except ValueError:
        raise BrokerDataError("dateTime is not yyyyMMdd;HHmmss") from None
    order_ref = a.get("orderReference", "")
    perm = a.get("ibOrderID", "")
    commission = a.get("ibCommission")
    return Execution(
        exec_id=a.get("ibExecID", ""), order_ref=order_ref,
        broker_ref=BrokerRef(order_ref, 0, 0, int(perm) if perm.isdigit() and int(perm) else None),
        con_id=int(a.get("conid", "0") or 0), side=side, quantity=quantity,
        price=decimal_of(a.get("tradePrice"), "tradePrice"), currency=a.get("currency", ""),
        executed_at=local.replace(tzinfo=FLEX_ZONE).astimezone(dt.timezone.utc), known_at=known_at, source="FLEX",
        commission=-decimal_of(commission, "ibCommission") if commission not in (None, "") else None,
        commission_currency=(a.get("ibCommissionCurrency") or a.get("currency", "")) if commission not in (None, "")
        else None)


def parse_statement(xml_text: str, *, known_at: dt.datetime, account_id: str | None = None) -> FlexStatement:
    """One Flex statement's executions. ``account_id``, when given, must be the statement's account (compared, never
    shown: the message masks nothing because it names no id)."""
    known_at = utc(known_at, "known_at")
    root = _xml(xml_text, BrokerDataError)
    statements = root.findall("./FlexStatements/FlexStatement")
    if len(statements) != 1:
        raise BrokerDataError(f"expected one FlexStatement, found {len(statements)}")
    st = statements[0]
    if account_id is not None and st.get("accountId") != account_id:
        raise BrokerDataError("the Flex statement is for another account than the connected one")
    executions, unreadable, other, non_stock = [], [], 0, 0
    for row in st.findall("./Trades/Trade"):
        detail = row.get("levelOfDetail")
        try:
            if not detail:  # fail closed: without the field every row would read as an aggregate, so "none"
                raise BrokerDataError("no levelOfDetail: the Flex query must include Level of Detail")
            if detail != "EXECUTION":
                other += 1
                continue
            if row.get("assetCategory") in NON_STOCK:
                non_stock += 1
                continue
            executions.append(_execution(row, known_at))
        except (BrokerDataError, ValueError) as exc:
            unreadable.append(f"{row.get('ibExecID') or 'a row without ibExecID'}: {redact(exc)}")
    return FlexStatement(_date(st.get("fromDate"), "fromDate"), _date(st.get("toDate"), "toDate"),
                         tuple(executions), tuple(unreadable), other, non_stock)


def _xml(text: str, broken: type[Exception]) -> ET.Element:
    """Untrusted XML: a DOCTYPE or an entity declaration is refused before parsing; a parse error raises ``broken``."""
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise BrokerDataError("a Flex answer with a DOCTYPE or an entity declaration is refused")
    try:
        return ET.fromstring(text)
    except ET.ParseError:
        raise broken("the Flex answer is not well-formed XML") from None


Opener = Callable[..., Any]


def _get(urlopen: Opener, url: str, params: dict[str, str], timeout: float) -> str:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not (parts.hostname or "").endswith(".interactivebrokers.com"):
        raise FlexUnavailable("Flex answered with a URL outside interactivebrokers.com over https; not fetched")
    request = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}",
                                     headers={"User-Agent": "velocity-flex/1"})
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.read().decode("utf-8")
    except Exception as exc:  # the request URL holds the token: report the error's kind only
        raise FlexUnavailable(f"the Flex request failed ({type(exc).__name__})") from None


@dataclass
class ExecutionHistory:
    """Executions on trade dates ``start``..``end`` from the Flex query ``query_id`` (EX-2). See the module text."""

    query_id: str
    now: Callable[[], dt.datetime]
    account_id: Callable[[], str] | None = None  # the reader's account, to check the statement's
    secret: Callable[[str], str | None] = read_secret
    urlopen: Opener = urllib.request.urlopen
    sleep: Callable[[float], None] = time.sleep  # between polls while IBKR builds the statement
    polls: int = 6
    wait: float = 10.0
    timeout: float = 30.0

    def _account(self) -> str | None:
        """The account to compare the statement with (None: none wired). A wired ``account_id`` that names no account
        raises `BrokerDataError`: ``parse_statement`` would otherwise skip the comparison and accept another account's
        statement (S14-P03 design P2-3; Kai's K3 self-review)."""
        if self.account_id is None:
            return None
        found = self.account_id()
        if not isinstance(found, str) or not found:
            raise BrokerDataError("the connected account is unknown, so the Flex statement's account cannot be checked")
        return found

    def statement(self) -> FlexStatement:
        token = self.secret(FLEX_TOKEN)
        if not token:
            raise FlexUnavailable(f"no Flex token in the Keychain ({FLEX_TOKEN}); reconciliation history is blocked")
        sent = _xml(_get(self.urlopen, SEND_URL, {"t": token, "q": self.query_id, "v": FLEX_VERSION}, self.timeout),
                    FlexUnavailable)
        if sent.findtext("Status") != "Success":
            raise FlexUnavailable(f"Flex refused the request (error {sent.findtext('ErrorCode') or '?'}: "
                                  f"{redact(sent.findtext('ErrorMessage') or '')})")
        reference, url = sent.findtext("ReferenceCode") or "", sent.findtext("Url") or ""
        for _ in range(self.polls):
            text = _get(self.urlopen, url, {"t": token, "q": reference, "v": FLEX_VERSION}, self.timeout)
            head = _xml(text, FlexUnavailable)
            if head.tag != "FlexStatementResponse":  # the statement itself
                return parse_statement(text, known_at=self.now(), account_id=self._account())
            if head.findtext("ErrorCode") not in ("1019",):  # 1019: generation in progress (UNVERIFIED)
                raise FlexUnavailable(f"Flex error {head.findtext('ErrorCode') or '?'}: "
                                      f"{redact(head.findtext('ErrorMessage') or '')}")
            self.sleep(self.wait)
        raise FlexUnavailable(f"the Flex statement was not ready after {self.polls} tries")

    def executions(self, start: dt.date, end: dt.date) -> list[Execution]:
        if not (isinstance(start, dt.date) and isinstance(end, dt.date)) or start > end:
            raise ValueError("start and end are trade dates, start <= end")
        st = self.statement()
        if start < st.from_date or end > st.to_date:
            raise OutsideStatement(f"the Flex statement covers {st.from_date} to {st.to_date}, not {start} to {end}")
        if st.unreadable:
            raise BrokerDataError(f"{len(st.unreadable)} Flex row(s) could not be read: {'; '.join(st.unreadable)}")
        return [e for e in st.executions if start <= e.executed_at.astimezone(FLEX_ZONE).date() <= end]
