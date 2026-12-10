"""S12-P06: stale data, stale research and duplicate-order guards (EX-2, RI-4, ADR-016, ADR-018 rule 3).

- **Stale bars:** risk vetoes an entry unless the security's newest closed bar is the decision session's
  (``STALE_BARS``). Exits never wait for data. Any proposal not for the newest session the exchange calendar says has
  closed is ``STALE_SESSION``, decided before anything of the close is read (Juno's round-1 review, P2-1).
- **Stale research:** risk counts a run only inside its own window (``research.stale_days``), whatever the provider
  gives; only provisional fresh runs are ``RESEARCH_PROVISIONAL`` (RI-4); a run known after the decision time raises,
  in the research view and in risk (P3-2).
- **Duplicates:** no order stacked on another in a security (``DUPLICATE_ORDER``): working or approved earlier at the
  close; the position's protective stop is not a duplicate of an exit. A BUY's stop is a sell order, so a BUY waits
  beside any order, and a held security is never bought again (``ALREADY_HELD``; P1-1). The kill switch proposes no
  sale beside a working or approved sell, and a vetoed kill sale is always alerted (P2-2).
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

from test_risk_engine import (AAA, BBB, CAL, CLOSES, DAY, HASH, HISTORY, LOADED, PAPER_ACCOUNT, PAPER_LIMITS, SESSIONS,
                              SID, US, Account, Fixed, Runs, buy, candidate, checked, clock_at, codes, entry_order,
                              flat, last_review, risk, sell, store)
from velocity.data.bars import make_bar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, Phase, SimClock, timeline
from velocity.engine.fills import Kind, Side, TimeInForce
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, SimExposure, run
from velocity.engine.view import LookAheadError, MarketView, ResearchView
from velocity.engine.wiring import events_view
from velocity.ledger import AppendLog
from velocity.orchestrator import Action, DecisionContext, Leg, Proposal, Reason, WorkingOrder
from velocity.research.botdata import STALE_DAYS
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.engine import Risk
from velocity.risk.halts import Trigger
from velocity.risk.stub import ApproveAllRisk

UTC = dt.timezone.utc
CLOSE = CAL.close_utc(DAY)  # the decision event: DAY's close (2026-09-04, a Friday)
BEFORE = SESSIONS[2]  # the session before DAY (2026-09-03)
_n = itertools.count(1)


class Counted(Fixed):
    """An exposure source that counts its reads."""

    reads = 0

    def exposure(self) -> Any:
        self.reads += 1
        return super().exposure()


def bars_without(sid: str, *days: dt.date) -> BarStore:
    """The test market (``HISTORY``: 21 whole sessions before DAY, S13-P07 F2) with ``sid``'s bars of ``days`` left out
    (a missed refresh, a halt or a suspension)."""
    s = BarStore()
    for security, close in CLOSES.items():
        s.add(make_bar(security, security.split(":")[1], d, close, close, close, close, 10**6, "test", LOADED)
              for d in HISTORY if security != sid or d not in days)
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
    r = risk(tmp_path, bars=bars_without(AAA, DAY))
    verdict = r.review(buy(AAA, limit="20", stop="19"))
    assert type(verdict) is Vetoed and codes(verdict) == {"STALE_BARS"}
    assert f"its newest closed bar: {BEFORE.isoformat()}" in verdict.reasons[0].text
    assert last_review(r)["checks"] == []  # nothing sized on it
    assert type(r.review(buy(BBB, limit="50", stop="49"))) is Approval
    # 2026-11-18 (Juno's S12-P06 review, P1-1): a held AAA is no longer bought here (ALREADY_HELD), so the exit has its
    # own book; an exit is never blocked by stale bars: the stop protects meanwhile
    held = risk(tmp_path, bars=bars_without(AAA, DAY), exposure=Fixed(flat(holdings={AAA: 10})))
    exit_ = held.review(sell(AAA, qty=10))
    assert type(exit_) is Approval and exit_.verdict == "APPROVED"


def test_an_entry_with_no_bar_in_31_days_is_stale_too(tmp_path: Path) -> None:
    verdict = risk(tmp_path, bars=bars_without(AAA, *HISTORY)).review(buy(AAA, limit="20", stop="19"))
    assert codes(verdict) == {"STALE_BARS"} and "none in 31 days" in verdict.reasons[0].text


def test_an_entry_decided_for_an_older_session_than_the_calendar_says_is_vetoed(tmp_path: Path) -> None:
    """The clock's calendar says DAY has closed; a BUY for the session before, on an exposure of that session (so the
    exposure check does not catch it), is STALE_SESSION."""
    book = Counted(flat(day=BEFORE))
    r = risk(tmp_path, exposure=book)
    verdict = r.review(buy(AAA, limit="20", stop="19", session=BEFORE))
    assert type(verdict) is Vetoed and codes(verdict) == {"STALE_SESSION"}
    assert f"the newest session the calendar says has closed is {DAY.isoformat()}" in verdict.reasons[0].text
    # decided first (Juno's S12-P06 review, P2-1): no exposure read, nothing observed, nothing of a close recorded
    assert book.reads == 0 and r.halts.marks() == ()
    assert (last_review(r)["exposure_session"], last_review(r)["halt_state"]) == (None, None)


def test_a_buy_for_a_later_session_than_the_newest_closed_is_a_recorded_veto_not_a_raise(tmp_path: Path) -> None:
    """Juno's S12-P06 review, P3-3 (J03): a BUY for a session that has not closed (on an exposure of that session, so
    the exposure check does not catch it) is STALE_SESSION, recorded, never a LookAheadError from a bar read."""
    later = SESSIONS[4]
    r = risk(tmp_path, exposure=Fixed(flat(day=later)))
    verdict = r.review(buy(AAA, limit="20", stop="19", session=later))
    assert type(verdict) is Vetoed and codes(verdict) == {"STALE_SESSION"}
    assert last_review(r)["decision_id"] == verdict.decision_id and last_review(r)["verdict"] == "VETOED"


@pytest.mark.parametrize("mode", ["BACKTEST", "PAPER"])
def test_a_proposal_for_another_session_reads_nothing_of_the_close_and_forgets_nothing(tmp_path: Path,
                                                                                         mode: str) -> None:
    """Juno's S12-P06 review, P2-1: STALE_SESSION is decided before anything of the close is read. A BUY for the
    session before, between two BUYs of AAA at DAY's close, is vetoed for that alone (no exposure read, no halt
    observed for the past session, no alert), and the close keeps its approval: the second BUY of AAA is still
    DUPLICATE_ORDER, and the settled cash still counts the first one's outlay."""
    kw: dict[str, Any] = dict(mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT),
                              exposure=Fixed(flat("300000"))) if mode == "PAPER" else {}
    r = risk(tmp_path, **kw)
    marks_before = r.halts.marks()
    assert type(r.review(buy(AAA, qty=5, limit="20", stop="19", decision="first"))) is Approval
    outlay = D(checked(r)["settled_cash"]["outlay"])
    old = r.review(buy(BBB, qty=1, limit="50", stop="49", decision="old", session=BEFORE))
    assert type(old) is Vetoed and codes(old) == {"STALE_SESSION"}
    record = last_review(r)
    assert (record["exposure_session"], record["halt_state"], record["checks"]) == (None, None, [])
    again = r.review(buy(AAA, qty=5, limit="20", stop="19", decision="again"))
    assert codes(again) == {"DUPLICATE_ORDER"} and "1 entry approval(s) earlier at this close" in again.reasons[0].text
    assert D(checked(r)["settled_cash"]["committed"]) == outlay > 0
    assert r.halts.state(BEFORE).halts == () and len(r.halts.marks()) == len(marks_before) + 1  # DAY's only
    if mode == "PAPER":
        assert [a.alert_id for a in r.alerts.all()] == []  # type: ignore[union-attr]


