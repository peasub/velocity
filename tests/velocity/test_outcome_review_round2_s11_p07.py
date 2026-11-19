"""Juno's S11-P07 outcomes review, round 2 (docs/reviews/S11-P07_REVIEW_OUTCOMES_ROUND2_2026-11-19.md): its fixes.

- R2-1 (P2), fix (a): a censoring keeps the decision's own path when the bars before the window's first missing or
  not-OK session already fix it (a stop or time limit sold before it, an entry that ended unfilled), so a stop-out's
  loss before a halt or a delisting is never dropped. The ledger prices it again, under the same cost floor outside
  DEV and BACKTEST. A path still waiting or held at that session is not known, and is not kept.
- R2-2 (P3): a bar pulled before its own session closed (flagged LOOK_AHEAD) does not count for a censoring's
  ``last_bar_session`` and ``bars_known_at``, so ``censor`` never builds a record the ledger refuses, and a censoring
  can always be built. Neither of Juno's two options: (i) would drop the ledger's lower bound, which now also guards a
  kept path's prices; (ii), "not yet", could wait forever when no pull after the close comes (Kai's own review).
- R2-4 (P3): outside DEV and BACKTEST a ``MISSING_BAR`` censoring never follows a measured outcome of its decision
  and horizon, directly or after another censoring.

R2-3 is one line in ``test_outcome_ledger_s11_p07.MUTANTS``. The market is ``test_outcomes_s11_p07``'s: decided at
Thursday 2026-10-15's close, 3 sessions from Friday 10-16 (S1) to Wednesday 10-21 (END).

Hand arithmetic, no slippage (NO_SLIP), as in ``test_outcomes_s11_p07``: buy 100 at 50.00, outlay 5001.00.
- A stop at 45.00 sold on S1 (S1 trades down to 40): 4500.00, commission 1.00, SEC 0.0927 + CAT 0.0003 -> 0.09;
  cash 4498.91. Net: -502.09 / 5001 = -0.1003979204... -> -0.100398 (Juno's probe Q2).
- The plan's time limit of 1 session, sold at S2's open, 51.00: 5100.00, commission 1.00, SEC 0.10506 + CAT 0.0003
  -> 0.11; cash 5098.89. Net: 97.89 / 5001 = 0.0195740851... -> 0.019574.
"""

from __future__ import annotations

import copy
import datetime as dt
from dataclasses import asdict
from decimal import Decimal as D
from pathlib import Path
from typing import Any, Callable

import pytest
from test_outcome_ledger_s11_p07 import _fill, _set, _then, ledger
from test_outcome_review_s11_p07 import (LIMIT_UNDER_TRAIL, MONDAY, ROOT, _paper_ledger,  # noqa: F401 (a fixture)
                                         paper)
from test_outcomes_s11_p07 import (CAL, END, H, MOO_100, NO_SLIP, PRICES, S1, S2, S3, SID, STOP_45, T, bar, decision,
                                   store_with, view_at)

from velocity.engine import journal
from velocity.engine.costs import Schedule
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.outcomes import OutcomeRefused, censor, measure
from velocity.ledger import AppendLog, LedgerRefused
from velocity.ledger.outcome import FLAT, MONEY, net_return
from velocity.orchestrator.types import Action, ExitPlan, Leg, Proposal, Reason

FRIDAY = dt.date(2026, 10, 23)
CRASH = {**PRICES, S1: ("50", "52", "40", "51")}  # S1 trades down to 40: the stop at 45 sells there


def without(prices: dict, *sessions: dt.date) -> dict:
    return {d: p for d, p in prices.items() if d not in sessions}


def through(prices: dict, last: dt.date) -> dict:
    """The bars up to ``last``: a delisting, where the data stops."""
    return {d: p for d, p in prices.items() if d <= last}


def with_suspect(prices: dict, session: dt.date):
    """A store of ``prices`` whose bar on ``session`` is not OK."""
    store = store_with(without(prices, session))
    store.add([bar(session, *prices[session]).with_quality("SUSPECT")])
    return store


