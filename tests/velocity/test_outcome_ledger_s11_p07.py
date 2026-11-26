"""The ledger's checks of outcome records (S11-P07; DE-3, OR-3, OR-4; ``velocity.ledger.outcome``, ``AppendLog``).

Every outcome ``measure`` builds appends after its decision; a record changed in any one field is refused before
anything is written (mutation-style: each check below is the one that catches its change); one outcome per decision
and horizon, a re-measure naming the current one's hash in ``supersedes``. The market and the hand-worked returns are
those of ``test_outcomes_s11_p07.py``: decided at Thursday 2026-10-15's close, a 3-session horizon from Friday 10-16 to
Wednesday 10-21.
"""

from __future__ import annotations

import copy
import datetime as dt
from decimal import Decimal as D
from pathlib import Path
from typing import Any, Callable

import pytest
from test_outcomes_s11_p07 import (CAL, END, H, MOO_100, NO_SLIP, PRICES, S1, S2, S3, SID, STOP_45, T, bar, decision,
                                   store_with, view_at)

from velocity.engine import journal
from velocity.engine import outcomes as engine_outcomes
from velocity.engine.costs import Schedule
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.outcomes import OutcomeRefused, measure
from velocity.ledger import AppendLog, LedgerRefused, stored
from velocity.ledger import log as ledger_log
from velocity.ledger import outcome as ledger_outcome
from velocity.ledger.outcome import FLAT, OutcomeInvalid, check_outcome, net_return, notional_shares
from velocity.orchestrator.types import MAX_HOLD_SESSIONS, Action, ExitPlan, Leg, Proposal, Reason

UTC = dt.timezone.utc
LOADED = dt.datetime(2026, 11, 1, tzinfo=UTC)  # a backtest's vintage: history loaded after the window
STP_495 = Leg("protective", Side.SELL, Kind.STOP, 100, stop=D("49.5"))
TRAIL_2 = Leg("protective", Side.SELL, Kind.TRAILING_STOP, 100, trail=D("2"))

# name -> (action, legs, plan, prices, schedule, vintage); each ends as its name says (asserted below)
CASES: dict[str, tuple[Action, tuple, ExitPlan | None, dict, Schedule, dt.datetime | None]] = {
    "horizon": (Action.BUY, (MOO_100, STOP_45), None, PRICES, NO_SLIP, None),
    "moo_only": (Action.BUY, (MOO_100,), None, PRICES, NO_SLIP, None),
    "stop": (Action.BUY, (MOO_100, STP_495), None, PRICES, NO_SLIP, None),
    "trail": (Action.BUY, (MOO_100, TRAIL_2), None, {**PRICES, S3: ("52", "54", "49.8", "53")}, NO_SLIP, None),
    "time_limit": (Action.BUY, (MOO_100, STOP_45), ExitPlan("exit.v1", 2, True), PRICES, NO_SLIP, None),
    "not_filled": (Action.BUY, (Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("48.5")), STOP_45), None, PRICES,
                   NO_SLIP, None),
    "limit": (Action.BUY, (Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("49.5")), STOP_45), None, PRICES, NO_SLIP,
              None),
    "gtc": (Action.BUY, (Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("48.5"), tif=TimeInForce.GTC), STOP_45),
            None, {**PRICES, S2: ("51", "53", "48", "52")}, NO_SLIP, None),
    "buy_stop": (Action.BUY, (Leg("entry", Side.BUY, Kind.STOP, 100, stop=D("51")),
                              Leg("protective", Side.SELL, Kind.STOP, 100, stop=D("50.5"))), None, PRICES, NO_SLIP,
                 None),
    "slippage": (Action.BUY, (MOO_100, STP_495), None, PRICES, Schedule(stop_slippage_bps=D("50")), None),
    "no_trade": (Action.NO_TRADE, (), None, PRICES, NO_SLIP, None),
    "watch": (Action.WATCH, (), None, PRICES, NO_SLIP, None),
    "vintage": (Action.BUY, (MOO_100, STOP_45), None, PRICES, NO_SLIP, LOADED),
}
ENDS = {"horizon": "HORIZON", "moo_only": "HORIZON", "stop": "STOP", "trail": "STOP", "time_limit": "TIME_LIMIT",
        "not_filled": "NOT_FILLED", "limit": "HORIZON", "gtc": "HORIZON", "buy_stop": "STOP", "slippage": "STOP",
        "no_trade": "NO_ORDER", "watch": "NO_ORDER", "vintage": "HORIZON"}


