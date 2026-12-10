"""S13-P07 task 3: ``risk.confirm``, the send-time risk check (ARCHITECTURE §3.1 check 2; DATA_CONTRACTS §3 stage
``CONFIRM``; ADR-016 rule 3, ADR-018 rules 3 and 4; Juno's S11-P07 review round 4, R4-3, R4-4; Juno's S12-P02 review
N3).

An approval from T's close is not enough at T+1: risk reads the halt state, its exposure and the account again, may
shrink or veto, never enlarges, and records a ``CONFIRM`` review before it answers. A stop sent on its own is sized to
Invariant S (a) from the send's open-orders read, in the always-allowed form: no halt and no veto of its decision
blocks it. Fakes and a temporary ledger only: nothing connects to anything, nothing is sent.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from test_risk_engine import (AAA, BBB, CAL, DAY, LIVE_ACCOUNT, LIVE_LIMITS, PAPER_ACCOUNT, PAPER_LIMITS, SESSIONS,
                              WHY, Account, buy, clock_at, codes, flat, last_review, risk, sell)
from velocity.broker.types import DelayedPrice
from velocity.engine.clock import Event, Phase
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.ledger import AppendLog, LedgerRefused
from velocity.ledger.reads import READ_KIND
from velocity.orchestrator import Action, Leg, Proposal, WorkingOrder
from velocity.risk import engine as engine_module
from velocity.risk.approval import Approval, Vetoed, verify
from velocity.risk.halts import Policy
from velocity.risk.limits import Limits
from velocity.risk.sources import Exposure
from velocity.risk.stop_price import References

UTC = dt.timezone.utc
CLOSE = CAL.close_utc(DAY)
AAA_CON = 2  # test_risk_engine.US numbers the contracts from 1: LHX 1, AAA 2
NEXT = SESSIONS[SESSIONS.index(DAY) + 1]


class Swap:
    """An exposure source whose answer a test changes between the close's review and the send (or makes raise)."""

    def __init__(self, exposure: Exposure | Exception) -> None:
        self.value = exposure

    def exposure(self) -> Exposure:
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class Prices:
    """IBKR's delayed last trades by con_id, as the reader gives them (``BrokerReader.delayed_price``); none by default,
    so after a close rule P's reference is the session's close on risk's own bars (S13-P07 task 6)."""

    def __init__(self, prices: dict[int, DelayedPrice | Exception] | None = None) -> None:
        self.prices = prices or {}
        self.asked: list[int] = []

    def delayed_price(self, con_id: int) -> DelayedPrice | None:
        self.asked.append(con_id)
        found = self.prices.get(con_id)
        if isinstance(found, Exception):
            raise found
        return found


def paper(tmp_path: Path, exposure: Exposure, **kw: Any) -> tuple[Any, Swap, AppendLog]:
    source = Swap(exposure)
    log = AppendLog.open(tmp_path / "paper.jsonl")
    kw.setdefault("references", References(Prices(), CAL))
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), exposure=source, ledger=log,
             **kw)
    return r, source, log


def stop_leg(qty: int, stop: str = "19") -> WorkingOrder:
    return WorkingOrder("VEL-2", "d-buy", AAA, "protective", Side.SELL, Kind.STOP, qty, None, D(stop), None,
                        TimeInForce.GTC, D(stop))


def hand_sell(qty: int) -> WorkingOrder:
    return WorkingOrder("perm/9001", "", AAA, "exit", Side.SELL, Kind.LIMIT, qty, D("25"), None, None,
                        TimeInForce.GTC)


def checks(r: Any) -> dict[str, dict[str, Any]]:
    return {c["check"]: c for c in last_review(r)["checks"]}


def alerts(r: Any) -> list[str]:
    return [a.alert_id for a in r.alerts.all()]


# --------------------------------------------------------------------------------------------------- the entry


