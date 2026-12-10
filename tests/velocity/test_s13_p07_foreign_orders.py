"""S13-P07 F3: orders Velocity did not place (Juno's S12-P07 round 2, R2-P2-1; ADR-018 rules 3 and 5; design
``docs/designs/S13-P07_F2_F3_DESIGN_2026-12-09.md`` §3; Juno's acceptance F1-F10 in her round 1 review, and round 2).

- **Labels stay as built (N3).** The live reader gives the operator's BUY the role ``entry`` and the operator's sell
  the role ``exit``, with no decision. So a hand-placed BUY counts in the caps, the settled cash and the stacking
  check, and a hand-placed sell holds an exit (and FLATTEN's sale) back.
- **``Risk.cancels()`` never names an order with no Velocity decision**: the operator's own, or one of Velocity's own
  client id that the ledger cannot match (the writer would not refuse that one). It keeps it and tells the operator,
  urgent, once per order, security, side and halt. A kept BUY's alert says Velocity will not protect its shares.
  Under FLATTEN every sell with no decision is alerted, whatever its type (Juno's F3 review, P2-1).
- **A kept BUY that fills under FLATTEN is not sold** (Juno's F3 review, P2-2): a strict xfail until S13-P08 sizes
  FLATTEN's exit at send.

Every order risk sees here goes through the live path: the fake broker's book (``FakeAccount``), then
``LiveExposure``, then ``velocity.risk.sellers.working_orders``, then ``Risk``. No ``WorkingOrder`` or role is made by
hand; F8 reads the simulator's own. Every security reviewed for a BUY has 21 whole XNYS sessions of bars ending at the
decision session (design §3.5's build order: F2's spread window then never hides a cap assertion here).

Nothing connects to anything. No order is placed, changed or cancelled at any broker: the one cancel (F5, F9) goes to
the in-memory fake writer's book. All account ids are obvious fakes.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

import test_exit_plan_s11_p04 as plan
from test_halts_s12p05 import PaperDesk, Script, bars_of, bracket, full_exit, opening, sim_book
from test_risk_engine import (AAA, BBB, BIG, CAL, CCC, CLOSES, HASH, LIVE_ACCOUNT, LIVE_LIMITS, LOADED,
                              PAPER_ACCOUNT, PAPER_LIMITS, SID, US, Account, Runs, buy, candidate, checked, clock_at,
                              codes, risk, sell)
from test_s13_p07_connection_lost import Desk
from test_s13_p07_live_exposure import AAA_CON, BBB_CON, MONDAY, NOW, Records, book, intent, live, order
from velocity.broker.fake import FakeAccount, FakeOrder, FakeReader, FakeWriter
from velocity.broker.types import Acknowledged, OrderType, Side
from velocity.data.bars import make_bar
from velocity.data.store import BarStore
from velocity.engine import clock as clock_module
from velocity.engine.clock import Event, Phase, RealClock, SimClock, timeline
from velocity.engine.fills import Kind, TimeInForce
from velocity.engine.fills import Side as Sell  # the engine's side (a Leg's), not the broker's
from velocity.engine.journal import CANCEL_KIND, from_ledger
from velocity.engine.live_exposure import LiveExposure
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SimExecutor, SimExposure, run
from velocity.engine.view import MarketView, ResearchView
from velocity.ledger import AppendLog
from velocity.orchestrator import Action, Leg, Proposal
from velocity.reporting.redact import account_numbers
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.engine import Risk
from velocity.risk.halts import HaltCancel, Policy, Trigger
from velocity.risk.sources import Exposure

UTC = dt.timezone.utc
HOUR = dt.timedelta(hours=1)
TUESDAY = CAL.next_session(MONDAY)
SID_CON, CCC_CON = 1, 4  # test_risk_engine's US contracts number SID, AAA, BBB and CCC 1 to 4 (AAA_CON 2, BBB_CON 3)
SECURITIES = {SID_CON: SID, AAA_CON: AAA, BBB_CON: BBB, CCC_CON: CCC}
WINDOW = CAL.sessions(dt.date(2026, 9, 1), MONDAY)[-21:]  # the 21 whole XNYS sessions ending at the decision session
RESEARCH_AT = dt.datetime(2026, 10, 9, 12, tzinfo=UTC)  # SI2601 runs fresh on MONDAY (14 days)
MISMATCH, KILL = Trigger.RECONCILIATION_MISMATCH, Trigger.OPERATOR_KILL
CODE = {"engine_version": "v0.9-paper", "config_hash": "c" * 64}

# the alert's fixed words (design §3.2 item 3; Juno's round 1, P2-3)
RULES = ("Velocity never cancels an order it did not place or cannot match (ADR-018 rules 3 and 5): cancel it in TWS "
         "if the halt should cover it")
KEPT_BUY = "if it fills, Velocity will not protect or sell those shares: cancel it in TWS, or place its stop there"


def kept_sell(security_id: str) -> str:
    return f"FLATTEN sells nothing in {security_id} while it works (one seller, ADR-018 rule 3)"


# Velocity's own orders, as the ledger records their intents (each with its decision) and IBKR shows them
STOP_AAA = intent("VEL-2", decision_id="d-aaa")  # AAA's protective stop: SELL STP 10 at 19, order id 101
ENTRY_BBB = intent("VEL-1", side="BUY", purpose="ENTRY", type_="LMT", qty=5, sid=BBB, con_id=BBB_CON, order_id=100,
                   decision_id="d-bbb")  # a working limit entry: BUY LMT 5 BBB at 25
EXIT_SID = intent("VEL-3", purpose="EXIT", type_="LMT", qty=10, sid=SID, con_id=SID_CON, order_id=102,
                  decision_id="d-sid")  # a resting limit exit: SELL LMT 10 SID at 110
INTENTS = (STOP_AAA, ENTRY_BBB, EXIT_SID)


def bars(sessions: list[dt.date] = WINDOW) -> BarStore:
    """Flat daily bars (open = high = low = close, at test_risk_engine's closes) for ``sessions`` (the 21 of
    ``WINDOW``), each known at its own close."""
    s = BarStore()
    for sid, close in CLOSES.items():
        s.add(make_bar(sid, sid.split(":")[1], d, close, close, close, close, 10**6, "test", CAL.close_utc(d))
              for d in sessions)
    return s


def hand(con_id: int, side: Side, type_: OrderType, qty: int, price: str, *, perm: int | None,
         client_id: int = 0, order_id: int = 0) -> FakeOrder:
    """An order placed by hand in TWS (client 0, no ``orderRef``); with ``client_id`` 21, one of Velocity's own that
    no intent records. ``perm`` None: IBKR gave it no ``permId``."""
    stop = D(price) if type_ is OrderType.STOP else None
    limit = D(price) if type_ is OrderType.LIMIT else None
    return FakeOrder("", order_id, client_id, perm, con_id, side, type_, qty, stop, limit)  # type: ignore[arg-type]


def desk() -> FakeAccount:
    """IBKR's book: Velocity holds 10 AAA under its protective stop (VEL-2) and 10 SID with a resting limit exit
    (VEL-3), and has a working limit entry of 5 BBB (VEL-1). The operator has placed in TWS a BUY LMT of 20 CCC at
    $10 (perm 9001) and a SELL LMT of 5 AAA at $25 (perm 9002)."""
    account = book(AAA=10)
    account.positions[SID_CON] = ("LHX", 10, D("100"))
    account.orders[1001] = order("VEL-2", 1001)
    account.orders[1002] = order("VEL-1", 1002, con_id=BBB_CON, side=Side.BUY, type_=OrderType.LIMIT, qty=5,
                                 order_id=100)
    account.orders[1003] = dataclasses.replace(order("VEL-3", 1003, con_id=SID_CON, type_=OrderType.LIMIT, qty=10,
                                                     order_id=102), limit=D("110"))
    account.orders[9001] = hand(CCC_CON, Side.BUY, OrderType.LIMIT, 20, "10", perm=9001)
    account.orders[9002] = hand(AAA_CON, Side.SELL, OrderType.LIMIT, 5, "25", perm=9002)
    return account


def source(account: FakeAccount, *intents: dict[str, Any], **kw: Any) -> LiveExposure:
    """Risk's live exposure source over ``account``, with the ledger's ``intents``."""
    return dataclasses.replace(live(account, Records(order_intent=list(intents))), securities=SECURITIES, **kw)


def connected(tmp_path: Path, exposure: Any, *, mode: str = "PAPER", clock: Any = None, store: BarStore | None = None,
              **kw: Any) -> Risk:
    """Risk in ``mode`` over ``exposure``, at MONDAY's close (or ``clock``), on ``bars()`` (or ``store``) with fresh
    SI2601 runs: PAPER inside requirements §7 on the fake paper account, LIVE at D18 on the allow-listed fake live
    account, DEV and BACKTEST with no account and no alert outbox."""
    clock = clock or clock_at(MONDAY)
    if mode == "LIVE":
        kw.update(limits=LIVE_LIMITS, account=Account(LIVE_ACCOUNT), allow_list=(LIVE_ACCOUNT,))
    elif mode == "PAPER":
        kw.update(limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT))
    research = ResearchView(Runs(*(candidate(s, known=RESEARCH_AT) for s in CLOSES)), clock)
    return risk(tmp_path, mode=mode, exposure=exposure, clock=clock, bars=store or bars(), research=research, **kw)


class Typed:
    """The fake reader, with IBKR's own type text for the orders named by ``permId`` (the fake's book holds only
    Velocity's four types), as Juno's F3 probe P9 wraps ``FakeReader.open_orders``. Every other read is the fake's."""

    def __init__(self, inner: FakeReader, types: dict[int, str]) -> None:
        self.inner, self.types = inner, types

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def open_orders(self) -> list[Any]:
        return [dataclasses.replace(o, order_type=self.types.get(o.broker_ref.perm_id, o.order_type))
                for o in self.inner.open_orders()]


