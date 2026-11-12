"""S11-P09: Juno's S11-P01 review, findings 9 to 11 (docs/reviews/S11-P01_REVIEW_2026-10-12.md).

- F9: one serializer for the journal and the ledger (``velocity.ledger.stored``: Decimals as text); the journal's
  ``decision`` and ``risk_review`` lines are the ledger's records (``velocity.decision.v1``, ``velocity.risk_review.v1``).
- F10: a backtest that reads research through ``ResearchView`` writes nothing into the research folder, and a file the
  mirror has not recorded stays invisible to it.
- F11: on both clocks the views read at the decision event's time; ``RealClock.advance`` checks the wall time has
  reached the event; a PAPER run takes ``RealClock`` and names its code and settings.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from test_botdata import arrive
from test_research_s06_p02 import AIRO_ID, SEEN, put, report, snapshot
from test_risk_engine import CAL, LOADED, SESSIONS, SID, WHY, Runs, candidate
from test_risk_seam import BuyOnceThenHold, wired
from velocity.data.bars import make_bar
from velocity.data.store import BarStore
from velocity.engine import clock as clock_module
from velocity.engine.clock import EventNotYet, Phase, RealClock, SimClock, timeline
from velocity.engine.fills import Kind, Side
from velocity.engine.journal import (LEDGER_OWN, SCHEMA, RunStamp, decision_line, decision_record, from_ledger,
                                     portfolio_state_ref)
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, run
from velocity.engine.view import MarketView, ResearchView
from velocity.features.research import research_features
from velocity.ledger import AppendLog, LedgerRefused, stored
from velocity.ledger.log import REQUIRED
from velocity.orchestrator import Action, DecisionContext, Leg, Proposal, Reason
from velocity.research.archive import LEGACY_ARRIVALS
from velocity.research.provider import FileResearchProvider
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.record import RISK_ONLY
from velocity.risk.stub import ApproveAllRisk

UTC = dt.timezone.utc
DAYS = SESSIONS[:4]


def no_float(value: Any) -> bool:
    if isinstance(value, dict):
        return all(no_float(v) for v in value.values())
    if isinstance(value, list):
        return all(no_float(v) for v in value)
    return not isinstance(value, float)


class Capture:
    """Wraps an Orchestrator and keeps each close's context and proposals, to rebuild the ledger's records."""

    name = "capture.v1"

    def __init__(self, inner: Any) -> None:
        self.inner, self.closes = inner, []  # type: ignore[var-annotated]

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        proposals = list(self.inner.decide(ctx))
        self.closes.append((ctx, proposals))
        return proposals


# --------------------------------------------------------------------------- F9: one serializer, one shape


def test_the_journal_is_json_with_decimals_as_text_and_no_float(tmp_path: Path) -> None:
    """The review's probe C: ``json.dumps(journal)`` raised TypeError on any leg with a price."""
    clock, view, executor, risk, _ = wired(tmp_path)
    journal = run(timeline(CAL, DAYS[0], DAYS[-1]), clock, view, BuyOnceThenHold(), executor, risk)
    assert json.loads(json.dumps(journal)) == journal and no_float(journal)
    buy = next(j for j in journal if j["kind"] == "decision" and j["action"] == "BUY")
    assert buy["legs"][1]["stop"] == "90" and buy["legs"][1]["tif"] == "GTC"  # type: ignore[index]
    assert buy["as_of"] == DAYS[0].isoformat() and "session" not in buy
    assert buy["created_at"] == CAL.close_utc(DAYS[0]).isoformat()


