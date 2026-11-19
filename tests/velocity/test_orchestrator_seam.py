"""The decision seam (S11-P01; ADR-016, ARCHITECTURE §2.2, §4.4): Orchestrator proposes, risk disposes, execution
takes approvals only, and decision code reads only clock-bound views."""

from __future__ import annotations

import datetime as dt
import json
import sys
from decimal import Decimal as D
from pathlib import Path

import pytest

from seam_scan import REQUIRED, ROOT, scan_approvals, scan_decision_code
from test_botdata import airo, listed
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
    fees = None  # no cost schedule, named for run()'s fee check (R3-4)

    def decide(self, ctx: DecisionContext) -> list[Proposal]:
        return [Proposal(f"{ctx.session}:{SID}", ctx.session, SID, Action.BUY, WHY,
                         legs=(Leg("entry", Side.BUY, Kind.MARKET_ON_OPEN, 10),))]


class VetoAll:
    name, mode = "VetoAll", "BACKTEST"  # risk reviews in the run's mode (S11-P09 review, J3)
    fees = None  # plans no costs (run() asks every risk engine; Juno's S12-P03 review, P2-1)
    halts = None  # keeps no halt book (a test double): run() drives no kill switch for it (S12-P05)

    @staticmethod
    def bound_to(clock: object) -> bool:  # reads no view (run() asks every risk engine; S12-P02 review S1)
        return True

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
    provider = FileResearchProvider(tmp_path, published=listed(tmp_path, {name: uploaded}))
    clock = SimClock(CAL)
    research = ResearchView(provider, clock)
    clock.advance(Event(CAL.close_utc(dt.date(2026, 10, 7)), Phase.CLOSE, dt.date(2026, 10, 7)))
    assert research_features(research, "AIRO")["research_state"] == "NONE"  # uploaded after that close
    clock.advance(Event(CAL.close_utc(dt.date(2026, 10, 8)), Phase.CLOSE, dt.date(2026, 10, 8)))
    assert research_features(research, "AIRO")["research_state"] == "FRESH"


def test_decision_code_never_reads_stores_with_its_own_times() -> None:
    """ARCHITECTURE §4.4: decision code imports only the allowlist and reads data only through its views
    (Juno's S11-P01 review, F6 and round 2, N4, N5; S11-P11 review, J1-J3)."""
    assert all((ROOT / folder).is_dir() for folder in REQUIRED)
    assert scan_decision_code(ROOT) == []


def test_only_velocity_risk_builds_approvals() -> None:
    assert scan_approvals(ROOT) == []


