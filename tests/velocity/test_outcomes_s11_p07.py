"""Outcome records (S11-P07; DE-3, OR-3, OR-4, OR-6; DATA_CONTRACTS §3 ``velocity.outcome.v1``): each decision's net
return over a horizon beside its two controls', worked by hand; NO TRADE measured too; no bar after ``measured_at``
used; the record appends to a real ``AppendLog`` after its decision.

The market: decided at the close of Thursday 2026-10-15 (T); the window is Friday 10-16 (S1, the next open), Monday
10-19 (S2), Tuesday 10-20 (S3) and Wednesday 10-21 (END: everything still held is sold at its open). All four are in
FINRA's TAF holiday, so a sale's regulatory fee is the SEC fee plus CAT only (``costs.TAF_HOLIDAY``).

Hand arithmetic used below, with no slippage (NO_SLIP), IBKR Fixed (``costs.Schedule``):
- buy 100 at 50.00: value 5000.00; commission max(1.00, 100 x 0.005) = 1.00 (under 1% of 5000); CAT 0.0003 -> 0.00;
  outlay 5001.00.
- sell 100 at 55.00: value 5500.00; commission 1.00; SEC 0.0000206 x 5500 = 0.1133, CAT 0.0003, 0.1136 -> 0.11;
  cash 5500.00 - 1.11 = 5498.89. Net: 497.89 / 5001 = 0.0995580883... -> 0.099558.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal as D

import pytest

from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine import journal
from velocity.engine.clock import Event, Phase, SimClock, timeline
from velocity.engine.costs import Schedule
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.outcomes import (NOTIONAL, SCHEMA, OutcomeNotYet, OutcomeRefused, measure)
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SimExecutor, run
from velocity.engine.view import LookAheadError, MarketView
from velocity.ledger import AppendLog, LedgerRefused, stored
from velocity.orchestrator.types import Action, DecisionContext, ExitPlan, Leg, Proposal, Reason
from velocity.risk.stub import ApproveAllRisk
from velocity.studies import baselines

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
SID = "NYSE:LHX"
T, S1, S2, S3, END = (dt.date(2026, 10, 15), dt.date(2026, 10, 16), dt.date(2026, 10, 19), dt.date(2026, 10, 20),
                      dt.date(2026, 10, 21))
AFTER = dt.date(2026, 10, 22)  # the session after the window
NO_SLIP = Schedule(slippage_bps=D("0"), stop_slippage_bps=D("0"), min_slippage_ticks=D("0"))
STAMP = journal.RunStamp("BACKTEST", "test.v1")
H = 3

# session -> open, high, low, close
PRICES = {T: ("49", "51", "48", "50"), S1: ("50", "52", "49", "51"), S2: ("51", "53", "50", "52"),
          S3: ("52", "54", "51", "53"), END: ("55", "56", "54", "55")}

MOO_100 = Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 100)
STOP_45 = Leg("protective", Side.SELL, Kind.STOP, 100, stop=D("45"))


def bar(session: dt.date, o: str, h: str, low: str, c: str, known_at: dt.datetime | None = None):
    return make_bar(SID, "LHX", session, o, h, low, c, 1_000_000, "test", known_at or CAL.close_utc(session))


def store_with(prices: dict = PRICES, extra: tuple = (), store: BarStore | None = None) -> BarStore:
    """``store`` (a new one by default) holding a bar per session of ``prices``, known at its close, and ``extra``."""
    store = store if store is not None else BarStore()
    store.add([bar(d, *p) for d, p in prices.items()] + list(extra))
    return store


def view_at(store: BarStore, session: dt.date = END, phase: Phase = Phase.CLOSE,
            vintage: dt.datetime | None = None) -> MarketView:
    clock = SimClock(CAL)
    at = CAL.close_utc(session) if phase is Phase.CLOSE else CAL.open_utc(session)
    clock.advance(Event(at, phase, session))
    return MarketView(store, clock, vintage=vintage)


def decision(action: Action = Action.BUY, legs: tuple = (MOO_100, STOP_45), plan: ExitPlan | None = None,
             decision_id: str = "2026-10-15/NYSE:LHX/test") -> dict:
    p = Proposal(decision_id, T, SID, action, (Reason("TEST", "a test decision"),), legs=legs, plan=plan)
    return journal.decision_record(p, STAMP, created_at=CAL.close_utc(T), portfolio_state_ref=None)


def returns(record: dict) -> tuple[D, D, D]:
    r = record["returns"]
    return r["decision"], r["buy_next_open"], r["hold_to_horizon"]


# ------------------------------------------------------------------ known answers


def test_a_buy_held_to_the_horizon_and_its_controls_known_answer() -> None:
    out = measure(decision(), view_at(store_with()), CAL, H, NO_SLIP)
    assert returns(out) == (D("0.099558"), D("0.099558"), D("0.099558"))  # 497.89 / 5001, all three (MOO entry)
    assert out["entry_session"] == S1 and out["end_session"] == END and out["horizon"] == H
    assert out["quantity"] == 100 and out["quantity_basis"] == "DECISION"
    path = out["paths"]["decision"]
    assert path == {"end": "HORIZON", "entry": {"session": S1, "price": D("50"), "how": "open"},
                    "exit": {"session": END, "price": D("55"), "how": "open"}}
    assert out["schema"] == SCHEMA and out["action"] == "BUY" and out["mode"] == "BACKTEST" and out["as_of"] == T
    assert out["measured_at"] == CAL.close_utc(END) and out["bars_known_at"] <= out["measured_at"]


def test_the_stop_fires_on_the_entry_bar_known_answer() -> None:
    """Stop at 49.50; S1 opens at 50 and trades down to 49: the stop works from the market-on-open fill and sells at
    49.50. Sale: 4950.00, commission 1.00, SEC 0.10197 + CAT 0.0003 -> 0.10; cash 4948.90. Net: -52.10 / 5001."""
    legs = (MOO_100, Leg("protective", Side.SELL, Kind.STOP, 100, stop=D("49.5")))
    out = measure(decision(legs=legs), view_at(store_with()), CAL, H, NO_SLIP)
    assert returns(out) == (D("-0.010418"), D("0.099558"), D("0.099558"))
    assert out["paths"]["decision"]["end"] == "STOP"
    assert out["paths"]["decision"]["exit"] == {"session": S1, "price": D("49.5"), "how": "stop"}
    assert out["paths"]["hold_to_horizon"]["end"] == "HORIZON"  # the control has no stop (OR-3)


def test_a_trailing_stop_ratchets_on_closes_from_the_next_session_known_answer() -> None:
    """Trail 2.00 from T's close 50 (level 48). S1 closes 51 (level 49 from S2), S2 closes 52 (level 50 from S3); S3
    trades down to 49.80, so the stop sells at 50.00 on S3. Ratcheting with highs would sell at 51; applying S2's close
    to S2's own bar would sell on S2; no ratchet would hold to END. Sale: 5000.00, commission 1.00, SEC 0.103 + CAT
    0.0003 -> 0.10; cash 4998.90. Net: -2.10 / 5001."""
    prices = {**PRICES, S3: ("52", "54", "49.8", "53")}
    legs = (MOO_100, Leg("protective", Side.SELL, Kind.TRAILING_STOP, 100, trail=D("2")))
    out = measure(decision(legs=legs), view_at(store_with(prices)), CAL, H, NO_SLIP)
    assert returns(out) == (D("-0.000420"), D("0.099558"), D("0.099558"))
    assert out["paths"]["decision"]["exit"] == {"session": S3, "price": D("50"), "how": "stop"}


def test_a_stop_reached_on_the_last_session_is_not_sold_there_known_answer() -> None:
    """Juno's DE3-3 (a), mutant M1: END is where whatever is still held is sold at the open, before any stop. END
    trades down to 40, through the stop at 45, but the position was sold at END's open, 55: HORIZON, 497.89 / 5001
    (the module docstring). Checking the stop first would sell at 45 on END."""
    prices = {**PRICES, END: ("55", "56", "40", "55")}
    out = measure(decision(legs=(MOO_100, STOP_45)), view_at(store_with(prices)), CAL, H, NO_SLIP)
    assert out["paths"]["decision"] == {"end": "HORIZON", "entry": {"session": S1, "price": D("50"), "how": "open"},
                                        "exit": {"session": END, "price": D("55"), "how": "open"}}
    assert returns(out) == (D("0.099558"), D("0.099558"), D("0.099558"))


def test_a_trailing_stop_under_a_gtc_limit_starts_from_the_decisions_close_known_answer() -> None:
    """Juno's DE3-3 (b), mutant M2: a trailing stop ratchets on closes only once its entry has filled. Trail 3.00 from
    T's close 50 (level 47). S1 closes higher, at 53, while the GTC limit at 48.50 still waits (S1's low is 49); S2
    trades down to 48 and fills it at 48.50, matched from that fill (R3): 47 is not reached (S2's low is 48). S2's
    close 52 sets 49, S3's 53 sets 50, and neither is reached: sold at END's open, 55. Outlay 4851.00, sale 5498.89:
    647.89 / 4851 = 0.1335580292... Ratcheting on S1's close would start the stop at 50, above the 48.50 fill: sold
    through it on S2."""
    prices = {**PRICES, S1: ("50", "54", "49", "53"), S2: ("51", "53", "48", "52")}
    legs = (Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("48.5"), tif=TimeInForce.GTC),
            Leg("protective", Side.SELL, Kind.TRAILING_STOP, 100, trail=D("3")))
    out = measure(decision(legs=legs), view_at(store_with(prices)), CAL, H, NO_SLIP)
    assert out["paths"]["decision"] == {"end": "HORIZON", "entry": {"session": S2, "price": D("48.5"), "how": "limit"},
                                        "exit": {"session": END, "price": D("55"), "how": "open"}}
    assert returns(out) == (D("0.133558"), D("0.099558"), D("0.133558"))


def test_the_plans_time_limit_sells_at_the_open_known_answer() -> None:
    """exit.v1's time limit with hold_sessions 2: bought at S1's open, sold at the open 2 sessions later (S3, 52.00).
    Sale: 5200.00, commission 1.00, SEC 0.10712 + CAT 0.0003 -> 0.11; cash 5198.89. Net: 197.89 / 5001. The hold
    control ignores the plan and keeps to END."""
    out = measure(decision(plan=ExitPlan("exit.v1", 2, True)), view_at(store_with()), CAL, H, NO_SLIP)
    assert returns(out) == (D("0.039570"), D("0.099558"), D("0.099558"))
    assert out["paths"]["decision"]["end"] == "TIME_LIMIT"
    assert out["paths"]["decision"]["exit"] == {"session": S3, "price": D("52"), "how": "open"}


def test_a_limit_entry_that_never_fills_is_flat_and_so_is_its_hold_control() -> None:
    """OR-4: an entry rule is judged counting its unfilled trades. A DAY limit at 48.50; S1's low is 49."""
    legs = (Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("48.5")), STOP_45)
    out = measure(decision(legs=legs), view_at(store_with()), CAL, H, NO_SLIP)
    assert returns(out) == (D("0.000000"), D("0.099558"), D("0.000000"))
    assert out["paths"]["decision"] == {"end": "NOT_FILLED", "entry": None, "exit": None}
    assert out["paths"]["hold_to_horizon"]["end"] == "NOT_FILLED"
    assert str(out["returns"]["decision"]) == "0.000000"  # plain text in the ledger, never "0E-8"


