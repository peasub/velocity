"""S12-P06: stale data, stale research and duplicate-order guards (EX-2, RI-4, ADR-016, ADR-018 rule 3).

- **Stale bars:** risk vetoes an entry unless it is decided at the newest session the exchange calendar says has closed
  (``STALE_SESSION``) and the security's newest closed bar is that session's (``STALE_BARS``). Exits never wait.
- **Stale research:** risk counts a run only inside its own window (``research.stale_days``), whatever the provider
  gives; only provisional fresh runs are ``RESEARCH_PROVISIONAL`` (RI-4); a run known after the decision time raises.
- **Duplicates:** one order per side of a security (``DUPLICATE_ORDER``): working or approved earlier at the close;
  the position's protective stop is not a duplicate of an exit.
- **N-R2-1** (Juno's S12-P02 round 2): ``run()`` asks every risk engine for ``bound_to``, ``fees`` and ``halts``; a
  ``stub`` label exempts nothing.
- **P3-3** (Juno's S11-P03 review): the earnings wiring refuses a calendar folder that does not exist, and logs a file
  it skips.

The duplicate guards of the executor, the ledger and the broker writer (an approval's leg used once, an intent id
never reused, an id already sent refused) were built before this package; their tests are in ``test_seam_hardening``,
``test_ledger`` and ``test_broker_fake``. Nothing here connects to anything; account ids are obvious fakes.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import itertools
import logging
import shutil
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from test_risk_engine import (AAA, BBB, CAL, CLOSES, DAY, HASH, LOADED, PAPER_ACCOUNT, PAPER_LIMITS, SESSIONS, SID, US,
                              WHY, Account, Fixed, Runs, buy, candidate, checked, clock_at, codes, entry_order, flat,
                              last_review, risk, sell, store)
from velocity.data.bars import make_bar
from velocity.data.store import BarStore
from velocity.engine.clock import SimClock, timeline
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, SimExposure, run
from velocity.engine.view import LookAheadError, MarketView, ResearchView
from velocity.engine.wiring import events_view
from velocity.ledger import AppendLog
from velocity.orchestrator import Action, DecisionContext, Leg, Proposal, WorkingOrder
from velocity.research.botdata import STALE_DAYS
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.engine import Risk
from velocity.risk.stub import ApproveAllRisk

UTC = dt.timezone.utc
CLOSE = CAL.close_utc(DAY)  # the decision event: DAY's close (2026-09-04, a Friday)
BEFORE = SESSIONS[2]  # the session before DAY (2026-09-03)
_n = itertools.count(1)


def bars_without(sid: str, day: dt.date) -> BarStore:
    """The test market with ``sid``'s bar of ``day`` left out (a missed refresh, a halt or a suspension)."""
    s = BarStore()
    for security, close in CLOSES.items():
        s.add(make_bar(security, security.split(":")[1], d, close, close, close, close, 10**6, "test", LOADED)
              for d in SESSIONS if (security, d) != (sid, day))
    return s


def working(sid: str, order_id: str, leg: str, side: Any, kind: Kind = Kind.LIMIT, qty: int = 5) -> WorkingOrder:
    prices = {"limit": D("20")} if kind is Kind.LIMIT else {"stop": D("90")} if kind is Kind.STOP else {}
    return WorkingOrder(order_id, "d0", sid, leg, side, kind, qty, prices.get("limit"), prices.get("stop"), None,
                        TimeInForce.GTC)


def run_at(generated: dt.datetime, sid: str = AAA, **kw: Any) -> Any:
    """A run of ``sid`` generated at ``generated`` and first seen then (the provider fake never drops stale runs)."""
    return dataclasses.replace(candidate(sid), generated_at=generated, known_at=generated, **kw)


# --------------------------------------------------------------------------- stale bars