def test_an_entry_is_confirmed_unchanged_and_recorded_as_a_confirm(tmp_path: Path) -> None:
    r, _, _ = paper(tmp_path, flat("300000"))
    approval = r.review(buy(AAA, qty=5, limit="20", stop="19", decision="d-buy"))
    assert type(approval) is Approval
    confirmed = r.confirm(approval, send="ENTRY")
    assert type(confirmed) is Approval and verify(confirmed) is confirmed and confirmed.verdict == "APPROVED"
    assert confirmed.legs == approval.legs and confirmed.approval_id != approval.approval_id
    assert (confirmed.valid_for_session, confirmed.mode, confirmed.decision_id) == (DAY, "PAPER", "d-buy")
    rec = last_review(r)
    assert (rec["stage"], rec["verdict"], rec["confirms"], rec["send"], rec["approval_id"]) == \
        ("CONFIRM", "APPROVED", approval.approval_id, "ENTRY", confirmed.approval_id)
    assert rec["exposure_session"] == DAY.isoformat() and rec["halt_state"]["session"] == DAY.isoformat()
    assert [(g["leg"], g["proposed"], g["approved"]) for g in rec["legs"]] == [("entry", 5, 5), ("protective", 5, 5)]
    assert {"settled_cash", "max_position_usd", "planned_loss_per_trade_usd"} <= set(checks(r))


def test_an_approval_named_by_its_id_is_read_from_the_ledger(tmp_path: Path) -> None:
    """After a restart the approval value is gone; the ledger's record is what is confirmed (DATA_CONTRACTS §3)."""
    r, _, _ = paper(tmp_path, flat("300000"))
    approval = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    confirmed = r.confirm(approval.approval_id, send="ENTRY")
    assert type(confirmed) is Approval and confirmed.legs == approval.legs  # type: ignore[union-attr]


def test_ibkr_settled_cash_below_risks_own_count_shrinks_the_entry_and_its_stop(tmp_path: Path) -> None:
    """ADR-007 rule 2's cross-check: the smaller wins. 2 shares at $20 take 41.04 with costs; 3 take 61.06 > 60."""
    r, source, _ = paper(tmp_path, flat("300000"))
    approval = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    source.value = dataclasses.replace(flat("300000"), settled_cash=D("60"))
    confirmed = r.confirm(approval, send="ENTRY")
    assert type(confirmed) is Approval and confirmed.verdict == "SHRUNK"
    assert [g.quantity for g in confirmed.legs] == [2, 2] and codes(confirmed) == {"SETTLED_CASH"}
    cash = checks(r)["settled_cash"]
    assert (cash["ibkr_settled"], cash["limit"], cash["allows"]) == ("60", "60", 2)


def test_risk_never_enlarges_what_it_approved(tmp_path: Path) -> None:
    """Shrunk to 2 at the close by the cash then; the send finds more cash, and still sends 2."""
    r, source, _ = paper(tmp_path, dataclasses.replace(flat("300000"), settled_cash=D("60")))
    approval = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    assert [g.quantity for g in approval.legs] == [2, 2]  # type: ignore[union-attr]
    source.value = flat("300000")
    confirmed = r.confirm(approval, send="ENTRY")
    assert type(confirmed) is Approval and confirmed.verdict == "APPROVED" and [g.quantity for g in confirmed.legs] == [2, 2]


def test_a_halt_tripped_after_the_close_vetoes_the_entry_at_send_time(tmp_path: Path) -> None:
    r, _, log = paper(tmp_path, flat("300000"))
    approval = r.review(buy(AAA, qty=5, limit="20", stop="19", decision="d-buy"))
    r.halts.kill(Policy.STOP_ENTRIES, words="stop everything", at=CLOSE + dt.timedelta(minutes=5))
    vetoed = r.confirm(approval, send="ENTRY")
    assert type(vetoed) is Vetoed and codes(vetoed) == {"HALT_OPERATOR_KILL"}
    rec = last_review(r)
    assert (rec["stage"], rec["verdict"], rec["approval_id"]) == ("CONFIRM", "VETOED", None)
    assert [h["trigger"] for h in rec["halt_state"]["halts"]] == ["OPERATOR_KILL"]
    assert log.approval(approval.approval_id) is None  # a veto is final for the decision's entry (R3-1)  # type: ignore[union-attr]
    again = r.confirm(approval, send="ENTRY")  # the newest approval is still the REVIEW's: revoked now
    assert type(again) is Vetoed and "APPROVAL_REVOKED" in codes(again)