def test_an_exit_for_another_session_is_vetoed_too_and_alerted(tmp_path: Path) -> None:
    """An exit is never blocked by stale data, but one decided for another session than the newest closed is reviewed
    against no close (the executor would refuse its approval at submit: "approval … is for …"): STALE_SESSION, and
    in PAPER the operator hears of it (the position's stop still protects it)."""
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT),
             exposure=Fixed(flat("300000", holdings={AAA: 10})))
    old = dataclasses.replace(sell(AAA, qty=10, decision="old-exit"), session=BEFORE)
    assert codes(r.review(old)) == {"STALE_SESSION"}
    assert "exit-vetoed:old-exit" in {a.alert_id for a in r.alerts.all()}  # type: ignore[union-attr]
    assert type(r.review(sell(AAA, qty=10))) is Approval  # the same exit at this close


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
    journaled. Since S13-P07 F2 (ADR-020) the BUY on the next session, with its own bar, is ``SPREAD_UNKNOWN``: its 21
    sessions hold the hole (design §2.7: a missing session blocks entries for about a month). A BUY of BBB on that
    session, with a whole window, is approved and works at the next open (before F2, the "fresh" AAA BUY was)."""
    first, second = SESSIONS[3], SESSIONS[4]
    script = {first: [buy(AAA, qty=5, limit="20", stop="19", decision="stale", session=first)],
              second: [buy(AAA, qty=5, limit="20", stop="19", decision="fresh", session=second),
                       buy(BBB, qty=5, limit="50", stop="48", decision="whole", session=second)]}
    ex, journal = replay(tmp_path, script, bars_without(AAA, first), first, SESSIONS[5])
    seen = verdicts(journal)
    assert seen["stale"] == ("VETOED", ["STALE_BARS"]) and seen["fresh"] == ("VETOED", ["SPREAD_UNKNOWN"])
    assert seen["whole"][0] == "APPROVED"
    assert ex.holdings() == {BBB: 5}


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


class Leaky:
    """A broken provider: beside AAA's run it hands over a BBB run first seen a second after the decision event."""

    def candidates(self, as_of: dt.datetime) -> list[Any]:
        return [run_at(CLOSE - dt.timedelta(days=1)), dataclasses.replace(
            run_at(CLOSE - dt.timedelta(days=1), sid=BBB), known_at=CLOSE + dt.timedelta(seconds=1))]


