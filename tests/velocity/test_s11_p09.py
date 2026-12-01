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
from test_risk_engine import MemoryOutbox, halt_wiring
from test_risk_engine import (CAL, HASH, LIVE_ACCOUNT, LIVE_LIMITS, LOADED, PAPER_ACCOUNT, PAPER_LIMITS, SESSIONS, SID, US,
                              WHY, Account, Fixed, Runs, candidate, flat)
from test_risk_seam import BuyOnceThenHold, wired
from velocity.data.bars import make_bar
from velocity.data.store import BarStore
from velocity.engine import clock as clock_module
from velocity.engine.clock import (Event, EventMistimed, EventNotYet, EventTooLate, Phase, RealClock, SimClock,
                                   timeline)
from velocity.engine.fills import Kind, Side
from velocity.engine.journal import (LEDGER_OWN, SCHEMA, RunStamp, decision_line, decision_record, from_ledger,
                                     portfolio_state_ref, position_of)
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, run
from velocity.engine.view import MarketView, ResearchView
from velocity.features.research import research_features
from velocity.ledger import AppendLog, LedgerRefused, stored
from velocity.ledger.log import REQUIRED
from velocity.orchestrator import Action, DecisionContext, Leg, Proposal, Reason
from velocity.research.archive import LEGACY_ARRIVALS
from velocity.research.provider import FileResearchProvider
from velocity.risk.approval import Approval, Vetoed, issue, new_approval_id
from velocity.risk.engine import Risk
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
                                                             portfolio_state_ref=portfolio_state_ref(ctx),
                                                             position=position_of(ctx, p.security_id)))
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
    """A risk engine that vetoes everything and counts its reviews. It names its mode and its settings' hash, as a
    run's risk engine must (Juno's S11-P09 review, J3 and J5)."""

    name = "Counting"
    fees = None  # plans no costs (run() asks every risk engine; Juno's S12-P03 review, P2-1)
    halts = None  # keeps no halt book (a test double): run() drives no kill switch for it (S12-P05)

    def __init__(self, mode: str | None = "BACKTEST", risk_hash: object = "a" * 64) -> None:
        self.mode, self.risk_hash, self.reviews = mode, risk_hash, 0

    @staticmethod
    def bound_to(clock: object) -> bool:
        return True

    def review(self, proposal: Proposal) -> Approval | Vetoed:
        self.reviews += 1
        return Vetoed(proposal.decision_id, WHY)


class FloatInput:
    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return [Proposal(f"{ctx.session}:f", ctx.session, SID, Action.BUY, WHY,
                         legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1),), inputs={"close": 101.25})]


def test_a_line_the_ledger_would_refuse_stops_the_run_before_risk_and_any_order() -> None:
    bars = store_at_close()
    clock = SimClock(CAL)
    ex = SimExecutor(Portfolio(cash=D("100000")), store=bars, mode="BACKTEST")
    risk = Counting()
    with pytest.raises(LedgerRefused, match="no floats"):
        run(timeline(CAL, DAYS[0], DAYS[1]), clock, MarketView(bars, clock), FloatInput(), ex, risk)
    assert risk.reviews == 0 and ex.working == [] and ex.fills == []


class Desk:
    """A PAPER executor that holds nothing and records nothing (no broker, no order)."""

    mode = "PAPER"
    view: MarketView | None = None  # an executor that reads through a view (run() checks its clock and vintage)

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


# a PAPER run's code and settings (S11-P09) and its alert outbox (S12-P05: the risk doubles here have none)
PAPER: dict[str, Any] = {"engine_version": "v0.9-paper", "config_hash": "c" * 64, "alerts": MemoryOutbox("PAPER")}


def paper_run(tmp_path: Path, risk: Any) -> dict[str, Any]:
    """``PAPER`` and the PAPER ledger, given to the risk double too: a PAPER run writes each decision to the ledger risk
    records its reviews in, and does not start without it (S13-P03)."""
    risk.ledger = AppendLog.open(tmp_path / "paper-run.jsonl", mode="PAPER")
    return {**PAPER, "ledger": risk.ledger}