def test_a_halt_state_that_cannot_be_read_vetoes_the_entry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    r, _, _ = paper(tmp_path, flat("300000"))
    approval = r.review(buy(AAA, qty=5, limit="20", stop="19"))

    def broken(session: dt.date) -> Any:
        raise OSError("the halt file is gone")

    monkeypatch.setattr(r.halts, "state", broken)
    vetoed = r.confirm(approval, send="ENTRY")
    assert type(vetoed) is Vetoed and codes(vetoed) == {"HALT_STATE_UNREADABLE"}
    assert last_review(r)["halt_state"] is None


def test_an_exposure_that_cannot_be_read_now_vetoes_the_send(tmp_path: Path) -> None:
    r, source, _ = paper(tmp_path, flat("300000"))
    approval = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    source.value = ConnectionError("no link")
    assert codes(r.confirm(approval, send="ENTRY")) == {"EXPOSURE_UNREADABLE"}


def test_an_approval_from_an_earlier_session_backs_no_entry(tmp_path: Path) -> None:
    clock = clock_at(DAY)
    r, source, _ = paper(tmp_path, flat("300000"), clock=clock)
    approval = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    clock.advance(Event(CAL.close_utc(NEXT), Phase.CLOSE, NEXT))
    source.value = flat("300000", day=NEXT)
    vetoed = r.confirm(approval, send="ENTRY")
    assert type(vetoed) is Vetoed and "APPROVAL_STALE" in codes(vetoed)


def test_an_entry_or_exit_is_confirmed_from_its_decisions_newest_approval_only(tmp_path: Path) -> None:
    """A second confirm of the REVIEW's approval after a CONFIRM shrank it could enlarge the send: it raises and
    records nothing."""
    r, source, log = paper(tmp_path, dataclasses.replace(flat("300000"), settled_cash=D("100000")))
    approval = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    source.value = dataclasses.replace(flat("300000"), settled_cash=D("60"))
    shrunk = r.confirm(approval, send="ENTRY")
    assert [g.quantity for g in shrunk.legs] == [2, 2]  # type: ignore[union-attr]
    before = len(list(log.records()))
    source.value = flat("300000")
    with pytest.raises(ValueError, match="is not decision .* newest"):
        r.confirm(approval, send="ENTRY")
    assert len(list(log.records())) == before
    again = r.confirm(shrunk, send="ENTRY")  # type: ignore[arg-type]
    assert [g.quantity for g in again.legs] == [2, 2]  # type: ignore[union-attr]


def test_what_risk_did_not_issue_or_record_is_refused(tmp_path: Path) -> None:
    r, _, log = paper(tmp_path, flat("300000"))
    approval = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    with pytest.raises(LookupError, match="not recorded once"):
        r.confirm("RISK-nothing-1", send="ENTRY")
    other, _, _ = paper(tmp_path / "other", flat("300000"))
    elsewhere = other.review(buy(AAA, qty=5, limit="20", stop="19"))
    with pytest.raises(LookupError, match="not recorded once"):
        r.confirm(elsewhere, send="ENTRY")
    forged = object.__new__(Approval)
    with pytest.raises(TypeError):
        r.confirm(forged, send="ENTRY")
    with pytest.raises(ValueError, match="no exit"):
        r.confirm(approval, send="EXIT")
    with pytest.raises(ValueError, match="belong to a stop"):
        r.confirm(approval, send="ENTRY", read_id="R1")
    assert [rec["stage"] for rec in log.records("risk_review")] == ["REVIEW"]