def built(name: str, decision_id: str = "2026-10-15/NYSE:LHX/test") -> tuple[dict, dict]:
    """The decision record of case ``name`` and its outcome, measured at END's close."""
    action, legs, plan, prices, schedule, vintage = CASES[name]
    record = decision(action, legs=legs, plan=plan, decision_id=decision_id)
    return record, measure(record, view_at(store_with(prices), vintage=vintage), CAL, H, schedule)


def reprice(out: dict, *names: str) -> dict:
    """Each named path's return priced again from its (changed) fills, so a test reaches the check after the money's."""
    schedule = Schedule(**out["costs"])
    for name in names:
        path = out["paths"][name]
        if path["entry"] is None:
            out["returns"][name] = FLAT
            continue
        bought, sold = path["entry"], path["exit"]
        out["returns"][name] = net_return(out["quantity"], bought["session"], bought["price"], sold["session"],
                                          sold["price"], schedule, stop=path["end"] == "STOP")
    return out


def ledger(tmp_path: Path, *decisions: dict) -> AppendLog:
    log = AppendLog.open(tmp_path / "ledger.jsonl", mode="BACKTEST")
    for record in decisions:
        log.append("decision", record, now=CAL.close_utc(T))
    return log


# ------------------------------------------------------------------ what passes


@pytest.mark.parametrize("name", sorted(CASES))
def test_every_measured_outcome_passes_the_ledger_and_survives_a_reopen(tmp_path: Path, name: str) -> None:
    record, out = built(name)
    assert out["paths"]["decision"]["end"] == ENDS[name]
    assert out["known_at"] == out["measured_at"] == CAL.close_utc(END) and out["supersedes"] is None
    with ledger(tmp_path, record) as log:
        written = log.append("outcome", out, now=CAL.close_utc(END))
    assert written["kind"] == "outcome" and written["schema"] == "velocity.outcome.v1"
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="BACKTEST") as log:  # the index is rebuilt from the file
        (kept,) = log.records("outcome")
        assert kept == written
        with pytest.raises(LedgerRefused, match="one per decision and horizon"):
            log.append("outcome", out, now=CAL.close_utc(END))


def test_the_check_reads_the_decision_as_the_ledger_stores_it() -> None:
    record, out = built("stop")
    check_outcome(out, stored(record))
    check_outcome({**out, "kind": "outcome"}, stored(record))  # a record may say what it is
    with pytest.raises(OutcomeInvalid, match="as_of"):
        check_outcome(out, record)  # the typed decision is not the stored one: its as_of is a date, not text


def test_net_return_known_answers() -> None:
    """Buy 100 at 50.00, sell at 55.00, no slippage: 497.89 / 5001 (test_outcomes_s11_p07's docstring). With 50 bps
    of stop slippage the sale at 55.00 is 54.725 for a stop's fill only: 5472.50, commission 1.00, SEC 0.11273 + CAT
    0.0003 -> 0.11; cash 5471.39; 470.39 / 5001 = 0.0940591881..."""
    stop_slip = Schedule(slippage_bps=D("0"), stop_slippage_bps=D("50"), min_slippage_ticks=D("0"))
    assert net_return(100, S1, D("50"), END, D("55"), NO_SLIP, stop=False) == D("0.099558")
    assert net_return(100, S1, D("50"), END, D("55"), stop_slip, stop=False) == D("0.099558")
    assert net_return(100, S1, D("50"), END, D("55"), stop_slip, stop=True) == D("0.094059")
    with pytest.raises(OutcomeInvalid, match="costs nothing"):
        net_return(100, S1, D("0"), END, D("55"), NO_SLIP, stop=False)


def test_notional_shares_known_answers() -> None:
    """Whole shares, rounded down, at least one: $10,000 at 60.00 is 166.67 shares, so 166 (never 167, which would
    spend more than the notional); at 50.00, 200; $10 at 50.00 buys no whole share, so one."""
    assert notional_shares(D("10000"), D("60")) == 166
    assert notional_shares(D("10000"), D("50")) == 200
    assert notional_shares(D("10"), D("50")) == 1


