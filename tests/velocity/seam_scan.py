"""The AST scans behind ARCHITECTURE §4.4 and ADR-016: decision code reads only through its clock-bound views, and only
velocity.risk makes approvals (Juno's S11-P01 review F6, round 2 N4-N5; S11-P11 review J1-J3).

They are a lint against mistakes, not a sandbox. A computed attribute name gets past them, and review catches that;
at run time the views are bound to the engine clock. The tests in ``test_orchestrator_seam.py`` run both scans on the
repo and on planted copies in a temporary folder.
"""

from __future__ import annotations

import ast
import functools
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = (ROOT, ROOT / "resources")  # where the allowed modules' own source is read
DECISION_CODE = ("velocity/orchestrator", "velocity/market", "velocity/risk", "velocity/features")
REQUIRED = ("velocity/orchestrator", "velocity/risk", "velocity/features")  # a rename must not empty the scan
VELOCITY_TOPS = ("velocity", "velocity_resources")

# The import allowlist (round 2, N4). Velocity modules come only as `from <module> import <Name>`: a plain
# `import velocity.x` binds `velocity`, and through it every loaded module (S11-P11 review, J1).
# zoneinfo: rule P's check reads the New York date of its own time, to tell today's session and evening from the next
# morning (S13-P07 task 6; velocity.risk.stop_price): a timezone rule, no market data, no clock
ALLOWED_STDLIB = {"__future__", "dataclasses", "decimal", "enum", "typing", "types", "datetime", "contextvars",
                  "hashlib", "itertools", "functools", "math", "statistics", "collections", "abc", "re", "zoneinfo"}