def entry(sid: str, qty: int, limit: str, stop: str) -> Proposal:
    return buy(sid, qty, limit=limit, stop=stop, session=MONDAY)


def exit_of(sid: str, qty: int) -> Proposal:
    return dataclasses.replace(sell(sid, qty), session=MONDAY)


def kept(r: Risk) -> list[Any]:
    """The kept-order alerts in risk's outbox, oldest first."""
    return [a for a in r.alerts.all() if a.alert_id.startswith("kept-order:")]  # type: ignore[union-attr]


def named(r: Risk) -> list[tuple[str, str, str, str | None, list[Trigger]]]:
    return [(c.order_id, c.leg, c.security_id, c.decision_id, [h.trigger for h in c.halts]) for c in r.cancels()]


def before_close(day: dt.date = MONDAY) -> dt.datetime:
    return CAL.close_utc(day) - HOUR


def test_the_fixtures_give_each_security_21_whole_sessions_to_the_decision_session() -> None:
    """Design §3.5's build order: F2's spread window (21 XNYS sessions ending at T) is whole for every BUY here."""
    store = bars()
    assert len(WINDOW) == 21 and WINDOW[-1] == MONDAY
    for sid in CLOSES:
        assert [b.session for b in store.bars(sid, WINDOW[0], MONDAY, CAL.close_utc(MONDAY))] == list(WINDOW)