@pytest.mark.parametrize("research", [True, False], ids=["approved", "vetoed"])
def test_each_journal_line_is_the_ledgers_record_less_the_ledgers_own_fields(tmp_path: Path, research: bool) -> None:
    """PARITY test 2 compares the journal with the ledger: a ``decision`` line is the record the decision writer
    appends, and a ``risk_review`` line is the risk engine's own record, each read back less ``seq``, ``prev_hash``,
    ``hash`` and ``written_at`` (and, for a review, the two fields only risk sees)."""
    clock, view, executor, risk, ledger = wired(tmp_path, research=research)
    rules = Capture(BuyOnceThenHold())
    journal = run(timeline(CAL, DAYS[0], DAYS[-1]), clock, view, rules, executor, risk)
    stamp = RunStamp("BACKTEST", rules.name)
    with AppendLog.open(tmp_path / "decisions.jsonl", mode="BACKTEST") as decisions:
        for ctx, proposals in rules.closes:
            for p in proposals:
                decisions.append("decision", decision_record(p, stamp, created_at=ctx.now,
                                                             portfolio_state_ref=portfolio_state_ref(ctx)))
        recorded = [from_ledger(r) for r in decisions.records("decision")]
    assert recorded == [j for j in journal if j["kind"] == "decision"] and len(recorded) == len(DAYS)
    reviews = {r["decision_id"]: from_ledger(r) for r in ledger.records("risk_review")}
    lines = [j for j in journal if j["kind"] == "risk_review"]
    assert lines and [reviews[str(j["decision_id"])] for j in lines] == lines
    first = lines[0]
    assert (first["stage"], first["valid_for_session"], first["mode"], first["risk_hash"]) == (
        "REVIEW", DAYS[0].isoformat(), "BACKTEST", risk.risk_hash)
    assert [(g["leg"], g["side"], g["kind"], g["tif"], g["stop"]) for g in first["legs"]] == [  # type: ignore[union-attr]
        ("entry", "BUY", "MOO", "DAY", None), ("protective", "SELL", "STP", "GTC", "90")]
    assert not set(RISK_ONLY) & set(first) and set(RISK_ONLY) <= set(next(ledger.records("risk_review")))
    assert first["verdict"] == ("SHRUNK" if research else "VETOED")
    for line in recorded:
        assert set(REQUIRED["decision"]) <= set(line) and line["schema"] == SCHEMA and line["mode"] == "BACKTEST"
        assert line["strategy_version"] == "capture.v1" and line["model_id"] is None


def test_from_ledger_drops_only_the_ledgers_own_fields_and_the_reviews_risk_only_fields() -> None:
    record = {"kind": "decision", "decision_id": "d", "seq": 1, "prev_hash": "0", "hash": "1", "written_at": "t",
              "checks": [1]}
    assert from_ledger(record) == {"kind": "decision", "decision_id": "d", "checks": [1]}
    review = {**record, "kind": "risk_review", "exposure_session": "2026-09-01"}
    assert from_ledger(review) == {"kind": "risk_review", "decision_id": "d"}
    assert set(LEDGER_OWN) == {"seq", "prev_hash", "hash", "written_at"}


def test_the_stubs_lines_say_stub_and_a_backtest_may_name_its_code_and_settings() -> None:
    bars = store_at_close()
    clock = SimClock(CAL)
    ex = SimExecutor(Portfolio(cash=D("100000")), store=bars, mode="BACKTEST")
    journal = run(timeline(CAL, DAYS[0], DAYS[0]), clock, MarketView(bars, clock), BuyOnceThenHold(), ex,
                  ApproveAllRisk("BACKTEST"), engine_version="v0.5-backtest", config_hash="c" * 64)
    decision, review = journal
    assert (decision["mode"], decision["engine_version"], decision["config_hash"], decision["strategy_version"]) == (
        "BACKTEST", "v0.5-backtest", "c" * 64, "BuyOnceThenHold")
    assert (review["risk_hash"], review["risk_engine"], review["mode"], review["stage"]) == (
        "stub", "ApproveAllRisk", "BACKTEST", "REVIEW")
    assert review["reasons"][0]["code"] == "STUB"  # type: ignore[index]


