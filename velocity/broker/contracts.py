"""Contract qualification: an ISIN or a CUSIP to exactly one US-listed IBKR contract, and the conId map (S13-P06;
ADR-009, ADR-017 rule 3, D1; ARCHITECTURE §3.1 check 3, §4.2).

- **Through the broker layer, never by symbol alone** (master prompt l.2608): `qualify` asks the mode's
  `BrokerReader.contracts_by_id` for every stock contract IBKR lists under the ISIN or CUSIP, at any venue and in any
  currency, and accepts exactly one.
- **Accepted** only as ``STK``, ``USD`` and on a US primary exchange (`US_VENUES`: NYSE, NASDAQ, AMEX, ARCA, BATS),
  and, where IBKR lists the contract's ISIN, only when that is the ISIN asked for, or, for a CUSIP, when a US or
  Canadian ISIN carries it (ISO 6166: such an ISIN is the country code, the 9-character CUSIP and a check digit; any
  other country's ISIN carries its own national number and is not compared).
- **Refused in every mode, paper included** (D1, ADR-017 rule 3): a Canadian venue, any other venue, another currency,
  another security type, and any lookup with no such contract or with more than one (``AMBIGUOUS``: never a pick). An
  identifier whose check digit fails is refused before IBKR is asked (``BAD_ID``). `refusal` is the one contract rule:
  risk's contract vetoes (`velocity.risk.engine`) and the writer's send-time check (`velocity.broker.ibkr`) apply the
  same three conditions.
- **The conId map** (ADR-009; DATA_CONTRACTS §1 ``security_map``): `record` appends a qualified contract through
  ``BarStore.add_mapping`` under the readable name ``<primary exchange>:<symbol>``, with ``known_at`` the later of the
  time IBKR's answer arrived (the read's ``as_of``) and the time of the write, and the identifier it came from
  (``source``, ``IBKR:ISIN:<isin>``). Append-only: nothing is updated or deleted, and a mapping that is already current
  is not written again. Risk's paper and live contract source reads only these rows (``BarStore.qualified_con_id``).
- **The market rule** (for S13-P08's tick rounding): `with_market_rule` adds the bands of the contract's rule
  (``BrokerReader.market_rule``), kept apart from ``BrokerReader.contract`` so the send-time check stays one request.
- A lookup that fails (no link, a value IBKR sends that Velocity cannot represent, a timeout) raises: an unreadable
  answer is neither a refusal nor a qualification. A batch over many stocks catches it per stock and counts it.

Nothing here opens a connection or sends an order: the reader is handed in (the tests use `FakeReader`). Whether IBKR
answers an ISIN and a CUSIP lookup from a Canadian account, and with which listings, is UNVERIFIED until Sage's check
and a read-only run on the paper Gateway (the package's open tasks).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, replace
from typing import Callable, Protocol

from velocity.broker.types import ID_TYPES, ContractDetails, PriceIncrement, utc
from velocity.data.universe import CANADIAN_VENUES, US_VENUES
from velocity.research.botdata import normalize_isin

QUALIFIED = "QUALIFIED"
# Why a lookup gives no contract
BAD_ID = "BAD_ID"  # not a valid ISIN or CUSIP (check digit): IBKR is not asked
NOT_FOUND = "NOT_FOUND"  # IBKR lists no stock under it
NO_US_LISTING = "NO_US_LISTING"  # IBKR lists stocks under it, none a USD stock on a US venue with that identifier
AMBIGUOUS = "AMBIGUOUS"  # more than one acceptable contract: never a pick
# Why one contract is refused
NOT_A_STOCK = "NOT_A_STOCK"
CANADIAN_VENUE = "CANADIAN_VENUE"  # D1, CIRO DMR 3200: never an automated order to a Canadian exchange
NOT_US_VENUE = "NOT_US_VENUE"
NOT_USD = "NOT_USD"  # SC-6: Velocity never converts currency
ID_MISMATCH = "ID_MISMATCH"  # IBKR lists another ISIN for the contract than the one asked for (or than the CUSIP's)

_CUSIP = re.compile(r"[0-9A-Z]{8}[0-9]")
CUSIP_COUNTRIES = frozenset({"US", "CA"})  # ISO 6166: these ISINs are the country code, the CUSIP and a check digit


def normalize_cusip(value: object) -> str | None:
    """The CUSIP upper-cased and stripped, or None unless it is 8 digits or capital letters and a valid check digit
    (the CUSIP rule: each character's value, letters 10 to 35, every second one doubled, the digits summed; known
    answers in the tests). The private-placement characters ``*``, ``@`` and ``#`` are refused: a listed stock does
    not carry them."""
    if not isinstance(value, str):
        return None
    cusip = value.strip().upper()
    if not _CUSIP.fullmatch(cusip):
        return None
    total = 0
    for i, ch in enumerate(cusip[:8]):
        v = int(ch, 36) * (2 if i % 2 else 1)
        total += v // 10 + v % 10
    return cusip if (10 - total % 10) % 10 == int(cusip[8]) else None


def normalize_id(id_type: str, value: object) -> str | None:
    """The identifier in the form IBKR is asked for, or None when it is not a valid one of ``id_type``: an ISIN by
    research's rule (`velocity.research.botdata.normalize_isin`, so research and the broker read one ISIN alike), a
    CUSIP by `normalize_cusip`. An ``id_type`` outside ``ID_TYPES`` is a ValueError."""
    if id_type == "ISIN":
        return normalize_isin(value)
    if id_type == "CUSIP":
        return normalize_cusip(value)
    raise ValueError(f"a lookup names one of {', '.join(ID_TYPES)}, not {id_type!r}")


def refusal(details: ContractDetails) -> str | None:
    """Why Velocity may not trade ``details`` (§3.1 check 3; SC-1, SC-2, SC-6, D1), or None for a USD stock on a US
    primary exchange. A Canadian venue is named apart from any other non-US one, since D1's reason is the law."""
    if details.sec_type != "STK":
        return NOT_A_STOCK
    if details.primary_exchange in CANADIAN_VENUES:
        return CANADIAN_VENUE
    if details.primary_exchange not in US_VENUES:
        return NOT_US_VENUE
    if details.currency != "USD":
        return NOT_USD
    return None


