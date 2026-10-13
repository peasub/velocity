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
    ex = SimExecutor(view, Portfolio(cash=D("100000")), store=store, mode="BACKTEST")
    journal = run(timeline(CAL, days[0], days[-1]), clock, view, AlwaysBuy(), ex, VetoAll())
    assert ex.fills == [] and ex.working == []
    reviews = [j for j in journal if j["kind"] == "risk_review"]
    assert len(reviews) == len(days) and all(r["verdict"] == "VETOED" and r["risk_engine"] == "VetoAll" for r in reviews)


def test_the_executor_accepts_only_risk_issued_approvals() -> None:
    store, days = market()
    ex = SimExecutor(MarketView(store, SimClock(CAL), vintage=LOADED), Portfolio(cash=D("100000")), store=store,
                     mode="BACKTEST")
    proposal = AlwaysBuy().decide(DecisionContext(days[0], LOADED, None, None, {}, D("0")))[0]  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        ex.submit([proposal], days[0])  # type: ignore[list-item]
    with pytest.raises(TypeError, match="only velocity.risk"):
        Approval("a", "d", SID, proposal.legs, "APPROVED", "BACKTEST", WHY, "x", days[0])
    approval = ApproveAllRisk("BACKTEST").review(proposal)
    with pytest.raises(ValueError, match="not"):
        ex.submit([approval], days[1])  # an approval is good for its own session only
    assert ex.working == []  # nothing queued from a refused batch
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
    (dict(action=Action.EXIT, reasons=WHY, legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 1),)), "exit legs only"),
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
REQUIRED = ("velocity/orchestrator", "velocity/risk", "velocity/features")  # a rename must not empty the scan
FORBIDDEN_MODULES = ("velocity.data.store", "velocity.engine.runner", "importlib")
FORBIDDEN_NAMES = {"velocity.research.provider.FileResearchProvider", "velocity.research.provider"}
FORBIDDEN_ATTRS = {"store", "clock", "_store", "_clock", "_provider"}  # reach-through to a store or a clock


def _module_of(path: Path) -> str:
    return ".".join(path.relative_to(ROOT).with_suffix("").parts)


def _imports(path: Path) -> list[str]:
    """Every module and imported name, relative imports resolved (Juno's S11-P01 review, finding 6)."""
    package = _module_of(path).rsplit(".", 1)[0]
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = package.split(".")[: len(package.split(".")) - (node.level - 1)]
                base = ".".join(parent + ([base] if base else []))
            out += [f"{base}.{a.name}" for a in node.names]  # the names taken, so `from m import Allowed` passes
    return out


def test_decision_code_never_reads_stores_with_its_own_times() -> None:
    """ARCHITECTURE §4.4: orchestrator, market, risk and features get views, never a store, a clock, a provider,
    the runner's internals or a dynamic import (Juno's S11-P01 review, finding 6)."""
    assert all((ROOT / folder).is_dir() for folder in REQUIRED)
    bad = []
    for folder in DECISION_CODE:
        for path in (ROOT / folder).rglob("*.py") if (ROOT / folder).exists() else []:
            where = path.relative_to(ROOT)
            for name in _imports(path):
                if name in FORBIDDEN_NAMES or any(name == m or name.startswith(m + ".") for m in FORBIDDEN_MODULES):
                    bad.append(f"{where} imports {name}")
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_ATTRS:
                    bad.append(f"{where}:{node.lineno} reads .{node.attr}")
                elif isinstance(node, ast.Name) and node.id in ("__import__", "_LATEST"):
                    bad.append(f"{where}:{node.lineno} uses {node.id}")
    assert bad == []


def test_only_velocity_risk_builds_approvals() -> None:
    """ADR-016: outside velocity/risk, nothing imports or calls issue, builds or subclasses Approval, or touches the
    issuing internals, in velocity/ or scripts/ (Juno's S11-P01 review, finding 1)."""
    offenders = []
    for path in [*(ROOT / "velocity").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]:
        if "velocity/risk/" in path.as_posix():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        where = path.relative_to(ROOT)
        aliases = {"issue", "Approval"}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("velocity.risk"):
                for a in node.names:
                    if a.name == "issue" or a.name.startswith("_"):
                        offenders.append(f"{where}:{node.lineno} imports {a.name}")
                    if a.name in ("issue", "Approval") and a.asname:
                        aliases.add(a.asname)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
                if name in aliases:
                    offenders.append(f"{where}:{node.lineno} calls {name}")
            elif isinstance(node, ast.ClassDef) and any(
                    (b.id if isinstance(b, ast.Name) else b.attr if isinstance(b, ast.Attribute) else "") == "Approval"
                    for b in node.bases):
                offenders.append(f"{where}:{node.lineno} subclasses Approval")
            elif isinstance(node, (ast.Name, ast.Attribute)):
                name = node.id if isinstance(node, ast.Name) else node.attr
                if name in ("_ISSUING", "_ISSUED"):
                    offenders.append(f"{where}:{node.lineno} touches {name}")
    assert offenders == []


def test_the_scans_catch_the_patterns_juno_planted(tmp_path: Path) -> None:
    """The scans themselves are tested: each planted line must be caught."""
    planted = {
        "from ..data.store import BarStore": "imports velocity.data.store",
        "import importlib": "imports importlib",
        "from velocity.research import provider": "imports velocity.research.provider",
        "x = ctx.market.store": "reads .store",
        "y = ctx.research._provider": "reads ._provider",
        "z = __import__('os')": "uses __import__",
    }
    folder = ROOT / "velocity" / "orchestrator"
    for line, words in planted.items():
        probe = folder / "_scan_probe.py"
        probe.write_text(line + "\n", encoding="utf-8")
        try:
            with pytest.raises(AssertionError, match=words.replace(".", r"\.")):
                test_decision_code_never_reads_stores_with_its_own_times()
        finally:
            probe.unlink()