# --------------------------------------------------------------------------------------------------- F1: labels


def test_f1_the_live_reader_labels_the_operators_orders_by_side_with_no_decision() -> None:
    """The operator's BUY LMT (client 0, no orderRef) is an entry and the operator's SELL LMT in a held name an exit,
    both with no decision (N3); Velocity's matched orders carry their decisions."""
    account = desk()
    assert {(account.orders[p].client_id, account.orders[p].order_ref) for p in (9001, 9002)} == {(0, "")}
    e = source(account, *INTENTS).exposure()
    labels = {(o.security_id, o.order_id): (o.leg, o.decision_id) for orders in e.working.values() for o in orders}
    assert labels == {(CCC, "perm/9001"): ("entry", ""), (AAA, "perm/9002"): ("exit", ""),
                      (AAA, "VEL-2"): ("protective", "d-aaa"), (BBB, "VEL-1"): ("entry", "d-bbb"),
                      (SID, "VEL-3"): ("exit", "d-sid")}


# --------------------------------------------------------------------------------------------------- F2: caps and cash


def test_f2_the_operators_buy_counts_in_the_total_cap_live(tmp_path: Path) -> None:
    """Juno's probe, on the live path: LIVE at D18 ($300 in all). Beside the operator's 20 CCC at $10, a BUY of 4 BBB
    at $37.50 is cut to 2: $200 invested, and (300 - 200) / 37.50 = 2.67. Without the operator's BUY, 4 pass."""
    alone = connected(tmp_path, source(book()), mode="LIVE").review(entry(BBB, 4, "37.50", "37"))
    assert type(alone) is Approval and [g.quantity for g in alone.legs] == [4, 4]
    account = book()
    account.orders[9001] = hand(CCC_CON, Side.BUY, OrderType.LIMIT, 20, "10", perm=9001)
    r = connected(tmp_path, source(account), mode="LIVE")
    verdict = r.review(entry(BBB, 4, "37.50", "37"))
    assert type(verdict) is Approval and verdict.verdict == "SHRUNK" and [g.quantity for g in verdict.legs] == [2, 2]
    assert codes(verdict) == {"TOTAL_CAP"}
    total = checked(r)["total_capital_usd"]
    assert (D(total["invested"]), total["allows"]) == (D("200"), 2)


def test_f2_the_operators_buy_outlay_is_committed_in_the_settled_cash_paper(tmp_path: Path) -> None:
    """PAPER, with IBKR's settled cash ($1,000) binding: the operator's working BUY takes its outlay from it first,
    computed here by hand, and the BUY of BBB is cut to what is left."""
    account = book()
    account.cash, account.settled_cash = D("300000"), D("1000")
    account.orders[9001] = hand(CCC_CON, Side.BUY, OrderType.LIMIT, 20, "10", perm=9001)
    r = connected(tmp_path, source(account))
    verdict = r.review(entry(BBB, 100, "50", "48"))
    # 20 CCC at the operator's $10 limit, 10 bps of slippage (0.01 a share, above half a tick) and IBKR's $1.00
    # minimum commission (20 x 0.005 = 0.10 is under it); a buy pays no SEC fee or TAF, and the CAT fee (20 x
    # 0.000003) rounds to 0.00
    operators = D(20) * (D("10") + D("10") * D("10") / D("10000")) + D("1.00")
    assert operators == D("201.20")
    cash = checked(r)["settled_cash"]
    assert (D(cash["committed"]), D(cash["ibkr_settled"]), D(cash["limit"])) == (operators, D("1000"), D("798.80"))
    # 798.80 left: 15 BBB at 50.05 with one 1.00 commission take 751.75; 16 would take 801.80
    assert cash["allows"] == 15 and D(15) * D("50.05") + 1 <= D("798.80") < D(16) * D("50.05") + 1
    assert type(verdict) is Approval and [g.quantity for g in verdict.legs] == [15, 15]
    assert codes(verdict) == {"SETTLED_CASH"}


# --------------------------------------------------------------------------------------------------- F3: stacking


def test_f3_no_order_of_velocitys_is_stacked_on_the_operators(tmp_path: Path) -> None:
    """A BUY of CCC beside the operator's BUY of CCC is ``DUPLICATE_ORDER``; an exit of AAA beside the operator's
    sell is ``DUPLICATE_ORDER`` at review, and an exit approved before the operator's sell appeared is refused at
    ``confirm(EXIT)`` while the stop rests (``STOP_RESTS``, one seller)."""
    account = book(AAA=10)
    account.orders[1001] = order("VEL-2", 1001)
    account.orders[9001] = hand(CCC_CON, Side.BUY, OrderType.LIMIT, 20, "10", perm=9001)
    account.orders[9002] = hand(AAA_CON, Side.SELL, OrderType.LIMIT, 5, "25", perm=9002)
    r = connected(tmp_path, source(account, STOP_AAA))
    assert codes(r.review(entry(CCC, 5, "10", "9.50"))) == {"DUPLICATE_ORDER"}
    assert codes(r.review(exit_of(AAA, 5))) == {"DUPLICATE_ORDER"}  # 5 + the operator's 5: no short sale
    del account.orders[9002]  # an exit approved before the operator placed the sell
    before = connected(tmp_path, source(account, STOP_AAA))
    approval = before.review(exit_of(AAA, 10))
    assert type(approval) is Approval
    account.orders[9002] = hand(AAA_CON, Side.SELL, OrderType.LIMIT, 5, "25", perm=9002)
    vetoed = before.confirm(approval, send="EXIT")
    assert type(vetoed) is Vetoed and codes(vetoed) == {"STOP_RESTS", "DUPLICATE_ORDER"}
    assert "perm/9002 (exit LMT for 5)" in next(x.text for x in vetoed.reasons if x.code == "DUPLICATE_ORDER")


