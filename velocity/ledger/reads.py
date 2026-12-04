"""The open-orders read, ``velocity.open_orders_read.v1`` (S13-P07; DATA_CONTRACTS §4; ARCHITECTURE §2.2, §3.1;
ADR-018 rules 1, 3 and 4; Juno's S11-P07 review round 4, R4-1; Juno's S04-P09 round 6, Park 9).

The one record of the read before a Velocity sell, and of the read that lifts ADR-018 rule 4's one-seller guard
while the old stop is in doubt (``UNKNOWN``, ``CANCEL_PENDING`` or ``ERROR``): the ledger then takes a re-place
beside that stop only when the re-place names such a read in ``read_id``. Pure rules: no file, no clock, no broker.

- ``check_read(record, plain)`` holds a record together with itself when it is appended (``ReadInvalid`` otherwise).
- ``lift_refusal(read, …)`` says why a read does not lift the guard for a re-place of ``quantity`` shares, or None
  when it does. The ledger adds what only it knows (``velocity.ledger.log``): the read is of the intent's mode,
  security and ``con_id``, and the newest read of that ``con_id``; no Velocity sell intent, ``order_event`` or fill in
  that ``con_id`` came after it; no other intent names it; the approval behind the re-place was recorded after it; a
  Velocity sell order IBKR acknowledged that is not terminal in the ledger is shown completed or ended (else pending,
  Park 10, whatever the read's own ``pending`` says); and the settle period starts no earlier than the newest event
  the ledger holds for a Velocity sell order there that is not terminal (``settle_floor``).

**The record's shape** (PROPOSED, S13-P07: how the read is recorded was left to Rowan and Juno, R4-1; where
DATA_CONTRACTS §4 names a block without its shape, this is the fail-closed form chosen here, for their check):
- ``schema``, ``read_id`` (never reused), ``mode``, ``security_id``, ``con_id``, ``created_at``;
- ``orders_as_of`` < ``positions_as_of`` < ``completed_as_of`` <= ``executions_as_of``: UTC times, each stamped
  before its request (P1-4's read order). The earliest, ``orders_as_of``, is the read time for every freshness and
  settle test;
- ``link``: ``states``, the link state at each request and on its return, in order (all ``CONNECTED``, or the read
  backs no send; a fresh read taken in ``AWAITING_READ`` never does), and ``last_reconnect_at``;
- ``settle``: ``seconds`` (the effective ``broker.reconnect_settle_seconds``, at least 1), ``start`` and ``passed``.
  The rule recomputes ``passed`` and never takes the record's word alone;
- ``orders`` and ``completed``: IBKR's open and today's completed orders in the ``con_id``, every client's, each
  with ``order_ref``, ``order_id``, ``client_id``, ``perm_id``, ``side`` (IBKR's text), ``remaining`` and Velocity's
  match ``intent_id`` (or None);
- ``pending``: each sell order an earlier read today showed open, or a Velocity one IBKR acknowledged, that ``orders``
  does not show and that is not yet shown ended: ``order_ref``, ``order_id``, ``client_id``, ``perm_id``,
  ``remaining``, ``intent_id`` (or None) and the ``read_id`` that last showed it. Every pending order is a sell;
- ``ended``: each Velocity sell order this read counts as ended with no fill beyond its known ``filled``:
  ``intent_id``, ``perm_id`` and ``filled``. It never names an order the read shows open or pending, and only a read
  whose ``agreement.residual`` is 0 lists any (round 2, R2-4; round 3, R3-1);
- ``executions`` (a list), ``unmatched_sell_open`` (shares, at least 0), ``position.held``, ``agreement`` (``result``
  ``AGREES``, ``UNSEEN_SELLS`` or ``UNEXPLAINED``; ``residual``; ``held_used``) and ``sizing`` (``expected``,
  ``protected``).

**When the read lifts the guard** (DATA_CONTRACTS §3, "A re-place beside a stop in doubt"): the re-place written
no earlier than the read and at most ``READ_MAX_AGE`` after it; every link state ``CONNECTED`` with a
``last_reconnect_at``; the settle period passed at the read time, from a ``start`` no earlier
than the last reconnect and the ledger's ``settle_floor``; no sell order Velocity can match, open or pending (by the
record's ``intent_id``, and by the ledger's own keys, so an order the executor failed to match still counts:
``is_velocity``); and the re-place for at most Invariant S (a) with no TRIM working (none can be: a TRIM is a sell
Velocity matches): ``min(protected, held_used − unmatched)``, with ``held_used`` never above ``position.held`` and
``unmatched`` never below the open and pending sells the record lists with no match. Each number is the smaller of
what the record says and what its own lists give (fail closed).
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Callable, Mapping

READ_KIND = "open_orders_read"
READ_SCHEMA = "velocity.open_orders_read.v1"
READ_TIMES = ("orders_as_of", "positions_as_of", "completed_as_of", "executions_as_of")  # in the order they are read
READ_FIELDS = ("schema", "read_id", "mode", "security_id", "con_id", *READ_TIMES, "link", "settle", "orders",
               "completed", "pending", "ended", "executions", "unmatched_sell_open", "position", "agreement", "sizing",
               "created_at")
IN_DOUBT = ("UNKNOWN", "CANCEL_PENDING", "ERROR")  # a stop that may still work at IBKR (Juno's round 4, R4-1)
RESULTS = ("AGREES", "UNSEEN_SELLS", "UNEXPLAINED")  # agreement.result (DATA_CONTRACTS §4)
CONNECTED = "CONNECTED"  # velocity.broker.link.LinkState.CONNECTED (the ledger does not import the broker)
ORDER_KEYS = ("order_ref", "order_id", "client_id", "perm_id")
# How old a read may be when the re-place it backs is written (PROPOSED, S13-P07; a safety bound, not a knob: shorter
# only refuses more, and the executor then reads again). §3.1 runs check 1, the read, check 2 and the intent in one
# pass, so a read older than this was taken for another moment, and a hand-placed sell since would be missed.
READ_MAX_AGE = dt.timedelta(minutes=2)


class ReadInvalid(ValueError):
    """An ``open_orders_read`` that does not hold together with itself: it is never written."""


def _int(value: Any, minimum: int | None = None) -> bool:
    return type(value) is int and (minimum is None or value >= minimum)


def _id(value: Any) -> bool:
    return type(value) is str and bool(value)


def _time(value: Any) -> bool:
    return isinstance(value, dt.datetime) and value.utcoffset() == dt.timedelta(0)


def parse_time(text: Any) -> dt.datetime | None:
    """A stored time (ISO text with its UTC offset, as the ledger writes one) as a datetime; None if it is not one."""
    if isinstance(text, dt.datetime):
        return text
    try:
        value = dt.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return value if value.utcoffset() == dt.timedelta(0) else None


def _orders(plain: Mapping[str, Any], field: str, *, side: bool) -> None:
    rows = plain[field]
    if not isinstance(rows, list):
        raise ReadInvalid(f"{field} is a list of orders")
    for row in rows:
        if not isinstance(row, Mapping) or any(k not in row for k in ORDER_KEYS + ("remaining", "intent_id")):
            raise ReadInvalid(f"each order in {field} names {', '.join(ORDER_KEYS)}, remaining and intent_id")
        if type(row["order_ref"]) is not str or not all(row[k] is None or _int(row[k]) for k in ORDER_KEYS[1:]):
            raise ReadInvalid(f"an order in {field}: order_ref is text (empty for none), and order_id, client_id and "
                              "perm_id are whole numbers or None")
        if not _int(row["remaining"], 0) or not (row["intent_id"] is None or _id(row["intent_id"])):
            raise ReadInvalid(f"an order in {field}: remaining is whole shares, at least 0, and intent_id Velocity's "
                              "match or None")
        if side and not _id(row.get("side")):
            raise ReadInvalid(f"each order in {field} names its side, as IBKR writes it")


def check_read(record: Mapping[str, Any], plain: Mapping[str, Any]) -> None:
    """The record holds together with itself (``ReadInvalid`` otherwise). Times are checked on ``record`` as given
    (UTC datetimes, never text); every other value on ``plain``, the stored form (a Decimal there is text, so a
    quantity given as one is refused)."""
    if plain["schema"] != READ_SCHEMA:
        raise ReadInvalid(f"an open_orders_read record has the schema {READ_SCHEMA}")
    if not _id(plain["read_id"]) or not _id(plain["security_id"]) or not _int(plain["con_id"], 1):
        raise ReadInvalid("an open_orders_read names its read_id and security_id as text and its con_id as a whole "
                          "number above 0")
    if not all(_time(record[t]) for t in READ_TIMES):
        raise ReadInvalid(f"{', '.join(READ_TIMES)} are UTC datetimes")
    times = [record[t] for t in READ_TIMES]
    if not times[0] < times[1] < times[2] <= times[3]:
        raise ReadInvalid("the reads come in order: open orders, then positions, then completed orders, then "
                          "executions (orders_as_of < positions_as_of < completed_as_of <= executions_as_of; Juno's "
                          "S13-P02 review, P1-4)")
    link, settle = record["link"], record["settle"]
    if not isinstance(link, Mapping) or not isinstance(link.get("states"), (list, tuple)) or not link["states"] \
            or not all(_id(s) for s in plain["link"]["states"]) or "last_reconnect_at" not in link \
            or not (link["last_reconnect_at"] is None or _time(link["last_reconnect_at"])):
        raise ReadInvalid("link names the state at each request and on its return (states) and last_reconnect_at "
                          "(a UTC datetime or None)")
    if not isinstance(settle, Mapping) or not _int(plain["settle"].get("seconds"), 1) \
            or type(plain["settle"].get("passed")) is not bool or "start" not in settle \
            or not (settle["start"] is None or _time(settle["start"])):
        raise ReadInvalid("settle names its seconds (at least 1), its start (a UTC datetime or None) and whether it "
                          "passed")
    _orders(plain, "orders", side=True)
    _orders(plain, "completed", side=True)
    _orders(plain, "pending", side=False)
    ended = plain["ended"]
    if not isinstance(ended, list) or not all(isinstance(e, Mapping) and _id(e.get("intent_id"))
                                              and _int(e.get("filled"), 0) for e in ended):
        raise ReadInvalid("ended lists each Velocity order counted as ended, with its intent_id and known filled")
    if not isinstance(plain["executions"], list):
        raise ReadInvalid("executions is a list")
    if not _int(plain["unmatched_sell_open"], 0):
        raise ReadInvalid("unmatched_sell_open is whole shares, at least 0")
    position, agreement, sizing = plain["position"], plain["agreement"], plain["sizing"]
    if not isinstance(position, Mapping) or not _int(position.get("held")):
        raise ReadInvalid("position names held, IBKR's whole shares for the con_id")
    if not isinstance(agreement, Mapping) or agreement.get("result") not in RESULTS \
            or not _int(agreement.get("residual")) or not _int(agreement.get("held_used")):
        raise ReadInvalid(f"agreement names its result ({', '.join(RESULTS)}), residual and held_used")
    if not isinstance(sizing, Mapping) or not _int(sizing.get("expected")) or not _int(sizing.get("protected")):
        raise ReadInvalid("sizing names expected and protected, in whole shares")


def _sells(read: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The sell orders the read shows working: its open orders on any side but BUY (a side that is neither counts,
    fail closed), and every pending order (each is a sell)."""
    return [o for o in read["orders"] if o.get("side") != "BUY"] + list(read["pending"])