def test_the_ledger_and_the_engine_name_the_same_modes_and_actions() -> None:
    assert ledger_outcome.SIM_MODES == ledger_log.SIM_MODES
    assert ledger_outcome.MEASURED == tuple(a.value for a in engine_outcomes.MEASURED)
    assert ledger_log.REQUIRED["outcome"] == ledger_outcome.FIELDS
    assert engine_outcomes.SCHEMA == ledger_outcome.SCHEMA and engine_outcomes.BASIS == ledger_outcome.BASIS
    assert ledger_outcome.MAX_HORIZON == MAX_HOLD_SESSIONS  # the bound measure() keeps to


# ------------------------------------------------------------------ mutation-style: one changed field, refused


def _at(out: dict, path: str) -> tuple[dict, str]:
    """The mapping that holds ``path`` ("paths.decision.exit.price") in an outcome, and the last key."""
    *parents, leaf = path.split(".")
    for key in parents:
        out = out[key]
    return out, leaf


def _set(path: str, value: Any) -> Callable[[dict], None]:
    def change(out: dict) -> None:
        node, leaf = _at(out, path)
        node[leaf] = value
    return change


def _drop(path: str) -> Callable[[dict], None]:
    def change(out: dict) -> None:
        node, leaf = _at(out, path)
        del node[leaf]
    return change


def _then(*changes: Callable[[dict], None]) -> Callable[[dict], None]:
    def change(out: dict) -> None:
        for c in changes:
            c(out)
    return change


def _repriced(*names: str) -> Callable[[dict], None]:
    def change(out: dict) -> None:
        reprice(out, *names)
    return change


def _fill(session: dt.date, price: str, how: str) -> dict:
    return {"session": session, "price": D(price), "how": how}


