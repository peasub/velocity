"""BOT DATA archive (S06-P03): byte-exact copies, hashes on arrival, append-only, reruns idempotent."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from test_botdata import TEMPLATE, airo, mirror_at
from velocity.research.archive import MANIFEST, sha256

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 10, 12, 9, 30, tzinfo=UTC)
NAME = "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z.json"


def test_files_are_copied_once_with_their_hash(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    (src / NAME).write_text(json.dumps(airo()), encoding="utf-8")
    (src / TEMPLATE.name).write_bytes(TEMPLATE.read_bytes())
    first = mirror_at(src, arc, lambda: NOW)
    assert sorted(first.copied) == sorted([NAME, TEMPLATE.name]) and not first.invalid
    assert sha256(arc / NAME) == sha256(src / NAME)
    entries = [json.loads(line) for line in (arc / MANIFEST).read_text().splitlines()]
    assert {e["file"] for e in entries} == {NAME, TEMPLATE.name}
    assert next(e for e in entries if e["file"] == NAME)["run_id"] == "20261008T012535Z_AIRO_S2601"
    again = mirror_at(src, arc, lambda: NOW + dt.timedelta(hours=1))
    assert again.copied == [] and again.already == 2
    assert len((arc / MANIFEST).read_text().splitlines()) == 2  # nothing appended twice


def test_a_changed_file_never_overwrites_the_archived_one(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    (src / NAME).write_text(json.dumps(airo()), encoding="utf-8")
    mirror_at(src, arc, lambda: NOW)
    original = (arc / NAME).read_bytes()
    changed = airo()
    changed["scores"]["gem_score_0_100"] = 70
    (src / NAME).write_text(json.dumps(changed), encoding="utf-8")
    result = mirror_at(src, arc, lambda: NOW)
    assert (arc / NAME).read_bytes() == original
    assert len(result.renamed) == 1 and result.renamed[0].startswith("BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z__")


def test_a_long_gap_without_runs_is_reported(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    (src / NAME).write_text(json.dumps(airo()), encoding="utf-8")
    result = mirror_at(src, arc, lambda: dt.datetime(2026, 10, 20, tzinfo=UTC))
    assert any("no new BOT DATA run for 11 days" in w for w in result.warnings)