ALLOWED_VELOCITY = {  # module -> the names it may give; None: what it defines itself, or an allowed submodule
    "velocity.orchestrator": None, "velocity.orchestrator.types": None,
    "velocity.risk": None, "velocity.risk.approval": None, "velocity.risk.stub": None, "velocity.risk.ceiling": None,
    "velocity.risk.account": None, "velocity.risk.engine": None, "velocity.risk.limits": None,
    "velocity.risk.record": None, "velocity.risk.sources": None,
    # the loss halts and the kill switch (S12-P05): pure rules over a store given to it (no file, no clock of its own;
    # the persisted store, velocity.ledger.halt_file, lives outside decision code)
    "velocity.risk.halts": None,
    # the halt history in the mode's ledger and the halt file checked against it (S14-P09; Vera's S12-P07 finding F1):
    # pure rules over the ledger records and the halts given to it (no file, no clock)
    "velocity.risk.halt_history": None,
    # one seller per position at send time (S13-P07; ADR-018 rule 3, Juno's S12-P02 review N3): pure rules over the open
    # orders and ledger intents given to it (no broker call, no file, no clock)
    "velocity.risk.sellers": None,
    # stop price rule P at send time (S13-P07 task 6; ARCHITECTURE §5.2): pure rules over the reference and times given
    # to it (no broker call, no file, no clock); the reader and the calendar come through risk's wired References
    "velocity.risk.stop_price": None,
    # the spread rule SPR (S13-P07 F2; ADR-020): pure rules over the bars and the calendar's answers given to it (no
    # store, no file, no clock); risk reads both through its own MarketView
    "velocity.risk.spread": None,
    # BrokerOrder: IBKR's open order as a frozen read record (S13-P04), which risk.sellers classifies; pure data with no
    # connection (velocity.broker.types imports no adapter: tests/velocity/test_broker_imports.py). AccountSnapshot:
    # the executor's fresh account read, which risk.account checks before every send (S13-P07 task 4; §3.1 check 1),
    # pure data as well. DelayedPrice: IBKR's free delayed last trade (S13-P05), rule P's reference (S13-P07 task 6),
    # pure data as well. ContractDetails: IBKR's contract for a conId (S13-P04), which risk.sources.QualifiedContracts
    # turns into the Contract the contract vetoes check (S13-P06); pure data, read through a function the wiring gives
    "velocity.broker.types": {"BrokerOrder", "AccountSnapshot", "DelayedPrice", "ContractDetails"},
    # IntentKeys: the one matcher (S14-P03 K2; Juno's P2-1), which risk.sellers classes every order by, as the fill book
    # and the reconciler do; pure rules over the intents and records given to it (it imports velocity.broker.types and
    # the standard library only: no connection, no file, no clock)
    "velocity.broker.keys": {"IntentKeys"},
    # q_down, q_up: the tested decimal rounding to a tick (resources/README.md; V1's, ported and tested): rule P's clamp
    # rounds down to the tick, its fallback up (S13-P07 task 6). Pure functions of their arguments
    "velocity_resources.money.quantize": {"q_down", "q_up"},
    "velocity.features": None, "velocity.features.trend": None, "velocity.features.volatility": None,
    "velocity.features.strength": None, "velocity.features.registry": None, "velocity.features.research": None,
    "velocity.features.regime": None,
    "velocity.engine.fills": {"Kind", "Side", "TimeInForce"},
    # risk prices planned losses after IBKR's fees (S12-P02), and the entry rules keep room for them in a BUY's upper
    # bound (S11-P03; Juno's review, P1-1): a fixed schedule and a pure function, no data, no time. minimum_always:
    # risk's costlier reading of IBKR's $1 minimum (Juno's S12-P03 review, P1-1; pure, on a schedule). outlay: the one
    # formula for what a buy takes from cash, read by risk's settled-cash check and the entry rules' bound (S12-P04;
    # pure: shares and a Cost)
    # tick: the quoting step at a price (Rule 612), rule P's min_tick (S13-P07 task 6; pure: a price in, a step out)
    "velocity.engine.costs": {"Schedule", "cost", "minimum_always", "outlay", "tick"},
    "velocity.engine.view": {"MarketView", "ResearchView", "EventsView", "NoEarnings", "LookAheadError"},
    # to_decimal: the strict conversion of a recorded price (str, int or Decimal; a float refused), which Leg.from_record
    # reads a stored leg with (S14-P02): a pure function of its argument, no data, no clock
    "velocity.data.bars": {"Bar", "as_utc", "to_decimal"},
    # US_VENUES: risk's venue veto (S12-P02). MIN_PRICE, MIN_DOLLAR_VOLUME_20D: the liquidity floor's two knobs, read
    # by the entry rules so the floor has one definition (S11-P03; constants, no data, no time)
    "velocity.data.universe": {"_same_name", "ticker_of", "US_VENUES", "MIN_PRICE", "MIN_DOLLAR_VOLUME_20D"},
    # the SEC's price-tiered round lot (a fixed table and its start date), so the entry rules read stored volume in
    # shares the way the study panel does (S11-P03; S08-P10). Not lot_factors, which reads a store
    "velocity.data.volume": {"round_lot", "TIER_START", "STORED_LOT"},
    "velocity.data.earnings": {"NextRelease", "Blackout"},
    # STALE_DAYS, stale_after: risk's own research window (S12-P06), the provider's boundary (a constant and a pure
    # function of a time and a number of days: no file, no clock)
    "velocity.research.botdata": {"normalize_isin", "STALE_DAYS", "stale_after"},
    # possible_replacements: the one pure rule for a run another run may have replaced, read by the research features
    # and the risk engine's research gate (S06-P11; it reads only its arguments, no file and no clock).
    # NEWER_RUN_REJECTED: the warning code the entry rules hold a BUY back on (S11-P03; a string constant).
    # competing_runs, competing_text: a RESEARCH_AMBIGUOUS decision's and veto's record of the runs that keep it there
    # (S11-P03, Remy's T3 note, ask 1; pure: they read only their arguments, the time passed in is the decision's, and
    # the redaction rule, which masks the report's company key and name in the text only: Juno's round 3, R3-1)
    "velocity.research.provider": {"Candidate", "ResearchProvider", "possible_replacements", "NEWER_RUN_REJECTED",
                                   "competing_runs", "competing_text"},
    # mask_accounts: the ledger's own account rule, applied to text only (a regex over its argument: no file, no clock,
    # no secret store), so an unmatched run's decision id is built as the record keeps it and stays unique (S11-P03;
    # Juno's round 8, R8-1)
    # redact: the one free-text rule, applied only to a halt_event's words and text (S14-P09; Juno's S12-P05 review
    # P3-4: the operator's words redacted), so the ledger never keeps a secret or account number typed into a kill
    # (regexes over its argument and the registered secret values: no file, no clock, no market data)
    "velocity.reporting.redact": {"mask_accounts", "redact"},
    "velocity_resources.indicators": None, "velocity_resources.indicators.decimal_indicators": None,
}
# A file read is the plainest way around the views, so only these files may read one, each for a stated reason.
FILE_READERS = {"velocity/features/strength.py": "the sector map, a classification from IBKR contract details: no "
                                                 "prices, no dates (S09-P03)"}
FILE_MODULES = {"pathlib", "csv"}
FILE_CALLS = {"open", "read_text", "read_bytes", "iterdir", "glob", "rglob"}
# A view's sources and clock: flagged as attributes and as strings (getattr, vars, object.__setattr__).
FORBIDDEN_ATTRS = {"store", "clock", "_store", "_clock", "_provider", "_vintage", "_releases", "_schedule",
                   "_calendar"}
FORBIDDEN_NAMES = {"__import__", "_LATEST", "vars", "builtins", "__builtins__", "globals", "locals", "eval", "exec",
                   "compile", "open", "setattr", "delattr", "get_type_hints", *VELOCITY_TOPS}
# Frames and annotations reach other code's state (a generator's caller, string annotations evaluated as imports):
# S11-P11 review round 2, K2. Flagged as attributes too.
INTROSPECTION = {"gi_frame", "cr_frame", "ag_frame", "gi_code", "f_back", "f_locals", "f_globals", "f_builtins",
                 "tb_frame", "tb_next", "get_type_hints"}