OPEN_END = CAL.open_utc(END)
MUTANTS: list[tuple[str, str, Callable[[dict], None], str]] = [
    # the record and its decision
    ("schema", "stop", _set("schema", "velocity.outcome.v0"), "is a velocity.outcome.v1 record"),
    ("extra field", "stop", _set("note", "x"), "an outcome names exactly"),
    ("security", "stop", _set("security_id", "NYSE:XYZ"), "security_id 'NYSE:XYZ' is not its decision's"),
    ("action", "stop", _set("action", "WATCH"), "action 'WATCH' is not its decision's"),
    ("as_of", "stop", _set("as_of", T - dt.timedelta(days=1)), "as_of 2026-10-14 is not its decision's"),
    ("horizon", "stop", _set("horizon", H + 1), "is 4 sessions after entry_session"),
    ("bool horizon", "stop", _set("horizon", True), "whole number of sessions"),
    ("horizon over the bound", "stop", _set("horizon", MAX_HOLD_SESSIONS + 1), "1 to 252"),
    ("basis", "stop", _set("basis", "FILLS"), "the basis of a BUY is PROPOSED_LEGS_ON_BARS"),
    ("quantity", "stop", _set("quantity", 101), "measured on its quantity"),
    ("quantity basis", "stop", _set("quantity_basis", "NOTIONAL"), "measured on its quantity"),
    ("notional quantity", "no_trade", _set("quantity", 199), "its fills at the record's quantity and costs give"),
    ("notional basis", "no_trade", _set("quantity_basis", "DECISION"), "measured on the NOTIONAL"),
    ("notional", "no_trade", _set("notional", D("20000")), "a notional of 20000 buys 400 shares"),
    ("notional gone", "no_trade", _set("notional", None), "notional is a finite Decimal"),
    ("notional zero", "no_trade", _set("notional", D("0")), "the notional is above zero"),
    ("notional on a buy", "stop", _set("notional", D("10000")), "with no notional"),
    # the calendar and the clock (DE-1)
    ("entry session", "stop", _set("entry_session", T), "is the session after 2026-10-15"),
    ("end session", "stop", _set("end_session", S3), "is 3 sessions after entry_session"),
    ("end off the calendar", "stop", _set("end_session", dt.date(2030, 1, 2)), "XNYS calendar"),
    ("measured early", "stop", _then(_set("measured_at", OPEN_END), _set("known_at", OPEN_END)),
     "before the horizon ended"),
    ("known_at", "stop", _set("known_at", CAL.close_utc(END) + dt.timedelta(seconds=1)), "known_at is measured_at"),
    ("bars after measured_at", "stop", _set("bars_known_at", CAL.close_utc(END) + dt.timedelta(days=1)),
     "no look-ahead"),
    ("bars before the end's close", "stop", _set("bars_known_at", CAL.close_utc(S3)), "no look-ahead"),
    ("bars after the vintage", "vintage", _set("bars_known_at", LOADED + dt.timedelta(seconds=1)), "no look-ahead"),
    ("text time", "stop", _set("measured_at", "2026-10-21T20:00:00+00:00"), "must be a UTC datetime"),
    ("supersedes", "stop", _set("supersedes", 7), "supersedes is the hash"),
    # the money (ADR-007)
    ("slippage", "horizon", _set("costs.slippage_bps", D("20")), "its fills at the record's quantity and costs give"),
    ("costs field missing", "stop", _drop("costs.cat_per_share"), "costs names exactly"),
    ("costs field added", "stop", _set("costs.fx", D("0")), "costs names exactly"),
    ("costs bool", "stop", _set("costs.minimum_floor", 0), "minimum_floor is a bool"),
    ("costs below zero", "stop", _set("costs.per_share", D("-0.005")), "per_share is not below zero"),
    ("return", "stop", _set("returns.decision", D("-0.010417")), "its fills at the record's quantity and costs give"),
    ("control return", "stop", _set("returns.buy_next_open", D("0.099559")), "costs give"),
    ("hold return", "stop", _set("returns.hold_to_horizon", D("0.099557")), "costs give"),
    ("7 places", "stop", _set("returns.decision", D("-0.0104180")), "rounded to 6 places"),
    ("return missing", "stop", _drop("returns.hold_to_horizon"), "returns names exactly"),
    ("float return", "stop", _set("returns.decision", -0.010418), "no floats"),
    ("non-finite price", "stop", _set("paths.decision.exit.price", D("NaN")), "no NaN"),
    ("unfilled with a return", "not_filled", _set("returns.decision", D("0.000001")), "never traded is 0"),
    ("unfilled with a fill", "not_filled", _set("paths.decision.entry", _fill(S1, "48.5", "limit")), "has no fills"),
    # the paths
    ("unknown end", "stop", _set("paths.decision.end", "TARGET"), "end is one of"),
    ("stop as horizon", "stop", _then(_set("paths.decision.end", "HORIZON"), _set("paths.decision.exit.how", "open")),
     "held to the horizon"),
    ("exit price", "stop", _set("paths.decision.exit.price", D("49.6")), "costs give"),
    ("exit after the end", "stop", _set("paths.decision.exit.session", dt.date(2026, 10, 22)), "sells from its entry"),
    ("exit before the entry", "gtc", _set("paths.decision.exit.session", S1), "sells from its entry"),
    ("entry gone", "stop", _set("paths.decision.entry", None), "entry names exactly"),
    ("unknown how", "stop", _set("paths.decision.exit.how", "market"), "how is one of"),
    ("stop sold at the open", "stop", _set("paths.decision.exit.how", "open"), "sold at the stop or through it"),
    ("horizon sold at a stop", "horizon", _set("paths.decision.exit.how", "stop"), "sold at an open"),
    ("control as a gap", "stop", _set("paths.buy_next_open.entry.how", "gap"), "next-open control buys"),
    ("control a session late", "stop", _then(_set("paths.buy_next_open.entry.session", S2), _repriced("buy_next_open")),
     "next-open control buys"),
    ("control stopped", "stop", _then(_set("paths.buy_next_open.end", "STOP"),
                                      _set("paths.buy_next_open.exit", _fill(S3, "52", "stop")),
                                      _repriced("buy_next_open")),
     "next-open control buys at"),
    ("hold control stopped", "limit", _then(_set("paths.hold_to_horizon", {
        "end": "STOP", "entry": _fill(S1, "49.5", "limit"), "exit": _fill(S2, "50", "stop")}),
        _repriced("hold_to_horizon")), "hold control holds to the horizon"),
    ("controls apart", "no_trade", _then(_set("paths.hold_to_horizon", {"end": "NOT_FILLED", "entry": None,
                                                                        "exit": None}),
                                         _set("returns.hold_to_horizon", FLAT)), "the two controls are one trade"),
    ("moo controls apart", "stop", _then(_set("paths.hold_to_horizon.exit.price", D("56")),
                                         _repriced("hold_to_horizon")), "the two controls are one trade"),
    ("no order for a buy", "not_filled", _set("paths.decision.end", "NO_ORDER"), "places an order"),
    ("an order for a no trade", "no_trade", _then(_set("paths.decision", {
        "end": "HORIZON", "entry": _fill(S1, "50", "open"), "exit": _fill(END, "55", "open")}), _repriced("decision")),
     "places no order"),
    ("entry apart from the hold control", "limit", _then(_set("paths.decision.entry.price", D("49.4")),
                                                         _repriced("decision")), "the same entry fill"),
    # the decision's legs and plan
    ("limit paid over", "limit", _then(_set("paths.decision.entry.price", D("49.6")),
                                      _set("paths.hold_to_horizon.entry.price", D("49.6")),
                                      _repriced("decision", "hold_to_horizon")), "fills at or under it"),
    ("limit at the open", "limit", _then(_set("paths.decision.entry", _fill(S1, "50", "open")),  # S1's open: agrees
                                        _set("paths.hold_to_horizon.entry", _fill(S1, "50", "open")),
                                        _repriced("decision", "hold_to_horizon")), "a buy limit at 49.5"),
    ("buy stop under", "buy_stop", _then(_set("paths.decision.entry.price", D("50.9")),
                                        _set("paths.hold_to_horizon.entry.price", D("50.9")),
                                        _repriced("decision", "hold_to_horizon")), "fills at or over it"),
    ("day entry late", "limit", _then(_set("paths.decision.entry.session", S2),
                                     _set("paths.hold_to_horizon.entry.session", S2),
                                     _repriced("decision", "hold_to_horizon")), "DAY entry fills on 2026-10-16"),
    ("entry on the last session", "gtc", _then(_set("paths.decision.entry.session", END),
                                              _set("paths.hold_to_horizon.entry.session", END),
                                              _repriced("decision", "hold_to_horizon")),
     "before the last session"),
    ("stop without a protective leg", "moo_only", _then(_set("paths.decision", {
        "end": "STOP", "entry": _fill(S1, "50", "open"), "exit": _fill(S2, "50", "stop")}), _repriced("decision")),
     "only a decision with a protective leg"),
    ("stop sold over its level", "stop", _then(_set("paths.decision.exit.price", D("49.6")), _repriced("decision")),
     "a sell stop at 49.5 sells at or under it"),
    ("time limit without a plan", "horizon", _then(_set("paths.decision.end", "TIME_LIMIT"),
                                                  _set("paths.decision.exit", _fill(S3, "52", "open")),
                                                  _repriced("decision")), "only a decision with a plan"),
    ("time limit early", "time_limit", _then(_set("paths.decision.exit", _fill(S2, "51", "open")),
                                            _repriced("decision")), "the plan's 2 sessions after its entry"),
    ("held past the time limit", "time_limit", _then(_set("paths.decision.end", "HORIZON"),
                                                    _set("paths.decision.exit", _fill(END, "55", "open")),
                                                    _repriced("decision")), "its HORIZON sale is later"),
    # Juno's outcomes review round 1: a stop never sells on the last session (DE3-3, probe P3)
    ("stop on the last session", "stop", _then(_set("paths.decision.exit.session", END), _repriced("decision")),
     "ends at its stop on 2026-10-21"),
    # paths that read one bar's open agree (DE3-4, probes P1 and P2)
    ("entry gapped under the next open", "limit", _then(_set("paths.decision.entry", _fill(S1, "40", "gap")),
                                                        _set("paths.hold_to_horizon.entry", _fill(S1, "40", "gap")),
                                                        _repriced("decision", "hold_to_horizon")),
     "buys at 2026-10-16's open at 40; the next-open control's open is 50"),
    ("sold over the end's open", "limit", _then(_set("paths.decision.exit.price", D("70")),
                                                _set("paths.hold_to_horizon.exit.price", D("70")),
                                                _repriced("decision", "hold_to_horizon")),
     "sells at 2026-10-21's open at 70; the next-open control's open is 55"),
    ("stop gapped away from its entry's open", "stop", _then(_set("paths.decision.exit", _fill(S1, "49", "gap")),
                                                             _repriced("decision")),
     "gaps on its entry's session at 49: the bar opened for it at the entry's 50"),
    ("intrabar entry's stop gapped elsewhere", "buy_stop", _then(_set("paths.decision.exit", _fill(S1, "50", "gap")),
                                                                 _repriced("decision")),
     "gaps on its entry's session at 50: the bar opened for it at the entry's 51"),
    # Juno's outcomes review round 2, R2-3 (mutant L5): the hold control alone sold over the end's open; the decision
    # path (a STOP on S1) is untouched, so only _agree's check of the hold control catches it
    ("hold control sold over the end's open", "buy_stop", _then(_set("paths.hold_to_horizon.exit.price", D("70")),
                                                                _repriced("hold_to_horizon")),
     "paths.hold_to_horizon sells at 2026-10-21's open at 70; the next-open control's open is 55"),
    # a measured outcome is not censored (DE3-1)
    ("measured with a censoring", "stop", _set("censored", {"reason": "MISSING_BAR", "detail": "x",
                                                            "last_bar_session": END}), "is not censored"),
    ("measured called censored", "stop", _set("status", "CENSORED"), "has no quantity"),
    ("unknown status", "stop", _set("status", "PARTIAL"), "the status is one of"),
    ("no bars read", "stop", _set("bars_known_at", None), "bars_known_at is a UTC datetime"),
]


