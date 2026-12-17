"""The one matcher: which Velocity intent, if any, an IBKR order, execution or read row is (S14-P03 K2; Rowan's design
§6.1; Juno's S14-P03 review P2-1 and P3-9, round 2 P3-9; ARCHITECTURE §5.1 rule 4; ADR-018 rule 5; EX-1, EX-3).
PROPOSED until Juno's review.

One matcher decides for every reader, so a send never treats as Velocity's an order the reconciler calls foreign:
``velocity.risk.sellers`` (``working_orders``, ``matched_intents`` and ``read_stop_inputs``: S13-P07's send-time check
and S13-P08's read), ``velocity.engine.executions.ExecutionBook`` (which executions it books as fills) and, from K4,
``velocity.reconcile``. Pure: no broker call, no file, no clock; it imports ``velocity.broker.types`` and the standard
library only (K8).

``IntentKeys`` indexes the ledger's ``order_intent`` records. An amend is no order of its own: IBKR keeps the stop's
``orderRef`` and ids, so every key of an amend resolves to the stop it ``amends`` (never to an amend of an amend, and
never to a stop the index lacks: those resolve to nothing).
- **by ``intent_id``** (IBKR's ``orderRef``). An id two different records give names nothing (the ledger never reuses
  one), and neither do those records' ``order_id`` and ``client_id``.
- **by the recorded ``order_id`` and ``client_id``**, both whole numbers, ``order_id`` > 0 and ``client_id`` ≠ 0, so a
  Flex row's 0, 0 and a TWS order's client 0 never match. A stop and its amends share their pair by design and map to
  the stop (P3-9: the book's last-wins index booked a stop's fills to its newest amend); a pair two different targets
  share names nothing, so it matches neither (fail closed).
- **by ``permId``**, from the ``order_event`` (its ``perm_id``, or its ``broker_ref``'s) and ``fill`` records of each
  intent: for identification only. A ``permId`` two targets share names nothing.

``match`` (every key present must agree):
1. a non-empty ``orderRef`` names an intent or nothing. **When it names nothing, the order is unmatched and the ids are
   not tried** (P2-1): another mode's namespace (``velpaper`` in a LIVE ledger) or a hand-typed reference never falls
   through to the ids;
2. the ids name an intent or nothing;
3. both found and different: ``KEY_CONFLICT``, unmatched;
4. the intent found must be of the order's ``con_id`` and side (``BUY``/``BOT`` against a BUY intent, ``SELL``/``SLD``
   against a SELL one; any other side matches nothing), else ``INTENT_MISMATCH``, unmatched. An intent that names no
   ``con_id`` matches nothing (round-2 P3-9: the ledger's ``REQUIRED`` does not name it yet; S13-P08 makes every PAPER
   and LIVE intent name it).

**A ``permId`` never matches and never explains a quantity** (P2-1, O-5; that Flex's ``ibOrderID`` is the API's
``permId`` is UNVERIFIED until S17-P07): ``identify`` names the intent it probably is, to find an in-flight intent or a
``DUPLICATE``. An unmatched order is foreign: every reader treats it so, and never touches it (fail closed).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterable, Mapping

from velocity.broker.types import BrokerOrder, Execution

Intent = Mapping[str, Any]  # an order_intent record as the ledger returns it

KEY_CONFLICT = "KEY_CONFLICT"  # the orderRef and the ids name two different intents (design §7's problem codes)
INTENT_MISMATCH = "INTENT_MISMATCH"  # the intent named is of another con_id or side, or names no con_id
SIDES = {"BUY": "BUY", "BOT": "BUY", "SELL": "SELL", "SLD": "SELL"}  # an order's (IBKR's) or an execution's side


class MatchKey(str, Enum):
    ORDER_REF = "ORDER_REF"
    ORDER_ID_CLIENT_ID = "ORDER_ID_CLIENT_ID"
    PERM_ID = "PERM_ID"  # identifies only (``IntentKeys.identify``): never a match's key


@dataclass(frozen=True)
class Matched:
    """The matcher's verdict. ``intent`` is the intent matched (an amend resolved to its stop), None for an order
    Velocity cannot match; ``key`` the key that matched (``ORDER_REF`` when the ``orderRef`` and the ids agree);
    ``problem`` ``KEY_CONFLICT`` or ``INTENT_MISMATCH`` when the keys named an intent that cannot be the order's; and
    ``named`` the intent ids the keys named, for a problem's detail."""

    intent: Intent | None = None
    key: MatchKey | None = None
    problem: str | None = None
    named: tuple[str, ...] = ()

    @property
    def intent_id(self) -> str | None:
        return None if self.intent is None else self.intent["intent_id"]


UNMATCHED = Matched()


def ids_key(order_id: object, client_id: object) -> bool:
    """Whether a recorded ``order_id`` and ``client_id`` can be a key: both whole numbers (never a bool), ``order_id``
    above 0 and ``client_id`` not 0 (a Flex row's 0, 0 and TWS's client 0 never match)."""
    return type(order_id) is int and order_id > 0 and type(client_id) is int and client_id != 0


def _perms(record: Mapping[str, Any]) -> set[int]:
    """The permIds a ledger record carries: its own ``perm_id`` (a fill) and its ``broker_ref``'s (an order_event)."""
    ref = record.get("broker_ref")
    found = {record.get("perm_id"), ref.get("perm_id") if isinstance(ref, Mapping) else None}
    return {p for p in found if type(p) is int and p > 0}


def _unique(claims: Mapping[Any, set[str | None]]) -> dict[Any, str]:
    """Each key whose every claim names one and the same target; a key two targets share, or one a record claims
    without a target, names nothing (fail closed)."""
    return {k: next(iter(t)) for k, t in claims.items() if len(t) == 1 and None not in t}