def close_of(day: dt.date, after: dt.timedelta = dt.timedelta(0)) -> Event:
    """A session's CLOSE event, ``after`` the close (the paper loop's decision time)."""
    return Event(CAL.close_utc(day) + after, Phase.CLOSE, day)


def test_a_paper_run_runs_on_the_real_clock_and_names_its_code_and_settings(monkeypatch: pytest.MonkeyPatch,
                                                                            tmp_path: Path) -> None:
    bars = store_at_close()
    events = [close_of(DAYS[0])]
    monkeypatch.setattr(clock_module, "utc_now", lambda: CAL.close_utc(DAYS[0]) + dt.timedelta(hours=2))
    sim = SimClock(CAL)
    with pytest.raises(SeamError, match="runs on RealClock"):
        run(iter(events), sim, MarketView(bars, sim), BuyOnceThenHold(), Desk(), Counting("PAPER"), **PAPER)
    real = RealClock(CAL)
    for missing in ({"engine_version": "v"}, {"config_hash": "c" * 64}, {}):
        with pytest.raises(SeamError, match="names its engine_version and config_hash"):
            run(iter(events), real, MarketView(bars, real), BuyOnceThenHold(), Desk(), Counting("PAPER"), **missing)
    with pytest.raises(SeamError, match="config_hash is the settings' SHA-256"):
        run(iter(events), real, MarketView(bars, real), BuyOnceThenHold(), Desk(), Counting("PAPER"),
            engine_version="v", config_hash="not a hash")
    nameless = Desk()
    nameless.mode = "SHADOW"  # type: ignore[misc]  # no such mode (D12)
    with pytest.raises(SeamError, match="names no known mode"):
        run(iter(events), real, MarketView(bars, real), BuyOnceThenHold(), nameless, Counting("SHADOW"))
    risk = Counting("PAPER")
    journal = run(iter(events), real, MarketView(bars, real), BuyOnceThenHold(), Desk(), risk,
                  **paper_run(tmp_path, risk))
    assert [(j["kind"], j["mode"]) for j in journal] == [("decision", "PAPER"), ("risk_review", "PAPER")]
    assert journal[0]["created_at"] == CAL.close_utc(DAYS[0]).isoformat()  # the event's time, not the wall time
    assert journal[1]["risk_hash"] == "a" * 64 and journal[1]["verdict"] == "VETOED" and risk.reviews == 1  # J5


def test_risk_reviews_in_the_executors_mode_or_the_run_does_not_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """Juno's S11-P09 review, J3 (her p4): a PAPER executor with a BACKTEST risk engine journaled PAPER decisions and
    BACKTEST reviews, and the BACKTEST approval reached the PAPER executor; risk in BACKTEST reads no account and
    applies no D18 limit. Now the run refuses any risk engine whose mode is not the executor's, the stub included."""
    bars = store_at_close()
    monkeypatch.setattr(clock_module, "utc_now", lambda: CAL.close_utc(DAYS[0]) + dt.timedelta(hours=2))
    real = RealClock(CAL)

    class NoMode:
        name, risk_hash = "NoMode", "a" * 64

        @staticmethod
        def bound_to(clock: object) -> bool:
            return True

    for risk in (Counting("BACKTEST"), Counting("LIVE"), Counting(None), NoMode()):
        with pytest.raises(SeamError, match="one mode per run"):
            run(iter([close_of(DAYS[0])]), real, MarketView(bars, real), BuyOnceThenHold(), Desk(), risk, **PAPER)
        assert getattr(risk, "reviews", 0) == 0
    sim = SimClock(CAL)
    ex = SimExecutor(Portfolio(cash=D("1000")), store=bars, mode="BACKTEST")
    with pytest.raises(SeamError, match="risk reviews in 'DEV' and the executor is BACKTEST"):
        run(timeline(CAL, DAYS[0], DAYS[0]), sim, MarketView(bars, sim), BuyOnceThenHold(), ex, ApproveAllRisk("DEV"))
    assert ex.working == [] and ex.fills == []


