"""S11-P12, DE3-2 (a) and R3-3: the outcome writer job (``velocity.engine.outcome_writer``).

After a close, every decision past its horizon is measured with its own run's schedule, is "not yet" (the horizon
open, its end bar not stored after the close yet, or a gap within the patience), is censored once the patience is
over, or is named as a defect; a censored pair is measured again once repaired. HOLD, TRIM and EXIT are measured like
any other since DE3-2 (b) was built (2026-11-26; before, they were counted apart: ``test_held_outcomes_s11_p12``
has their cases). The tally reconciles: past = measured + censored + not yet + defects, in total and per action, with
censorings by reason, with and without a kept path, and those over a measured outcome listed apart (R3-3).

The market is ``test_outcomes_s11_p07``'s: decided at Thursday 2026-10-15's close (T), a 3-session horizon from Friday
10-16 (S1) to Wednesday 10-21 (END). The later closes: Thursday 10-22 (AFTER, one session after END), then 10-23,
10-26, 10-27 (four after) and Wednesday 10-28 (five after: the default patience is over).
"""

from __future__ import annotations

import copy
import datetime as dt
from dataclasses import asdict
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest
from test_outcome_review_round2_s11_p07 import CRASH, kept, without
from test_outcome_review_s11_p07 import ROOT, paper  # noqa: F401 (a fixture)
from test_outcomes_s11_p07 import (AFTER, CAL, END, H, MOO_100, NO_SLIP, PRICES, S1, S2, S3, SID, STOP_45, T,
                                   view_at)

from velocity.data.bars import make_bar
from velocity.data.store import BarStore
from velocity.engine import journal
from velocity.engine.costs import Schedule
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.outcome_writer import (COUNTS, NOT_YET, PATIENCE, Defect, OverMeasured, Policy, Tally,
                                            write_outcomes)
from velocity.engine.outcomes import censor, measure
from velocity.engine.view import LookAheadError
from velocity.ledger import AppendLog, stored
from velocity.ledger.outcome import FLAT
from velocity.orchestrator.types import Action, DecisionContext, Held, Leg, Proposal, Reason

HOUR = dt.timedelta(hours=1)
FRIDAY, MONDAY, TUESDAY, WEDNESDAY, THURSDAY = (dt.date(2026, 10, 23), dt.date(2026, 10, 26), dt.date(2026, 10, 27),
                                                dt.date(2026, 10, 28), dt.date(2026, 10, 29))
BACKTEST = journal.RunStamp("BACKTEST", "test.v1")
EXIT_100 = Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 100)


def bars(sid: str, prices: dict, *, late: dt.timedelta = dt.timedelta(0), quality: str = "OK") -> list:
    """A bar per session of ``prices`` for ``sid``, known ``late`` after its close (negative: pulled before it)."""
    return [make_bar(sid, sid.split(":")[1], d, *p, 1_000_000, "test", CAL.close_utc(d) + late).with_quality(quality)
            for d, p in prices.items()]


def decided(sid: str = SID, action: Action = Action.BUY, legs: tuple = (MOO_100, STOP_45), *, as_of: dt.date = T,
            stamp: journal.RunStamp = BACKTEST, created_at: dt.datetime | None = None) -> dict:
    """A decision record at ``as_of``'s close, its id ``<as_of>/<security>/<action>``."""
    p = Proposal(f"{as_of}/{sid}/{action.value}", as_of, sid, action, (Reason("TEST", "t"),), legs=legs)
    return journal.decision_record(p, stamp, created_at=created_at or CAL.close_utc(as_of), portfolio_state_ref=None)


def opened(path: Path, *records: dict, mode: str = "BACKTEST", configs: tuple = ()) -> AppendLog:
    log = AppendLog.open(path, mode=mode)
    for config in configs:
        log.append("config_loaded", config, now=CAL.close_utc(T) - 8 * HOUR)
    for record in records:
        log.append("decision", record, now=record["created_at"])
    return log


def run(log: AppendLog, store: BarStore, session: dt.date, horizons: tuple = (H,), **kw: Any) -> Tally:
    """The writer at ``session``'s close, as the close event runs it."""
    return write_outcomes(log, view_at(store, session), CAL, horizons, now=CAL.close_utc(session), **kw)