# --------------------------------------------------------------------------------------------------- F4, F6: cancels


def test_f4_cancels_names_only_orders_with_a_velocity_decision_and_never_a_stop(tmp_path: Path) -> None:
    """Under the reconciliation mismatch (CANCEL_PENDING_ENTRIES) risk names Velocity's working entry, not the
    operator's BUY; under the operator's FLATTEN also Velocity's limit exit in SID, and neither of the operator's
    orders. The protective stop is never named, and every cancel carries a decision id."""
    r = connected(tmp_path, source(desk(), *INTENTS))
    assert named(r) == []
    r.halts.trip(MISMATCH, text="FOREIGN_ORDER perm/9001", at=before_close())
    assert named(r) == [("VEL-1", "entry", BBB, "d-bbb", [MISMATCH])]
    r.halts.kill(Policy.FLATTEN, words="the operator: flatten everything", at=before_close())
    cancels = r.cancels()
    assert [(c.order_id, c.leg, c.security_id, c.decision_id, [h.trigger for h in c.halts]) for c in cancels] == [
        ("VEL-1", "entry", BBB, "d-bbb", [MISMATCH, KILL]), ("VEL-3", "exit", SID, "d-sid", [KILL])]
    assert all(type(c) is HaltCancel and isinstance(c.decision_id, str) and c.decision_id.strip() for c in cancels)
    assert not {"VEL-2", "perm/9001", "perm/9002"} & {c.order_id for c in cancels}


def test_f6_each_kept_order_is_alerted_once_per_halt_and_says_what_to_do(tmp_path: Path) -> None:
    """One urgent alert per kept order and halt: it names the order's key, security, side, type, quantity and price,
    the halt's trigger, policy and id, and the ADR-018 rules 3 and 5 action. A kept BUY's alert says its shares get no
    Velocity stop; a kept sell's, under FLATTEN, that FLATTEN sells nothing beside it. A second call adds none; a new
    halt adds one per order. No account id is in any text."""
    account = desk()
    r = connected(tmp_path, source(account, *INTENTS))
    mismatch = r.halts.trip(MISMATCH, text="FOREIGN_ORDER perm/9001", at=before_close())
    r.cancels()
    (buy_alert,) = kept(r)
    assert buy_alert.alert_id == f"kept-order:perm/9001:{CCC}:BUY:{mismatch.halt_id}" and buy_alert.urgent
    for words in ("perm/9001", f"BUY LMT 20 {CCC} at limit 10", "RECONCILIATION_MISMATCH", "CANCEL_PENDING_ENTRIES",
                  mismatch.halt_id, RULES, KEPT_BUY):
        assert words in buy_alert.text, words
    assert "FLATTEN sells nothing" not in buy_alert.text
    r.cancels()  # the next event's call
    assert len(kept(r)) == 1
    flatten = r.halts.kill(Policy.FLATTEN, words="the operator: flatten everything", at=before_close())
    r.cancels()
    alerts = {a.alert_id: a for a in kept(r)}
    assert sorted(alerts) == sorted([buy_alert.alert_id, f"kept-order:perm/9001:{CCC}:BUY:{flatten.halt_id}",
                                     f"kept-order:perm/9002:{AAA}:SELL:{flatten.halt_id}"])
    sold = alerts[f"kept-order:perm/9002:{AAA}:SELL:{flatten.halt_id}"]
    assert sold.urgent
    for words in ("perm/9002", f"SELL LMT 5 {AAA} at limit 25", "OPERATOR_KILL", "FLATTEN", flatten.halt_id, RULES,
                  kept_sell(AAA)):
        assert words in sold.text, words
    assert KEPT_BUY not in sold.text
    assert KEPT_BUY in alerts[f"kept-order:perm/9001:{CCC}:BUY:{flatten.halt_id}"].text
    r.cancels()
    assert len(kept(r)) == 3
    for a in kept(r):
        assert account_numbers(a.text) == [] and account.account_id not in a.text and PAPER_ACCOUNT not in a.text


