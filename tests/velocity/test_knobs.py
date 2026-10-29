"""The knob registry (ADR-002) and the code agree, and the budget holds.

Most knobs equal a code constant (``code``). The $300 test's per-trade limits (the D18 split, S12-P02) are RISK knobs
bound by a code ceiling instead (``ceiling``): each may only tighten it, and the LIVE mode files carry its value."""

from __future__ import annotations

import importlib
import re
import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Mapping

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = tomllib.loads((ROOT / "config" / "knobs.toml").read_text(encoding="utf-8"))
CODE_KNOBS = {name: knob for name, knob in REGISTRY["knobs"].items() if "ceiling" not in knob}
BUDGET = 25  # ADR-002: at most 25 knobs before S19. Held here, not read from the file it limits; raise it only by review.
DECISION_ID = re.compile(r"\b(D\d+|ADR-\d{3}|VH-\d+|S\d{2}-P\d{2}|[A-Z]{2}-\d+)\b")
KNOB_COMMENT = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*[:=].*#.*\bknob\b")


def code_value(ref: str) -> object:
    module, _, attr = ref.partition(":")
    obj: object = importlib.import_module(module)
    for part in attr.split("."):
        obj = obj[part] if isinstance(obj, Mapping) else getattr(obj, part)
    return obj


def test_every_knob_matches_its_code_constant() -> None:
    for name, knob in CODE_KNOBS.items():
        assert Decimal(str(code_value(knob["code"]))) == Decimal(str(knob["value"])), name


def test_every_knob_is_fully_described_and_within_budget() -> None:
    knobs = REGISTRY["knobs"]
    assert len(knobs) <= BUDGET
    assert REGISTRY.get("budget", BUDGET) <= BUDGET, "the file may not grant itself a larger budget"
    for name, knob in knobs.items():
        assert knob["owner"] in {"OPERATOR", "RISK", "RESEARCH"}, name
        assert knob["status"] in {"PROPOSED", "ACCEPTED"}, name
        assert all(str(knob.get(k, "")).strip() for k in ("section", "unit", "evidence", "review")), name
        assert ("code" in knob) != ("ceiling" in knob), f"{name}: a code constant or a code ceiling, not both"
        if "ceiling" in knob:
            assert knob["owner"] == "RISK" and str(knob.get("rollback", "")).strip(), name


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
                  for k in CODE_KNOBS.values()}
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


def test_the_team_s_live_limits_only_tighten_the_d18_ceiling_and_match_the_live_files() -> None:
    """The D18 split (S12-P02; the operator, 2026-10-12: "it needs to be dynamic"): one RISK knob per limit Claude set
    as delegated, the total halt included (Juno's S12-P02 review, S3), each at or under its code ceiling, and the
    committed LIVE and LIVE_READ_ONLY files carry exactly its value, so a live number never changes without its
    record (owner, evidence, rollback). The $300 total, the operator's own number, is never a knob."""
    from velocity.config.loader import LIVE_RISK_KNOBS
    from velocity.risk.ceiling import D18, D18_OPERATOR, D18_TEAM
    assert D18_TEAM.isdisjoint(D18_OPERATOR) and D18_TEAM | D18_OPERATOR | {"max_position_pct"} == set(D18)
    assert {name for _, name in LIVE_RISK_KNOBS} == D18_TEAM and D18_OPERATOR == {"total_capital_usd"}
    assert "total_halt_usd" in D18_TEAM  # team-set under D18, not the operator's number (Juno's S12-P02 review, S3)
    ceilings = {name: knob for name, knob in REGISTRY["knobs"].items() if "ceiling" in knob}
    assert set(ceilings) == set(LIVE_RISK_KNOBS.values())
    files = {m: tomllib.loads((ROOT / "config" / f"{m}.toml").read_text(encoding="utf-8")) for m in ("live", "live_read_only")}
    for (section, name), knob_name in LIVE_RISK_KNOBS.items():
        knob = ceilings[knob_name]
        assert knob["section"] == section and knob["ceiling"] == f"velocity.risk.ceiling:D18.{name}", knob_name
        value = Decimal(str(knob["value"]))
        assert 0 < value <= Decimal(str(code_value(knob["ceiling"]))) == Decimal(str(D18[name])), knob_name
        for mode, data in files.items():
            assert Decimal(str(data[section][name])) == value, (mode, knob_name)
