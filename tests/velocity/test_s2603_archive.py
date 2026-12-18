"""S2603 mirror (S06-P14 task 1): byte-exact copies, hashes and wall-clock first-seen times, by archive.py's rules.
Made-up fixtures in tmp_path only (the report builder is test_s2603's); no network."""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import threading
from pathlib import Path
from typing import Any, Callable
from unittest import mock

import pytest

from test_s2603 import report
from velocity.research import s2603, s2603_archive as sa
from velocity.research.archive import first_seen
from velocity.research.jsonl import LockBusy, locked

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 18, 9, 30, tzinfo=UTC)
FOLDER = "S2603 ZZZZ 2026-12-10 v1.0.3 Research"


def mirror_at(source: Path | None, archive: Path, clock: Callable[[], dt.datetime]) -> sa.MirrorResult:
    """Run the mirror with ``clock`` standing in for the wall clock (tests only: ``mirror`` takes no clock)."""
    with mock.patch.object(sa, "utc_now", clock):
        return sa.mirror(source, archive)


def put(source: Path, folder: str, name: str, content: object) -> Path:
    path = source / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else json.dumps(content).encode())
    return path


def run_folder(source: Path, folder: str = FOLDER, ticker: str = "ZZZZ", **over: Any) -> None:
    put(source, folder, f"{ticker}_S2603_TYPED_REPORT.json", report(**over))
    put(source, folder, f"{ticker}_S2603_QM_AUDIT.json", {"qm": ticker})
    put(source, folder, f"{ticker}_S2603_POSTPUBLICATION_RECEIPT.json", {"receipt": ticker})


def manifest(archive: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in (archive / "manifest.jsonl").read_text().splitlines()]


def test_the_kept_kinds_and_the_names() -> None:
    kinds = {"A_TYPED_REPORT.json": "typed_report", "A_TYPED_REPORT_READBACK.json": "typed_report",
             "A_QM_AUDIT.json": "qm_audit", "A_QM_AUDIT_READBACK.json": "qm_audit",
             "A_v1.0.3_POSTPUBLICATION_RECEIPT_2026-11-18.json": "receipt", "A.pdf": None, "model_input.json": None,
             "publication_receipt.json": None, "A_TYPED_REPORT.pdf": None, ".A_TYPED_REPORT.json.part": None,
             "._A_TYPED_REPORT.json": None, "A_TYPED_REPORT.JSON": "typed_report"}
    assert {name: sa.kind_of(name) for name in kinds} == kinds
    assert sa.archived_name("S2603 NEXT 2026-12-10 v1.0.3 Research", "NEXT_S2603_TYPED_REPORT.json") == (
        "S2603_NEXT_2026-12-10_v1.0.3_Research__NEXT_S2603_TYPED_REPORT.json")
    assert "/" not in sa.archived_name("../a/b — c", "x/y.json") and "__" in sa.archived_name("a", "b.json")