def test_an_entry_on_the_sessions_own_bar_passes_and_a_stale_one_is_vetoed(tmp_path: Path) -> None:
    """The control passes; with AAA's DAY bar missing, AAA's newest closed bar is the session before: STALE_BARS,
    before any sizing (no limit is computed on a stale close). Another security, and an exit of AAA, still pass."""
    assert type(risk(tmp_path).review(buy(AAA, limit="20", stop="19"))) is Approval  # the positive control
    r = risk(tmp_path, bars=bars_without(AAA, DAY), exposure=Fixed(flat(holdings={AAA: 10})))
    verdict = r.review(buy(AAA, limit="20", stop="19"))
    assert type(verdict) is Vetoed and codes(verdict) == {"STALE_BARS"}
    assert f"its newest closed bar: {BEFORE.isoformat()}" in verdict.reasons[0].text
    assert last_review(r)["checks"] == []  # nothing sized on it
    assert type(r.review(buy(BBB, limit="50", stop="49"))) is Approval
    exit_ = r.review(sell(AAA, qty=10))  # an exit is never blocked by stale bars: the stop protects meanwhile
    assert type(exit_) is Approval and exit_.verdict == "APPROVED"


def test_an_entry_with_no_bar_in_31_days_is_stale_too(tmp_path: Path) -> None:
    empty = BarStore()
    for security, close in CLOSES.items():
        if security != AAA:
            empty.add(make_bar(security, security.split(":")[1], d, close, close, close, close, 10**6, "test", LOADED)
                      for d in SESSIONS)
    verdict = risk(tmp_path, bars=empty).review(buy(AAA, limit="20", stop="19"))
    assert codes(verdict) == {"STALE_BARS"} and "none in 31 days" in verdict.reasons[0].text


def test_an_entry_decided_for_an_older_session_than_the_calendar_says_is_vetoed(tmp_path: Path) -> None:
    """The clock's calendar says DAY has closed; a BUY for the session before, on an exposure of that session (so the
    exposure check does not catch it), is STALE_SESSION."""
    r = risk(tmp_path, exposure=Fixed(flat(day=BEFORE)))
    verdict = r.review(buy(AAA, limit="20", stop="19", session=BEFORE))
    assert type(verdict) is Vetoed and codes(verdict) == {"STALE_SESSION"}
    assert f"the newest session the calendar says has closed is {DAY.isoformat()}" in verdict.reasons[0].text


def test_in_paper_the_sessions_bar_must_be_known_at_the_decision_event(tmp_path: Path) -> None:
    """PAPER reads bars known by the decision event (no vintage). A bar for DAY that the refresh brings only 30
    minutes after the close is not there at the CLOSE event: STALE_BARS (fail closed until S17-P02's decision delay
    puts the event after the refresh). The same bar known before the event passes."""
    late = bars_without(AAA, DAY)
    late.add([make_bar(AAA, "AAA", DAY, "20", "20", "20", "20", 10**6, "test", CLOSE + dt.timedelta(minutes=30))])
    paper = dict(mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), exposure=Fixed(flat("300000")))
    verdict = risk(tmp_path, bars=late, **paper).review(buy(AAA, limit="20", stop="19"))
    assert type(verdict) is Vetoed and codes(verdict) == {"STALE_BARS"}
    assert type(risk(tmp_path, **paper).review(buy(AAA, limit="20", stop="19"))) is Approval


class Scripted:
    """Proposes what its script names for each session, and nothing otherwise."""

    name = "scripted"

    def __init__(self, script: dict[dt.date, list[Proposal]]) -> None:
        self.script = script

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return list(self.script.get(ctx.session, []))


def replay(tmp_path: Path, script: dict[dt.date, list[Proposal]], bars: BarStore, start: dt.date,
           end: dt.date) -> tuple[SimExecutor, list[dict[str, object]]]:
    """A BACKTEST through ``run()`` with the real risk engine on the simulator's own exposure."""
    clock = SimClock(CAL)
    view = MarketView(bars, clock, vintage=LOADED)
    ex = SimExecutor(Portfolio(cash=D("100000")), store=bars, mode="BACKTEST")
    r = Risk(mode="BACKTEST", limits=PAPER_LIMITS, risk_hash=HASH, exposure=SimExposure(ex, clock), market=view,
             research=ResearchView(Runs(*(candidate(s) for s in CLOSES)), clock), contracts=US,
             ledger=AppendLog.open(tmp_path / f"replay-{next(_n)}.jsonl"))
    return ex, run(timeline(CAL, start, end), clock, view, Scripted(script), ex, r)


def verdicts(journal: list[dict[str, object]]) -> dict[str, tuple[str, list[str]]]:
    """decision_id -> (verdict, its reason codes), from the journal's ``risk_review`` lines."""
    return {str(line["decision_id"]): (str(line["verdict"]), sorted(r["code"] for r in line["reasons"]))  # type: ignore
            for line in journal if line.get("kind") == "risk_review"}


