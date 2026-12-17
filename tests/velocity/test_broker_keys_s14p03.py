"""S14-P03 K2: the one matcher (``velocity.broker.keys``), ``RowsContradict`` and ``newest_rows`` in
``velocity.broker.types``, and ``ExecutionBook`` booking through the matcher (Rowan's design §6.1, §9 K2; Juno's
S14-P03 review P2-1 and P3-9; round 2, P3-1 and P3-9; ARCHITECTURE §5.1 rule 4; ADR-018 rule 5; EX-1, EX-3).

Pure rules over plain records and an in-memory ledger: no broker, no network, no order placed, changed or cancelled.
The parity of the matcher with ``velocity.risk.sellers`` is ``test_reconcile_keys_s14p03.py``.
"""

from __future__ import annotations

import ast
import datetime as dt
import pickle
from decimal import Decimal as D
from pathlib import Path
from typing import Any, Iterator, Mapping

import pytest

from velocity.broker import keys as keys_module
from velocity.broker import types as broker_types
from velocity.broker.keys import (INTENT_MISMATCH, KEY_CONFLICT, UNMATCHED, IntentKeys, Matched, MatchKey, ids_key)
from velocity.broker.types import (BrokerDataError, BrokerOrder, BrokerRef, Execution, RowsContradict, exec_base,
                                   newest_rows)
from velocity.data.calendar import MarketCalendar
from velocity.engine import live_exposure
from velocity.engine.executions import ExecutionBook
from velocity.ledger.halt_file import HaltFile
from velocity.risk.halts import HaltBook

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
AT = dt.datetime(2026, 12, 14, 15, 0, tzinfo=UTC)  # a Monday, in the regular session
CON, OTHER_CON = 265598, 76792991
SID = "NASDAQ:AAPL"


def intent(intent_id: str, side: str, order_id: int, *, client_id: int = 21, con_id: Any = CON,
           purpose: str = "EXIT", **more: Any) -> dict[str, Any]:
    rec = {"intent_id": intent_id, "decision_id": f"d-{intent_id}", "security_id": SID, "purpose": purpose,
           "side": side, "type": "LMT", "quantity": 100, "order_id": order_id, "client_id": client_id, **more}
    if con_id is not None:
        rec["con_id"] = con_id
    return rec


ENTRY = intent("VEL-E1", "BUY", 100, purpose="ENTRY")
STOP = intent("VEL-S1", "SELL", 101, purpose="PROTECTIVE", type="STP")
AMEND_1 = intent("VEL-A1", "SELL", 101, purpose="PROTECTIVE", type="STP", amends="VEL-S1")  # shares the stop's ids
AMEND_2 = intent("VEL-A2", "SELL", 101, purpose="PROTECTIVE", type="STP", amends="VEL-S1", con_id=None)
EXIT = intent("VEL-X1", "SELL", 102)
NO_CON = intent("VEL-N1", "SELL", 103, con_id=None)  # an intent that names no con_id (round-2 P3-9)
SHARED_1 = intent("VEL-H1", "BUY", 104, purpose="ENTRY")
SHARED_2 = intent("VEL-H2", "BUY", 104, purpose="ENTRY")  # two intents recorded with one order id and client id
INTENTS = [ENTRY, STOP, AMEND_1, AMEND_2, EXIT, NO_CON, SHARED_1, SHARED_2]


def keys(*more: dict[str, Any], **kw: Any) -> IntentKeys:
    return IntentKeys([*INTENTS, *more], **kw)


def order(ref: str, order_id: int = 0, client_id: int = 0, *, side: str = "SELL", con_id: int = CON,
          perm: int | None = None, qty: int = 100) -> BrokerOrder:
    return BrokerOrder(ref, BrokerRef(ref, order_id, client_id, perm), con_id, side, "STP", qty, 0, qty, "Submitted",
                       AT, stop=D("90"))