# Dunders reach module globals and object state (`__globals__`, `__getstate__`, `__reduce_ex__`: J3). Decision code
# may use a type's name and class, a parent's __init__, and object.__setattr__ inside a frozen dataclass's
# __post_init__ (K3).
ALLOWED_DUNDERS = {"__name__", "__class__", "__init__"}


def module_of(path: Path, root: Path) -> str:
    """The module a file defines; a package's ``__init__`` keeps its name, so level-1 imports resolve to the package."""
    return ".".join(path.relative_to(root).with_suffix("").parts)


def absolute(node: ast.ImportFrom, module: str) -> str:
    """The module an ImportFrom names, a relative import resolved from the importing ``module``."""
    if not node.level:
        return node.module or ""
    parent = module.split(".")[:-node.level]
    return ".".join(parent + ([node.module] if node.module else []))


def _source(module: str, root: Path) -> tuple[Path, str] | None:
    """A velocity or velocity_resources module's file and module name: in the scanned tree first, then the repo."""
    rel = Path(*module.split("."))
    for base in (root, *SOURCES):
        if (base / rel).with_suffix(".py").is_file():
            return (base / rel).with_suffix(".py"), module
        if (base / rel / "__init__.py").is_file():
            return base / rel / "__init__.py", f"{module}.__init__"
    return None


@functools.lru_cache(maxsize=None)
def _definitions(path: Path, module: str) -> tuple[frozenset[str], dict[str, tuple[str, str]]]:
    """A module's own top-level names (def, class, assignment) and what it imported: local name -> (module, name)."""
    own: set[str] = set()
    imported: dict[str, tuple[str, str]] = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            own.add(node.name)
        elif isinstance(node, ast.Assign):
            own.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            own.add(node.target.id)
        elif isinstance(node, ast.Import):
            imported.update({a.asname or a.name.split(".")[0]: (a.name, "") for a in node.names})
        elif isinstance(node, ast.ImportFrom):
            imported.update({a.asname or a.name: (absolute(node, module), a.name) for a in node.names})
    return frozenset(own - set(imported)), imported


def gives(module: str, name: str, root: Path, depth: int = 0) -> bool:
    """Whether decision code may take ``name`` from ``module``: a listed name; for an "any name" module, a name it
    defines itself, an allowed submodule, or a re-export another allowed module gives. Never a name it merely imported,
    such as ``Path``, ``csv`` or a store (S11-P11 review, J1)."""
    if module not in ALLOWED_VELOCITY or depth > 4:
        return False
    names = ALLOWED_VELOCITY[module]
    if names is not None:
        return name in names
    if f"{module}.{name}" in ALLOWED_VELOCITY:
        return True
    found = _source(module, root)
    if found is None:
        return False
    own, imported = _definitions(*found)
    if name in own:
        return True
    source, original = imported.get(name, ("", ""))
    return bool(original) and gives(source, original, root, depth + 1)


def _stdlib(module: str, reads_files: bool) -> bool:
    top = module.split(".")[0]
    return top in ALLOWED_STDLIB or (reads_files and top in FILE_MODULES)


def module_named(node: ast.AST, aliases: dict[str, str], root: Path) -> str | None:
    """The allowed module an expression names: an alias (``strength``), or a module reached through one
    (``registry.strength``), so a chain is checked link by link (S11-P11 review round 2, K2)."""
    if isinstance(node, ast.Name):
        return aliases.get(node.id)
    if isinstance(node, ast.Attribute):
        parent = module_named(node.value, aliases, root)
        if parent is None:
            return None
        if f"{parent}.{node.attr}" in ALLOWED_VELOCITY:
            return f"{parent}.{node.attr}"
        found = _source(parent, root)
        source, original = _definitions(*found)[1].get(node.attr, ("", "")) if found else ("", "")
        target = f"{source}.{original}" if original else source
        return target if target in ALLOWED_VELOCITY else None
    return None


COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef, *COMPREHENSIONS)  # each has its own names
OPENED = (ast.arguments, ast.arg, ast.comprehension)  # they hold a scope's own parts and parts that run outside it
Visible = Iterator[tuple[ast.AST, dict[str, str]]]


def _params(node: ast.AST) -> list[ast.arg]:
    a = node.args  # type: ignore[attr-defined]
    return [x for x in (*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg) if x is not None]


def _stored(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)


def _binds(node: ast.AST) -> set[str]:
    """Every name a node binds in the scope that runs it: a stored or deleted name, a def or class, an import, an
    ``except … as`` name and a match capture (Juno's round 6, R6-2)."""
    if isinstance(node, ast.Name):
        return {node.id} if isinstance(node.ctx, (ast.Store, ast.Del)) else set()
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {node.name}
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return {a.asname or a.name.split(".")[0] for a in node.names}
    if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
        return {node.name} if node.name else set()
    if isinstance(node, ast.MatchMapping):
        return {node.rest} if node.rest else set()
    return set()