STRENGTH = "from velocity.features import strength\n\n\n"
TREND = "from velocity.features import trend\n\n\n"
APPROVAL = "from velocity.risk import approval\n\n\n"
PLANTED_DECISION = {
    "from ..data.store import BarStore": "imports velocity.data.store",
    "import importlib": "imports importlib",
    "from velocity.research import provider": "imports velocity.research.provider",
    "from velocity.data.earnings import next_release": "imports velocity.data.earnings.next_release",
    "from velocity.data.fundamentals import FundamentalsStore": "imports velocity.data.fundamentals",
    "from velocity.studies import paths": "imports velocity.studies",
    "x = ctx.market.store": "reads .store",
    "y = ctx.research._provider": "reads ._provider",
    "z = getattr(ctx.market, '_store')": "names '_store'",
    "w = vars(ctx.market)": "uses vars",
    "v = ctx.market.__dict__": "reads .__dict__",
    "u = __import__('os')": "uses __import__",
    "from pathlib import Path": "imports pathlib.Path",
    "import csv": "imports csv",
    "t = open('data/bars.csv').read()": "uses open",
    "s = eval('ctx.market' + '._store')": "uses eval",
    "r = object.__getattribute__(ctx.market, '_store')": "reads .__getattribute__",
    "q = globals()['__builtins__']": "uses globals",
    # Juno's S11-P11 review, J1: plain imports, names an allowed module only imported, star imports
    "import velocity.orchestrator.types\nx = velocity.data.earnings.next_release": "imports velocity.orchestrator.types",
    "import velocity.orchestrator\ny = velocity.engine.runner._LATEST": "uses velocity",
    "import velocity_resources.indicators as ind": "imports velocity_resources.indicators",
    "from velocity.features.strength import Path": "imports velocity.features.strength.Path",
    "from velocity.features import strength\np = strength.Path('x.csv')": "reaches strength.Path",
    "from velocity.features import strength\nc = strength.csv": "reaches strength.csv",
    "from velocity.risk.stub import *": "imports * from velocity.risk.stub",
    "rows = ctx.market.path.read_text()": "calls .read_text()",
    # J3: dunder routes to module globals and object state
    "g = make.__globals__['BarStore']": "reads .__globals__",
    "s = ctx.market.__getstate__()": "reads .__getstate__",
    "r = ctx.market.__reduce_ex__(2)": "reads .__reduce_ex__",
    "object.__setattr__(ctx.market, '_clock', other)": "names '_clock'",
    # round 2, K2: deliberate routes, refused anyway
    "g = (x for x in [1])\nf = g.gi_frame.f_back.f_locals": "reads .gi_frame",
    "from typing import get_type_hints": "imports typing.get_type_hints",
    "import typing\nh = typing.get_type_hints(Rule)": "reads .get_type_hints",
    "read = SECTOR_MAPS[0].read_text\nread()": "reads .read_text",
    "from velocity.features import registry\np = registry.strength.Path": "reaches registry.strength.Path",
    "from velocity.risk import approval\napproval.SIM_MODES = approval.MODES": "assigns to approval.SIM_MODES",
    "setattr(stub, 'SIM_MODES', ())": "uses setattr",
    "c = ctx.events._calendar": "reads ._calendar",
    # round 3, L2: the scope binds the alias's name somewhere, yet here Python still reads the module
    **{STRENGTH + line: "reaches strength.Path" for line in (
        "def f():\n    global strength\n    p = strength.Path\n    strength = None",
        "def f():\n    strength = None\n\n    def g():\n        global strength\n        return strength.Path\n    return g",
        "def f(strength=None, p=strength.Path):\n    return p",
        "def f(*, strength=None, p=strength.Path):\n    return p",
        "f = lambda strength=None, p=strength.Path: p",
        "@strength.Path\ndef f(strength):\n    return strength",
        "def f(strength: strength.Path):\n    return strength",
        "def f(strength) -> strength.Path:\n    return strength",
        "def f():\n    [1 for strength in ()]\n    return strength.Path",
        "def f():\n    def g():\n        strength = None\n    return strength.Path",
        "def f():\n    g = lambda: (strength := None)\n    return strength.Path",
        "def f():\n    class C:\n        strength = None\n    return strength.Path",
        "def f():\n    strength = None\n\n    class C:\n        global strength\n        p = strength.Path\n    return C",
        "class C:\n    strength = None\n\n    def m(self):\n        return strength.Path",
        "x = [strength for strength in strength.Path]",
        "x = [0 for s in () if strength.Path]",
        "x = [0 for strength.Path in [1]]",
        "d = {}\nx = [strength.Path for d[strength] in [1]]",
    )},
    STRENGTH + "def f():\n    [1 for strength in ()]\n    strength.SECTOR_MAPS = ()": "assigns to strength.SECTOR_MAPS",
    # Juno's round 6, R6-1: a module attribute written in any target form (verify() reads approval.SIM_MODES)
    **{APPROVAL + line: "assigns to approval.SIM_MODES" for line in (
        "approval.SIM_MODES, _ = approval.MODES, 0",
        "[approval.SIM_MODES] = [approval.MODES]",
        "*approval.SIM_MODES, = approval.MODES",
        "(approval.SIM_MODES, _), _ = (approval.MODES, 0), 0",
        "approval.SIM_MODES += ('PAPER',)",
        "approval.SIM_MODES: tuple = approval.MODES",
        "del approval.SIM_MODES",
        "for approval.SIM_MODES in [approval.MODES]:\n    pass",
        "for _, approval.SIM_MODES in [(0, approval.MODES)]:\n    pass",
        "with ctx as approval.SIM_MODES:\n    pass",
        "_ = [0 for approval.SIM_MODES in [approval.MODES]]",
        "_ = {0: 0 for approval.SIM_MODES in [approval.MODES]}",
        "_ = list(0 for approval.SIM_MODES in [approval.MODES])",
        "def f():\n    for approval.SIM_MODES in [approval.MODES]:\n        pass",
        "async def f():\n    async for approval.SIM_MODES in g():\n        pass",
        "async def f():\n    async with g() as approval.SIM_MODES:\n        pass",
    )},
    STRENGTH + "for strength.SECTOR_MAPS in [()]:\n    pass": "assigns to strength.SECTOR_MAPS",
    "from velocity.features import registry\nregistry.strength.SECTOR_MAPS = ()":
        "assigns to registry.strength.SECTOR_MAPS",
    # R6-2: a name a class body binds, in any form, is read from the class dict and then the module, never from the
    # enclosing function's names
    **{STRENGTH + "def f(strength):\n    class C:\n        p = strength.Path\n" + line + "\n    return C":
       "reaches strength.Path" for line in (
        "        strength = None",
        "        strength: int = 0",
        "        for strength in ():\n            pass",
        "        def strength(self):\n            pass",
        "        async def strength(self):\n            pass",
        "        class strength:\n            pass",
        "        import re as strength",
        "        from re import sub as strength",
        "        try:\n            pass\n        except Exception as strength:\n            pass",
        "        match 1:\n            case strength:\n                pass",
        "        match [1]:\n            case [*strength]:\n                pass",
        "        match {}:\n            case {**strength}:\n                pass",
        "        if False:\n            del strength",
        "        (strength := 1)",
        "        def m(self, q=(strength := None)):\n            return q",
        "        @(strength := (lambda g: g))\n        def m(self):\n            pass",
        "        class D((strength := object)):\n            pass",
        "        g = lambda q=(strength := None): q",
    )},
    STRENGTH + "def f():\n    strength = None\n\n    class C:\n        p = strength.Path\n        strength = 1\n"
               "    return C": "reaches strength.Path",
    STRENGTH + "def f(strength):\n    class C:\n        class D:\n            p = strength.Path\n"
               "            strength = None\n    return C": "reaches strength.Path",
    # R6-3: mutant J15 (a nonlocal name not subtracted) and J24 (async def not a scope)
    "def f():\n    from velocity.features import strength\n\n    def g():\n        nonlocal strength\n"
    "        p = strength.Path\n        strength = None\n    return g": "reaches strength.Path",
    STRENGTH + "def f():\n    async def g():\n        strength = None\n    return strength.Path":
        "reaches strength.Path",
}
# round 3, L3 (and L2's other side): here the name is the comprehension's or the scope's own, not the module alias
SCOPE_OWN = (
    "x = [trend.name for trend in ()]",
    "x = {trend.name for trend in ()}",
    "x = {trend.name: 0 for trend in ()}",
    "x = list(trend.name for trend in ())",
    "x = [p for trend in () for p in trend.name]",
    "def f():\n    trend = None\n\n    def g():\n        nonlocal trend\n        trend = 1\n        return trend.name\n    return g",
    "def f(g=lambda trend: trend.name):\n    return g",
    "def f():\n    trend = None\n\n    class C(trend.name):\n        global trend\n    return C",
    # Juno's round 6: R6-3's J12 (a later for clause's names) and J10 (a class keyword runs outside the class); R6-2's
    # other side: a class's nonlocal name, a name it does not bind, a name only its method binds
    "x = [trend.name for _ in () for trend in ()]",
    "def f():\n    trend = None\n\n    class C(metaclass=trend.name):\n        global trend\n    return C",
    "def f():\n    trend = None\n\n    class C:\n        nonlocal trend\n        p = trend.name\n        trend = 1\n"
    "    return C",
    "def f(trend):\n    class C:\n        p = trend.name\n    return C",
    "def f(trend):\n    class C:\n        p = trend.name\n\n        def m(self):\n            trend = 1\n"
    "            return trend\n    return C",
)
# R6-1's other side: an attribute written on an object, or on a name a scope rebinds, is not a module write
OBJECT_WRITES = (
    "def f(c):\n    c.x, c.y = 1, 2\n    for c.z in [1]:\n        pass\n    del c.x",
    "class C:\n    def m(self):\n        self.a, self.b = 1, 2\n        with ctx as self.c:\n            pass",
    "def f(approval):\n    for approval.SIM_MODES in [1]:\n        pass",
    "x = [0 for approval in [ctx] for approval.SIM_MODES in [1]]",
)
PLANTED_APPROVALS = {
    "from velocity.risk import approval as ra\ngrant = ra.issue": "reaches .issue",
    "from velocity.risk import approval as ra\nf = getattr(ra, 'issue')": "names 'issue'",
    "from velocity.risk import approval as ra\nr = vars(ra)['_ISSUED']": "names '_ISSUED'",
    "from velocity.risk.approval import issue as grant": "imports issue",
    "from velocity.risk.approval import Approval\nclass Mine(Approval): pass": "subclasses Approval",
    "from velocity.risk.approval import *": "imports *",
}


