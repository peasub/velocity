"""Point-in-time history of BOT DATA runs (S06-P04), and Juno's review fixes (docs/reviews/S06-P04_REVIEW_2026-10-15.md).

Must-fix 1: a Drive time belongs to the bytes Drive listed (``history.published``, ``DriveTime``).
Must-fix 2: a run feeds the first close at or after its known_at (``history.first_decision``), as the engine does.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

import pytest

from test_botdata import airo, arrive, listed
from velocity.research import botdata as bd
from velocity.data.calendar import MarketCalendar
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.view import ResearchView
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
    provider = FileResearchProvider(tmp_path, published=listed(tmp_path, {name: uploaded}))
    assert provider.candidates(dt.datetime(2026, 10, 8, 1, 28, tzinfo=UTC)) == []  # not uploaded yet
    found = provider.candidates(dt.datetime(2026, 10, 8, 2, 0, tzinfo=UTC))
    assert [c.known_at for c in found] == [uploaded]
    assert bd.read((tmp_path / name).read_bytes(), name).ok


# ---------------------------------------------------------------- must-fix 1: a Drive time belongs to the listed bytes

ATLX = "ATLX_S2601_BOTDATA_2026-09-30T164114Z.json"
ATLX_UPLOADED = dt.datetime(2026, 9, 30, 16, 43, 10, 728000, tzinfo=UTC)


def atlx(verdict: str = "WATCH") -> bytes:
    """A report under the first real ATLX run's name (generated 16:41:14Z), with the given verdict."""
    data = airo()
    data["run"].update(run_id="20260930T164114Z_ATLX_S2601", generated_at_utc="2026-09-30T16:41:14Z",
                       source_cutoff_utc=None)
    data["instrument"].update(ticker="ATLX", isin=None, company_name="Atlas Lithium Corp")
    data["scores"]["verdict"] = verdict
    return json.dumps(data).encode("utf-8")


def test_the_committed_manifest_builds_16_drive_times_with_sizes() -> None:
    drive = hist.published(hist.load_manifest(MANIFEST))
    assert len(drive) == 16 and all(d.size and d.created.tzinfo == UTC and d.sha256 is None for d in drive.values())
    assert drive[ATLX] == hist.DriveTime(ATLX_UPLOADED, 26778)


@pytest.mark.parametrize("files, words", [
    ([{"name": ATLX, "created_time": "2026-09-30T16:43:10.728Z", "size": 1}] * 2, "listed twice"),
    ([{"name": ATLX, "created_time": "2026-09-30T16:43:10.728", "size": 1}], "not a time with a zone"),
    ([{"name": ATLX, "size": 1}], "not a time with a zone"),
    ([{"name": ATLX, "created_time": "2026-09-30T16:43:10.728Z"}], "size or SHA-256"),
    ([{"name": ATLX, "created_time": "2026-09-30T16:43:10.728Z", "size": "26778"}], "whole number"),
    ([{"name": ATLX, "created_time": "2026-09-30T16:43:10.728Z", "sha256": "ABC"}], "64 lower-case hex"),
])
def test_a_repeated_name_or_a_time_without_a_zone_is_refused_when_the_map_is_built(files: list, words: str) -> None:
    with pytest.raises(ValueError, match=words):
        hist.published(files)


def test_the_provider_takes_drive_times_only_never_a_bare_time(tmp_path: Path) -> None:
    with pytest.raises(TypeError, match="history.published"):
        FileResearchProvider(tmp_path, published={ATLX: ATLX_UPLOADED})  # type: ignore[dict-item]
    with pytest.raises(ValueError, match="timezone-aware"):
        hist.DriveTime(ATLX_UPLOADED.replace(tzinfo=None), 1)