def _outer(node: ast.AST) -> list[ast.AST]:
    """The parts of a scope that Python evaluates outside it: decorators, type parameters (PEP 695: they see the
    enclosing names, not the parameters), a class's bases and keywords, defaults, annotations; a comprehension's first
    iterable (Juno's S11-P11 round 3, L2)."""
    if isinstance(node, COMPREHENSIONS):
        return [node.generators[0].iter]
    parts = [*getattr(node, "decorator_list", ()), *getattr(node, "type_params", ())]
    if isinstance(node, ast.ClassDef):
        return parts + [*node.bases, *node.keywords]
    a = node.args  # type: ignore[attr-defined]
    parts += [*a.defaults, *a.kw_defaults, *(x.annotation for x in _params(node)), getattr(node, "returns", None)]
    return [p for p in parts if p is not None]


def _own(node: ast.AST, outer_too: bool) -> Iterator[ast.AST]:
    """The nodes a function or class body runs itself, never a nested scope's body. ``outer_too``: also the ``_outer``
    parts of the scopes nested in it (a method's defaults and decorators run in the class body: R6-2)."""
    todo = list(node.body) if isinstance(node.body, list) else [node.body]  # type: ignore[attr-defined]
    while todo:
        n = todo.pop()
        yield n
        if not isinstance(n, SCOPES):
            todo.extend(ast.iter_child_nodes(n))
        elif outer_too:
            todo.extend(_outer(n))


def _bound(node: ast.AST) -> tuple[set[str], set[str]]:
    """The names a scope binds, which hide a module alias of the same name inside it (K3), and the names that mean the
    module's alias again inside it.

    A comprehension binds its loop names. A function binds its parameters and the names its body stores, less those it
    declares ``global`` or ``nonlocal``; its ``global`` names mean the module's alias. A name stored inside a nested
    scope is that scope's, not this one's (Juno's S11-P11 round 3, L2). Only stored names count, never one read inside
    a target such as ``d[strength]``; names a function binds other ways (a walrus in a comprehension or in a nested
    scope's default, ``except … as``, an import, a nested def's name) are not counted: a missed name keeps the alias
    visible, so the scan flags more, never less.

    A class body is the other way round (Juno's round 6, R6-2). A name it binds in any form (``_binds``), also in a
    nested scope's outer part, less a ``nonlocal`` one, is the class's own, and Python reads it from the class dict,
    then from the module, never from the enclosing function. So each such name, like each ``global`` one, means the
    module's alias again in the body. Here a missed name would hide the alias, so every form counts. The scopes nested
    in the body (a method, a comprehension past its first iterable) see these names too, though Python skips the class
    there: that only flags more."""
    if isinstance(node, COMPREHENSIONS):
        return {n.id for g in node.generators for n in ast.walk(g.target) if _stored(n)}, set()
    is_class = isinstance(node, ast.ClassDef)
    names = set() if is_class else {x.arg for x in _params(node)}
    global_: set[str] = set()
    nonlocal_: set[str] = set()
    for n in _own(node, outer_too=is_class):
        if isinstance(n, ast.Global):
            global_.update(n.names)
        elif isinstance(n, ast.Nonlocal):
            nonlocal_.update(n.names)
        elif is_class:
            names |= _binds(n)
        elif _stored(n):
            names.add(n.id)
    if is_class:
        return set(), global_ | (names - nonlocal_)
    return names - global_ - nonlocal_, global_


def _scoped(node: ast.AST, aliases: dict[str, str], top: dict[str, str] | None = None,
            opened: tuple[dict[str, str], dict[str, str], set[int]] | None = None) -> Visible:
    """Every node with the module aliases visible where Python evaluates it (``top``: the module's own).

    A scope hides the aliases it rebinds from its body (K3), and a ``global`` name, or a name a class body binds (R6-2),
    means the module's alias again; its ``_outer`` parts see the enclosing scope's (Juno's S11-P11 round 3, L2-L3).
    ``opened``: the enclosing aliases, the scope's own and the outer parts' ids, for parameters and ``for`` clauses,
    which hold both kinds of part. One frame per level, as before the fix, so a deep expression does not reach the
    recursion limit sooner."""
    top = aliases if top is None else top
    yield node, aliases
    if opened is not None:
        enclosing, inner, outer = opened
    elif isinstance(node, SCOPES):
        local, global_ = _bound(node)
        enclosing, outer = aliases, {id(p) for p in _outer(node)}
        inner = {k: v for k, v in aliases.items() if k not in local} | {k: top[k] for k in global_ if k in top}
    else:
        enclosing, inner, outer = aliases, aliases, set()
    for child in ast.iter_child_nodes(node):
        if id(child) in outer:
            yield from _scoped(child, enclosing, top)
        elif isinstance(child, OPENED):
            yield from _scoped(child, inner, top, (enclosing, inner, outer))
        else:
            yield from _scoped(child, inner, top)


