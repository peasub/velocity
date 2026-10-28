"""scripts/mirror_botdata.py default_source() (ADR-002 rule 8; review S04-P10 nit): local setting, else one Drive match."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("mirror_botdata", ROOT / "scripts" / "mirror_botdata.py")
mb = importlib.util.module_from_spec(_spec)
sys.modules["mirror_botdata"] = mb
_spec.loader.exec_module(mb)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))  # Path.home() and expanduser() both read it
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(mb, "SETTINGS", tmp_path / "velocity-data" / "settings.toml")
    return tmp_path


def drive(home: Path, account: str) -> Path:
    folder = home / "Library" / "CloudStorage" / f"GoogleDrive-{account}" / mb.BOT_DATA
    folder.mkdir(parents=True)
    return folder


def test_the_local_setting_wins(home: Path) -> None:
    drive(home, "one")
    mb.SETTINGS.parent.mkdir(parents=True)
    mb.SETTINGS.write_text('[botdata]\nsource = "~/somewhere/BOT DATA"\n', encoding="utf-8")
    assert mb.default_source() == home / "somewhere" / "BOT DATA"


def test_a_single_drive_folder_is_found(home: Path) -> None:
    assert mb.default_source() is None  # no setting, no Drive
    folder = drive(home, "one")
    assert mb.default_source() == folder


def test_two_drive_folders_are_ambiguous(home: Path) -> None:
    drive(home, "one")
    drive(home, "two")
    assert mb.default_source() is None


def test_a_settings_file_without_the_key_falls_back_to_the_glob(home: Path) -> None:
    folder = drive(home, "one")
    mb.SETTINGS.parent.mkdir(parents=True)
    mb.SETTINGS.write_text('[sec]\ncontact = "x"\n', encoding="utf-8")
    assert mb.default_source() == folder


def test_a_second_run_stops_while_the_archive_is_locked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """S06-P02: the mirror is the only writer of first-seen times; a run that cannot get the lock writes nothing."""
    from velocity.research import jsonl
    from velocity.research.archive import MANIFEST
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir(), arc.mkdir()
    (src / "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(jsonl, "LOCK_WAIT_SECONDS", 0.1)
    with jsonl.locked(arc / MANIFEST):
        assert mb.main(["--source", str(src), "--archive", str(arc)]) == 3
    assert list(arc.glob("*.json")) == [] and not (arc / MANIFEST).exists()
    assert mb.main(["--source", str(src), "--archive", str(arc)]) == 0
    assert len((arc / MANIFEST).read_text(encoding="utf-8").splitlines()) == 1


def test_a_system_clock_behind_the_newest_record_stops_the_run(tmp_path: Path) -> None:
    """S06-P02, Juno's round-2 review, must-fix 1: the job stamps with the wall clock only, and a wall clock behind the
    archive's newest record (here one stamped while a clock ran ahead) stops it with exit 4, writing nothing."""
    import json

    from velocity.research.archive import MANIFEST
    src, arc = tmp_path / "src", tmp_path / "arc"
    src.mkdir(), arc.mkdir()
    (src / "BOT_DATA_AIRO_S2601_v1.4.2_20261008T012535Z.json").write_text("{}", encoding="utf-8")
    (arc / MANIFEST).write_text(json.dumps({"sha256": "0" * 64, "archived_at": "2099-01-01T00:00:00Z"}) + "\n",
                                encoding="utf-8")
    before = (arc / MANIFEST).read_bytes()
    assert mb.main(["--source", str(src), "--archive", str(arc)]) == 4
    assert list(arc.glob("*.json")) == [] and (arc / MANIFEST).read_bytes() == before