def current(log: AppendLog, decision_id: str, horizon: int = H) -> list[dict]:
    """The pair's outcome records, oldest first."""
    return [r for r in log.records("outcome") if r["decision_id"] == decision_id and r["horizon"] == horizon]


def not_yet(**counts: int) -> dict[str, int]:
    return {why: counts.get(why, 0) for why in NOT_YET}


def _whole(sid: str) -> BarStore:
    """A store with ``sid``'s bar on every session of the window, each known at its close."""
    store = BarStore()
    store.add(bars(sid, PRICES))
    return store


# ------------------------------------------------------------------ one market, a week of closes


AAA, BBB, CCC, DDD = "NYSE:AAA", "NYSE:BBB", "NYSE:CCC", "NYSE:DDD"
# LHX traded on to Thursday 10-29: the BUY decided at S3 ends its horizon at Monday 10-26's open
LONG = {**PRICES, AFTER: ("55", "56", "54", "55"), FRIDAY: ("55", "57", "54", "56"), MONDAY: ("56", "57", "55", "56"),
        TUESDAY: ("56", "58", "55", "57"), WEDNESDAY: ("57", "58", "56", "57"), THURSDAY: ("57", "59", "56", "58")}


def market() -> BarStore:
    """LHX whole to 10-29; AAA halted on S2; BBB's END bar not stored yet; CCC's END bar pulled an hour before its
    close and flagged SUSPECT by the loader (LOOK_AHEAD); DDD's END bar pulled an hour before its close and stored OK
    by a writer that skipped that gate (R3-2)."""
    store = BarStore()
    store.add(bars(SID, LONG) + bars(AAA, without(PRICES, S2)) + bars(BBB, without(PRICES, END))
              + bars(CCC, without(PRICES, END)) + bars(CCC, {END: PRICES[END]}, late=-HOUR, quality="SUSPECT")
              + bars(DDD, without(PRICES, END)) + bars(DDD, {END: PRICES[END]}, late=-HOUR))
    return store


def decisions() -> tuple[dict, ...]:
    return (decided(), decided(action=Action.NO_TRADE, legs=()), decided(as_of=S3), decided(AAA), decided(BBB),
            decided(CCC), decided(DDD))


def counts(**counts: int) -> dict[str, int]:
    return {k: counts.get(k, 0) for k in COUNTS}


def test_at_the_end_sessions_close_each_pair_is_measured_not_yet_or_apart_known_answer(tmp_path: Path) -> None:
    """At END's close: LHX's BUY and NO TRADE are measured (the BUY's 497.89 / 5001 = 0.099558, test_outcomes'
    known answer); AAA's halt waits for a repair; BBB's missing END bar, CCC's flagged early END bar and DDD's early
    END bar stored OK are "not yet" (R3-3), never censored at the close; the BUY decided at S3 has not reached its
    horizon. 6 past = 2 measured + 0 censored + 4 not yet + 0 defects, and per action."""
    store = market()
    with opened(tmp_path / "ledger.jsonl", *decisions()) as log:
        tally = run(log, store, END, wired=NO_SLIP)
        (buy,) = current(log, f"{T}/{SID}/BUY")
    assert tally == Tally(END, (H,), total=7, past=6, before=1, measured=2, censored=0,
                          not_yet=not_yet(END_BAR_PENDING=3, AWAITING_REPAIR=1), defects=(), censorings={},
                          over_measured=(), written={"MEASURED": 2}, failed_repairs=(),
                          by_action={"NO_TRADE": counts(past=1, measured=1), "WATCH": counts(),
                                     "BUY": counts(past=5, before=1, measured=1, not_yet=4), "HOLD": counts(),
                                     "TRIM": counts(), "EXIT": counts()})
    assert tally.reconciles
    assert buy["status"] == "MEASURED" and buy["returns"]["decision"] == "0.099558"
    assert buy["costs"]["slippage_bps"] == "0"  # the run's schedule (wired: a BACKTEST wired in code)


