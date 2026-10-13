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
    ex = SimExecutor(Portfolio(cash=D("100000")), store=store, mode="BACKTEST")
    journal = run(timeline(CAL, days[0], days[-1]), clock, view, AlwaysBuy(), ex, VetoAll())
    assert ex.fills == [] and ex.working == []
    reviews = [j for j in journal if j["kind"] == "risk_review"]
    assert len(reviews) == len(days) and all(r["verdict"] == "VETOED" and r["risk_engine"] == "VetoAll" for r in reviews)


def test_the_executor_accepts_only_risk_issued_approvals() -> None:
    store, days = market()
    ex = SimExecutor(Portfolio(cash=D("100000")), store=store,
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
# The import allowlist (Juno's S11-P01 review round 2, N4): decision code may import only these. Anything else, a new
# point-in-time reader with a caller-chosen time included, fails until it is added here on purpose.
ALLOWED_STDLIB = {"__future__", "dataclasses", "decimal", "enum", "typing", "types", "datetime", "contextvars",
                  "hashlib", "itertools", "functools", "math", "statistics", "collections", "abc", "re"}
# A file read is the plainest way around the views, so only these files may read one, each for a stated reason.
FILE_READERS = {"velocity/features/strength.py": "the sector map, a classification from IBKR contract details: no "
                                                 "prices, no dates (S09-P03)"}
FILE_MODULES = {"pathlib", "csv"}
ALLOWED_VELOCITY = {  # module -> the names it may give (None: any name)
    "velocity.orchestrator": None, "velocity.orchestrator.types": None,
    "velocity.risk": None, "velocity.risk.approval": None, "velocity.risk.stub": None, "velocity.risk.ceiling": None,
    "velocity.features": None, "velocity.features.trend": None, "velocity.features.volatility": None,
    "velocity.features.strength": None, "velocity.features.registry": None, "velocity.features.research": None,
    "velocity.engine.fills": {"Kind", "Side", "TimeInForce"},
    "velocity.engine.view": {"MarketView", "ResearchView", "EventsView"},
    "velocity.data.bars": {"Bar", "as_utc"},
    "velocity.data.universe": {"_same_name"},
    "velocity.data.earnings": {"NextRelease"},
    "velocity.research.botdata": {"normalize_isin"},
    "velocity.research.provider": {"Candidate", "ResearchProvider"},
    "velocity_resources.indicators": None, "velocity_resources.indicators.decimal_indicators": None,
}
FORBIDDEN_ATTRS = {"store", "clock", "_store", "_clock", "_provider", "_vintage", "_releases", "_schedule"}
FORBIDDEN_NAMES = {"__import__", "_LATEST", "vars", "builtins", "__builtins__", "globals", "eval", "exec", "compile",
                   "open"}


def _module_of(path: Path, root: Path) -> str:
    return ".".join(path.relative_to(root).with_suffix("").parts)


def _import_pairs(path: Path, root: Path) -> list[tuple[str, str | None]]:
    """(module, imported name or None for a plain import), relative imports resolved."""
    package = _module_of(path, root).rsplit(".", 1)[0]
    out: list[tuple[str, str | None]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out += [(a.name, None) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parent = package.split(".")[: len(package.split(".")) - (node.level - 1)]
                base = ".".join(parent + ([base] if base else []))
            out += [(base, a.name) for a in node.names]
    return out


def _allowed(module: str, name: str | None, reads_files: bool) -> bool:
    if module in ALLOWED_VELOCITY:
        names = ALLOWED_VELOCITY[module]
        return names is None or (name is not None and name in names)
    top = module.split(".")[0]
    return top in ALLOWED_STDLIB or (reads_files and top in FILE_MODULES)


def scan_decision_code(root: Path) -> list[str]:
    """Everything decision code may not do: an import outside the allowlist, a file read outside FILE_READERS, a
    read of a store, clock or source behind a view, getattr/vars/__dict__ reach-through, or a dynamic import or
    eval. A lint against mistakes, not a sandbox: a computed attribute name gets past it, and review catches that."""
    bad = []
    for folder in DECISION_CODE:
        for path in (root / folder).rglob("*.py") if (root / folder).exists() else []:
            where = path.relative_to(root)
            reads_files = where.as_posix() in FILE_READERS
            for module, name in _import_pairs(path, root):
                if not _allowed(module, name, reads_files):
                    bad.append(f"{where} imports {module}{'.' + name if name else ''}")
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_ATTRS | {"__dict__",
                                                                                       "__getattribute__"}:
                    bad.append(f"{where}:{node.lineno} reads .{node.attr}")
                elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES and not (
                        reads_files and node.id == "open"):
                    bad.append(f"{where}:{node.lineno} uses {node.id}")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr" \
                        and len(node.args) > 1 and isinstance(node.args[1], ast.Constant) \
                        and node.args[1].value in FORBIDDEN_ATTRS:
                    bad.append(f"{where}:{node.lineno} getattr {node.args[1].value!r}")
    return bad


def test_decision_code_never_reads_stores_with_its_own_times() -> None:
    """ARCHITECTURE §4.4: decision code imports only the allowlist and reads data only through its views
    (Juno's S11-P01 review, F6 and round 2, N4, N5)."""
    assert all((ROOT / folder).is_dir() for folder in REQUIRED)
    assert scan_decision_code(ROOT) == []


def scan_approvals(root: Path) -> list[str]:
    """Outside velocity/risk (velocity/, scripts/, dashboard/), nothing imports or reaches issue or the issuing
    internals, by name, alias, attribute, getattr or vars, and nothing subclasses Approval (ADR-016; N5)."""
    offenders = []
    files = [p for folder in ("velocity", "scripts", "dashboard") for p in (root / folder).rglob("*.py")
             if (root / folder).exists()]
    for path in files:
        if path.relative_to(root).parts[:2] == ("velocity", "risk"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        where = path.relative_to(root)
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
            elif isinstance(node, ast.Attribute) and node.attr in ("issue", "_ISSUING", "_ISSUED"):
                offenders.append(f"{where}:{node.lineno} reaches .{node.attr}")
            elif isinstance(node, ast.Constant) and node.value in ("issue", "_ISSUING", "_ISSUED"):
                offenders.append(f"{where}:{node.lineno} names {node.value!r}")
            elif isinstance(node, ast.ClassDef) and any(
                    (b.id if isinstance(b, ast.Name) else b.attr if isinstance(b, ast.Attribute) else "") == "Approval"
                    for b in node.bases):
                offenders.append(f"{where}:{node.lineno} subclasses Approval")
            elif isinstance(node, ast.Name) and node.id in ("_ISSUING", "_ISSUED"):
                offenders.append(f"{where}:{node.lineno} touches {node.id}")
    return offenders


def test_only_velocity_risk_builds_approvals() -> None:
    assert scan_approvals(ROOT) == []


PLANTED_DECISION = {
    "from ..data.store import BarStore": "imports velocity.data.store",
    "import importlib": "imports importlib",
    "from velocity.research import provider": "imports velocity.research.provider",
    "from velocity.data.earnings import next_release": "imports velocity.data.earnings.next_release",
    "from velocity.data.fundamentals import FundamentalsStore": "imports velocity.data.fundamentals",
    "from velocity.studies import paths": "imports velocity.studies",
    "x = ctx.market.store": "reads .store",
    "y = ctx.research._provider": "reads ._provider",
    "z = getattr(ctx.market, '_store')": "getattr '_store'",
    "w = vars(ctx.market)": "uses vars",
    "v = ctx.market.__dict__": "reads .__dict__",
    "u = __import__('os')": "uses __import__",
    "from pathlib import Path": "imports pathlib.Path",
    "import csv": "imports csv",
    "t = open('data/bars.csv').read()": "uses open",
    "s = eval('ctx.market' + '._store')": "uses eval",
    "r = object.__getattribute__(ctx.market, '_store')": "reads .__getattribute__",
    "q = globals()['__builtins__']": "uses globals",
}
PLANTED_APPROVALS = {
    "from velocity.risk import approval as ra\ngrant = ra.issue": "reaches .issue",
    "from velocity.risk import approval as ra\nf = getattr(ra, 'issue')": "names 'issue'",
    "from velocity.risk import approval as ra\nr = vars(ra)['_ISSUED']": "names '_ISSUED'",
    "from velocity.risk.approval import issue as grant": "imports issue",
    "from velocity.risk.approval import Approval\nclass Mine(Approval): pass": "subclasses Approval",
}


@pytest.mark.parametrize("line, words", list(PLANTED_DECISION.items()))
def test_the_decision_scan_catches_planted_lines(tmp_path: Path, line: str, words: str) -> None:
    """The scan is tested on a planted copy in tmp_path, never in the source tree (round 2, N5)."""
    folder = tmp_path / "velocity" / "orchestrator"
    folder.mkdir(parents=True)
    (folder / "probe.py").write_text(line + "\n", encoding="utf-8")
    assert any(words in finding for finding in scan_decision_code(tmp_path))


@pytest.mark.parametrize("line, words", list(PLANTED_APPROVALS.items()))
def test_the_approval_scan_catches_planted_lines(tmp_path: Path, line: str, words: str) -> None:
    for folder in ("velocity/orchestrator", "dashboard"):
        target = tmp_path / folder
        target.mkdir(parents=True, exist_ok=True)
        (target / "probe.py").write_text(line + "\n", encoding="utf-8")
        assert any(words in finding for finding in scan_approvals(tmp_path)), folder
        (target / "probe.py").unlink()


def test_only_the_real_risk_folder_is_skipped(tmp_path: Path) -> None:
    """The skip matches the path's first two parts, not a substring (round 2, N5)."""
    for folder in ("scripts/velocity/risk", "velocity/risk_tools"):
        target = tmp_path / folder
        target.mkdir(parents=True)
        (target / "probe.py").write_text("from velocity.risk.approval import issue\n", encoding="utf-8")
    assert len(scan_approvals(tmp_path)) == 2
    real = tmp_path / "velocity" / "risk"
    real.mkdir(parents=True)
    (real / "probe.py").write_text("from velocity.risk.approval import issue\n", encoding="utf-8")
    assert len(scan_approvals(tmp_path)) == 2


def test_a_named_reader_may_read_its_file_and_no_one_else_may(tmp_path: Path) -> None:
    for where in ("velocity/features/strength.py", "velocity/features/other.py"):
        path = tmp_path / where
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("import csv\nfrom pathlib import Path\nrows = open(Path('x.csv'))\n", encoding="utf-8")
    found = scan_decision_code(tmp_path)
    assert found and all(f.startswith("velocity/features/other.py") for f in found)
