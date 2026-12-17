"""Executions, commissions and Flex: every result counted once, never booked at zero (S13-P10; RK-2, RK-3, EX-2;
ARCHITECTURE §3.2, §4.2, §5.4; DATA_CONTRACTS §4 ``velocity.fill.v1`` and ``velocity.commission.v1``; ADR-016 rule 6;
Finch's S5 design note in docs/research/V1_SAFETY_CODE_SCOUT_2026-10-12.md; Juno's S12-P05 review P2-4 and round 2,
R2-P3-6). PROPOSED until Juno's review.

**``ExecutionBook``** takes IBKR's executions, today's from the API reader and earlier days' from Flex, and counts
each execution once:
- **Once.** An ``exec_id`` seen again is a repeat: it changes nothing, except that it may bring the commission the
  first sight lacked. Then the row keeps its first identity (order reference, order and client ids, price and time:
  Flex has no order or client id, and its time zone is UNVERIFIED) and takes only the commission, its currency, its
  ``known_at`` and its ``source`` from the later row (Juno's S13-P10 review, P3-2). A repeat with another security,
  side or quantity is refused (`BrokerDataError`); another price or commission is listed in ``disagreements``, the
  first kept, as the API's and Flex's precision is UNVERIFIED. Rows whose ids share a base
  (``velocity.broker.types.exec_id_parts``: IBKR corrects an execution by changing only its final suffix) are one
  execution: the highest suffix counts, the earlier rows stay beside it (a superseding row, never an overwrite), so a
  correction is never counted twice. Rows of one base that differ in security, side or permanent order id (when both
  have one) cannot be one execution, and are refused rather than one dropped (P3-7). Every contradiction of a read is
  named in one ``RowsContradict`` (a `BrokerDataError`, in ``velocity.broker.types``), with the contradicting rows and
  their ``exec_id_base``s, the reconciler's accounting-error key (S14-P03 design §6.8, Juno's P2-6). The exact suffix
  format is UNVERIFIED until S17's paper executions; an id without one is refused (fail closed).
- **Never booked at zero.** An execution whose commission is not known in USD is registered in the halt book as a
  pending result (``HaltBook.pending``), keyed by its ``exec_id_base``: worst case the planned commission and fees at
  the real price, at the $1 minimum (risk's schedule, ``costs.minimum_always``; Finch's S5 rule 4); ``counted`` 0, as
  nothing of them is booked meanwhile; ``at`` the execution's own time (IBKR's, never a restart's clock: Juno's
  S14-P09 round 5, R5-P3-1). A key already registered is never registered again, so a replay keeps the first facts;
  while a correction's worst case is worse than the registered one (a larger quantity, say), the money is unknown
  (`ExecutionsRefused`) until the correction's own commission resolves it, never counted at the smaller worst case
  (Juno's S13-P10 review, P3-4). It resolves (``HaltBook.resolve``) only from the commission of the execution's
  newest row: the commission report read with today's executions (``commissionReport``), else the next day's Flex
  row (``flex``). Nothing else, never a guess (``RESOLVERS``).
- **Booked exactly at resolve** (P2-4). The money reads the halt book afresh (``HaltBook.results``) each time it
  counts: a commission of a registered execution is booked only once its resolution is in the book, and then at that
  resolution's amount or the newest row's commission; before that, 0, and the book counts the worst case in its
  place. So no close's figure counts it twice or leaves it out, whatever crashes between the two steps. An execution
  whose commission came with it (never registered) is booked at once. A correction whose own commission is not
  known yet keeps the execution's last known commission booked until its report comes (INFERRED: a correction
  changes the price or the quantity; how IBKR reports its commission is UNVERIFIED until S17).
- **A refused registration fails closed** (R2-P3-6). When the halt book refuses ``pending`` (a ValueError: the same
  key with other facts, or facts it does not take), the book trips ``STALE_INPUT`` with the key and the refusal, and
  raises `ExecutionsRefused`: the run stops, or the money is unknown (a daily halt), and entries stay stopped until
  the operator's recorded check. It is never logged and passed over, which would leave no UNKNOWN_RESULT fence.
- **The ledger.** Each row of a Velocity execution (the one matcher, ``velocity.broker.keys``, gives it to a ledger
  intent: its ``orderRef``, else its order id and client id, every key agreeing, of the intent's ``con_id`` and side;
  an amend's fills go to the stop it names, S14-P03 P3-9; an unknown ``orderRef`` never falls through to the ids, and a
  ``permId`` never books one) is appended as a ``fill`` (``velocity.fill.v1``: ``exec_id_base``, ``supersedes`` the
  newest recorded row of that execution, ``source`` API or FLEX) once; a commission that arrives after its fill was
  recorded is appended as a ``commission`` (``velocity.commission.v1``), once, after the halt book has settled it: a
  record of the fact, which books nothing by itself (a commission in another currency, of a row a correction
  superseded, or of a correction whose execution's first commission came with it, resolves nothing). The recorded
  fill names its intent, so the later row needs no order reference: after a restart, Flex's row alone still writes it
  (Juno's S13-P10 round 2, R2-P3-1).
  A foreign execution (no Velocity intent) counts in the account's money and is left to reconciliation (S14), never
  written as a fill.

**``ExecutionMoney``** is the halts' money source (``velocity.risk.halts.HaltMoney``) in PAPER, LIVE_READ_ONLY and
LIVE. The cash at a session's close is an **anchor** (the account's cash at a moment when every execution before it,
commission included, is in it: the wiring's fresh pre-open account read, ``anchor_read``, at that read's own time and
refused at or after the open (R2-P3-3); an ``at`` after the reader's now is refused) plus every execution counted
since, at its real price (a stop the open gaps through counts at the gap's price, ARCHITECTURE §5.4), less each
commission as booked. Each ``cash`` call first reads today's executions afresh and, while an earlier day's result is
pending, the Flex statement for those days; a Flex failure leaves the result pending at its worst case (UNRESOLVED and
alerted past its deadline, ``HaltBook.overdue``), never resolved. Any read or count it cannot finish raises, which risk
reads as an unknown figure: a daily halt (fail closed). An execution in another currency than USD, or a commission
that is only known in another currency (UNVERIFIED on a CAD-base account until S13-P12 and S17), is never converted:
the cash is then unknown, or the result stays pending.

**One session late** (Juno's S13-P10 review, P3-1; UNVERIFIED IBKR behavior until S17-P07): what today's API read
cannot see enters the cash only at the next anchor. That is a correction IBKR makes on a later day to an earlier
day's execution (the row keeps the earlier time, so the read drops it and ``cash`` skips it as before the anchor),
and a hand trade between the anchor's read and the open (the read starts at the open). So the wiring anchors as close
to the open as it can; S14's reconciliation sees a changed quantity, not a changed price.

**Not wired yet** (Juno's S12-P05 round 2, R2-P3-5): production PAPER and LIVE keep ``AwaitingExecutions`` until
S17-P02's ``decision_delay_minutes`` puts each CLOSE event after the data refresh; before that every connected close
with a holding is a daily halt anyway (ARCHITECTURE §3.2). ``tests/velocity/test_halts_s12p05.py`` pins that nothing
passes ``money=`` in production. This module only reads: it has no method that places, changes or cancels an order.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any, Callable, Iterable, Iterator, Mapping, Protocol

from velocity.broker.flex import FlexUnavailable, OutsideStatement
from velocity.broker.keys import IntentKeys
from velocity.broker.reader import BrokerReader
from velocity.broker.types import BrokerDataError, Execution, RowsContradict, exec_id_parts, utc
from velocity.engine import costs
from velocity.engine.fills import Side
from velocity.engine.live_exposure import NEW_YORK, UNNAMED  # one session rule and one unnamed key with risk's read
from velocity.reporting.redact import redact
from velocity.risk.halts import CONNECTED_MODES, HaltBook, Trigger
from velocity.risk.sources import Exposure

FILL_SCHEMA = "velocity.fill.v1"
COMMISSION_SCHEMA = "velocity.commission.v1"
ZERO = Decimal("0")
BOUGHT, SOLD = "BOT", "SLD"  # IBKR's execution sides (ib_async's ``Execution.side``; Flex's, `velocity.broker.flex`)
RESOLVER = {"API": "commissionReport", "FLEX": "flex"}  # velocity.risk.halts.RESOLVERS, by the row's source


class ExecutionsRefused(RuntimeError):
    """The executions could not be counted whole: the halts' money is unknown (fail closed), and when the halt book
    refused a pending result, STALE_INPUT is tripped too (Juno's S12-P05 round 2, R2-P3-6)."""


class Ledger(Protocol):
    def records(self, kind: str | None = None) -> Iterator[Mapping[str, Any]]: ...

    def append(self, kind: str, record: Mapping[str, Any]) -> Any: ...


class History(Protocol):
    def executions(self, start: dt.date, end: dt.date) -> list[Execution]: ...


def session_of(e: Execution) -> dt.date:
    """The execution's trading session: its New York date."""
    return e.executed_at.astimezone(NEW_YORK).date()


def _suffix(e: Execution) -> int:
    return exec_id_parts(e.exec_id)[1]


def _usd(e: Execution) -> Decimal | None:
    """The row's commission when it is known in USD; None otherwise (never converted, never zero)."""
    return e.commission if e.commission is not None and e.commission_currency == "USD" else None


def _facts(e: Execution) -> tuple[Any, ...]:
    """What a repeat of one execution must show again: Flex and the API differ in their keys and times (Flex has no
    order or client id, and its time zone is UNVERIFIED), never in these. The price is compared apart: the two
    sources' precision is UNVERIFIED until S17, so a different price is a disagreement, the first kept."""
    return e.con_id, e.side, e.quantity


def _one_order(a: Execution, b: Execution) -> bool:
    """Whether two rows of one base can be one execution (Juno's S13-P10 review, P3-7): the same security, side and
    permanent order id. A row without a permanent order id (a Flex row without ``ibOrderID``) cannot be compared on
    it; that Flex's ``ibOrderID`` is the API's ``permId`` is UNVERIFIED until S17-P07."""
    perms = {a.broker_ref.perm_id, b.broker_ref.perm_id} - {None}
    return (a.con_id, a.side) == (b.con_id, b.side) and len(perms) <= 1


@dataclass(frozen=True)
class Anchor:
    """The account's cash at ``at``, with every execution before ``at`` and its commission in it; ``session`` is the
    decision session in progress then (the last closed one): no figure before it can be counted from this anchor."""

    cash: Decimal
    at: dt.datetime
    session: dt.date
    source: str

    def __post_init__(self) -> None:
        if type(self.cash) is not Decimal or not self.cash.is_finite():
            raise ValueError("an anchor's cash is a finite Decimal (ADR-007)")
        if type(self.session) is not dt.date or not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("an anchor names the decision session in progress and where its cash came from")
        object.__setattr__(self, "at", utc(self.at, "at"))


@dataclass
class ExecutionBook:
    """IBKR's executions counted once, their commissions never booked at zero (see the module text). ``halts`` is
    risk's own halt book; ``schedule`` the planned costs a pending commission counts at (risk's: the $1 minimum always
    charged); ``securities`` names each con_id (the resolved universe's), else ``CONID:<n>``; ``ledger`` (the mode's
    ledger) takes the fills of Velocity's own executions, None in a test that keeps no ledger."""

    halts: HaltBook
    mode: str
    schedule: costs.Schedule = field(default_factory=lambda: costs.minimum_always(costs.Schedule()))
    securities: Mapping[int, str] = field(default_factory=dict)
    ledger: Ledger | None = None
    disagreements: list[str] = field(default_factory=list)  # a repeat whose commission differs: the first is kept
    _bases: dict[str, dict[str, Execution]] = field(default_factory=dict, repr=False)
    _synced: set[tuple[str, bool]] = field(default_factory=set, repr=False)  # rows _record has brought to the ledger

    def __post_init__(self) -> None:
        if self.mode not in CONNECTED_MODES or self.halts.mode != self.mode:
            raise ValueError("the executions count in PAPER, LIVE_READ_ONLY and LIVE, on risk's own halt book")

    # -- what is known ---------------------------------------------------------------------------------------------
    def rows(self, base: str) -> tuple[Execution, ...]:
        """Every row of one execution, oldest suffix first."""
        return tuple(sorted(self._bases.get(base, {}).values(), key=_suffix))

    def newest(self) -> dict[str, Execution]:
        """Each execution's counted row (its highest suffix), by base."""
        return {base: max(rows.values(), key=_suffix) for base, rows in self._bases.items()}

    def pending_days(self) -> tuple[dt.date, ...]:
        """The trading sessions of the results still pending in the halt book, from the book itself (a fresh read), so
        a restarted process, which holds only today's executions, still asks Flex for an earlier day's."""
        self.halts.results()  # a fresh read of the store
        return tuple(sorted({p.session for p in self.halts.pending_results()}))

    # -- taking executions in --------------------------------------------------------------------------------------
    def ingest(self, executions: Iterable[Execution]) -> None:
        """Take a read's executions in: new rows join their execution, a repeat may bring its commission, then every
        execution's result is settled in the halt book (registered, or resolved) and the ledger is brought up to date.
        Every row is checked before anything changes; a row that cannot be counted raises, and rows that contradict
        each other raise one `RowsContradict` naming every contradiction of the read (S14-P03 P2-6). Last, a pending
        result whose correction's worst case grew raises (P3-4): the rows are kept, the money is unknown until it
        resolves."""
        given = list(executions)
        if not all(type(e) is Execution for e in given):
            raise ExecutionsRefused("the reader returned an execution of another type")
        for e in given:
            if e.side not in (BOUGHT, SOLD):
                raise BrokerDataError(f"execution {e.exec_id} has the side {e.side!r}: neither a buy nor a sale")
        staged = {b: dict(rows) for b, rows in self._bases.items()}
        clashes: list[str] = []
        clashing: list[Execution] = []
        noted: list[str] = []
        # one order for every read: by execution and suffix, the API's row before Flex's
        for e in sorted(given, key=lambda x: (*exec_id_parts(x.exec_id), x.source != "API")):
            base, _ = exec_id_parts(e.exec_id)
            rows = staged.setdefault(base, {})
            other = next((r for r in rows.values() if not _one_order(r, e)), None)
            if other is not None:
                clashes.append(f"executions {other.exec_id} and {e.exec_id} share a base but differ in security, side "
                               "or permanent order id: they cannot be one execution, and neither is dropped (P3-7)")
                clashing += [other, e]
                continue
            old = rows.get(e.exec_id)
            if old is None:
                rows[e.exec_id] = e
                continue
            if _facts(old) != _facts(e):
                clashes.append(f"execution {e.exec_id} came again with other facts ({_facts(old)} and {_facts(e)}): "
                               "it cannot be counted once")
                clashing += [old, e]
                continue
            notes = []
            if old.price != e.price:
                notes.append(f"{e.exec_id}: price {old.price} first, then {e.price} from {e.source}; the first is kept")
            if old.commission is None and e.commission is not None:
                # the report, or Flex, brings the commission: the row carries it and keeps its first identity (P3-2)
                rows[e.exec_id] = replace(old, commission=e.commission, commission_currency=e.commission_currency,
                                          known_at=e.known_at, source=e.source)
            elif e.commission is not None and (old.commission, old.commission_currency) != (e.commission,
                                                                                         e.commission_currency):
                notes.append(f"{e.exec_id}: commission {old.commission} {old.commission_currency} first, then "
                             f"{e.commission} {e.commission_currency} from {e.source}; the first is kept")
            noted += notes
        if clashes:
            raise RowsContradict("; ".join(clashes), dict.fromkeys(clashing))
        self.disagreements.extend(n for n in dict.fromkeys(noted) if n not in self.disagreements)
        self._bases = staged
        results = self.halts.results()
        for base in sorted(self._bases):
            self._settle(base, results)
        self._record()
        grown = self._outgrown()
        if grown:
            raise ExecutionsRefused(f"a correction's worst case is worse than its pending result's ({'; '.join(grown)})"
                                    ": the money is unknown until its own commission resolves it (P3-4)")

    def _worst(self, e: Execution) -> Decimal:
        """The planned commission and fees of a row at its real price, at the $1 minimum, as a result (negative)."""
        side = Side.BUY if e.side == BOUGHT else Side.SELL
        return -(costs.commission(e.quantity, e.price, self.schedule)
                 + costs.regulatory(side, e.quantity, e.price, session_of(e), self.schedule))

    def _outgrown(self) -> list[str]:
        """The pending results whose execution's newest row (a correction, say to a larger quantity) has a worse worst
        case than the one registered: the halt book would count the smaller one (Juno's S13-P10 review, P3-4)."""
        self.halts.results()  # a fresh read of the store
        out = []
        for p in self.halts.pending_results():
            rows = self._bases.get(p.key)
            if not rows or p.estimate is None:
                continue  # not read by this book, or counted unbounded already
            newest = max(rows.values(), key=_suffix)
            worst = min(self._worst(newest), ZERO)
            if worst < p.estimate:
                out.append(f"{newest.exec_id} at {worst} USD, registered at {p.estimate} USD")
        return out

    def _settle(self, base: str, results: Mapping[str, Decimal | None]) -> None:
        """Register the execution's result while its commission is unknown; resolve it from its newest row's
        commission once known (``RESOLVER`` by the source that brought it)."""
        rows = self.rows(base)
        newest = rows[-1]
        if base in results:
            known = _usd(newest)
            if results[base] is None and known is not None:
                try:
                    self.halts.resolve(base, real=-known, by=RESOLVER[newest.source], at=newest.known_at,
                                       words=f"{RESOLVER[newest.source]} of execution {newest.exec_id}: commission "
                                             f"{known} USD")
                except ValueError as exc:  # the pending result stays, so its fence still binds: fail closed
                    raise ExecutionsRefused(f"the halt book refused the resolution of {base}: {redact(exc)}") from None
            return
        if any(_usd(r) is not None for r in rows):
            return  # its commission came with it: booked at once, nothing pending
        try:
            self.halts.pending(base, security_id=self.name(newest.con_id), session=session_of(newest),
                               worst=self._worst(newest), counted=ZERO,
                               why=f"no commission report yet for execution {newest.exec_id} ({newest.side} "
                                   f"{newest.quantity} at {newest.price})", at=newest.executed_at)
        except ValueError as exc:
            self._refused(base, exc, newest.known_at)

    def _refused(self, key: str, exc: Exception, at: dt.datetime) -> None:
        """R2-P3-6: the halt book refused a pending result, so no UNKNOWN_RESULT fence was set. Trip STALE_INPUT
        (entries stop until the operator's recorded check) and raise: never logged and passed over."""
        text = (f"the halt book refused the pending result of execution {key} ({redact(exc)}): its UNKNOWN_RESULT "
                "fence is not set, so entries stop until the operator checks the halt file against the executions "
                "(S13-P10; Juno's S12-P05 round 2, R2-P3-6)")
        try:
            self.halts.trip(Trigger.STALE_INPUT, text=text, at=at)
        except Exception as trip:  # the trip failed too: still raise, so the run stops (never passed over)
            raise ExecutionsRefused(f"{text}; STALE_INPUT could not be tripped either ({type(trip).__name__})") \
                from None
        raise ExecutionsRefused(text) from None

    def name(self, con_id: int) -> str:
        return self.securities.get(con_id) or f"{UNNAMED}{con_id}"

    # -- the money -------------------------------------------------------------------------------------------------
    def booked(self, base: str, results: Mapping[str, Decimal | None]) -> Decimal:
        """The commission booked for one execution now (a cost when positive): 0 while its registered result is
        pending (the halt book counts its worst case instead); else its newest known USD commission, or, when no row
        read now shows one, its resolution's amount. Raises when nothing is known and nothing is registered."""
        if base in results and results[base] is None:
            return ZERO
        rows = self.rows(base)
        known = [c for c in (_usd(r) for r in rows) if c is not None]
        if known:
            return known[-1]
        if base in results and results[base] is not None:
            return -results[base]  # type: ignore[operator]
        raise ExecutionsRefused(f"execution {rows[-1].exec_id}'s commission is unknown and not registered as pending: "
                                "never booked as zero")

    def cash(self, session: dt.date, anchor: Anchor) -> Decimal:
        """The account's cash at ``session``'s close: the anchor's, plus each execution after it and on or before
        ``session`` at its real price (a sale adds, a buy takes), less each commission as booked now."""
        if type(session) is not dt.date or session < anchor.session:
            raise ExecutionsRefused(f"the anchor ({anchor.session}) is after {session}'s close: its cash is unknown")
        results = self.halts.results()
        total = anchor.cash
        for base, e in sorted(self.newest().items()):
            if e.executed_at < anchor.at or session_of(e) > session:
                continue
            if e.currency != "USD":
                raise ExecutionsRefused(f"execution {e.exec_id} is in {e.currency}: never converted (SC-6)")
            value = Decimal(e.quantity) * e.price
            total += (value if e.side == SOLD else -value) - self.booked(base, results)
        return total

    def unbooked_before(self, at: dt.datetime) -> tuple[str, ...]:
        """The executions before ``at`` whose commission is not booked yet: an anchor there could not say whether
        IBKR's cash holds it. The halt book's pending results count too (``set_at`` is the execution's own time), so
        an execution of an earlier day that this process has not read is never missed."""
        results = self.halts.results()
        out = sorted({p.key for p in self.halts.pending_results() if p.set_at < at})
        for base, e in sorted(self.newest().items()):
            if base in out or e.executed_at >= at:
                continue
            try:
                self.booked(base, results)
            except ExecutionsRefused:
                out.append(base)
        return tuple(out)

    # -- the ledger --------------------------------------------------------------------------------------------------
    def _record(self) -> None:
        """Append each Velocity execution's rows not yet recorded as ``fill``s, oldest suffix first, and each
        commission that came after its fill as a ``commission`` (after its resolution, in ``ingest``)."""
        if self.ledger is None:
            return
        rows = {(e.exec_id, e.commission is not None) for base in self._bases for e in self._bases[base].values()}
        if rows <= self._synced:
            return  # nothing new since the last pass: no ledger read
        keys = IntentKeys(self.ledger.records("order_intent"))
        fills = {r["exec_id"]: r for r in self.ledger.records("fill")}
        commissioned = {r["exec_id"] for r in self.ledger.records("commission")}
        for base in sorted(self._bases):
            for e in self.rows(base):
                recorded = fills.get(e.exec_id)
                if recorded is not None:
                    # a recorded fill names its intent itself, so a later row of it needs no lookup: after a restart
                    # this process may hold only Flex's row, which can lack the order reference and has no order or
                    # client id (Juno's S13-P10 round 2, R2-P3-1)
                    if recorded.get("commission") is None and e.commission is not None \
                            and e.exec_id not in commissioned:
                        self.ledger.append("commission", commission_record(e, recorded, mode=self.mode))
                        commissioned.add(e.exec_id)
                    continue
                intent = keys.match_record(e).intent  # the one matcher: an amend's fill goes to its stop (P3-9)
                if intent is None:
                    # a foreign execution, an unknown orderRef, a key conflict, or an intent of another con_id or side
                    # (or none named): counted in the money, left to reconciliation (S14)
                    continue
                # it supersedes the newest recorded row of its execution when that row is older; a row older than one
                # recorded already (read late) supersedes nothing: readers count the highest suffix
                top = max((f for f in fills.values() if f.get("exec_id_base") == base),
                          key=lambda f: exec_id_parts(f["exec_id"])[1], default=None)
                older = top is not None and exec_id_parts(top["exec_id"])[1] < _suffix(e)
                record = fill_record(e, intent, mode=self.mode, security_id=self.name_of(intent, e),
                                     supersedes=top["exec_id"] if older else None)  # type: ignore[index]
                self.ledger.append("fill", record)
                fills[e.exec_id] = record
        self._synced |= rows

    def name_of(self, intent: Mapping[str, Any], e: Execution) -> str:
        sid = intent.get("security_id")
        return sid if isinstance(sid, str) and sid else self.name(e.con_id)


def fill_record(e: Execution, intent: Mapping[str, Any], *, mode: str, security_id: str,
                supersedes: str | None) -> dict[str, Any]:
    """One row of a Velocity execution as ``velocity.fill.v1`` (DATA_CONTRACTS §4). ``commission`` is None until its
    report: never zero; it then comes as a ``commission`` record."""
    base, _ = exec_id_parts(e.exec_id)
    return {"schema": FILL_SCHEMA, "intent_id": intent["intent_id"], "exec_id": e.exec_id, "exec_id_base": base,
            "supersedes": supersedes, "security_id": security_id, "con_id": e.con_id,
            "side": "BUY" if e.side == BOUGHT else "SELL", "quantity": e.quantity, "price": e.price,
            "currency": e.currency, "commission": e.commission, "commission_currency": e.commission_currency,
            "perm_id": e.broker_ref.perm_id, "executed_at": e.executed_at, "known_at": e.known_at,
            "source": e.source, "mode": mode}


def commission_record(e: Execution, fill: Mapping[str, Any], *, mode: str) -> dict[str, Any]:
    """A commission that came after its fill was recorded (``velocity.commission.v1``, DATA_CONTRACTS §4)."""
    return {"schema": COMMISSION_SCHEMA, "intent_id": fill["intent_id"], "exec_id": e.exec_id,
            "exec_id_base": exec_id_parts(e.exec_id)[0], "commission": e.commission,
            "commission_currency": e.commission_currency, "source": e.source, "known_at": e.known_at, "mode": mode}


@dataclass
class ExecutionMoney:
    """The halts' money source in PAPER, LIVE_READ_ONLY and LIVE (``HaltMoney``; see the module text). ``reader`` is
    the mode's `BrokerReader`, ``session_start`` today's regular-session open (the reader's own), ``history`` the Flex
    `ExecutionHistory` (None: earlier days' results wait, UNRESOLVED past their deadline)."""

    book: ExecutionBook
    reader: BrokerReader
    session_start: Callable[[], dt.datetime]
    history: History | None = None
    source = "IBKR executions and commission reports, then Flex, net of every commission (S13-P10)"
    modes = CONNECTED_MODES
    flex_problem: str | None = None  # the last Flex read that failed, for the operator (never a token: redacted)
    _anchor: Anchor | None = field(default=None, repr=False)

    @property
    def anchored(self) -> Anchor | None:
        return self._anchor

    def anchor(self, cash: Decimal, *, at: dt.datetime, session: dt.date, source: str) -> Anchor:
        """Start counting from the account's cash at ``at`` (the wiring's pre-open read, when no execution can come
        in). Refused when ``at`` is after the reader's now (a fresh account read's time): the executions between the
        two would be skipped (Juno's S13-P10 review, P3-1). It reads the executions first (``refresh``), then is
        refused while an execution before ``at`` has a commission not booked yet, in this book or pending in the halt
        book (IBKR's cash may or may not hold it), and before the current anchor (it only moves forward). It takes
        ``at`` as given, so ``cash`` must be known to hold every execution before it; the wiring uses ``anchor_read``,
        which is pre-open only (R2-P3-3)."""
        return self._start(Anchor(cash, at, session, source), now=self.reader.account().as_of)

    def anchor_read(self, session: dt.date) -> Anchor:
        """The anchor from a fresh account read, at that read's own time (P3-1): the wiring calls it before the open,
        as close to it as it can. ``session`` is the decision session in progress (the last closed one).

        Pre-open only (Juno's S13-P10 round 2, R2-P3-3): a read at or after today's session start (the reader's own,
        where its executions window begins) is refused, so no execution that window shows comes before the anchor.
        IBKR's account values may lag a fill (UNVERIFIED until S17-P07), and a fill before the read would then be in
        neither the anchor's cash nor the count (``cash`` skips rows before ``at``). So a restart after the open has no
        anchor, an unknown figure and a daily halt, until the next pre-open read."""
        read = self.reader.account()
        opens = utc(self.session_start(), "session_start")
        if read.as_of >= opens:
            raise ExecutionsRefused(f"the account read at {read.as_of.isoformat()} is not before the open "
                                    f"({opens.isoformat()}): IBKR's cash may not hold a fill just before it yet, so "
                                    "the money waits for the next pre-open read (R2-P3-3)")
        if read.currency != "USD":
            raise ExecutionsRefused(f"the account is read in {read.currency}, not USD: never converted (SC-6)")
        made = Anchor(read.cash, read.as_of, session, f"IBKR's account read at {read.as_of.isoformat()}")
        return self._start(made, now=read.as_of)

    def _start(self, made: Anchor, *, now: dt.datetime) -> Anchor:
        """The anchor's checks (see ``anchor``), against ``now``, the reader's own time."""
        if made.at > now:
            raise ValueError(f"an anchor at {made.at.isoformat()} is after the reader's now ({now.isoformat()}): the "
                             "executions between would be skipped (P3-1)")
        if self._anchor is not None and (made.at < self._anchor.at or made.session < self._anchor.session):
            raise ValueError("an anchor only moves forward")
        self.refresh()
        open_ = self.book.unbooked_before(made.at)
        if open_:
            raise ExecutionsRefused(f"{len(open_)} execution(s) before the anchor have no booked commission yet "
                                    f"({', '.join(open_)}): IBKR's cash may or may not hold them")
        self._anchor = made
        return made

    def refresh(self) -> None:
        """Read today's executions afresh, and, while an earlier day's result is pending, the Flex statement for
        those days (a failure leaves them pending); then count them in."""
        rows = list(self.reader.executions(self.session_start()))
        today = utc(self.session_start(), "session_start").astimezone(NEW_YORK).date()
        earlier = [d for d in self.book.pending_days() if d < today]
        if earlier and self.history is not None:
            try:
                rows += self.history.executions(earlier[0], earlier[-1])
                self.flex_problem = None
            except (FlexUnavailable, OutsideStatement, BrokerDataError) as exc:
                self.flex_problem = f"{type(exc).__name__}: {redact(exc)}"  # stays pending: UNRESOLVED, alerted
        self.book.ingest(rows)

    def cash(self, session: dt.date, exposure: Exposure) -> Decimal | None:
        """``HaltMoney.cash``: None before an anchor; raises when the executions cannot be read or counted whole (risk
        reads that as an unknown figure, a daily halt)."""
        if self._anchor is None:
            return None
        self.refresh()
        return self.book.cash(session, self._anchor)
