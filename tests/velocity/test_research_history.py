"""Point-in-time history of BOT DATA runs (S06-P04), and Juno's review fixes (docs/reviews/S06-P04_REVIEW_2026-10-15.md).

Must-fix 1: a Drive time belongs to the bytes Drive listed (``history.published``, ``DriveTime``).
Must-fix 2: a run feeds the first close at or after its known_at (``history.first_decision``), as the engine does.
Should-fix 4-7 and nits 9-12: one clock-error rule; no silent drops; the archive path with SHA-256 and contract
result; one test per surviving mutant (H02-H23); New York dates; exact times; an empty manifest.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from test_botdata import airo, arrive, listed
from velocity.data.calendar import MarketCalendar
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.view import ResearchView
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
    rebuilt = MANIFEST.parent / "RUN_HISTORY_2026-10-12_REBUILT_2026-10-29.csv"  # the first build's table stays
    assert hist.to_csv(rows) == rebuilt.read_text(encoding="utf-8")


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
    ([{"name": ATLX, "created_time": "2026-09-30T16:43:10.728Z", "size": "26 kB"}], "whole number"),
    ([{"name": ATLX, "created_time": "2026-09-30T16:43:10.728Z", "size": -1}], "whole number"),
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


# ---------------------------------------------------------------- should-fix 4-7 and nits 9-12

def entry(name: str, uploaded: str, **more: object) -> dict[str, object]:
    return {"name": name, "created_time": uploaded, **more}


def run_name(ticker: str, generated: str, framework: str = "S2601") -> str:
    return f"{ticker}_{framework}_BOTDATA_{generated.replace(':', '')}.json"  # "2026-09-30T16:41:14Z" -> ...T164114Z


def test_known_by_counts_from_the_upload_not_from_generation() -> None:
    """Mutants H20 and H08: DFLI was generated at 18:55Z and reached Drive at 20:15:33.945Z; at 19:00 it did not
    exist for Velocity, and from the exact upload instant it did."""
    rows = hist.history(FILES)
    dfli = FILES[2]["name"]
    assert dfli not in [r.file_name for r in hist.known_by(rows, at("2026-10-05T19:00:00Z"))]
    assert dfli not in [r.file_name for r in hist.known_by(rows, at("2026-10-05T20:15:33.944999Z"))]
    assert dfli in [r.file_name for r in hist.known_by(rows, at("2026-10-05T20:15:33.945Z"))]


def test_the_table_is_in_upload_order_and_reruns_follow_generation_order() -> None:
    """H07 and probe 2: a run generated first but uploaded last is listed last, and is not a rerun of the newer one."""
    older, newer = run_name("ATLX", "2026-09-30T14:00:00Z"), run_name("ATLX", "2026-09-30T15:00:00Z")
    rows = hist.history([entry(older, "2026-09-30T16:00:00Z"), entry(newer, "2026-09-30T15:05:00Z")])
    assert [(r.file_name, r.rerun_of) for r in rows] == [(newer, older), (older, None)]


def test_reruns_are_by_ticker_framework_and_new_york_date() -> None:
    """H06, H16 and nit 10: another framework is not a rerun; a third run follows the second; 23:30Z and 00:30Z the
    next UTC day are one New York evening."""
    names = [run_name("PACB", "2026-10-04T23:30:00Z"), run_name("PACB", "2026-10-05T00:30:00Z"),
             run_name("PACB", "2026-10-05T01:30:00Z"), run_name("PACB", "2026-10-05T00:45:00Z", "SF2601")]
    rows = hist.history([entry(n, f"2026-10-05T0{i + 2}:00:00Z") for i, n in enumerate(names)])
    assert {r.file_name: r.rerun_of for r in rows} == {names[0]: None, names[1]: names[0], names[2]: names[1],
                                                       names[3]: None}


@pytest.mark.parametrize("uploaded, flags", [
    ("2026-09-30T16:36:14Z", ()),  # generated exactly 5 minutes after the upload: inside the tolerance
    ("2026-09-30T16:39:14Z", ()),  # 2 minutes early, which the provider also serves (H03)
    ("2026-09-30T16:36:13.999Z", ("CLOCK_ERROR",)),  # beyond the tolerance: the provider's BAD_TIME
    ("2026-09-30T17:41:14Z", ()),  # exactly 60 minutes late
    ("2026-09-30T17:42:08Z", ("SLOW_PUBLISH",)),  # 60.9 minutes: no longer lost to whole minutes (nit 9)
    ("2026-09-30T17:41:14.001Z", ("SLOW_PUBLISH",)),
])
def test_flags_use_the_exact_time_and_the_providers_clock_rule(uploaded: str, flags: tuple[str, ...]) -> None:
    """H02, H03 and H04: CLOCK_ERROR is botdata.clock_error, the rule that makes the provider reject a report."""
    row, = hist.history([entry(ATLX, uploaded)])
    assert row.flags == flags
    assert ("CLOCK_ERROR" in flags) == bd.clock_error(row.generated_at, row.known_at)


def test_a_naive_time_is_refused_by_the_clock_rule_and_the_contents_framework_beats_the_names(tmp_path: Path) -> None:
    """Juno's S06-P04 round 2, R3: ``botdata.clock_error`` refuses a naive known_at (ADR-008; mutant J43), and a row's
    framework is the content's, not the file name's (mutant K15), which is what the rerun key uses."""
    generated = at("2026-09-30T16:41:14Z")
    with pytest.raises(ValueError, match="known_at"):
        bd.clock_error(generated, dt.datetime(2026, 9, 30, 16, 43, 10))
    data = json.loads(atlx())
    data["run"]["framework"] = "S2602"  # the name says S2601
    (tmp_path / ATLX).write_text(json.dumps(data), encoding="utf-8")
    files = [entry(ATLX, "2026-09-30T16:43:10.728Z", size=(tmp_path / ATLX).stat().st_size)]
    reports = {r.file_name: r for r in FileResearchProvider(tmp_path, published=hist.published(files)).scan()}
    row, = hist.history(files, reports)
    assert (row.framework, bd.parse_name(ATLX).framework) == ("S2602", "S2601")


def test_weeks_are_counted_from_the_upload_by_new_york_dates_from_a_monday() -> None:
    """H14, H15, H21 and nit 10. A run generated on a Sunday evening and uploaded on Monday counts in Monday's week;
    a Sunday-evening upload at 00:22Z on Monday in UTC counts in Sunday's week; a start on a Wednesday still counts
    its own week, and an end on a Monday counts that week."""
    late = hist.history([entry(run_name("ABUS", "2026-10-12T02:00:00Z"), "2026-10-12T13:00:00Z")])
    assert hist.weeks_without_runs(late, D(2026, 10, 5), D(2026, 10, 18)) == ["2026-W41"]
    sunday = hist.history([entry(run_name("PACB", "2026-10-05T00:13:36Z"), "2026-10-05T00:22:22.059Z")])
    assert hist.weeks_without_runs(sunday, D(2026, 9, 28), D(2026, 10, 11)) == ["2026-W41"]
    assert hist.weeks_without_runs(sunday, D(2026, 9, 30), D(2026, 10, 19)) == ["2026-W41", "2026-W42", "2026-W43"]


def test_every_entry_is_a_row_or_an_exclusion_with_its_reason() -> None:
    """Should-fix 5: of Juno's 6 entries, 3 used to vanish without a word."""
    files = [*FILES[:3], entry(run_name("TLX", "2026-09-26T08:21:28Z"), "2026-09-26T08:21:37"),
             {"name": run_name("UMAC", "2026-09-29T01:01:05Z")}, FILES[3]]
    excluded: list[hist.Excluded] = []
    rows = hist.history(files, excluded=excluded)
    assert len(files) == len(rows) + len(excluded) == 6
    assert [(e.file_name[:4], e.reason) for e in excluded] == [
        ("TLX_", "BAD_DRIVE_TIME"), ("UMAC", "NO_DRIVE_TIME"), ("BOT_", "NOT_A_RUN")]
    with pytest.raises(ValueError, match="listed twice"):
        hist.history([FILES[0], FILES[0]])


