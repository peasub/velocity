"""S12-P02 acceptance: no path from the Orchestrator to execution without a recorded risk approval (the engine loop
with the real risk engine), and an AST scan that nothing outside velocity.risk builds an Approval or writes a
risk_review record (ADR-016; ARCHITECTURE §2.2)."""

from __future__ import annotations

import ast
import datetime as dt
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from seam_scan import ROOT, scan_approvals
from test_risk_engine import BIG, CAL, CLOSES, LOADED, SESSIONS, SID, US, WHY, Runs, candidate, store
from velocity.engine.clock import Event, Phase, SimClock, timeline
from velocity.engine.fills import Kind, Side
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SeamError, SimExecutor, SimExposure, run
from velocity.engine.view import MarketView, ResearchView
from velocity.ledger import AppendLog
from velocity.orchestrator import Action, DecisionContext, Leg, Proposal
from velocity.risk.approval import Approval, verify
from velocity.risk.engine import Risk

DAYS = SESSIONS[:6]


class BuyOnceThenHold:
    """Proposes one bracket (1,000 shares at the open, stop at 90) while flat and idle; otherwise NO_TRADE."""

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        if ctx.holdings.get(SID) or ctx.working.get(SID):
            return [Proposal(f"{ctx.session}:hold", ctx.session, SID, Action.NO_TRADE, WHY)]
        return [Proposal(f"{ctx.session}:{SID}", ctx.session, SID, Action.BUY, WHY, legs=(
            Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1000), Leg("protective", Side.SELL, Kind.STOP, 1000,
                                                                  stop=D("90"))))]


class Watched(SimExecutor):
    """A SimExecutor that checks, at every submit, that each approval it gets is risk's and already in the ledger."""

    ledger: Any = None
    received: list[Approval] = []

    def submit(self, approvals: list[Approval], session: dt.date) -> None:
        recorded = {r["approval_id"] for r in self.ledger.records("risk_review") if r["approval_id"]}
        for a in approvals:
            assert verify(a) is a and a.approval_id in recorded
        self.received = [*self.received, *approvals]
        super().submit(approvals, session)


def wired(tmp_path: Path, research: bool = True, mode: str = "BACKTEST") -> tuple[SimClock, MarketView, Watched,
                                                                                 Risk, AppendLog]:
    bars = store()
    clock = SimClock(CAL)
    view = MarketView(bars, clock, vintage=LOADED)
    ledger = AppendLog.open(tmp_path / "ledger.jsonl")
    executor = Watched(Portfolio(cash=D("100000")), store=bars, mode="BACKTEST")
    executor.ledger = ledger
    risk = Risk(mode=mode, limits=BIG, risk_hash="b" * 64, exposure=SimExposure(executor, clock), market=view,
                research=ResearchView(Runs(candidate(SID)), clock) if research else None, contracts=US, ledger=ledger)
    return clock, view, executor, risk, ledger


def test_the_engine_loop_executes_only_what_risk_approved_and_recorded(tmp_path: Path) -> None:
    clock, view, executor, risk, ledger = wired(tmp_path)
    journal = run(timeline(CAL, DAYS[0], DAYS[-1]), clock, view, BuyOnceThenHold(), executor, risk)
    reviews = [j for j in journal if j["kind"] == "risk_review"]
    assert len(reviews) == 1 and reviews[0]["risk_engine"] == "Risk" and reviews[0]["verdict"] == "SHRUNK"
    recorded = list(ledger.records("risk_review"))
    assert [r["approval_id"] for r in recorded] == [reviews[0]["approval_id"]]
    approved = recorded[0]["legs"][0]["approved"]
    assert 0 < approved < 1000  # the $500 planned loss at a $10 stop distance, after costs, allows fewer than 50
    assert sum(f.quantity for f in executor.fills if f.side is Side.BUY) == approved == executor.received[0].legs[0].quantity
    assert executor.portfolio.held(SID) == approved


def test_without_an_si2601_run_nothing_reaches_execution(tmp_path: Path) -> None:
    clock, view, executor, risk, ledger = wired(tmp_path, research=False)
    journal = run(timeline(CAL, DAYS[0], DAYS[-1]), clock, view, BuyOnceThenHold(), executor, risk)
    assert executor.fills == [] and executor.working == [] and executor.received == []
    reviews = list(ledger.records("risk_review"))
    assert len(reviews) == len(DAYS) and all(r["verdict"] == "VETOED" for r in reviews)
    assert [j["verdict"] for j in journal if j["kind"] == "risk_review"] == ["VETOED"] * len(DAYS)