def execution(ref: str, order_id: int = 0, client_id: int = 0, *, side: str = "SLD", con_id: int = CON,
              perm: int | None = None, exec_id: str = "0000e0d5.6576b9d3.01.01", qty: int = 100,
              source: str = "API", at: dt.datetime = AT) -> Execution:
    return Execution(exec_id, ref, BrokerRef(ref, order_id, client_id, perm), con_id, side, qty, D("90.10"), "USD", at,
                     at, source, D("1.00"), "USD")


def verdict(m: Matched) -> tuple[str | None, MatchKey | None, str | None]:
    return m.intent_id, m.key, m.problem


# --------------------------------------------------------------------------------------------------- the four steps


def test_an_order_matches_by_its_order_ref_and_by_its_ids_with_an_empty_order_ref() -> None:
    """§6.1 steps 1, 2 and 4: the ``orderRef`` first; with none, the recorded ``order_id`` and ``client_id``. Both
    present and agreeing match by ``orderRef``. An Execution (``BOT``/``SLD``) is matched as an order is."""
    k = keys()
    assert verdict(k.match_record(order("VEL-S1"))) == ("VEL-S1", MatchKey.ORDER_REF, None)
    assert verdict(k.match_record(order("", 102, 21))) == ("VEL-X1", MatchKey.ORDER_ID_CLIENT_ID, None)
    both = k.match_record(order("VEL-E1", 100, 21, side="BUY"))
    assert verdict(both) == ("VEL-E1", MatchKey.ORDER_REF, None) and both.named == ("VEL-E1",)
    assert verdict(k.match_record(execution("", 100, 21, side="BOT"))) == ("VEL-E1", MatchKey.ORDER_ID_CLIENT_ID, None)
    assert verdict(k.match_record(execution("VEL-X1", side="SLD"))) == ("VEL-X1", MatchKey.ORDER_REF, None)
    assert k.match_record(order("", 999, 21)) == UNMATCHED  # ids no intent recorded: foreign, no problem
    assert k.match(order_ref="VEL-E1", order_id=None, client_id=None, con_id=CON, side="BUY").intent is ENTRY


def test_an_order_ref_that_names_no_intent_never_falls_through_to_the_ids() -> None:
    """P2-1: a non-empty ``orderRef`` that names no intent is unmatched, even when the ids name one; another mode's
    namespace (``velpaper`` in a LIVE ledger) and a hand-typed reference likewise. So it is foreign everywhere."""
    k = keys()
    for ref in ("VEL-UNKNOWN", "velpaper-17", "my stop"):
        assert k.match_record(order(ref, 102, 21)) == UNMATCHED
        assert k.match_record(execution(ref, 102, 21)) == UNMATCHED
    assert k.match_record(order("", 102, 21)).intent is EXIT  # the same ids, with no orderRef: Velocity's


def test_an_order_ref_and_ids_that_name_two_intents_are_a_key_conflict() -> None:
    """§6.1 step 3: every key present must agree. ``orderRef`` X with the ids of Y is ``KEY_CONFLICT``, unmatched,
    with both named for the problem's detail."""
    k = keys()
    clash = k.match_record(order("VEL-X1", 101, 21))
    assert (clash.intent, clash.key, clash.problem, clash.named) == (None, None, KEY_CONFLICT, ("VEL-X1", "VEL-S1"))
    assert k.match_record(execution("VEL-S1", 102, 21)).problem == KEY_CONFLICT
    assert k.match_record(order("VEL-A1", 101, 21)).intent is STOP  # an amend's ref and the stop's ids agree