def test_a_same_name_file_with_other_bytes_gets_no_drive_time(tmp_path: Path) -> None:
    """Juno's probe D: AVOID then BUY under one name both got the first upload's time."""
    listed_bytes, corrected = atlx("AVOID"), atlx("BUY_ZONE_WATCH")
    assert len(listed_bytes) != len(corrected)
    drive = hist.published([{"name": ATLX, "created_time": "2026-09-30T16:43:10.728Z", "size": len(listed_bytes)}])
    (tmp_path / ATLX).write_bytes(corrected)
    provider = FileResearchProvider(tmp_path, published=drive)
    assert provider.candidates(dt.datetime(2026, 10, 1, tzinfo=UTC)) == []  # no Drive time and no mirror record
    assert provider.unrecorded == [ATLX] and f"Drive listed {len(listed_bytes)};" in provider.problems[0]
    mirrored = dt.datetime(2026, 10, 12, 9, 0, tzinfo=UTC)
    arrive(tmp_path, mirrored)  # falls back to the mirror's record: later, so never early
    assert provider.candidates(mirrored - dt.timedelta(microseconds=1)) == []
    assert [c.known_at for c in provider.candidates(mirrored)] == [mirrored]
    (tmp_path / ATLX).write_bytes(listed_bytes)  # the listed bytes count from their Drive time again
    assert [c.verdict for c in provider.candidates(ATLX_UPLOADED)] == ["AVOID"] and provider.problems == []


def test_a_listed_sha256_catches_other_bytes_of_the_same_size(tmp_path: Path) -> None:
    first, other = atlx("AVOID"), atlx("WATCH")
    assert len(first) == len(other) and first != other  # a size check alone cannot tell these apart
    (tmp_path / ATLX).write_bytes(other)
    by_size = hist.published([{"name": ATLX, "created_time": "2026-09-30T16:43:10.728Z", "size": len(first)}])
    assert len(FileResearchProvider(tmp_path, published=by_size).candidates(ATLX_UPLOADED)) == 1  # the known gap
    by_hash = hist.published([{"name": ATLX, "created_time": "2026-09-30T16:43:10.728Z", "size": len(first),
                               "sha256": hashlib.sha256(first).hexdigest()}])
    provider = FileResearchProvider(tmp_path, published=by_hash)
    assert provider.candidates(ATLX_UPLOADED) == [] and provider.unrecorded == [ATLX]
    assert "SHA-256" in provider.problems[0]


def test_published_names_match_exactly(tmp_path: Path) -> None:
    """Mutant P03: a Drive time listed under another spelling of the name is not this file's."""
    (tmp_path / ATLX).write_bytes(atlx())
    drive = hist.published([{"name": ATLX.lower(), "created_time": "2026-09-30T16:43:10.728Z",
                             "size": (tmp_path / ATLX).stat().st_size}])
    provider = FileResearchProvider(tmp_path, published=drive)
    assert provider.candidates(ATLX_UPLOADED) == [] and provider.unrecorded == [ATLX]


def test_a_replay_rejects_a_report_generated_after_its_drive_time(tmp_path: Path) -> None:
    """Mutant P02: the clock check uses the Drive time, not the later first-seen record (S06-P07)."""
    data = json.loads(atlx())
    data["run"]["generated_at_utc"] = "2026-09-30T16:49:11Z"  # 6 minutes after its Drive time
    (tmp_path / ATLX).write_text(json.dumps(data), encoding="utf-8")
    arrive(tmp_path, dt.datetime(2026, 10, 12, 9, 0, tzinfo=UTC))  # the mirror saw it later: no clock error by that
    provider = FileResearchProvider(tmp_path, published=listed(tmp_path, {ATLX: ATLX_UPLOADED}))
    assert provider.candidates(dt.datetime(2026, 10, 13, tzinfo=UTC)) == []
    assert [(r.known_at, {i.code for i in r.issues if i.error}) for r in provider.rejected] == [
        (ATLX_UPLOADED, {"BAD_TIME"})]


# ---------------------------------------------------------------- must-fix 2: the first close a run can feed

CAL = MarketCalendar("XNYS")
D = dt.date