def test_f6_two_kept_orders_without_a_perm_id_get_their_own_alerts(tmp_path: Path) -> None:
    """Juno's round 1, P3-8: orders IBKR gave no ``permId`` are keyed ``<client>/<order>``, so hand orders can all
    be ``0/0``. The security and side in the alert's id keep one alert each."""
    account = book(AAA=10)
    for n, (con_id, side, qty, price) in enumerate([(CCC_CON, Side.BUY, 20, "10"), (BBB_CON, Side.BUY, 3, "50"),
                                                    (AAA_CON, Side.SELL, 5, "25"), (AAA_CON, Side.BUY, 2, "19")]):
        account.orders[9101 + n] = hand(con_id, side, OrderType.LIMIT, qty, price, perm=None)
    r = connected(tmp_path, source(account))
    assert {o.order_id for orders in r._exposure_source.exposure().working.values() for o in orders} == {"0/0"}
    flatten = r.halts.kill(Policy.FLATTEN, words="the operator: flatten everything", at=before_close())
    assert r.cancels() == ()
    assert sorted(a.alert_id for a in kept(r)) == sorted(
        f"kept-order:0/0:{sid}:{side}:{flatten.halt_id}"
        for sid, side in ((CCC, "BUY"), (BBB, "BUY"), (AAA, "SELL"), (AAA, "BUY")))


@pytest.mark.parametrize("mode", ["DEV", "BACKTEST"])
def test_f6_with_no_alert_outbox_a_kept_order_is_still_kept_and_nothing_raises(tmp_path: Path, mode: str) -> None:
    """DEV and BACKTEST have no outbox, so nothing is told there; the order is kept all the same."""
    r = connected(tmp_path, source(desk(), *INTENTS), mode=mode)
    assert r.alerts is None
    r.halts.trip(MISMATCH, text="FOREIGN_ORDER perm/9001", at=before_close(), session=MONDAY)
    r.halts.trip(KILL, policy=Policy.FLATTEN, words="the operator: flatten everything", at=before_close(),
                 session=MONDAY, text="the operator's kill command: FLATTEN on the whole account")
    assert [c.order_id for c in r.cancels()] == ["VEL-1", "VEL-3"]


# --------------------------------------------------------------------------------------------------- F5: same client


def test_f5_an_unmatched_order_of_velocitys_own_client_is_kept_through_the_link_watch(tmp_path: Path) -> None:
    """Design A6: Velocity's client id (21), no orderRef, and an order id no intent records: the fake writer would
    cancel it (its own client), so risk is the only guard. Under CONNECTION_LOST, once the link is back, ``LinkHalt``
    cancels Velocity's own entry (VEL-1) and sends nothing for this one, which stays working and is alerted."""
    desk_ = Desk(tmp_path)
    desk_.account.orders[1003] = hand(BBB_CON, Side.BUY, OrderType.LIMIT, 4, "24", perm=1003, client_id=21,
                                      order_id=555)
    assert desk_.writer.client_id == desk_.account.orders[1003].client_id == 21
    desk_.account.log_out(desk_.at(1))
    desk_.observe(2)
    (halt,) = desk_.lost()
    desk_.account.log_in(desk_.at(10))
    desk_.account.link.fresh_read(desk_.reader.open_orders, desk_.at(11))
    assert [c.order_id for c in desk_.observe(12)] == ["VEL-1"]
    assert desk_.status(1002) == "Cancelled" and desk_.status(1003) == "Submitted"
    assert [e for e in desk_.account.events if e[0] == "cancel"] == [("cancel", 1002)]
    (alert,) = kept(desk_.risk)
    assert alert.alert_id == f"kept-order:perm/1003:{BBB}:BUY:{halt.halt_id}" and alert.urgent
    assert "CONNECTION_LOST" in alert.text and KEPT_BUY in alert.text and RULES in alert.text
    assert desk_.observe(13) == () and len(kept(desk_.risk)) == 1


# --------------------------------------------------------------------------------------------------- F7: FLATTEN


def test_f7_flatten_sells_nothing_beside_the_operators_sell_until_it_ends(tmp_path: Path) -> None:
    """The operator's FLATTEN of AAA while the operator's own sell of AAA works: risk cancels nothing (the stop never,
    the operator's sell is kept), its alert says why, and ``kill_sales`` proposes no sale of AAA (one seller). Once the
    sell has ended, a fresh read at the next close no longer shows it, and that close proposes the sale."""
    account = book(AAA=10)
    account.orders[1001] = order("VEL-2", 1001)
    account.orders[9002] = hand(AAA_CON, Side.SELL, OrderType.LIMIT, 5, "25", perm=9002)
    day = [MONDAY]
    clock = clock_at(MONDAY)
    r = connected(tmp_path, source(account, STOP_AAA, session=lambda: day[0]), clock=clock)
    flatten = r.halts.kill(Policy.FLATTEN, words="the operator: sell AAA", at=before_close(), security_id=AAA)
    assert r.cancels() == ()
    (alert,) = kept(r)
    assert alert.alert_id == f"kept-order:perm/9002:{AAA}:SELL:{flatten.halt_id}" and kept_sell(AAA) in alert.text
    assert r.kill_sales(MONDAY) == []
    account.orders[9002] = dataclasses.replace(account.orders[9002], status="Cancelled")  # the operator cancelled it
    clock.advance(Event(CAL.close_utc(TUESDAY), Phase.CLOSE, TUESDAY))
    day[0] = TUESDAY
    assert r.cancels() == () and len(kept(r)) == 1
    (sale,) = r.kill_sales(TUESDAY)
    assert (sale.security_id, sale.action, [(g.leg, g.quantity) for g in sale.legs]) == (AAA, Action.EXIT,
                                                                                        [("exit", 10)])
    assert {x.code for x in sale.reasons} == {"KILL_FLATTEN"}