def _faults(node: ast.AST, module: str, root: Path, reads_files: bool, aliases: dict[str, str]) -> list[str]:
    """What one node of a decision file does that decision code may not."""
    if isinstance(node, ast.Import):
        return [f"imports {a.name}" + (" (plain import: use from … import Name)" if a.name.split(".")[0] in
                                       VELOCITY_TOPS else "") for a in node.names if not _stdlib(a.name, reads_files)
                or a.name.split(".")[0] in VELOCITY_TOPS]
    if isinstance(node, ast.ImportFrom):
        source = absolute(node, module)
        out = []
        for a in node.names:
            if a.name == "*":
                out.append(f"imports * from {source}")
            elif a.name in FORBIDDEN_NAMES:
                out.append(f"imports {source}.{a.name}")
            elif not (gives(source, a.name, root) if source.split(".")[0] in VELOCITY_TOPS
                      else _stdlib(source, reads_files)):
                out.append(f"imports {source}.{a.name}")
        return out
    if isinstance(node, ast.Attribute):
        parent = module_named(node.value, aliases, root)
        # a module attribute written or deleted in any target form: an assignment, a tuple or starred one, a for, with
        # or comprehension target (Juno's round 6, R6-1: approval.SIM_MODES, which verify() reads)
        written = parent is not None and isinstance(node.ctx, (ast.Store, ast.Del))
        out = [f"assigns to {ast.unparse(node)}"] if written else []
        dunder = node.attr.startswith("__") and node.attr.endswith("__")
        set_attr = node.attr == "__setattr__" and isinstance(node.value, ast.Name) and node.value.id == "object"
        file_ref = node.attr in FILE_CALLS - {"open"} and not reads_files  # a method reference reads too (K2)
        if node.attr in FORBIDDEN_ATTRS | INTROSPECTION or file_ref \
                or (dunder and node.attr not in ALLOWED_DUNDERS and not set_attr):
            out.append(f"reads .{node.attr}")
        elif parent is not None and not gives(parent, node.attr, root):
            out.append(f"reaches {ast.unparse(node)}, which is not {parent}'s own")
        return out
    if isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES and not (reads_files and node.id == "open"):
        return [f"uses {node.id}"]
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in FORBIDDEN_ATTRS:
        return [f"names {node.value!r}"]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in FILE_CALLS \
            and not reads_files:
        return [f"calls .{node.func.attr}()"]
    return []


def scan_decision_code(root: Path) -> list[str]:
    """Everything decision code under ``root`` may not do (ARCHITECTURE §4.4)."""
    bad = []
    for folder in DECISION_CODE:
        for path in sorted((root / folder).rglob("*.py")) if (root / folder).exists() else []:
            where = path.relative_to(root)
            module = module_of(path, root)
            tree = ast.parse(path.read_text(encoding="utf-8"))
            aliases = {a.asname or a.name: f"{absolute(n, module)}.{a.name}" for n in ast.walk(tree)
                       if isinstance(n, ast.ImportFrom) for a in n.names
                       if f"{absolute(n, module)}.{a.name}" in ALLOWED_VELOCITY}  # names bound to allowed modules
            reads_files = where.as_posix() in FILE_READERS
            for node, visible in _scoped(tree, aliases):
                bad += [f"{where}:{getattr(node, 'lineno', 0)} {why}"
                        for why in _faults(node, module, root, reads_files, visible)]
    return bad


REVIEW_KIND = "risk_review"
RECORD_MODULE = "velocity.risk.record"
RECORD_WRITERS = ("review_record", "KIND")  # review_line, the engine loop's in-memory journal line, stays open


def _readings(tree: ast.AST) -> set[int]:
    """The nodes a module only reads a record kind or schema with: a comparison's operands, a dict key, an index, an
    argument of ``records()``."""
    reading: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            reading.update(id(n) for n in (node.left, *node.comparators))
        elif isinstance(node, ast.Dict):
            reading.update(id(k) for k in node.keys if k is not None)
        elif isinstance(node, ast.Subscript):
            reading.add(id(node.slice))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "records":
            reading.update(id(a) for a in node.args)
            reading.update(id(k.value) for k in node.keywords)
    return reading


def _review_writes(tree: ast.AST) -> list[tuple[int, str]]:
    """Where a module builds or writes a ``risk_review`` record (S12-P02, ADR-016 rule 3). The kind may be compared,
    used as a dict key or index (the ledger's own rules), or passed to ``records()`` to read; any other use of the
    exact string (a call argument, a keyword, a dict value, an assignment) counts as a write."""
    reading = _readings(tree)
    return [(node.lineno, f"writes a {REVIEW_KIND} record") for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and node.value == REVIEW_KIND and id(node) not in reading]


