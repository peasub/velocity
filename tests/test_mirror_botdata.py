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
