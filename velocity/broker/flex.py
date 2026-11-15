"""Execution history for the days before today, from IBKR's Flex Web Service (S13-P04; ARCHITECTURE §4.2, EX-2;
ADR-016 rule 6, ADR-002 rule 7). Read by `velocity.reconcile` (S14); S13-P10 builds the counting on top.

- ``ExecutionHistory.executions(start, end)`` fetches the account's Flex statement and returns its executions on
  those trade dates as the same `Execution` records the API reader gives (``source="FLEX"``). It never answers
  "none" for days the statement does not cover (`OutsideStatement`), and a row it cannot read makes the whole answer
  fail (`BrokerDataError`): reconciliation must never count from a partial history.
- **The Flex token** is read only from the macOS Keychain (``velocity-flex-token``, through
  `velocity.config.keychain.read_secret`, which registers it with `velocity.reporting.redact`). It is never stored on
  the object, never logged, and no error text carries it (every error text passes through ``redact``). A missing
  token raises `FlexUnavailable`; the loader already blocks new entries without it (ADR-002 rule 7).
- The HTTP opener is injected (``urlopen``), so tests use a fake and open no connection. Only ``https`` URLs on
  ``interactivebrokers.com`` are fetched.
- Untrusted XML: a document with a DOCTYPE or an entity declaration is refused before parsing.

IBKR facts used, all UNVERIFIED until S13-P10 checks them against IBKR's Flex guide and a real paper statement:
the two-step SendRequest / GetStatement protocol (version 3) and its ``Status``, ``ReferenceCode`` and ``ErrorCode``
elements; the ``Trade`` attributes read below; Flex times in New York time in the default ``yyyyMMdd;HHmmss``
format; ``ibCommission`` negative for a cost; sells with a negative ``quantity``; ``levelOfDetail="EXECUTION"`` for
one row per execution; and ``ibOrderID`` being IBKR's permanent order id (kept as ``perm_id``; Flex has no client id,
so ``order_id`` and ``client_id`` are 0 and reconciliation matches a Flex row by ``orderRef`` or ``permId``).
"""

from __future__ import annotations

import datetime as dt
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Callable
from zoneinfo import ZoneInfo

from velocity.broker.types import BrokerDataError, BrokerRef, Execution, utc
from velocity.config.keychain import read_secret
from velocity.reporting.redact import redact

FLEX_TOKEN = "velocity-flex-token"  # the Keychain service (ADR-002 rule 7; velocity.config.loader.SAFETY_SECRETS)
SEND_URL = "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService/SendRequest"
FLEX_ZONE = ZoneInfo("America/New_York")  # UNVERIFIED: Flex's default time zone (S13-P10)
SIDES = {"BUY": "BOT", "SELL": "SLD"}  # as the API's Execution.side, so both sources read alike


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


def _date(text: str | None, name: str) -> dt.date:
    try:
        return dt.datetime.strptime(text or "", "%Y%m%d").date()
    except ValueError:
        raise BrokerDataError(f"Flex {name}: not a yyyyMMdd date") from None


def _decimal(text: str | None, name: str) -> Decimal:
    try:
        value = Decimal(text or "")
    except InvalidOperation:
        raise BrokerDataError(f"Flex {name}: not a number") from None
    if not value.is_finite():
        raise BrokerDataError(f"Flex {name}: not a finite number")
    return value


def _execution(row: ET.Element, known_at: dt.datetime) -> Execution:
    a = row.attrib
    side = SIDES.get(a.get("buySell", ""))
    if side is None:
        raise BrokerDataError(f"buySell {a.get('buySell')!r} (a cancellation or correction row: S13-P10)")
    if a.get("assetCategory") != "STK":
        raise BrokerDataError(f"assetCategory {a.get('assetCategory')!r}: Velocity trades stocks only")
    quantity = abs(_decimal(a.get("quantity"), "quantity"))
    if quantity != quantity.to_integral_value() or quantity == 0:
        raise BrokerDataError(f"quantity {quantity} is not a whole, non-zero number of shares")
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
        con_id=int(a.get("conid", "0") or 0), side=side, quantity=int(quantity),
        price=_decimal(a.get("tradePrice"), "tradePrice"), currency=a.get("currency", ""),
        executed_at=local.replace(tzinfo=FLEX_ZONE).astimezone(dt.timezone.utc), known_at=known_at, source="FLEX",
        commission=-_decimal(commission, "ibCommission") if commission not in (None, "") else None,
        commission_currency=(a.get("ibCommissionCurrency") or a.get("currency", "")) if commission not in (None, "")
        else None)