JOURNAL_FILE = Path("velocity", "engine", "journal.py")
JOURNAL_MODULE = "velocity.engine.journal"
# the journal's record and line builders: only the journal calls them. decision_line, the in-memory line, is used by
# the journal and tests only, so outside them it is a builder too (Juno's S13-P03 review, P2-1)
JOURNAL_BUILDERS = ("decision_record", "cancel_record", "decision_line")
JOURNAL_KINDS = ("decision", "halt_cancel")
JOURNAL_SCHEMAS = ("velocity.decision.v1", "velocity.halt_cancel.v1")
JOURNAL_KIND_NAMES = ("KIND", "CANCEL_KIND")  # the journal's kind constants: a record appended under one is built
JOURNAL_SCHEMA_NAMES = ("SCHEMA", "CANCEL_SCHEMA")  # read only where the journal's literals may be (_journal_reads)
LOG_RECEIVERS = {"log", "logger", "logging", "_log", "_logger", "_LOG", "LOG"}
LOG_METHODS = {"debug", "info", "warning", "error", "exception", "critical", "log"}
# Reads the strict rule cannot tell from a write, each named by its file and the statement that holds the literal
# (the first line of its ast.unparse: a compound statement's header), so a moved line keeps its place, and neither a
# new use of the text nor the same expression in another statement is covered (Juno's S13-P03 review, P2-1; round 2,
# R2-P3-1: keyed on the expression, ``ledger.append(plain.get('kind', 'decision'), r)`` passed in outcomes.py)
JOURNAL_LITERAL_READS = {
    # a decision record's kind, when it has none
    ("velocity/engine/outcomes.py",
     "if plain.get('kind', 'decision') != 'decision' or plain.get('schema') != DECISION_SCHEMA:"),
    ("velocity/ledger/outcome.py", "CENSORED_KEYS = ('reason', 'detail', 'last_bar_session', 'decision')"),
    ("velocity/ledger/outcome.py", "RETURNS = ('decision', 'buy_next_open', 'hold_to_horizon')"),  # a path's names
    ("velocity/ledger/outcome.py", "HELD_RETURNS = ('decision', 'sell_next_open', 'hold_to_horizon')"),
    ("velocity/ledger/outcome.py", "for name in ('decision', 'hold_to_horizon'):"),  # the paths priced as the control
}


def _message(arg: ast.AST) -> Iterator[ast.AST]:
    """The nodes of a message: ``arg`` itself when it is a constant or an f-string, with the f-string's parts, but
    never a call inside it or anything in that call (Juno's S13-P03 review round 2, R2-P3-1:
    ``_LOG.info('%s', ledger.append('decision', r))`` and ``raise RuntimeError(ledger.append('decision', r))`` are
    writes). Any other argument (a call, a tuple, a name) is no message."""
    if not isinstance(arg, (ast.Constant, ast.JoinedStr)):
        return
    todo = [arg]
    while todo:
        node = todo.pop()
        if isinstance(node, ast.Call):
            continue
        yield node
        todo.extend(ast.iter_child_nodes(node))


def _messages(call: ast.AST) -> Iterator[ast.AST]:
    """The message nodes of a logging call's or a raised exception's arguments (``_message``)."""
    if isinstance(call, ast.Call):
        for arg in (*call.args, *(k.value for k in call.keywords)):
            yield from _message(arg)
    else:
        yield from _message(call)  # ``raise "text"``: no exception, but no write either


def _journal_reads(tree: ast.AST) -> set[int]:
    """The nodes where a journal kind or schema is only read (Juno's S13-P03 review, P2-1): ``_readings``' places (a
    comparison's operands, a dict key, an index, a ``records()`` argument), an element of a tuple, list or set a
    comparison tests membership in, the first argument of ``get`` (never its default), and the message of a
    ``raise`` or of a logging call: an argument that is a constant or an f-string, never a call nested in one (round
    2, R2-P3-1; ``_message``). An f-string elsewhere is no read: ``f"decision"`` is the text."""
    reading = _readings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            reading.update(id(e) for side in (node.left, *node.comparators)
                           if isinstance(side, (ast.Tuple, ast.List, ast.Set)) for e in side.elts)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "get" and node.args:
                reading.add(id(node.args[0]))
            elif node.func.attr in LOG_METHODS and isinstance(node.func.value, ast.Name) \
                    and node.func.value.id in LOG_RECEIVERS:
                reading.update(id(n) for n in _messages(node))
        elif isinstance(node, ast.Raise) and node.exc is not None:
            reading.update(id(n) for n in _messages(node.exc))
    return reading


def _statement(node: ast.AST, parents: dict[int, ast.AST]) -> str:
    """The first line of the statement that holds ``node`` (``ast.unparse``): a simple statement whole, a compound
    statement's header (``if …:``, ``for … in …:``). What ``JOURNAL_LITERAL_READS`` is keyed on (R2-P3-1)."""
    holder: ast.AST | None = node
    while holder is not None and not isinstance(holder, ast.stmt):
        holder = parents.get(id(holder))
    return ast.unparse(holder).split("\n", 1)[0] if holder is not None else ""


