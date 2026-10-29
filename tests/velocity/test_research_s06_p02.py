"""S06-P02: Juno's review (docs/reviews/S06-P02_REVIEW_2026-10-15.md), must-fix 1 and should-fix 3 to 9.

1. One writer for first-seen times (P03-10): the mirror records them under a lock, on the wall clock only (it takes no
   clock: round 2, must-fix 1), never behind the newest record; the provider only reads, and a file with no record
   is invisible and listed.
3. One unreadable folder entry does not stop the feed (READ_ERROR).
4. A rejected newer run of the same company puts NEWER_RUN_REJECTED on the older run that is served.
5. Naive clocks are refused (the writer's).
7. Every known file that cannot be used is listed, whatever time it claims; a bad record leaves a file unrecorded.
8. The price basis reads the price's time against the session, and whole words.
9. One test per surviving mutant (M02, M09, M10, M14, M26, M31, M32, M34; M12 is in test_research_requests.py).
"""

from __future__ import annotations

import datetime as dt
import inspect
import json
import os
import subprocess
import sys
import threading
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

import pytest

from test_botdata import TEMPLATE, airo, arrive, listed, mirror_at
from velocity.research import archive, jsonl
from velocity.research.archive import LEGACY_ARRIVALS, MANIFEST, first_seen, mirror
from velocity.research.provider import FileResearchProvider, price_basis

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
SEEN = dt.datetime(2026, 10, 9, 21, 0, tzinfo=UTC)
AIRO_ID = "20261008T012535Z_AIRO_S2601"


def report(ticker: str = "AIRO", generated: str = "2026-10-08T01:25:35Z", *, isin: str | None = None,
           change: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    data = airo()
    stamp = generated.replace("-", "").replace(":", "")
    data["run"].update(run_id=f"{stamp}_{ticker}_S2601", generated_at_utc=generated, source_cutoff_utc=None)
    data["instrument"].update(ticker=ticker, isin=isin, company_name=f"{ticker} Holdings Inc")
    if change:
        change(data)
    return data


def put(folder: Path, data: dict[str, Any], name: str | None = None) -> str:
    stamp = data["run"]["run_id"].split("_")[0]
    name = name or f"BOT_DATA_{data['instrument']['ticker']}_S2601_v1.4.2_{stamp}.json"
    (folder / name).write_text(json.dumps(data), encoding="utf-8")
    return name


def snapshot(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if p.is_file()}


def ids(found: list) -> list[str]:
    return [c.run_id for c in found]


# --------------------------------------------------------------------------- must-fix 1: one writer


def test_candidates_write_nothing_and_never_call_the_writer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(tmp_path, report())
    arrive(tmp_path, SEEN)
    before = snapshot(tmp_path)

    def no_writes(*args: object, **kwargs: object) -> None:
        raise AssertionError("the provider wrote")

    monkeypatch.setattr(jsonl, "append_lines", no_writes)
    monkeypatch.setattr(archive, "append_lines", no_writes)
    provider = FileResearchProvider(tmp_path)
    for as_of in (SEEN - dt.timedelta(days=400), SEEN, SEEN + dt.timedelta(hours=1), SEEN + dt.timedelta(days=4000)):
        provider.candidates(as_of)
    assert ids(provider.candidates(SEEN)) == [AIRO_ID]
    assert snapshot(tmp_path) == before  # byte-identical, and no new file (no lock, no temp, no arrivals.json)


def test_a_read_only_folder_works(tmp_path: Path) -> None:
    put(tmp_path, report())
    arrive(tmp_path, SEEN)
    paths = [*tmp_path.iterdir(), tmp_path]
    for p in paths:
        p.chmod(0o555 if p.is_dir() else 0o444)
    try:
        assert ids(FileResearchProvider(tmp_path).candidates(SEEN)) == [AIRO_ID]
    finally:
        for p in paths:
            p.chmod(0o755 if p.is_dir() else 0o644)


def test_the_provider_has_no_clock_to_stamp_with(tmp_path: Path) -> None:
    with pytest.raises(TypeError):
        FileResearchProvider(tmp_path, clock=lambda: SEEN)  # type: ignore[call-arg]


def test_an_unrecorded_file_is_invisible_and_listed(tmp_path: Path) -> None:
    put(tmp_path, report())
    arrive(tmp_path, SEEN)
    late = put(tmp_path, report("PACB", "2026-10-09T11:00:00Z"))  # in the folder, not yet recorded by the mirror
    provider = FileResearchProvider(tmp_path)
    assert ids(provider.candidates(SEEN + dt.timedelta(days=1))) == [AIRO_ID]
    assert provider.unrecorded == [late] and provider.rejected == []
    assert not (tmp_path / LEGACY_ARRIVALS).exists()


def test_a_published_time_needs_no_record(tmp_path: Path) -> None:
    name = put(tmp_path, report())
    uploaded = dt.datetime(2026, 10, 8, 1, 28, 29, tzinfo=UTC)
    provider = FileResearchProvider(tmp_path, published=listed(tmp_path, {name: uploaded}))
    assert [c.known_at for c in provider.candidates(SEEN)] == [uploaded] and provider.unrecorded == []


def test_readers_in_parallel_never_change_a_record(tmp_path: Path) -> None:
    for n in range(5):
        put(tmp_path, report(f"T{n}", f"2026-10-0{n + 1}T00:00:00Z"))
    arrive(tmp_path, SEEN)
    before = snapshot(tmp_path)
    errors: list[BaseException] = []

    def read() -> None:
        try:
            for hours in range(30):
                FileResearchProvider(tmp_path).candidates(SEEN + dt.timedelta(hours=hours))
        except BaseException as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=read) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and snapshot(tmp_path) == before