@pytest.mark.parametrize("record", [
    order("VEL-S1", 101, 21, con_id=OTHER_CON),  # another con_id
    order("", 101, 21, con_id=OTHER_CON),
    order("VEL-E1", 100, 21, side="SELL"),  # a SELL order against a BUY intent
    order("VEL-S1", 101, 21, side="BUY"),  # a BUY order against a SELL intent
    execution("VEL-E1", 100, 21, side="SLD"),  # an execution's SLD against a BUY intent
    execution("", 101, 21, side="BOT"),  # BOT against the SELL stop, by ids
    order("VEL-S1", side="SSHORT"),  # a side that is neither matches nothing
    execution("VEL-X1", side="SELL "),
])
def test_an_intent_of_another_con_id_or_side_is_an_intent_mismatch(record: BrokerOrder | Execution) -> None:
    """§6.1 step 4: the matched intent's ``con_id`` and side must be the order's (``BUY``/``BOT`` against a BUY
    intent, ``SELL``/``SLD`` against a SELL one); otherwise ``INTENT_MISMATCH``, unmatched."""
    found = keys().match_record(record)
    assert (found.intent, found.problem) == (None, INTENT_MISMATCH) and len(found.named) == 1


def test_a_side_that_is_neither_matches_nothing_and_no_key_is_no_problem() -> None:
    k = keys()
    for side in ("SSHORT", "", None, 1, "buy"):
        assert k.match(order_ref="VEL-E1", order_id=0, client_id=0, con_id=CON, side=side).problem == INTENT_MISMATCH
    assert k.match_record(order("", side="SSHORT")) == UNMATCHED  # no key named anything: foreign, no problem
    for con_id in (True, str(CON), None, D(CON)):
        assert k.match(order_ref="VEL-E1", order_id=0, client_id=0, con_id=con_id, side="BUY").problem == \
            INTENT_MISMATCH


def test_an_amend_resolves_to_its_stop_by_order_ref_and_by_ids() -> None:
    """IBKR keeps the stop's ``orderRef`` and ids, so every key of an amend resolves to the stop it amends (P3-9). An
    amend whose stop the ledger lacks, or an amend of an amend, resolves to nothing (fail closed)."""
    k = keys()
    for ref, ids in (("VEL-A1", (0, 0)), ("VEL-A2", (0, 0)), ("", (101, 21))):
        found = k.match_record(order(ref, *ids))
        assert found.intent is STOP and found.intent_id == "VEL-S1"
    assert k.match_record(execution("VEL-A2", side="SLD")).intent is STOP  # the amend's con_id is the stop's
    lost = intent("VEL-A9", "SELL", 109, purpose="PROTECTIVE", amends="VEL-GONE")
    chain = intent("VEL-A8", "SELL", 108, purpose="PROTECTIVE", amends="VEL-A1")
    k2 = keys(lost, chain)
    for ref, ids in (("VEL-A9", (0, 0)), ("", (109, 21)), ("VEL-A8", (0, 0)), ("", (108, 21))):
        assert k2.match_record(order(ref, *ids)) == UNMATCHED
    assert k2.match_record(order("", 101, 21)).intent is STOP


def test_a_stop_and_its_amends_share_ids_and_still_match_the_stop_but_two_intents_sharing_ids_match_neither() -> None:
    """P3-9 against a last-wins index: the stop and its two amends share (101, 21) and map to the stop; two different
    intents recorded with (104, 21) map to nothing, whichever was recorded last. The ``orderRef`` still names each."""
    for order_of_records in (INTENTS, INTENTS[::-1]):
        k = IntentKeys(order_of_records)
        assert k.match_record(order("", 101, 21)).intent is STOP
        assert k.match_record(order("", 104, 21, side="BUY")) == UNMATCHED
        assert k.match_record(order("VEL-H2", 104, 21, side="BUY")).intent is SHARED_2
        assert k.match_record(execution("", 104, 21, side="BOT")) == UNMATCHED