@pytest.mark.parametrize("label, name, change, words", MUTANTS, ids=[m[0] for m in MUTANTS])
def test_a_changed_outcome_is_refused_and_nothing_is_written(tmp_path: Path, label: str, name: str,
                                                            change: Callable[[dict], None], words: str) -> None:
    record, out = built(name)
    changed = copy.deepcopy(out)
    change(changed)
    assert repr(changed) != repr(out), f"{label}: the mutant changed nothing"  # repr: 0 is not False
    with ledger(tmp_path, record) as log:
        before = (tmp_path / "ledger.jsonl").read_bytes()
        with pytest.raises(LedgerRefused, match=words):
            log.append("outcome", changed, now=CAL.close_utc(END))
        assert (tmp_path / "ledger.jsonl").read_bytes() == before and len(list(log.records())) == 1
        log.append("outcome", out, now=CAL.close_utc(END))  # the unchanged record still appends


def test_an_outcome_relabelled_to_another_decision_is_refused(tmp_path: Path) -> None:
    """Two decisions on different securities: an outcome names its own decision, never one whose record differs."""
    first, out = built("stop")
    other = journal.decision_record(Proposal("other", T, "NASDAQ:AAPL", Action.BUY, (Reason("TEST", "t"),),
                                             legs=(MOO_100, STP_495)), journal.RunStamp("BACKTEST", "test.v1"),
                                    created_at=CAL.close_utc(T), portfolio_state_ref=None)
    with ledger(tmp_path, first, other) as log:
        with pytest.raises(LedgerRefused, match="outcome of other: the outcome's security_id"):
            log.append("outcome", {**out, "decision_id": "other"}, now=CAL.close_utc(END))
        with pytest.raises(LedgerRefused, match="outcome for unknown decision nobody"):
            log.append("outcome", {**out, "decision_id": "nobody"}, now=CAL.close_utc(END))