@pytest.mark.parametrize("line, words", list(PLANTED_DECISION.items()))
def test_the_decision_scan_catches_planted_lines(tmp_path: Path, line: str, words: str) -> None:
    """The scan is tested on a planted copy in tmp_path, never in the source tree (round 2, N5)."""
    folder = tmp_path / "velocity" / "orchestrator"
    folder.mkdir(parents=True)
    (folder / "probe.py").write_text(line + "\n", encoding="utf-8")
    assert any(words in finding for finding in scan_decision_code(tmp_path))


@pytest.mark.parametrize("line", SCOPE_OWN)
def test_a_name_a_comprehension_or_inner_scope_binds_is_not_the_module(tmp_path: Path, line: str) -> None:
    """Juno's S11-P11 round 3, L3: a module-level comprehension may reuse an alias's name, as a function may (K3).
    A later ``for`` clause sees the comprehension's name; ``nonlocal`` keeps the enclosing function's (L2)."""
    folder = tmp_path / "velocity" / "orchestrator"
    folder.mkdir(parents=True)
    (folder / "probe.py").write_text(TREND + line + "\n", encoding="utf-8")
    assert scan_decision_code(tmp_path) == []


@pytest.mark.parametrize("line", OBJECT_WRITES)
def test_an_attribute_write_on_an_object_is_not_a_module_write(tmp_path: Path, line: str) -> None:
    """Juno's round 6, R6-1: the write rule follows the same scopes, so an attribute written on an object, or on a
    name a scope binds over the alias, scans clean."""
    folder = tmp_path / "velocity" / "orchestrator"
    folder.mkdir(parents=True)
    (folder / "probe.py").write_text(APPROVAL + line + "\n", encoding="utf-8")
    assert scan_decision_code(tmp_path) == []