def test_in_live_the_d18_test_cap_binds_from_its_code_constants(tmp_path: Path) -> None:
    """A settings path that skipped the loader and the engine's own check (simulated by swapping the limits after
    start) still cannot send past D18: $300 in all. 5 shares of BBB held ($250) leave $50: 2 shares at $20."""
    source = Swap(flat("100000"))
    r = risk(tmp_path, mode="LIVE", limits=LIVE_LIMITS, account=Account(LIVE_ACCOUNT), allow_list=(LIVE_ACCOUNT,),
             exposure=source)
    approval = r.review(buy(AAA, qty=5, limit="20", stop="19.50"))
    assert type(approval) is Approval and [g.quantity for g in approval.legs] == [5, 5]
    r._limits = Limits(D("100000"), D("10000"), D("0.10"), D("500"), D("2000"), D("10000"), 8)  # loosened, unchecked
    source.value = flat("100000", holdings={BBB: 5})
    confirmed = r.confirm(approval, send="ENTRY")
    assert type(confirmed) is Approval and [g.quantity for g in confirmed.legs] == [2, 2]
    assert codes(confirmed) == {"D18_TEST_CAP"}
    cap = checks(r)["d18_test_cap"]
    assert (D(cap["total_limit"]), D(cap["position_limit"]), D(cap["invested"]), cap["allows"]) == (300, 150, 250, 2)
    source.value = flat("100000", holdings={BBB: 6})  # $300 held: nothing left under D18
    assert codes(r.confirm(confirmed, send="ENTRY")) == {"D18_TEST_CAP"}


# --------------------------------------------------------------------------------------------------- the exit


def test_an_exit_is_refused_while_a_full_size_stop_still_rests(tmp_path: Path) -> None:
    """N3: review does not count the position's stop (execution resizes it first); the send-time check does."""
    held = flat("300000", holdings={AAA: 10}, working={AAA: (stop_leg(10),)})
    r, source, _ = paper(tmp_path, held)
    approval = r.review(sell(AAA, qty=10, decision="d-exit"))
    assert type(approval) is Approval
    vetoed = r.confirm(approval, send="EXIT")
    assert type(vetoed) is Vetoed and codes(vetoed) == {"STOP_RESTS"}
    assert "exit-confirm-vetoed:d-exit" in alerts(r)


def test_a_full_exit_in_the_stops_oca_group_goes_beside_it(tmp_path: Path) -> None:
    """Invariant S (b): IBKR lets only one of the two sell (the executor's word, joins_stop_group)."""
    r, _, _ = paper(tmp_path, flat("300000", holdings={AAA: 10}, working={AAA: (stop_leg(10),)}))
    approval = r.review(sell(AAA, qty=10))
    confirmed = r.confirm(approval, send="EXIT", joins_stop_group=True)
    assert type(confirmed) is Approval and [g.quantity for g in confirmed.legs] == [10]


def test_a_trim_goes_once_the_stop_is_amended_down_by_its_size(tmp_path: Path) -> None:
    r, source, _ = paper(tmp_path, flat("300000", holdings={AAA: 10}, working={AAA: (stop_leg(10),)}))
    trim = Proposal("d-trim", DAY, AAA, Action.TRIM, WHY, legs=(Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 4),))
    approval = r.review(trim)
    assert codes(r.confirm(approval, send="EXIT")) == {"STOP_RESTS"}
    r2, source2, _ = paper(tmp_path / "amended", flat("300000", holdings={AAA: 10}, working={AAA: (stop_leg(6),)}))
    confirmed = r2.confirm(r2.review(trim), send="EXIT")
    assert type(confirmed) is Approval and [g.quantity for g in confirmed.legs] == [4]