def test_a_backtest_enters_only_on_sessions_with_the_securitys_own_bar(tmp_path: Path) -> None:
    """One engine (DE-4): through ``run()``, a BUY on the session whose AAA bar is missing is vetoed STALE_BARS and
    journaled; the BUY on the next session, with its bar, is approved and works at the next open."""
    first, second = SESSIONS[3], SESSIONS[4]
    script = {first: [buy(AAA, qty=5, limit="20", stop="19", decision="stale", session=first)],
              second: [buy(AAA, qty=5, limit="20", stop="19", decision="fresh", session=second)]}
    ex, journal = replay(tmp_path, script, bars_without(AAA, first), first, SESSIONS[5])
    seen = verdicts(journal)
    assert seen["stale"] == ("VETOED", ["STALE_BARS"]) and seen["fresh"][0] == "APPROVED"
    assert ex.holdings() == {AAA: 5}


# --------------------------------------------------------------------------- stale research


def test_risk_counts_a_run_only_inside_its_own_window(tmp_path: Path) -> None:
    """The provider fake keeps every run, as a provider with no window (or a longer one) would. At DAY's close with a
    3-day window: a run generated exactly 3 days before is fresh (``botdata.is_stale`` is strict), one a microsecond
    older is RESEARCH_STALE."""
    edge = CLOSE - dt.timedelta(days=3)
    for generated, expected in ((edge, None), (edge - dt.timedelta(microseconds=1), "RESEARCH_STALE")):
        clock = clock_at()
        r = risk(tmp_path, clock=clock, research=ResearchView(Runs(run_at(generated)), clock), stale_days=3)
        verdict = r.review(buy(AAA, limit="20", stop="19"))
        if expected is None:
            assert type(verdict) is Approval
        else:
            assert type(verdict) is Vetoed and codes(verdict) == {expected}
            assert "more than 3 days old" in verdict.reasons[0].text


def test_the_providers_window_does_not_widen_risks(tmp_path: Path) -> None:
    """A provider that says it keeps runs 60 days (``ResearchView.stale_days``) cannot make a 20-day-old run
    support an entry: risk's own 14 days (the knob's default) decide."""
    class LongWindow(Runs):
        stale_days = 60

    clock = clock_at()
    view = ResearchView(LongWindow(run_at(CLOSE - dt.timedelta(days=20))), clock)
    assert view.stale_days == 60
    r = risk(tmp_path, clock=clock, research=view)
    assert r.stale_days == STALE_DAYS == 14
    assert codes(r.review(buy(AAA, limit="20", stop="19"))) == {"RESEARCH_STALE"}


def test_a_stale_final_run_does_not_unlock_a_fresh_provisional_one(tmp_path: Path) -> None:
    """RI-4: provisional evidence never triggers a trade on its own. A stale full run beside a fresh provisional one
    used to pass the "all provisional" test; risk now judges the fresh runs only."""
    clock = clock_at()
    stale_final = run_at(CLOSE - dt.timedelta(days=20))
    fresh_provisional = run_at(CLOSE - dt.timedelta(days=1), provisional=True, framework="S2602",
                               run_id="20260903T000000Z_AAA_S2602")
    r = risk(tmp_path, clock=clock, research=ResearchView(Runs(stale_final, fresh_provisional), clock))
    assert codes(r.review(buy(AAA, limit="20", stop="19"))) == {"RESEARCH_PROVISIONAL"}
    fresh_final = run_at(CLOSE - dt.timedelta(days=1))
    both = risk(tmp_path, clock=clock, research=ResearchView(Runs(fresh_final, fresh_provisional), clock))
    assert type(both.review(buy(AAA, limit="20", stop="19"))) is Approval  # a fresh final run: not on its own


def test_a_run_known_after_the_decision_is_a_leak_and_raises(tmp_path: Path) -> None:
    """A provider that hands risk a run first seen after the decision event is broken: the review raises, as a
    refused market read does, and records nothing (master prompt §19)."""
    class Leaky:
        def candidates(self, as_of: dt.datetime) -> list[Any]:
            return [run_at(CLOSE - dt.timedelta(days=1)), dataclasses.replace(
                run_at(CLOSE - dt.timedelta(days=1), sid=BBB), known_at=CLOSE + dt.timedelta(seconds=1))]

    clock = clock_at()
    r = risk(tmp_path, clock=clock, research=ResearchView(Leaky(), clock))
    with pytest.raises(LookAheadError, match="known only after"):
        r.review(buy(AAA, limit="20", stop="19"))
    assert list(r._ledger.records("risk_review")) == []
    assert codes(r.review(sell(AAA, qty=1))) == {"SHORT_SALE"}  # an exit reads no research: it is reviewed as ever


