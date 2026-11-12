"""Matching a Drive listing to the archive (S06-P09; Juno's S06-P04 review, must-fix 3; S06-P02 review, O2)."""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path

import pytest

from test_botdata import mirror_at
from test_research_history import ATLX, ROOT, at, atlx, entry
from velocity.data.calendar import MarketCalendar
from velocity.research import botdata as bd
from velocity.research import drive_match as dm
from velocity.research import history as hist
from velocity.research.provider import FileResearchProvider

UTC = dt.timezone.utc
CAL = MarketCalendar("XNYS")
MANIFEST = ROOT / "docs" / "research" / "botdata" / "DRIVE_MANIFEST_2026-11-12.json"  # adds modified_time (5 files)
FIRST_LISTING = ROOT / "docs" / "research" / "botdata" / "DRIVE_MANIFEST_2026-10-12.json"  # kept as received
REAL_ARCHIVE = Path.home() / "velocity-data" / "botdata" / "archive"


def synced(tmp_path: Path, mtime: str = "2026-09-30T16:43:10.728Z") -> tuple[Path, Path, bytes]:
    """A synced Drive folder holding ATLX with the given modification time, mirrored into an archive."""
    source, archive = tmp_path / "source", tmp_path / "archive"
    source.mkdir()
    raw = atlx()
    (source / ATLX).write_bytes(raw)
    stamp = at(mtime).timestamp()
    os.utime(source / ATLX, (stamp, stamp))
    mirror_at(source, archive, lambda: dt.datetime(2026, 10, 12, 9, 22, 37, 586256, tzinfo=UTC))
    return source, archive, raw


def test_a_listing_with_no_checksum_matches_by_exact_name_and_size(tmp_path: Path) -> None:
    _, archive, raw = synced(tmp_path)
    m, = dm.match_archive([entry(ATLX, "2026-09-30T16:43:10.728Z", size=len(raw), drive_id="d1")], archive, CAL)[0]
    assert (m.status, m.matched, m.archive_file, m.drive_id) == ("MATCHED_NAME_SIZE", True, ATLX, "d1")
    assert m.sha256 == hashlib.sha256(raw).hexdigest() and m.md5 == hashlib.md5(raw).hexdigest()
    assert (m.created, m.source_mtime, m.modified_after_create_s) == (at("2026-09-30T16:43:10.728Z"),) * 2 + (0.0,)
    assert m.archived_at == dt.datetime(2026, 10, 12, 9, 22, 37, 586256, tzinfo=UTC)
    assert dm.late_versions([m]) == []


def test_a_listed_sha256_is_the_strong_match_and_a_wrong_one_does_not_match(tmp_path: Path) -> None:
    _, archive, raw = synced(tmp_path)
    right = hashlib.sha256(raw).hexdigest()
    good, = dm.match_archive([entry(ATLX, "2026-09-30T16:43:10.728Z", size=len(raw), sha256=right)], archive)[0]
    assert good.status == "MATCHED_SHA256"
    bad, = dm.match_archive([entry(ATLX, "2026-09-30T16:43:10.728Z", size=len(raw), sha256="0" * 64)], archive)[0]
    assert (bad.status, bad.matched, bad.sha256) == ("SHA256_DIFFERS", False, None)


def test_every_listed_entry_is_matched_or_unmatched_with_its_reason(tmp_path: Path) -> None:
    _, archive, raw = synced(tmp_path)
    files = [entry(ATLX, "2026-09-30T16:43:10.728Z", size=len(raw)),
             entry("OTHER_S2601_BOTDATA_2026-09-30T164114Z.json", "2026-09-30T16:43:10.728Z", size=5)]
    matches, _ = dm.match_archive(files, archive)
    assert [(m.file_name == ATLX, m.status) for m in matches] == [(True, "MATCHED_NAME_SIZE"), (False, "NOT_ARCHIVED")]
    assert dm.match_archive([entry(ATLX, "2026-09-30T16:43:10.728Z", size=len(raw) + 1)], archive)[0][0].status == \
        "SIZE_DIFFERS"
    with pytest.raises(ValueError, match="listed twice"):
        dm.match_archive([files[0], files[0]], archive)