def test_a_hold_is_never_measured_on_legs(tmp_path: Path) -> None:
    """A HOLD is measured on its position (``HELD_ON_BARS``; S11-P12, DE3-2 (b), in ``test_held_outcomes_s11_p12``):
    a NO TRADE's outcome relabelled HOLD is refused, even bound to its decision. 2026-11-26: it was refused as "not
    measured yet" until DE3-2 (b) was built."""
    hold = decision(Action.HOLD, legs=(), decision_id="held")
    _, out = built("no_trade", decision_id="held")
    with ledger(tmp_path, hold) as log, pytest.raises(LedgerRefused, match="the basis of a HOLD is HELD_ON_BARS"):
        log.append("outcome", {**out, "action": "HOLD"}, now=CAL.close_utc(END))


def test_a_vintage_is_read_only_in_dev_and_backtest() -> None:
    """J1 (Juno's S11-P09 review): paper and live never read with a vintage, so their outcomes never carry one."""
    proposal = Proposal("paper", T, SID, Action.BUY, (Reason("TEST", "t"),), legs=(MOO_100, STOP_45))
    paper = journal.decision_record(proposal, journal.RunStamp("PAPER", "test.v1"), created_at=CAL.close_utc(T),
                                    portfolio_state_ref=None)
    plain = measure(paper, view_at(store_with()), CAL, H, NO_SLIP)
    check_outcome(plain, stored(paper))
    with pytest.raises(OutcomeRefused, match="a PAPER decision is never measured with a vintage"):
        measure(paper, view_at(store_with(), vintage=LOADED), CAL, H, NO_SLIP)
    with pytest.raises(OutcomeInvalid, match="only a DEV or BACKTEST run reads with a vintage"):
        check_outcome({**plain, "vintage": LOADED}, stored(paper))