@pytest.mark.parametrize("ids", [(0, 0), (0, 21), (105, 0), (-1, 21), (True, 21), (105, False)])
def test_ids_with_order_id_0_or_client_id_0_never_match(ids: tuple[Any, Any]) -> None:
    """A Flex row's (0, 0) never matches by ids, and neither does TWS's client 0 nor an order id that is not a whole
    number above 0, even when an intent was recorded with the same values."""
    recorded = intent("VEL-Z", "SELL", ids[0], client_id=ids[1])
    k = keys(recorded)
    assert not ids_key(*ids)
    assert k.match(order_ref="", order_id=ids[0], client_id=ids[1], con_id=CON, side="SELL") == UNMATCHED
    flex = execution("", 0, 0, source="FLEX", perm=1234)
    assert k.match_record(flex) == UNMATCHED
    assert ids_key(105, 21) and ids_key(105, -3)  # a negative client id is not 0: IBKR's text, kept as given


# --------------------------------------------------------------------------------------------------- permId


def test_a_perm_id_never_matches_and_identify_names_the_probable_intent() -> None:
    """P2-1, O-5: an open order known only by its ``permId`` is unmatched (foreign); ``identify`` names the intent
    its ``order_event`` or fill carries, an amend's resolved to its stop. A ``permId`` two intents carry names
    nothing."""
    events = [{"intent_id": "VEL-S1", "state": "ACKNOWLEDGED", "broker_ref": {"perm_id": 9001}},
              {"intent_id": "VEL-A1", "state": "ACKNOWLEDGED", "perm_id": 9003},
              {"intent_id": "VEL-E1", "state": "ACKNOWLEDGED", "broker_ref": {"perm_id": 7777}},
              {"intent_id": "VEL-ZZ", "state": "ACKNOWLEDGED", "perm_id": 8888}, "not a record"]
    fills = [{"intent_id": "VEL-E1", "perm_id": 9002}, {"intent_id": "VEL-X1", "perm_id": 7777}]
    k = keys(events=events, fills=fills)  # type: ignore[arg-type]
    known_only_by_perm = order("", perm=9001)
    assert k.match_record(known_only_by_perm) == UNMATCHED
    assert k.match_record(execution("", 0, 0, perm=9002, side="BOT", source="FLEX")) == UNMATCHED
    assert k.identify(9001) is STOP and k.identify(9003) is STOP and k.identify(9002) is ENTRY
    assert k.identify(7777) is None  # shared by two intents
    assert k.identify(8888) is None  # an event of an intent the ledger lacks
    assert k.identify(4242) is None and k.identify(True) is None and k.identify("9001") is None
    assert all(m.key is not MatchKey.PERM_ID for m in (k.match_record(order("VEL-S1")),
                                                       k.match_record(order("", 101, 21))))


# --------------------------------------------------------------------------------------------------- no con_id


def test_an_intent_with_no_con_id_matches_nothing() -> None:
    """Round-2 P3-9: DATA_CONTRACTS §3 lists ``con_id`` on ``order_intent``, but the ledger's ``REQUIRED`` does not,
    so an intent without one matches nothing, by ``orderRef`` or by ids: ``INTENT_MISMATCH``, fail closed."""
    k = keys()
    for record in (order("VEL-N1"), order("", 103, 21), execution("VEL-N1"), execution("", 103, 21)):
        found = k.match_record(record)
        assert (found.intent, found.problem, found.named) == (None, INTENT_MISMATCH, ("VEL-N1",))
    for bad in (True, "265598", 0.0):
        assert keys(intent("VEL-B", "SELL", 110, con_id=bad)).match_record(order("VEL-B")).problem == INTENT_MISMATCH


def test_the_index_refuses_what_it_cannot_read_and_an_intent_id_given_twice_names_nothing() -> None:
    twice = intent("VEL-X1", "SELL", 112)  # another record under the exit's id: the ledger never reuses one
    k = IntentKeys([*INTENTS, twice, {"intent_id": ""}, {"intent_id": 5}, "VEL-Q", None])  # type: ignore[list-item]
    assert k.match_record(order("VEL-X1")) == UNMATCHED and k.match_record(order("", 112, 21)) == UNMATCHED
    assert IntentKeys([*INTENTS, dict(EXIT)]).match_record(order("VEL-X1")).intent == EXIT  # the same record twice
    with pytest.raises(ValueError, match="BrokerOrder or an Execution"):
        keys().match_record({"order_ref": "VEL-S1"})  # type: ignore[arg-type]
    no_ref: Any = None  # a reference that is not text names nothing, and the ids are not tried
    assert keys().match(order_ref=no_ref, order_id=101, client_id=21, con_id=CON, side="SELL") == UNMATCHED