def test_an_approval_from_another_mode_never_reaches_the_executor(tmp_path: Path) -> None:
    """The loop refuses a risk engine in another mode before its first event (Juno's S11-P09 review, J3), and the
    executor still refuses another mode's approval on its own."""
    clock, view, executor, risk, ledger = wired(tmp_path, mode="DEV")
    with pytest.raises(SeamError, match="risk reviews in 'DEV' and the executor is BACKTEST: one mode per run"):
        run(timeline(CAL, DAYS[0], DAYS[-1]), clock, view, BuyOnceThenHold(), executor, risk)
    assert executor.working == [] and executor.fills == [] and list(ledger.records("risk_review")) == []
    clock.advance(Event(CAL.close_utc(DAYS[0]), Phase.CLOSE, DAYS[0]))
    p = Proposal(f"{DAYS[0]}:{SID}", DAYS[0], SID, Action.BUY, WHY, legs=(
        Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10), Leg("protective", Side.SELL, Kind.STOP, 10, stop=D("90"))))
    approval = risk.review(p)
    assert type(approval) is Approval and approval.mode == "DEV"
    with pytest.raises(SeamError, match="is for DEV, the executor is BACKTEST"):
        executor.submit([approval], DAYS[0])
    assert executor.working == [] and executor.fills == []


def test_run_refuses_a_risk_engine_whose_views_read_on_another_clock(tmp_path: Path) -> None:
    """Juno's S12-P02 review S1 (her probe_clock.py): a Risk whose views sit on a clock already at the month's end,
    driven from the month's start, stamped its first review 2026-09-30 for a 2026-09-01 decision, and its SI2601 gate
    saw runs published up to then. Now run() refuses it before any review, whichever of risk's views is off."""
    clock, view, executor, risk, ledger = wired(tmp_path)
    assert risk.bound_to(clock) and not risk.bound_to(SimClock(CAL))
    late = SimClock(CAL)
    late.advance(Event(CAL.close_utc(SESSIONS[-1]), Phase.CLOSE, SESSIONS[-1]))
    ahead = MarketView(store(), late, vintage=LOADED)
    off = {"market": dict(market=ahead, research=ResearchView(Runs(candidate(SID)), clock)),
           "research": dict(market=view, research=ResearchView(Runs(candidate(SID)), late))}
    for which, views in off.items():
        other = Risk(mode="BACKTEST", limits=BIG, risk_hash="b" * 64, exposure=SimExposure(executor, clock),
                     contracts=US, ledger=ledger, **views)
        assert not other.bound_to(clock), which
        with pytest.raises(SeamError, match="own clock"):
            run(timeline(CAL, DAYS[0], DAYS[-1]), clock, view, BuyOnceThenHold(), executor, other)
    assert list(ledger.records("risk_review")) == [] and executor.received == [] and executor.fills == []
    no_research = Risk(mode="BACKTEST", limits=BIG, risk_hash="b" * 64, exposure=SimExposure(executor, clock),
                       market=view, contracts=US, ledger=ledger)
    assert no_research.bound_to(clock)  # no research view: only the market view must be on the clock


def test_run_refuses_a_risk_engine_that_cannot_say_which_clock_it_reads(tmp_path: Path) -> None:
    """S1, failing closed: a wrapper that forwards review() but not bound_to would hide risk's views from the clock
    check, so run() refuses any risk engine without bound_to; only the approve-all stub, which reads nothing, is
    exempt."""
    clock, view, executor, risk, ledger = wired(tmp_path)

    class Wrapper:
        name = "Wrapper"

        def review(self, proposal: Proposal):  # type: ignore[no-untyped-def]
            return risk.review(proposal)

    with pytest.raises(SeamError, match=r"must say whether its views read on the run's clock \(bound_to\)"):
        run(timeline(CAL, DAYS[0], DAYS[-1]), clock, view, BuyOnceThenHold(), executor, Wrapper())
    assert list(ledger.records("risk_review")) == []