def test_the_decision_line_is_the_records_stored_form() -> None:
    p = Proposal("d1", DAYS[0], SID, Action.BUY, WHY, legs=(Leg("entry", Side.BUY, Kind.LIMIT, 3, limit=D("101.50")),),
                 con_id=7, research={"engine_key": "S2601 v1.4.2", "entry_agrees": True},
                 inputs={"close": D("101.250"), "at": dt.datetime(2026, 9, 1, 20, tzinfo=UTC)})
    stamp, at = RunStamp("BACKTEST", "test.v1"), CAL.close_utc(DAYS[0])
    line = decision_line(p, stamp, created_at=at, portfolio_state_ref=None)
    assert line == {"kind": "decision", **stored(decision_record(p, stamp, created_at=at, portfolio_state_ref=None))}
    assert line["legs"][0]["limit"] == "101.50" and line["inputs"]["close"] == "101.250"  # type: ignore[index]
    assert line["inputs"]["at"] == "2026-09-01T20:00:00+00:00" and line["con_id"] == 7  # type: ignore[index]
    assert line["research_engine_key"] == "S2601 v1.4.2" and line["research"]["entry_agrees"] is True  # type: ignore[index]
    again = decision_line(p, stamp, created_at=at, portfolio_state_ref=None)
    assert again["feature_snapshot_ref"] == line["feature_snapshot_ref"]  # the same inputs, the same hash
    other = Proposal("d1", DAYS[0], SID, Action.BUY, WHY, legs=p.legs, inputs={"close": D("101.26")})
    assert decision_line(other, stamp, created_at=at, portfolio_state_ref=None)["feature_snapshot_ref"] != \
        line["feature_snapshot_ref"]
    with pytest.raises(ValueError, match="timezone-aware"):
        decision_record(p, stamp, created_at=dt.datetime(2026, 9, 1, 20), portfolio_state_ref=None)


class Counting:
    name, reviews = "Counting", 0

    @staticmethod
    def bound_to(clock: object) -> bool:
        return True

    def review(self, proposal: Proposal) -> Approval | Vetoed:
        Counting.reviews += 1
        return Vetoed(proposal.decision_id, WHY)


class FloatInput:
    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return [Proposal(f"{ctx.session}:f", ctx.session, SID, Action.BUY, WHY,
                         legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1),), inputs={"close": 101.25})]


def test_a_line_the_ledger_would_refuse_stops_the_run_before_risk_and_any_order() -> None:
    bars = store_at_close()
    clock = SimClock(CAL)
    ex = SimExecutor(Portfolio(cash=D("100000")), store=bars, mode="BACKTEST")
    Counting.reviews = 0
    with pytest.raises(LedgerRefused, match="no floats"):
        run(timeline(CAL, DAYS[0], DAYS[1]), clock, MarketView(bars, clock), FloatInput(), ex, Counting())
    assert Counting.reviews == 0 and ex.working == [] and ex.fills == []


class Desk:
    """A PAPER executor that holds nothing and records nothing (no broker, no order)."""

    mode = "PAPER"

    def on_open(self, session: dt.date) -> list[Any]:
        return []

    def submit(self, approvals: list[Approval], session: dt.date) -> None:
        assert approvals == []

    def on_close(self, session: dt.date) -> None:
        pass

    def holdings(self) -> dict[str, int]:
        return {}

    def cash(self) -> D:
        return D("1000")

    def working_orders(self) -> dict[str, Any]:
        return {}

    def opened(self) -> dict[str, Any]:
        return {}


def test_a_paper_run_runs_on_the_real_clock_and_names_its_code_and_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    bars = store_at_close()
    events = list(timeline(CAL, DAYS[0], DAYS[0]))
    monkeypatch.setattr(clock_module, "utc_now", lambda: CAL.close_utc(DAYS[0]) + dt.timedelta(hours=2))
    sim = SimClock(CAL)
    with pytest.raises(SeamError, match="runs on RealClock"):
        run(iter(events), sim, MarketView(bars, sim), BuyOnceThenHold(), Desk(), Counting(), engine_version="v",
            config_hash="c" * 64)
    real = RealClock(CAL)
    for missing in ({"engine_version": "v"}, {"config_hash": "c" * 64}, {}):
        with pytest.raises(SeamError, match="names its engine_version and config_hash"):
            run(iter(events), real, MarketView(bars, real), BuyOnceThenHold(), Desk(), Counting(), **missing)
    with pytest.raises(SeamError, match="config_hash is the settings' SHA-256"):
        run(iter(events), real, MarketView(bars, real), BuyOnceThenHold(), Desk(), Counting(), engine_version="v",
            config_hash="not a hash")
    nameless = Desk()
    nameless.mode = "SHADOW"  # type: ignore[misc]  # no such mode (D12)
    with pytest.raises(SeamError, match="names no known mode"):
        run(iter(events), real, MarketView(bars, real), BuyOnceThenHold(), nameless, Counting())
    Counting.reviews = 0
    journal = run(iter(events), real, MarketView(bars, real), BuyOnceThenHold(), Desk(), Counting(),
                  engine_version="v0.9-paper", config_hash="c" * 64)
    assert [(j["kind"], j["mode"]) for j in journal] == [("decision", "PAPER"), ("risk_review", "PAPER")]
    assert journal[0]["created_at"] == CAL.close_utc(DAYS[0]).isoformat()  # the event's time, not the wall time