def test_an_outcome_is_never_written_before_it_was_measured(tmp_path: Path) -> None:
    """The record's own measured_at is at or after its horizon's close (check_outcome); the ledger also holds it to
    the time it is written, so a record dated ahead (a wrong clock, a hand-built one) never lands before its horizon."""
    record, out = built("stop")
    with ledger(tmp_path, record) as log:
        with pytest.raises(LedgerRefused, match="before it was measured"):
            log.append("outcome", out, now=CAL.close_utc(END) - dt.timedelta(seconds=1))
        with pytest.raises(LedgerRefused, match="before it was measured"):
            log.append("outcome", out, now=CAL.close_utc(S1))
        log.append("outcome", out, now=CAL.close_utc(END))


def test_the_builder_refuses_what_it_cannot_measure_whole() -> None:
    """A trailing stop's first close that is not OK sets every level of the stop: refused, as a window bar is; a window
    off the exchange calendar is OutcomeRefused, so a batch can skip and count it (never a raw calendar error)."""
    suspect = store_with({d: p for d, p in PRICES.items() if d != T})
    suspect.add([bar(T, *PRICES[T]).with_quality("SUSPECT")])
    with pytest.raises(OutcomeRefused, match="trailing stop starts from, 2026-10-15, is SUSPECT") as refused:
        measure(decision(legs=(MOO_100, TRAIL_2)), view_at(suspect), CAL, H, NO_SLIP)
    assert refused.value.reason == "BAR_NOT_OK"  # censorable (DE3-1)
    measure(decision(legs=(MOO_100, STOP_45)), view_at(suspect), CAL, H, NO_SLIP)  # a fixed stop does not read it
    last = journal.decision_record(Proposal("late", CAL.last_session, SID, Action.NO_TRADE, (Reason("TEST", "t"),)),
                                   journal.RunStamp("BACKTEST", "test.v1"), created_at=CAL.close_utc(T),
                                   portfolio_state_ref=None)
    with pytest.raises(OutcomeRefused, match="not on the XNYS calendar") as refused:
        measure(last, view_at(store_with()), CAL, H, NO_SLIP)
    assert refused.value.reason is None  # a defect, never censored


def test_an_unreadable_current_outcome_is_named_not_mistaken(tmp_path: Path) -> None:
    """A current outcome whose measured_at cannot be read (not one this code writes: an older or repaired ledger) is
    named as such, never reported as a re-measure that was not later."""
    record, out = built("stop")
    with ledger(tmp_path, record) as log:
        one = log.append("outcome", out, now=CAL.close_utc(END))
        log._outcomes[(one["decision_id"], H)] = {**one, "measured_at": None}  # stands in for such a record
        later = measure(record, view_at(store_with(), dt.date(2026, 10, 23)), CAL, H, NO_SLIP, supersedes=one["hash"])
        with pytest.raises(LedgerRefused, match="has no readable measured_at"):
            log.append("outcome", later, now=CAL.close_utc(dt.date(2026, 10, 23)))