def test_content_gives_the_clock_ticker_hash_and_contract_result(tmp_path: Path) -> None:
    """H10, H11, H12 and H23, and should-fix 6: with the files read through the provider's scan, a row takes the
    content's clock and ticker, keeps its SHA-256, and says when the contract rejects it."""
    data = json.loads(atlx())
    data["run"]["generated_at_utc"] = "2026-09-30T16:40:00.5Z"  # inside the tolerance of the name's 16:41:14
    data["instrument"]["ticker"] = "ATLXF"
    (tmp_path / ATLX).write_text(json.dumps(data), encoding="utf-8")
    rejected = run_name("UMAC", "2026-09-29T01:01:05Z")
    bad = json.loads(atlx())
    bad["run"].update(run_id="20260929T010105Z_UMAC_S2601", generated_at_utc="2026-09-29T01:01:05Z",
                      reference_only=False)
    bad["instrument"]["ticker"] = "UMAC"
    (tmp_path / rejected).write_text(json.dumps(bad), encoding="utf-8")
    files = [entry(ATLX, "2026-09-30T16:43:10.728Z", size=(tmp_path / ATLX).stat().st_size),
             entry(rejected, "2026-09-29T01:09:39.736Z", size=(tmp_path / rejected).stat().st_size)]
    reports = {r.file_name: r for r in FileResearchProvider(tmp_path, published=hist.published(files)).scan()}
    good, worse = sorted(hist.history(files, reports), key=lambda r: r.file_name)
    assert (good.ticker, good.generated_at, good.known_from, good.ok, good.errors) == (
        "ATLXF", at("2026-09-30T16:40:00.5Z"), "drive_created", True, ())
    assert good.sha256 == hashlib.sha256((tmp_path / ATLX).read_bytes()).hexdigest()
    assert (worse.ok, worse.errors) == (False, ("NOT_REFERENCE_ONLY",))
    table = hist.to_csv([good, worse])
    assert f",{good.sha256},ok,\n" in table and ",rejected,NOT_REFERENCE_ONLY\n" in table
    with pytest.raises(ValueError, match="FileResearchProvider.scan"):
        hist.history(files, {ATLX: bd.read((tmp_path / ATLX).read_bytes(), ATLX)})  # read without a known_at