# --------------------------------------------------------------------------------------------------- K2 review P3-5


def test_a_key_claimed_by_a_real_target_and_by_an_unresolvable_one_names_nothing() -> None:
    """Juno's K2 review P3-5 (1), the mutant "``_unique`` tolerates a None claim": an amend of a stop the ledger lacks,
    recorded with the stop's ids, makes those ids name nothing; a fill of an unknown intent sharing a ``permId`` with a
    known intent's fill, or an event under no intent id, makes that ``permId`` identify nothing."""
    lost = intent("VEL-A7", "SELL", 101, purpose="PROTECTIVE", type="STP", amends="VEL-GONE")
    k = keys(lost)
    assert k.match_record(order("", 101, 21)) == UNMATCHED
    assert k.match_record(execution("", 101, 21)) == UNMATCHED
    assert k.match_record(order("VEL-S1")).intent is STOP  # its orderRef still names the stop
    assert keys().match_record(order("", 101, 21)).intent is STOP  # the control: without the lost amend
    known = {"intent_id": "VEL-E1", "perm_id": 9002}
    assert keys(fills=[known]).identify(9002) is ENTRY
    assert keys(fills=[known, {"intent_id": "VEL-GONE", "perm_id": 9002}]).identify(9002) is None
    assert keys(fills=[known], events=[{"intent_id": None, "broker_ref": {"perm_id": 9002}}]).identify(9002) is None


@pytest.mark.parametrize("recorded, order_con_id", [(265598.0, CON), (D(265598), CON), (True, 1)])
def test_an_intent_con_id_that_is_not_an_int_matches_nothing_even_when_it_compares_equal(
        recorded: Any, order_con_id: int) -> None:
    """Juno's K2 review P3-5 (2), the mutant "the intent's ``con_id`` type check dropped": a float, a Decimal or a
    bool that compares equal to the order's ``con_id`` is still ``INTENT_MISMATCH``, by ``orderRef`` and by ids."""
    k = keys(intent("VEL-T", "SELL", 120, con_id=recorded))
    for record in (order("VEL-T", con_id=order_con_id), order("", 120, 21, con_id=order_con_id),
                   execution("VEL-T", con_id=order_con_id)):
        found = k.match_record(record)
        assert (found.intent, found.problem, found.named) == (None, INTENT_MISMATCH, ("VEL-T",))
    assert keys(intent("VEL-T", "SELL", 120, con_id=order_con_id)).match_record(
        order("VEL-T", con_id=order_con_id)).intent_id == "VEL-T"  # the control: an int con_id matches


def test_a_record_whose_amends_is_none_is_no_amend() -> None:
    """Juno's K2 review P3-5 (3), the mutant "any record with an ``amends`` key read as an amend": an intent writer may
    store ``"amends": None`` on a stop or an exit (the ledger tests ``plain.get(field) is not None``). Such a record is
    its own target, by ``orderRef`` and by ids, and an amend of such a stop still resolves to it."""
    stop = intent("VEL-S5", "SELL", 130, purpose="PROTECTIVE", type="STP", amends=None)
    amend = intent("VEL-A5", "SELL", 130, purpose="PROTECTIVE", type="STP", amends="VEL-S5")
    exit_ = intent("VEL-X5", "SELL", 131, amends=None)
    k = keys(stop, amend, exit_)
    for record, wanted in ((order("VEL-S5"), stop), (order("", 130, 21), stop), (order("VEL-A5"), stop),
                           (order("VEL-X5"), exit_), (order("", 131, 21), exit_), (execution("VEL-X5"), exit_)):
        assert k.match_record(record).intent is wanted