def test_two_mirror_processes_record_each_file_once(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    for n in range(40):
        put(src, report(f"T{n}", f"2026-10-01T00:{n:02d}:00Z"))
    code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
            "from velocity.research.archive import mirror; mirror(Path(sys.argv[2]), Path(sys.argv[3]))")
    runs = [subprocess.Popen([sys.executable, "-c", code, str(ROOT), str(src), str(arc)]) for _ in range(3)]
    assert [p.wait(timeout=120) for p in runs] == [0, 0, 0]
    lines = (arc / MANIFEST).read_text(encoding="utf-8").splitlines()
    entries = [json.loads(line) for line in lines]
    assert len(entries) == 40 == len({e["sha256"] for e in entries})  # one record per file, none lost or doubled
    assert sorted(p.name for p in arc.glob("*.json")) == sorted(p.name for p in src.glob("*.json"))  # no __ copies
    seen, problems = first_seen(arc)
    assert len(seen) == 40 and problems == []


def test_a_second_writer_waits_for_the_lock_then_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(tmp_path, report())
    monkeypatch.setattr(jsonl, "LOCK_WAIT_SECONDS", 0.2)
    with jsonl.locked(tmp_path / MANIFEST):
        with pytest.raises(jsonl.LockBusy):
            mirror_at(None, tmp_path, lambda: SEEN)
    assert not (tmp_path / MANIFEST).exists()
    mirror_at(None, tmp_path, lambda: SEEN)  # free again
    assert len(first_seen(tmp_path)[0]) == 1