def test_a_limit_entry_fills_inside_the_bar_known_answer() -> None:
    """A DAY limit at 49.50 fills inside S1 (open 50, low 49). Outlay 4950.00 + 1.00 = 4951.00; sold at END's 55:
    5498.89. Net: 547.89 / 4951 = 0.1106624924... The decision (stop 45, never reached) equals its hold control; the
    next-open control is the 50.00 entry."""
    legs = (Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("49.5")), STOP_45)
    out = measure(decision(legs=legs), view_at(store_with()), CAL, H, NO_SLIP)
    assert returns(out) == (D("0.110662"), D("0.099558"), D("0.110662"))
    assert out["paths"]["decision"]["entry"] == {"session": S1, "price": D("49.5"), "how": "limit"}


def test_a_gtc_limit_works_past_the_first_session_and_a_day_limit_does_not() -> None:
    """S2 trades down to 48: a GTC limit at 48.50 fills there; outlay 4851.00; net 647.89 / 4851 = 0.1335580292..."""
    prices = {**PRICES, S2: ("51", "53", "48", "52")}
    gtc = (Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("48.5"), tif=TimeInForce.GTC), STOP_45)
    day = (Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("48.5")), STOP_45)
    out = measure(decision(legs=gtc), view_at(store_with(prices)), CAL, H, NO_SLIP)
    assert returns(out) == (D("0.133558"), D("0.099558"), D("0.133558"))
    assert out["paths"]["decision"]["entry"] == {"session": S2, "price": D("48.5"), "how": "limit"}
    out = measure(decision(legs=day), view_at(store_with(prices)), CAL, H, NO_SLIP)
    assert returns(out)[0] == returns(out)[2] == D("0.000000")