def test_a_hand_placed_sell_holds_an_exit_back_at_send_time(tmp_path: Path) -> None:
    """N3: a sell Velocity did not place is an exit leg: the exit waits (it would stack on it, or sell short)."""
    r, source, _ = paper(tmp_path, flat("300000", holdings={AAA: 10}))
    approval = r.review(sell(AAA, qty=10))
    source.value = flat("300000", holdings={AAA: 10}, working={AAA: (hand_sell(5),)})
    vetoed = r.confirm(approval, send="EXIT")
    assert type(vetoed) is Vetoed and codes(vetoed) == {"SHORT_SALE", "DUPLICATE_ORDER"}


def test_no_halt_blocks_an_exit_at_send_time(tmp_path: Path) -> None:
    r, _, _ = paper(tmp_path, flat("300000", holdings={AAA: 10}))
    approval = r.review(sell(AAA, qty=10))
    r.halts.kill(Policy.STOP_ENTRIES, words="stop entries", at=CLOSE + dt.timedelta(minutes=5))
    assert type(r.confirm(approval, send="EXIT")) is Approval


# --------------------------------------------------------------------------------------------------- a stop alone


def a_read(read_id: str = "R1", *, held: int = 10, protected: int | None = None, orders: tuple = (),
           unmatched: int = 0, at: dt.datetime | None = None, states: list[str] | None = None,
           con_id: int = AAA_CON) -> dict[str, Any]:
    """An open_orders_read for AAA taken just after the close (DATA_CONTRACTS §4; velocity.ledger.reads)."""
    at = at or CLOSE + dt.timedelta(minutes=1)
    second = dt.timedelta(seconds=1)
    return {"schema": "velocity.open_orders_read.v1", "read_id": read_id, "mode": "PAPER", "security_id": AAA,
            "con_id": con_id, "orders_as_of": at, "positions_as_of": at + second,
            "completed_as_of": at + 2 * second, "executions_as_of": at + 2 * second,
            "link": {"states": states or ["CONNECTED"] * 8, "last_reconnect_at": at - dt.timedelta(hours=1)},
            "settle": {"seconds": 120, "start": at - dt.timedelta(hours=1), "passed": True},
            "orders": list(orders), "completed": [], "pending": [], "ended": [], "executions": [],
            "unmatched_sell_open": unmatched, "position": {"held": held},
            "agreement": {"result": "AGREES", "residual": 0, "held_used": held},
            "sizing": {"expected": held, "protected": held if protected is None else protected},
            "created_at": at + 3 * second}


def row(ref: str, remaining: int, *, intent_id: str | None = None, side: str = "SELL") -> dict[str, Any]:
    return {"order_ref": ref, "order_id": 77, "client_id": 0, "perm_id": 9001, "side": side, "remaining": remaining,
            "intent_id": intent_id}


def bought(tmp_path: Path, **kw: Any) -> tuple[Any, Approval, AppendLog]:
    """A PAPER risk engine that approved a BUY of 10 AAA at the close (the position's BUY approval)."""
    r, _, log = paper(tmp_path, flat("300000"), **kw)
    approval = r.review(buy(AAA, qty=10, limit="20", stop="19", decision="d-buy", con_id=AAA_CON))
    assert type(approval) is Approval
    return r, approval, log


def test_a_stop_alone_is_sized_to_the_shares_held_from_the_sends_read(tmp_path: Path) -> None:
    """R4-3: an amend, a re-place or a first stop sent on its own is sized to Invariant S (a): 6 held, 6 protected."""
    r, approval, log = bought(tmp_path)
    log.append(READ_KIND, a_read(held=6), now=CLOSE + dt.timedelta(minutes=1))
    confirmed = r.confirm(approval, send="STOP", read_id="R1", stop=D("19.25"))
    assert type(confirmed) is Approval and confirmed.verdict == "APPROVED"
    (leg,) = confirmed.legs
    assert (leg.leg, leg.side, leg.kind, leg.quantity, leg.stop, leg.tif) == \
        ("protective", Side.SELL, Kind.STOP, 6, D("19.25"), TimeInForce.GTC)
    rec = last_review(r)
    assert (rec["send"], rec["read_id"], rec["stage"], rec["exposure_session"], rec["halt_state"]) == \
        ("STOP", "R1", "CONFIRM", DAY.isoformat(), None)  # the exposure shows no stop working beside it (S13-P07)
    assert checks(r)["invariant_s"] == {"check": "invariant_s", "read_id": "R1", "held_used": 6, "protected": 6,
                                        "trim": 0, "unmatched": 0, "allows": 6}