def kept(out: dict) -> dict | None:
    return out["censored"]["decision"]


GTC_48 = Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("48.5"), tif=TimeInForce.GTC)
DAY_48 = Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("48.5"))
BUY_STOP_51 = Leg("entry", Side.BUY, Kind.STOP, 100, stop=D("51"))
STOP_505 = Leg("protective", Side.SELL, Kind.STOP, 100, stop=D("50.5"))
TRAIL_2 = Leg("protective", Side.SELL, Kind.TRAILING_STOP, 100, trail=D("2"))
ONE_SESSION = ExitPlan("exit.v1", 1, True)
TRAIL_DOWN_S3 = {**PRICES, S3: ("52", "54", "49.8", "53")}  # the trailing stop at 50 sells on S3 (test_outcomes)


# ------------------------------------------------------------------ R2-1: the decision path the bars already fix


@pytest.mark.parametrize("prices, last_bar", [(without(CRASH, S3), END), (through(CRASH, S1), S1)],
                         ids=["halted on S3", "delisted after S1"])
def test_a_stop_out_before_a_halt_or_a_delisting_keeps_its_loss_known_answer(tmp_path: Path, prices: dict,
                                                                             last_bar: dt.date) -> None:
    """Juno's probe Q2: the stop at 45 sells on S1 (-0.100398, the module docstring), then S3 has no bar (a halt) or
    the data stops after S1 (a delisting). The censoring keeps the decision's own path and loss; its controls, held to
    the end, stay null. The ledger takes it, and a reopen keeps it."""
    record = decision()
    out = censor(record, view_at(store_with(prices)), CAL, H, NO_SLIP)
    assert out["status"] == "CENSORED" and out["censored"]["reason"] == "MISSING_BAR"
    assert out["censored"]["last_bar_session"] == last_bar
    assert kept(out) == {"end": "STOP", "entry": {"session": S1, "price": D("50"), "how": "open"},
                         "exit": {"session": S1, "price": D("45"), "how": "stop"}, "return": D("-0.100398")}
    assert out["quantity"] == 100 and out["quantity_basis"] == "DECISION" and Schedule(**out["costs"]) == NO_SLIP
    assert out["returns"] is None and out["paths"] is None and out["notional"] is None
    with ledger(tmp_path, record) as log:
        written = log.append("outcome", out, now=CAL.close_utc(END))
    with AppendLog.open(tmp_path / "ledger.jsonl", mode="BACKTEST") as log:
        (stored,) = log.records("outcome")
    assert stored == written and stored["censored"]["decision"]["return"] == "-0.100398"


# name -> (legs, plan, the full prices, the sessions taken out, the session flagged not OK, how the path ends)
FIXED: dict[str, tuple[tuple, ExitPlan | None, dict, tuple, dt.date | None, str]] = {
    "stop, then no S2": ((MOO_100, STOP_45), None, CRASH, (S2,), None, "STOP"),
    "stop, then S3 not OK": ((MOO_100, STOP_45), None, CRASH, (), S3, "STOP"),
    "time limit, then no S3": ((MOO_100, STOP_45), ONE_SESSION, PRICES, (S3,), None, "TIME_LIMIT"),
    "time limit, then END not OK": ((MOO_100, STOP_45), ONE_SESSION, PRICES, (), END, "TIME_LIMIT"),
    "trailing stop on S3, then no END": ((MOO_100, TRAIL_2), None, TRAIL_DOWN_S3, (END,), None, "STOP"),
    "intrabar entry's stop, then no S2": ((BUY_STOP_51, STOP_505), None, PRICES, (S2,), None, "STOP"),
    "DAY limit unfilled, then no S2": ((DAY_48, STOP_45), None, PRICES, (S2,), None, "NOT_FILLED"),
    "GTC limit unfilled, then no END": ((GTC_48, STOP_45), None, PRICES, (END,), None, "NOT_FILLED"),
}