def test_the_ids_of_an_intent_id_two_records_give_name_nothing_so_no_other_intent_wins_them() -> None:
    """Juno's K2 review P3-5, "also": the records of an intent id given twice are dropped, and their ``order_id`` and
    ``client_id`` are contested too, so a third intent recorded with the same pair matches nothing by ids (fail
    closed; the ledger never reuses an id, so this is defence in depth). Its own ``orderRef`` still names it."""
    twice = intent("VEL-X1", "SELL", 112)  # a second, different record under the exit's id (102 and 112)
    other = intent("VEL-B", "SELL", 112)  # another intent recorded with one of the dropped records' pairs
    k = keys(twice, other)
    assert k.match_record(order("", 112, 21)) == UNMATCHED and k.match_record(order("", 102, 21)) == UNMATCHED
    assert k.match_record(order("VEL-B")).intent is other
    assert keys(other).match_record(order("", 112, 21)).intent is other  # the control: no contested id


# --------------------------------------------------------------------------------------------------- read rows


def row(ref: str, order_id: int | None = None, client_id: int | None = None, *,
        intent_id: str | None = None) -> dict[str, Any]:
    return {"order_ref": ref, "order_id": order_id, "client_id": client_id, "perm_id": 9001, "remaining": 10,
            "intent_id": intent_id}


def test_a_read_rows_own_intent_id_is_a_key_that_must_agree() -> None:
    """A stored ``open_orders_read`` row carries the read's own match in ``intent_id`` (DATA_CONTRACTS §4). It counts
    as an ``orderRef``: alone (a pending order with no keys) it matches; it must agree with the row's ``orderRef`` and
    ids; and one that names no intent makes the row unmatched."""
    k = keys()
    assert k.match_row(row("", intent_id="VEL-S1"), con_id=CON, side="SELL").intent is STOP
    assert k.match_row(row("VEL-S1", 101, 21, intent_id="VEL-A1"), con_id=CON, side="SELL").intent is STOP
    assert k.match_row(row("", 101, 21), con_id=CON, side="SELL").intent is STOP
    assert k.match_row(row("VEL-S1", intent_id="VEL-X1"), con_id=CON, side="SELL").problem == KEY_CONFLICT
    assert k.match_row(row("", 101, 21, intent_id="VEL-X1"), con_id=CON, side="SELL").problem == KEY_CONFLICT
    assert k.match_row(row("VEL-S1", intent_id="VEL-GONE"), con_id=CON, side="SELL") == UNMATCHED
    assert k.match_row(row("", intent_id="VEL-S1"), con_id=OTHER_CON, side="SELL").problem == INTENT_MISMATCH
    assert k.match_row(row("", intent_id="VEL-S1"), con_id=CON, side="BUY").problem == INTENT_MISMATCH
    assert k.match_row({**row("VEL-S1"), "order_ref": None}, con_id=CON, side="SELL") == UNMATCHED  # no key at all
    assert k.match_row({**row(""), "intent_id": 5}, con_id=CON, side="SELL") == UNMATCHED
    assert k.match_row("VEL-S1", con_id=CON, side="SELL") == UNMATCHED  # type: ignore[arg-type]


# --------------------------------------------------------------------------------------------------- ExecutionBook


class Ledger:
    """An in-memory ledger (``velocity.engine.executions.Ledger``): records by kind, appended in order."""

    def __init__(self, intents: list[dict[str, Any]]) -> None:
        self.kinds: dict[str, list[Mapping[str, Any]]] = {"order_intent": list(intents), "fill": [], "commission": []}

    def records(self, kind: str | None = None) -> Iterator[Mapping[str, Any]]:
        return iter(list(self.kinds.get(kind or "", [])))

    def append(self, kind: str, record: Mapping[str, Any]) -> Mapping[str, Any]:
        self.kinds.setdefault(kind, []).append(dict(record))
        return record

    def booked(self) -> list[tuple[str, str]]:
        return [(f["exec_id"], f["intent_id"]) for f in self.kinds["fill"]]