def test_the_writer_refuses_a_naive_time_and_a_clock_set_back(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    put(src, report())
    with pytest.raises(ValueError, match="clock"):
        mirror_at(src, arc, lambda: dt.datetime(2026, 10, 9, 21, 0))  # naive (ADR-008)
    assert list(arc.glob("*.json")) == [] and not (arc / MANIFEST).exists()  # refused before anything was copied
    mirror_at(src, arc, lambda: SEEN)
    put(src, report("PACB", "2026-10-09T11:00:00Z"))
    manifest = (arc / MANIFEST).read_bytes()
    with pytest.raises(ValueError, match="before the archive's newest record"):
        mirror_at(src, arc, lambda: dt.datetime(2026, 9, 1, 20, 0, tzinfo=UTC))  # a system clock set back
    assert (arc / MANIFEST).read_bytes() == manifest and len(list(arc.glob("*.json"))) == 1


def test_files_are_stamped_after_their_copy_with_the_clock_of_that_moment(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    for n in range(3):
        put(src, report(f"T{n}", f"2026-10-0{n + 1}T00:00:00Z"))
    ticks = iter(SEEN + dt.timedelta(seconds=s) for s in range(100))
    mirror_at(src, arc, lambda: next(ticks))
    stamps = sorted(first_seen(arc)[0].values())
    assert stamps == [SEEN + dt.timedelta(seconds=s) for s in (1, 2, 3)]  # tick 0 checks the clock before any copy


def test_a_file_in_the_archive_without_a_record_is_recorded_at_the_next_run(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    put(src, report())
    mirror_at(src, arc, lambda: SEEN)
    stray = put(arc, report("PACB", "2026-10-09T11:00:00Z"))  # put there by hand, or copied by a run that stopped
    later = SEEN + dt.timedelta(hours=2)
    result = mirror_at(src, arc, lambda: later)
    assert result.adopted == [stray] and result.copied == [] and result.already == 1
    assert sorted(first_seen(arc)[0].values()) == [SEEN, later]  # later than the truth, never earlier


def test_a_torn_manifest_line_is_skipped_and_the_next_record_is_kept_whole(tmp_path: Path) -> None:
    put(tmp_path, report())
    arrive(tmp_path, SEEN)
    with (tmp_path / MANIFEST).open("ab") as fh:
        fh.write(b'{"sha256": "ab')  # a crash mid-write
    put(tmp_path, report("PACB", "2026-10-09T11:00:00Z"))
    arrive(tmp_path, SEEN + dt.timedelta(hours=1))
    lines = (tmp_path / MANIFEST).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3 and lines[1] == '{"sha256": "ab'
    seen, problems = first_seen(tmp_path)
    assert len(seen) == 2 and problems == [f"{MANIFEST} line 2: not valid JSON (Unterminated string starting at: "
                                           f"line 1 column 12 (char 11)); skipped"]
    provider = FileResearchProvider(tmp_path)
    assert len(provider.candidates(SEEN + dt.timedelta(hours=2))) == 2 and provider.problems == problems


def test_the_old_arrivals_file_is_kept_as_evidence_and_never_used(tmp_path: Path) -> None:
    name = put(tmp_path, report())
    digest = archive.sha256(tmp_path / name)
    legacy = json.dumps({digest: "2026-09-01T20:00:00Z"}).encode()  # a replay clock's early time (review, probe a)
    (tmp_path / LEGACY_ARRIVALS).write_bytes(legacy)
    provider = FileResearchProvider(tmp_path)
    assert provider.candidates(SEEN) == [] and provider.unrecorded == [name]  # its time is not trusted
    result = mirror_at(None, tmp_path, lambda: SEEN)
    assert result.adopted == [name] and (tmp_path / LEGACY_ARRIVALS).read_bytes() == legacy
    assert [c.known_at for c in provider.candidates(SEEN)] == [SEEN]
    assert provider.rejected == [] and provider.unrecorded == []  # M10: arrivals.json is never read as a report


def test_the_earliest_valid_record_wins(tmp_path: Path) -> None:
    name = put(tmp_path, report())
    digest = archive.sha256(tmp_path / name)
    lines = [{"sha256": digest, "archived_at": "2026-10-09T22:00:00+00:00"},
             {"sha256": digest, "archived_at": "2026-10-09T21:00:00Z"},
             {"sha256": digest, "archived_at": "2026-10-09T23:00:00Z"}]  # neither the first nor the last
    (tmp_path / MANIFEST).write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    assert first_seen(tmp_path) == ({digest: SEEN}, [])


@pytest.mark.parametrize("bad", ["2026-10-09T21:00:00", "yesterday", 1760043600, None])
def test_a_record_with_a_bad_time_leaves_the_file_unrecorded_and_listed(tmp_path: Path, bad: object) -> None:
    """Should-fix 7: such a report used to vanish from every list."""
    name = put(tmp_path, report())
    digest = archive.sha256(tmp_path / name)
    (tmp_path / MANIFEST).write_text(json.dumps({"sha256": digest, "archived_at": bad}) + "\n", encoding="utf-8")
    provider = FileResearchProvider(tmp_path)
    assert provider.candidates(SEEN) == [] and provider.unrecorded == [name]
    assert provider.problems == [f"{MANIFEST} line 1: no valid sha256 and archived_at (a time with a zone); skipped"]


def test_a_file_whose_only_record_is_unusable_is_recorded_again(tmp_path: Path) -> None:
    """The writer and the readers parse the manifest by one rule (review of this fix, finding 1)."""
    name = put(tmp_path, report())
    digest = archive.sha256(tmp_path / name)
    (tmp_path / MANIFEST).write_text(json.dumps({"sha256": digest, "archived_at": "2026-10-09T20:00:00",
                                                 "file": name}) + "\n", encoding="utf-8")  # no zone
    assert FileResearchProvider(tmp_path).candidates(SEEN) == []
    assert mirror_at(None, tmp_path, lambda: SEEN).adopted == [name]
    assert [c.known_at for c in FileResearchProvider(tmp_path).candidates(SEEN)] == [SEEN]


def test_an_unusable_future_line_does_not_stop_the_mirror(tmp_path: Path) -> None:
    put(tmp_path, report())
    (tmp_path / MANIFEST).write_text(json.dumps({"sha256": "x", "archived_at": "2099-01-01T00:00:00Z"}) + "\n",
                                     encoding="utf-8")
    result = mirror_at(None, tmp_path, lambda: SEEN)
    assert len(result.adopted) == 1 and any("line 1" in w for w in result.warnings)


def test_a_clock_behind_the_newest_record_stops_the_script_cleanly(tmp_path: Path) -> None:
    from velocity.research.archive import ClockBehind
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    put(src, report())
    mirror_at(src, arc, lambda: dt.datetime(2099, 1, 1, tzinfo=UTC))  # a record written while the clock ran ahead
    with pytest.raises(ClockBehind, match="check the system clock"):
        mirror_at(src, arc, lambda: SEEN)


def _archive_last_recorded_on_10_08(tmp_path: Path) -> tuple[Path, Path]:
    """An archive whose newest record is 2026-10-08 (written by hand, without the mirror), and an empty source."""
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir(), arc.mkdir()
    name = put(arc, report())
    record = {"sha256": archive.sha256(arc / name), "file": name, "archived_at": "2026-10-08T02:00:00Z"}
    (arc / MANIFEST).write_text(json.dumps(record) + "\n", encoding="utf-8")
    return src, arc


def test_the_mirror_takes_no_clock_so_a_replay_never_records_a_first_seen_time(tmp_path: Path) -> None:
    """Round 2, must-fix 1 (docs/reviews/S06-P02_REVIEW_ROUND2_2026-10-28.md, Juno's probe_clock c). The archive's
    newest record is 2026-10-08 and PACB reaches the source later. A replay's clock of 2026-10-20 (after that record,
    so not "behind") was accepted and recorded PACB as first seen on 10-20, and candidates(10-21) served it. The mirror
    now takes no clock: no replay clock can be handed to it, and PACB is stamped with the wall clock."""
    src, arc = _archive_last_recorded_on_10_08(tmp_path)
    pacb = put(src, report("PACB", "2026-10-09T11:00:00Z"))
    before = snapshot(arc)

    def replay() -> dt.datetime:
        return dt.datetime(2026, 10, 20, 12, 0, tzinfo=UTC)

    assert list(inspect.signature(mirror).parameters) == ["source", "archive"]  # no clock, no way back in
    with pytest.raises(TypeError):
        mirror(src, arc, replay)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        mirror(src, arc, clock=replay)  # type: ignore[call-arg]
    assert snapshot(arc) == before  # nothing copied, nothing recorded
    start = dt.datetime.now(UTC)
    mirror(src, arc)
    end = dt.datetime.now(UTC)
    assert start <= first_seen(arc)[0][archive.sha256(arc / pacb)] <= end  # the wall clock's time, not the replay's
    served = FileResearchProvider(arc).candidates(dt.datetime(2026, 10, 21, tzinfo=UTC))
    assert "PACB" not in [c.ticker for c in served]


def test_an_empty_archive_takes_no_clock_either(tmp_path: Path) -> None:
    """Round 2, must-fix 1: with no record there was no floor, so any aware clock was accepted, past or future."""
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    name = put(src, report())
    for at in (dt.datetime(2026, 3, 2, tzinfo=UTC), dt.datetime(2026, 10, 20, 12, 0, tzinfo=UTC)):
        with pytest.raises(TypeError):
            mirror(src, arc, lambda at=at: at)  # type: ignore[call-arg]
        with pytest.raises(TypeError):
            mirror(src, arc, clock=lambda at=at: at)  # type: ignore[call-arg]
    assert not arc.exists()  # nothing was created, copied or recorded
    start = dt.datetime.now(UTC)
    mirror(src, arc)
    end = dt.datetime.now(UTC)
    assert start <= first_seen(arc)[0][archive.sha256(arc / name)] <= end


def test_a_copy_stopped_midway_never_leaves_a_partial_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    name = put(src, report())

    def stop(*args: object) -> None:
        raise KeyboardInterrupt  # the process stops between the copy and the rename

    monkeypatch.setattr(archive.os, "replace", stop)
    with pytest.raises(KeyboardInterrupt):
        mirror_at(src, arc, lambda: SEEN)
    assert list(arc.glob("*.json")) == []  # only a hidden .part file, which no reader lists
    monkeypatch.undo()
    result = mirror_at(src, arc, lambda: SEEN)
    assert result.copied == [name] and result.adopted == [] and result.renamed == []


def test_a_copy_that_does_not_match_its_hash_is_never_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir()
    name = put(src, report())
    monkeypatch.setattr(archive.shutil, "copyfile", lambda a, b: Path(b).write_bytes(b"{garbled"))
    result = mirror_at(src, arc, lambda: SEEN)
    assert result.copied == [] and result.warnings == [f"{name}: the copy did not match its hash; not archived"]
    assert sorted(p.name for p in arc.iterdir()) == ["manifest.jsonl.lock"]  # no copy, no .part, no record


def test_the_same_bytes_under_another_name_are_not_recorded_twice(tmp_path: Path) -> None:
    name = put(tmp_path, report())
    arrive(tmp_path, SEEN)
    (tmp_path / "copy_of_airo.json").write_bytes((tmp_path / name).read_bytes())
    assert mirror_at(None, tmp_path, lambda: SEEN + dt.timedelta(hours=1)).adopted == []
    assert len((tmp_path / MANIFEST).read_text(encoding="utf-8").splitlines()) == 1


def test_a_listed_file_is_not_hashed_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(tmp_path, report())
    arrive(tmp_path, SEEN)
    hashed: list[str] = []
    real = archive.sha256
    monkeypatch.setattr(archive, "sha256", lambda p: hashed.append(p.name) or real(p))
    mirror_at(None, tmp_path, lambda: SEEN)
    assert hashed == []


def test_a_stalled_mirror_is_logged_once(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    late = put(tmp_path, report())
    provider = FileResearchProvider(tmp_path)
    with caplog.at_level("WARNING", logger="velocity.research.provider"):
        for _ in range(3):
            provider.candidates(SEEN)
    notes = [r.getMessage() for r in caplog.records if "no first-seen record" in r.getMessage()]
    assert len(notes) == 1 and late in notes[0]


def test_a_missing_folder_says_so(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="research folder not found"):
        FileResearchProvider(tmp_path / "unmounted").candidates(SEEN)


# --------------------------------------------------------------------------- should-fix 3: unreadable entries


def _airo_and(tmp_path: Path, make_bad: Callable[[Path], str]) -> FileResearchProvider:
    put(tmp_path, report())
    arrive(tmp_path, SEEN)
    bad = make_bad(tmp_path)
    provider = FileResearchProvider(tmp_path)
    assert ids(provider.candidates(SEEN)) == [AIRO_ID]  # the valid run is still served
    assert [(r.file_name, {i.code for i in r.issues}) for r in provider.rejected] == [(bad, {"READ_ERROR"})]
    return provider


def test_a_folder_named_like_a_report_is_listed(tmp_path: Path) -> None:
    def folder(path: Path) -> str:
        (path / "folder.json").mkdir()
        return "folder.json"
    _airo_and(tmp_path, folder)


def test_a_dangling_link_is_listed(tmp_path: Path) -> None:
    def dangling(path: Path) -> str:
        os.symlink(path / "gone.json", path / "BOT_DATA_PACB_S2601_v1.4.2_20261009T110000Z.json")
        return "BOT_DATA_PACB_S2601_v1.4.2_20261009T110000Z.json"
    _airo_and(tmp_path, dangling)


def test_a_file_removed_between_the_listing_and_the_read_is_listed(tmp_path: Path,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    name = "BOT_DATA_PACB_S2601_v1.4.2_20261009T110000Z.json"
    real_glob = Path.glob

    def glob_then_delete(self: Path, pattern: str):  # type: ignore[no-untyped-def]
        found = list(real_glob(self, pattern))
        (tmp_path / name).unlink(missing_ok=True)  # the mirror removed a bad copy just after the listing
        return iter(found)

    def removed(path: Path) -> str:
        put(path, report("PACB", "2026-10-09T11:00:00Z"), name)
        monkeypatch.setattr(Path, "glob", glob_then_delete)
        return name
    _airo_and(tmp_path, removed)


# --------------------------------------------------------------------------- should-fix 4: newer run rejected


def _older_buy_newer_bad(tmp_path: Path, change: Callable[[dict[str, Any]], None] | None,
                         raw: bytes | None = None) -> tuple[FileResearchProvider, str]:
    put(tmp_path, report("PACB", "2026-10-01T00:00:00Z", isin="US69404D1081",
                         change=lambda d: d["scores"].update(verdict="BUY")))
    arrive(tmp_path, dt.datetime(2026, 10, 1, 1, tzinfo=UTC))
    newer = report("PACB", "2026-10-08T00:00:00Z", isin="US69404D1081", change=change)
    name = put(tmp_path, newer)
    if raw is not None:
        (tmp_path / name).write_bytes(raw)
    arrive(tmp_path, dt.datetime(2026, 10, 8, 1, tzinfo=UTC))
    return FileResearchProvider(tmp_path), name


def test_a_rejected_newer_run_is_flagged_on_the_older_run_served(tmp_path: Path) -> None:
    provider, newer = _older_buy_newer_bad(tmp_path, lambda d: d["scores"].update(verdict="AVOID",
                                                                                    gem_score_0_100="40"))
    before = provider.candidates(dt.datetime(2026, 10, 7, tzinfo=UTC))[0]
    assert "NEWER_RUN_REJECTED" not in before.warnings  # not known yet: no look-ahead
    served = provider.candidates(dt.datetime(2026, 10, 9, tzinfo=UTC))[0]
    assert served.verdict == "BUY" and "NEWER_RUN_REJECTED" in served.warnings and served.newer_rejected == (newer,)


def test_a_newer_run_in_a_run_id_conflict_is_flagged(tmp_path: Path) -> None:
    provider, newer = _older_buy_newer_bad(tmp_path, None)
    data = json.loads((tmp_path / newer).read_text())
    data["scores"]["gem_score_0_100"] = 70  # a corrected file that kept the run_id
    copy = put(tmp_path, data, newer.replace(".json", "_fix.json"))
    arrive(tmp_path, dt.datetime(2026, 10, 8, 2, tzinfo=UTC))
    served = provider.candidates(dt.datetime(2026, 10, 9, tzinfo=UTC))[0]
    assert served.run_id.startswith("20261001") and served.newer_rejected == tuple(sorted((newer, copy)))


def test_a_newer_run_from_a_fast_clock_is_flagged(tmp_path: Path) -> None:
    """Stock Bro's clock 3 hours fast: the run claims a time after Velocity first had it (BAD_TIME)."""
    provider, newer = _older_buy_newer_bad(tmp_path, lambda d: d["run"].update(generated_at_utc="2026-10-08T04:00:00Z"))
    served = provider.candidates(dt.datetime(2026, 10, 9, tzinfo=UTC))[0]
    assert served.newer_rejected == (newer,)
    assert {i.code for r in provider.rejected for i in r.issues if i.error} == {"BAD_TIME"}


def test_an_unreadable_newer_run_is_flagged_by_its_file_name(tmp_path: Path) -> None:
    provider, newer = _older_buy_newer_bad(tmp_path, None, raw=b"{broken")
    assert provider.candidates(dt.datetime(2026, 10, 9, tzinfo=UTC))[0].newer_rejected == (newer,)


def test_an_unreadable_entry_is_never_flagged_as_a_newer_run(tmp_path: Path) -> None:
    """A file that cannot be read has no known time, so a replay could not know whether it was there yet."""
    put(tmp_path, report("PACB", "2026-10-01T00:00:00Z"))
    arrive(tmp_path, dt.datetime(2026, 10, 1, 1, tzinfo=UTC))
    os.symlink(tmp_path / "gone.json", tmp_path / "BOT_DATA_PACB_S2601_v1.4.2_20261008T000000Z.json")
    provider = FileResearchProvider(tmp_path)
    assert provider.candidates(dt.datetime(2026, 10, 9, tzinfo=UTC))[0].newer_rejected == ()
    assert [{i.code for i in r.issues} for r in provider.rejected] == [{"READ_ERROR"}]


def test_a_rejected_run_of_another_framework_is_not_flagged(tmp_path: Path) -> None:
    """Runs replace each other only within one company and framework (review of this fix, finding 6)."""
    put(tmp_path, report("PACB", "2026-10-01T00:00:00Z", isin="US69404D1081"))
    newer = report("PACB", "2026-10-08T00:00:00Z", isin="US69404D1081",
                   change=lambda d: d["scores"].update(gem_score_0_100="40"))
    newer["run"].update(framework="S2602", run_id="20261008T000000Z_PACB_S2602")
    put(tmp_path, newer, "BOT_DATA_PACB_S2602_v1.4.2_20261008T000000Z.json")
    arrive(tmp_path, dt.datetime(2026, 10, 8, 1, tzinfo=UTC))
    provider = FileResearchProvider(tmp_path)
    assert provider.candidates(dt.datetime(2026, 10, 9, tzinfo=UTC))[0].newer_rejected == ()
    assert len(provider.rejected) == 1


def test_older_and_other_companies_rejected_runs_are_not_flagged(tmp_path: Path) -> None:
    put(tmp_path, report("PACB", "2026-09-30T00:00:00Z", isin="US69404D1081",
                         change=lambda d: d["scores"].update(gem_score_0_100="40")))  # older and rejected
    put(tmp_path, report("PACB", "2026-10-01T00:00:00Z", isin="US69404D1081"))
    put(tmp_path, report("TLX", "2026-10-01T00:00:00Z", isin="AU000000TLX2"))
    put(tmp_path, report("TLX", "2026-10-02T00:00:00Z", isin="DE000TLX1005",  # newer, but another company
                         change=lambda d: d["scores"].update(gem_score_0_100="40")))
    arrive(tmp_path, dt.datetime(2026, 10, 3, tzinfo=UTC))
    provider = FileResearchProvider(tmp_path)
    found = provider.candidates(dt.datetime(2026, 10, 4, tzinfo=UTC))
    assert len(found) == 2 and all(c.newer_rejected == () and "NEWER_RUN_REJECTED" not in c.warnings for c in found)
    assert len(provider.rejected) == 2


# --------------------------------------------------------------------------- should-fix 7: rejected lists


def test_a_report_dated_far_in_the_future_is_listed_as_soon_as_it_is_known(tmp_path: Path) -> None:
    name = put(tmp_path, report("AIRO", "2062-10-08T01:25:35Z"))
    arrive(tmp_path, SEEN)
    provider = FileResearchProvider(tmp_path)
    assert provider.candidates(SEEN - dt.timedelta(seconds=1)) == [] and provider.rejected == []  # not known yet
    assert provider.candidates(SEEN) == []
    assert [(r.file_name, {i.code for i in r.issues if i.error}) for r in provider.rejected] == [(name, {"BAD_TIME"})]


def test_rejected_holds_no_set_aside_run(tmp_path: Path) -> None:
    """M26: compare the files, not only the error codes."""
    early = put(tmp_path, report("PACB", "2026-10-05T00:13:36Z"))
    put(tmp_path, report("PACB", "2026-10-05T03:14:16Z"))
    bad = put(tmp_path, report("DFLI", "2026-10-05T18:55:00Z",
                               change=lambda d: d["run"].update(do_not_treat_as_direct_order=False)))
    arrive(tmp_path, dt.datetime(2026, 10, 6, tzinfo=UTC))
    provider = FileResearchProvider(tmp_path)
    provider.candidates(dt.datetime(2026, 10, 6, tzinfo=UTC))
    assert [r.file_name for r in provider.rejected] == [bad]
    assert [r.file_name for r in provider.set_aside] == [early]


# --------------------------------------------------------------------------- should-fix 8: price basis


@pytest.mark.parametrize("text, basis", [
    ("Closing price delivered by FMP", "CLOSE"),           # "live" inside "delivered"
    ("Olive Garden parent quote at close", "CLOSE"),       # "live" inside "Olive"
    ("Oct 7 close (not live)", "CLOSE"),                   # a negated intraday word
    ("Price as disclosed in the 10-Q", None),              # "clos" inside "disclosed"
    ("real time", "INTRADAY"), ("Realtime", "INTRADAY"), ("Pre-market", "INTRADAY"),
    ("After-hours", "INTRADAY"), ("Delayed 15 min", "INTRADAY"),
    ("Full-market Oct 7 closing price via FMP", "CLOSE"), ("Live intraday quote 11:42 ET", "INTRADAY"),
    ("LIVE PRICE ~10:30 PT", "INTRADAY"),
    ("after-hours quote; the close was $5.10", None),      # M14: both kinds of word: unknown, whichever is read first
    ("provider snapshot", None), (None, None), (5, None),
])
def test_price_basis_reads_whole_words(text: object, basis: str | None) -> None:
    assert price_basis(text) == basis


@pytest.mark.parametrize("stamp, text, basis", [
    ("2026-10-07T17:42:00Z", None, "INTRADAY"),            # 13:42 New York, inside the session
    ("2026-10-07T20:00:00Z", None, "CLOSE"),               # the close itself
    ("2026-10-07T16:00:00-04:00", "provider snapshot", "CLOSE"),
    ("2026-10-07T23:30:00Z", None, None),                  # after hours: the time alone does not say
    ("2026-10-11T15:00:00Z", None, None),                  # a Sunday
    ("2026-10-07T17:42:00Z", "Oct 7 closing price", None),  # the time and the words disagree
    ("2026-10-07T20:00:00Z", "Oct 7 closing price", "CLOSE"),
    ("2026-10-07T23:30:00Z", "After-hours", "INTRADAY"),
    ("2026-10-07T17:42:00", "Oct 7 closing price", "CLOSE"),  # a time without a zone is not read
])
def test_price_basis_reads_the_prices_time_against_the_session(stamp: str, text: str | None,
                                                               basis: str | None) -> None:
    assert price_basis(text, stamp) == basis


def test_the_candidate_keeps_the_prices_time_and_the_evidence_cutoff(tmp_path: Path) -> None:
    def snap(d: dict[str, Any]) -> None:
        d["market_snapshot"].update(price_timestamp_utc="2026-10-07T20:00:00Z", price_basis=None)
        d["run"]["source_cutoff_utc"] = "2026-10-07T23:59:59Z"
    put(tmp_path, report(change=snap))
    arrive(tmp_path, SEEN)
    c = FileResearchProvider(tmp_path).candidates(SEEN)[0]
    assert c.price_basis == "CLOSE" and c.price_timestamp == dt.datetime(2026, 10, 7, 20, tzinfo=UTC)
    assert c.source_cutoff == dt.datetime(2026, 10, 7, 23, 59, 59, tzinfo=UTC)


# --------------------------------------------------------------------------- should-fix 9: surviving mutants


def test_m02_a_run_inside_the_clock_tolerance_waits_for_its_own_time(tmp_path: Path) -> None:
    put(tmp_path, report("AIRO", "2026-10-09T21:03:00Z"))  # 3 minutes after Velocity had it: within the 5 allowed
    arrive(tmp_path, SEEN)
    provider = FileResearchProvider(tmp_path)
    assert provider.candidates(SEEN) == [] and provider.rejected == []  # not generated yet at that moment
    assert ids(provider.candidates(SEEN + dt.timedelta(minutes=3))) == ["20261009T210300Z_AIRO_S2601"]


def test_m09_the_template_is_not_read_as_a_report(tmp_path: Path) -> None:
    (tmp_path / TEMPLATE.name).write_bytes(TEMPLATE.read_bytes())
    arrive(tmp_path, SEEN)
    provider = FileResearchProvider(tmp_path)
    assert provider.candidates(SEEN) == [] and provider.rejected == [] and provider.unrecorded == []


def test_m31_the_staleness_knob_is_honoured(tmp_path: Path) -> None:
    put(tmp_path, report("AIRO", "2026-10-01T00:00:00Z"))
    arrive(tmp_path, dt.datetime(2026, 10, 1, 1, tzinfo=UTC))
    at = dt.datetime(2026, 10, 9, tzinfo=UTC)  # 8 days old
    assert len(FileResearchProvider(tmp_path).candidates(at)) == 1
    assert FileResearchProvider(tmp_path, stale_days=7).candidates(at) == []


def test_m32_the_candidates_isin_is_normalized(tmp_path: Path) -> None:
    put(tmp_path, report(isin=" us0094221068 "))
    arrive(tmp_path, SEEN)
    c = FileResearchProvider(tmp_path).candidates(SEEN)[0]
    assert c.isin == "US0094221068" == c.company_key


def test_m34_two_companies_generated_at_the_same_moment_are_ordered_by_run_id(tmp_path: Path) -> None:
    for ticker in ("AAAA", "ZZZZ", "MMMM"):
        put(tmp_path, report(ticker, "2026-10-08T01:00:00Z"))
    arrive(tmp_path, SEEN)
    assert [c.ticker for c in FileResearchProvider(tmp_path).candidates(SEEN)] == ["ZZZZ", "MMMM", "AAAA"]


def test_scores_stay_decimal(tmp_path: Path) -> None:
    put(tmp_path, report())
    arrive(tmp_path, SEEN)
    assert FileResearchProvider(tmp_path).candidates(SEEN)[0].gem_10 == Decimal("6.285")