def at(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


@pytest.mark.parametrize("uploaded, leaked_signal, first", [
    ("2026-09-30T16:43:10.728Z", D(2026, 9, 29), D(2026, 9, 30)),  # ATLX, 12:43 New York time
    ("2026-09-30T17:46:20.886Z", D(2026, 9, 29), D(2026, 9, 30)),  # ATLX rerun, 13:46
    ("2026-09-30T19:35:16.508Z", D(2026, 9, 29), D(2026, 9, 30)),  # TLX, 15:35
    ("2026-10-02T18:40:17.291Z", D(2026, 10, 1), D(2026, 10, 2)),  # RKV, 14:40
])
def test_a_run_uploaded_during_the_session_feeds_that_days_close(uploaded: str, leaked_signal: dt.date,
                                                                  first: dt.date) -> None:
    """Juno's probe: S08-P01 section 4 took the last close before the upload and bought at that morning's open,
    hours before the run existed. The first close at or after the upload is that day's."""
    known = at(uploaded)
    assert CAL.last_closed_session(known) == leaked_signal and CAL.open_utc(CAL.next_session(leaked_signal)) < known
    assert hist.first_decision(known, CAL) == first and CAL.open_utc(CAL.next_session(first)) > known


@pytest.mark.parametrize("uploaded, first", [
    ("2026-10-05T20:15:33.945Z", D(2026, 10, 6)),  # DFLI, 16:15 New York time: just after the close
    ("2026-10-04T23:40:12.691Z", D(2026, 10, 5)),  # RKV, Sunday evening
    ("2026-10-05T00:22:22.059Z", D(2026, 10, 5)),  # PACB, Sunday evening in New York, Monday in UTC
    ("2026-09-30T20:00:00Z", D(2026, 9, 30)),  # exactly at the close: the engine asks at that instant
    ("2026-09-30T20:00:00.000001Z", D(2026, 10, 1)),  # 1 µs after it
    ("2026-11-26T15:00:00Z", D(2026, 11, 27)),  # Thanksgiving: no session
    ("2026-11-27T17:59:59Z", D(2026, 11, 27)),  # the early close is 13:00 New York time (18:00Z)
    ("2026-11-27T18:30:00Z", D(2026, 11, 30)),  # after the early close, before a normal one
])
def test_the_first_decision_is_the_first_close_at_or_after_the_upload(uploaded: str, first: dt.date) -> None:
    assert hist.first_decision(at(uploaded), CAL) == first


def test_the_first_decision_refuses_a_naive_time() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        hist.first_decision(dt.datetime(2026, 9, 30, 16, 43), CAL)


def test_every_committed_run_feeds_the_first_close_after_it_and_no_earlier_one() -> None:
    for row in hist.history(hist.load_manifest(MANIFEST)):
        first = hist.first_decision(row.known_at, CAL)
        assert CAL.close_utc(CAL.previous_session(first)) < row.known_at <= CAL.close_utc(first), row.file_name


def test_the_engine_sees_a_run_first_at_its_first_decision(tmp_path: Path) -> None:
    """One rule for studies and the engine: through ResearchView on the engine clock, DFLI (generated 18:55Z, in
    Drive 20:15Z, after the 10-05 close) is invisible at that close and served at the first decision's close."""
    data = airo()
    data["run"].update(run_id="20261005T185500Z_DFLI_S2601", generated_at_utc="2026-10-05T18:55:00Z",
                       source_cutoff_utc=None)
    data["instrument"].update(ticker="DFLI", isin=None, company_name="Dragonfly Energy Holdings Corp")
    name = FILES[2]["name"]
    (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")
    uploaded = at(FILES[2]["created_time"])
    clock = SimClock(CAL)
    research = ResearchView(FileResearchProvider(tmp_path, published=listed(tmp_path, {name: uploaded})), clock)
    first = hist.first_decision(uploaded, CAL)
    for session, seen in ((D(2026, 10, 5), []), (first, ["DFLI"])):
        clock.advance(Event(CAL.close_utc(session), Phase.CLOSE, session))
        assert [c.ticker for c in research.candidates()] == seen