def test_a_run_whose_times_cannot_be_read_is_unreadable_not_fresh(tmp_path: Path) -> None:
    clock = clock_at()
    naive = dataclasses.replace(run_at(CLOSE - dt.timedelta(days=1)), generated_at=dt.datetime(2026, 9, 3))
    r = risk(tmp_path, clock=clock, research=ResearchView(Runs(naive), clock))
    assert codes(r.review(buy(AAA, limit="20", stop="19"))) == {"RESEARCH_UNREADABLE"}


def test_risk_takes_its_window_from_the_settings_knob(tmp_path: Path) -> None:
    from velocity.config import load
    from velocity.config.loader import RECEIPT_KEY
    cfg = tmp_path / "config"
    shutil.copytree(Path(__file__).resolve().parents[2] / "config", cfg)
    knobs = (cfg / "knobs.toml").read_text(encoding="utf-8")
    block = knobs.index("[knobs.research_stale_days]")
    (cfg / "knobs.toml").write_text(knobs[:block] + knobs[block:].replace("value = 14", "value = 2", 1),
                                    encoding="utf-8")
    secrets = (lambda name: "fake-receipt-key-for-tests-only-0123456789" if name == RECEIPT_KEY else "fake-token")
    settings = load("BACKTEST", config_dir=cfg, local_path=tmp_path / "absent.toml", secrets=secrets)
    clock = clock_at()
    r = Risk.from_settings(settings, exposure=Fixed(flat()), market=MarketView(store(), clock, vintage=LOADED),
                           research=ResearchView(Runs(run_at(CLOSE - dt.timedelta(days=3))), clock), contracts=US,
                           ledger=AppendLog.open(tmp_path / "bt.jsonl"))
    assert r.stale_days == 2 and codes(r.review(buy(AAA, limit="20", stop="19"))) == {"RESEARCH_STALE"}


@pytest.mark.parametrize("days", [0, -1, "14", 14.0, True])
def test_a_window_that_is_not_a_whole_number_of_days_is_refused(tmp_path: Path, days: Any) -> None:
    with pytest.raises(ValueError, match="stale_days"):
        risk(tmp_path, stale_days=days)


# --------------------------------------------------------------------------- duplicate orders (EX-2)


def test_a_buy_beside_a_working_buy_in_the_same_security_is_vetoed_after_sizing(tmp_path: Path) -> None:
    r = risk(tmp_path, exposure=Fixed(flat(working={AAA: (entry_order(AAA, 5, "20"),)})))
    verdict = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    assert type(verdict) is Vetoed and codes(verdict) == {"DUPLICATE_ORDER"}
    assert "S-NASDAQ:AAA (entry LMT for 5)" in verdict.reasons[0].text
    assert checked(r)["max_position_usd"]["allows"] > 0  # the limits were still computed and recorded
    assert type(r.review(buy(BBB, qty=1, limit="50", stop="49"))) is Approval  # another security is not a duplicate


def test_a_second_buy_of_one_security_at_one_close_is_vetoed(tmp_path: Path) -> None:
    r = risk(tmp_path)
    assert type(r.review(buy(AAA, qty=5, limit="20", stop="19"))) is Approval
    again = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    assert codes(again) == {"DUPLICATE_ORDER"} and "1 entry approval(s) earlier at this close" in again.reasons[0].text
    assert type(r.review(sell(AAA, qty=1))) is Vetoed  # nothing held: an approved entry is no holding (SHORT_SALE)


def test_a_veto_is_no_duplicate(tmp_path: Path) -> None:
    """Only an approval takes the side: a BUY vetoed for its stop leaves the next BUY of the security free."""
    r = risk(tmp_path)
    assert codes(r.review(buy(AAA, qty=5, limit="20", stop=None))) == {"NO_PROTECTIVE_STOP"}
    assert type(r.review(buy(AAA, qty=5, limit="20", stop="19"))) is Approval