def test_the_end_bar_stored_after_the_close_is_measured_at_the_next_run(tmp_path: Path) -> None:
    """At the next close BBB's END bar and CCC's END bar pulled again after the close are stored: both measured, and
    each equals the measure on whole data. DDD's early bar was never pulled again: still not yet. The two measured
    at END's close are not written again."""
    store = market()
    with opened(tmp_path / "ledger.jsonl", *decisions()) as log:
        run(log, store, END, wired=NO_SLIP)
        store.add(bars(BBB, {END: PRICES[END]}, late=2 * HOUR) + bars(CCC, {END: PRICES[END]}, late=2 * HOUR))
        tally = run(log, store, AFTER, wired=NO_SLIP)
        whole = measure(decided(BBB), view_at(_whole(BBB), AFTER), CAL, H, NO_SLIP)
        assert current(log, f"{T}/{BBB}/BUY")[-1]["returns"]["decision"] == str(whole["returns"]["decision"])
    assert (tally.measured, tally.censored, tally.written) == (4, 0, {"MEASURED": 2})
    assert tally.not_yet == not_yet(END_BAR_PENDING=1, AWAITING_REPAIR=1) and tally.reconciles


def test_once_the_patience_is_over_a_gap_is_censored_and_counted_by_reason(tmp_path: Path) -> None:
    """Four sessions after END both gaps still wait (and the BUY decided at S3, past its horizon since Monday's close,
    is measured); at the fifth (the default patience) the writer gives up: AAA's halt is censored MISSING_BAR, and
    DDD's early END bar, never pulled again (a stock delisted at that close), is censored BAR_NOT_OK with S3 as its
    last bar (R2-2; the early bar is not settled, R3-2). Neither keeps a path (both held through the gap)."""
    store = market()
    with opened(tmp_path / "ledger.jsonl", *decisions()) as log:
        run(log, store, END, wired=NO_SLIP)
        store.add(bars(BBB, {END: PRICES[END]}, late=2 * HOUR) + bars(CCC, {END: PRICES[END]}, late=2 * HOUR))
        waiting = run(log, store, TUESDAY, wired=NO_SLIP)
        assert waiting.not_yet == not_yet(END_BAR_PENDING=1, AWAITING_REPAIR=1) and waiting.censored == 0
        assert (waiting.past, waiting.before, waiting.measured, waiting.written) == (7, 0, 5, {"MEASURED": 3})
        tally = run(log, store, WEDNESDAY, wired=NO_SLIP)
        (halted,), (early,) = current(log, f"{T}/{AAA}/BUY"), current(log, f"{T}/{DDD}/BUY")
    assert PATIENCE == 5 and len(CAL.sessions(END, WEDNESDAY)) - 1 == PATIENCE
    assert halted["censored"]["reason"] == "MISSING_BAR" and halted["censored"]["last_bar_session"] == str(END)
    assert early["censored"]["reason"] == "BAR_NOT_OK" and early["censored"]["last_bar_session"] == str(S3)
    assert (tally.past, tally.measured, tally.censored, tally.not_yet, tally.defects) == (7, 5, 2, not_yet(), ())
    assert tally.censorings == {("MISSING_BAR", False): 1, ("BAR_NOT_OK", False): 1}
    assert tally.written == {"CENSORED": 2} and tally.over_measured == () and tally.reconciles


def test_a_repaired_censoring_is_measured_again_and_supersedes_it(tmp_path: Path) -> None:
    """AAA's S2 bar arrives after its censoring: the next run measures the pair and supersedes the censoring with it
    (a repair); a run at the same close again writes nothing (the writer is idempotent)."""
    store = market()
    with opened(tmp_path / "ledger.jsonl", *decisions()) as log:
        run(log, store, END, wired=NO_SLIP)
        run(log, store, WEDNESDAY, wired=NO_SLIP)
        store.add(bars(AAA, {S2: PRICES[S2]}, late=dt.timedelta(days=10)))
        tally = run(log, store, THURSDAY, wired=NO_SLIP)
        again = run(log, store, THURSDAY, wired=NO_SLIP)
        chain = current(log, f"{T}/{AAA}/BUY")
    assert [r["status"] for r in chain] == ["CENSORED", "MEASURED"] and chain[1]["supersedes"] == chain[0]["hash"]
    assert tally.written == {"REMEASURED": 1}  # BBB, CCC and DDD stay censored: their END bars never came
    assert again.written == {} and again.measured == tally.measured and again.censored == tally.censored