def test_flat_gives_no_stop(tmp_path: Path) -> None:
    """R4-3: 0 when flat, a veto, so an approved 0 never backs a stop; no alert: nothing is unprotected."""
    r, approval, log = bought(tmp_path)
    log.append(READ_KIND, a_read(held=0), now=CLOSE + dt.timedelta(minutes=1))
    vetoed = r.confirm(approval, send="STOP", read_id="R1", stop=D("19"))
    assert type(vetoed) is Vetoed and codes(vetoed) == {"STOP_FLAT"}
    assert not [a for a in alerts(r) if a.startswith("stop-confirm-vetoed")]


def test_sells_velocity_cannot_match_and_a_trim_come_off_the_stop(tmp_path: Path) -> None:
    """Invariant S (a): min(protected − TRIM, held − TRIM − unmatched): 10 held, a hand-placed sell of 2 open, a TRIM
    of 3 made room for: 5."""
    r, approval, log = bought(tmp_path)
    log.append(READ_KIND, a_read(orders=(row("", 2),)), now=CLOSE + dt.timedelta(minutes=1))
    confirmed = r.confirm(approval, send="STOP", read_id="R1", stop=D("19"), trim=3)
    assert [g.quantity for g in confirmed.legs] == [5]  # type: ignore[union-attr]
    assert (checks(r)["invariant_s"]["unmatched"], checks(r)["invariant_s"]["trim"]) == (2, 3)


@pytest.mark.parametrize("read_id, change, why", [
    (None, {}, "NO_READ"),
    ("R1", {"at": CLOSE - dt.timedelta(minutes=1)}, "before this event"),
    ("R1", {"states": ["CONNECTED", "AWAITING_READ"]}, "not CONNECTED"),
    ("R1", {"con_id": 99}, "not this send's"),
])
def test_a_stop_without_a_fresh_read_of_its_own_is_vetoed_and_alerted(tmp_path: Path, read_id: str | None,
                                                                      change: dict[str, Any], why: str) -> None:
    """Park 9: every Velocity sell reads the account afresh; a read that fails, a link not CONNECTED, or a read of
    another moment or contract sends nothing, and the operator is told at once (the position may be unprotected)."""
    r, approval, log = bought(tmp_path)
    log.append(READ_KIND, a_read(**change), now=CLOSE + dt.timedelta(minutes=2))
    vetoed = r.confirm(approval, send="STOP", read_id=read_id, stop=D("19"))
    assert type(vetoed) is Vetoed and why in " ".join(f"{x.code} {x.text}" for x in vetoed.reasons)
    assert [a for a in alerts(r) if a.startswith("stop-confirm-vetoed:d-buy:")]


def test_a_read_backs_one_send_and_only_the_newest_read_counts(tmp_path: Path) -> None:
    r, approval, log = bought(tmp_path)
    log.append(READ_KIND, a_read("R1"), now=CLOSE + dt.timedelta(minutes=1))
    log.append(READ_KIND, a_read("R2", at=CLOSE + dt.timedelta(minutes=2)), now=CLOSE + dt.timedelta(minutes=2))
    vetoed = r.confirm(approval, send="STOP", read_id="R1", stop=D("19"))
    assert "not the newest read" in vetoed.reasons[0].text  # type: ignore[union-attr]
    assert type(r.confirm(approval, send="STOP", read_id="R2", stop=D("19"))) is Approval