def test_files_are_copied_once_byte_for_byte_with_their_hash_and_folder(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    run_folder(src)
    put(src, FOLDER, "ZZZZ_S2603.pdf", b"%PDF")
    put(src, FOLDER, "model_input.json", {"x": 1})
    put(src, FOLDER, "Icon\r", b"")
    first = mirror_at(src, arc, lambda: NOW)
    assert len(first.copied) == 3 and first.already == 0 and not first.invalid and not first.renamed
    assert sorted(p.name for p in arc.glob("*.json")) == sorted(first.copied)  # no PDF, no model input
    assert not list(arc.glob("*.pdf")) and not list(arc.glob(".*"))
    for name in ("TYPED_REPORT", "QM_AUDIT", "POSTPUBLICATION_RECEIPT"):
        s = next(p for p in (src / FOLDER).iterdir() if name in p.name)
        assert (arc / sa.archived_name(FOLDER, s.name)).read_bytes() == s.read_bytes()  # byte for byte
    entries = {e["kind"]: e for e in manifest(arc)}
    assert set(entries) == {"typed_report", "qm_audit", "receipt"}
    t = entries["typed_report"]
    typed = (src / FOLDER / "ZZZZ_S2603_TYPED_REPORT.json").read_bytes()
    assert t["source_folder"] == FOLDER and t["source_name"] == "ZZZZ_S2603_TYPED_REPORT.json"
    assert t["run_id"] == "S2603_ZZZZ_20261210_R01" and t["ticker"] == "ZZZZ" and t["ok"] is True
    assert t["archived_at"] == NOW.isoformat() and t["is_readback"] is False
    assert t["sha256"] == s2603.read(typed, "x").sha256
    again = mirror_at(src, arc, lambda: NOW + dt.timedelta(hours=1))
    assert again.copied == [] and again.already == 3
    assert len(manifest(arc)) == 3  # nothing appended twice


def test_first_seen_is_the_wall_clock_and_the_earliest_record_is_kept(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    run_folder(src)
    mirror_at(src, arc, lambda: NOW)
    seen, problems = first_seen(arc)
    assert not problems and set(seen.values()) == {NOW}
    run_folder(src, "S2603 YYYY 2026-12-11 v1.0.3 Research", "YYYY", **{"instrument.ticker": "YYYY",
                                                                       "run.run_id": "S2603_YYYY_R01"})
    later = NOW + dt.timedelta(days=1)
    mirror_at(src, arc, lambda: later)
    seen, _ = first_seen(arc)
    assert sorted(set(seen.values())) == [NOW, later]


def test_mirror_takes_no_clock_and_the_real_wall_clock_is_the_default(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    run_folder(src)
    with pytest.raises(TypeError):
        sa.mirror(src, arc, clock=lambda: NOW)  # type: ignore[call-arg]
    before = dt.datetime.now(UTC)
    sa.mirror(src, arc)
    stamp = dt.datetime.fromisoformat(manifest(arc)[0]["archived_at"])
    assert before <= stamp <= dt.datetime.now(UTC)


def test_two_runs_with_one_file_name_keep_both_under_their_folders(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    folders = {"S2603 AAAA 2026-12-01 v1.0.3 Research": "AAAA", "S2603 BBBB 2026-12-02 v1.0.3 Research": "BBBB"}
    for folder, ticker in folders.items():
        put(src, folder, "TYPED_REPORT.json", report(**{"instrument.ticker": ticker, "run.run_id": f"R_{ticker}"}))
        put(src, folder, "QM_AUDIT.json", {"qm": ticker})
    result = mirror_at(src, arc, lambda: NOW)
    assert len(result.copied) == 4 and not result.renamed and len(set(result.copied)) == 4
    typed = {e["source_folder"] for e in manifest(arc) if e["source_name"] == "TYPED_REPORT.json"}
    assert typed == set(folders)  # the same name from two run folders, both kept, each traced to its folder


def test_identical_bytes_in_two_folders_are_archived_once(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    put(src, "S2603 A 1", "QM_AUDIT.json", {"same": 1})
    put(src, "S2603 B 2", "QM_AUDIT.json", {"same": 1})
    result = mirror_at(src, arc, lambda: NOW)
    assert len(result.copied) == 1 and result.already == 1 and manifest(arc)[0]["source_folder"] == "S2603 A 1"


def test_a_changed_file_is_kept_beside_the_archived_one_never_over_it(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    run_folder(src)
    mirror_at(src, arc, lambda: NOW)
    name = sa.archived_name(FOLDER, "ZZZZ_S2603_TYPED_REPORT.json")
    original = (arc / name).read_bytes()
    changed = report()
    changed["execution"]["setups"][0]["conditional_entry"] = 5.7
    put(src, FOLDER, "ZZZZ_S2603_TYPED_REPORT.json", changed)
    result = mirror_at(src, arc, lambda: NOW + dt.timedelta(hours=2))
    assert (arc / name).read_bytes() == original
    assert len(result.renamed) == 1 and result.renamed[0].startswith(name[:-5] + "__")
    assert (arc / result.renamed[0]).exists() and len(manifest(arc)) == 4
    # two typed reports of one run_id with different bytes: the parser sets the run aside
    found, refused = s2603.runs(s2603.read_archive(arc).reports)
    assert found == [] and {i.code for r in refused for i in r.issues} == {"RUN_ID_CONFLICT"}


def test_pdfs_and_other_files_are_never_copied_and_nested_folders_are_not_searched(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    put(src, FOLDER, "x.pdf", b"%PDF")
    put(src, FOLDER, "MODEL_OUTPUT.json", {"a": 1})
    put(src, FOLDER + "/BACKUP", "A_TYPED_REPORT.json", report())  # a backup folder inside a run folder
    put(src, "Other folder", "A_TYPED_REPORT.json", report())  # not an S2603 run folder
    put(src, "", "TOP_TYPED_REPORT.json", report())  # not in a run folder
    result = mirror_at(src, arc, lambda: NOW)
    assert result.copied == [] and not list(arc.glob("*.json"))


def test_a_report_the_parser_refuses_is_still_archived_and_named(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    put(src, "S2603 WELL 1", "WELL_TYPED_REPORT.json", report(**{"instrument.exchange": "TSX"}))
    put(src, "S2603 BAD 2", "BAD_TYPED_REPORT.json", b"{not json")
    result = mirror_at(src, arc, lambda: NOW)
    assert len(result.copied) == 2
    assert sorted(c for codes in result.invalid.values() for c in codes) == ["NOT_JSON", "NOT_US_LISTING"]
    assert {e["ok"] for e in manifest(arc)} == {False}


def test_a_wall_clock_behind_the_newest_record_is_refused_before_any_copy(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    run_folder(src)
    mirror_at(src, arc, lambda: NOW)
    run_folder(src, "S2603 YYYY 2026-12-11 v1.0.3 Research", "YYYY", **{"run.run_id": "R_Y"})
    before = (arc / "manifest.jsonl").read_bytes()
    with pytest.raises(sa.ClockBehind):
        mirror_at(src, arc, lambda: NOW - dt.timedelta(seconds=1))
    assert (arc / "manifest.jsonl").read_bytes() == before and len(list(arc.glob("*.json"))) == 3
    with pytest.raises(ValueError):  # a naive clock is refused too (ADR-008)
        mirror_at(src, arc, lambda: dt.datetime(2026, 12, 19, 9, 0))
    assert len(list(arc.glob("*.json"))) == 3


def test_a_second_writer_waits_then_stops_without_writing(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    run_folder(src)
    arc.mkdir()
    holder_ready, release = threading.Event(), threading.Event()

    def hold() -> None:
        with locked(arc / "manifest.jsonl"):
            holder_ready.set()
            release.wait(10)

    t = threading.Thread(target=hold)
    t.start()
    holder_ready.wait(10)
    try:
        with mock.patch("velocity.research.jsonl.LOCK_WAIT_SECONDS", 0.2), pytest.raises(LockBusy):
            mirror_at(src, arc, lambda: NOW)
    finally:
        release.set()
        t.join()
    assert not list(arc.glob("*.json")) and not (arc / "manifest.jsonl").exists()


def test_a_copy_that_does_not_match_is_removed_and_reported(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    run_folder(src)
    with mock.patch.object(sa, "_copy", return_value=False):
        result = mirror_at(src, arc, lambda: NOW)
    assert result.copied == [] and len(result.warnings) == 3 and not (arc / "manifest.jsonl").exists()


def test_a_file_in_the_archive_with_no_record_is_recorded_now_never_earlier(tmp_path: Path) -> None:
    arc = tmp_path / "arc"
    arc.mkdir()
    (arc / "S2603_X_1__ZZZZ_TYPED_REPORT.json").write_bytes(json.dumps(report()).encode())
    (arc / "notes.json").write_text("{}")  # not a kept kind: left alone
    result = mirror_at(None, arc, lambda: NOW)
    assert result.adopted == ["S2603_X_1__ZZZZ_TYPED_REPORT.json"] and result.copied == []
    e = manifest(arc)[0]
    assert e["adopted"] is True and e["archived_at"] == NOW.isoformat() and e["source_folder"] is None
    assert mirror_at(None, arc, lambda: NOW).adopted == []


def test_readers_never_write_and_a_file_without_a_record_is_not_read(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    run_folder(src)
    mirror_at(src, arc, lambda: NOW)
    (arc / "S2603_STRAY__Z_TYPED_REPORT.json").write_bytes(json.dumps(report(**{"run.run_id": "STRAY"})).encode())
    before = {p.name: p.read_bytes() for p in arc.iterdir()}
    found = s2603.read_archive(arc)
    assert {p.name: p.read_bytes() for p in arc.iterdir()} == before  # nothing written, nothing added
    assert [r.ticker for r in found.reports] == ["ZZZZ"] and found.unrecorded == ["S2603_STRAY__Z_TYPED_REPORT.json"]
    assert found.reports[0].known_at == NOW and found.reports[0].ok


def test_a_readback_is_archived_and_read_as_part_of_its_run(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    run_folder(src)
    put(src, FOLDER, "ZZZZ_S2603_TYPED_REPORT_READBACK.json", report(**{"run.status": "READBACK_PASS"}))
    result = mirror_at(src, arc, lambda: NOW)
    assert len(result.copied) == 4
    assert {e["is_readback"] for e in manifest(arc) if e["kind"] == "typed_report"} == {True, False}
    found, refused = s2603.runs(s2603.read_archive(arc).reports)
    assert len(found) == 1 and not refused and len(found[0].readbacks) == 1
    assert found[0].report.status == "FINAL_RESEARCH_REPORT"  # the original, not the readback


def test_the_source_is_only_read(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    run_folder(src)

    def snapshot() -> dict[str, tuple[bytes, int]]:
        return {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in src.rglob("*") if p.is_file()}

    before = snapshot()
    mirror_at(src, arc, lambda: NOW)
    assert snapshot() == before


def test_the_script_finds_the_source_without_a_personal_path(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("mirror_s2603", Path(__file__).parents[2] / "scripts" /
                                                  "mirror_s2603.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    home = tmp_path / "home"
    drive = home / "Library/CloudStorage/GoogleDrive-someone@example.com" / mod.S_SERIES
    drive.mkdir(parents=True)
    with mock.patch.object(mod.Path, "home", return_value=home), mock.patch.object(
            mod, "SETTINGS", home / "velocity-data" / "settings.toml"):
        assert mod.default_source() == drive
        (home / "Library/CloudStorage/GoogleDrive-other@example.com" / mod.S_SERIES).mkdir(parents=True)
        assert mod.default_source() is None  # two Drive accounts: ambiguity fails closed
        (home / "velocity-data").mkdir()
        (home / "velocity-data" / "settings.toml").write_text(f'[s2603]\nsource = "{tmp_path}"\n')
        assert mod.default_source() == tmp_path
    assert "—" in mod.S_SERIES  # the folder name holds an em dash
    code = Path(mod.__file__).read_text(encoding="utf-8") + Path(sa.__file__).read_text(encoding="utf-8")
    assert "/Users/" not in code


# ---- Juno's round 1 (S06-P14): P3-1, P3-2, P3-3 --------------------------------------------------------------------


def test_p3_1_an_upper_case_json_extension_is_archived_lower_case_read_and_adopted(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    typed = put(src, FOLDER, "ZZZZ_S2603_TYPED_REPORT.JSON", report())
    result = mirror_at(src, arc, lambda: NOW)
    assert result.copied == [sa.archived_name(FOLDER, typed.name)] and result.copied[0].endswith(".json")
    assert (arc / result.copied[0]).read_bytes() == typed.read_bytes()  # the bytes are exact
    found = s2603.read_archive(arc)
    assert [r.ticker for r in found.reports] == ["ZZZZ"] and not found.unrecorded
    # a file put into the archive by hand with an upper-case extension is recorded and read too
    (arc / "S2603_X_1__HAND_TYPED_REPORT.JSON").write_bytes(json.dumps(report(**{"run.run_id": "HAND"})).encode())
    assert mirror_at(None, arc, lambda: NOW + dt.timedelta(hours=1)).adopted == ["S2603_X_1__HAND_TYPED_REPORT.JSON"]
    assert sorted(r.run_id for r in s2603.read_archive(arc).reports) == ["HAND", "S2603_ZZZZ_20261210_R01"]


def test_p3_2_an_unreadable_run_folder_is_reported_and_skipped_never_stops_the_run(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    run_folder(src, "S2603 AAAA 1")
    run_folder(src, "S2603 BBBB 2", "BBBB", **{"run.run_id": "R_B"})
    run_folder(src, "S2603 CCCC 3", "CCCC", **{"run.run_id": "R_C"})
    locked_folder = src / "S2603 BBBB 2"
    locked_folder.chmod(0)
    try:
        result = mirror_at(src, arc, lambda: NOW)
    finally:
        locked_folder.chmod(0o755)
    assert len(result.copied) == 6 and any("S2603 BBBB 2: cannot be listed" in w for w in result.warnings)
    assert len(manifest(arc)) == 6 and {e["source_folder"] for e in manifest(arc)} == {"S2603 AAAA 1", "S2603 CCCC 3"}
    again = mirror_at(src, arc, lambda: NOW + dt.timedelta(hours=1))  # the folder is back: archived at the later time
    assert len(again.copied) == 3 and again.already == 6 and not again.warnings
    assert {e["archived_at"] for e in manifest(arc) if e["source_folder"] == "S2603 BBBB 2"} == {
        (NOW + dt.timedelta(hours=1)).isoformat()}


def test_p3_2_what_was_copied_is_recorded_even_when_the_run_stops_half_way(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    run_folder(src)
    real = sa._copy
    calls = []

    def stop_on_second(s: Path, t: Path, d: str) -> bool:
        calls.append(s)
        if len(calls) == 2:
            raise RuntimeError("the disk went away")
        return real(s, t, d)

    with mock.patch.object(sa, "_copy", stop_on_second), pytest.raises(RuntimeError):
        mirror_at(src, arc, lambda: NOW)
    assert len(list(arc.glob("*.json"))) == 1 and len(manifest(arc)) == 1  # the copied file has its record


def test_p3_3_files_that_look_like_reports_but_are_not_kept_are_listed_never_copied(tmp_path: Path) -> None:
    src, arc = tmp_path / "src", tmp_path / "arc"
    run_folder(src)
    put(src, FOLDER, "publication_receipt.json", {"receipt": 1})                 # name looks like a receipt
    put(src, FOLDER, "SPWR_FINAL_RESEARCH_TYPED.json", {"schema_version": "stockbro.s2603.v1"})
    put(src, FOLDER, "pilot.json", {"schema_version": "S2603_PILOT"})             # carries a schema_version
    put(src, FOLDER, "model_input.json", {"x": 1})                                # plain: not listed
    put(src, FOLDER, "notes.json", [1, 2])                                        # not an object: not listed
    put(src, FOLDER, "broken.json", b"{nope")                                     # unreadable JSON: not listed
    result = mirror_at(src, arc, lambda: NOW)
    assert len(result.copied) == 3
    names = sorted(x.split(": ")[0] for x in result.skipped)
    assert names == [f"{FOLDER}/SPWR_FINAL_RESEARCH_TYPED.json", f"{FOLDER}/pilot.json",
                     f"{FOLDER}/publication_receipt.json"]
    assert any("schema_version 'stockbro.s2603.v1'" in x for x in result.skipped)
    assert sorted(p.name for p in arc.glob("*.json")) == sorted(result.copied)  # none of them was copied
