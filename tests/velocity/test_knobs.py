"""The knob registry (ADR-002) and the code agree, and the budget holds."""

from __future__ import annotations

import importlib
import re
import tomllib
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = tomllib.loads((ROOT / "config" / "knobs.toml").read_text(encoding="utf-8"))
BUDGET = 25  # ADR-002: at most 25 knobs before S19. Held here, not read from the file it limits; raise it only by review.
DECISION_ID = re.compile(r"\b(D\d+|ADR-\d{3}|VH-\d+|S\d{2}-P\d{2}|[A-Z]{2}-\d+)\b")
KNOB_COMMENT = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*[:=].*#.*\bknob\b")


def code_value(ref: str) -> object:
    module, _, attr = ref.partition(":")
    obj: object = importlib.import_module(module)
    for part in attr.split("."):
        obj = getattr(obj, part)
    return obj


def test_every_knob_matches_its_code_constant() -> None:
    for name, knob in REGISTRY["knobs"].items():
        assert Decimal(str(code_value(knob["code"]))) == Decimal(str(knob["value"])), name


def test_every_knob_is_fully_described_and_within_budget() -> None:
    knobs = REGISTRY["knobs"]
    assert len(knobs) <= BUDGET
    assert REGISTRY.get("budget", BUDGET) <= BUDGET, "the file may not grant itself a larger budget"
    for name, knob in knobs.items():
        assert knob["owner"] in {"OPERATOR", "RISK", "RESEARCH"}, name
        assert knob["status"] in {"PROPOSED", "ACCEPTED"}, name
        assert all(str(knob.get(k, "")).strip() for k in ("section", "unit", "evidence", "code", "review")), name


def test_evidence_is_never_none_and_accepted_knobs_cite_a_study_or_decision() -> None:
    for name, knob in REGISTRY["knobs"].items():
        evidence = knob["evidence"].strip()
        assert not evidence.lower().startswith("none"), f"{name}: write 'UNVERIFIED: <reason>' instead of 'none'"
        if evidence.startswith("UNVERIFIED"):
            assert re.fullmatch(r"UNVERIFIED: \S.*", evidence), f"{name}: 'UNVERIFIED: <reason>'"
        if knob["status"] == "ACCEPTED":
            assert not evidence.startswith("UNVERIFIED") and DECISION_ID.search(evidence), name


def test_every_knob_comment_in_the_code_has_a_registry_entry() -> None:
    registered = {(k["code"].partition(":")[0], k["code"].rpartition(".")[2].rpartition(":")[2])
                  for k in REGISTRY["knobs"].values()}
    found = set()
    for path in (ROOT / "velocity").rglob("*.py"):
        module = ".".join(path.relative_to(ROOT).with_suffix("").parts)
        for line in path.read_text(encoding="utf-8").splitlines():
            if m := KNOB_COMMENT.match(line):
                found.add((module, m.group(1)))
    assert found, "the scan found no knob comments: the pattern is broken"
    assert found <= registered, sorted(found - registered)


def test_the_study_panel_and_the_engine_share_one_liquidity_floor_and_fee_holiday() -> None:
    from velocity.data import universe
    from velocity.engine import costs
    from velocity.studies import panel
    src = (ROOT / "velocity" / "studies" / "panel.py").read_text(encoding="utf-8")
    assert "5_000_000" not in src and ">= 5)" not in src
    assert panel.TAF_HOLIDAY[0].date() == costs.TAF_HOLIDAY[0] and panel.TAF_HOLIDAY[1].date() == costs.TAF_HOLIDAY[1]
    assert universe.MIN_PRICE == Decimal("5")