@pytest.mark.parametrize("name", list(FIXED))
def test_the_kept_path_is_the_one_measure_finds_on_the_whole_data(tmp_path: Path, name: str) -> None:
    """Each decision path ends before the gap, so the bars before it fix the path: the censoring keeps exactly the
    decision path and return ``measure`` finds when no bar is missing (one fill walk, ``_trade``), and the ledger
    prices it again and takes it. The time limit's 0.019574 is worked in the module docstring."""
    legs, plan, prices, gone, flagged, end = FIXED[name]
    record = decision(legs=legs, plan=plan)
    whole = measure(record, view_at(store_with(prices)), CAL, H, NO_SLIP)
    store = with_suspect(without(prices, *gone), flagged) if flagged else store_with(without(prices, *gone))
    out = censor(record, view_at(store), CAL, H, NO_SLIP)
    assert out["censored"]["reason"] == ("BAR_NOT_OK" if flagged else "MISSING_BAR")
    assert kept(out) == {**whole["paths"]["decision"], "return": whole["returns"]["decision"]}
    assert kept(out)["end"] == end
    if end == "TIME_LIMIT":
        assert kept(out)["return"] == D("0.019574")
    with ledger(tmp_path, record) as log:
        log.append("outcome", out, now=CAL.close_utc(END))


# name -> (action, legs, the prices with the gap, the session flagged not OK); the path waits to buy or holds at the
# gap, or has no stop to work
OPEN: dict[str, tuple[Action, tuple, dict, dt.date | None]] = {
    "held through the gap": (Action.BUY, (MOO_100, STOP_45), without(PRICES, S2), None),
    "delisted while held": (Action.BUY, (MOO_100, STOP_45), through(PRICES, S1), None),
    # read as OK, S2's bar would let the trailing stop sell on S3, a path the ledger would take
    "held through a bar not OK": (Action.BUY, (MOO_100, TRAIL_2), TRAIL_DOWN_S3, S2),
    "a GTC limit that may have filled in the gap": (Action.BUY, (GTC_48, STOP_45), without(PRICES, S2), None),
    "a market-on-open entry's own session missing": (Action.BUY, (MOO_100, STOP_45), without(PRICES, S1), None),
    "a trailing stop with no first close": (Action.BUY, (MOO_100, TRAIL_2), without(TRAIL_DOWN_S3, T, END), None),
    "a bracket the simulator refuses": (Action.BUY, LIMIT_UNDER_TRAIL, without(PRICES, S3), None),
    "a NO TRADE (its own return is 0 by its action)": (Action.NO_TRADE, (), without(PRICES, S2), None),
}


@pytest.mark.parametrize("name", list(OPEN))
def test_a_path_the_bars_do_not_fix_is_not_kept(tmp_path: Path, name: str) -> None:
    """A path that waits to buy or holds at the first missing or not-OK session could have ended anywhere after it:
    not known, so nothing is kept, and the censoring has no money at all (DE3-1's record)."""
    action, legs, prices, flagged = OPEN[name]
    record = decision(action, legs=legs)
    store = with_suspect(prices, flagged) if flagged else store_with(prices)
    out = censor(record, view_at(store), CAL, H, NO_SLIP)
    assert kept(out) is None and all(out[k] is None for k in MONEY)
    with ledger(tmp_path, record) as log:
        log.append("outcome", out, now=CAL.close_utc(END))


def _repriced_kept(out: dict) -> None:
    """The kept path's return priced again from its (changed) fills, so a test reaches the check after the money's."""
    path = out["censored"]["decision"]
    if path["entry"] is None:
        path["return"] = FLAT
        return
    bought, sold = path["entry"], path["exit"]
    path["return"] = net_return(out["quantity"], bought["session"], bought["price"], sold["session"], sold["price"],
                                Schedule(**out["costs"]), stop=path["end"] == "STOP")