def test_no_halt_and_no_veto_of_its_decision_blocks_a_stop(tmp_path: Path) -> None:
    """ADR-018 rule 4, §3.2: a veto is never final for protection. The entry's send is vetoed by a kill command after
    the close, which revokes the BUY's approvals; the position's stop is still confirmed from that approval, and the
    ledger takes the protective-only CONFIRM."""
    r, approval, log = bought(tmp_path)
    r.halts.kill(Policy.STOP_ENTRIES, words="stop", at=CLOSE + dt.timedelta(minutes=1))
    assert codes(r.confirm(approval, send="ENTRY")) == {"HALT_OPERATOR_KILL"}
    log.append(READ_KIND, a_read(at=CLOSE + dt.timedelta(minutes=2)), now=CLOSE + dt.timedelta(minutes=2))
    confirmed = r.confirm(approval, send="STOP", read_id="R1", stop=D("19"))
    assert type(confirmed) is Approval and [g.leg for g in confirmed.legs] == ["protective"]
    assert log.approval(confirmed.approval_id) is not None


def test_the_ledger_takes_a_re_place_backed_by_the_confirm_and_no_more(tmp_path: Path) -> None:
    """End to end with session 1's stop gate: the BUY's entry and stop under the REVIEW's approval; the stop is
    cancelled at IBKR (terminal); the re-place goes under the CONFIRM's fresh approval (R4-4: later than the stop's
    last event), for at most the shares it approved, naming its read."""
    r, approval, log = bought(tmp_path)
    at = CLOSE + dt.timedelta(minutes=1)
    log.append("decision", decision_record("d-buy"), now=at)
    entry = {"intent_id": "VEL-1", "approval_id": approval.approval_id, "decision_id": "d-buy", "leg": "entry",
             "purpose": "ENTRY", "security_id": AAA, "con_id": AAA_CON, "side": "BUY", "type": "LMT", "quantity": 10,
             "limit": D("20"), "mode": "PAPER", "order_id": 100, "client_id": 21}
    stop = {**entry, "intent_id": "VEL-2", "leg": "protective", "purpose": "PROTECTIVE", "side": "SELL", "type": "STP",
            "limit": None, "stop": D("19"), "order_id": 101}
    log.append("order_intent", entry, now=at)
    log.append("order_intent", stop, now=at)
    for state in ("SUBMISSION_PENDING", "ACKNOWLEDGED", "CANCELLED"):
        log.append("order_event", {"intent_id": "VEL-2", "state": state, "known_at": at}, now=at)
    log.append(READ_KIND, a_read(held=8, at=at + dt.timedelta(seconds=30)), now=at + dt.timedelta(seconds=40))
    confirmed = r.confirm(approval.approval_id, send="STOP", read_id="R1", stop=D("19"))
    assert [g.quantity for g in confirmed.legs] == [8]  # type: ignore[union-attr]
    replace = {**stop, "intent_id": "VEL-3", "approval_id": confirmed.approval_id, "replaces": "VEL-2",  # type: ignore[union-attr]
               "read_id": "R1", "order_id": 103, "quantity": 9}
    with pytest.raises(LedgerRefused, match="more than approval"):
        log.append("order_intent", replace, now=at + dt.timedelta(minutes=1))
    log.append("order_intent", {**replace, "quantity": 8}, now=at + dt.timedelta(minutes=1))
    used = r.confirm(approval.approval_id, send="STOP", read_id="R1", stop=D("19"))
    assert "already backs an intent" in used.reasons[0].text  # type: ignore[union-attr]


def decision_record(decision_id: str) -> dict[str, Any]:
    return {"decision_id": decision_id, "as_of": DAY, "security_id": AAA, "con_id": AAA_CON, "action": "BUY",
            "reasons": [{"code": "ENTRY", "text": "test"}], "inputs": {}, "mode": "PAPER", "engine_version": "0.1",
            "config_hash": "c" * 64, "research_engine_key": None, "feature_versions": {}, "feature_snapshot_ref": "f",
            "strategy_version": "control", "regime": None, "portfolio_state_ref": "p", "risk_state_ref": "r",
            "model_id": None, "model_version": None, "prediction": None, "calibration": None,
            # the decision's own entry: the ledger reads the whole decision on append (S14-P02, Juno's P3-1)
            "legs": [{"leg": "entry", "side": "BUY", "kind": "LMT", "quantity": 10, "limit": D("20"), "stop": None,
                      "trail": None, "tif": "DAY"}]}