def unchecked(provider: Any, clock: SimClock) -> ResearchView:
    """A research view whose own leak check is bypassed: it passes the provider's runs straight through. Risk does not
    trust the view (independence), so a leak still raises in risk."""
    view = ResearchView(provider, clock)
    view.candidates = lambda: list(provider.candidates(clock.now()))  # type: ignore[method-assign]
    return view


def test_the_research_view_refuses_a_run_known_after_now(tmp_path: Path) -> None:
    """Juno's S12-P06 review, P3-2: the view re-checks what the provider returns, as ``MarketView.bars_between``
    re-checks the store, so a leak never reaches the Orchestrator's decisions or features. A read that raises is not
    kept: the next read checks again."""
    view = ResearchView(Leaky(), clock_at())
    for _ in range(2):
        with pytest.raises(LookAheadError, match=r"known only after .*20260831T000000Z_BBB_S2601"):
            view.candidates()


@pytest.mark.parametrize("view_checks", [True, False], ids=["view-checks", "view-bypassed"])
def test_a_run_known_after_the_decision_is_a_leak_and_raises(tmp_path: Path, view_checks: bool) -> None:
    """A provider that hands risk a run first seen after the decision event is broken: the review raises, as a
    refused market read does, and records nothing (master prompt §19). Raised by the view (passed on by risk as a
    raise, never as an unreadable feed), and by risk's own check when the view's is bypassed: the leaked run is
    another security's, so risk checks every run, not only the proposal's."""
    clock = clock_at()
    view = ResearchView(Leaky(), clock) if view_checks else unchecked(Leaky(), clock)
    r = risk(tmp_path, clock=clock, research=view)
    with pytest.raises(LookAheadError, match="known only after"):
        r.review(buy(AAA, limit="20", stop="19"))
    assert list(r._ledger.records("risk_review")) == []
    assert codes(r.review(sell(AAA, qty=1))) == {"SHORT_SALE"}  # an exit reads no research: it is reviewed as ever