KEPT_MUTANTS: list[tuple[str, Callable[[dict], None], str]] = [
    ("return", _set("censored.decision.return", D("-0.100397")),
     "censored.decision.return is -0.100397, but its fills at the record's quantity and costs give -0.100398"),
    ("7 places", _set("censored.decision.return", D("-0.1003980")), "rounded to 6 places"),
    ("float return", _set("censored.decision.return", -0.100398), "no floats"),
    ("sold over its stop", _then(_set("censored.decision.exit.price", D("46")), _repriced_kept),
     "a sell stop at 45 sells at or under it"),
    ("held to the horizon", _then(_set("censored.decision.end", "HORIZON"),
                                  _set("censored.decision.exit", _fill(END, "55", "open")), _repriced_kept),
     "censored.decision.end is one of STOP, TIME_LIMIT, NOT_FILLED"),
    ("a stop on the last session", _then(_set("censored.decision.exit.session", END), _repriced_kept),
     "ends at its stop on 2026-10-21"),
    ("sold after the last bar", _then(_set("censored.last_bar_session", S1),
                                      _set("censored.decision.exit.session", S2), _repriced_kept),
     "sells on 2026-10-19, after the newest session with a bar, 2026-10-16"),
    ("no bar at all", _then(_set("censored.last_bar_session", None), _set("bars_known_at", None)),
     "last_bar_session is at or after entry_session"),
    ("stop gapped away from its entry's open", _then(_set("censored.decision.exit", _fill(S1, "44", "gap")),
                                                     _repriced_kept),
     "censored.decision's stop gaps on its entry's session at 44: the bar opened for it at the entry's 50"),
    ("a limit fill for a market-on-open entry", _then(_set("censored.decision.entry.how", "limit"), _repriced_kept),
     "a market-on-open entry fills at the open"),
    ("a time limit without a plan", _then(_set("censored.decision.end", "TIME_LIMIT"),
                                          _set("censored.decision.exit", _fill(S2, "51", "open")),
                                          _repriced_kept),
     "only a decision with a plan ends at its time limit"),
    ("an unfilled market-on-open entry", _set("censored.decision", {"end": "NOT_FILLED", "entry": None, "exit": None,
                                                                    "return": FLAT}),
     "a market-on-open entry fills at entry_session's open whenever that bar is known"),
    ("unfilled with a return", _set("censored.decision", {"end": "NOT_FILLED", "entry": None, "exit": None,
                                                          "return": D("0.000001")}), "never traded is 0"),
    ("extra field", _set("censored.decision.note", "x"), "censored.decision names exactly"),
    ("no return", lambda out: out["censored"]["decision"].pop("return"), "censored.decision names exactly"),
    ("another quantity", _set("quantity", 101), "measured on its decision's quantity \\(100\\): DECISION"),
    ("the notional's basis", _set("quantity_basis", "NOTIONAL"), "measured on its decision's quantity"),
    ("no quantity", _set("quantity", None), "measured on its decision's quantity"),
    ("no costs", _set("costs", None), "costs names exactly"),
    ("a control's returns", _set("returns", {"decision": D("-0.100398")}), "has no returns: its controls are never"),
    ("a control's paths", _set("paths", {}), "has no paths"),
    ("a notional", _set("notional", D("10000")), "has no notional"),
]


@pytest.mark.parametrize("label, change, words", KEPT_MUTANTS, ids=[m[0] for m in KEPT_MUTANTS])
def test_a_changed_kept_path_is_refused_and_nothing_is_written(tmp_path: Path, label: str,
                                                              change: Callable[[dict], None], words: str) -> None:
    """Each change to the kept path of probe Q2's censoring (halted on S3) is refused by the check named, as a changed
    measured path is (``test_outcome_ledger_s11_p07.MUTANTS``); the unchanged record still appends."""
    record = decision()
    out = censor(record, view_at(store_with(without(CRASH, S3))), CAL, H, NO_SLIP)
    changed = copy.deepcopy(out)
    change(changed)
    assert repr(changed) != repr(out), f"{label}: the mutant changed nothing"
    with ledger(tmp_path, record) as log:
        before = (tmp_path / "ledger.jsonl").read_bytes()
        with pytest.raises(LedgerRefused, match=words):
            log.append("outcome", changed, now=CAL.close_utc(END))
        assert (tmp_path / "ledger.jsonl").read_bytes() == before
        log.append("outcome", out, now=CAL.close_utc(END))