def test_f7_flatten_alerts_a_hand_sell_of_a_type_velocity_does_not_model(tmp_path: Path) -> None:
    """Juno's F3 review, P2-1 (her probe P9), on the live path: Velocity holds 10 AAA under its stop, and the operator
    has a SELL STP LMT GTC of 10 AAA in TWS (IBKR's text ``STP LMT``). The reader values that type as market-on-open
    (fail closed), so the halt would not cancel it even with a decision, yet it may rest for weeks while FLATTEN sells
    nothing beside it. FLATTEN on AAA cancels nothing, tells the operator once, urgent, why nothing is sold (the type
    named as one Velocity does not model, never "MOO", with its limit and stop), and proposes no sale."""
    account = book(AAA=10)
    account.orders[1001] = order("VEL-2", 1001)
    account.orders[9003] = dataclasses.replace(hand(AAA_CON, Side.SELL, OrderType.STOP, 10, "19", perm=9003),
                                               limit=D("18.50"))
    plain = source(account, STOP_AAA)
    exposure = dataclasses.replace(plain, reader=Typed(plain.reader, {9003: "STP LMT"}))  # type: ignore[arg-type]
    assert [o.order_type for o in exposure.reader.open_orders() if o.broker_ref.perm_id == 9003] == ["STP LMT"]
    seen = {o.order_id: (o.leg, o.kind, o.decision_id, o.limit, o.stop) for o in exposure.exposure().working[AAA]}
    assert seen == {"VEL-2": ("protective", Kind.STOP, "d-aaa", None, D("19")),
                    "perm/9003": ("exit", Kind.MARKET_ON_OPEN, "", D("18.50"), D("19"))}
    r = connected(tmp_path, exposure)
    flatten = r.halts.kill(Policy.FLATTEN, words="the operator: sell AAA", at=before_close(), security_id=AAA)
    assert r.cancels() == ()
    (alert,) = kept(r)
    assert alert.alert_id == f"kept-order:perm/9003:{AAA}:SELL:{flatten.halt_id}" and alert.urgent
    for words in (f"finds SELL 10 {AAA}, an order type Velocity does not model, at limit 18.50 and stop 19 (order "
                  "perm/9003) working, with no Velocity decision, so it is kept", "OPERATOR_KILL", "FLATTEN",
                  flatten.halt_id, RULES, kept_sell(AAA)):
        assert words in alert.text, words
    assert "MOO" not in alert.text and "would cancel" not in alert.text and KEPT_BUY not in alert.text
    assert r.kill_sales(MONDAY) == []
    assert r.cancels() == () and len(kept(r)) == 1  # the next event's call adds none
    assert account.orders[9003].status == "Submitted" and not [e for e in account.events if e[0] == "cancel"]


def test_f7_a_market_on_open_sell_is_cancelled_by_no_halt_and_only_the_operators_is_alerted(tmp_path: Path) -> None:
    """Juno's F3 review, P2-1, the other side: under the operator's whole-account FLATTEN, Velocity's own MOO exit of
    SID (it carries its decision) is neither named nor alerted, as before F3: it sells at the next open. The operator's
    MKT sell of AAA is kept and alerted as found working (a MOO, with no price), never as one the halt would cancel."""
    account = book(AAA=10)
    account.positions[SID_CON] = ("LHX", 10, D("100"))
    account.orders[1001] = order("VEL-2", 1001)
    account.orders[1004] = order("VEL-4", 1004, con_id=SID_CON, type_=OrderType.MARKET_ON_OPEN, qty=10, order_id=103)
    account.orders[9004] = hand(AAA_CON, Side.SELL, OrderType.MARKET_ON_OPEN, 5, "0", perm=9004)
    moo = intent("VEL-4", purpose="EXIT", type_="MOO", qty=10, sid=SID, con_id=SID_CON, order_id=103,
                 decision_id="d-moo")
    exposure = source(account, STOP_AAA, moo)
    working = exposure.exposure().working
    assert [(o.order_id, o.leg, o.kind, o.decision_id) for o in working[SID]] == [
        ("VEL-4", "exit", Kind.MARKET_ON_OPEN, "d-moo")]
    r = connected(tmp_path, exposure)
    flatten = r.halts.kill(Policy.FLATTEN, words="the operator: flatten everything", at=before_close())
    assert r.cancels() == ()
    (alert,) = kept(r)
    assert alert.alert_id == f"kept-order:perm/9004:{AAA}:SELL:{flatten.halt_id}" and alert.urgent
    for words in (f"finds SELL MOO 5 {AAA} (order perm/9004) working, with no Velocity decision, so it is kept", RULES,
                  kept_sell(AAA)):
        assert words in alert.text, words
    assert "does not model" not in alert.text and "would cancel" not in alert.text


class SoldUnbought(Exception):
    """P2-2's failure itself, so the strict xfail below matches it alone: a broken setup assertion fails the test."""


@pytest.mark.xfail(strict=True, raises=SoldUnbought, reason=(
    "S13-P08 (Juno's F3 review, P2-2): every Velocity sell, FLATTEN's exit included, is sized at send to Invariant S "
    "(a), never to an orphan's or an unexplained quantity; until then risk proposes and approves the sale"))