def book(tmp_path: Path, intents: list[dict[str, Any]] = INTENTS) -> tuple[ExecutionBook, Ledger]:
    ledger = Ledger(intents)
    halts = HaltBook("PAPER", HaltFile(tmp_path / "halts-PAPER.json"), sessions=CAL)
    return ExecutionBook(halts, "PAPER", securities={CON: SID}, ledger=ledger), ledger


def test_the_book_books_a_stops_fill_to_the_stop_never_to_its_newest_amend(tmp_path: Path) -> None:
    """P3-9 (O-10): with ``orderRef`` empty (V13-04), a fill of a stop that has two amends, all three recorded with
    the stop's ids, is booked to the stop. The book's last-wins index booked it to the newest amend."""
    b, ledger = book(tmp_path)
    b.ingest([execution("", 101, 21, exec_id="aa01.0001.01.01")])
    assert ledger.booked() == [("aa01.0001.01.01", "VEL-S1")]
    b2, ledger2 = book(tmp_path / "again", INTENTS[::-1])
    b2.ingest([execution("VEL-A2", 0, 0, exec_id="aa01.0002.01.01")])
    assert ledger2.booked() == [("aa01.0002.01.01", "VEL-S1")]


@pytest.mark.parametrize("record, why", [
    (execution("VEL-UNKNOWN", 101, 21), "an unknown orderRef with Velocity's ids"),
    (execution("velpaper-3", 102, 21), "another namespace's orderRef"),
    (execution("VEL-X1", 101, 21), "a key conflict"),
    (execution("VEL-S1", 101, 21, con_id=OTHER_CON), "another con_id"),
    (execution("VEL-E1", 100, 21, side="SLD"), "the other side"),
    (execution("VEL-N1"), "an intent with no con_id, by orderRef"),
    (execution("", 103, 21), "an intent with no con_id, by ids"),
    (execution("", 104, 21, side="BOT"), "ids two intents share"),
    (execution("", 0, 0, perm=9001, source="FLEX"), "a permId alone"),
])
def test_the_book_leaves_every_execution_the_matcher_cannot_give_to_an_intent_to_reconciliation(
        tmp_path: Path, record: Execution, why: str) -> None:
    """The book appends a ``fill`` only for an execution the one matcher gives to an intent; anything else is counted
    in the money and left to reconciliation (S14), never written as a fill (``why``)."""
    b, ledger = book(tmp_path)
    known = ("ff09.0001.01.01", "VEL-S1")  # the ledger knows the stop's permId 9001 from an earlier fill
    ledger.kinds["fill"].append({"intent_id": known[1], "exec_id": known[0], "perm_id": 9001})
    b.ingest([record])
    assert ledger.booked() == [known], why
    assert b.newest() == {exec_base(record.exec_id): record}  # counted in the money all the same


# --------------------------------------------------------------------------------------------------- RowsContradict


def test_rows_contradict_lives_in_broker_types_is_a_broker_data_error_and_names_its_bases_and_sessions() -> None:
    """Round-2 P3-1 and P2-6: ``RowsContradict`` sits beside ``BrokerDataError`` (a caller catching the parent is
    unchanged), and names the contradicting rows' ``exec_id_base``s, the accounting error's key, and their dates."""
    assert RowsContradict.__module__ == "velocity.broker.types" and broker_types.RowsContradict is RowsContradict
    assert issubclass(RowsContradict, BrokerDataError) and issubclass(RowsContradict, ValueError)
    late = dt.datetime(2026, 12, 15, 2, 30, tzinfo=UTC)  # Tuesday in UTC, 21:30 on Monday in New York
    a, b = execution("VEL-S1", exec_id="bb02.0001.01.01"), execution("VEL-S1", exec_id="aa01.0001.01.02", at=late)
    error = RowsContradict("two rows", [a, b, a])
    assert error.bases == ("aa01.0001.01", "bb02.0001.01") and error.sessions == (dt.date(2026, 12, 14),)
    copied = pickle.loads(pickle.dumps(error))
    assert (type(copied), str(copied), copied.rows) == (RowsContradict, "two rows", error.rows)
    for rows in ([], [{"exec_id": "x.1"}]):
        with pytest.raises(ValueError, match="Execution rows"):
            RowsContradict("none", rows)  # type: ignore[arg-type]