def test_an_entry_never_starts_on_the_horizons_last_session() -> None:
    """END is where everything still held is sold at the open, so a GTC limit at 48.50 that END alone trades through
    (low 48) is not filled there, and its stop at 48.20 never works: flat."""
    prices = {**PRICES, END: ("55", "56", "48", "55")}
    legs = (Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("48.5"), tif=TimeInForce.GTC),
            Leg("protective", Side.SELL, Kind.STOP, 100, stop=D("48.2")))
    out = measure(decision(legs=legs), view_at(store_with(prices)), CAL, H, NO_SLIP)
    assert out["paths"]["decision"] == {"end": "NOT_FILLED", "entry": None, "exit": None}
    assert returns(out)[0] == returns(out)[2] == D("0.000000")


@pytest.mark.parametrize("action", [Action.NO_TRADE, Action.WATCH])
def test_no_trade_is_flat_and_its_controls_are_still_measured(action: Action) -> None:
    """No legs: the decision is flat (0), and the controls trade the whole shares $10,000 buys at S1's open: 200.
    Buy: 10000.00 + 1.00 = 10001.00. Sell 200 at 55: 11000.00, commission 1.00, SEC 0.2266 + CAT 0.0006 -> 0.23;
    cash 10998.77. Net: 997.77 / 10001 = 0.0997670232... Both controls are the one next-open trade."""
    out = measure(decision(action, legs=()), view_at(store_with()), CAL, H, NO_SLIP)
    assert returns(out) == (D("0.000000"), D("0.099767"), D("0.099767"))
    assert out["quantity"] == 200 and out["quantity_basis"] == "NOTIONAL"
    assert out["paths"]["decision"] == {"end": "NO_ORDER", "entry": None, "exit": None}
    assert out["paths"]["hold_to_horizon"] == out["paths"]["buy_next_open"]
    assert out["action"] == action.value