STOP_OUT = {"end": "STOP", "entry": _fill(S1, "50", "open"), "exit": _fill(S1, "45", "stop"), "return": D("-0.100398")}


def _keeping(out: dict, path: dict = STOP_OUT) -> dict:
    """``out`` given a kept decision path (the stop-out's by default) it may not have: the ledger is the one to refuse
    it."""
    return {**out, "quantity": 100, "quantity_basis": "DECISION", "costs": asdict(NO_SLIP),
            "censored": {**out["censored"], "decision": copy.deepcopy(path)}}


def test_only_a_buy_censored_for_a_bar_keeps_a_path(tmp_path: Path) -> None:
    """A NO TRADE's own return is 0 by its action, and a refused bracket has no path the simulator would walk: a
    censoring of either that claims a kept path is refused."""
    no_trade = decision(Action.NO_TRADE, legs=(), decision_id="no-trade")
    bracket = decision(legs=LIMIT_UNDER_TRAIL, decision_id="bracket")
    flat = censor(no_trade, view_at(store_with(without(CRASH, S3))), CAL, H, NO_SLIP)
    refused = censor(bracket, view_at(store_with()), CAL, H, NO_SLIP)
    assert refused["censored"]["reason"] == "BRACKET_REFUSED" and kept(refused) is None
    with ledger(tmp_path, no_trade, bracket) as log:
        with pytest.raises(LedgerRefused, match="only a decision with an entry leg keeps its path"):
            log.append("outcome", _keeping(flat), now=CAL.close_utc(END))
        with pytest.raises(LedgerRefused, match="only a censoring for a bar .* keeps its decision's path"):
            log.append("outcome", _keeping(refused), now=CAL.close_utc(END))
        log.append("outcome", flat, now=CAL.close_utc(END))
        log.append("outcome", refused, now=CAL.close_utc(END))


def test_a_kept_path_the_bars_could_not_fix_is_refused(tmp_path: Path) -> None:
    """Two kept paths no genuine censoring builds, which the ledger can tell from the record. A GTC entry is unfilled
    only once every session before the last is known (no entry starts on the last), so with data that stops after S1
    its path is not known. A sale on end_session means every bar of the window was read, so the window was
    measurable: here a 3-session time limit sold at END's open, past S2's bar that is not OK."""
    gtc = decision(legs=(GTC_48, STOP_45), decision_id="gtc")
    held = decision(plan=ExitPlan("exit.v1", 3, True), decision_id="held")
    stopped = censor(gtc, view_at(store_with(through(PRICES, S1))), CAL, H, NO_SLIP)
    flagged = censor(held, view_at(with_suspect(PRICES, S2)), CAL, H, NO_SLIP)
    assert kept(stopped) is None and kept(flagged) is None
    unfilled = {"end": "NOT_FILLED", "entry": None, "exit": None, "return": FLAT}
    at_end = {"end": "TIME_LIMIT", "entry": _fill(S1, "50", "open"), "exit": _fill(END, "55", "open"),
              "return": net_return(100, S1, D("50"), END, D("55"), NO_SLIP, stop=False)}
    with ledger(tmp_path, gtc, held) as log:
        with pytest.raises(LedgerRefused, match="a GTC entry is unfilled only once every session to 2026-10-20 is "
                                                "known: the newest session with a bar is 2026-10-16"):
            log.append("outcome", _keeping(stopped, unfilled), now=CAL.close_utc(END))
        with pytest.raises(LedgerRefused, match="censored.decision sells on 2026-10-21, the last session"):
            log.append("outcome", _keeping(flagged, at_end), now=CAL.close_utc(END))
        log.append("outcome", stopped, now=CAL.close_utc(END))
        log.append("outcome", flagged, now=CAL.close_utc(END))