# --------------------------------------------------------------------------- F10: reading research writes nothing


class SeesResearch:
    """Reads research the way decision code does (``research_features`` through the view) and records what it saw."""

    name = "sees.v1"

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        assert ctx.research is not None
        features = research_features(ctx.research, "AIRO")
        return [Proposal(f"{ctx.session}/AIRO", ctx.session, "NASDAQ:AIRO", Action.NO_TRADE, WHY,
                         inputs={"run_id": features.get("run_id"),
                                 "runs": sorted((c.run_id, c.known_at) for c in ctx.research.candidates())})]


def test_a_backtest_reading_research_through_the_view_writes_nothing_and_unseen_files_stay_invisible(
        tmp_path: Path) -> None:
    """Juno's S11-P01 review, F10. A replay on a simulated clock, pointed at the archive, through ``run()``: the folder
    is read-only and stays byte for byte as it was (no ``arrivals.json``, no lock, no temp file); the run counts from
    the mirror's record (``SEEN``), never from its own clock; a file the mirror never recorded stays invisible."""
    put(tmp_path, report())
    arrive(tmp_path, SEEN)  # the mirror, the one writer of first-seen times, recorded AIRO at SEEN (after the close)
    put(tmp_path, report("PACB", "2026-10-09T11:00:00Z"))  # in the folder, never recorded
    before = snapshot(tmp_path)
    days = CAL.sessions(dt.date(2026, 10, 8), dt.date(2026, 10, 13))
    bars = BarStore()
    bars.add(make_bar("NASDAQ:AIRO", "AIRO", d, "10", "10", "10", "10", 10**6, "test", LOADED.replace(year=2027))
             for d in days)
    paths = [*tmp_path.iterdir(), tmp_path]
    for p in paths:
        p.chmod(0o555 if p.is_dir() else 0o444)
    try:
        clock = SimClock(CAL)
        view = MarketView(bars, clock, vintage=LOADED.replace(year=2027))
        ex = SimExecutor(Portfolio(cash=D("1000")), store=bars, mode="BACKTEST")
        journal = run(timeline(CAL, days[0], days[-1]), clock, view, SeesResearch(), ex, ApproveAllRisk("BACKTEST"),
                      research=ResearchView(FileResearchProvider(tmp_path), clock))
    finally:
        for p in paths:
            p.chmod(0o755 if p.is_dir() else 0o644)
    assert snapshot(tmp_path) == before and not (tmp_path / LEGACY_ARRIVALS).exists()
    seen = {j["as_of"]: j["inputs"] for j in journal}
    assert [seen[d.isoformat()]["run_id"] for d in days] == [None, None, AIRO_ID, AIRO_ID]  # type: ignore[index]
    assert seen[days[-1].isoformat()]["runs"] == [[AIRO_ID, SEEN.isoformat()]]  # type: ignore[index]


# --------------------------------------------------------------------------- F11: the decision event's time


def store_at_close(correct_day: dt.date | None = None) -> BarStore:
    """Bars as live gets them: each known at its session's close; ``correct_day``'s bar is corrected 30 minutes
    after that close (a new version, close 120)."""
    s = BarStore()
    s.add(make_bar(SID, "LHX", d, "100", "100", "100", "100", 10**6, "test", CAL.close_utc(d)) for d in SESSIONS)
    if correct_day is not None:
        s.add([make_bar(SID, "LHX", correct_day, "100", "120", "100", "120", 10**6, "test",
                        CAL.close_utc(correct_day) + dt.timedelta(minutes=30))])
    return s