def _literal_use(node: ast.Constant, parents: dict[int, ast.AST]) -> tuple[ast.AST | None, str]:
    """The expression holding a journal literal outside a read (an f-string's parts skipped), and how the scan names
    the use: an append of a record, a ``kind`` given to a dict or a call, a name bound to it, or the schema."""
    child, parent = node, parents.get(id(node))
    while isinstance(parent, (ast.JoinedStr, ast.FormattedValue)):
        child, parent = parent, parents.get(id(parent))
    value = node.value
    if value in JOURNAL_SCHEMAS:
        return parent, f"writes the schema {value!r}"
    call = parents.get(id(parent)) if isinstance(parent, ast.keyword) else parent
    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "append" \
            and len(call.args) + len(call.keywords) >= 2:
        return parent, "appends a journal record"
    if isinstance(parent, ast.keyword) and parent.arg == "kind" or isinstance(parent, ast.Dict) and any(
            v is child and isinstance(k, ast.Constant) and k.value == "kind" for k, v in zip(parent.keys, parent.values)):
        return parent, f"builds a {value} line"
    if isinstance(parent, (ast.Assign, ast.AnnAssign, ast.NamedExpr, ast.arguments)):
        return parent, f"binds the {value} kind"
    return parent, f"uses the {value} kind outside a read"


def scan_decision_records(root: Path) -> list[str]:
    """Outside ``velocity/engine/journal.py`` (velocity/, scripts/, dashboard/), nothing builds or writes a decision
    record or a halt_cancel record, so the decision writer and the journal can never drift apart (S13-P03; Juno's
    S11-P09 review, J7, and round 2, K3): nothing imports or reaches a journal builder (``decision_record``,
    ``cancel_record``, ``decision_line``) by name, alias, relative import, attribute or string, nor the journal's kind
    constants. The kind and schema texts (``decision``, ``velocity.decision.v1``), and a name bound to the journal's
    schema constant, appear only where they are read (``_journal_reads``: a comparison, a dict key, an index, a
    ``records`` argument, ``get``'s key, a membership test, the message of a ``raise`` or a log call, never a call
    nested in it); any other use is a write: a call's argument or keyword, a dict value, a default, an f-string, a
    bound name (Juno's S13-P03 review, P2-1; round 2, R2-P3-1). The reads that rule cannot tell from a write are
    allow-listed by file and statement (``JOURNAL_LITERAL_READS``).
    Calling the writer (``DecisionWriter``) is the journal's own building, so it passes. A lint against the plain
    forms, as ``scan_approvals``, not a sandbox: a computed text or name (``"deci" + "sion"``) gets past it, and
    review catches that."""
    offenders = []
    files = [p for folder in ("velocity", "scripts", "dashboard") for p in sorted((root / folder).rglob("*.py"))
             if (root / folder).exists()]
    for path in files:
        where = path.relative_to(root)
        if where == JOURNAL_FILE:
            continue
        module = module_of(path, root)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        journals: set[str] = set()  # names bound to the journal module
        schemas: set[str] = set()  # names bound to the journal's schema constants
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                source = absolute(node, module)
                for a in node.names:
                    kind = source == JOURNAL_MODULE and a.name in (*JOURNAL_KIND_NAMES, "*")
                    if a.name in JOURNAL_BUILDERS or kind:
                        offenders.append(f"{where}:{node.lineno} imports {a.name}")
                    if source == JOURNAL_MODULE and a.name in JOURNAL_SCHEMA_NAMES:
                        schemas.add(a.asname or a.name)
                    if f"{source}.{a.name}" == JOURNAL_MODULE:
                        journals.add(a.asname or a.name)
            elif isinstance(node, ast.Import):
                journals.update(a.asname for a in node.names if a.name == JOURNAL_MODULE and a.asname)
        reading = _journal_reads(tree)
        parents = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        for node in ast.walk(tree):
            constant = isinstance(node, ast.Attribute) and node.attr in (*JOURNAL_KIND_NAMES, *JOURNAL_SCHEMA_NAMES) \
                and (isinstance(node.value, ast.Name) and node.value.id in journals  # an alias, or the plain import
                     or ast.unparse(node.value) == JOURNAL_MODULE)
            if isinstance(node, ast.Attribute) and (node.attr in JOURNAL_BUILDERS or constant and (
                    node.attr in JOURNAL_KIND_NAMES or id(node) not in reading)):
                offenders.append(f"{where}:{node.lineno} reaches .{node.attr}")
            elif isinstance(node, ast.Constant) and node.value in JOURNAL_BUILDERS:
                offenders.append(f"{where}:{node.lineno} names {node.value!r}")
            elif isinstance(node, ast.Constant) and node.value in (*JOURNAL_KINDS, *JOURNAL_SCHEMAS) \
                    and id(node) not in reading:
                holder, why = _literal_use(node, parents)
                if holder is None or (where.as_posix(), _statement(holder, parents)) not in JOURNAL_LITERAL_READS:
                    offenders.append(f"{where}:{node.lineno} {why}")
            elif isinstance(node, ast.Name) and node.id in schemas and isinstance(node.ctx, ast.Load) \
                    and id(node) not in reading:
                offenders.append(f"{where}:{node.lineno} writes the journal's schema ({node.id})")
    return offenders