def test_a_kept_buy_that_fills_under_a_whole_account_flatten_is_not_sold(tmp_path: Path) -> None:
    """Juno's F3 review, P2-2 (her probe P8): under the operator's whole-account FLATTEN the operator's BUY LMT of 20
    CCC is kept (F3), and its alert says Velocity will not protect or sell those shares. It fills; at the next close
    IBKR shows 20 CCC that Velocity never bought (an ``ORPHAN_POSITION``, "never traded or protected by Velocity",
    ARCHITECTURE §5.3). No share of CCC may leave risk for the executor: ``kill_sales`` proposes no sale of it, or
    review or the send-time ``confirm`` vetoes it or sizes it to 0.

    Strict, and only on ``SoldUnbought``: today it raises that at the end (``kill_sales`` proposes SELL MOO 20 CCC,
    review approves it ``WITHIN_LIMITS`` and ``confirm(EXIT)`` lets all 20 go), and any other failure fails the test.
    It passes once S13-P08 sizes FLATTEN's exit at send (ADR-018 rule 1, ARCHITECTURE §3.1; Rowan writes that
    contract line); then the marker comes off and the last check becomes a plain assertion. Velocity's own shares are
    still sold by FLATTEN (F7's first test)."""
    account = book(AAA=10)
    account.orders[1001] = order("VEL-2", 1001)
    account.orders[9001] = hand(CCC_CON, Side.BUY, OrderType.LIMIT, 20, "10", perm=9001)
    day = [MONDAY]
    clock = clock_at(MONDAY)
    store = bars(CAL.sessions(WINDOW[0], TUESDAY))  # the sale is reviewed at TUESDAY's close, on its own bars
    r = connected(tmp_path, source(account, STOP_AAA, session=lambda: day[0]), clock=clock, store=store)
    flatten = r.halts.kill(Policy.FLATTEN, words="the operator: flatten everything", at=before_close())
    assert r.cancels() == ()
    (alert,) = kept(r)
    assert alert.alert_id == f"kept-order:perm/9001:{CCC}:BUY:{flatten.halt_id}" and KEPT_BUY in alert.text
    account.fill(9001, 20, D("10"), NOW)  # the operator's BUY fills: IBKR shows 20 CCC
    assert account.positions[CCC_CON][1] == 20 and account.orders[9001].status == "Filled"
    clock.advance(Event(CAL.close_utc(TUESDAY), Phase.CLOSE, TUESDAY))
    day[0] = TUESDAY
    sent = 0
    for sale in [p for p in r.kill_sales(TUESDAY) if p.security_id == CCC]:
        verdict = r.review(sale)
        confirmed = r.confirm(verdict, send="EXIT") if type(verdict) is Approval else verdict
        if type(confirmed) is Approval:
            sent += sum(g.quantity for g in confirmed.legs if g.side is Sell.SELL)
    if sent:
        raise SoldUnbought(f"risk lets {sent} CCC go that Velocity never bought")


# --------------------------------------------------------------------------------------------------- F8: simulator


class Seen:
    """``SimExposure``, recording every working order it gives risk."""

    def __init__(self, inner: SimExposure) -> None:
        self.inner, self.orders = inner, []  # type: ignore[var-annotated]

    def exposure(self) -> Exposure:
        e = self.inner.exposure()
        self.orders += [o for orders in e.working.values() for o in orders]
        return e


def _decided(orders: list[Any]) -> bool:
    return all(isinstance(o.decision_id, str) and o.decision_id.strip() and o.leg in ("entry", "exit", "protective")
               for o in orders)


def test_f8_every_order_the_simulator_gives_carries_its_decision(tmp_path: Path) -> None:
    """DE-4: the skip never fires in a replay. A backtest run with a bracket that fills (an entry and its stop), a GTC
    entry that a reconciliation mismatch cancels through ``Risk.cancels`` and a full exit in the stop's OCA group:
    every working order ``SimExposure`` gave risk carries its decision, and the halt's cancel was made. The bars start
    in August, so each BUY is reviewed on at least 21 whole XNYS sessions (design §3.5; Juno's F3 review, P3-1)."""
    days = CAL.sessions(dt.date(2026, 9, 1), dt.date(2026, 9, 9))
    history = CAL.sessions(dt.date(2026, 8, 1), days[-1])
    assert len(CAL.sessions(history[0], days[0])) >= 21  # LHX's BUY on 1 September; BBB's on the 2nd has one more
    store = bars_of({d: "100" for d in history})
    store.add(make_bar(BBB, "BBB", d, "50", "50", "50", "50", 10**6, "test", LOADED) for d in history)
    clock = SimClock(CAL)
    view = MarketView(store, clock, vintage=LOADED)
    executor = SimExecutor(Portfolio(cash=D("100000")), store=store, mode="BACKTEST")
    seen = Seen(SimExposure(executor, clock))
    r = Risk(mode="BACKTEST", limits=BIG, risk_hash=HASH, exposure=seen, market=view,
             research=ResearchView(Runs(candidate(SID), candidate(BBB)), clock), contracts=US,
             ledger=AppendLog.open(tmp_path / "ledger.jsonl"), halts=sim_book())
    trip = (lambda c: r.halts.trip(MISMATCH, text="held 10, expected 12", at=c.now))
    script = Script({days[0]: lambda c: [bracket(days[0], SID, 10, "100", "95")],
                     days[1]: lambda c: [bracket(days[1], BBB, 10, "40", "35", tif=TimeInForce.GTC)],
                     days[3]: lambda c: [full_exit(days[3], SID, 10)]}, hooks={days[2]: trip})
    journal = run(timeline(CAL, days[0], days[4]), clock, view, script, executor, r)
    legs = {o.leg for o in seen.orders}
    assert legs == {"entry", "exit", "protective"} and _decided(seen.orders)
    (line,) = [j for j in journal if j["kind"] == CANCEL_KIND]
    assert (line["security_id"], line["leg"], line["decision_id"]) == (BBB, "entry", f"{days[1]}:{BBB}:buy")
    assert executor.holdings().get(SID, 0) == 0 and r.alerts is None