def test_an_exit_beside_a_working_exit_is_vetoed_quietly_and_the_stop_is_no_duplicate(tmp_path: Path) -> None:
    """PAPER, 10 AAA held with their protective stop working: an EXIT passes (the stop is the one seller beside it,
    which execution cancels or resizes). With a working exit too, a second EXIT is DUPLICATE_ORDER, and no alert: the
    working exit already sells (not a stuck exit). A second exit at the same close is a duplicate too."""
    stop = working(AAA, "STP1", "protective", Side.SELL, Kind.STOP, 10)
    paper = dict(mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT))
    r = risk(tmp_path, exposure=Fixed(flat("300000", holdings={AAA: 10}, working={AAA: (stop,)})), **paper)
    first = r.review(sell(AAA, qty=4))
    assert type(first) is Approval
    assert codes(r.review(sell(AAA, qty=4))) == {"DUPLICATE_ORDER"}  # approved earlier at this close
    exit_order = working(AAA, "X1", "exit", Side.SELL, Kind.MARKET_ON_OPEN, 4)
    busy = risk(tmp_path, exposure=Fixed(flat("300000", holdings={AAA: 10}, working={AAA: (stop, exit_order)})),
                **paper)
    vetoed = busy.review(sell(AAA, qty=6, decision="exit-busy"))
    assert codes(vetoed) == {"DUPLICATE_ORDER"} and "X1 (exit MOO for 4)" in vetoed.reasons[0].text
    assert not any(a.alert_id.startswith("exit-vetoed:") for a in busy.alerts.all())  # type: ignore[union-attr]


@pytest.mark.parametrize("side", ["HOLD", None, "buy"])
def test_a_working_order_of_unknown_side_blocks_both_sides(tmp_path: Path, side: Any) -> None:
    odd = working(AAA, "Q1", "exit", side, Kind.MARKET_ON_OPEN, 1)
    r = risk(tmp_path, exposure=Fixed(flat(holdings={AAA: 10}, working={AAA: (odd,)})))
    assert "DUPLICATE_ORDER" in codes(r.review(buy(AAA, qty=1, limit="20", stop="19")))
    assert codes(r.review(sell(AAA, qty=1))) == {"DUPLICATE_ORDER"}


def test_a_backtest_never_stacks_a_second_buy_through_run(tmp_path: Path) -> None:
    """Two BUYs of AAA at one close, then a third while the first works (a GTC entry that did not fill): risk
    vetoes both stacked ones, so the simulator's own refusal (a SeamError that stops the run) is never reached."""
    first = SESSIONS[3]
    gtc = dict(qty=5, stop="9", session=first)
    a = dataclasses.replace(buy(AAA, limit="10", decision="a", **gtc))  # far below the $20 close: it works on
    a = dataclasses.replace(a, legs=(dataclasses.replace(a.legs[0], tif=TimeInForce.GTC), a.legs[1]))
    b = buy(AAA, limit="10", decision="b", **gtc)
    c = buy(AAA, qty=5, limit="10", stop="9", decision="c", session=SESSIONS[4])
    ex, journal = replay(tmp_path, {first: [a, b], SESSIONS[4]: [c]}, store(), first, SESSIONS[5])
    seen = verdicts(journal)
    assert seen["a"][0] == "APPROVED"
    assert seen["b"] == ("VETOED", ["DUPLICATE_ORDER"]) and seen["c"] == ("VETOED", ["DUPLICATE_ORDER"])
    assert [o.order_id for o in ex.working if o.side is Side.BUY] == ["S000001"]


# --------------------------------------------------------------------------- N-R2-1: a label exempts nothing


class Wrapper:
    """Juno's probe (S12-P02 round 2, N-R2-1): a wrapper that calls itself the stub and forwards only ``review`` to a
    real ``Risk`` whose views sit on another clock."""

    stub, name = True, "Wrapper"

    def __init__(self, inner: Risk, **extra: Any) -> None:
        self.inner, self.mode, self.risk_hash = inner, inner.mode, inner.risk_hash
        for key, value in extra.items():
            setattr(self, key, value)

    def review(self, proposal: Proposal) -> Any:
        return self.inner.review(proposal)