@pytest.mark.parametrize("view_checks", [True, False], ids=["view-checks", "view-bypassed"])
def test_a_run_first_seen_exactly_at_the_decision_time_is_known(tmp_path: Path, view_checks: bool) -> None:
    """Juno's S12-P06 review, P3-3 (J12): the provider's rule is ``known_at <= as_of``, so a run first seen at the
    decision event itself is known then, in the view and in risk's own check: it supports the entry."""
    clock = clock_at()
    at_close = run_at(CLOSE)  # generated and first seen at DAY's close, the decision event
    view = ResearchView(Runs(at_close), clock) if view_checks else unchecked(Runs(at_close), clock)
    assert [c.run_id for c in view.candidates()] == [at_close.run_id]
    assert type(risk(tmp_path, clock=clock, research=view).review(buy(AAA, limit="20", stop="19"))) is Approval


def test_a_stale_run_that_another_run_may_have_replaced_does_not_block_a_fresh_one(tmp_path: Path) -> None:
    """Juno's S12-P06 review, P3-3 (J10): RESEARCH_AMBIGUOUS is judged on the fresh runs only ("every fresh run").
    The provider keeps runs 60 days, risk 14. AAA's run of 20 days ago is stale by risk's window, and a run of
    another company key on its ticker and framework, 18 days old, may have replaced it; AAA's fresh run of yesterday
    is newer than both, so nothing may have replaced it: the entry passes. The stale pair alone would be ambiguous."""
    class LongWindow(Runs):
        stale_days = 60

    def aaa(days: int, key: str, sid: str | None) -> Any:
        return run_at(CLOSE - dt.timedelta(days=days), sid=AAA, company_key=key, security_id=sid,
                      run_id=f"{days:02d}d_AAA_S2601")

    stale, fresh = aaa(20, "TICKER:AAA:TEST", AAA), aaa(1, "TICKER:AAA:TEST", AAA)
    other = aaa(18, "TICKER:AAA:OTHER", None)  # another company key on AAA's ticker and framework
    clock = clock_at()
    r = risk(tmp_path, clock=clock, research=ResearchView(LongWindow(stale, other, fresh), clock))
    assert type(r.review(buy(AAA, limit="20", stop="19"))) is Approval
    wide = risk(tmp_path, clock=clock, research=ResearchView(LongWindow(stale, other, fresh), clock), stale_days=30)
    verdict = wide.review(buy(AAA, limit="20", stop="19"))  # the control: within 30 days the stale run counts, doubted
    assert codes(verdict) == {"RESEARCH_AMBIGUOUS"} and "20d_AAA_S2601" in verdict.reasons[0].text


def test_a_run_whose_times_cannot_be_read_is_unreadable_not_fresh(tmp_path: Path) -> None:
    clock = clock_at()
    naive = dataclasses.replace(run_at(CLOSE - dt.timedelta(days=1)), generated_at=dt.datetime(2026, 9, 3))
    r = risk(tmp_path, clock=clock, research=ResearchView(Runs(naive), clock))
    assert codes(r.review(buy(AAA, limit="20", stop="19"))) == {"RESEARCH_UNREADABLE"}


def test_risk_takes_its_window_from_the_settings_knob(tmp_path: Path, knob_constant) -> None:
    from velocity.config import load
    from velocity.config.loader import RECEIPT_KEY
    cfg = tmp_path / "config"
    shutil.copytree(Path(__file__).resolve().parents[2] / "config", cfg)
    knobs = (cfg / "knobs.toml").read_text(encoding="utf-8")
    block = knobs.index("[knobs.research_stale_days]")
    (cfg / "knobs.toml").write_text(knobs[:block] + knobs[block:].replace("value = 14", "value = 2", 1),
                                    encoding="utf-8")
    # the constant changes with the knob, or the start refuses (ADR-002 rule 6, 2026-12-10), but only while load()
    # runs: STALE_DAYS is 14 again before risk is built, so a window of 2 proves risk reads the settings, neither its
    # default bound at import nor the constant read when it is built (Juno's S14-P01 K1 review, F2)
    secrets = (lambda name: "fake-receipt-key-for-tests-only-0123456789" if name == RECEIPT_KEY else "fake-token")
    with knob_constant("research_stale_days", 2):
        settings = load("BACKTEST", config_dir=cfg, local_path=tmp_path / "absent.toml", secrets=secrets)
    from velocity.research import botdata
    assert botdata.STALE_DAYS == 14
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
    # nothing held: an approved entry is no holding (SHORT_SALE), and an entry approval never blocks a sale
    assert codes(r.review(sell(AAA, qty=1))) == {"SHORT_SALE"}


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
    assert codes(r.review(buy(AAA, qty=1, limit="20", stop="19"))) == {"ALREADY_HELD", "DUPLICATE_ORDER"}
    assert codes(r.review(sell(AAA, qty=1))) == {"DUPLICATE_ORDER"}
    alone = risk(tmp_path, exposure=Fixed(flat(working={AAA: (odd,)})))  # nothing held: the order alone blocks a BUY
    assert codes(alone.review(buy(AAA, qty=1, limit="20", stop="19"))) == {"DUPLICATE_ORDER"}