def test_the_sim_exposure_is_the_executors_own_at_the_clocks_close(tmp_path: Path) -> None:
    clock, view, executor, risk, ledger = wired(tmp_path)
    clock.advance(Event(CAL.close_utc(DAYS[1]), Phase.CLOSE, DAYS[1]))
    executor.portfolio.cash = D("1234.50")
    seen = SimExposure(executor, clock).exposure()
    assert (seen.session, seen.cash, dict(seen.holdings), dict(seen.working)) == (DAYS[1], D("1234.50"), {}, {})
    stale = BuyOnceThenHold().decide(DecisionContext(DAYS[0], LOADED, view, None, {}, D("0")))[0]
    # a decision for another session is not reviewed; since 2026-11-18 (Juno's S12-P06 review, P2-1) that is decided
    # before the exposure is read (STALE_SESSION), so its record names no exposure session
    assert [r.code for r in risk.review(stale).reasons] == ["STALE_SESSION"]
    assert list(ledger.records("risk_review"))[-1]["exposure_session"] is None


# --------------------------------------------------------------------------- the AST scan: risk_review writes


PLANTED_WRITES = {
    "log.append('risk_review', {'decision_id': 'd'})": "writes a risk_review record",
    "line = {'kind': 'risk_review', 'verdict': 'APPROVED'}": "writes a risk_review record",
    "line = dict(kind='risk_review')": "writes a risk_review record",
    "KIND = 'risk_review'\nlog.append(KIND, {})": "writes a risk_review record",
    "from velocity.risk.approval import new_approval_id": "imports new_approval_id",
    "from velocity.risk import approval\nn = approval.new_approval_id('RISK', 'd')": "reaches .new_approval_id",
    "from velocity.risk.approval import Approval\na = Approval('a', 'd')": "calls Approval",
    # the record builder itself, without the string ever appearing (S12-P02 self-review)
    "from velocity.risk.record import KIND, review_record\nlog.append(KIND, review_record(p, v))": "imports review_record",
    "from velocity.risk.record import KIND as K\nlog.append(K, {})": "imports KIND",
    "from velocity.risk import record\nlog.append(record.KIND, record.review_record(p, v))": "reaches .review_record",
    "from velocity.risk import record as r\nlog.append(r.KIND, {})": "reaches .KIND",
    "import velocity.risk.record as r\nlog.append(r.KIND, {})": "reaches .KIND",
}
READS = ("rows = list(log.records('risk_review'))\n"
         "rows = list(log.records(kind='risk_review'))\n"
         "ok = [r for r in rows if r['kind'] == 'risk_review']\n"
         "REQUIRED = {'risk_review': ('decision_id',)}\n"
         "need = REQUIRED['risk_review']\n"
         "doc = 'a risk_review record is written by velocity.risk'\n"
         "from velocity.risk.record import review_line\n"
         "line = review_line(p, v, 'Risk')\n"
         "KIND = 'decision'\n")


@pytest.mark.parametrize("line, words", list(PLANTED_WRITES.items()))
def test_the_scan_catches_a_review_written_outside_risk(tmp_path: Path, line: str, words: str) -> None:
    for folder in ("velocity/engine", "velocity/orchestrator", "scripts", "dashboard"):
        target = tmp_path / folder
        target.mkdir(parents=True, exist_ok=True)
        (target / "probe.py").write_text(line + "\n", encoding="utf-8")
        assert any(words in f for f in scan_approvals(tmp_path)), folder
        (target / "probe.py").unlink()


def test_a_relative_import_of_the_record_builder_is_caught(tmp_path: Path) -> None:
    for folder in ("velocity/engine", "velocity/orchestrator"):
        target = tmp_path / folder
        target.mkdir(parents=True)
        (target / "probe.py").write_text("from ..risk.record import review_record\n", encoding="utf-8")
    found = scan_approvals(tmp_path)
    assert len(found) == 2 and all("imports review_record" in f for f in found)


def test_reading_reviews_is_not_writing_them_and_risk_may_write(tmp_path: Path) -> None:
    for folder in ("velocity/ledger", "velocity/reporting", "dashboard"):
        target = tmp_path / folder
        target.mkdir(parents=True, exist_ok=True)
        (target / "reader.py").write_text(READS, encoding="utf-8")
    real = tmp_path / "velocity" / "risk"
    real.mkdir(parents=True)
    (real / "record.py").write_text("KIND = 'risk_review'\nlog.append(KIND, {})\n", encoding="utf-8")
    assert scan_approvals(tmp_path) == []


def test_nothing_outside_risk_builds_an_approval_or_writes_a_review() -> None:
    """The acceptance AST test on the repo itself: velocity/, scripts/ and dashboard/ outside velocity/risk."""
    assert scan_approvals(ROOT) == []
    runner = (ROOT / "velocity" / "engine" / "runner.py").read_text(encoding="utf-8")
    assert '"risk_review"' not in runner and "review_line(" in runner  # the journal line comes from velocity.risk
    assert set(CLOSES) >= {SID}