def parse_statement(xml_text: str, *, known_at: dt.datetime, account_id: str | None = None) -> FlexStatement:
    """One Flex statement's executions. ``account_id``, when given, must be the statement's account (compared, never
    shown: the message masks nothing because it names no id)."""
    known_at = utc(known_at, "known_at")
    if "<!DOCTYPE" in xml_text or "<!ENTITY" in xml_text:
        raise BrokerDataError("a Flex statement with a DOCTYPE or an entity declaration is refused")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        raise BrokerDataError("the Flex statement is not well-formed XML") from None
    statements = root.findall("./FlexStatements/FlexStatement")
    if len(statements) != 1:
        raise BrokerDataError(f"expected one FlexStatement, found {len(statements)}")
    st = statements[0]
    if account_id is not None and st.get("accountId") != account_id:
        raise BrokerDataError("the Flex statement is for another account than the connected one")
    executions, unreadable, other = [], [], 0
    for row in st.findall("./Trades/Trade"):
        if row.get("levelOfDetail") != "EXECUTION":
            other += 1
            continue
        try:
            executions.append(_execution(row, known_at))
        except (BrokerDataError, ValueError) as exc:
            unreadable.append(f"{row.get('ibExecID') or 'a row without ibExecID'}: {redact(exc)}")
    return FlexStatement(_date(st.get("fromDate"), "fromDate"), _date(st.get("toDate"), "toDate"),
                         tuple(executions), tuple(unreadable), other)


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
    _version: str = field(default="3", repr=False)

    def statement(self) -> FlexStatement:
        token = self.secret(FLEX_TOKEN)
        if not token:
            raise FlexUnavailable(f"no Flex token in the Keychain ({FLEX_TOKEN}); reconciliation history is blocked")
        sent = self._xml(_get(self.urlopen, SEND_URL, {"t": token, "q": self.query_id, "v": self._version},
                              self.timeout))
        if sent.findtext("Status") != "Success":
            raise FlexUnavailable(f"Flex refused the request (error {sent.findtext('ErrorCode') or '?'}: "
                                  f"{redact(sent.findtext('ErrorMessage') or '')})")
        reference, url = sent.findtext("ReferenceCode") or "", sent.findtext("Url") or ""
        for _ in range(self.polls):
            text = _get(self.urlopen, url, {"t": token, "q": reference, "v": self._version}, self.timeout)
            head = self._xml(text)
            if head.tag != "FlexStatementResponse":  # the statement itself
                return parse_statement(text, known_at=self.now(),
                                       account_id=self.account_id() if self.account_id else None)
            if head.findtext("ErrorCode") not in ("1019",):  # 1019: generation in progress (UNVERIFIED)
                raise FlexUnavailable(f"Flex error {head.findtext('ErrorCode') or '?'}: "
                                      f"{redact(head.findtext('ErrorMessage') or '')}")
            self.sleep(self.wait)
        raise FlexUnavailable(f"the Flex statement was not ready after {self.polls} tries")

    @staticmethod
    def _xml(text: str) -> ET.Element:
        if "<!DOCTYPE" in text or "<!ENTITY" in text:
            raise BrokerDataError("a Flex answer with a DOCTYPE or an entity declaration is refused")
        try:
            return ET.fromstring(text)
        except ET.ParseError:
            raise FlexUnavailable("Flex answered with something that is not XML") from None

    def executions(self, start: dt.date, end: dt.date) -> list[Execution]:
        if not (isinstance(start, dt.date) and isinstance(end, dt.date)) or start > end:
            raise ValueError("start and end are trade dates, start <= end")
        st = self.statement()
        if start < st.from_date or end > st.to_date:
            raise OutsideStatement(f"the Flex statement covers {st.from_date} to {st.to_date}, not {start} to {end}")
        if st.unreadable:
            raise BrokerDataError(f"{len(st.unreadable)} Flex row(s) could not be read: {'; '.join(st.unreadable)}")
        return [e for e in st.executions if start <= e.executed_at.astimezone(FLEX_ZONE).date() <= end]