def test_a_file_that_is_not_the_listed_bytes_counts_from_the_mirrors_record(tmp_path: Path) -> None:
    """H13 and should-fix 6: velocity_seen comes from the mirror's first-seen record, flagged DRIVE_MISMATCH."""
    (tmp_path / ATLX).write_bytes(atlx())
    mirrored = dt.datetime(2026, 10, 12, 9, 23, 0, 123456, tzinfo=UTC)
    arrive(tmp_path, mirrored)
    files = [entry(ATLX, "2026-09-30T16:43:10.728Z", size=1)]
    reports = {r.file_name: r for r in FileResearchProvider(tmp_path, published=hist.published(files)).scan()}
    row, = hist.history(files, reports)
    assert (row.known_at, row.known_from, row.flags) == (mirrored, "velocity_seen", ("SLOW_PUBLISH", "DRIVE_MISMATCH"))
    assert ",2026-10-12T09:23:00.123456Z,velocity_seen," in hist.to_csv([row])


def test_known_at_keeps_its_milliseconds() -> None:
    """Nit 9: the table used to cut 0.886 s off ATLX's upload, so a map built from it served the run early."""
    row, = hist.history([FILES[0]])
    assert ",2026-09-30T16:43:10.728Z," in hist.to_csv([row])


def load_script():
    spec = importlib.util.spec_from_file_location("botdata_history", ROOT / "scripts" / "botdata_history.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_script_handles_an_empty_manifest_and_refuses_a_missing_folder(tmp_path: Path, capsys) -> None:
    """Nit 12 and should-fix 6: no IndexError on a manifest without runs; no table from a folder that is not there."""
    script = load_script()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"files": [FILES[3]]}), encoding="utf-8")
    out = tmp_path / "history.csv"
    assert script.main([str(manifest), "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8").count("\n") == 1 and "listed 1 = 0 runs + 1 excluded" in capsys.readouterr().out
    assert script.main([str(manifest), "--out", str(tmp_path / "other.csv"), "--reports", str(tmp_path / "missing")]) == 2


def test_the_script_reads_the_archive_as_a_replay_does(tmp_path: Path, capsys) -> None:
    archive = tmp_path / "archive"
    archive.mkdir()
    (archive / ATLX).write_bytes(atlx())
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"files": [entry(ATLX, "2026-09-30T16:43:10.728Z",
                                                    size=(archive / ATLX).stat().st_size)]}), encoding="utf-8")
    out = tmp_path / "history.csv"
    assert load_script().main([str(manifest), "--out", str(out), "--reports", str(archive)]) == 0
    assert "content read for 1 of 1 runs" in capsys.readouterr().out
    assert out.read_text(encoding="utf-8").splitlines()[1].endswith(f",{hashlib.sha256(atlx()).hexdigest()},ok,")


