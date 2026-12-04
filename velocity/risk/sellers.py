"""One seller per position, at send time (S13-P07; ADR-018 rule 3, Invariant S; ARCHITECTURE §4.3, §5.2; Juno's
S12-P02 review N3; Juno's S11-P07 review round 4, R4-3; R6-1). Pure rules: no broker call, no file, no clock.

- ``working_orders(orders, …)``: the live exposure source's working orders for one security, from every client's
  open orders (``BrokerReader.open_orders()``) and the ledger's ``order_intent`` records. A BUY is an ``entry``;
  **the position's own protective stop** (exactly one working SELL STP that Velocity matches, by ``orderRef`` or by
  its recorded ``order_id`` and ``client_id``, to a protective stop intent of the security that no re-place named) is
  ``protective``; **every other working sell is an ``exit``**: Velocity's exits, TRIMs and stop-fired sales, a
  replaced stop still working, a second stop, a TRAIL (Velocity sends no native TRAIL: ADR-017 rule 6), an order
  IBKR writes with a side other than BUY or SELL, and hand-placed sells of any type (ADR-018 rule 3; N3). Two orders
  that both look like the stop are both exits (one of them is a second seller). So review's ``SHORT_SALE`` and
  ``DUPLICATE_ORDER`` count every seller but the one stop. A Velocity order's time in force is its intent's
  ``sent_tif`` (an OPG order ends after its auction, so it counts as DAY), else its ``tif``; unknown, it rests (GTC).
- ``stop_quantity(…)``: Invariant S (a)'s quantity, ``max(0, min(protected − TRIM, held_used − TRIM − unmatched))``.
  ``risk.confirm`` (S13-P07 task 3) sizes an amend, a re-place and a first stop sent on its own (after a veto, or a
  crash between the entry and its child) with it: the shares held, 0 when flat (R4-3), so an approved 0 backs no stop
  in the ledger. The bracket's STP child is sized to its entry's quantity instead, and works only for the shares
  filled (R6-1; ARCHITECTURE §2.2, Invariant S during ``ENTRY_PENDING``).
- ``exit_vetoes(exposure, …)``: ``risk.confirm`` refuses to send an exit while a full-size stop still rests
  (``STOP_RESTS``; N3): the stop, every other working sell and the exit together may not sell more than is held
  (with no stop resting, the other sells and the exit alone: ``SHORT_SALE``, as review counts them).
  The one exception is Invariant S (b): a full exit for at most the shares held in the stop's OCA group, the stop the
  only other seller, since IBKR then lets only one of them sell (``joins_stop_group``: the executor's word, PROPOSED,
  because OCA joining stays UNVERIFIED until S17 and ADR-018's rollback cancels the stop first if it fails). A TRIM
  goes once the stop has been amended down by its size (Invariant S c), and review never refuses on it: the
  pre-open run amends the stop before it sends the TRIM.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from velocity.broker.types import BrokerOrder
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.orchestrator.types import Reason, WorkingOrder
from velocity.risk.sources import Exposure

IBKR_KINDS = {"MKT": Kind.MARKET_ON_OPEN, "LMT": Kind.LIMIT, "STP": Kind.STOP, "TRAIL": Kind.TRAILING_STOP}
STOP_TYPES = ("STP", "TRAIL")  # a protective intent's type in the ledger (velocity.ledger.log.STOP_TYPES)
Intent = Mapping[str, Any]  # an order_intent record as the ledger returns it


def _index(intents: Iterable[Intent]) -> tuple[dict[str, Intent], dict[tuple[Any, Any], Intent | None], set[str]]:
    """The ledger's intents by id and by their recorded ``order_id`` and ``client_id`` (an amend resolved to the stop
    it names; None for keys two intents share, so neither matches by them: fail closed), and the stops a re-place
    named."""
    by_ref: dict[str, Intent] = {}
    for rec in intents:
        if isinstance(rec, Mapping) and type(rec.get("intent_id")) is str and rec["intent_id"]:
            by_ref[rec["intent_id"]] = rec
    by_keys: dict[tuple[Any, Any], Intent | None] = {}
    for rec in by_ref.values():
        keys = (rec.get("order_id"), rec.get("client_id"))
        if all(type(k) is int for k in keys):
            target = by_ref.get(rec["amends"], rec) if type(rec.get("amends")) is str else rec
            by_keys[keys] = target if by_keys.get(keys, target) is target else None
    replaced = {rec["replaces"] for rec in by_ref.values() if type(rec.get("replaces")) is str}
    return by_ref, by_keys, replaced


def _match(order: BrokerOrder, by_ref: Mapping[str, Intent],
           by_keys: Mapping[tuple[Any, Any], Intent | None]) -> Intent | None:
    """The intent Velocity matches an order to: by ``orderRef``, else by the recorded ``order_id`` and ``client_id``
    (ARCHITECTURE §5.1 rule 4); an amend's ``orderRef`` is never an order's, so a match is the stop it names."""
    found = by_ref.get(order.order_ref) if order.order_ref else None
    if found is None:
        found = by_keys.get((order.broker_ref.order_id, order.broker_ref.client_id))
    if found is not None and type(found.get("amends")) is str:
        found = by_ref.get(found["amends"])
    return found


def _own_stop(order: BrokerOrder, intent: Intent | None, security_id: str, replaced: set[str]) -> bool:
    return (intent is not None and order.side == "SELL" and order.order_type == "STP"
            and intent.get("purpose") == "PROTECTIVE" and intent.get("side") == "SELL"
            and intent.get("type") in STOP_TYPES and intent.get("security_id") == security_id
            and intent.get("intent_id") not in replaced)


def working_orders(orders: Iterable[BrokerOrder], *, security_id: str, con_id: int,
                   intents: Iterable[Intent]) -> tuple[WorkingOrder, ...]:
    """The working orders of ``security_id`` (``con_id``) as risk counts them (ARCHITECTURE §4.3): each open order
    of every client at its ``remaining`` quantity, as an ``entry`` (a BUY), ``protective`` (the position's own stop)
    or ``exit`` (every other sell, hand-placed ones included). Orders of other ``con_id``s are left out."""
    if not isinstance(security_id, str) or not security_id or type(con_id) is not int or con_id < 1:
        raise ValueError("working orders are read for one security id and its con_id")
    mine = list(orders)
    if not all(type(o) is BrokerOrder for o in mine):
        raise ValueError("open orders are BrokerOrder values (velocity.broker.types)")
    by_ref, by_keys, replaced = _index(intents)
    mine = [o for o in mine if o.con_id == con_id]
    matched = [_match(o, by_ref, by_keys) for o in mine]
    stops = [i for i, (o, m) in enumerate(zip(mine, matched)) if _own_stop(o, m, security_id, replaced)]
    named = [m["intent_id"] for m in matched if m is not None]
    out = []
    for i, (order, intent) in enumerate(zip(mine, matched)):
        side = Side.BUY if order.side == "BUY" else Side.SELL  # a side that is neither sells (fail closed)
        leg = "entry" if side is Side.BUY else "protective" if stops == [i] else "exit"
        # an unknown type is valued as unbounded: a working entry of it holds new entries back (NO_MARK)
        kind = IBKR_KINDS.get(order.order_type, Kind.MARKET_ON_OPEN)
        tif = (intent.get("sent_tif") or intent.get("tif")) if intent is not None else None  # the tif as sent first
        # Velocity's intent id when one order alone carries it; else IBKR's own keys, so two orders never share an id
        ref = order.broker_ref
        key = f"perm/{ref.perm_id}" if ref.perm_id is not None else f"{ref.client_id}/{ref.order_id}"
        if intent is not None and named.count(intent["intent_id"]) == 1:
            key = intent["intent_id"]
        out.append(WorkingOrder(
            order_id=key,
            decision_id=intent.get("decision_id", "") if intent is not None else "", security_id=security_id,
            leg=leg, side=side, kind=kind, quantity=order.remaining, limit=order.limit, stop=order.stop, trail=None,
            tif=TimeInForce.DAY if tif in ("DAY", "OPG") else TimeInForce.GTC,  # unknown: it rests (fail closed)
            level=order.stop if kind is Kind.STOP else None))
    return tuple(out)


def matched_intents(orders: Iterable[BrokerOrder], intents: Iterable[Intent]) -> set[str]:
    """The intent ids of the ledger's orders that IBKR shows among ``orders`` (by ``orderRef``, else by the recorded
    ``order_id`` and ``client_id``; an amend counts for the stop it names): the live exposure source adds every other
    intent that is not terminal as still working (ARCHITECTURE §4.3; S13-P07 task 5)."""
    by_ref, by_keys, _ = _index(intents)
    found = (_match(o, by_ref, by_keys) for o in orders if type(o) is BrokerOrder)
    return {m["intent_id"] for m in found if m is not None}


def _read_match(row: Mapping[str, Any], by_ref: Mapping[str, Intent],
                by_keys: Mapping[tuple[Any, Any], Intent | None]) -> Intent | None:
    """The intent a read's order row is Velocity's: its ``intent_id``, its ``orderRef``, else the recorded keys."""
    found = None
    for ref in (row.get("intent_id"), row.get("order_ref")):
        if type(ref) is str and ref and found is None:
            found = by_ref.get(ref)
    if found is None:
        found = by_keys.get((row.get("order_id"), row.get("client_id")))
    if found is not None and type(found.get("amends")) is str:
        found = by_ref.get(found["amends"])
    return found


def read_stop_inputs(read: Mapping[str, Any], intents: Iterable[Intent],
                     actions: Mapping[str, str]) -> dict[str, int]:
    """Invariant S (a)'s inputs from one stored ``open_orders_read`` (``velocity.ledger.reads``; ARCHITECTURE §3.1,
    Park 9), each the smaller or larger of what the record says and what its own lists give, whichever refuses more:
    ``held_used`` (``agreement.held_used``, never above ``position.held``), ``protected`` (``sizing.protected``),
    ``trim`` (the open and pending sells Velocity matches to a TRIM's exit intent; ``actions`` maps a decision id to
    its action) and ``unmatched`` (``unmatched_sell_open``, never below the open and pending sells no intent matches).
    A row that is a BUY is no seller; a side that is neither counts as one (fail closed). Raises ``ValueError`` for a
    record without these numbers as whole shares."""
    by_ref, by_keys, _ = _index(intents)
    try:
        held = min(read["agreement"]["held_used"], read["position"]["held"])
        protected, recorded = read["sizing"]["protected"], read["unmatched_sell_open"]
        rows = [o for o in read["orders"] if o.get("side") != "BUY"] + list(read["pending"])
    except (KeyError, TypeError, AttributeError):
        raise ValueError("the read names no agreement, position, sizing or order lists") from None
    if not all(type(v) is int for v in (held, protected, recorded)) or not all(
            isinstance(o, Mapping) and type(o.get("remaining")) is int and o["remaining"] >= 0 for o in rows):
        raise ValueError("the read's quantities are whole shares")
    trim = listed = 0
    for row in rows:
        intent = _read_match(row, by_ref, by_keys)
        if intent is None:
            listed += row["remaining"]
        elif intent.get("purpose") == "EXIT" and actions.get(intent.get("decision_id")) == "TRIM":
            trim += row["remaining"]
    return {"held_used": held, "protected": protected, "trim": trim, "unmatched": max(recorded, listed)}


def stop_quantity(*, held_used: int, protected: int, trim: int = 0, unmatched: int = 0) -> int:
    """Invariant S (a) (ADR-018 rule 3; ARCHITECTURE §5.2): ``max(0, min(protected − trim, held_used − trim −
    unmatched))``. ``held_used`` is the read's ``agreement.held_used``, ``protected`` its ``sizing.protected``,
    ``trim`` the working TRIM's quantity and ``unmatched`` the open quantity of the sells Velocity cannot match. Flat
    (``held_used`` 0) gives 0: no stop. Each is whole shares, at least 0; anything else raises (risk then sends
    nothing)."""
    values = {"held_used": held_used, "protected": protected, "trim": trim, "unmatched": unmatched}
    for name, value in values.items():
        if type(value) is not int or value < 0:
            raise ValueError(f"{name} is whole shares, at least 0 (long or flat, SC-1)")
    return max(0, min(protected - trim, held_used - trim - unmatched))


def exit_vetoes(exposure: Exposure, security_id: str, selling: int, *, joins_stop_group: bool = False) -> list[Reason]:
    """``risk.confirm``'s one-seller check for an exit of ``selling`` shares (Juno's S12-P02 review N3; ADR-018
    rule 3): ``STOP_RESTS`` while the position's protective stop, every other working sell and the exit together
    would sell more than is held, unless the exit is a full exit in the stop's OCA group (Invariant S b); with no
    stop resting, ``SHORT_SALE`` while the other working sells and the exit would (a second stop, a TRAIL or a
    hand-placed stop is one of those sells, so the check never lapses when no order is the position's stop)."""
    if type(exposure) is not Exposure or type(selling) is not int or selling < 0 or type(joins_stop_group) is not bool:
        raise ValueError("an exit is checked against an Exposure, for whole shares, joining the stop's group or not")
    held = exposure.held(security_id)
    stops = exposure.orders(security_id, "protective")
    resting = sum(o.quantity for o in stops)
    others = sum(o.quantity for o in exposure.working.get(security_id, ()) if o.side != Side.BUY
                 and o.leg != "protective")
    if joins_stop_group and len(stops) == 1 and others == 0 and selling <= held:
        return []
    if resting + others + selling <= held:
        return []
    if not stops:
        return [Reason("SHORT_SALE", f"selling {selling} of {security_id} with {held} held and {others} in other "
                                     "working sells would sell short (SC-1; ADR-018 rule 3)")]
    return [Reason("STOP_RESTS", f"{resting} shares of {security_id} rest in its protective stop and {others} in other "
                                 f"working sells, with {held} held: an exit of {selling} goes only once the stop is "
                                 "amended down by its size (a TRIM, Invariant S c), as a full exit in the stop's OCA "
                                 "group (b), or after the stop's cancel is done (ADR-018's rollback): one seller per "
                                 "position (ADR-018 rule 3; Juno's S12-P02 review N3)")]