def test_outside_dev_and_backtest_a_kept_path_is_never_cheaper_than_its_run(tmp_path: Path, paper: Any) -> None:
    """The floor that holds for a measured outcome (DE3-5) holds for a kept path: priced with no slippage it is
    refused in PAPER, naming every cheaper field; with no config_loaded record of the decision's settings it is
    refused (fail closed); priced with the run's own schedule it appends. censor has no default schedule, so a
    writer always names the run's. A censoring that keeps no path needs no floor, so a stray cost is refused for
    what it is, not for a missing config."""
    settings, record = paper
    schedule = Schedule.from_settings(settings)
    view = view_at(store_with(without(CRASH, S3)))
    cheap, own = censor(record, view, CAL, H, NO_SLIP), censor(record, view, CAL, H, schedule)
    assert kept(cheap)["end"] == kept(own)["end"] == "STOP" and kept(own)["return"] < kept(cheap)["return"]
    with pytest.raises(TypeError, match="schedule"):
        censor(record, view, CAL, H)  # type: ignore[call-arg]
    held = censor(record, view_at(store_with(without(PRICES, S2))), CAL, H, schedule)
    assert kept(held) is None
    with _paper_ledger(tmp_path / "none", record, None) as log:
        with pytest.raises(LedgerRefused, match="no config_loaded record of its decision's settings"):
            log.append("outcome", own, now=CAL.close_utc(END))
        with pytest.raises(LedgerRefused, match="a CENSORED outcome has no costs: nothing was measured"):
            log.append("outcome", {**held, "costs": asdict(schedule)}, now=CAL.close_utc(END))
    with _paper_ledger(tmp_path, record, settings.loaded_record()) as log:
        before = (tmp_path / "paper.jsonl").read_bytes()
        with pytest.raises(LedgerRefused, match="cheaper than its run's schedule in slippage_bps, stop_slippage_bps, "
                                                "min_slippage_ticks"):
            log.append("outcome", cheap, now=CAL.close_utc(END))
        assert (tmp_path / "paper.jsonl").read_bytes() == before
        log.append("outcome", own, now=CAL.close_utc(END))


# ------------------------------------------------------------------ R2-2: a bar stored before its session closed


def test_a_bar_pulled_before_its_close_never_blocks_a_censoring(tmp_path: Path) -> None:
    """Juno's probe Q7: END's bar was pulled at 19:00 UTC, an hour before the close, so the LOOK_AHEAD gate flagged it
    SUSPECT, and measure refuses it (BAR_NOT_OK). That bar does not count as the last one: the censoring names S3, the
    newest bar known after its close, and the ledger takes it, even if no pull after the close ever comes (a stock
    delisted at that close: a later censor still builds). When the pull after the close does come, the outcome is
    measured and supersedes the censoring."""
    early = bar(END, *PRICES[END], known_at=CAL.close_utc(END) - dt.timedelta(hours=1)).with_quality("SUSPECT")
    store = store_with(without(PRICES, END), extra=(early,))
    record = decision()
    with pytest.raises(OutcomeRefused) as refused:
        measure(record, view_at(store), CAL, H, NO_SLIP)
    assert refused.value.reason == "BAR_NOT_OK"
    out = censor(record, view_at(store), CAL, H, NO_SLIP)
    assert out["censored"]["reason"] == "BAR_NOT_OK" and "2026-10-21 (SUSPECT)" in out["censored"]["detail"]
    assert out["censored"]["last_bar_session"] == S3 and out["bars_known_at"] == CAL.close_utc(S3)
    never = censor(record, view_at(store_with(without(PRICES, END), extra=(early,)), MONDAY), CAL, H, NO_SLIP)
    assert never["censored"]["last_bar_session"] == S3
    with ledger(tmp_path, record) as log:
        one = log.append("outcome", out, now=CAL.close_utc(END))
        store.add([bar(END, *PRICES[END], known_at=CAL.close_utc(END) + dt.timedelta(hours=2))])
        two = log.append("outcome", measure(record, view_at(store, FRIDAY), CAL, H, NO_SLIP, supersedes=one["hash"]),
                         now=CAL.close_utc(FRIDAY))
    assert two["status"] == "MEASURED"


