"""The hash-pinned requirement files agree (ADR-015; Juno's S13-P04 review, R2-6).

- ``requirements/ibkr.txt`` pins every package ib_async 2.1.0 pulls in, numpy (aeventkit's) included, so
  ``pip install --require-hashes -r requirements/ibkr.txt`` works on its own, not only after ``data.txt``.
- A package both files pin has one version and one set of hashes (every published file of it): CI installs both
  into one environment, where two pins of one package would fight, and a hash missing from one file would fail that
  file's install on a platform whose wheel it lacks.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# ib_async 2.1.0's dependency tree, read in its wheels' metadata (Requires-Dist), 2026-11-15
IB_ASYNC_TREE = {"ib_async", "aeventkit", "nest_asyncio", "tzdata", "numpy"}


def pins(name: str) -> dict[str, tuple[str, frozenset[str]]]:
    """Each package's pinned version and hashes in ``requirements/<name>``."""
    text = (ROOT / "requirements" / name).read_text(encoding="utf-8")
    out: dict[str, tuple[str, frozenset[str]]] = {}
    for block in re.split(r"\n(?=[A-Za-z])", re.sub(r"(?m)^#.*\n", "", text)):
        head = re.match(r"([A-Za-z0-9_.-]+)==(\S+)", block.strip())
        if head:
            hashes = frozenset(re.findall(r"--hash=sha256:([0-9a-f]{64})", block))
            out[head.group(1).lower().replace("-", "_")] = (head.group(2), hashes)
    return out


def test_ibkr_txt_pins_ib_async_s_whole_tree_by_hash() -> None:
    ibkr = pins("ibkr.txt")
    assert set(ibkr) == IB_ASYNC_TREE
    assert all(hashes for _, hashes in ibkr.values())


def test_the_pins_both_files_share_agree() -> None:
    ibkr, data = pins("ibkr.txt"), pins("data.txt")
    shared = set(ibkr) & set(data)
    assert {"numpy", "tzdata"} <= shared
    for name in shared:
        assert ibkr[name][0] == data[name][0], name
        assert ibkr[name][1] == data[name][1], name


def test_the_parser_reads_a_multi_hash_pin() -> None:
    """Not vacuous: numpy's block in data.txt carries one hash per published file."""
    version, hashes = pins("data.txt")["numpy"]
    assert re.fullmatch(r"\d+(\.\d+)+", version) and len(hashes) > 10


def test_ui_txt_pins_the_dashboard_by_hash_and_agrees_with_data_txt() -> None:
    """S15-P01: streamlit and altair, with every dependency, are pinned by hash; shared pins match data.txt."""
    ui, data = pins("ui.txt"), pins("data.txt")
    assert {"streamlit", "altair"} <= set(ui)
    assert all(hashes for _, hashes in ui.values())
    shared = set(ui) & set(data)
    assert {"numpy", "pandas"} <= shared
    for name in shared:
        assert ui[name][0] == data[name][0], name
        assert ui[name][1] & data[name][1], name  # at least one wheel hash in common


def test_no_trading_module_imports_the_dashboard_libraries() -> None:
    """ADR-015 rule 4: nothing under velocity/ imports streamlit or altair."""
    bad = re.compile(r"^\s*(?:import|from)\s+(?:streamlit|altair)\b", re.M)
    hits = [str(p.relative_to(ROOT)) for p in (ROOT / "velocity").rglob("*.py")
            if bad.search(p.read_text(encoding="utf-8"))]
    assert hits == []
    planted = "import os\nfrom streamlit import write\n"
    assert bad.search(planted) and bad.search("  import altair as alt")  # not vacuous