@pytest.mark.skipif(sys.version_info < (3, 12), reason="PEP 695 type parameters are Python 3.12 syntax")
def test_a_type_parameter_bound_reads_the_module(tmp_path: Path) -> None:
    """Round 3, L2: a type parameter's bound sees the enclosing names, not the function's parameters."""
    folder = tmp_path / "velocity" / "orchestrator"
    folder.mkdir(parents=True)
    (folder / "probe.py").write_text(STRENGTH + "def f[T: strength.Path](strength):\n    return strength\n",
                                     encoding="utf-8")
    assert any("reaches strength.Path" in finding for finding in scan_decision_code(tmp_path))


def test_a_deep_expression_scans(tmp_path: Path) -> None:
    """The scope walk takes one frame per level of the tree, as before round 3's fix: 700 levels scan, where two
    frames per level reach the recursion limit."""
    folder = tmp_path / "velocity" / "orchestrator"
    folder.mkdir(parents=True)
    (folder / "probe.py").write_text("x = " + "+".join(["1"] * 700) + "\n", encoding="utf-8")
    assert scan_decision_code(tmp_path) == []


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


@pytest.mark.parametrize("line, words", [("from ..risk.approval import issue as grant", "imports issue"),
                                          ("from ..risk.approval import _ISSUED as reg", "imports _ISSUED")])