def _id_refusal(details: ContractDetails, id_type: str, wanted: str) -> str | None:
    """``ID_MISMATCH`` when IBKR lists an ISIN for the contract that is not the one asked for, or, for a CUSIP, a US
    or Canadian ISIN that does not carry it; None when it agrees or IBKR lists none (IBKR's answer to the lookup then
    stands). Only a US or Canadian ISIN carries the CUSIP (ISO 6166); another country's carries its own national number
    (Medtronic's IE00BTN1Y115 beside its CUSIP G5960L103), so for a CUSIP it is not compared (Kai's self-review)."""
    if details.isin is None:
        return None
    if id_type == "ISIN":
        return None if details.isin == wanted else ID_MISMATCH
    if details.isin[:2] not in CUSIP_COUNTRIES:
        return None
    return None if details.isin[2:11] == wanted else ID_MISMATCH


@dataclass(frozen=True)
class Refusal:
    """A contract IBKR listed under the identifier, and why it is not Velocity's."""

    details: ContractDetails
    code: str


@dataclass(frozen=True)
class Qualification:
    """The answer for one ISIN or CUSIP. ``code`` is ``QUALIFIED`` or why not; ``matches`` holds the acceptable
    contracts (exactly one when qualified, two or more when ``AMBIGUOUS``, none otherwise) and ``refused`` every other
    contract IBKR listed, each with its code. ``reason`` says it in plain words for the record. A record with a
    contract names a valid identifier in the form IBKR is asked for (`normalize_id`), since its `source` is what risk
    trusts (Juno's S13-P06 round 2, R2-2)."""

    id_type: str
    id_value: str
    code: str
    reason: str
    matches: tuple[ContractDetails, ...] = ()
    refused: tuple[Refusal, ...] = ()

    def __post_init__(self) -> None:
        if self.id_type not in ID_TYPES:
            raise ValueError(f"a lookup names one of {', '.join(ID_TYPES)}")
        n = len(self.matches)
        if not (n == 1 if self.code == QUALIFIED else n > 1 if self.code == AMBIGUOUS else n == 0):
            raise ValueError(f"{self.code} with {n} acceptable contracts")
        if self.matches:  # `source` (IBKR:<id type>:<id>) is what risk trusts: only a valid id, as IBKR is asked (R2-2)
            wanted = normalize_id(self.id_type, self.id_value)
            if wanted is None or wanted != self.id_value:
                raise ValueError(f"{self.id_value!r} is not a valid {self.id_type} in the form IBKR is asked for: a "
                                 "contract is acceptable only from a lookup by one (Juno's round 2, R2-2)")
        for m in self.matches:  # a hand-built record holds the rules `qualify` applies (Juno's round 1, P3-5)
            if type(m) is not ContractDetails:
                raise ValueError("an acceptable contract is a ContractDetails record")
            code = refusal(m) or _id_refusal(m, self.id_type, self.id_value)
            if code is not None:
                raise ValueError(f"{m.security_id} (conId {m.con_id}) is refused ({code}): never acceptable")

    @property
    def qualified(self) -> bool:
        return self.code == QUALIFIED

    @property
    def details(self) -> ContractDetails | None:
        """The one contract, when qualified."""
        return self.matches[0] if self.qualified else None

    @property
    def source(self) -> str:
        """Where a mapping came from, for ``security_map.source`` (DATA_CONTRACTS §1)."""
        return f"IBKR:{self.id_type}:{self.id_value}"