def test_a_run_at_an_earlier_close_than_the_censoring_leaves_it(tmp_path: Path) -> None:
    """A BACKTEST replay at Tuesday's close, reading with a vintage after the S2 repair, over a ledger whose AAA
    censoring was measured at Wednesday's close: a re-measure would be measured before the censoring it supersedes,
    which the ledger refuses, so the writer leaves it, neither written nor a failed repair."""
    store = market()
    with opened(tmp_path / "ledger.jsonl", decided(AAA)) as log:
        assert run(log, store, WEDNESDAY, wired=NO_SLIP).written == {"CENSORED": 1}
        store.add(bars(AAA, {S2: PRICES[S2]}, late=dt.timedelta(days=10)))
        view = view_at(store, TUESDAY, vintage=CAL.close_utc(THURSDAY) + dt.timedelta(days=10))
        tally = write_outcomes(log, view, CAL, (H,), wired=NO_SLIP, now=CAL.close_utc(THURSDAY))
    assert (tally.written, tally.failed_repairs, tally.censored) == ({}, (), 1)


def test_a_run_at_the_same_close_writes_nothing_twice(tmp_path: Path) -> None:
    store = market()
    with opened(tmp_path / "ledger.jsonl", *decisions()) as log:
        first = run(log, store, END, wired=NO_SLIP)
        second = run(log, store, END, wired=NO_SLIP)
        assert len(list(log.records("outcome"))) == 2
    assert second.written == {} and (second.measured, second.not_yet) == (first.measured, first.not_yet)


# ------------------------------------------------------------------ the policy and the horizons


def test_no_patience_censors_at_the_end_sessions_own_close() -> None:
    """At END's close its bar is not stored yet in PAPER and LIVE: a patience under one session would censor every
    decision at once, so it is refused (DE3-2 (b)); so are a bool and a patience beyond the horizon bound."""
    for bad in (0, -1, True, 1.0, 253):
        with pytest.raises(ValueError, match="patience is a whole number of sessions"):
            Policy(bad)
    with pytest.raises(ValueError, match="so 0 would censor at once"):
        Policy(0)
    with pytest.raises(ValueError, match="252 is the horizon bound"):
        Policy(253)
    assert Policy().patience == PATIENCE


def test_a_halt_inside_the_window_shows_as_awaiting_repair_at_the_close_event(tmp_path: Path) -> None:
    """END's bar is not stored yet, and S2 has none either (EEE, a halt) or a flagged one (FFF): END_BAR_PENDING is
    only for an end bar that is the window's only gap, so these wait as AWAITING_REPAIR from the first run on, beside
    BBB, whose only gap is its END bar."""
    eee, fff = "NYSE:EEE", "NYSE:FFF"
    store = market()
    store.add(bars(eee, without(PRICES, S2, END)) + bars(fff, without(PRICES, S2, END))
              + bars(fff, {S2: PRICES[S2]}, quality="SUSPECT"))
    with opened(tmp_path / "ledger.jsonl", decided(eee), decided(fff), decided(BBB)) as log:
        tally = run(log, store, END, wired=NO_SLIP)
    assert tally.not_yet == not_yet(END_BAR_PENDING=1, AWAITING_REPAIR=2)


def test_a_broken_bar_store_ends_the_run(tmp_path: Path) -> None:
    """A store that returns a session not yet closed is broken for every pair: the view's own check raises, and the
    writer lets it end the run rather than count it as one pair's defect."""

    class Leaky(BarStore):
        def bars(self, security_id: str, start: dt.date, end: dt.date, as_of: dt.datetime) -> list:
            return super().bars(security_id, start, end, as_of) + bars(security_id, {AFTER: PRICES[END]})

    store = Leaky()
    store.add(bars(SID, PRICES))
    with opened(tmp_path / "ledger.jsonl", decided()) as log:
        with pytest.raises(LookAheadError, match="the store returned unclosed sessions"):
            run(log, store, END, wired=NO_SLIP)
        assert list(log.records("outcome")) == []