def test_an_early_bar_does_not_count_as_the_last_one(tmp_path: Path) -> None:
    """Only a bar pulled before its own close is left out of last_bar_session and bars_known_at: an early bar on S3
    leaves END the last bar (Q7's second case); an early END bar with a correction of S1 known after END's close
    leaves S3 the last bar, and the correction's time the newest known_at. Both append."""
    early_s3 = bar(S3, *PRICES[S3], known_at=CAL.close_utc(S3) - dt.timedelta(hours=1)).with_quality("SUSPECT")
    early_end = bar(END, *PRICES[END], known_at=CAL.close_utc(END) - dt.timedelta(hours=1)).with_quality("SUSPECT")
    corrected = CAL.close_utc(END) + dt.timedelta(hours=1)
    s3 = store_with(without(PRICES, S3), extra=(early_s3,))
    end = store_with(without(PRICES, END), extra=(early_end, bar(S1, "50", "52", "49", "51.5", known_at=corrected)))
    first, second = decision(decision_id="s3"), decision(decision_id="end")
    with ledger(tmp_path, first, second) as log:
        one = censor(first, view_at(s3), CAL, H, NO_SLIP)
        assert one["censored"]["last_bar_session"] == END and one["bars_known_at"] == CAL.close_utc(END)
        log.append("outcome", one, now=CAL.close_utc(END))
        two = censor(second, view_at(end, FRIDAY), CAL, H, NO_SLIP)
        assert two["censored"]["last_bar_session"] == S3 and two["bars_known_at"] == corrected
        log.append("outcome", two, now=CAL.close_utc(FRIDAY))


# ------------------------------------------------------------------ R2-4: no MISSING_BAR censoring over a measure


TUESDAY = dt.date(2026, 10, 27)
REFUSED_MISSING = "a MISSING_BAR censoring of paper at 3 sessions cannot follow its measured outcome in PAPER"


def test_outside_dev_and_backtest_a_missing_bar_never_censors_a_measured_outcome(tmp_path: Path, paper: Any) -> None:
    """Juno's probe Q3 in PAPER: the store is append-only and PAPER reads with no vintage, so a bar measure read is
    still there; a MISSING_BAR censoring after the measured outcome can only come from another data folder or a hand,
    and is refused. A bar flagged later (BAR_NOT_OK) still supersedes it, but a MISSING_BAR censoring after that one
    is refused too (two steps; Kai's own review), after a reopen as well."""
    settings, record = paper
    schedule = Schedule.from_settings(settings)
    store = store_with()
    other = store_with(without(PRICES, S2))  # another data folder, with no bar on 10-19
    with _paper_ledger(tmp_path, record, settings.loaded_record()) as log:
        one = log.append("outcome", measure(record, view_at(store), CAL, H, schedule), now=CAL.close_utc(END))
        gone = censor(record, view_at(other, FRIDAY), CAL, H, schedule, supersedes=one["hash"])
        assert gone["censored"]["reason"] == "MISSING_BAR"
        before = (tmp_path / "paper.jsonl").read_bytes()
        with pytest.raises(LedgerRefused, match=REFUSED_MISSING):
            log.append("outcome", gone, now=CAL.close_utc(FRIDAY))
        assert (tmp_path / "paper.jsonl").read_bytes() == before
        flag = bar(S3, *PRICES[S3], known_at=CAL.close_utc(MONDAY) - dt.timedelta(hours=1)).with_quality("SUSPECT")
        store.add([flag])
        flagged = censor(record, view_at(store, MONDAY), CAL, H, schedule, supersedes=one["hash"])
        assert flagged["censored"]["reason"] == "BAR_NOT_OK"
        two = log.append("outcome", flagged, now=CAL.close_utc(MONDAY))
        again = censor(record, view_at(other, TUESDAY), CAL, H, schedule, supersedes=two["hash"])
        with pytest.raises(LedgerRefused, match=REFUSED_MISSING):
            log.append("outcome", again, now=CAL.close_utc(TUESDAY))
    with AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER") as log:
        with pytest.raises(LedgerRefused, match=REFUSED_MISSING):
            log.append("outcome", again, now=CAL.close_utc(TUESDAY))