class ContractLookup(Protocol):
    def contracts_by_id(self, id_type: str, id_value: str) -> list[ContractDetails]: ...


def qualify(reader: ContractLookup, id_type: str, value: object) -> Qualification:
    """The one US-listed contract IBKR lists under the ISIN or CUSIP ``value``, or why there is none (see the module
    text). ``reader`` is the mode's `BrokerReader` (its ``contracts_by_id``); its failures raise through."""
    wanted = normalize_id(id_type, value)
    if wanted is None:
        shown = value.strip().upper() if isinstance(value, str) else ""
        return Qualification(id_type, shown, BAD_ID, f"not a valid {id_type}: IBKR is not asked")
    found = reader.contracts_by_id(id_type, wanted)
    if not found:
        return Qualification(id_type, wanted, NOT_FOUND, f"IBKR lists no stock under {id_type} {wanted}")
    matches: list[ContractDetails] = []
    refused: list[Refusal] = []
    for details in found:
        if type(details) is not ContractDetails:
            raise TypeError("the reader answers ContractDetails records only")
        code = refusal(details) or _id_refusal(details, id_type, wanted)
        if code is not None:
            refused.append(Refusal(details, code))
        elif details not in matches:  # the same record twice is one contract; two records of one conId are not
            matches.append(details)
    others = "; ".join(f"{r.details.security_id} (conId {r.details.con_id}, {r.details.currency}) {r.code}"
                       for r in refused)
    if len(matches) == 1:
        one = matches[0]
        return Qualification(id_type, wanted, QUALIFIED,
                             f"{one.security_id} (conId {one.con_id}) is the one US listing under {id_type} {wanted}"
                             + (f"; refused: {others}" if others else ""), (one,), tuple(refused))
    if matches:
        named = ", ".join(f"{m.security_id} (conId {m.con_id})" for m in matches)
        return Qualification(id_type, wanted, AMBIGUOUS, f"{len(matches)} US listings under {id_type} {wanted} "
                             f"({named}): never a pick", tuple(matches), tuple(refused))
    return Qualification(id_type, wanted, NO_US_LISTING, f"no USD stock on a US venue under {id_type} {wanted} "
                         f"(D1): {others}", (), tuple(refused))


class ConIdMap(Protocol):
    """The append-only conId map (``BarStore.add_mapping``, DATA_CONTRACTS §1 ``security_map``)."""

    def add_mapping(self, security_id: str, con_id: int, source: str, known_at: dt.datetime, *,
                    reassert: bool = False) -> bool: ...


def record(store: ConIdMap, qualification: Qualification, *, now: Callable[[], dt.datetime]) -> bool:
    """Append the qualified contract to the conId map (ADR-009): its ``<primary exchange>:<symbol>``, its conId, the
    identifier it came from, and as ``known_at`` the later of the time IBKR's answer arrived (``as_of``) and the time
    of the write (``now()``, the wall clock, UTC-aware, read here). So a qualification written some time after its read,
    a batch that writes at its end, is never visible to a replay of a time before Velocity had it (Juno's round 1,
    P3-3; DATA_CONTRACTS §1: ``known_at`` is when Velocity recorded the mapping). It reasserts
    (``add_mapping(reassert=True)``): IBKR's answer is the newest word on the conId's name, so a ticker that changes
    back is recorded. True when a row was written, False when that mapping is already current. A refusal is never
    mapped (ValueError)."""
    details = qualification.details
    if details is None:
        raise ValueError(f"{qualification.code}: only a qualified contract goes into the conId map")
    known_at = max(details.as_of, utc(now(), "now"))
    return store.add_mapping(details.security_id, details.con_id, qualification.source, known_at, reassert=True)


class MarketRules(Protocol):
    def market_rule(self, rule_id: int) -> tuple[PriceIncrement, ...]: ...


def with_market_rule(reader: MarketRules, details: ContractDetails) -> ContractDetails:
    """``details`` with its market rule's bands read (``BrokerReader.market_rule``), for S13-P08's tick rounding
    (`ContractDetails.tick_at`). A contract without a rule id comes back unchanged, and a rule IBKR does not answer
    leaves the bands ``()``: the tick is then unknown and nothing is rounded on a guess. Kept apart from
    ``BrokerReader.contract``, the send-time check's read, so that read stays one request (Kai's self-review)."""
    if details.market_rule_id is None:
        return details
    return replace(details, price_increments=reader.market_rule(details.market_rule_id))