# ------------------------------------------------------------------ one outcome per decision and horizon


def test_one_outcome_per_decision_and_horizon_and_a_re_measure_supersedes_it(tmp_path: Path) -> None:
    """END's bar is corrected a day later (80.00): a re-measure then differs, and it is written only naming the current
    outcome's hash, measured later. Another horizon of the same decision is its own outcome. Reopened, the rule
    holds."""
    record = decision(legs=(MOO_100, STOP_45))
    late = CAL.close_utc(END) + dt.timedelta(days=1)
    store = store_with()
    first = measure(record, view_at(store), CAL, H, NO_SLIP)
    store.add([bar(END, "80", "81", "79", "80", known_at=late)])
    path = tmp_path / "ledger.jsonl"
    with ledger(tmp_path, record) as log:
        with pytest.raises(LedgerRefused, match="supersedes nothing"):
            log.append("outcome", {**first, "supersedes": "a" * 64}, now=CAL.close_utc(END))
        one = log.append("outcome", first, now=CAL.close_utc(END))
        friday = dt.date(2026, 10, 23)
        again = measure(record, view_at(store, friday), CAL, H, NO_SLIP)
        assert again["returns"] != first["returns"] and again["paths"]["decision"]["exit"]["price"] == D("80")
        with pytest.raises(LedgerRefused, match="one per decision and horizon"):
            log.append("outcome", again, now=CAL.close_utc(friday))
        with pytest.raises(LedgerRefused, match="one per decision and horizon"):
            log.append("outcome", {**again, "supersedes": "b" * 64}, now=CAL.close_utc(friday))
        same_time = measure(record, view_at(store), CAL, H, NO_SLIP, supersedes=one["hash"])
        with pytest.raises(LedgerRefused, match="is measured after the outcome it supersedes"):
            log.append("outcome", same_time, now=CAL.close_utc(friday))
        two = log.append("outcome", measure(record, view_at(store, friday), CAL, H, NO_SLIP, supersedes=one["hash"]),
                         now=CAL.close_utc(friday))
        monday = dt.date(2026, 10, 26)
        with pytest.raises(LedgerRefused, match="one per decision and horizon"):  # the first is no longer current
            log.append("outcome", measure(record, view_at(store, monday), CAL, H, NO_SLIP, supersedes=one["hash"]),
                       now=CAL.close_utc(monday))
        shorter = log.append("outcome", measure(record, view_at(store, S3), CAL, 2, NO_SLIP), now=CAL.close_utc(S3))
        assert shorter["horizon"] == 2 and shorter["supersedes"] is None
    with AppendLog.open(path, mode="BACKTEST") as log:
        assert [r["seq"] for r in log.records("outcome")] == [one["seq"], two["seq"], shorter["seq"]]
        with pytest.raises(LedgerRefused, match="one per decision and horizon"):
            log.append("outcome", measure(record, view_at(store, monday), CAL, H, NO_SLIP, supersedes=one["hash"]),
                       now=CAL.close_utc(monday))
        log.append("outcome", measure(record, view_at(store, monday), CAL, H, NO_SLIP, supersedes=two["hash"]),
                   now=CAL.close_utc(monday))


def test_a_backtest_on_history_loaded_later_reads_bars_known_after_measured_at(tmp_path: Path) -> None:
    """DATA_CONTRACTS rule 1's exception: a backtest on history loaded later reads with the load time as its vintage,
    so its bars were known after measured_at, and before the vintage. The record says so, and the ledger takes it;
    the same bars without the vintage are a look-ahead."""
    loaded = LOADED - dt.timedelta(days=1)
    store = store_with(prices={}, extra=tuple(bar(d, *p, known_at=loaded) for d, p in PRICES.items()))
    record = decision()
    out = measure(record, view_at(store, vintage=LOADED), CAL, H, NO_SLIP)
    assert out["measured_at"] < out["bars_known_at"] == loaded < out["vintage"] == LOADED
    with ledger(tmp_path, record) as log:
        log.append("outcome", out, now=CAL.close_utc(END))
    with pytest.raises(OutcomeInvalid, match="no look-ahead"):
        check_outcome({**out, "vintage": None}, stored(record))