# --------------------------------------------------------------------------- Juno's S12-P02 review: N1


PRIVATE_CALLS = {  # Juno's probe_private.py called r._verdict(p, [], None, []): APPROVED, verify() passed, 0 rows
    "terms = r._terms(p, None, [])": "._terms",
    "q = Risk._size(r, p, exposure)": "._size",
    "approval_id = risk._new_id('d')": "._new_id",
    "risk._ledger.append(kind, record)": "._ledger",
    "seen = engine.risk._pending": "._pending",
    "size = getattr(r, '_size')": "'_size'",  # a string names it too
    "from velocity.risk import engine\nq = engine._floor(x)": "._floor",  # a module-level helper
}


@pytest.mark.parametrize("line, attr", list(PRIVATE_CALLS.items()))
def test_the_scan_catches_a_private_risk_member_reached_from_outside(tmp_path: Path, line: str, attr: str) -> None:
    for folder in ("velocity/execution", "velocity/engine", "scripts", "dashboard"):
        target = tmp_path / folder
        target.mkdir(parents=True, exist_ok=True)
        (target / "probe.py").write_text(line + "\n", encoding="utf-8")
        assert any(f"risk's private {attr}" in f for f in scan_approvals(tmp_path)), folder
        (target / "probe.py").unlink()


def test_the_scan_catches_a_subclass_of_risk_outside_risk(tmp_path: Path) -> None:
    target = tmp_path / "velocity" / "execution"
    target.mkdir(parents=True)
    (target / "loose.py").write_text("from velocity.risk.engine import Risk\nclass Loose(Risk):\n    pass\n",
                                     encoding="utf-8")
    assert any("subclasses Approval or Risk" in f for f in scan_approvals(tmp_path))


def test_a_class_s_own_private_attributes_are_not_risk_s(tmp_path: Path) -> None:
    """vh06's FastSessions keeps its own ``self._close``; that is not a reach into risk."""
    target = tmp_path / "velocity" / "studies"
    target.mkdir(parents=True)
    (target / "own.py").write_text("class Own:\n    def __init__(self):\n        self._close = {}\n        self._mode = 'x'\n"
                                   "    @classmethod\n    def make(cls):\n        return cls._size\n", encoding="utf-8")
    assert scan_approvals(tmp_path) == []


def _issue_calls(tree: ast.AST) -> list[str]:
    """The enclosing function of every issue() call in a module: by name, alias (``issue as mk``) or attribute
    (``approval.issue``); ``<module>`` for a call outside any function."""
    aliases = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names
               if a.name == "issue"}
    found: list[str] = []

    def visit(node: ast.AST, where: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            where = node.name
        if isinstance(node, ast.Call) and ((isinstance(node.func, ast.Name) and node.func.id in aliases)
                                           or (isinstance(node.func, ast.Attribute) and node.func.attr == "issue")):
            found.append(where)
        for child in ast.iter_child_nodes(node):
            visit(child, where)

    visit(tree, "<module>")
    return found


def test_only_review_issues_an_approval_inside_velocity_risk() -> None:
    """N1, the runtime half: in velocity/risk, subfolders included, every issue() call sits in a ``review`` method, or
    in ``Risk.confirm``, the send-time check (S13-P07; ARCHITECTURE §3.1 check 2), which records its CONFIRM review
    before it returns the approval, as review does; so no private method returns an approval that skipped the ledger.
    ``Risk._terms`` gives plain values, ``_verdict`` is gone, and Risk cannot be subclassed to override a check."""
    calls = sorted((path.relative_to(ROOT).as_posix(), where) for path in (ROOT / "velocity" / "risk").rglob("*.py")
                   if path.name != "approval.py" for where in _issue_calls(ast.parse(path.read_text(encoding="utf-8"))))
    assert calls == [("velocity/risk/engine.py", "confirm"), ("velocity/risk/engine.py", "review"),
                     ("velocity/risk/stub.py", "review")]
    assert _issue_calls(ast.parse("from velocity.risk.approval import issue as mk\nclass R:\n    def _x(self):\n"
                                  "        return mk(), approval.issue()\n")) == ["_x", "_x"]  # the finder sees both
    assert not hasattr(Risk, "_verdict")
    with pytest.raises(TypeError, match="Risk cannot be subclassed"):
        type("Loose", (Risk,), {"_size": lambda self, p, e: (10**6, [], [], [])})
