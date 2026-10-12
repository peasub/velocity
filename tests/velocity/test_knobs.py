"""The knob registry (ADR-002) and the code agree, and the budget holds."""

from __future__ import annotations

import importlib
import tomllib
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = tomllib.loads((ROOT / "config" / "knobs.toml").read_text(encoding="utf-8"))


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
    assert len(knobs) <= REGISTRY["budget"]
    for name, knob in knobs.items():
        assert knob["owner"] in {"OPERATOR", "RISK", "RESEARCH"}, name
        assert knob["status"] in {"PROPOSED", "ACCEPTED"}, name
        assert all(knob.get(k) for k in ("section", "unit", "evidence", "code", "review")), name


def test_the_study_panel_and_the_engine_share_one_liquidity_floor_and_fee_holiday() -> None:
    from velocity.data import universe
    from velocity.engine import costs
    from velocity.studies import panel
    src = (ROOT / "velocity" / "studies" / "panel.py").read_text(encoding="utf-8")
    assert "5_000_000" not in src and ">= 5)" not in src
    assert panel.TAF_HOLIDAY[0].date() == costs.TAF_HOLIDAY[0] and panel.TAF_HOLIDAY[1].date() == costs.TAF_HOLIDAY[1]
    assert universe.MIN_PRICE == Decimal("5")