def cap(read: Mapping[str, Any], is_velocity: Callable[[Mapping[str, Any]], bool]) -> int:
    """Invariant S (a) with no TRIM working, from this read (ARCHITECTURE §5.2; ADR-018 rule 3):
    ``max(0, min(protected, held_used − unmatched))``, with ``held_used`` at most ``position.held`` and
    ``unmatched`` at least the open and pending sells the read lists that Velocity cannot match."""
    listed = sum(o["remaining"] for o in _sells(read) if o.get("intent_id") is None and not is_velocity(o))
    unmatched = max(read["unmatched_sell_open"], listed)
    held_used = min(read["agreement"]["held_used"], read["position"]["held"])
    return max(0, min(read["sizing"]["protected"], held_used - unmatched))


def lift_refusal(read: Mapping[str, Any], *, quantity: int, settle_floor: dt.datetime | None,
                 is_velocity: Callable[[Mapping[str, Any]], bool], at: dt.datetime) -> str | None:
    """Why ``read`` (a stored ``open_orders_read``) does not lift ADR-018 rule 4's one-seller guard for a re-place of
    ``quantity`` shares written at ``at``, or None when it does. ``is_velocity`` says whether the ledger can match an
    order by its keys (``orderRef``, else the recorded ``order_id`` and ``client_id``); ``settle_floor`` is the newest
    event time the ledger holds for a Velocity sell in the ``con_id`` that is not terminal."""
    name = f"read {read.get('read_id')}"
    taken = parse_time(read["orders_as_of"])
    if taken is None or not taken <= at <= taken + READ_MAX_AGE:
        return (f"{name} was taken at {read['orders_as_of']}, and the re-place is written at {at.isoformat()}: a read "
                f"backs a send written within {int(READ_MAX_AGE.total_seconds())} s after it, never before it "
                "(ARCHITECTURE §3.1: one read backs one send)")
    link, settle = read["link"], read["settle"]
    if not all(s == CONNECTED for s in link["states"]):
        return (f"{name} was not taken with the link CONNECTED at every request and return ({', '.join(link['states'])}"
                "): a read taken in AWAITING_READ, or across a link event, backs no send (ARCHITECTURE §5.1 rule 5)")
    reconnect, start, read_at = (parse_time(link["last_reconnect_at"]), parse_time(settle["start"]),
                                 parse_time(read["orders_as_of"]))
    if reconnect is None or start is None or read_at is None:
        return f"{name} names no last reconnect or no settle start: the settle period cannot be shown to have passed"
    floor = max(t for t in (reconnect, settle_floor) if t is not None)
    if start < floor:
        return (f"{name}'s settle period starts at {start.isoformat()}, before {floor.isoformat()}, the later of the "
                "last reconnect and the newest event of a Velocity sell in the con_id that is not terminal (ARCHITECTURE "
                "§5.1 rule 5; round 5, R12)")
    if settle["passed"] is not True or read_at < start + dt.timedelta(seconds=settle["seconds"]):
        return (f"{name} was taken at {read_at.isoformat()}, before its settle period of {settle['seconds']} s from "
                f"{start.isoformat()} had passed: an order queued at the Gateway may still arrive (R12)")
    seen = [o for o in _sells(read) if o.get("intent_id") is not None or is_velocity(o)]
    if seen:
        keys = ", ".join(str(o.get("intent_id") or o.get("order_ref") or o.get("perm_id")) for o in seen)
        return (f"{name} shows a sell order Velocity can match, open or pending ({keys}): that order may be the stop in "
                "doubt, so no second stop goes beside it (ADR-018 rule 4; Park 10)")
    listed = {o.get("intent_id") for o in read["orders"] + read["pending"]}
    for row in read["ended"]:
        if row["intent_id"] in listed or read["agreement"]["residual"] != 0:
            return (f"{name} counts {row['intent_id']} as ended, but it lists that order, or its residual is not 0: an "
                    "order is counted ended only with every change in held explained (round 2, R2-4; round 3, R3-1)")
    most = cap(read, is_velocity)
    if quantity > most:
        return (f"the re-place is for {quantity} shares and {name} allows at most {most}: Invariant S (a) from the "
                "read, min(protected, held_used less the open sells Velocity cannot match), 0 when flat (ADR-018 rule "
                "3; round 4, R4-3)")
    return None