class IntentKeys:
    """The ledger's intents by their three keys (see the module text). ``intents`` are the ``order_intent`` records;
    ``events`` and ``fills`` the ``order_event`` and ``fill`` records, read for the permIds only."""

    def __init__(self, intents: Iterable[Intent], *, events: Iterable[Mapping[str, Any]] = (),
                 fills: Iterable[Mapping[str, Any]] = ()) -> None:
        given: dict[str, list[Intent]] = {}
        for rec in intents:
            if isinstance(rec, Mapping) and type(rec.get("intent_id")) is str and rec["intent_id"]:
                given.setdefault(rec["intent_id"], []).append(rec)
        own = {i: recs[0] for i, recs in given.items() if all(r == recs[0] for r in recs)}
        # each intent's target: itself, or for an amend the stop it names (None: no such stop, or an amend's amend)
        self._target: dict[str, Intent | None] = {}
        pairs: dict[tuple[int, int], set[str | None]] = {}
        for rec in (r for i, recs in given.items() if i not in own for r in recs):
            # an id two different records give names nothing, and its records' ids name nothing either, so another
            # intent recorded with the same pair never wins it (Juno's K2 review P3-5; fail closed)
            if ids_key(rec.get("order_id"), rec.get("client_id")):
                pairs.setdefault((rec["order_id"], rec["client_id"]), set()).add(None)
        for intent_id, rec in own.items():
            stop = own.get(rec["amends"]) if type(rec.get("amends")) is str else rec
            self._target[intent_id] = stop if stop is not None and type(stop.get("amends")) is not str else None
            if ids_key(rec.get("order_id"), rec.get("client_id")):
                pairs.setdefault((rec["order_id"], rec["client_id"]), set()).add(self._id_of(intent_id))
        self._by_ids = _unique(pairs)
        perms: dict[int, set[str | None]] = {}
        for rec in (*events, *fills):
            if isinstance(rec, Mapping):
                owner = rec.get("intent_id")
                for perm in _perms(rec):
                    perms.setdefault(perm, set()).add(self._id_of(owner) if type(owner) is str else None)
        self._by_perm = _unique(perms)

    def _id_of(self, intent_id: str) -> str | None:
        target = self._target.get(intent_id)
        return None if target is None else target["intent_id"]

    # -- matching ----------------------------------------------------------------------------------------------------
    def match(self, *, order_ref: str, order_id: object, client_id: object, con_id: object, side: object) -> Matched:
        """The intent an order, an execution or a Flex row is (§6.1's four steps; see the module text)."""
        return self._verdict((order_ref,), order_id, client_id, con_id, side)

    def match_record(self, record: BrokerOrder | Execution) -> Matched:
        """``match`` for an open or completed order (``BrokerOrder``) or an execution (``Execution``, API or Flex)."""
        if type(record) not in (BrokerOrder, Execution):
            raise ValueError("the matcher reads a BrokerOrder or an Execution (velocity.broker.types)")
        ref = record.broker_ref
        return self.match(order_ref=record.order_ref, order_id=ref.order_id, client_id=ref.client_id,
                          con_id=record.con_id, side=record.side)

    def match_row(self, row: Mapping[str, Any], *, con_id: object, side: object) -> Matched:
        """``match`` for an order row of a stored ``open_orders_read`` (``velocity.ledger.reads``). The row's own
        ``intent_id`` (the read's match when it was taken) counts as an ``orderRef`` too: it must name an intent, and
        agree with the row's ``orderRef`` and ids. ``side`` is the row's (a pending row has none: it is a sell)."""
        if not isinstance(row, Mapping):
            return UNMATCHED
        claim, ref = row.get("intent_id"), row.get("order_ref")
        refs = (() if claim is None else (claim,)) + ("" if ref is None else ref,)
        return self._verdict(refs, row.get("order_id"), row.get("client_id"), con_id, side)

    def _verdict(self, refs: tuple[Any, ...], order_id: object, client_id: object, con_id: object,
                 side: object) -> Matched:
        found: list[tuple[MatchKey, Intent]] = []
        for ref in refs:
            if not isinstance(ref, str):
                return UNMATCHED
            if ref:
                target = self._target.get(ref)
                if target is None:
                    return UNMATCHED  # an orderRef that names nothing: unmatched, the ids never tried (P2-1)
                found.append((MatchKey.ORDER_REF, target))
        target = self._target.get(self._by_ids.get((order_id, client_id), "")) if ids_key(order_id, client_id) else None
        if target is not None:
            found.append((MatchKey.ORDER_ID_CLIENT_ID, target))
        if not found:
            return UNMATCHED
        named = tuple(dict.fromkeys(intent["intent_id"] for _, intent in found))
        if len(named) > 1:
            return Matched(problem=KEY_CONFLICT, named=named)
        key, intent = found[0]
        wanted = SIDES.get(side) if isinstance(side, str) else None
        if (type(con_id) is not int or type(intent.get("con_id")) is not int or intent["con_id"] != con_id
                or wanted is None or intent.get("side") != wanted):
            return Matched(problem=INTENT_MISMATCH, named=named)
        return Matched(intent, key, None, named)

    # -- identification ----------------------------------------------------------------------------------------------
    def identify(self, perm_id: object) -> Intent | None:
        """The intent a ``permId`` names (its ``order_event``s and fills), or None: identification only, never a match,
        never an explanation of a quantity (P2-1, O-5)."""
        return self._target.get(self._by_perm.get(perm_id, "")) if type(perm_id) is int else None