def test_a_file_changed_on_disk_since_the_mirror_recorded_it_is_not_matched(tmp_path: Path) -> None:
    _, archive, raw = synced(tmp_path)
    (archive / ATLX).write_bytes(raw.replace(b"WATCH", b"AVOID"))  # same size, other bytes
    m, = dm.match_archive([entry(ATLX, "2026-09-30T16:43:10.728Z", size=len(raw))], archive)[0]
    assert (m.status, m.matched) == ("CHANGED_ON_DISK", False)


def test_a_file_modified_after_it_was_created_is_a_later_version(tmp_path: Path) -> None:
    """The synced file's mtime (Drive's modifiedTime, INFERRED) after createdTime: the bytes are a later version."""
    _, archive, raw = synced(tmp_path, mtime="2026-09-30T16:43:41.003Z")
    m, = dm.match_archive([entry(ATLX, "2026-09-30T16:43:10.728Z", size=len(raw))], archive, CAL)[0]
    assert m.modified_after_create_s == pytest.approx(30.275)
    assert dm.late_versions([m]) == [m]
    assert (m.first_decision_created, m.first_decision_modified) == (dt.date(2026, 9, 30),) * 2
    just_under = dm.Match("x", None, 1, None, "MATCHED_NAME_SIZE", modified_after_create_s=dm.MODIFIED_AFTER_SECONDS)
    over = dm.Match("x", None, 1, None, "MATCHED_NAME_SIZE", modified_after_create_s=dm.MODIFIED_AFTER_SECONDS + 0.001)
    assert dm.late_versions([just_under]) == [] and dm.late_versions([over]) == [over]
    assert dm.late_versions([dm.Match("x", None, 1, None, "NOT_ARCHIVED", modified_after_create_s=60.0)]) == []


def test_two_archived_versions_under_one_name_are_ambiguous_without_a_checksum(tmp_path: Path) -> None:
    """P3, mutant "AMBIGUOUS never happens": the mirror archived two different byte strings of one size under one
    name (the second as ``<name>__<sha8>``). A listing with no checksum cannot say which is Drive's."""
    source, archive, raw = synced(tmp_path)
    other = raw.replace(b"WATCH", b"AVOID")
    assert other != raw and len(other) == len(raw)
    (source / ATLX).write_bytes(other)
    mirror_at(source, archive, lambda: dt.datetime(2026, 10, 13, 9, 0, 0, tzinfo=UTC))
    assert len(list(archive.glob("ATLX*.json"))) == 2
    listing = [entry(ATLX, "2026-09-30T16:43:10.728Z", size=len(raw))]
    m, = dm.match_archive(listing, archive)[0]
    assert (m.status, m.matched, m.archive_file, m.sha256) == ("AMBIGUOUS", False, None, None)
    # a listed SHA-256 picks one of them
    listing[0]["sha256"] = hashlib.sha256(other).hexdigest()
    m, = dm.match_archive(listing, archive)[0]
    assert (m.status, m.sha256) == ("MATCHED_SHA256", hashlib.sha256(other).hexdigest())


def test_a_file_modified_across_a_close_feeds_the_next_sessions_close(tmp_path: Path) -> None:
    """P3, mutant ``later = created``: created 19:59:50Z, 10 s before the 20:00Z close on 2026-09-30, and modified 30 s
    after it. The listed bytes did not exist at the close, so the first decision moves from 09-30 to 10-01."""
    _, archive, raw = synced(tmp_path, mtime="2026-09-30T20:00:20.000Z")
    m, = dm.match_archive([entry(ATLX, "2026-09-30T19:59:50.000Z", size=len(raw))], archive, CAL)[0]
    assert m.modified_after_create_s == pytest.approx(30.0)
    assert (m.first_decision_created, m.first_decision_modified) == (dt.date(2026, 9, 30), dt.date(2026, 10, 1))
    assert "2026-09-30,2026-10-01" in dm.to_csv([m])