def test_a_backtest_never_stacks_a_second_buy_through_run(tmp_path: Path) -> None:
    """Two BUYs of AAA at one close, then a third while the first works (a GTC entry that did not fill): risk
    vetoes both stacked ones, so the simulator's own refusal (a SeamError that stops the run) is never reached."""
    first = SESSIONS[3]
    gtc = dict(qty=5, stop="9", session=first)
    a = buy(AAA, limit="10", decision="a", **gtc)  # far below the $20 close, and GTC: it works on
    a = dataclasses.replace(a, legs=(dataclasses.replace(a.legs[0], tif=TimeInForce.GTC), a.legs[1]))
    b = buy(AAA, limit="10", decision="b", **gtc)
    c = buy(AAA, qty=5, limit="10", stop="9", decision="c", session=SESSIONS[4])
    ex, journal = replay(tmp_path, {first: [a, b], SESSIONS[4]: [c]}, store(), first, SESSIONS[5])
    seen = verdicts(journal)
    assert seen["a"][0] == "APPROVED"
    assert seen["b"] == ("VETOED", ["DUPLICATE_ORDER"]) and seen["c"] == ("VETOED", ["DUPLICATE_ORDER"])
    assert [o.order_id for o in ex.working if o.side is Side.BUY] == ["S000001"]


# --------------------------------------------------------------------------- no adds: a BUY's stop is a sell (P1-1)


def test_a_buy_of_a_held_security_is_vetoed_with_its_stop_working_or_not(tmp_path: Path) -> None:
    """Juno's S12-P06 review, P1-1: every BUY carries a protective SELL STP, so in a held security it would be a
    second sell order on one position (ADR-018 rule 3), and the product has no adds. With the position's stop working:
    ALREADY_HELD and DUPLICATE_ORDER, nothing approved. Held with no order working (a stop not yet replaced):
    ALREADY_HELD alone. A working stop with nothing held: DUPLICATE_ORDER alone. Sized first: the record keeps the
    limits."""
    stop = working(AAA, "STP1", "protective", Side.SELL, Kind.STOP, 10)
    r = risk(tmp_path, exposure=Fixed(flat(holdings={AAA: 10}, working={AAA: (stop,)})))
    verdict = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    assert type(verdict) is Vetoed and codes(verdict) == {"ALREADY_HELD", "DUPLICATE_ORDER"}
    text = " ".join(x.text for x in verdict.reasons)
    assert "10 shares of NASDAQ:AAA are held: no adds" in text and "STP1 (protective STP for 10)" in text
    assert [leg["approved"] for leg in last_review(r)["legs"]] == [0, 0] and checked(r)["max_positions"]["allows"] == 5
    bare = risk(tmp_path, exposure=Fixed(flat(holdings={AAA: 1})))  # one share is held too
    assert codes(bare.review(buy(AAA, qty=5, limit="20", stop="19"))) == {"ALREADY_HELD"}
    orphan = risk(tmp_path, exposure=Fixed(flat(working={AAA: (stop,)})))
    assert codes(orphan.review(buy(AAA, qty=5, limit="20", stop="19"))) == {"DUPLICATE_ORDER"}
    assert type(r.review(buy(BBB, qty=1, limit="50", stop="49"))) is Approval  # another security is free