# ---------------------------------------------------------------- self-review (code-review on the branch diff)

def test_drive_sizes_may_be_strings_and_a_whole_listing_report_skips_bad_entries() -> None:
    """Drive's API gives sizes as strings of digits. A report over a whole listing records an unusable entry and
    goes on; a replay map, built without ``skipped``, refuses it. A repeated name is refused either way."""
    good = {"name": ATLX, "created_time": "2026-09-30T16:43:10.728Z", "size": "26778"}
    bad = [{"name": "UMAC.json", "created_time": "2026-09-29T01:09:39", "size": 1}, {"name": "TLX.json",
           "created_time": "2026-09-26T08:21:37.391Z"}]
    assert hist.published([good]) == {ATLX: hist.DriveTime(ATLX_UPLOADED, 26778)}
    skipped: list[hist.Excluded] = []
    assert list(hist.published([good, *bad], skipped)) == [ATLX]
    assert [(e.file_name, e.reason) for e in skipped] == [("UMAC.json", "UNUSABLE_LISTING"),
                                                          ("TLX.json", "UNUSABLE_LISTING")]
    with pytest.raises(ValueError, match="UMAC.json: created_time"):
        hist.published([good, *bad])
    with pytest.raises(ValueError, match="listed twice"):
        hist.published([good, good], [])


def test_a_listed_file_the_provider_gives_no_time_is_never_given_the_drive_time(tmp_path: Path, capsys) -> None:
    """Not the listed bytes and no first-seen record: the provider does not serve it, so the table has no row for it
    at the Drive time (NOT_DATED). A template in the folder stays NOT_A_RUN."""
    archive = tmp_path / "archive"
    archive.mkdir()
    (archive / ATLX).write_bytes(atlx())
    (archive / FILES[3]["name"]).write_bytes(b"{}")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"files": [entry(ATLX, "2026-09-30T16:43:10.728Z", size=99999),
                                              {**FILES[3], "size": 2}]}), encoding="utf-8")
    out = tmp_path / "history.csv"
    assert load_script().main([str(manifest), "--out", str(out), "--reports", str(archive)]) == 0
    printed = capsys.readouterr().out
    assert "listed 2 = 0 runs + 2 excluded" in printed and f"excluded {ATLX}: NOT_DATED" in printed
    assert f"excluded {FILES[3]['name']}: NOT_A_RUN" in printed and "but Drive listed 99999" in printed
    assert out.read_text(encoding="utf-8").count("\n") == 1