def test_a_stop_is_confirmed_only_from_a_buys_approval_and_with_its_price(tmp_path: Path) -> None:
    r, approval, log = bought(tmp_path)
    with pytest.raises(ValueError, match="names its price"):
        r.confirm(approval, send="STOP", read_id="R1")
    exit_r, _, _ = paper(tmp_path / "exit", flat("300000", holdings={AAA: 10}))
    exit_approval = exit_r.review(sell(AAA, qty=10))
    with pytest.raises(ValueError, match="no BUY's approval"):
        exit_r.confirm(exit_approval, send="STOP", read_id="R1", stop=D("19"))


def test_the_read_kind_is_the_ledgers() -> None:
    assert engine_module.READ_KIND == READ_KIND


# --------------------------------------------------------------------------------------------------- review fixes


def test_new_entries_blocked_by_the_settings_veto_the_entry_at_send_time(tmp_path: Path) -> None:
    """A process restarted without a safety secret (ADR-002 rule 7) confirms no entry its predecessor approved; its
    stops still go."""
    r, approval, log = bought(tmp_path)
    blocked = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT),
                   exposure=Swap(flat("300000")), ledger=log, entries_allowed=False,
                   references=References(Prices(), CAL))
    assert codes(blocked.confirm(approval.approval_id, send="ENTRY")) == {"ENTRIES_BLOCKED"}
    log.append(READ_KIND, a_read(), now=CLOSE + dt.timedelta(minutes=1))
    assert type(blocked.confirm(approval.approval_id, send="STOP", read_id="R1", stop=D("19"))) is Approval


def test_a_stops_own_confirm_is_no_newer_approval_of_the_entry(tmp_path: Path) -> None:
    """A first stop sent on its own (a crash between the entry and its child) does not stand in the way of the
    entry's confirm: the newest approval of an entry or an exit skips a stop's CONFIRM."""
    r, approval, log = bought(tmp_path)
    log.append(READ_KIND, a_read(), now=CLOSE + dt.timedelta(minutes=1))
    assert type(r.confirm(approval, send="STOP", read_id="R1", stop=D("19"))) is Approval
    confirmed = r.confirm(approval, send="ENTRY")
    assert type(confirmed) is Approval and [g.quantity for g in confirmed.legs] == [10, 10]


def test_a_restart_counts_a_confirmed_and_sent_approval_once(tmp_path: Path) -> None:
    """S13-P14's report of a recorded close (``velocity.engine.resume.recorded_close``): the CONFIRM is no second
    approval of the close; its intent counts for the REVIEW's approval, which is then intended, not unsent."""
    from velocity.engine.resume import recorded_close

    r, _, log = paper(tmp_path, flat("300000"))
    log.append("decision", decision_record("d-buy"), now=CLOSE)
    approval = r.review(buy(AAA, qty=10, limit="20", stop="19", decision="d-buy", con_id=AAA_CON))
    confirmed = r.confirm(approval, send="ENTRY")
    log.append("order_intent", {"intent_id": "VEL-1", "approval_id": confirmed.approval_id, "decision_id": "d-buy",  # type: ignore[union-attr]
                                "leg": "entry", "purpose": "ENTRY", "security_id": AAA, "con_id": AAA_CON,
                                "side": "BUY", "type": "LMT", "quantity": 10, "limit": D("20"), "mode": "PAPER",
                                "order_id": 100, "client_id": 21}, now=CLOSE + dt.timedelta(minutes=1))
    close = recorded_close(log.records(), DAY)
    assert close is not None and close.unsent == ()
    assert [a.approval_id for a in close.intended] == [approval.approval_id]  # type: ignore[union-attr]