def off_clock_run(tmp_path: Path, risk_engine: Any) -> list[dict[str, object]]:
    clock = SimClock(CAL)
    bars = store()
    view = MarketView(bars, clock, vintage=LOADED)
    ex = SimExecutor(Portfolio(cash=D("100000")), store=bars, mode="BACKTEST")
    script = {SESSIONS[3]: [buy(SID, qty=1, limit="100", stop="95", session=SESSIONS[3])]}
    return run(timeline(CAL, SESSIONS[3], SESSIONS[3]), clock, view, Scripted(script), ex, risk_engine)


def off_clock(tmp_path: Path) -> Risk:
    """A real Risk whose views read on a clock at the month's last close: it would see the future of a run at DAY."""
    return risk(tmp_path, clock=clock_at(SESSIONS[-1]))


@pytest.mark.parametrize("extra, match", [
    ({}, "bound_to"),  # Juno's probe as written: no bound_to at all
    ({"fees": None, "halts": None}, "bound_to"),
    ({"bound_to": lambda clock: True}, "fees"),  # it answers bound_to, but names no cost schedule it plans with
    ({"bound_to": lambda clock: True, "fees": None}, "halts"),  # nor forwards a halt book
    ({"bound_to": lambda clock: 1, "halts": None, "fees": None}, "own clock"),  # only True says "on this clock"
])
def test_a_wrapper_labelled_stub_gets_no_exemption(tmp_path: Path, extra: dict[str, Any], match: str) -> None:
    with pytest.raises(SeamError, match=match):
        off_clock_run(tmp_path, Wrapper(off_clock(tmp_path), **extra))


def test_a_wrapper_that_forwards_bound_to_is_refused_on_another_clock(tmp_path: Path) -> None:
    inner = off_clock(tmp_path)
    with pytest.raises(SeamError, match="own clock"):
        off_clock_run(tmp_path, Wrapper(inner, bound_to=inner.bound_to, halts=None, fees=None))


def test_the_stub_answers_every_question_and_still_runs(tmp_path: Path) -> None:
    stub = ApproveAllRisk("BACKTEST")
    assert stub.bound_to(SimClock(CAL)) is True and stub.bound_to(object()) is True
    assert stub.fees is None and stub.halts is None
    journal = off_clock_run(tmp_path, stub)
    assert [line["verdict"] for line in journal if line.get("kind") == "risk_review"] == ["APPROVED"]


def test_the_stub_label_still_refuses_an_account_executor(tmp_path: Path) -> None:
    class PaperDesk:
        mode = "PAPER"

    clock = SimClock(CAL)
    wrapper = Wrapper(risk(tmp_path, clock=clock), bound_to=lambda c: True, halts=None, fees=None)
    with pytest.raises(SeamError, match="stub"):
        run(timeline(CAL, DAY, DAY), clock, MarketView(store(), clock), Scripted({}), PaperDesk(),  # type: ignore
            wrapper)


# --------------------------------------------------------------------------- P3-3: the earnings calendar folder


class NoReleases:
    def release_times(self, cik: int, kind: str, as_of: dt.datetime) -> list[dt.datetime]:
        return []


def test_the_earnings_wiring_refuses_a_calendar_folder_that_does_not_exist(tmp_path: Path) -> None:
    clock = clock_at()
    with pytest.raises(FileNotFoundError, match="does not exist"):
        events_view(clock, CAL, NoReleases(), {SID: 1}, calendars=tmp_path / "earnings-typo")
    assert events_view(clock, CAL, NoReleases(), {SID: 1}, calendars=tmp_path).bound_to(clock)  # exists, empty
    assert events_view(clock, CAL, NoReleases(), {SID: 1}).bound_to(clock)  # no calendar asked for (a backtest)


def test_a_calendar_file_skipped_for_its_name_is_logged(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    from velocity.data import earnings as er
    text = "symbol,name,reportDate,fiscalDateEnding,estimate,currency,timeOfTheDay\nLHX,L3Harris,2026-10-23,,,USD,\n"
    (tmp_path / "av_calendar_20261012T130000Z.csv").write_text(text, encoding="utf-8")
    (tmp_path / "av_calendar_2026-10-12.csv").write_text(text, encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="velocity.data.earnings"):
        rows = er.saved_calendars(tmp_path)
    assert [r.symbol for r in rows] == ["LHX"]
    skipped = [rec.getMessage() for rec in caplog.records if "skipped" in rec.getMessage()]
    assert len(skipped) == 1 and "av_calendar_2026-10-12.csv" in skipped[0]
