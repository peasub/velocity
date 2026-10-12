"""Point-in-time history of BOT DATA runs (S06-P04)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from test_botdata import airo
from velocity.research import botdata as bd
from velocity.research import history as hist
from velocity.research.provider import FileResearchProvider

UTC = dt.timezone.utc
ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "docs" / "research" / "botdata" / "DRIVE_MANIFEST_2026-10-12.json"

FILES = [
    {"name": "ATLX_S2601_BOTDATA_2026-09-30T164114Z.json", "created_time": "2026-09-30T16:43:10.728Z"},
    {"name": "ATLX_S2601_BOTDATA_2026-09-30T174340Z.json", "created_time": "2026-09-30T17:46:20.886Z"},
    {"name": "BOT_DATA_DFLI_S2601_v1.4.2_20261005T185500Z.json", "created_time": "2026-10-05T20:15:33.945Z"},
    {"name": "BOT_DATA_TEMPLATE_v1.json", "created_time": "2026-09-26T08:01:43.951Z"},
]


def test_rows_count_from_the_drive_upload_and_flag_reruns_and_slow_uploads() -> None:
    rows = hist.history(FILES)
    assert [r.ticker for r in rows] == ["ATLX", "ATLX", "DFLI"]  # the template is not a run
    first, rerun, dfli = rows
    assert first.known_from == "drive_created" and first.lag_minutes == 1 and first.rerun_of is None
    assert rerun.rerun_of == first.file_name
    assert dfli.version == "1.4.2" and dfli.lag_minutes == 80 and dfli.flags == ("SLOW_PUBLISH",)


def test_a_file_in_drive_before_its_own_timestamp_is_a_clock_error() -> None:
    rows = hist.history([{"name": "TLX_S2601_BOTDATA_2026-09-26T082128Z.json", "created_time": "2026-09-26T08:00:00Z"}])
    assert "CLOCK_ERROR" in rows[0].flags


def test_decisions_only_see_runs_published_by_then() -> None:
    rows = hist.history(FILES)
    as_of = dt.datetime(2026, 9, 30, 17, 0, tzinfo=UTC)
    assert [r.file_name for r in hist.known_by(rows, as_of)] == [FILES[0]["name"]]


def test_weeks_without_a_run_are_listed() -> None:
    rows = hist.history(FILES)
    assert hist.weeks_without_runs(rows, dt.date(2026, 9, 28), dt.date(2026, 10, 18)) == ["2026-W42"]


def test_the_committed_manifest_rebuilds_the_committed_table() -> None:
    rows = hist.history(hist.load_manifest(MANIFEST))
    assert len(rows) == 16 and len({r.ticker for r in rows}) == 11
    assert hist.to_csv(rows) == (MANIFEST.parent / "RUN_HISTORY_2026-10-12.csv").read_text(encoding="utf-8")


def test_the_provider_replays_the_past_from_drive_upload_times(tmp_path: Path) -> None:
    data = airo()
    name = "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z.json"
    (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")
    uploaded = dt.datetime(2026, 10, 8, 1, 28, 29, tzinfo=UTC)
    provider = FileResearchProvider(tmp_path, clock=lambda: dt.datetime(2026, 10, 12, tzinfo=UTC),
                                    published={name: uploaded})
    assert provider.candidates(dt.datetime(2026, 10, 8, 1, 28, tzinfo=UTC)) == []  # not uploaded yet
    found = provider.candidates(dt.datetime(2026, 10, 8, 2, 0, tzinfo=UTC))
    assert [c.known_at for c in found] == [uploaded]
    assert bd.read((tmp_path / name).read_bytes(), name).ok
