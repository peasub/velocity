"""IBKR clients stay in velocity.broker and the read-only research scripts (S13-P04 acceptance 2; ADR-014 rule 3 and
its consequences, ADR-015 rules 2-3, ADR-016: the broker adapter is the only order path).

Scans every Python file in ``velocity/``, ``scripts/``, ``dashboard/`` and ``resources/`` (tests excluded: they hold
the fakes):
1. an IBKR client library (``ib_async``, ``ibapi``, ``ib_insync``) is imported, statically or by name, only by
   ``velocity/broker/ibkr.py`` and the read-only research scripts;
2. ``ibkr.py`` imports it inside a function only (the lazy import), so importing the broker package loads no client;
3. only ``ibkr.py`` reaches an order method (``placeOrder``, ``cancelOrder``, ``reqGlobalCancel``), as an attribute or
   a string;
4. only ``ibkr.py`` (which defines it) and ``wiring.py`` (which builds it) name ``IbkrWriter``;
5. every research script that imports a client connects with ``readonly=True`` (an agent reaches IBKR read-only).

It is a lint against mistakes, like ``seam_scan.py``; a deliberately computed name gets past it, and review catches
that.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLIENTS = {"ib_async", "ibapi", "ib_insync"}
ORDER_METHODS = {"placeOrder", "cancelOrder", "reqGlobalCancel"}
ADAPTER = "velocity/broker/ibkr.py"
WIRING = "velocity/broker/wiring.py"
READ_ONLY_SCRIPTS = frozenset({"scripts/ibkr_check.py", "scripts/load_history.py", "scripts/build_broad_universe.py",
                               "scripts/resolve_universe.py", "scripts/sector_map.py"})


def sources() -> list[tuple[str, ast.AST]]:
    out = []
    for top in ("velocity", "scripts", "dashboard", "resources"):
        for path in sorted((ROOT / top).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if "/tests/" in f"/{rel}" or "__pycache__" in rel:
                continue
            out.append((rel, ast.parse(path.read_text(encoding="utf-8"))))
    return out


def client_imports(tree: ast.AST) -> list[tuple[str, ast.AST]]:
    found: list[tuple[str, ast.AST]] = []
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names = [node.module or ""]
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if called in ("import_module", "__import__") and isinstance(node.args[0].value, str):
                names = [node.args[0].value]
        found += [(n, node) for n in names if n.split(".")[0] in CLIENTS]
    return found


def test_ibkr_clients_are_imported_only_by_the_adapter_and_the_read_only_scripts() -> None:
    offenders = sorted({rel for rel, tree in sources() if client_imports(tree)} - READ_ONLY_SCRIPTS - {ADAPTER})
    assert offenders == []
    importers = {rel for rel, tree in sources() if client_imports(tree)}
    assert ADAPTER in importers and importers - {ADAPTER} <= READ_ONLY_SCRIPTS  # the lists are not stale


def test_the_adapter_imports_ib_async_lazily() -> None:
    tree = ast.parse((ROOT / ADAPTER).read_text(encoding="utf-8"))
    top_level = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    assert not [n for n in top_level if client_imports(ast.Module(body=[n], type_ignores=[]))]
    inside = [node for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef)
              for node in ast.walk(fn) if isinstance(node, ast.Import)]
    assert [a.name for n in inside for a in n.names] == ["ib_async"]  # one import, in _api()


def test_importing_the_broker_package_loads_no_ibkr_client() -> None:
    code = ("import sys, velocity.broker, velocity.broker.types, velocity.broker.reader, velocity.broker.writer, "
            "velocity.broker.fake, velocity.broker.ibkr, velocity.broker.wiring, velocity.broker.flex, "
            "velocity.broker.contracts; "
            "bad = sorted(m for m in sys.modules if m.split('.')[0] in ('ib_async', 'ibapi', 'ib_insync')); "
            "print(bad); sys.exit(1 if bad else 0)")
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


def order_methods(tree: ast.AST) -> set[str]:
    """The order methods ``tree`` names, as an attribute, a name or a string."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in ORDER_METHODS:
            found.add(node.attr)
        elif isinstance(node, ast.Constant) and node.value in ORDER_METHODS:
            found.add(node.value)
        elif isinstance(node, ast.Name) and node.id in ORDER_METHODS:
            found.add(node.id)
    return found


def names_the_writer(tree: ast.AST) -> bool:
    return any(isinstance(node, ast.Name) and node.id == "IbkrWriter"
               or isinstance(node, ast.Attribute) and node.attr == "IbkrWriter"
               or isinstance(node, ast.alias) and node.name == "IbkrWriter"
               or isinstance(node, ast.Constant) and node.value == "IbkrWriter" for node in ast.walk(tree))


def test_only_the_adapter_reaches_an_order_method() -> None:
    offenders = sorted(f"{rel}: {', '.join(sorted(found))}" for rel, tree in sources()
                       if rel != ADAPTER and (found := order_methods(tree)))
    assert offenders == []


def test_only_the_wiring_builds_an_ibkr_writer() -> None:
    offenders = sorted(rel for rel, tree in sources() if rel not in (ADAPTER, WIRING) and names_the_writer(tree))
    assert offenders == []


def test_research_scripts_connect_read_only() -> None:
    for rel, tree in sources():
        if rel not in READ_ONLY_SCRIPTS:
            continue
        connects = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr in ("connect", "connectAsync")]
        assert connects, f"{rel} imports an IBKR client but never connects: drop it from READ_ONLY_SCRIPTS"
        for call in connects:
            flags = [k.value for k in call.keywords if k.arg == "readonly"]
            assert len(flags) == 1 and isinstance(flags[0], ast.Constant) and flags[0].value is True, (
                f"{rel}:{call.lineno} connects without readonly=True")


def test_the_scan_sees_a_planted_offender() -> None:
    """The scans are not vacuous: planted code is flagged by each rule, through the functions the scans use. The
    order methods are written out here, so dropping one from ``ORDER_METHODS`` fails (Juno's review, P3-1 I1)."""
    planted = ast.parse("import importlib\nfrom ib_async import IB\nm = importlib.import_module('ibapi.client')\n"
                        "ib.placeOrder(c, o)\nw = IbkrWriter(ib, 21)\ngetattr(ib, 'cancelOrder')\n"
                        "ib.reqGlobalCancel()\n")
    assert [n for n, _ in client_imports(planted)] == ["ib_async", "ibapi.client"]
    assert order_methods(planted) == {"placeOrder", "cancelOrder", "reqGlobalCancel"}
    for one in ("x.placeOrder", "'cancelOrder'", "reqGlobalCancel"):
        assert order_methods(ast.parse(one)), one
    assert names_the_writer(planted) and not names_the_writer(ast.parse("w = IbkrReader(ib)"))
    assert names_the_writer(ast.parse("from velocity.broker.ibkr import IbkrWriter as W"))