def test_outside_dev_and_backtest_a_corrected_close_still_censors_a_measured_outcome(tmp_path: Path,
                                                                                    paper: Any) -> None:
    """BRACKET_REFUSED stays allowed over a measured outcome: the decision's close corrected later (49.80 to 50.00)
    moves a trailing stop's start (50.00 - 0.40 = 49.60) over its limit entry at 49.50 (N4)."""
    settings, _ = paper
    schedule = Schedule.from_settings(settings)
    stamp = journal.RunStamp("PAPER", "test.v1", "test-engine", settings.config_hash)
    proposal = Proposal("bracket", T, SID, Action.BUY, (Reason("TEST", "t"),), legs=LIMIT_UNDER_TRAIL)
    record = journal.decision_record(proposal, stamp, created_at=CAL.close_utc(T), portfolio_state_ref=None)
    store = store_with({**PRICES, T: ("49", "51", "48", "49.8")})
    with _paper_ledger(tmp_path, record, settings.loaded_record()) as log:
        one = log.append("outcome", measure(record, view_at(store), CAL, H, schedule), now=CAL.close_utc(END))
        store.add([bar(T, *PRICES[T], known_at=CAL.close_utc(FRIDAY))])
        later = censor(record, view_at(store, MONDAY), CAL, H, schedule, supersedes=one["hash"])
        assert later["censored"]["reason"] == "BRACKET_REFUSED"
        log.append("outcome", later, now=CAL.close_utc(MONDAY))


def test_a_backtest_may_censor_a_measured_outcome_for_a_missing_bar(tmp_path: Path) -> None:
    """DEV and BACKTEST read with a vintage, so a bar measured once can be missing from a later read of history loaded
    earlier: allowed there, as before (DE3-1)."""
    late = CAL.close_utc(END) + dt.timedelta(days=1)
    store = store_with(without(PRICES, S2), extra=(bar(S2, *PRICES[S2], known_at=late),))
    record = decision()
    with ledger(tmp_path, record) as log:
        one = log.append("outcome", measure(record, view_at(store, FRIDAY), CAL, H, NO_SLIP),
                         now=CAL.close_utc(FRIDAY))
        earlier = censor(record, view_at(store, MONDAY, vintage=CAL.close_utc(END)), CAL, H, NO_SLIP,
                         supersedes=one["hash"])
        assert earlier["censored"]["reason"] == "MISSING_BAR"
        log.append("outcome", earlier, now=CAL.close_utc(MONDAY))


# ------------------------------------------------------------------ the contract says what the code does


def test_the_contract_states_the_round_2_fixes() -> None:
    contracts = (ROOT / "docs" / "DATA_CONTRACTS.md").read_text(encoding="utf-8")
    outcome = contracts[contracts.index("### `outcome`"):contracts.index("## 4. Order and fill records")]
    for words in ("`censored.decision`", "a stop-out's loss", "under the same cost floor",  # R2-1
                  "pulled before its own session closed", "can always be built",  # R2-2
                  "refuses a `MISSING_BAR` censoring once a measured outcome"):  # R2-4
        assert words in outcome, words
    assert "Known limit (Juno round 2, R2-1, open" not in outcome