def test_a_patience_of_one_censors_a_session_after_the_end(tmp_path: Path) -> None:
    store = market()
    with opened(tmp_path / "ledger.jsonl", decided(AAA)) as log:
        assert run(log, store, END, wired=NO_SLIP, policy=Policy(1)).not_yet == not_yet(AWAITING_REPAIR=1)
        assert run(log, store, AFTER, wired=NO_SLIP, policy=Policy(1)).written == {"CENSORED": 1}


def test_each_horizon_is_its_own_pair(tmp_path: Path) -> None:
    """Horizons 1, 3 and 5 of one BUY at END's close: 1 and 3 have ended and are measured, each with its own window
    (1 ends at S2's open); 5 has not. Horizons must be distinct whole numbers within the bound."""
    with opened(tmp_path / "ledger.jsonl", decided()) as log:
        tally = run(log, _whole(SID), END, horizons=(5, 1, 3), wired=NO_SLIP)
        one = current(log, f"{T}/{SID}/BUY", 1)[0]
        for bad in ((), (0,), (3, 3), (True,), (253,), ("3",)):
            with pytest.raises(ValueError, match="horizons are distinct whole numbers"):
                write_outcomes(log, view_at(_whole(SID), END), CAL, bad)
    assert (tally.horizons, tally.past, tally.before, tally.measured) == ((1, 3, 5), 2, 1, 2)
    assert one["end_session"] == str(S2)


def test_held_position_decisions_are_measured_like_any_other(tmp_path: Path) -> None:
    """HOLD, TRIM and EXIT decide a held position, and since DE3-2 (b) they are measured on their position snapshot,
    from T's close (50.00), at every horizon: here 100 shares held with no stop and no plan. At 3 sessions (no
    slippage; TAF holiday): the HOLD sold at END's open, 55.00: 5500.00 - 1.00 - 0.11 = 5498.89 over 5000.00, 0.099778;
    the EXIT of 100 at S1's open, 50.00: 4998.90, -0.000220; the TRIM of 40: 2000.00 - 1.00 - 0.04, -0.000520.
    2026-11-26: this replaces ``test_held_position_decisions_are_counted_apart_never_as_defects`` (the design's K5)."""
    ctx = DecisionContext(T, CAL.close_utc(T), None, None, {SID: 100}, D("0"),  # type: ignore[arg-type]
                          positions={SID: Held(SID, 100, "b0", T, 1, None)})
    position = journal.position_of(ctx, SID)

    def held(action: Action, *legs: Leg) -> dict:
        p = Proposal(f"{T}/{SID}/{action.value}", T, SID, action, (Reason("TEST", "t"),), legs=legs)
        return journal.decision_record(p, BACKTEST, created_at=CAL.close_utc(T), portfolio_state_ref=None,
                                       position=position)
    records = (held(Action.HOLD), held(Action.TRIM, Leg("exit", Side.SELL, Kind.MARKET_ON_OPEN, 40)),
               held(Action.EXIT, EXIT_100))
    with opened(tmp_path / "ledger.jsonl", *records) as log:
        tally = run(log, _whole(SID), END, horizons=(1, 3), wired=NO_SLIP)
        three = {r["action"]: r["returns"]["decision"] for r in log.records("outcome") if r["horizon"] == 3}
    assert three == {"HOLD": "0.099778", "TRIM": "-0.000520", "EXIT": "-0.000220"}
    assert (tally.past, tally.measured, tally.defects, tally.written) == (6, 6, (), {"MEASURED": 6})
    assert {a: c for a, c in tally.by_action.items() if c["past"]} == {
        a: counts(past=2, measured=2) for a in ("HOLD", "TRIM", "EXIT")} and tally.reconciles


# ------------------------------------------------------------------ the run's schedule, and defects


def _run_config(settings: Any, slippage: str, stop: str) -> dict:
    """``settings``' config_loaded record with other slippage values under the same config_hash: one run's settings."""
    config = copy.deepcopy(settings.loaded_record())
    config["values"]["execution"].update(slippage_bps=slippage, stop_slippage_bps=stop)
    return config