def test_a_buy_beside_a_working_full_exit_is_vetoed(tmp_path: Path) -> None:
    stop = working(AAA, "STP1", "protective", Side.SELL, Kind.STOP, 10)
    full_exit = working(AAA, "X1", "exit", Side.SELL, Kind.LIMIT, 10)
    r = risk(tmp_path, exposure=Fixed(flat(holdings={AAA: 10}, working={AAA: (stop, full_exit)})))
    verdict = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    assert codes(verdict) == {"ALREADY_HELD", "DUPLICATE_ORDER"} and "X1 (exit LMT for 10)" in verdict.reasons[1].text


def test_an_exit_approved_at_this_close_blocks_a_buy_of_the_security(tmp_path: Path) -> None:
    """An EXIT of AAA approved earlier at this close, then a BUY of AAA: vetoed, the exit approval named; and the
    other way round, an entry approved first does not block an exit of another security's shares (the control)."""
    r = risk(tmp_path, exposure=Fixed(flat(holdings={AAA: 10})))
    assert type(r.review(sell(AAA, qty=10))) is Approval
    verdict = r.review(buy(AAA, qty=5, limit="20", stop="19"))
    assert codes(verdict) == {"ALREADY_HELD", "DUPLICATE_ORDER"}
    assert "1 exit approval(s) earlier at this close" in verdict.reasons[1].text
    assert "entry approval" not in verdict.reasons[1].text  # an exit approval is named as one, never as an entry


def test_a_scripted_add_never_reaches_the_executors_refusal_through_run(tmp_path: Path) -> None:
    """Juno's probes P1-P3 through ``run()`` with the real risk engine: a BUY beside a working full exit, a BUY and a
    full exit at one close, and an add two closes later used to be approved and then stopped the run with the
    simulator's SeamError ("has a working full exit", "already has a protective stop"). Risk now vetoes each, so the
    run goes on to the end."""
    s = SESSIONS

    def exit_(qty: int, session: dt.date, kind: Kind, tif: TimeInForce, decision: str) -> Proposal:
        leg = Leg("exit", Side.SELL, kind, qty, limit=D("30") if kind is Kind.LIMIT else None, tif=tif)
        return Proposal(decision, session, AAA, Action.EXIT, (Reason("TEST", "test"),), legs=(leg,))

    def bracket(session: dt.date, decision: str) -> Proposal:
        return buy(AAA, qty=5, limit="20", stop="19", decision=decision, session=session)

    cases = {
        "beside a working full exit": {s[3]: [bracket(s[3], "b")], s[4]: [exit_(5, s[4], Kind.LIMIT, TimeInForce.GTC,
                                                                                "x")],
                                       s[5]: [bracket(s[5], "add")]},
        "with a full exit at one close": {s[3]: [bracket(s[3], "b")],
                                          s[4]: [exit_(5, s[4], Kind.MARKET_ON_OPEN, TimeInForce.DAY, "x"),
                                                 bracket(s[4], "add")]},
        "two closes later": {s[3]: [bracket(s[3], "b")], s[5]: [bracket(s[5], "add")]},
    }
    for n, (name, script) in enumerate(cases.items()):
        ex, journal = replay(tmp_path / str(n), script, store(), s[3], s[7])
        seen = verdicts(journal)
        assert seen["b"][0] == "APPROVED" and seen["add"] == ("VETOED", ["ALREADY_HELD", "DUPLICATE_ORDER"]), name
        assert sum(f.quantity for f in ex.fills if f.side is Side.BUY) == 5, name  # the one entry only


# --------------------------------------------------------------------------- the kill switch's sale (P2-2)


def kill_book(tmp_path: Path, *orders: WorkingOrder, clock: SimClock | None = None) -> tuple[Risk, Fixed]:
    """PAPER, 10 AAA held with its stop working (and ``orders``), and a REDUCE of 3 explained shares tripped at DAY."""
    book = Fixed(flat("300000", holdings={AAA: 10},
                      working={AAA: (working(AAA, "STP1", "protective", Side.SELL, Kind.STOP, 10), *orders)}))
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), exposure=book, clock=clock)
    r.halts.trip(Trigger.KNOWN_QTY_DIFF, text="a duplicate fill of 3", at=r._market.now(), security_id=AAA,
                 quantity=3, session=DAY)
    return r, book


