"""S14-P03 K2, the parity of the one matcher (Rowan's design §6.1, §9 K2; Juno's S14-P03 review P2-1; round 2, P3-1).

Before K2 the reconciler was to have its own index while Invariant S read ``sellers._match``, and the two could
disagree within one run. Now ``velocity.broker.keys.IntentKeys`` decides for every reader. On one fixture that holds
each of K2's cases, the matcher's Velocity/foreign verdict for every order equals ``sellers.working_orders``' (an
unmatched sell is an ``exit`` there, counted as a seller), ``sellers.matched_intents``' and ``read_stop_inputs``' split
(an unmatched sell in ``unmatched``, a TRIM's in ``trim``). K4's ``classify`` takes its verdicts from the same
``IntentKeys.match_record``; this file gains a ``classify`` column then.

Also: ``LiveExposure._counted_fills`` and ``velocity.reconcile.expected.counted_fills`` give the same rows on one
fixture, both over ``velocity.broker.types.newest_rows`` (round-2 P3-1). Pure rules: no broker, no network, no order.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from typing import Any

import pytest

from velocity.broker.keys import IntentKeys, Matched
from velocity.broker.types import BrokerOrder, BrokerRef
from velocity.engine.live_exposure import _counted_fills
from velocity.reconcile.expected import counted_fills
from velocity.risk.sellers import matched_intents, read_stop_inputs, working_orders

UTC = dt.timezone.utc
AT = dt.datetime(2026, 12, 14, 15, 0, tzinfo=UTC)
CON, OTHER_CON = 265598, 76792991
SID = "NASDAQ:AAPL"


def intent(intent_id: str, side: str, order_id: int, *, con_id: Any = CON, purpose: str = "EXIT",
           type_: str = "LMT", **more: Any) -> dict[str, Any]:
    rec = {"intent_id": intent_id, "decision_id": f"d-{intent_id}", "security_id": SID, "purpose": purpose,
           "side": side, "type": type_, "quantity": 100, "order_id": order_id, "client_id": 21, **more}
    if con_id is not None:
        rec["con_id"] = con_id
    return rec


INTENTS = [
    intent("VEL-E1", "BUY", 100, purpose="ENTRY"),
    intent("VEL-S1", "SELL", 101, purpose="PROTECTIVE", type_="STP", tif="GTC"),
    intent("VEL-A1", "SELL", 101, purpose="PROTECTIVE", type_="STP", amends="VEL-S1"),
    intent("VEL-T1", "SELL", 102),  # a TRIM's exit
    intent("VEL-X1", "SELL", 105),  # a full exit
    intent("VEL-N1", "SELL", 103, con_id=None),  # names no con_id (round-2 P3-9)
    intent("VEL-H1", "BUY", 104, purpose="ENTRY"),
    intent("VEL-H2", "BUY", 104, purpose="ENTRY"),  # shares its ids with VEL-H1
    {"intent_id": "VEL-ZZ", "decision_id": "d-other", "security_id": "NYSE:OTH", "con_id": OTHER_CON, "side": "SELL",
     "purpose": "EXIT", "type": "LMT", "quantity": 5, "order_id": 106, "client_id": 21},
]
ACTIONS = {"d-VEL-T1": "TRIM", "d-VEL-X1": "EXIT", "d-VEL-E1": "BUY"}
EVENTS = [{"intent_id": "VEL-S1", "state": "ACKNOWLEDGED", "broker_ref": {"perm_id": 9001}}]


def order(ref: str, order_id: int = 0, client_id: int = 0, *, side: str = "SELL", con_id: int = CON,
          perm: int | None = None, qty: int = 10, kind: str = "STP") -> BrokerOrder:
    return BrokerOrder(ref, BrokerRef(ref, order_id, client_id, perm), con_id, side, kind, qty, 0, qty, "Submitted",
                       AT, stop=D("90") if kind == "STP" else None, limit=D("95") if kind == "LMT" else None)


# Every K2 case, each order with its own remaining quantity so a split shows which one went where.
CASES = {
    "by orderRef": order("VEL-S1", qty=11),
    "by ids, empty orderRef": order("", 102, 21, qty=12, kind="LMT"),
    "a BUY by orderRef": order("VEL-E1", 100, 21, side="BUY", qty=13, kind="LMT"),
    "an unknown orderRef with Velocity's ids": order("VEL-UNKNOWN", 102, 21, qty=14),
    "another namespace's orderRef": order("velpaper-3", 101, 21, qty=15),
    "a key conflict": order("VEL-T1", 101, 21, qty=16),
    "another con_id": order("VEL-S1", 101, 21, con_id=OTHER_CON, qty=17),
    "the other side": order("VEL-E1", 100, 21, qty=18),
    "a side that is neither": order("VEL-S1", 101, 21, side="SSHORT", qty=19),
    "an amend by orderRef": order("VEL-A1", qty=20),
    "an amend's ids": order("", 101, 21, qty=21),
    "a Flex-like 0, 0": order("", 0, 0, perm=4242, qty=22),
    "TWS's client 0": order("", 7, 0, qty=23),
    "shared ids": order("", 104, 21, side="BUY", qty=24, kind="LMT"),
    "a shared-ids sell": order("", 104, 21, qty=25),
    "a permId alone": order("", 0, 0, perm=9001, qty=26),
    "no con_id, by orderRef": order("VEL-N1", qty=27),
    "no con_id, by ids": order("", 103, 21, qty=28),
    "a full exit by orderRef": order("VEL-X1", qty=29, kind="LMT"),
    "another security's own order": order("VEL-ZZ", 106, 21, con_id=OTHER_CON, qty=30, kind="LMT"),
}
MATCHED = {"by orderRef": "VEL-S1", "by ids, empty orderRef": "VEL-T1", "a BUY by orderRef": "VEL-E1",
           "an amend by orderRef": "VEL-S1", "an amend's ids": "VEL-S1", "a full exit by orderRef": "VEL-X1",
           "another security's own order": "VEL-ZZ"}
ORDERS = list(CASES.values())


def verdicts() -> dict[str, Matched]:
    keys = IntentKeys(INTENTS, events=EVENTS)
    return {name: keys.match_record(o) for name, o in CASES.items()}


def test_the_fixture_holds_each_k2_case_and_the_matcher_gives_the_expected_verdicts() -> None:
    assert {name: v.intent_id for name, v in verdicts().items() if v.intent is not None} == MATCHED
    assert IntentKeys(INTENTS, events=EVENTS).identify(9001)["intent_id"] == "VEL-S1"  # type: ignore[index]


def test_working_orders_takes_the_matchers_verdict_for_every_order() -> None:
    """``sellers.working_orders`` names each order's decision exactly when the matcher gives it to an intent; every
    order the matcher cannot match is a seller of its own (``exit``) unless it buys (``entry``)."""
    found = verdicts()
    for con_id in (CON, OTHER_CON):
        names = [n for n, o in CASES.items() if o.con_id == con_id]
        legs = working_orders(ORDERS, security_id=SID, con_id=con_id, intents=INTENTS)
        assert len(legs) == len(names)
        for name, leg in zip(names, legs):
            matched = found[name].intent
            assert leg.decision_id == (matched["decision_id"] if matched is not None else ""), name
            assert leg.quantity == CASES[name].remaining, name
            if matched is None:
                assert leg.leg == ("entry" if CASES[name].side == "BUY" else "exit"), name


def test_matched_intents_is_the_matchers_set() -> None:
    assert matched_intents(ORDERS, INTENTS) == {v.intent_id for v in verdicts().values() if v.intent is not None}


def _read(con_id: int, rows: list[dict[str, Any]], pending: list[dict[str, Any]]) -> dict[str, Any]:
    return {"con_id": con_id, "agreement": {"held_used": 1000}, "position": {"held": 1000},
            "sizing": {"protected": 1000}, "unmatched_sell_open": 0, "orders": rows, "pending": pending}


def _row(o: BrokerOrder, claim: str | None, *, side: bool = True) -> dict[str, Any]:
    row = {"order_ref": o.order_ref, "order_id": o.broker_ref.order_id, "client_id": o.broker_ref.client_id,
           "perm_id": o.broker_ref.perm_id, "remaining": o.remaining, "intent_id": claim}
    return {**row, "side": o.side} if side else row


@pytest.mark.parametrize("name", [n for n, o in CASES.items() if o.side != "BUY"])
def test_read_stop_inputs_splits_each_sell_as_the_matcher_does(name: str) -> None:
    """``read_stop_inputs`` (risk's send-time Invariant S, Park 9): a sell the matcher cannot give to an intent counts
    in ``unmatched``, a TRIM's in ``trim``, and any other Velocity sell in neither. The same split holds for the row
    as an open order with no claim, with the claim the read builder writes from the same matcher, and as a pending
    order (no side: a sell)."""
    o, matched = CASES[name], verdicts()[name]
    is_trim = matched.intent is not None and ACTIONS.get(matched.intent["decision_id"]) == "TRIM"
    want = {"unmatched": o.remaining if matched.intent is None else 0, "trim": o.remaining if is_trim else 0}
    claims = [None, matched.intent_id] if matched.intent is not None else [None]
    for claim in claims:
        for rows, pending in (([_row(o, claim)], []), ([], [_row(o, claim, side=False)])):
            if not rows and o.side != "SELL":
                continue  # a pending order is a sell: an SSHORT row is only ever an open order
            got = read_stop_inputs(_read(o.con_id, rows, pending), INTENTS, ACTIONS)
            assert {k: got[k] for k in want} == want, (name, claim, bool(pending))


# --------------------------------------------------------------------------------------------------- counted fills


FILLS = [
    {"intent_id": "VEL-E1", "exec_id": "aa01.0001.01.01", "exec_id_base": "aa01.0001.01", "quantity": 100},
    {"intent_id": "VEL-E1", "exec_id": "aa01.0001.01.03", "exec_id_base": "aa01.0001.01", "quantity": 90},
    {"intent_id": "VEL-E1", "exec_id": "aa01.0001.01.02", "exec_id_base": "aa01.0001.01", "quantity": 95},
    {"intent_id": "VEL-S1", "exec_id": "bb02.0001.01.01", "quantity": 40},  # no base named: taken from its id
    {"intent_id": "VEL-S1", "exec_id": "bb02.0001.01.02", "exec_id_base": None, "quantity": 30},
    {"intent_id": "VEL-T1", "exec_id": "NOSUFFIX", "quantity": 5},  # no suffix: its own execution
    {"intent_id": "VEL-T1", "exec_id": "cc03.0001.01.01", "exec_id_base": "cc03.0001.01", "quantity": 7},
    {"intent_id": "VEL-T1", "exec_id": "cc03.0001.01.01", "exec_id_base": "cc03.0001.01", "quantity": 7, "dup": 1},
]


def test_risks_exposure_read_and_the_reconciler_count_the_same_fills() -> None:
    """Round-2 P3-1: one row per execution, its highest suffix, in both readers, over one ``newest_rows``."""
    want = [FILLS[1], FILLS[4], FILLS[5], FILLS[6]]
    assert _counted_fills(FILLS) == counted_fills(FILLS) == want
    assert _counted_fills(FILLS[::-1]) == counted_fills(FILLS[::-1])
    assert sorted(f["exec_id"] for f in counted_fills(FILLS[::-1])) == sorted(f["exec_id"] for f in want)