def test_outside_dev_and_backtest_the_decisions_own_run_prices_it(tmp_path: Path, paper: Any) -> None:
    """A PAPER run whose config_loaded names 20 and 30 basis points of slippage: the writer measures with that run's
    schedule (Schedule.from_settings of its values), never the default and never ``wired``, which is only for a DEV or
    BACKTEST run wired in code; the ledger's floor takes it."""
    settings, _ = paper
    stamp = journal.RunStamp("PAPER", "test.v1", "test-engine", settings.config_hash)
    record = decided(stamp=stamp)
    with opened(tmp_path / "paper.jsonl", record, mode="PAPER", configs=(_run_config(settings, "20", "30"),)) as log:
        tally = run(log, _whole(SID), END, wired=NO_SLIP)
        (out,) = log.records("outcome")
    assert tally.written == {"MEASURED": 1} and tally.defects == ()
    assert out["costs"] == stored(asdict(Schedule(slippage_bps=D("20"), stop_slippage_bps=D("30"))))


def test_no_schedule_of_its_run_is_a_defect_and_nothing_is_written(tmp_path: Path, paper: Any) -> None:
    """A BACKTEST decision wired in code with no ``wired`` schedule, a PAPER decision whose run wrote no
    config_loaded (``wired`` is never used there), and one whose run's records disagree: each a defect, named, and
    counted in the past pairs; the job goes on with the next pair."""
    settings, _ = paper
    stamp = journal.RunStamp("PAPER", "test.v1", "test-engine", settings.config_hash)
    with opened(tmp_path / "backtest.jsonl", decided()) as log:
        tally = run(log, _whole(SID), END)
    assert tally.defects == (Defect(f"{T}/{SID}/BUY", H, "no config_loaded record of its run's settings "
                                    "(config_hash None): its run's cost schedule is unknown, and an outcome is never "
                                    "priced with the default"),)
    with opened(tmp_path / "none.jsonl", decided(stamp=stamp), mode="PAPER") as log:
        (defect,) = run(log, _whole(SID), END, wired=NO_SLIP).defects
        assert "which S14's startup writes before any decision" in defect.why and not list(log.records("outcome"))
    disagree = (_run_config(settings, "10", "10"), _run_config(settings, "20", "20"))
    with opened(tmp_path / "two.jsonl", decided(stamp=stamp), decided(AAA, stamp=stamp), mode="PAPER",
                configs=disagree) as log:
        tally = run(log, market(), END)
    assert [d.why for d in tally.defects] == ["the config_loaded records of its run's settings disagree on the costs: "
                                              "one config_hash is one set of settings, so its cost schedule is "
                                              "unknown"] * 2
    assert (tally.past, tally.measured, tally.reconciles) == (2, 0, True)


def test_a_refusal_with_no_reason_is_a_defect_never_censored(tmp_path: Path, paper: Any) -> None:
    """A PAPER decision read with a vintage (only DEV and BACKTEST read with one) and a BACKTEST decision dated off the
    exchange calendar: refusals with no reason, so defects, never censorings, whatever the patience."""
    settings, _ = paper
    stamp = journal.RunStamp("PAPER", "test.v1", "test-engine", settings.config_hash)
    with opened(tmp_path / "paper.jsonl", decided(stamp=stamp), mode="PAPER",
                configs=(settings.loaded_record(),)) as log:
        view = view_at(_whole(SID), WEDNESDAY, vintage=CAL.close_utc(WEDNESDAY))
        (defect,) = write_outcomes(log, view, CAL, (H,), now=CAL.close_utc(WEDNESDAY)).defects
    assert "refused with no reason to censor" in defect.why and "never measured with a vintage" in defect.why
    far = decided(as_of=dt.date(2100, 1, 4), created_at=CAL.close_utc(T))
    with opened(tmp_path / "backtest.jsonl", far) as log:
        tally = run(log, _whole(SID), WEDNESDAY, wired=NO_SLIP)
    assert "its session cannot be read on the XNYS calendar" in tally.defects[0].why
    assert (tally.past, tally.before, tally.reconciles) == (1, 0, True)


def test_a_record_the_ledger_refuses_is_a_defect(tmp_path: Path) -> None:
    """A written_at before the close the outcome was measured at: the ledger refuses the record, the writer names it
    and goes on."""
    with opened(tmp_path / "ledger.jsonl", decided()) as log:
        tally = write_outcomes(log, view_at(_whole(SID), END), CAL, (H,), wired=NO_SLIP,
                               now=CAL.close_utc(END) - HOUR)
    assert tally.defects[0].why.startswith("the ledger refused it: outcome of") and tally.written == {}