def test_the_book_refuses_a_read_whose_rows_contradict_naming_every_contradiction(tmp_path: Path) -> None:
    """P2-6: one ``RowsContradict`` names every contradiction of the read (the same id with another quantity, and two
    rows of one base on two sides), with their bases; nothing changes, the disagreements list included."""
    b, ledger = book(tmp_path)
    first = execution("VEL-S1", exec_id="aa01.0001.01.01", qty=100)
    other = execution("VEL-S1", exec_id="bb02.0001.01.01", qty=50)
    b.ingest([first, other])
    before = (b.newest(), list(b.disagreements), ledger.booked())
    again = execution("VEL-S1", exec_id="aa01.0001.01.01", qty=90)  # one id, another quantity
    side = execution("VEL-E1", exec_id="bb02.0001.01.02", side="BOT")  # one base, another side
    priced = Execution(**{**first.__dict__, "price": D("90.20")})  # a price disagreement: listed only when counted
    with pytest.raises(RowsContradict) as raised:
        b.ingest([priced, again, side])
    assert raised.value.bases == ("aa01.0001.01", "bb02.0001.01")
    assert set(raised.value.rows) == {first, again, other, side}
    assert "other facts" in str(raised.value) and "share a base" in str(raised.value)
    assert (b.newest(), list(b.disagreements), ledger.booked()) == before
    with pytest.raises(BrokerDataError) as bad_side:  # a row that cannot be counted is no contradiction between rows
        b.ingest([execution("VEL-S1", exec_id="cc03.0001.01.01", side="SELL")])
    assert type(bad_side.value) is BrokerDataError


# --------------------------------------------------------------------------------------------------- seams


def test_the_matcher_imports_only_broker_types_and_the_standard_library_and_sends_nothing() -> None:
    """Design §3.2 and K8's line for ``keys.py``: it imports ``velocity.broker.types`` and the standard library only,
    and calls no ``place``, ``cancel`` or ``amend``."""
    tree = ast.parse(Path(keys_module.__file__).read_text(encoding="utf-8"))
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert imported == {"__future__", "dataclasses", "enum", "typing", "velocity.broker.types"}
    calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not calls & {"place", "cancel", "amend"}


# --------------------------------------------------------------------------------------------------- newest_rows


def test_newest_rows_moved_unchanged_to_broker_types() -> None:
    """Round-2 P3-1: one execution counts once, at its highest suffix, whatever order its rows came in; an id without
    a suffix ranks lowest; the engine keeps no copy of its own."""
    rows = [{"id": "a.b.01.02"}, {"id": "a.b.01.01"}, {"id": "c.d.01.01"}, {"id": "a.b.01.03"}, {"id": "e"},
            {"id": "c.d.01.01", "dup": True}]
    newest = newest_rows(rows, lambda r: r["id"], lambda r: exec_base(r["id"]))
    assert newest == [{"id": "a.b.01.03"}, {"id": "c.d.01.01"}, {"id": "e"}]  # a tie keeps the first
    backwards = newest_rows(rows[::-1], lambda r: r["id"], lambda r: exec_base(r["id"]))
    assert {exec_base(r["id"]): r for r in backwards}["a.b.01"] == {"id": "a.b.01.03"}
    assert newest_rows([{"id": "x"}, {"id": "x.01"}], lambda r: r["id"], lambda r: "one") == [{"id": "x.01"}]
    assert not hasattr(live_exposure, "_newest_rows") and live_exposure.newest_rows is newest_rows
