"""Tests for velocity_resources.persistence (durable_json + fenced_store).

Generic behaviours ported from V1 tests/test_state_durability.py (commit a454538f):
roundtrip + mode 0600, disk failure keeps the last durable bytes and leaves no temp file,
file and directory fsync failures are failures, corrupt/unreadable loads are latched and
preserved, non-finite money cannot be saved, malformed persisted flags cannot become
permission. New: Decimal encoding, strict reader, symlinks, duplicate keys, quarantine.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest

from velocity_resources.persistence import durable_json as J
from velocity_resources.persistence.durable_json import read_json_strict, write_json
from velocity_resources.persistence.fenced_store import DurableJsonStore, validate_finite_numbers


@pytest.fixture()
def path(tmp_path: Path) -> Path:
    return tmp_path / "state.json"


def _require_bool_flag(data):
    if "exit_inflight" in data and type(data["exit_inflight"]) is not bool:
        raise ValueError("invalid_exit_inflight")


# ---------------------------------------------------------------- durable_json


def test_write_json_roundtrip_mode_0600_and_sorted(path):
    write_json(path, {"b": 1, "a": Decimal("1.10"), "c": [1.5, "x"]})
    assert path.stat().st_mode & 0o777 == 0o600
    assert read_json_strict(path) == {"a": "1.10", "b": 1, "c": [1.5, "x"]}
    assert list(json.loads(path.read_text())) == ["a", "b", "c"]


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), Decimal("NaN"), Decimal("Infinity")])
def test_write_json_refuses_nonfinite_and_writes_nothing(path, bad):
    with pytest.raises(ValueError):
        write_json(path, {"qty": bad})
    assert not path.exists()
    assert list(path.parent.glob("*.tmp.*")) == []


def test_write_json_refuses_unserialisable(path):
    with pytest.raises(TypeError):
        write_json(path, {"x": object()})


def test_symlink_target_refused(path, tmp_path):
    real = tmp_path / "real.json"
    real.write_text("{}")
    path.symlink_to(real)
    with pytest.raises(ValueError, match="journal_symlink"):
        write_json(path, {"a": 1})
    with pytest.raises(ValueError, match="journal_symlink"):
        read_json_strict(path)
    assert real.read_text() == "{}"


@pytest.mark.parametrize(
    "text, reason",
    [("{broken", "invalid_json"), ("[]", "invalid_top_level"), ('{"x": NaN}', "nonfinite_json_constant"),
     ('{"x": Infinity}', "nonfinite_json_constant"), ('{"a": 1, "a": 2}', "duplicate_json_key")],
)
def test_read_json_strict_rejects(path, text, reason):
    path.write_text(text)
    with pytest.raises(ValueError, match=reason):
        read_json_strict(path)


def test_read_json_strict_missing_file(path):
    with pytest.raises(FileNotFoundError):
        read_json_strict(path)


# ---------------------------------------------------------------- fenced store (V1 ports)


def test_v1_roundtrip_preserves_values_and_identity(path):
    store = DurableJsonStore(path)
    payload = {"daily_pnl_bps": Decimal("-100"), "consecutive_losses": 2, "active_trade_id": "TEST-T001"}
    assert store.save(payload)
    restored = DurableJsonStore(path).load()
    assert restored == {"daily_pnl_bps": "-100", "consecutive_losses": 2, "active_trade_id": "TEST-T001"}
    assert store.entry_blocker() == ""
    assert path.stat().st_mode & 0o777 == 0o600


def test_v1_disk_failure_blocks_then_recovers_without_erasing_last_save(path):
    store = DurableJsonStore(path)
    assert store.save({"losses": 1})
    original = path.read_bytes()
    with patch.object(J.os, "replace", side_effect=OSError("disk")):
        assert not store.save({"losses": 3})
    assert store.entry_blocker() == "state_save_failed:OSError"
    assert path.read_bytes() == original
    assert list(path.parent.glob("*.tmp.*")) == []
    assert store.save({"losses": 3})
    assert store.entry_blocker() == ""
    assert DurableJsonStore(path).load() == {"losses": 3}


@pytest.mark.parametrize("failing_call", [1, 2], ids=["file_fsync", "directory_fsync"])
def test_v1_file_and_directory_fsync_required(path, failing_call, monkeypatch):
    monkeypatch.setattr(J, "_FULLFSYNC", None)  # the fsync path on every OS; macOS's has its own test below
    store = DurableJsonStore(path)
    count = 0
    real = J.os.fsync

    def sync(fd):
        nonlocal count
        count += 1
        if count == failing_call:
            raise OSError("fsync failed")
        return real(fd)

    with patch.object(J.os, "fsync", side_effect=sync):
        assert not store.save({"a": 1})
    assert store.entry_blocker().startswith("state_save_failed")


def test_on_macos_file_and_directory_use_a_full_fsync_and_fall_back_only_when_unsupported(path, monkeypatch):
    """Velocity S11-P07 (Juno's review, should-fix 7): on macOS ``fsync`` is not a write barrier, so both syncs use
    ``fcntl(F_FULLFSYNC)``; a volume without it falls back to ``fsync``, and any other error still fails the write."""
    import errno
    import stat

    calls = []

    def kind(fd):
        return "dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file"

    def fake_fcntl(fd, cmd, *args):
        assert cmd == 51
        calls.append(("full", kind(fd)))
        if kind(fd) == "dir":
            raise OSError(errno.ENOTSUP, "not supported here")
        return 0

    real_fsync = J.os.fsync
    monkeypatch.setattr(J, "_FULLFSYNC", 51)
    monkeypatch.setattr(J.fcntl, "fcntl", fake_fcntl)
    monkeypatch.setattr(J.os, "fsync", lambda fd: (calls.append(("fsync", kind(fd))), real_fsync(fd))[1])
    write_json(path, {"a": 1})
    assert calls == [("full", "file"), ("full", "dir"), ("fsync", "dir")]

    def eio(fd, cmd, *args):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(J.fcntl, "fcntl", eio)
    assert not DurableJsonStore(path).save({"a": 2})
    assert json.loads(path.read_text()) == {"a": 1}


def test_a_fallback_to_fsync_is_logged_once_per_volume(path, monkeypatch, caplog):
    """Velocity S11-P07 (Juno's review round 2, R2-4): the fallback was silent, so a runtime volume without
    ``F_FULLFSYNC`` would go unnoticed. It logs one WARNING per volume in a process; a working full fsync logs none."""
    import errno
    import logging

    monkeypatch.setattr(J, "_FULLFSYNC", 51)
    monkeypatch.setattr(J, "_FELL_BACK", set())
    monkeypatch.setattr(J.fcntl, "fcntl", lambda fd, cmd, *args: 0)
    with caplog.at_level(logging.WARNING, logger=J.__name__):
        write_json(path, {"a": 1})
    assert caplog.records == []

    def unsupported(fd, cmd, *args):
        raise OSError(errno.ENOTSUP, "not supported here")

    monkeypatch.setattr(J.fcntl, "fcntl", unsupported)
    with caplog.at_level(logging.WARNING, logger=J.__name__):
        write_json(path, {"a": 2})  # the file and its folder: two fallbacks on one volume
        write_json(path, {"a": 3})
    assert [r.levelname for r in caplog.records] == ["WARNING"]
    assert "F_FULLFSYNC is not supported" in caplog.text and "ENOTSUP" in caplog.text
    assert read_json_strict(path) == {"a": 3}  # it still syncs, with fsync


@pytest.mark.parametrize("platform, expected", [("darwin", 51), ("linux", None), ("freebsd14", None)])
def test_only_macos_chooses_f_fullfsync(platform, expected, monkeypatch):
    """Velocity S11-P07 (Juno's review round 5, R5-1; her mutant M5, ``"darwin"`` misspelt): every macOS-path test
    sets ``_FULLFSYNC`` itself, so nothing checked that macOS chooses it. A fresh copy of the module, loaded with
    ``sys.platform`` patched and ``fcntl.F_FULLFSYNC`` present (51, its value on macOS), takes it on darwin only."""
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(J.fcntl, "F_FULLFSYNC", 51, raising=False)
    spec = importlib.util.spec_from_file_location(f"durable_json_on_{platform}", J.__file__)
    module = importlib.util.module_from_spec(spec)  # never put in sys.modules: J itself is untouched
    spec.loader.exec_module(module)
    assert module._FULLFSYNC == expected


@pytest.mark.skipif(sys.platform != "darwin", reason="the real platform's choice, on macOS only")
def test_on_a_real_mac_the_module_uses_f_fullfsync():
    """R5-1: on the iMac the module chose the platform's own ``F_FULLFSYNC``, never the plain-fsync fallback."""
    assert J._FULLFSYNC is not None and J._FULLFSYNC == J.fcntl.F_FULLFSYNC


@pytest.mark.parametrize("payload", ["{broken", "[]", '{"position_qty": NaN}', '{"cooldown_until": Infinity}'])
def test_v1_corrupt_load_is_latched_and_preserved(path, payload):
    path.write_text(payload)
    store = DurableJsonStore(path)
    assert store.load() is None
    assert store.entry_blocker().startswith("state_load_failed")
    assert not store.save({"fresh": "default"})          # never overwrite the evidence
    assert path.read_text() == payload


def test_v1_unreadable_file_is_latched(path):
    path.write_text("{}")
    store = DurableJsonStore(path)
    with patch.object(Path, "read_text", side_effect=PermissionError):
        assert store.load() is None
    assert store.entry_blocker().startswith("state_load_failed:PermissionError")


def test_v1_fresh_start_is_valid_and_bad_money_cannot_be_saved(path):
    store = DurableJsonStore(path)
    assert store.load() is None and store.entry_blocker() == ""
    assert not store.save({"position_qty": Decimal("NaN")})
    assert not path.exists()
    assert store.entry_blocker() == "state_save_failed:ValueError"


@pytest.mark.parametrize("payload", ['{"exit_inflight": null}', '{"exit_inflight": "false"}'])
def test_v1_malformed_persisted_flags_cannot_turn_into_permission(path, payload):
    path.write_text(payload)
    store = DurableJsonStore(path, validator=_require_bool_flag)
    assert store.load() is None
    assert "invalid_exit_inflight" in store.entry_blocker()
    assert not store.save({"exit_inflight": False})
    assert path.read_text() == payload


# ---------------------------------------------------------------- fenced store (new)


def test_validator_also_guards_save(path):
    store = DurableJsonStore(path, validator=_require_bool_flag)
    assert not store.save({"exit_inflight": "no"})
    assert not path.exists()
    assert store.save({"exit_inflight": True})


def test_quarantine_moves_evidence_aside_and_clears_latch(path):
    path.write_text("{broken")
    store = DurableJsonStore(path)
    assert store.load() is None
    moved = store.quarantine_unreadable(now=datetime(2026, 10, 9, 12, 0, tzinfo=timezone.utc))
    assert moved is not None and moved.name == "state.json.unreadable.20261009T120000Z"
    assert moved.read_text() == "{broken" and not path.exists()
    assert store.entry_blocker() == ""
    assert store.save({"fresh": True})


def test_quarantine_is_a_no_op_without_a_latch(path):
    store = DurableJsonStore(path)
    assert store.quarantine_unreadable() is None


def test_save_rejects_non_mapping(path):
    store = DurableJsonStore(path)
    assert not store.save(["not", "an", "object"])  # type: ignore[arg-type]
    assert store.entry_blocker() == "state_save_failed:ValueError"


def test_validate_finite_numbers_walks_nested_values():
    validate_finite_numbers({"a": [1, 2.5, {"b": Decimal("3")}]})
    with pytest.raises(ValueError):
        validate_finite_numbers({"a": [1, {"b": float("nan")}]})
    with pytest.raises(ValueError):
        validate_finite_numbers((Decimal("-Infinity"),))


def test_concurrent_reader_never_sees_partial_file(path):
    """os.replace is atomic: the file is either the old or the new document."""
    store = DurableJsonStore(path)
    assert store.save({"v": 1})
    big = {"v": 2, "blob": "x" * 200_000}
    assert store.save(big)
    assert read_json_strict(path) == big
    assert sorted(p.name for p in path.parent.iterdir()) == ["state.json"]
    assert os.access(path, os.R_OK)


def test_a_fallback_that_cannot_name_its_volume_still_syncs(path, monkeypatch):
    """R2-4: the warning never stops the sync; a failed fstat while logging still falls back to fsync."""
    import errno

    def unsupported(fd, cmd, *args):
        raise OSError(errno.ENOTSUP, "not supported here")

    fd = os.open(path.parent, os.O_RDONLY)
    real_fstat, real_fsync, synced = J.os.fstat, J.os.fsync, []

    def no_fstat(n):
        if n == fd:  # only this descriptor: pytest's own machinery uses fstat too
            raise OSError(errno.EBADF, "bad file descriptor")
        return real_fstat(n)

    monkeypatch.setattr(J, "_FULLFSYNC", 51)
    monkeypatch.setattr(J, "_FELL_BACK", set())
    monkeypatch.setattr(J.fcntl, "fcntl", unsupported)
    monkeypatch.setattr(J.os, "fstat", no_fstat)
    monkeypatch.setattr(J.os, "fsync", lambda n: (synced.append(n), real_fsync(n))[1])
    try:
        J.full_fsync(fd)
    finally:
        os.close(fd)
    assert synced == [fd] and J._FELL_BACK == {None}
