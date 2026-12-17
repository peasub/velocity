"""S13-P07 task 2 and the stop sizing (Juno's S12-P02 review N3; Juno's S11-P07 review round 4, R4-3; R6-1; ADR-018
rule 3, Invariant S; ARCHITECTURE §4.3, §5.2).

N3's probe: with 10 held and a resting stop for 10, an EXIT for 10 was approved, the stop left out of the count on
purpose (execution resizes or cancels it first). S13 has to make that hold at IBKR: the live exposure source reports
every working sell that is not the position's own stop as an exit leg, hand-placed ones included, and
``risk.confirm`` refuses to send an exit while a full-size stop still rests. Pure rules over fakes: no broker, no
network."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from test_risk_engine import SID, Fixed, codes, flat, risk, sell
from velocity.broker.types import BrokerOrder, BrokerRef
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.orchestrator.types import WorkingOrder
from velocity.risk.approval import Approval
from velocity.risk.sellers import exit_vetoes, stop_quantity, working_orders

UTC = dt.timezone.utc
AT = dt.datetime(2026, 9, 4, 13, 0, tzinfo=UTC)
CON = 371886040
# Each intent names its con_id: the one matcher gives an order only to an intent of the order's con_id and side, and
# an intent that names none matches nothing (S14-P03 K2; Juno's round-2 P3-9, DATA_CONTRACTS §3)
INTENTS = [
    {"intent_id": "VEL-1", "decision_id": "d1", "security_id": SID, "con_id": CON, "purpose": "ENTRY", "side": "BUY",
     "type": "LMT", "order_id": 100, "client_id": 21},
    {"intent_id": "VEL-2", "decision_id": "d1", "security_id": SID, "con_id": CON, "purpose": "PROTECTIVE",
     "side": "SELL", "type": "STP", "tif": "GTC", "order_id": 101, "client_id": 21},
    {"intent_id": "VEL-5", "decision_id": "d5", "security_id": SID, "con_id": CON, "purpose": "EXIT", "side": "SELL",
     "type": "LMT", "tif": "DAY", "order_id": 105, "client_id": 21},
]


def order(ref: str, *, side: str = "SELL", kind: str = "STP", qty: int = 10, filled: int = 0, order_id: int = 101,
          client_id: int = 21, con_id: int = CON, stop: str | None = "95", limit: str | None = None) -> BrokerOrder:
    return BrokerOrder(ref, BrokerRef(ref, order_id, client_id), con_id, side, kind, qty, filled, qty - filled,
                       "Submitted", AT, limit=D(limit) if limit else None, stop=D(stop) if stop else None)


def legs(orders: list[BrokerOrder], intents: list[dict[str, Any]] = INTENTS) -> dict[str, tuple[str, int]]:
    return {o.order_id: (o.leg, o.quantity) for o in working_orders(orders, security_id=SID, con_id=CON,
                                                                     intents=intents)}


STOP = order("VEL-2")
HAND_LMT = order("", kind="LMT", qty=6, filled=2, order_id=7, client_id=0, stop=None, limit="120")  # TWS, by hand
HAND_STP = order("", qty=5, order_id=8, client_id=0, stop="90")  # a stop the operator placed in TWS


def test_every_working_sell_but_the_positions_own_stop_is_an_exit_leg_hand_placed_ones_included() -> None:
    """N3, first half (ADR-018 rule 3): the stop is ``protective``; Velocity's exit, a hand-placed limit and a
    hand-placed stop are ``exit`` legs at their open quantity; an order IBKR writes with another side sells; a BUY is
    an ``entry``; another con_id's order is not this security's."""
    orders = [STOP, order("VEL-5", kind="LMT", qty=4, order_id=105, stop=None, limit="110"), HAND_LMT, HAND_STP,
              order("", side="SSHORT", qty=2, order_id=9, client_id=0), order("", side="BUY", kind="LMT", qty=3,
                                                                              order_id=10, client_id=0, stop=None,
                                                                              limit="99"),
              order("VEL-2", con_id=CON + 1)]
    assert legs(orders) == {"VEL-2": ("protective", 10), "VEL-5": ("exit", 4), "0/7": ("exit", 4),
                            "0/8": ("exit", 5), "0/9": ("exit", 2), "0/10": ("entry", 3)}
    found = working_orders(orders, security_id=SID, con_id=CON, intents=INTENTS)
    stop, exit_ = found[0], found[1]
    assert (stop.decision_id, stop.kind, stop.tif, stop.level, stop.side) == ("d1", Kind.STOP, TimeInForce.GTC, D("95"),
                                                                              Side.SELL)
    assert (exit_.kind, exit_.tif, exit_.limit) == (Kind.LIMIT, TimeInForce.DAY, D("110"))
    assert found[2].decision_id == "" and found[2].tif is TimeInForce.GTC  # a foreign order: no decision; it rests
    assert found[4].side is Side.SELL  # SSHORT, any side but BUY, sells (fail closed)


def test_only_one_unreplaced_stop_is_the_positions_and_a_second_seller_is_an_exit() -> None:
    """A replaced stop that still works (an ABANDONED stop that surfaces, ARCHITECTURE §5.1) is a second seller, so
    an exit; two orders that both claim the stop (IBKR accepts two orders with one ``orderRef``) are both exits; and
    a stop intent of another security is not this position's."""
    replaced = [*INTENTS, {"intent_id": "VEL-3", "decision_id": "d1", "security_id": SID, "con_id": CON,
                           "purpose": "PROTECTIVE", "side": "SELL", "type": "STP", "replaces": "VEL-2",
                           "order_id": 103, "client_id": 21}]
    assert legs([STOP, order("VEL-3", order_id=103)], replaced) == {"VEL-2": ("exit", 10), "VEL-3": ("protective", 10)}
    # each keeps IBKR's own keys as its id, so risk's view never holds two orders under one id
    assert legs([STOP, order("VEL-2", order_id=111)]) == {"21/101": ("exit", 10), "21/111": ("exit", 10)}
    other = [{**INTENTS[1], "security_id": "NASDAQ:AAA"}]
    assert legs([STOP], other) == {"VEL-2": ("exit", 10)}
    assert legs([order("VEL-2", kind="LMT", stop=None, limit="95")]) == {"VEL-2": ("exit", 10)}  # not a STP at IBKR