def _private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


@functools.lru_cache(maxsize=None)
def risk_privates(root: Path = ROOT) -> frozenset[str]:
    """The private names of velocity/risk, in the repo and in ``root``: module-level definitions, and each class's
    methods, class attributes and ``self.`` attributes (``Risk._size``, ``Risk._new_id``, ``Risk._ledger``, …).
    Reached from outside velocity/risk on anything but ``self`` or ``cls``, or named in a string (``getattr``),
    each is a side door past ``review()`` (Juno's S12-P02 review, N1: a private call issued an approval that passed
    ``verify()`` with no ledger record). A same-named private of another object is flagged too: rename it."""
    names: set[str] = set()
    paths = {p for base in {ROOT, root} for p in (base / "velocity" / "risk").rglob("*.py")}
    for path in sorted(paths):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
            elif isinstance(node, ast.Assign):
                names.update(t.id for t in node.targets if isinstance(t, ast.Name))
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names.add(node.target.id)
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self":
                names.add(node.attr)
    return frozenset(n for n in names if _private(n))  # a private-named local is included too: harmless


def scan_approvals(root: Path) -> list[str]:
    """Outside the velocity/risk folder (velocity/, scripts/, dashboard/), nothing imports or reaches issue or the
    issuing internals, by name, alias, relative import, attribute, string, getattr or vars, nothing builds or
    subclasses Approval, nothing reaches a risk class's private member on another object (N1), and nothing builds or
    writes a risk_review record (ADR-016; round 2 N5; S11-P11 review J2; S12-P02)."""
    privates = risk_privates(root)
    offenders = []
    files = [p for folder in ("velocity", "scripts", "dashboard") for p in sorted((root / folder).rglob("*.py"))
             if (root / folder).exists()]
    for path in files:
        where = path.relative_to(root)
        if where.parts[:2] == ("velocity", "risk"):
            continue
        module = module_of(path, root)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        aliases = {"issue", "Approval"}
        records: set[str] = set()  # names bound to the velocity.risk.record module
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and absolute(node, module).startswith("velocity.risk"):
                source = absolute(node, module)
                for a in node.names:
                    if a.name in ("issue", "new_approval_id", "*") or a.name.startswith("_") or (
                            source == RECORD_MODULE and a.name in RECORD_WRITERS):
                        offenders.append(f"{where}:{node.lineno} imports {a.name}")
                    if a.name in ("issue", "Approval") and a.asname:
                        aliases.add(a.asname)
                    if f"{source}.{a.name}" == RECORD_MODULE:
                        records.add(a.asname or a.name)
            elif isinstance(node, ast.Import):
                records.update(a.asname for a in node.names if a.name == RECORD_MODULE and a.asname)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else ""
                if name in aliases:
                    offenders.append(f"{where}:{node.lineno} calls {name}")
            elif isinstance(node, ast.Attribute) and node.attr in ("issue", "_ISSUING", "_ISSUED", "new_approval_id",
                                                                     "_SERIAL"):
                offenders.append(f"{where}:{node.lineno} reaches .{node.attr}")
            elif isinstance(node, ast.Constant) and node.value in ("issue", "_ISSUING", "_ISSUED", "new_approval_id",
                                                                   "_SERIAL"):
                offenders.append(f"{where}:{node.lineno} names {node.value!r}")
            elif isinstance(node, ast.ClassDef) and any(
                    (b.id if isinstance(b, ast.Name) else b.attr if isinstance(b, ast.Attribute) else "") in (
                        "Approval", "Risk") for b in node.bases):
                offenders.append(f"{where}:{node.lineno} subclasses Approval or Risk")
            elif isinstance(node, ast.Name) and node.id in ("_ISSUING", "_ISSUED", "_SERIAL"):
                offenders.append(f"{where}:{node.lineno} touches {node.id}")
            if isinstance(node, ast.Attribute) and (node.attr == "review_record" or (
                    node.attr in RECORD_WRITERS and isinstance(node.value, ast.Name) and node.value.id in records)):
                offenders.append(f"{where}:{node.lineno} reaches .{node.attr}")
            if isinstance(node, ast.Attribute) and node.attr in privates and not (
                    isinstance(node.value, ast.Name) and node.value.id in ("self", "cls")):
                offenders.append(f"{where}:{node.lineno} reaches risk's private .{node.attr}")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in privates:
                offenders.append(f"{where}:{node.lineno} names risk's private {node.value!r}")
        offenders += [f"{where}:{line} {why}" for line, why in _review_writes(tree)]
    return offenders