def test_f8_the_simulators_re_armed_stops_and_trims_carry_their_decisions() -> None:
    """The simulator's other moves, read through ``SimExposure``: a GTC limit exit filled in part cancels the stop
    and re-places it for the rest in the same OCA group (ARCHITECTURE §5.2), a TRIM amends the stop down, and a
    cancelled TRIM gives it back. Every working order still names its decision."""
    snapshots: list[Any] = []

    def snap(ex: SimExecutor, day: dt.date) -> None:
        snapshots.extend(o for orders in SimExposure(ex, plan.clock_at(day)).exposure().working.values()
                         for o in orders)

    ex = plan.bought([plan.FLAT, plan.FLAT, ("100", "106", "96", "100", 60), ("96", "97", "94", "95")], plan.STOP95)
    first = plan.protective(ex)[0].order_id
    snap(ex, plan.DAYS[1])
    ex.submit([plan.RISK.review(plan.sell(plan.DAYS[1], Action.EXIT, Leg("exit", Sell.SELL, Kind.LIMIT, 10,
                                                                          limit=D("105"))))], plan.DAYS[1])
    snap(ex, plan.DAYS[1])
    ex.on_open(plan.DAYS[2])
    assert plan.protective(ex)[0].order_id != first  # re-armed for the 4 left
    snap(ex, plan.DAYS[2])
    trimmed = plan.bought([plan.FLAT] * 3, Leg("protective", Sell.SELL, Kind.STOP, 30, stop=D("95")), quantity=30)
    trimmed.submit([plan.RISK.review(plan.sell(plan.DAYS[1], Action.TRIM, plan.moo(10)))], plan.DAYS[1])
    snap(trimmed, plan.DAYS[1])
    trim_id = next(o.order_id for o in trimmed.working_orders()[plan.SID] if o.leg == "exit")
    assert trimmed.cancel(trim_id) is True
    snap(trimmed, plan.DAYS[1])
    assert {o.leg for o in snapshots} == {"exit", "protective"} and len(snapshots) >= 7 and _decided(snapshots)


# --------------------------------------------------------------------------------------------------- F9: engine loop


class BrokerDesk(PaperDesk):
    """A PAPER executor whose cancel goes to the fake broker's writer (Velocity's client 21), by the order's keys from
    a fresh read, as ``test_s13_p07_connection_lost.Desk``'s does. It records what it is asked to cancel."""

    def __init__(self, account: FakeAccount, wall: Any) -> None:
        super().__init__("PAPER")
        self.reader = FakeReader(account, now=wall)
        self.writer = FakeWriter(account, client_id=21, now=wall)
        self.asked: list[str] = []

    def cancel(self, order_id: str) -> bool:
        self.asked.append(order_id)
        ref = next((o.broker_ref for o in self.reader.open_orders() if o.order_ref == order_id), None)
        return ref is not None and isinstance(self.writer.cancel(ref), Acknowledged)


def test_f9_the_engine_loop_writes_no_halt_cancel_line_for_a_kept_order(monkeypatch: pytest.MonkeyPatch,
                                                                         tmp_path: Path) -> None:
    """PAPER, the engine loop at MONDAY's close with a reconciliation mismatch binding: Velocity's working entry is
    cancelled and gets its ``halt_cancel`` line; the operator's BUY is never asked for, gets no line, keeps working,
    and is alerted once."""
    wall = CAL.close_utc(MONDAY) + HOUR
    monkeypatch.setattr(clock_module, "utc_now", lambda: wall)
    real = RealClock(CAL)
    account = desk()
    ledger = AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER")
    r = connected(tmp_path, source(account, *INTENTS), clock=real, ledger=ledger)
    # the opening figure (the run's clock has not started, so ``risk`` could not read it): 5,000 cash, 10 AAA at 20 and
    # 10 SID at 100, as the account stands at MONDAY's close, so the day's result is 0 and no loss halt trips
    opening(r.halts, CAL.previous_session(MONDAY), "6200", PAPER_LIMITS)
    halt = r.halts.trip(MISMATCH, text="FOREIGN_ORDER perm/9001", at=before_close(), session=MONDAY)
    executor = BrokerDesk(account, lambda: wall)
    journal = run([Event(CAL.close_utc(MONDAY) + dt.timedelta(minutes=5), Phase.CLOSE, MONDAY)], real,
                  MarketView(bars(), real), Script({}), executor, r, ledger=ledger, **CODE)
    lines = [j for j in journal if j["kind"] == CANCEL_KIND]
    assert [(j["order_id"], j["decision_id"], j["leg"]) for j in lines] == [("VEL-1", "d-bbb", "entry")]
    assert [from_ledger(x) for x in ledger.records(CANCEL_KIND)] == lines
    assert "perm/9001" not in executor.asked and set(executor.asked) == {"VEL-1"}
    assert account.orders[1002].status == "Cancelled" and account.orders[9001].status == "Submitted"
    assert [h.trigger for h in r.halts.halts()] == [MISMATCH]
    assert [a.alert_id for a in kept(r)] == [f"kept-order:perm/9001:{CCC}:BUY:{halt.halt_id}"]