def test_the_stop_is_matched_by_its_order_id_and_client_id_when_its_order_ref_is_lost() -> None:
    """ARCHITECTURE §5.1 rule 4's second key (V13-04: orderRef may not round-trip); an amend that records the stop's
    keys resolves to the stop; keys two orders' intents share match neither (fail closed)."""
    lost = order("", order_id=101, client_id=21)
    assert legs([lost]) == {"VEL-2": ("protective", 10)}
    amend = {"intent_id": "VEL-4", "decision_id": "d1", "security_id": SID, "purpose": "PROTECTIVE", "side": "SELL",
             "type": "STP", "amends": "VEL-2", "order_id": 101, "client_id": 21}
    assert legs([lost], [*INTENTS, amend]) == {"VEL-2": ("protective", 10)}
    clash = {**INTENTS[2], "intent_id": "VEL-6", "order_id": 101}
    assert legs([lost], [*INTENTS, clash]) == {"21/101": ("exit", 10)}


def test_working_orders_refuses_what_it_cannot_read() -> None:
    with pytest.raises(ValueError, match="BrokerOrder"):
        working_orders([{"order_ref": "VEL-2"}], security_id=SID, con_id=CON, intents=INTENTS)  # type: ignore[list-item]
    with pytest.raises(ValueError, match="one security id and its con_id"):
        working_orders([STOP], security_id=SID, con_id=0, intents=INTENTS)


def _exposure(held: int, orders: list[BrokerOrder]) -> Any:
    return flat(holdings={SID: held}, working={SID: working_orders(orders, security_id=SID, con_id=CON,
                                                                    intents=INTENTS)})


def test_review_counts_a_hand_placed_sell_and_never_the_positions_stop(tmp_path: Path) -> None:
    """N3 through the risk engine: the stop is left out of review's count on purpose (execution resizes it first), but
    a hand-placed sell is a seller like any exit: an EXIT beside it is a second seller (DUPLICATE_ORDER) and, with
    it, may sell short (SHORT_SALE)."""
    alone = risk(tmp_path, exposure=Fixed(_exposure(10, [STOP])))
    assert type(alone.review(sell(qty=10))) is Approval  # the stop rests: confirm and the executor deal with it
    beside = risk(tmp_path, exposure=Fixed(_exposure(10, [STOP, HAND_LMT])))
    assert codes(beside.review(sell(qty=10))) == {"SHORT_SALE", "DUPLICATE_ORDER"}
    assert codes(beside.review(sell(qty=6))) == {"DUPLICATE_ORDER"}


def _stop(qty: int) -> WorkingOrder:
    return WorkingOrder("VEL-2", "d1", SID, "protective", Side.SELL, Kind.STOP, qty, None, D("95"), None,
                        TimeInForce.GTC)