def test_reduce_waits_beside_a_working_sell_and_sells_the_excess_at_a_later_close(tmp_path: Path) -> None:
    """Juno's S12-P06 review, P2-2 (her probe P4): beside a working market-on-open TRIM, REDUCE's one sale would be
    DUPLICATE_ORDER and never come again. It is not proposed while that sell works; at the next close, the TRIM gone
    (it sold 2 at the open), it is proposed and approved."""
    clock = clock_at()
    r, book = kill_book(tmp_path, working(AAA, "T1", "exit", Side.SELL, Kind.MARKET_ON_OPEN, 2), clock=clock)
    r.observe_close(DAY)
    assert r.kill_sales(DAY) == []
    nxt = SESSIONS[4]
    clock.advance(Event(CAL.close_utc(nxt), Phase.CLOSE, nxt))
    book.value = flat("300040", day=nxt, holdings={AAA: 8},
                      working={AAA: (working(AAA, "STP1", "protective", Side.SELL, Kind.STOP, 8),)})
    r.observe_close(nxt)
    sales = r.kill_sales(nxt)
    assert [(p.action, [g.quantity for g in p.legs], p.reasons[0].code) for p in sales] == [
        (Action.TRIM, [3], "KILL_REDUCE")]
    assert type(r.review(sales[0])) is Approval


def test_reduce_waits_for_an_exit_approved_at_this_close(tmp_path: Path) -> None:
    """Only this close's approvals hold the sale back: at the next close the exit of 2 has sold (the exposure says so),
    and REDUCE's sale is proposed even before anything else is reviewed or observed at that close."""
    clock = clock_at()
    r, book = kill_book(tmp_path, clock=clock)
    assert type(r.review(sell(AAA, qty=2))) is Approval  # an exit of 2 approved at DAY's close
    assert r.kill_sales(DAY) == []  # its sale would be stacked on it: it waits for a later close
    nxt = SESSIONS[4]
    clock.advance(Event(CAL.close_utc(nxt), Phase.CLOSE, nxt))
    book.value = flat("300040", day=nxt, holdings={AAA: 8},
                      working={AAA: (working(AAA, "STP1", "protective", Side.SELL, Kind.STOP, 8),)})
    assert [[g.quantity for g in p.legs] for p in r.kill_sales(nxt)] == [[3]]


def test_a_vetoed_kill_sale_is_always_alerted(tmp_path: Path) -> None:
    """A kill sale vetoed only for a code that is quiet for an ordinary exit (DUPLICATE_ORDER: here an exit approved
    between its proposal and its review) still tells the operator, urgent, naming the halt: REDUCE proposes its sale
    once. An ordinary exit vetoed the same way stays quiet."""
    r, _ = kill_book(tmp_path)
    sales = r.kill_sales(DAY)
    assert [g.quantity for p in sales for g in p.legs] == [3]
    assert type(r.review(sell(AAA, qty=2, decision="own-exit"))) is Approval
    assert codes(r.review(sales[0])) == {"DUPLICATE_ORDER"}
    assert codes(r.review(sell(AAA, qty=1, decision="plain"))) == {"DUPLICATE_ORDER"}
    alerts = {a.alert_id: a for a in r.alerts.all()}  # type: ignore[union-attr]
    kill = alerts[f"exit-vetoed:{sales[0].decision_id}"]
    assert kill.urgent and "the kill switch's TRIM of NASDAQ:AAA" in kill.text and "KNOWN_QTY_DIFF" in kill.text
    assert "exit-vetoed:plain" not in alerts


def test_a_kill_sale_reviewed_again_raises_no_alert(tmp_path: Path) -> None:
    """A kill sale approved, then reviewed again (a caller that repeats it): ALREADY_REVIEWED and DUPLICATE_ORDER, and
    no alert, since the first review's approval stands and its sale goes."""
    r, _ = kill_book(tmp_path)
    sale = r.kill_sales(DAY)[0]
    assert type(r.review(sale)) is Approval
    assert codes(r.review(sale)) == {"ALREADY_REVIEWED", "DUPLICATE_ORDER"}
    assert not any(a.alert_id.startswith("exit-vetoed:") for a in r.alerts.all())  # type: ignore[union-attr]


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