def test_costs_include_the_slippage_knobs_known_answer() -> None:
    """The default schedule, 10 bps a side: bought at 50.05 (outlay 5005.00 + 1.00), sold at 54.945 (5494.50,
    commission 1.00, SEC 0.1131867 + CAT 0.0003 -> 0.11; cash 5493.39). Net: 487.39 / 5006 = 0.0973611666..."""
    out = measure(decision(), view_at(store_with()), CAL, H, Schedule())
    assert returns(out) == (D("0.097361"), D("0.097361"), D("0.097361"))
    assert out["costs"]["slippage_bps"] == D("10") and out["costs"]["min_slippage_ticks"] == D("0.5")
    assert out["paths"]["decision"]["entry"]["price"] == D("50")  # the bar's price; slippage is in the return


def test_a_stop_started_by_an_intrabar_entry_is_matched_from_the_entry_fill_known_answer() -> None:
    """R3: a buy stop at 51 fills inside S1 (open 50, high 52) at 51; its protective stop at 50.50 is matched from
    that fill, not from S1's open of 50 (which would read as a gap through the stop and sell at 50 before the entry
    existed). Outlay 5100.00 + 1.00 = 5101.00; sale 5050.00, commission 1.00, SEC 0.10403 + CAT 0.0003 -> 0.10; cash
    5048.90. Net: -52.10 / 5101 = -0.0102136835..."""
    legs = (Leg("entry", Side.BUY, Kind.STOP, 100, stop=D("51")), Leg("protective", Side.SELL, Kind.STOP, 100,
                                                                       stop=D("50.5")))
    out = measure(decision(legs=legs), view_at(store_with()), CAL, H, NO_SLIP)
    assert out["paths"]["decision"]["entry"] == {"session": S1, "price": D("51"), "how": "stop"}
    assert out["paths"]["decision"]["exit"] == {"session": S1, "price": D("50.5"), "how": "stop"}
    assert out["returns"]["decision"] == D("-0.010214")


def test_a_stop_sale_pays_the_stop_slippage_known_answer() -> None:
    """slippage 10 bps, stop slippage 50 bps. Bought at 50.05 (outlay 5006.00). The stop at 49.50 sells at
    49.50 - 0.2475 = 49.2525: 4925.25, commission 1.00, SEC 0.1014602 + CAT 0.0003 -> 0.10; cash 4924.15. Net:
    -81.85 / 5006 = -0.0163503795... The controls' sale at END's open is not a stop's: 10 bps, 0.097361."""
    schedule = Schedule(stop_slippage_bps=D("50"))
    legs = (MOO_100, Leg("protective", Side.SELL, Kind.STOP, 100, stop=D("49.5")))
    out = measure(decision(legs=legs), view_at(store_with()), CAL, H, schedule)
    assert returns(out) == (D("-0.016350"), D("0.097361"), D("0.097361"))


