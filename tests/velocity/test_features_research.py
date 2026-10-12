"""Research fields as features (S09-P05): invisible before the run's known time, explicit when missing."""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal as D
from pathlib import Path

from test_botdata import airo
from velocity.features.research import research_features
from velocity.research.provider import FileResearchProvider

UTC = dt.timezone.utc
NAME = "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z.json"
UPLOADED = dt.datetime(2026, 10, 8, 1, 28, 29, tzinfo=UTC)


def provider(tmp_path: Path, change=None) -> FileResearchProvider:
    data = airo()
    if change:
        change(data)
    (tmp_path / NAME).write_text(json.dumps(data), encoding="utf-8")
    return FileResearchProvider(tmp_path, clock=lambda: dt.datetime(2026, 10, 12, tzinfo=UTC), published={NAME: UPLOADED})


def test_fields_appear_only_after_the_run_was_known(tmp_path: Path) -> None:
    p = provider(tmp_path)
    before = research_features(p, "AIRO", UPLOADED - dt.timedelta(minutes=1))
    assert before["research_state"] == "NONE" and before["gem_10"] is None
    after = research_features(p, "AIRO", UPLOADED + dt.timedelta(hours=2))
    assert after["research_state"] == "FRESH" and after["gem_10"] == D("6.285") and after["verdict"] == "WATCH"
    assert (after["entry_low"], after["entry_high"], after["entry_certain"]) == (D("5.72"), D("6.35"), True)
    assert after["stop"] == D("5.70") and after["engine_key"] == "S2601 v1.4.2"
    assert abs(after["age_days"] - 2 / 24) < 1e-9


def test_stale_and_provisional_runs_are_explicit(tmp_path: Path) -> None:
    p = provider(tmp_path)
    assert research_features(p, "AIRO", UPLOADED + dt.timedelta(days=30))["research_state"] == "NONE"
    other = tmp_path / "provisional"
    other.mkdir()
    q = provider(other, change=lambda d: d["run"].update(analysis_status="PROVISIONAL"))
    assert research_features(q, "AIRO", UPLOADED + dt.timedelta(hours=1))["research_state"] == "PROVISIONAL"
    assert research_features(p, "PACB", UPLOADED + dt.timedelta(hours=1))["research_state"] == "NONE"