def test_a_repair_that_cannot_be_written_stays_censored(tmp_path: Path, paper: Any) -> None:
    """A PAPER censoring that keeps no path needs no floor, so one was written with no config_loaded in the ledger (by
    hand); once its bar is repaired the writer cannot price the re-measure with its run's schedule. It stays censored,
    and the tally names the failed repair apart from the defects."""
    settings, _ = paper
    stamp = journal.RunStamp("PAPER", "test.v1", "test-engine", settings.config_hash)
    record = decided(AAA, stamp=stamp)
    store = market()
    with opened(tmp_path / "paper.jsonl", record, mode="PAPER") as log:
        log.append("outcome", censor(record, view_at(store, WEDNESDAY), CAL, H, Schedule.from_settings(settings)),
                   now=CAL.close_utc(WEDNESDAY))
        store.add(bars(AAA, {S2: PRICES[S2]}, late=dt.timedelta(days=10)))
        tally = run(log, store, THURSDAY)
    assert (tally.censored, tally.defects, tally.written) == (1, (), {})
    assert "no config_loaded record" in tally.failed_repairs[0].why and tally.reconciles


def test_a_tally_that_does_not_reconcile_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The measured and censored counts are read back from the ledger, so a write that never reached it breaks the
    count, and the writer says so rather than report it."""
    with opened(tmp_path / "ledger.jsonl", decided()) as log:
        monkeypatch.setattr(log, "append", lambda kind, record, now=None: dict(record))
        with pytest.raises(RuntimeError, match="does not reconcile"):
            run(log, _whole(SID), END, wired=NO_SLIP)


def test_the_writer_refuses_what_is_not_its_own_types(tmp_path: Path) -> None:
    with opened(tmp_path / "ledger.jsonl") as log:
        with pytest.raises(TypeError, match="wired is the executor's"):
            run(log, _whole(SID), END, wired={"slippage_bps": 0})
        with pytest.raises(TypeError, match="policy is a"):
            run(log, _whole(SID), END, policy=5)
        assert run(log, _whole(SID), END).past == 0


# ------------------------------------------------------------------ R3-3: censorings over a measured outcome


DAY_50 = Leg("entry", Side.BUY, Kind.LIMIT, 100, limit=D("50"), tif=TimeInForce.DAY)
STOP_48 = Leg("protective", Side.SELL, Kind.STOP, 100, stop=D("48"))
# The stop at 48 gaps on S2's open at 47 (Juno's probe Q5, here with no slippage): bought 100 at 50.00, outlay
# 5001.00; sold at 47.00: 4700.00, commission 1.00, SEC 0.09682 + CAT 0.0003 -> 0.10; cash 4698.90.
# Net -302.10 / 5001 = -0.060408.
GAP_DOWN = {**PRICES, S2: ("47", "48", "46", "47.5")}


def test_censorings_over_a_measured_outcome_are_shown_apart_r3_3(tmp_path: Path) -> None:
    """Three censorings supersede a measured outcome, after S3's bar is flagged later:
    - X, a stop-out on S1 (-0.100398): a genuine censoring keeps the same path and return;
    - Y, held to the horizon (0.099558): a genuine censoring keeps nothing (held through S3);
    - Z, Juno's probe Q5: a DAY limit at 50 fills at S1's open, its stop at 48 gaps on S2's open at 47 (measured
      STOP); a hand-built censoring keeps NOT_FILLED, 0. The ledger cannot see bars and takes it.
    The tally lists all three apart with the measured return each replaced; Y and Z differ (a measured return
    censored away), X does not. The censorings are counted by reason, with and without a kept path."""
    store = BarStore()
    store.add(bars(SID, CRASH) + bars(AAA, PRICES) + bars(BBB, GAP_DOWN))
    x, y, z = decided(), decided(AAA), decided(BBB, legs=(DAY_50, STOP_48))
    with opened(tmp_path / "ledger.jsonl", x, y, z) as log:
        first = run(log, store, END, wired=NO_SLIP)
        assert first.written == {"MEASURED": 3}
        measured = {r["decision_id"]: r for r in log.records("outcome")}
        store.add(bars(SID, {S3: CRASH[S3]}, late=dt.timedelta(days=2), quality="SUSPECT")
                  + bars(AAA, {S3: PRICES[S3]}, late=dt.timedelta(days=2), quality="SUSPECT")
                  + bars(BBB, {S3: GAP_DOWN[S3]}, late=dt.timedelta(days=2), quality="SUSPECT"))
        view = view_at(store, MONDAY)
        for record in (x, y):
            log.append("outcome", censor(record, view, CAL, H, NO_SLIP,
                                         supersedes=measured[record["decision_id"]]["hash"]),
                       now=CAL.close_utc(MONDAY))
        genuine = censor(z, view, CAL, H, NO_SLIP, supersedes=measured[z["decision_id"]]["hash"])
        assert kept(genuine)["end"] == "STOP"  # a genuine censoring keeps the stop-out
        hand = {**genuine, "censored": {**genuine["censored"], "decision": {"end": "NOT_FILLED", "entry": None,
                                                                            "exit": None, "return": FLAT}}}
        log.append("outcome", hand, now=CAL.close_utc(MONDAY))
        tally = run(log, store, TUESDAY, wired=NO_SLIP)
    loss = D(measured[z["decision_id"]]["returns"]["decision"])
    assert loss == D("-0.060408") and measured[z["decision_id"]]["paths"]["decision"]["end"] == "STOP"
    assert tally.over_measured == (
        OverMeasured(x["decision_id"], H, "BAR_NOT_OK", D("-0.100398"), D("-0.100398")),
        OverMeasured(y["decision_id"], H, "BAR_NOT_OK", D("0.099558"), None),
        OverMeasured(z["decision_id"], H, "BAR_NOT_OK", loss, D("0")))
    assert [o.differs for o in tally.over_measured] == [False, True, True]
    assert tally.censorings == {("BAR_NOT_OK", True): 2, ("BAR_NOT_OK", False): 1}
    assert (tally.measured, tally.censored, tally.written, tally.reconciles) == (0, 3, {}, True)


def test_a_censoring_that_follows_another_over_a_measure_is_still_shown_apart(tmp_path: Path) -> None:
    """Measured, then censored (S3 flagged), then censored again (END flagged too): the current censoring follows a
    censoring, and still supersedes the measured outcome before it; the list names that measured return."""
    store = BarStore()
    store.add(bars(SID, PRICES))
    record = decided()
    with opened(tmp_path / "ledger.jsonl", record) as log:
        one = log.append("outcome", measure(record, view_at(store, END), CAL, H, NO_SLIP), now=CAL.close_utc(END))
        store.add(bars(SID, {S3: PRICES[S3]}, late=dt.timedelta(days=1), quality="SUSPECT"))
        two = log.append("outcome", censor(record, view_at(store, FRIDAY), CAL, H, NO_SLIP, supersedes=one["hash"]),
                         now=CAL.close_utc(FRIDAY))
        store.add(bars(SID, {END: PRICES[END]}, late=dt.timedelta(days=3), quality="SUSPECT"))
        log.append("outcome", censor(record, view_at(store, MONDAY), CAL, H, NO_SLIP, supersedes=two["hash"]),
                   now=CAL.close_utc(MONDAY))
        tally = run(log, store, TUESDAY, wired=NO_SLIP)
    assert tally.over_measured == (OverMeasured(record["decision_id"], H, "BAR_NOT_OK", D("0.099558"), None),)


# ------------------------------------------------------------------ the contract says what the code does


def test_the_contract_names_the_writer() -> None:
    contracts = (ROOT / "docs" / "DATA_CONTRACTS.md").read_text(encoding="utf-8")
    outcome = contracts[contracts.index("### `outcome`"):contracts.index("## 4. Order and fill records")]
    for words in ("`velocity/engine/outcome_writer.py`", "`write_outcomes`", "past their horizon = measured + "
                  "censored + not yet + defects", "`usable_bar`", "supersede a measured outcome"):
        assert words in outcome, words
    assert "Nothing appends outcomes yet" not in outcome