def test_a_notional_that_buys_no_whole_share_buys_one() -> None:
    """$10 at a 50.00 open: one share. Buy: commission capped at 1% of 50.00 = 0.50 (costs.commission lets the 1%
    maximum win), outlay 50.50. Sell at 55: commission 0.55, fees under a cent; cash 54.45. Net: 3.95 / 50.50."""
    out = measure(decision(Action.NO_TRADE, legs=()), view_at(store_with()), CAL, H, NO_SLIP, notional=D("10"))
    assert out["quantity"] == 1 and out["returns"]["buy_next_open"] == D("0.078218")


class OneBuy:
    """An Orchestrator that proposes one BUY at T's close and nothing else."""

    def __init__(self, legs: tuple) -> None:
        self.legs = legs

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        if ctx.session != T:
            return []
        return [Proposal("parity", T, SID, Action.BUY, (Reason("TEST", "a test decision"),), legs=self.legs)]


@pytest.mark.parametrize("legs, prices", [
    ((MOO_100, Leg("protective", Side.SELL, Kind.STOP, 100, stop=D("49.5"))), PRICES),
    ((MOO_100, Leg("protective", Side.SELL, Kind.TRAILING_STOP, 100, trail=D("2"))),
     {**PRICES, S3: ("52", "54", "49.8", "53")}),
    ((Leg("entry", Side.BUY, Kind.STOP, 100, stop=D("51")), Leg("protective", Side.SELL, Kind.STOP, 100,
                                                                 stop=D("50.5"))), PRICES),
    ((Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("49.5")), STOP_45), PRICES),
    ((Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("48.5"), tif=TimeInForce.GTC), STOP_45),
     {**PRICES, S2: ("51", "53", "48", "52")}),
    ((Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("48.5"), tif=TimeInForce.GTC),  # DE3-3 (b): no ratchet before
      Leg("protective", Side.SELL, Kind.TRAILING_STOP, 100, trail=D("3"))),            # the fill
     {**PRICES, S1: ("50", "54", "49", "53"), S2: ("51", "53", "48", "52")}),
])
def test_the_decision_path_fills_as_the_engines_simulator_does(legs: tuple, prices: dict) -> None:
    """One engine (DE-4): the same BUY run through run() and SimExecutor up to S3's close fills its entry and its stop
    on the same sessions at the same prices as the outcome's decision path; a path held to END has no engine sale."""
    store = store_with(prices)
    clock = SimClock(CAL)
    executor = SimExecutor(Portfolio(cash=D("1000000")), NO_SLIP, store=store, mode="BACKTEST")
    run(timeline(CAL, T, S3), clock, MarketView(store, clock), OneBuy(legs), executor, ApproveAllRisk("BACKTEST"))
    path = measure(decision(legs=legs), view_at(store), CAL, H, NO_SLIP)["paths"]["decision"]
    engine = [(f.side, f.session, f.price) for f in executor.fills]
    assert engine[0] == (Side.BUY, path["entry"]["session"], path["entry"]["price"])
    if path["end"] == "STOP":
        assert engine[1:] == [(Side.SELL, path["exit"]["session"], path["exit"]["price"])]
    else:
        assert path["end"] == "HORIZON" and engine[1:] == []


def test_the_next_open_control_is_the_studies_control() -> None:
    """The same trade and formula as velocity.studies.baselines.round_trip (floats there, Decimal here), at the
    studies' notional and their registered costs."""
    assert NOTIONAL == baselines.NOTIONAL
    out = measure(decision(Action.NO_TRADE, legs=()), view_at(store_with()), CAL, H, baselines.REGISTERED)
    first, last = bar(S1, *PRICES[S1]), bar(END, *PRICES[END])
    _, net = baselines.round_trip(first, last, baselines.REGISTERED)
    assert abs(float(out["returns"]["buy_next_open"]) - net) < 5e-7


# ------------------------------------------------------------------ no look-ahead, no partial data


