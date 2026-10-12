"""The decision seam (S11-P01; ADR-016, ARCHITECTURE §2.2, §4.4): Orchestrator proposes, risk disposes, execution
takes approvals only, and decision code reads only clock-bound views."""

from __future__ import annotations

import ast
import datetime as dt
import json
from decimal import Decimal as D
from pathlib import Path

import pytest

from test_botdata import airo
from velocity.data.bars import make_bar
from velocity.data.calendar import MarketCalendar
from velocity.data.store import BarStore
from velocity.engine.clock import Event, Phase, SimClock, timeline
from velocity.engine.fills import Kind, Side
from velocity.engine.portfolio import Portfolio
from velocity.engine.runner import SimExecutor, run
from velocity.engine.view import MarketView, ResearchView
from velocity.features.research import research_features
from velocity.orchestrator import Action, DecisionContext, Leg, Proposal, Reason
from velocity.research.provider import FileResearchProvider
from velocity.risk.approval import Approval, Vetoed
from velocity.risk.stub import ApproveAllRisk

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
LOADED = dt.datetime(2026, 10, 12, tzinfo=UTC)
SID = "NYSE:LHX"
WHY = (Reason("TEST", "test"),)


def market(days: int = 6) -> tuple[BarStore, list[dt.date]]:
    sessions = CAL.sessions(dt.date(2026, 9, 1), dt.date(2026, 9, 30))[:days]
    store = BarStore()
    store.add(make_bar(SID, "LHX", d, "100", "101", "99", "100", 10**6, "test", LOADED) for d in sessions)
    return store, sessions


class AlwaysBuy:
    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return [Proposal(f"{ctx.session}:{SID}", ctx.session, SID, Action.BUY, WHY,
                         legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10),))]


class VetoAll:
    name = "VetoAll"

    def review(self, proposal: Proposal) -> Approval | Vetoed:
        return Vetoed(proposal.decision_id, (Reason("LIMIT", "vetoed in a test"),))


def test_a_veto_stops_everything_and_is_journaled() -> None:
    store, days = market()
    clock = SimClock(CAL)
    view = MarketView(store, clock, vintage=LOADED)
    ex = SimExecutor(view, Portfolio(cash=D("100000")))
    journal = run(timeline(CAL, days[0], days[-1]), clock, view, AlwaysBuy(), ex, VetoAll())
    assert ex.fills == [] and ex.working == []
    reviews = [j for j in journal if j["kind"] == "risk_review"]
    assert len(reviews) == len(days) and all(r["verdict"] == "VETOED" and r["risk_engine"] == "VetoAll" for r in reviews)


def test_the_executor_accepts_only_risk_issued_approvals() -> None:
    store, days = market()
    ex = SimExecutor(MarketView(store, SimClock(CAL), vintage=LOADED), Portfolio(cash=D("100000")))
    proposal = AlwaysBuy().decide(DecisionContext(days[0], LOADED, None, None, {}, D("0")))[0]  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        ex.submit([proposal], days[0])  # type: ignore[list-item]
    with pytest.raises(TypeError, match="only velocity.risk"):
        Approval("a", "d", SID, proposal.legs, "APPROVED", "BACKTEST", WHY, "x", days[0])
    approval = ApproveAllRisk().review(proposal)
    with pytest.raises(ValueError, match="not"):
        ex.submit([approval], days[1])  # an approval is good for its own session only
    ex.submit([approval], days[0])
    assert len(ex.working) == 1


def test_the_stub_never_runs_against_an_account() -> None:
    for mode in ("PAPER", "LIVE_READ_ONLY", "LIVE"):
        with pytest.raises(ValueError):
            ApproveAllRisk(mode)


@pytest.mark.parametrize("kwargs, words", [
    (dict(action=Action.BUY, reasons=WHY), "entry leg"),
    (dict(action=Action.NO_TRADE, reasons=WHY, legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1),)), "no order legs"),
    (dict(action=Action.NO_TRADE, reasons=()), "reasons"),
    (dict(action=Action.EXIT, reasons=WHY, legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1),)), "exit leg"),
])
def test_proposals_are_well_formed(kwargs: dict, words: str) -> None:
    with pytest.raises(ValueError, match=words):
        Proposal("d1", dt.date(2026, 9, 1), SID, **kwargs)


def test_legs_are_long_or_flat_and_whole_shares() -> None:
    with pytest.raises(ValueError, match="long or flat"):
        Leg("entry", Side.SELL, Kind.MARKET_ON_OPEN, 1)
    for qty in (0, -5, True):
        with pytest.raises(ValueError):
            Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, qty)


def test_research_features_through_the_view_follow_the_engine_clock(tmp_path: Path) -> None:
    name = "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z.json"
    (tmp_path / name).write_text(json.dumps(airo()), encoding="utf-8")
    uploaded = dt.datetime(2026, 10, 8, 1, 28, 29, tzinfo=UTC)
    provider = FileResearchProvider(tmp_path, clock=lambda: LOADED, published={name: uploaded})
    clock = SimClock(CAL)
    research = ResearchView(provider, clock)
    clock.advance(Event(CAL.close_utc(dt.date(2026, 10, 7)), Phase.CLOSE, dt.date(2026, 10, 7)))
    assert research_features(research, "AIRO")["research_state"] == "NONE"  # uploaded after that close
    clock.advance(Event(CAL.close_utc(dt.date(2026, 10, 8)), Phase.CLOSE, dt.date(2026, 10, 8)))
    assert research_features(research, "AIRO")["research_state"] == "FRESH"


DECISION_CODE = ("velocity/orchestrator", "velocity/market", "velocity/risk", "velocity/features")
FORBIDDEN = {"velocity.data.store": "BarStore", "velocity.research.provider.FileResearchProvider": "FileResearchProvider"}


def _imports(path: Path) -> list[str]:
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            out += [node.module] + [f"{node.module}.{a.name}" for a in node.names]
    return out


def test_decision_code_never_reads_stores_with_its_own_times() -> None:
    """ARCHITECTURE §4.4: orchestrator, market, risk and features get views, never BarStore or FileResearchProvider."""
    bad = []
    for folder in DECISION_CODE:
        for path in (ROOT / folder).rglob("*.py") if (ROOT / folder).exists() else []:
            for name in _imports(path):
                if name in FORBIDDEN or name.startswith("velocity.data.store"):
                    bad.append(f"{path.relative_to(ROOT)} imports {name}")
    assert bad == []


def test_only_velocity_risk_builds_approvals() -> None:
    """ADR-016: no module outside velocity/risk calls issue(...) or Approval(...)."""
    offenders = []
    for path in (ROOT / "velocity").rglob("*.py"):
        if "velocity/risk/" in path.as_posix():
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                fn = node.func
                name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
                if name in ("issue", "Approval"):
                    offenders.append(f"{path.relative_to(ROOT)}:{node.lineno} calls {name}")
    assert offenders == []