@pytest.mark.parametrize("risk_hash", [None, "stub", "A" * 64, "a" * 63, 7])
def test_a_paper_runs_risk_engine_names_its_settings_hash(monkeypatch: pytest.MonkeyPatch, risk_hash: object) -> None:
    """Juno's S11-P09 review, J5: a veto's journal line names the reviewing engine's ``risk_hash``. Outside DEV and
    BACKTEST a risk engine without one (64 lower-case hex digits) is refused, never journaled as null."""
    bars = store_at_close()
    monkeypatch.setattr(clock_module, "utc_now", lambda: CAL.close_utc(DAYS[0]) + dt.timedelta(hours=2))
    real = RealClock(CAL)
    risk = Counting("PAPER", risk_hash)
    with pytest.raises(SeamError, match="names its risk_hash"):
        run(iter([close_of(DAYS[0])]), real, MarketView(bars, real), BuyOnceThenHold(), Desk(), risk, **PAPER)
    assert risk.reviews == 0


class SeesClose:
    """Records the newest close it can see."""

    name = "sees-close.v1"

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return [Proposal(f"{ctx.session}:{SID}", ctx.session, SID, Action.NO_TRADE, WHY,
                         inputs={"close": ctx.market.history(SID, 1)[-1].close})]


def test_a_paper_run_takes_no_vintage_on_any_view(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Juno's S11-P09 review, J1 (her p1): day 1's bar is corrected from 100 to 120 thirty minutes after its close. A
    PAPER decision at the close saw 120 through a view with a vintage (the wall time, or 9999), which the replay through
    the same events cannot see. Outside DEV and BACKTEST the run now refuses a vintage on the decision view and on an
    executor's view, and ``Risk`` refuses one on its own view; with none, the decision sees 100."""
    bars = store_at_close(correct_day=DAYS[0])
    wall = CAL.close_utc(DAYS[0]) + dt.timedelta(hours=2)
    monkeypatch.setattr(clock_module, "utc_now", lambda: wall)
    real = RealClock(CAL)
    for vintage in (wall, dt.datetime(9999, 1, 1, tzinfo=UTC)):
        with pytest.raises(SeamError, match="no view takes a vintage"):
            run(iter([close_of(DAYS[0])]), real, MarketView(bars, real, vintage=vintage), SeesClose(), Desk(),
                Counting("PAPER"), **PAPER)
        reader = Desk()
        reader.view = MarketView(bars, real, vintage=vintage)
        with pytest.raises(SeamError, match="no view takes a vintage"):
            run(iter([close_of(DAYS[0])]), real, MarketView(bars, real), SeesClose(), reader, Counting("PAPER"),
                **PAPER)
    with AppendLog.open(tmp_path / "ledger.jsonl") as ledger:
        for mode, limits, account in (("PAPER", PAPER_LIMITS, PAPER_ACCOUNT), ("LIVE_READ_ONLY", LIVE_LIMITS,
                                      LIVE_ACCOUNT), ("LIVE", LIVE_LIMITS, LIVE_ACCOUNT)):
            with pytest.raises(ValueError, match="its market view takes no vintage"):
                Risk(mode=mode, limits=limits, risk_hash=HASH, exposure=Fixed(flat()),
                     market=MarketView(bars, real, vintage=wall), contracts=US, ledger=ledger,
                     account=Account(account), **halt_wiring(tmp_path, mode))
            assert Risk(mode=mode, limits=limits, risk_hash=HASH, exposure=Fixed(flat()), market=MarketView(bars, real),
                        contracts=US, ledger=ledger, account=Account(account),
                        **halt_wiring(tmp_path, mode)).mode == mode
    risk = Counting("PAPER")
    journal = run(iter([close_of(DAYS[0])]), real, MarketView(bars, real), SeesClose(), Desk(), risk,
                  **paper_run(tmp_path, risk))
    assert D(journal[0]["inputs"]["close"]) == D("100")  # type: ignore[index]  # the bar as it was at the event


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


def replay(clock: SimClock | RealClock, events: Any) -> list[dict[str, object]]:
    bars = store_at_close(correct_day=DAYS[1])
    late = candidate(SID, known=CAL.close_utc(DAYS[1]) + dt.timedelta(hours=1))  # uploaded after day 2's close
    ex = SimExecutor(Portfolio(cash=D("1000")), store=bars, mode="BACKTEST")
    return run(events, clock, MarketView(bars, clock), Sees(), ex, ApproveAllRisk("BACKTEST"),
               research=ResearchView(Runs(late), clock))


def live(events: Any, wall: list[dt.datetime], after: dt.timedelta) -> Any:
    """The events as live meets them: the wall time is ``after`` each event as it comes (inside its window)."""
    for event in events:
        wall[:] = [event.at + after]
        yield event


def test_on_the_real_clock_a_decision_sees_what_the_replay_sees(monkeypatch: pytest.MonkeyPatch) -> None:
    """Juno's S11-P01 review, F11: live decides after the close, so a view on the wall time would see research uploaded
    and bars corrected between the close and ``decide()``, which the next-morning replay cannot. Both clocks now give
    the views the event's time: the journals are identical, line for line."""
    wall: list[dt.datetime] = []
    ticks = iter(range(10**6))
    monkeypatch.setattr(clock_module, "utc_now",  # three hours after each event, and moving on every read
                        lambda: wall[0] + dt.timedelta(microseconds=next(ticks)))
    real = replay(RealClock(CAL), live(timeline(CAL, DAYS[0], DAYS[-1]), wall, dt.timedelta(hours=3)))
    assert real == replay(SimClock(CAL), timeline(CAL, DAYS[0], DAYS[-1]))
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
    with pytest.raises(EventNotYet):  # day 1's close, then day 2's open, which has not happened
        run(list(timeline(CAL, DAYS[0], DAYS[1]))[1:], clock, MarketView(bars, clock), rules, ex,
            ApproveAllRisk("BACKTEST"), research=ResearchView(Runs(), clock))
    assert [ctx.session for ctx, _ in rules.closes] == [DAYS[0]]  # day 1 decided; day 2's open had not happened
    assert clock.event.phase is Phase.CLOSE and clock.event.session == DAYS[0]


def test_the_real_clock_refuses_an_event_whose_window_has_passed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Juno's S11-P09 review, J2: a CLOSE's decisions are orders for the next session's open, and an OPEN's orders
    are for its session, so the real clock refuses a CLOSE once the next open has come and an OPEN once its session's
    close has come (``EventTooLate``). A Friday close decided on Saturday is in time."""
    friday, monday = dt.date(2026, 10, 9), dt.date(2026, 10, 12)
    wall: list[dt.datetime] = []
    monkeypatch.setattr(clock_module, "utc_now", lambda: wall[0])
    decided = close_of(friday, dt.timedelta(hours=1))
    for at, ok in ((dt.datetime(2026, 10, 10, 12, tzinfo=UTC), True), (CAL.open_utc(monday) - dt.timedelta(seconds=1),
                   True), (CAL.open_utc(monday), False), (CAL.close_utc(monday), False)):
        wall[:] = [at]
        clock = RealClock(CAL)
        if ok:
            clock.advance(decided)
            assert clock.now() == decided.at
        else:
            with pytest.raises(EventTooLate, match="no stale decision is acted on"):
                clock.advance(decided)
            with pytest.raises(RuntimeError, match="has not started"):
                clock.now()  # nothing moved
    opening = Event(CAL.open_utc(monday), Phase.OPEN, monday)
    wall[:] = [CAL.close_utc(monday) - dt.timedelta(seconds=1)]
    RealClock(CAL).advance(opening)
    wall[:] = [CAL.close_utc(monday)]
    with pytest.raises(EventTooLate):
        RealClock(CAL).advance(opening)


def test_a_paper_run_fed_old_events_stops_at_the_first(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Juno's S11-P09 review, J2 (her p1 P2): a PAPER run over September's events, in November, decided five closes and
    worked every open. Now it stops at the first event: nothing is decided, reviewed or worked."""
    monkeypatch.setattr(clock_module, "utc_now", lambda: dt.datetime(2026, 11, 12, 15, tzinfo=UTC))
    bars = store_at_close()
    real = RealClock(CAL)
    rules, risk = Capture(SeesClose()), Counting("PAPER")
    with pytest.raises(EventTooLate):
        run(timeline(CAL, DAYS[0], DAYS[-1]), real, MarketView(bars, real), rules, Desk(), risk,
            **paper_run(tmp_path, risk))
    assert rules.closes == [] and risk.reviews == 0


def test_the_real_clock_refuses_an_event_stamped_before_its_moment(monkeypatch: pytest.MonkeyPatch,
                                                                   tmp_path: Path) -> None:
    """Juno's S11-P09 review round 2, K2 (her probe E2): a CLOSE of 2026-09-01 stamped 17:00 UTC, three hours before the
    close, ran; it decided on the previous session's bars with a mid-session ``created_at``. Now a CLOSE before its
    session's close, and an OPEN before its open, are refused (``EventMistimed``), and nothing is decided."""
    day = DAYS[0]
    opens, closes = CAL.open_utc(day), CAL.close_utc(day)
    wall = [closes + dt.timedelta(hours=2)]
    monkeypatch.setattr(clock_module, "utc_now", lambda: wall[0])
    for early in (Event(closes - dt.timedelta(hours=3), Phase.CLOSE, day),
                  Event(closes - dt.timedelta(seconds=1), Phase.CLOSE, day),
                  Event(opens - dt.timedelta(seconds=1), Phase.OPEN, day)):
        clock = RealClock(CAL)
        with pytest.raises(EventMistimed, match="before its session's"):
            clock.advance(early)
        with pytest.raises(RuntimeError, match="has not started"):
            clock.now()  # nothing moved
    RealClock(CAL).advance(Event(closes, Phase.CLOSE, day))  # at its moment: accepted
    wall[:] = [opens + dt.timedelta(hours=1)]
    RealClock(CAL).advance(Event(opens, Phase.OPEN, day))
    wall[:] = [closes + dt.timedelta(hours=2)]
    real, rules, risk = RealClock(CAL), Capture(SeesClose()), Counting("PAPER")
    with pytest.raises(EventMistimed):
        run(iter([Event(closes - dt.timedelta(hours=3), Phase.CLOSE, day)]), real, MarketView(store_at_close(), real),
            rules, Desk(), risk, **paper_run(tmp_path, risk))
    assert rules.closes == [] and risk.reviews == 0


class Recording(Desk):
    """A PAPER desk that keeps every approval it is given (no broker, no order)."""

    def __init__(self) -> None:
        self.received: list[Approval] = []

    def submit(self, approvals: list[Approval], session: dt.date) -> None:
        self.received.extend(approvals)


class OtherModeApprover:
    """A PAPER-mode risk double whose approvals name another mode (Juno's S11-P09 review round 2, probe E1). The real
    ``Risk`` issues in its own mode; only a double can do this, since only ``velocity.risk`` may call ``issue``."""

    name, mode, risk_hash = "OtherModeApprover", "PAPER", "a" * 64
    halts = None  # keeps no halt book (a test double): run() drives no kill switch for it (S12-P05)

    def __init__(self, approval_mode: str) -> None:
        self.approval_mode = approval_mode

    @staticmethod
    def bound_to(clock: object) -> bool:
        return True

    def review(self, proposal: Proposal) -> Approval:
        return issue(approval_id=new_approval_id("TEST", proposal.decision_id), decision_id=proposal.decision_id,
                     security_id=proposal.security_id, legs=proposal.legs, verdict="APPROVED", mode=self.approval_mode,
                     reasons=(Reason("TEST", "approved in a test"),), risk_hash=self.risk_hash,
                     valid_for_session=proposal.session)


@pytest.mark.parametrize("approval_mode", ["LIVE", "BACKTEST"])
def test_an_approval_in_another_mode_than_the_run_never_reaches_the_executor(monkeypatch: pytest.MonkeyPatch,
                                                                             tmp_path: Path, approval_mode: str) -> None:
    """Juno's S11-P09 review round 2, K1: the review line names the run's one mode, so an approval of another mode is
    refused before the executor, never journaled as the run's (it once reached the PAPER desk as PAPER)."""
    monkeypatch.setattr(clock_module, "utc_now", lambda: CAL.close_utc(DAYS[0]) + dt.timedelta(hours=2))
    real, desk, risk = RealClock(CAL), Recording(), OtherModeApprover(approval_mode)
    with pytest.raises(SeamError, match=f"is for {approval_mode}, and the run is PAPER"):
        run(iter([close_of(DAYS[0])]), real, MarketView(store_at_close(), real), BuyOnceThenHold(), desk, risk,
            **paper_run(tmp_path, risk))
    assert desk.received == []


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