@pytest.mark.parametrize("session, phase", [(END, Phase.OPEN), (S3, Phase.CLOSE), (T, Phase.CLOSE)])
def test_a_horizon_not_yet_closed_is_refused(session: dt.date, phase: Phase) -> None:
    """END's open is known at the open, but its bar exists only once END has closed (MarketView): no partial data."""
    with pytest.raises(OutcomeNotYet, match="has not closed"):
        measure(decision(), view_at(store_with(), session, phase), CAL, H, NO_SLIP)
    assert issubclass(OutcomeNotYet, LookAheadError)


class RecordingStore(BarStore):
    """Every read the view makes: (start, end, as_of)."""

    def __init__(self) -> None:
        super().__init__()
        self.reads: list[tuple[dt.date, dt.date, dt.datetime]] = []

    def bars(self, security_id, start, end, as_of):  # type: ignore[override]
        self.reads.append((start, end, as_of))
        return super().bars(security_id, start, end, as_of)


def test_no_bar_known_after_measured_at_is_used() -> None:
    """A correction of END's bar known a day later, and a wild bar after the window, change nothing at END's close;
    every read asks for nothing after END and nothing known after measured_at. Measured later, the correction is
    read: the view, not luck, kept it out."""
    late = CAL.close_utc(END) + dt.timedelta(days=1)
    extra = (bar(END, "80", "81", "79", "80", known_at=late), bar(AFTER, "1", "900", "0.5", "1"))
    legs = (MOO_100, Leg("protective", Side.SELL, Kind.TRAILING_STOP, 100, trail=D("2")))
    baseline = measure(decision(legs=legs), view_at(store_with()), CAL, H, NO_SLIP)
    store = store_with(extra=extra, store=RecordingStore())
    out = measure(decision(legs=legs), view_at(store), CAL, H, NO_SLIP)
    assert out["returns"] == baseline["returns"] and out["paths"] == baseline["paths"]
    assert out["bars_known_at"] <= out["measured_at"] == CAL.close_utc(END)
    assert store.reads and all(end <= END and as_of <= out["measured_at"] for _, end, as_of in store.reads)
    later = measure(decision(legs=legs), view_at(store, dt.date(2026, 10, 23)), CAL, H, NO_SLIP)
    assert later["paths"]["decision"]["exit"]["price"] == D("80") and later["returns"] != out["returns"]
    assert later["bars_known_at"] == late


def test_a_backtest_vintage_is_recorded() -> None:
    loaded = dt.datetime(2026, 11, 1, tzinfo=UTC)
    out = measure(decision(), view_at(store_with(), vintage=loaded), CAL, H, NO_SLIP)
    assert out["vintage"] == loaded and out["measured_at"] == CAL.close_utc(END)


def test_a_missing_or_suspect_bar_refuses_the_outcome() -> None:
    """Each refusal for data names the reason a censoring would record (DE3-1); a missing bar wins over one not OK."""
    gap = {d: p for d, p in PRICES.items() if d != S2}
    with pytest.raises(OutcomeRefused, match="no bar on 2026-10-19") as refused:
        measure(decision(), view_at(store_with(gap)), CAL, H, NO_SLIP)
    assert refused.value.reason == "MISSING_BAR"
    suspect = store_with({d: p for d, p in PRICES.items() if d != S3})
    suspect.add([bar(S3, *PRICES[S3]).with_quality("SUSPECT")])
    with pytest.raises(OutcomeRefused, match="not OK on 2026-10-20") as refused:
        measure(decision(), view_at(suspect), CAL, H, NO_SLIP)
    assert refused.value.reason == "BAR_NOT_OK"
    both = store_with({d: p for d, p in PRICES.items() if d not in (S2, S3)})
    both.add([bar(S3, *PRICES[S3]).with_quality("SUSPECT")])
    with pytest.raises(OutcomeRefused, match="no bar on 2026-10-19; bars not OK on 2026-10-20") as refused:
        measure(decision(), view_at(both), CAL, H, NO_SLIP)
    assert refused.value.reason == "MISSING_BAR"


def test_a_bracket_the_simulator_refuses_is_refused() -> None:
    """A trailing stop starting at 50 - 0.40 = 49.60, above its limit entry at 49.50, would sell at once: SimExecutor
    refuses it (S11-P10 review round 2, N4), so no outcome is measured for it either."""
    legs = (Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("49.5")),
            Leg("protective", Side.SELL, Kind.TRAILING_STOP, 100, trail=D("0.4")))
    with pytest.raises(OutcomeRefused, match="would sell at once") as refused:
        measure(decision(legs=legs), view_at(store_with()), CAL, H, NO_SLIP)
    assert refused.value.reason == "BRACKET_REFUSED"