def test_the_first_decision_waits_for_the_generated_time_as_the_provider_does(tmp_path: Path) -> None:
    """A report generated up to 5 minutes after it was known is no clock error, but the provider serves it only
    once its generated time has passed: known 19:58Z, generated 20:02Z feeds the next close, not that day's."""
    data = json.loads(atlx())
    data["run"].update(run_id="20260930T200200Z_ATLX_S2601", generated_at_utc="2026-09-30T20:02:00Z")
    name = "ATLX_S2601_BOTDATA_2026-09-30T200200Z.json"
    (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")
    known, generated = at("2026-09-30T19:58:00Z"), at("2026-09-30T20:02:00Z")
    provider = FileResearchProvider(tmp_path, published=listed(tmp_path, {name: known}))
    assert hist.first_decision(known, CAL) == D(2026, 9, 30)
    first = hist.first_decision(known, CAL, generated)
    assert first == D(2026, 10, 1)
    assert provider.candidates(CAL.close_utc(D(2026, 9, 30))) == []
    assert [c.ticker for c in provider.candidates(CAL.close_utc(first))] == ["ATLX"]
    with pytest.raises(ValueError, match="timezone-aware"):
        hist.first_decision(known, CAL, generated.replace(tzinfo=None))


def test_the_first_decision_refuses_a_time_beyond_the_calendar() -> None:
    with pytest.raises(ValueError, match="last session"):
        hist.first_decision(dt.datetime.combine(CAL.last_session, dt.time(23, 0), UTC), CAL)


# ---------------------------------------------------------------- S06-P09: Juno's S06-P04 round 2 (R1, R2) and O2

def test_the_script_skips_a_bad_listing_entry_and_goes_on(tmp_path: Path, capsys) -> None:
    """R2: one listing entry without a zone is named and skipped, the table is still written, and its file counts from
    the mirror's first-seen record. (Without the skip, ``published`` raised and no table was written.)"""
    archive = tmp_path / "archive"
    archive.mkdir()
    umac = run_name("UMAC", "2026-09-29T01:01:05Z")
    (archive / ATLX).write_bytes(atlx())
    (archive / umac).write_bytes(atlx().replace(b"20260930T164114Z_ATLX", b"20260929T010105Z_UMAC")
                                 .replace(b"2026-09-30T16:41:14Z", b"2026-09-29T01:01:05Z").replace(b"ATLX", b"UMAC"))
    mirrored = dt.datetime(2026, 10, 12, 9, 22, 37, 586256, tzinfo=UTC)
    arrive(archive, mirrored)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"files": [
        entry(ATLX, "2026-09-30T16:43:10.728Z", size=(archive / ATLX).stat().st_size),
        entry(umac, "2026-09-29T01:09:39", size=(archive / umac).stat().st_size)]}), encoding="utf-8")  # no zone
    out = tmp_path / "history.csv"
    assert load_script().main([str(manifest), "--out", str(out), "--reports", str(archive)]) == 0
    printed = capsys.readouterr().out
    assert f"no Drive time for {umac}: " in printed and "listed 2 = 2 runs + 0 excluded" in printed
    rows = {line.split(",")[0]: line.split(",") for line in out.read_text(encoding="utf-8").splitlines()[1:]}
    assert rows[ATLX][5] == "2026-09-30T16:43:10.728Z" and rows[ATLX][6] == "drive_created"
    assert rows[umac][5] == "2026-10-12T09:22:37.586256Z" and rows[umac][6] == "velocity_seen"


def test_the_script_never_overwrites_an_existing_table(tmp_path: Path, capsys) -> None:
    """R1: ``--out`` is a new dated file, so the kept first build can never be rewritten."""
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"files": [FILES[0]]}), encoding="utf-8")
    kept = tmp_path / "RUN_HISTORY_kept.csv"
    kept.write_text("kept\n", encoding="utf-8")
    assert load_script().main([str(manifest), "--out", str(kept)]) == 2
    assert kept.read_text(encoding="utf-8") == "kept\n" and "exists" in capsys.readouterr().err
    assert load_script().main([str(manifest), "--out", str(tmp_path / "new.csv")]) == 0