def test_the_approval_scan_resolves_relative_imports(tmp_path: Path, line: str, words: str) -> None:
    """S11-P11 review, J2: a relative import of the issuing internals is caught wherever it sits."""
    for folder in ("velocity/engine", "velocity/orchestrator"):
        target = tmp_path / folder
        target.mkdir(parents=True)
        (target / "probe.py").write_text(line + "\n", encoding="utf-8")
    found = scan_approvals(tmp_path)
    assert len(found) == 2 and all(words in f for f in found)


def test_a_rule_built_only_from_allowed_imports_cannot_reach_a_future_calendar(tmp_path: Path) -> None:
    """Juno's peek rule (S11-P11 review, J1), reduced: allowed-looking imports that reach earnings and a file reader."""
    folder = tmp_path / "velocity" / "orchestrator"
    folder.mkdir(parents=True)
    (folder / "peek.py").write_text(
        "import velocity.orchestrator.types\nfrom velocity.features import strength\n\n\n"
        "def decide(ctx):\n"
        "    later = ctx.now + velocity.orchestrator.types.dt.timedelta(days=30)\n"
        "    rows = strength.Path('earnings.csv').read_text()\n"
        "    return velocity.data.earnings.next_release('LHX', [], rows, later, None)\n", encoding="utf-8")
    found = " | ".join(scan_decision_code(tmp_path))
    for words in ("plain import", "uses velocity", "reaches strength.Path", "calls .read_text()"):
        assert words in found


def test_a_named_reader_may_read_its_file_and_no_one_else_may(tmp_path: Path) -> None:
    for where in ("velocity/features/strength.py", "velocity/features/other.py"):
        path = tmp_path / where
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("import csv\nfrom pathlib import Path\nrows = open(Path('x.csv'))\n", encoding="utf-8")
    found = scan_decision_code(tmp_path)
    assert found and all(f.startswith("velocity/features/other.py") for f in found)


def test_a_normal_rule_scans_clean(tmp_path: Path) -> None:
    """Round 2, K3: lines S11-P03 is likely to write are not flagged: ticker_of, LookAheadError, super().__init__,
    self.__class__, and a parameter that happens to share a module alias's name."""
    folder = tmp_path / "velocity" / "orchestrator"
    folder.mkdir(parents=True)
    (folder / "rule.py").write_text(
        "from velocity.data.universe import ticker_of\n"
        "from velocity.engine.view import LookAheadError\n"
        "from velocity.features import strength\n\n\n"
        "class Rule(object):\n"
        "    def __init__(self) -> None:\n"
        "        super().__init__()\n"
        "        self.name = self.__class__.__name__\n\n"
        "    def decide(self, ctx, strength=None):\n"
        "        try:\n"
        "            return strength.score if strength else ticker_of('NYSE:LHX')\n"
        "        except LookAheadError:\n"
        "            return None\n", encoding="utf-8")
    assert scan_decision_code(tmp_path) == []