def test_a_trailing_stop_needs_its_first_close() -> None:
    legs = (MOO_100, Leg("protective", Side.SELL, Kind.TRAILING_STOP, 100, trail=D("2")))
    no_t = {d: p for d, p in PRICES.items() if d != T}
    with pytest.raises(OutcomeRefused, match="no close in the month") as refused:
        measure(decision(legs=legs), view_at(store_with(no_t)), CAL, H, NO_SLIP)
    assert refused.value.reason == "MISSING_BAR"


# ------------------------------------------------------------------ what is refused


@pytest.mark.parametrize("action, legs", [(Action.HOLD, ()),
                                          (Action.EXIT, (Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 100),))])
def test_a_decision_on_a_held_position_without_its_snapshot_is_a_named_defect(action: Action, legs: tuple) -> None:
    """A HOLD, TRIM or EXIT is measured on its decision record's ``position`` (S11-P12, DE3-2 (b);
    ``test_held_outcomes_s11_p12``): a record with none is refused with no reason, never censored, and names the
    limit it hits. 2026-11-26: until DE3-2 (b) was built, every held decision was refused here as "not measured
    yet"."""
    with pytest.raises(OutcomeRefused, match="held position, and its decision record has no position") as refused:
        measure(decision(action, legs=legs), view_at(store_with()), CAL, H, NO_SLIP)
    assert (refused.value.reason, refused.value.limit) == (None, "NO_POSITION")


@pytest.mark.parametrize("horizon", [0, -1, True, 253, "3"])
def test_a_horizon_is_a_whole_number_of_sessions(horizon: object) -> None:
    with pytest.raises(OutcomeRefused, match="horizon"):
        measure(decision(), view_at(store_with()), CAL, horizon, NO_SLIP)  # type: ignore[arg-type]


def test_only_a_decision_record_is_measured() -> None:
    record = decision()
    for bad in ({**record, "kind": "risk_review"}, {**record, "schema": "velocity.other.v1"},
                {**record, "mode": "SHADOW"}, {k: v for k, v in record.items() if k != "as_of"},
                {**record, "legs": [{"leg": "entry", "side": "BUY", "kind": "MOO", "quantity": 1.5}]}):
        with pytest.raises(OutcomeRefused):
            measure(bad, view_at(store_with()), CAL, H, NO_SLIP)
    with pytest.raises(OutcomeRefused):
        measure(decision(), view_at(store_with()), CAL, H, NO_SLIP, notional=D("0"))


# ------------------------------------------------------------------ the ledger


def test_the_outcome_appends_to_a_real_ledger_after_its_decision(tmp_path) -> None:
    store = store_with()
    record = decision()
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="BACKTEST") as log:
        with pytest.raises(LedgerRefused, match="unknown decision"):  # an outcome needs its decision (note 13)
            log.append("outcome", measure(record, view_at(store), CAL, H, NO_SLIP))
        log.append("decision", record, now=CAL.close_utc(T))
        read_back = next(log.records("decision"))
        out = measure(read_back, view_at(store), CAL, H, NO_SLIP)  # the stored form measures the same
        assert stored(out) == stored(measure(record, view_at(store), CAL, H, NO_SLIP))
        written = log.append("outcome", out, now=CAL.close_utc(END))
        assert written["kind"] == "outcome" and written["seq"] == 2
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="BACKTEST") as log:  # reopened: the chain verifies
        (kept,) = log.records("outcome")
    assert kept["returns"] == {"decision": "0.099558", "buy_next_open": "0.099558", "hold_to_horizon": "0.099558"}
    assert kept["measured_at"] == "2026-10-21T20:00:00+00:00" and kept["decision_id"] == record["decision_id"]
    json.dumps(kept)


def test_a_no_trade_outcome_appends_too(tmp_path) -> None:
    record = decision(Action.NO_TRADE, legs=())
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="BACKTEST") as log:
        log.append("decision", record, now=CAL.close_utc(T))
        log.append("outcome", measure(record, view_at(store_with()), CAL, H, NO_SLIP), now=CAL.close_utc(END))
        (kept,) = log.records("outcome")
    assert kept["returns"]["decision"] == "0.000000" and kept["paths"]["decision"]["end"] == "NO_ORDER"