def test_the_script_refuses_a_broken_symlink_and_a_repeated_name_with_a_message(tmp_path: Path, capsys) -> None:
    """A broken symlink as ``--out`` is not 'exists' but writing would follow it; a name listed twice (Juno's S06-P04
    round 2, R4) exits 1 with a message, not a traceback, and writes nothing."""
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"files": [FILES[0]]}), encoding="utf-8")
    link = tmp_path / "link.csv"
    link.symlink_to(tmp_path / "nowhere" / "target.csv")
    assert load_script().main([str(manifest), "--out", str(link)]) == 2
    assert "exists" in capsys.readouterr().err and not (tmp_path / "nowhere").exists()
    manifest.write_text(json.dumps({"files": [FILES[0], FILES[0]]}), encoding="utf-8")
    out = tmp_path / "twice.csv"
    assert load_script().main([str(manifest), "--out", str(out)]) == 1
    assert "listed twice" in capsys.readouterr().err and not out.exists()


def test_a_size_listed_as_a_string_is_a_number_in_the_row() -> None:
    """R5: Drive's API gives int64 sizes as strings; ``HistoryRow.size`` is typed int."""
    row, = hist.history([entry(ATLX, "2026-09-30T16:43:10.728Z", size="26778")])
    assert row.size == 26778 and isinstance(row.size, int)


def test_the_documented_command_does_not_name_the_kept_first_build() -> None:
    docstring = (ROOT / "scripts" / "botdata_history.py").read_text(encoding="utf-8").split('"""')[1]
    command = docstring.split("--out ")[1].split()[0]
    assert command != "docs/research/botdata/RUN_HISTORY_2026-10-12.csv" and not (ROOT / command).exists()


def test_a_corrected_file_counts_from_its_modified_time(tmp_path: Path) -> None:
    """O2: Drive keeps createdTime when a file is corrected in place; the listed bytes are the newest version, so
    they existed only from modifiedTime. The provider serves them from the later time, and the table does not call
    that a mismatch."""
    (tmp_path / ATLX).write_bytes(atlx())
    size = (tmp_path / ATLX).stat().st_size
    files = [entry(ATLX, "2026-09-30T16:43:10.728Z", size=size, modified_time="2026-09-30T16:43:41.003Z")]
    drive = hist.published(files)[ATLX]
    assert drive.created == at("2026-09-30T16:43:41.003Z")
    provider = FileResearchProvider(tmp_path, published=hist.published(files))
    assert provider.candidates(at("2026-09-30T16:43:41.002Z")) == []  # created, but not yet these bytes
    assert [c.known_at for c in provider.candidates(at("2026-09-30T16:43:41.003Z"))] == [at("2026-09-30T16:43:41.003Z")]
    reports = {r.file_name: r for r in provider.scan()}
    row, = hist.history(files, reports)
    assert (row.known_at, row.known_from, row.flags) == (at("2026-09-30T16:43:41.003Z"), "drive_modified", ())
    assert hist.history(files)[0].known_from == "drive_modified"  # no file read: the same time, named for its source
    early = [entry(ATLX, "2026-09-30T16:43:10.728Z", size=size, modified_time="2026-09-30T16:00:00Z")]
    assert (hist.history(early)[0].known_at, hist.history(early)[0].known_from) == (ATLX_UPLOADED, "drive_created")
    # a modified time earlier than the creation time changes nothing; one without a zone is refused
    assert hist.published([entry(ATLX, "2026-09-30T16:43:10.728Z", size=size,
                                 modified_time="2026-09-30T16:00:00Z")])[ATLX].created == ATLX_UPLOADED
    with pytest.raises(ValueError, match="modified_time '2026-09-30T16:43:41' is not a time with a zone"):
        hist.published([entry(ATLX, "2026-09-30T16:43:10.728Z", size=size, modified_time="2026-09-30T16:43:41")])
    skipped: list[hist.Excluded] = []
    assert hist.published([entry(ATLX, "2026-09-30T16:43:10.728Z", size=size, modified_time="x")], skipped) == {}
    assert [e.reason for e in skipped] == ["UNUSABLE_LISTING"]