def test_the_earliest_record_for_the_same_bytes_gives_the_time_velocity_first_had_them(tmp_path: Path) -> None:
    """P3, mutant "latest archived_at": two manifest lines for the same bytes; the earlier one is listed after the
    later one, so neither "first in the file" nor "last" nor "latest time" gives the right answer."""
    _, archive, raw = synced(tmp_path)
    lines = (archive / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    earlier = dict(record, archived_at="2026-10-11T08:00:00.123456+00:00")
    with (archive / "manifest.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(earlier, sort_keys=True) + "\n")
    m, = dm.match_archive([entry(ATLX, "2026-09-30T16:43:10.728Z", size=len(raw))], archive)[0]
    assert m.status == "MATCHED_NAME_SIZE"
    assert m.archived_at == dt.datetime(2026, 10, 11, 8, 0, 0, 123456, tzinfo=UTC)


def test_the_table_has_a_row_per_entry(tmp_path: Path) -> None:
    _, archive, raw = synced(tmp_path)
    matches, _ = dm.match_archive([entry(ATLX, "2026-09-30T16:43:10.728Z", size=len(raw)),
                                   entry("NOPE.json", "2026-09-30T16:43:10.728Z", size=1)], archive, CAL)
    lines = dm.to_csv(matches).splitlines()
    assert len(lines) == 3 and lines[1].split(",")[:5] == [ATLX, "", str(len(raw)), "", "MATCHED_NAME_SIZE"]
    assert lines[2].split(",")[4] == "NOT_ARCHIVED"


def load_script():
    spec = importlib.util.spec_from_file_location("botdata_archive_match", ROOT / "scripts" / "botdata_archive_match.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_script_counts_matched_plus_unmatched_and_never_overwrites(tmp_path: Path, capsys) -> None:
    _, archive, raw = synced(tmp_path)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"files": [entry(ATLX, "2026-09-30T16:43:10.728Z", size=len(raw)),
                                              entry("NOPE.json", "2026-09-30T16:43:10.728Z", size=1)]}), encoding="utf-8")
    out = tmp_path / "match.csv"
    script = load_script()
    assert script.main([str(manifest), "--archive", str(archive), "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "listed 2 = 1 matched + 1 unmatched" in printed and "unmatched NOPE.json: NOT_ARCHIVED" in printed
    assert "1 by MATCHED_NAME_SIZE" in printed
    assert script.main([str(manifest), "--archive", str(archive), "--out", str(out)]) == 2  # exists
    link = tmp_path / "link.csv"
    link.symlink_to(tmp_path / "nowhere" / "target.csv")  # broken: not "exists", but a write would follow it
    assert script.main([str(manifest), "--archive", str(archive), "--out", str(link)]) == 2
    assert not (tmp_path / "nowhere").exists()
    assert script.main([str(manifest), "--archive", str(tmp_path / "none"), "--out", str(tmp_path / "b.csv")]) == 2
    manifest.write_text(json.dumps({"files": [entry(ATLX, "2026-09-30T16:43:10.728Z", size=1)] * 2}), encoding="utf-8")
    assert script.main([str(manifest), "--archive", str(archive), "--out", str(tmp_path / "c.csv")]) == 1
    assert not (tmp_path / "c.csv").exists()


def test_the_dated_manifest_adds_modified_time_to_five_files_and_leaves_the_first_listing_alone() -> None:
    """DRIVE_MANIFEST_2026-11-12.json is the 10-12 listing plus ``modified_time`` for the 5 files checked in Drive
    metadata on 2026-11-12; the 10-12 file is kept as received (no ``modified_time`` anywhere)."""
    new, old = hist.load_manifest(MANIFEST), hist.load_manifest(FIRST_LISTING)
    assert not any("modified_time" in e for e in old)
    assert [{k: v for k, v in e.items() if k != "modified_time"} for e in new] == old
    stamped = {e["name"]: e["modified_time"] for e in new if "modified_time" in e}
    assert len(stamped) == 5 and all(bd.parse_time(t) is not None for t in stamped.values())
    assert stamped["TLX_S2601_BOTDATA_2026-09-26T082128Z.json"] == "2026-09-26T08:21:37.391Z"  # equal to its createdTime
    served = hist.published(new)
    assert served["RKV_S2601_BOTDATA_2026-10-02T183710Z.json"].created == at("2026-10-02T18:40:42.439Z")
    assert served["UMAC_S2601_BOTDATA_2026-09-29T010105Z.json"].created == at("2026-09-29T01:09:39.736Z")  # no modified_time


@pytest.mark.skipif(not (REAL_ARCHIVE / "manifest.jsonl").exists(), reason="the BOT DATA archive is on the operator's Mac")
def test_the_real_archive_matches_the_dated_listing_and_serves_each_run_at_its_later_time_not_before() -> None:
    """All 16 listed files match archived bytes (name and size). Over the real archive, with the 2026-11-12 listing,
    each run is not served 1 microsecond before the later of its createdTime and its listed ``modified_time``, and is
    served (or set aside as a superseded rerun) at that time. For the 4 files with a later version, the listed
    ``modified_time`` equals the archived file's mtime. It does not check the 11 files whose modifiedTime was not read
    from Drive: for them the time is createdTime (INFERRED from the archive's mtime)."""
    files = hist.load_manifest(MANIFEST)
    listed = {str(e["name"]): e for e in files}
    matches, problems = dm.match_archive(files, REAL_ARCHIVE, CAL)
    assert len(matches) == 16 and all(m.matched for m in matches) and problems == []
    provider = FileResearchProvider(REAL_ARCHIVE, published=hist.published(files))
    one_us = dt.timedelta(microseconds=1)
    later = 0
    for m in matches:
        modified = bd.parse_time(listed[m.file_name].get("modified_time"))
        from_time = max(m.created, modified) if modified else m.created
        if m.modified_after_create_s > dm.MODIFIED_AFTER_SECONDS:
            later += 1
            assert modified == m.source_mtime and from_time > m.created, m.file_name
        before = {c.file_name for c in provider.candidates(from_time - one_us)}
        assert m.file_name not in before, m.file_name
        now = {c.file_name for c in provider.candidates(from_time)} | {r.file_name for r in provider.set_aside}
        assert m.file_name in now, m.file_name
    assert later == 4
    assert provider.unrecorded == []


def test_the_committed_2026_11_12_tables_agree_with_the_listing() -> None:
    """The tables built from the real archive on 2026-11-12: 16 matched entries (4 modified after creation, none of
    which changes the close it feeds), and a run history with the same Drive times as the 2026-10-29 rebuild."""
    import csv
    folder = MANIFEST.parent
    match = list(csv.DictReader((folder / "ARCHIVE_MATCH_2026-11-12.csv").open(encoding="utf-8")))
    assert [r["file_name"] for r in match] == [str(e["name"]) for e in hist.load_manifest(MANIFEST)]
    assert {r["status"] for r in match} == {"MATCHED_NAME_SIZE"}
    late = [r for r in match if float(r["modified_after_create_s"]) > dm.MODIFIED_AFTER_SECONDS]
    assert len(late) == 4 and all(r["first_decision_created"] == r["first_decision_modified"] for r in match)
    runs = {r["file_name"]: r for r in csv.DictReader((folder / "RUN_HISTORY_2026-11-12.csv").open(encoding="utf-8"))}
    before = {r["file_name"]: r for r in csv.DictReader(
        (folder / "RUN_HISTORY_2026-10-12_REBUILT_2026-10-29.csv").open(encoding="utf-8"))}
    assert runs.keys() == before.keys() and all(r["contract"] == "ok" for r in runs.values())
    assert all(runs[n]["known_at_utc"] == before[n]["known_at_utc"] and runs[n]["sha256"] == m["sha256"]
               for m in match for n in [m["file_name"]])