class Sees:
    """Records the newest close and the research runs it can see, at each close."""

    name = "sees-market.v1"

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        assert ctx.research is not None
        return [Proposal(f"{ctx.session}:{SID}", ctx.session, SID, Action.NO_TRADE, WHY,
                         inputs={"close": ctx.market.history(SID, 1)[-1].close,
                                 "runs": sorted(c.run_id for c in ctx.research.candidates())})]


def replay(clock: SimClock | RealClock) -> list[dict[str, object]]:
    bars = store_at_close(correct_day=DAYS[1])
    late = candidate(SID, known=CAL.close_utc(DAYS[1]) + dt.timedelta(hours=1))  # uploaded after day 2's close
    ex = SimExecutor(Portfolio(cash=D("1000")), store=bars, mode="BACKTEST")
    return run(timeline(CAL, DAYS[0], DAYS[-1]), clock, MarketView(bars, clock), Sees(), ex,
               ApproveAllRisk("BACKTEST"), research=ResearchView(Runs(late), clock))


def test_on_the_real_clock_a_decision_sees_what_the_replay_sees(monkeypatch: pytest.MonkeyPatch) -> None:
    """Juno's S11-P01 review, F11: live decides after the close, so a view on the wall time would see research uploaded
    and bars corrected between the close and ``decide()``, which the next-morning replay cannot. Both clocks now give
    the views the event's time: the journals are identical, line for line."""
    hours_later = iter(CAL.close_utc(DAYS[-1]) + dt.timedelta(hours=3, seconds=n) for n in range(10**6))
    monkeypatch.setattr(clock_module, "utc_now", lambda: next(hours_later))  # a wall time that moves on every read
    real = replay(RealClock(CAL))
    assert real == replay(SimClock(CAL))
    by_day = {j["as_of"]: j["inputs"] for j in real}
    day_2 = by_day[DAYS[1].isoformat()]
    assert D(day_2["close"]) == D("100") and day_2["runs"] == []  # type: ignore[index]  # no correction, no late run
    assert D(by_day[DAYS[2].isoformat()]["close"]) == D("100")  # type: ignore[index]
    assert by_day[DAYS[2].isoformat()]["runs"] == [candidate(SID).run_id]  # type: ignore[index]  # the next close
    assert [j["created_at"] for j in real] == [CAL.close_utc(d).isoformat() for d in DAYS]


def test_the_run_stops_at_an_event_the_wall_time_has_not_reached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(clock_module, "utc_now", lambda: CAL.close_utc(DAYS[0]) + dt.timedelta(hours=1))
    clock = RealClock(CAL)
    rules = Capture(Sees())
    bars = store_at_close()
    ex = SimExecutor(Portfolio(cash=D("1000")), store=bars, mode="BACKTEST")
    with pytest.raises(EventNotYet):
        run(timeline(CAL, DAYS[0], DAYS[1]), clock, MarketView(bars, clock), rules, ex, ApproveAllRisk("BACKTEST"),
            research=ResearchView(Runs(), clock))
    assert [ctx.session for ctx, _ in rules.closes] == [DAYS[0]]  # day 1 decided; day 2's open had not happened
    assert clock.event.phase is Phase.CLOSE and clock.event.session == DAYS[0]


class Scans:
    """A provider that counts its scans and lists one more run on each."""

    def __init__(self) -> None:
        self.scans = 0

    def candidates(self, as_of: dt.datetime) -> list[Any]:
        self.scans += 1
        return [candidate(SID)] * self.scans


def test_on_the_real_clock_one_close_reads_one_research_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Juno's S11-P03 round 4, R4-2 (the RealClock case): the close's reads no longer scan again while the wall time
    moves, so a decision and its lookups cannot see two different folders."""
    wall = iter(CAL.close_utc(DAYS[0]) + dt.timedelta(minutes=n) for n in range(1, 10**6))
    monkeypatch.setattr(clock_module, "utc_now", lambda: next(wall))
    clock = RealClock(CAL)
    clock.advance(next(e for e in timeline(CAL, DAYS[0], DAYS[0]) if e.phase is Phase.CLOSE))
    provider = Scans()
    view = ResearchView(provider, clock)
    assert len(view.candidates()) == len(view.candidates()) == 1 and provider.scans == 1