def test_confirm_refuses_an_exit_while_a_full_size_stop_still_rests() -> None:
    """N3, second half: the stop, the other sells and the exit never sell more than is held. A TRIM goes once the
    stop is amended down by its size (Invariant S c); a full exit in the stop's OCA group goes beside it (b), and only
    as the one other seller, for at most the shares held."""
    full = flat(holdings={SID: 10}, working={SID: (_stop(10),)})
    assert [r.code for r in exit_vetoes(full, SID, 10)] == ["STOP_RESTS"]  # a full exit outside the group
    assert [r.code for r in exit_vetoes(full, SID, 3)] == ["STOP_RESTS"]  # a TRIM before the stop's amend down
    assert exit_vetoes(flat(holdings={SID: 10}, working={SID: (_stop(7),)}), SID, 3) == []  # after it
    assert exit_vetoes(full, SID, 10, joins_stop_group=True) == []  # Invariant S (b): IBKR lets one of them sell
    assert [r.code for r in exit_vetoes(full, SID, 11, joins_stop_group=True)] == ["STOP_RESTS"]  # more than held
    hand = flat(holdings={SID: 10}, working={SID: working_orders([STOP, HAND_LMT], security_id=SID, con_id=CON,
                                                                   intents=INTENTS)})
    assert [r.code for r in exit_vetoes(hand, SID, 6, joins_stop_group=True)] == ["STOP_RESTS"]  # a third seller
    assert exit_vetoes(flat(holdings={SID: 10}), SID, 10) == []  # no stop rests: review's SHORT_SALE counts the rest
    with pytest.raises(ValueError, match="whole shares"):
        exit_vetoes(full, SID, -1)


@pytest.mark.parametrize("given, quantity", [
    (dict(held_used=0, protected=0), 0),  # flat: no stop
    (dict(held_used=100, protected=100), 100),  # the shares held
    (dict(held_used=100, protected=100, trim=20), 80),  # a working TRIM (Invariant S c)
    (dict(held_used=100, protected=100, unmatched=30), 70),  # a hand-placed sell: subtracted (R11)
    (dict(held_used=200, protected=100, unmatched=100), 100),  # Juno's case 7: 200 held, 100 expected, manual 100
    (dict(held_used=100, protected=60), 60),  # an unexplained rise: never a stop for shares Velocity never sells
    (dict(held_used=10, protected=10, trim=10, unmatched=5), 0),  # nothing left: no stop
])
def test_a_stop_is_sized_to_the_shares_held_and_0_when_flat(given: dict[str, int], quantity: int) -> None:
    """R4-3 (risk.confirm sizes an amend, a re-place and a first stop sent on its own to the shares held, 0 when
    flat): Invariant S (a), max(0, min(protected − TRIM, held_used − TRIM − unmatched))."""
    assert stop_quantity(**given) == quantity


@pytest.mark.parametrize("bad", [dict(held_used=-5, protected=0), dict(held_used=True, protected=1),
                                 dict(held_used=D("10"), protected=10), dict(held_used=10, protected=10, trim=-1)])
def test_a_stop_size_from_values_that_are_not_whole_shares_raises(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="whole shares"):
        stop_quantity(**bad)


def test_no_order_is_the_positions_stop_and_the_exit_check_still_holds() -> None:
    """Self-review: when no working order is the position's stop (two orders claim it, or a TRAIL Velocity never
    sends), every sell is an exit, and confirm still refuses an exit that, with them, would sell more than is held."""
    two = flat(holdings={SID: 10}, working={SID: working_orders([STOP, order("VEL-2", order_id=111)], security_id=SID,
                                                                  con_id=CON, intents=INTENTS)})
    assert [r.code for r in exit_vetoes(two, SID, 1)] == ["SHORT_SALE"]
    trail = [{**INTENTS[1], "type": "TRAIL"}]
    working = working_orders([order("VEL-2", kind="TRAIL", stop=None)], security_id=SID, con_id=CON, intents=trail)
    assert [w.leg for w in working] == ["exit"]
    assert [r.code for r in exit_vetoes(flat(holdings={SID: 10}, working={SID: working}), SID, 10,
                                        joins_stop_group=True)] == ["SHORT_SALE"]


def test_a_velocity_orders_time_in_force_is_the_one_it_was_sent_with() -> None:
    """DATA_CONTRACTS §4: every rule on an order's time in force reads ``sent_tif``: a MOO leg named DAY is sent OPG,
    and ends after its auction (DAY here); a GTC stop rests."""
    moo = [{**INTENTS[2], "type": "MOO", "tif": "GTC", "sent_tif": "OPG"}]
    found = working_orders([order("VEL-5", kind="MKT", qty=4, order_id=105, stop=None)], security_id=SID, con_id=CON,
                           intents=moo)
    assert (found[0].kind, found[0].tif) == (Kind.MARKET_ON_OPEN, TimeInForce.DAY)
