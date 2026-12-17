"""S18-P05: backups and log rotation, without ever rolling the ledger or the order-id counter back silently.

Acceptance (in temporary folders): a backup and a rehearsal restore into a scratch folder keep the ledger's chain;
rotation never touches the ledger; a restore leaves the allocator's high-water mark untouched. Also: a set is cut at
the ledger's anchor while the engine appends, a damaged ledger is never backed up and its last good copy is never
pruned, a store is copied only while no writer holds it (and never inside the decision window), the settings copy
holds no account id, the destination is never git, a cloud folder or a source folder, the restore is the operator's
own step on a terminal and is called by nothing else, and the housekeeping job runs after the decision window.
Nothing here connects to IBKR, sends an order or touches another process.
"""

from __future__ import annotations

import ast
import datetime as dt
import errno
import fcntl
import io
import json
import os
import plistlib
import random
import re
import resource
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb
import pytest

from test_ledger import DECISION, INTENT, NOW, approve
from velocity.ledger import AppendLog, LedgerCorrupt
from velocity.reporting.redact import account_numbers, clear_secrets, redact, register_secret
from velocity.runtime import backup, logrotate, research_job
from velocity.runtime.backup import (ABSENT, BUSY, FAILED, OK, SKIPPED, BackupError, BackupPlan, RestoreRefused,
                                     take_backup)
from velocity.runtime.layout import RuntimeLayout, protected_folder, same_or_inside
from velocity.runtime.lock import RuntimeLock
from velocity.runtime.logrotate import RotationError, RotationPlan, default_rotation, rotate

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import velocity_backup as cli  # noqa: E402

UTC = dt.timezone.utc
ET = ZoneInfo("America/New_York")
AT = dt.datetime(2026, 12, 16, 2, 15, tzinfo=UTC)  # Tuesday 21:15 US/Eastern: after the decision window
IN_WINDOW = dt.datetime(2026, 12, 15, 15, 0, tzinfo=UTC)  # Tuesday 10:00 US/Eastern
OPS = ROOT / "ops" / "imac"
HOUSEKEEPING_PLIST = OPS / "com.velocity.housekeeping.plist"
RESEARCH_PLIST = OPS / "com.velocity.research-load.plist"
FAKE_HOME = "/Users/someone"


class Home:
    """A fake iMac home in a temporary folder: the data folder, the runtime folder and the committed mode files."""

    def __init__(self, tmp: Path) -> None:
        self.root = tmp / "home"
        self.data = self.root / "velocity-data"
        self.layout = RuntimeLayout(self.root / "velocity-runtime")
        self.ledger = self.data / "ledger" / "paper"
        self.dest = self.root / "velocity-backups"
        self.config = tmp / "config"
        self.config.mkdir(parents=True)
        for mode in ("paper", "live_read_only", "live"):
            (self.config / f"{mode}.toml").write_text(
                f'[environment]\ndata_dir = "{self.data}"\n[persistence]\nledger_path = "{self.data}/ledger/{mode}"\n')

    def allocator_file(self, mark: int) -> Path:
        path = self.layout.allocator_path("PAPER")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"namespace": "velpaper", "high_water": mark}))
        return path

    def plan(self, **change: object) -> BackupPlan:
        fields = dict(ledgers=(self.ledger,), stores=(self.data / "bars.duckdb",), archive=self.data / "botdata" / "archive",
                      settings=self.data / "settings.toml", halts=self.data / "halts", allocator=self.layout.allocator,
                      runtime=self.layout.root)
        fields.update(change)
        return BackupPlan(self.dest, **fields)  # type: ignore[arg-type]


@pytest.fixture()
def home(tmp_path: Path) -> Home:
    return Home(tmp_path)


def _intents(log: AppendLog, *numbers: int) -> None:
    """One decision, its approval and its entry intent per number (VEL-<n>), as the ledger checks them."""
    for n in numbers:
        decision_id, approval_id = f"d{n}", f"a{n}"
        log.append("decision", {**DECISION, "decision_id": decision_id}, now=NOW)
        approve(log, approval_id, decision_id=decision_id)
        log.append("order_intent", {**INTENT, "intent_id": f"VEL-{n}", "approval_id": approval_id,
                                    "decision_id": decision_id}, now=NOW)


def _ledger(home: Home, *numbers: int) -> None:
    with AppendLog.open(home.ledger, mode="PAPER") as log:
        _intents(log, *numbers)


def _store(path: Path, rows: int = 3) -> None:
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE IF NOT EXISTS daily_bar (security_id TEXT, close DECIMAL(18,6))")
    con.execute("INSERT INTO daily_bar SELECT 'NYSE:LHX', 250 FROM range(?)", [rows])
    con.close()


def _state(*folders: Path) -> dict[str, tuple[int, int, int, bytes]]:
    """Every file under ``folders``: (size, mtime_ns, inode, bytes), to show nothing changed."""
    out = {}
    for folder in folders:
        for path in sorted(folder.rglob("*")) if folder.exists() else []:
            if path.is_file():
                st = path.stat()
                out[str(path)] = (st.st_size, st.st_mtime_ns, st.st_ino, path.read_bytes())
    return out


def _full_home(home: Home) -> None:
    _ledger(home, 1, 2)
    home.data.mkdir(parents=True, exist_ok=True)
    _store(home.data / "bars.duckdb")
    archive = home.data / "botdata" / "archive"
    archive.mkdir(parents=True)
    report = archive / "LHX_run.json"
    report.write_text('{"run": {"run_id": "r1"}}')
    digest = backup.sha256_file(report)
    (archive / "manifest.jsonl").write_text(json.dumps({"sha256": digest, "file": report.name,
                                                        "archived_at": "2026-12-01T00:00:00+00:00"}) + "\n")
    (home.data / "settings.toml").write_text('[account]\npaper_allow_list = ["DU1234567"]\nlive_allow_list = []\n')
    (home.data / "halts").mkdir()
    (home.data / "halts" / "paper.json").write_text('{"schema": "velocity.halts.v1", "mode": "PAPER"}')
    home.allocator_file(5)


# --- acceptance 1: a backup and a rehearsal restore into a scratch folder keep the ledger's chain ---------------

def test_backup_and_rehearsal_restore_into_a_scratch_folder_keep_the_ledgers_chain(home: Home, tmp_path: Path) -> None:
    _full_home(home)
    before = _state(home.data, home.layout.root)
    result = take_backup(home.plan(), AT, min_free=0)
    assert result.complete and result.set_dir.name == "20261216T021500Z"
    assert {p.key: p.status for p in result.parts} == {
        "ledger:paper": OK, "store:bars.duckdb": OK, "archive:archive": OK, "settings:settings.toml": OK,
        "halts:halts": OK, "allocator:allocator": OK}
    assert _state(home.data, home.layout.root) == before  # a backup only reads its sources

    scratch = tmp_path / "scratch"
    report = backup.rehearse(result.set_dir, scratch=scratch)
    assert report.ok, report.problems
    kept = scratch / "rehearsal-20261216T021500Z"  # under its own folder, never the live layout at the top (P1-1)
    assert report.scratch == kept and "ledger:paper" in report.checked
    assert sorted(p.name for p in scratch.iterdir()) == [kept.name]
    with AppendLog.open(home.ledger) as source, AppendLog.open(kept / "ledger" / "paper", mode="PAPER") as copy:
        assert [(r["seq"], r["hash"]) for r in copy.records()] == [(r["seq"], r["hash"]) for r in source.records()]
        assert copy.head == source.head and copy.intent_used("VEL-2")
    assert (kept / "ledger" / "paper.head").read_bytes() == (home.data / "ledger" / "paper.head").read_bytes()
    assert duckdb.connect(str(kept / "stores" / "bars.duckdb"), read_only=True).execute(
        "SELECT count(*) FROM daily_bar").fetchone() == (3,)
    assert any("hash chain and anchor hold" in n for n in report.notes)


def test_a_backup_taken_while_the_engine_appends_is_cut_at_the_anchor(home: Home) -> None:
    _ledger(home, 1)
    anchor = home.data / "ledger" / "paper.head"
    old_anchor = anchor.read_bytes()  # seq 3
    _ledger(home, 2)  # seq 6
    anchor.write_bytes(old_anchor)  # the instant between the new lines' fsync and the anchor's rename
    with home.ledger.open("ab") as fh:
        fh.write(b'{"kind":"order_intent","seq":7')  # and a line being written
    source = home.ledger.read_bytes()
    result = take_backup(home.plan(stores=(), archive=None, settings=None, halts=None, allocator=None), AT, min_free=0)
    ledger = result.parts[0]
    assert ledger.status == OK and ledger.seq == 3
    copy = (result.set_dir / "ledger" / "paper").read_bytes()
    assert copy == b"".join(line + b"\n" for line in source.split(b"\n")[:3])  # exactly the anchored lines
    assert backup.rehearse(result.set_dir).ok
    assert home.ledger.read_bytes() == source and anchor.read_bytes() == old_anchor  # never repaired here


@pytest.mark.parametrize("damage", ["lost anchor", "behind its anchor", "unreadable anchor", "another history"])
def test_a_damaged_ledger_is_never_backed_up_and_its_last_good_copy_is_never_pruned(home: Home, damage: str) -> None:
    _ledger(home, 1)
    plan = home.plan(stores=(), archive=None, settings=None, halts=None, allocator=None, keep=1)
    good = take_backup(plan, AT, min_free=0)
    anchor = home.data / "ledger" / "paper.head"
    if damage == "lost anchor":
        anchor.unlink()
    elif damage == "behind its anchor":
        home.ledger.write_bytes(b"".join(line + b"\n" for line in home.ledger.read_bytes().split(b"\n")[:2]))
    elif damage == "unreadable anchor":
        anchor.write_text("{not json")
    else:
        anchor.write_text(json.dumps({"seq": 3, "hash": "a" * 64}))
    for day in range(1, 4):
        later = take_backup(plan, AT + dt.timedelta(days=day), min_free=0)
        assert not later.complete and later.parts[0].status == FAILED
        assert "repair it first" in later.parts[0].detail
        assert not (later.set_dir / "ledger").exists() or not any((later.set_dir / "ledger").iterdir())
    assert good.set_dir.exists()  # the newest good copy of ledger:paper stays, whatever keep says
    assert [s.name for s in backup.sets(home.dest)] == [good.set_dir.name, later.set_dir.name]


# --- acceptance 2: rotation never touches the ledger -------------------------------------------------------------

def test_rotation_never_touches_the_ledger(home: Home) -> None:
    _ledger(home, 1, 2)
    with AppendLog.open(home.ledger):
        pass  # the .lock exists too
    ledger_files = _state(home.data)
    assert {Path(p).name for p in ledger_files} == {"paper", "paper.head", "paper.lock"}
    logs = home.layout.logs
    logs.mkdir(parents=True)
    (logs / "paper.log").write_text("engine started for DU1234567\n")
    gateway = home.root / "velocity-ibc" / "logs" / "paper-gateway.log"
    gateway.parent.mkdir(parents=True)
    gateway.write_text("IBKR Gateway DU7654321 window opened\n")
    plan = default_rotation(home.layout, gateway_log=gateway, ledgers=(home.ledger,), data_dir=home.data)
    results = rotate(plan, AT)
    assert {r.log.name: r.status for r in results} == {"paper.log": "ROTATED", "rehearsal.log": "ABSENT",
                                                      "research-load.log": "ABSENT", "housekeeping.log": "ABSENT",
                                                      "paper-gateway.log": "ROTATED"}
    assert _state(home.data) == ledger_files  # not a byte, a time or an inode of the ledger changed
    assert (logs / "paper.log").read_bytes() == b"" and gateway.read_bytes() == b""
    assert (logs / "paper.log.2026-12-16").read_text() == "engine started for DU*****67\n"
    assert account_numbers((gateway.parent / "paper-gateway.log.2026-12-16").read_text()) == []

    link = logs / "sneaky.log"
    link.symlink_to(home.ledger)
    in_ledger_folder = home.data / "ledger" / "engine.log"
    for bad in ([link], [in_ledger_folder], [home.ledger], [home.data / "ledger" / "paper.head"],
                [home.data / "bars.log"]):
        with pytest.raises(RotationError):
            rotate(RotationPlan(tuple(bad), never_touch=plan.never_touch), AT)
    assert _state(home.data) == ledger_files


def test_rotation_copies_through_redact_appends_the_same_day_and_prunes_only_its_own_old_copies(tmp_path: Path) -> None:
    log = tmp_path / "paper.log"
    log.write_text("token=abcdef123456 for U1234567\npartial line without newline")
    plan = RotationPlan((log,), keep_days=3)
    first = rotate(plan, AT)[0]
    copy = tmp_path / "paper.log.2026-12-16"
    assert first.status == "ROTATED" and first.copy == copy and first.copied == len(
        "token=abcdef123456 for U1234567\npartial line without newline")
    assert copy.read_text() == "token=[token] for U*****67\npartial line without newline"
    log.write_text("second\n")
    rotate(plan, AT + dt.timedelta(hours=1))
    assert copy.read_text().endswith("newlinesecond\n")  # appended, same day
    assert rotate(plan, AT)[0].status == "EMPTY"

    keep = [tmp_path / "paper.log.2026-12-14", tmp_path / "paper.log.bak", tmp_path / "other.log.2026-01-01",
            tmp_path / "paper.log.2026-13-01"]
    old = [tmp_path / "paper.log.2026-12-13", tmp_path / "paper.log.2026-01-01"]
    for path in keep + old:
        path.write_text("x")
    pruned = rotate(plan, AT)[0].pruned
    assert sorted(pruned) == sorted(old)
    assert all(p.exists() for p in keep) and not any(p.exists() for p in old) and copy.exists()


def test_rotation_reports_nul_bytes_from_a_writer_that_does_not_append(tmp_path: Path) -> None:
    log = tmp_path / "job.log"
    log.write_bytes(b"\0" * 10 + b"after the cut\n")
    result = rotate(RotationPlan((log,)), AT)[0]
    assert result.nul_prefix == 10
    assert (tmp_path / "job.log.2026-12-16").read_bytes() == b"after the cut\n"


def test_rotation_refuses_unsafe_plans_before_touching_anything(tmp_path: Path) -> None:
    log = tmp_path / "a.log"
    log.write_text("kept\n")
    link = tmp_path / "b.log"
    link.symlink_to(log)  # a link to a harmless log is refused too: rotation never follows one
    for bad in (RotationPlan((Path("relative.log"),)), RotationPlan((tmp_path / "notes.txt",)),
                RotationPlan((log, log)), RotationPlan((log,), never_touch=(tmp_path,)), RotationPlan((link,))):
        with pytest.raises(RotationError):
            rotate(bad, AT)
    assert log.read_text() == "kept\n" and sorted(p.name for p in tmp_path.iterdir()) == ["a.log", "b.log"]
    with pytest.raises(RotationError):
        RotationPlan((log,), keep_days=0)


def test_default_rotation_lists_the_jobs_and_the_paper_gateway_log() -> None:
    lay = RuntimeLayout(Path(FAKE_HOME) / "velocity-runtime")
    plan = default_rotation(lay, ledgers=(Path(FAKE_HOME) / "velocity-data" / "ledger" / "paper",),
                            data_dir=Path(FAKE_HOME) / "velocity-data")
    assert plan.logs == tuple(lay.log_path(j) for j in ("paper", "rehearsal", "research-load", "housekeeping")) + (
        Path.home() / "velocity-ibc" / "logs" / "paper-gateway.log",)
    assert logrotate.GATEWAY_LOG == Path.home() / "velocity-ibc" / "logs" / "paper-gateway.log"
    assert Path(FAKE_HOME) / "velocity-data" / "ledger" in plan.never_touch
    assert Path(FAKE_HOME) / "velocity-data" in plan.never_touch


# --- acceptance 3: a restore leaves the allocator's high-water mark untouched -----------------------------------

def test_restore_leaves_the_allocator_high_water_mark_untouched(home: Home, monkeypatch) -> None:
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)
    assert json.loads((result.set_dir / "allocator" / "paper.json").read_text())["high_water"] == 5
    with AppendLog.open(home.ledger, mode="PAPER") as log:  # the engine goes on: VEL-3 and VEL-4 are sent
        _intents(log, 3, 4)
    allocator = home.allocator_file(9)  # and the counter moved past them
    mark = allocator.stat()
    (home.data / "ledger" / "paper.head").unlink()  # the anchor is lost: LEDGER_REPAIR step 3
    with pytest.raises(LedgerCorrupt):
        AppendLog.open(home.ledger)

    real_replace, held = backup._replace, []

    def replace_while_checking_the_runtime_lock(*args, **kw):  # type: ignore[no-untyped-def]
        with pytest.raises(backup.AlreadyRunning):  # the service cannot start while the files are replaced
            RuntimeLock.acquire(home.layout.lock_path, now=AT)
        held.append(True)
        return real_replace(*args, **kw)

    monkeypatch.setattr(backup, "_replace", replace_while_checking_the_runtime_lock)
    restored = backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="the anchor was lost; DU1234567",
                                     layout=home.layout, data_dir=home.data, now=AT + dt.timedelta(days=1))
    assert held == [True]
    after = allocator.stat()
    assert allocator.read_text() == json.dumps({"namespace": "velpaper", "high_water": 9})  # never rolled back to 5
    assert (after.st_mtime_ns, after.st_ino, after.st_size) == (mark.st_mtime_ns, mark.st_ino, mark.st_size)
    assert sorted(p.name for p in home.layout.allocator.iterdir()) == ["paper.json"]
    with AppendLog.open(home.ledger, mode="PAPER") as log:
        assert log.head == result.parts[0].hash and not log.intent_used("VEL-3")
    assert restored.seq == 6 and restored.lost_intents == ("VEL-3", "VEL-4") and restored.damaged_head is None
    record = json.loads(restored.record.read_text())
    assert record["schema"] == "velocity.ledger_restore.v1" and record["words"] == "the anchor was lost; DU*****67"
    assert record["damaged"]["order_intents_after_restored_seq"] == ["VEL-3", "VEL-4"]
    assert "allocator" in record and "not read or written" in record["allocator"]
    assert any("high-water mark past every intent id" in step for step in record["next"])
    assert any("reconciliation with IBKR is CLEAN" in step for step in record["next"])
    kept = restored.kept_aside
    assert kept.parent == home.dest / "before-restore" and (kept / "paper").exists() and not (kept / "paper.head").exists()


def test_a_crash_between_the_restored_log_and_its_anchor_leaves_a_ledger_that_refuses_to_open(home: Home,
                                                                                               monkeypatch) -> None:
    """The log is written before the anchor: a crash between them leaves the restored log behind the damaged anchor,
    which refuses to open. The other order would let a cut-off damaged log open silently under the restored anchor."""
    _ledger(home, 1, 2)
    result = take_backup(home.plan(stores=(), archive=None, settings=None, halts=None, allocator=None), AT, min_free=0)
    _ledger(home, 3, 4)  # seq 12, anchored
    home.ledger.write_bytes(b"".join(line + b"\n" for line in home.ledger.read_bytes().split(b"\n")[:9]))  # cut off
    real, writes = backup.write_bytes, []

    def crash_on_the_second(path, data):  # type: ignore[no-untyped-def]
        writes.append(Path(path).name)
        if len(writes) == 2:
            raise OSError("power cut")
        return real(path, data)

    monkeypatch.setattr(backup, "write_bytes", crash_on_the_second)
    with pytest.raises(OSError, match="power cut"):
        backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="cut off", layout=home.layout,
                              data_dir=home.data, now=AT)
    assert writes == ["paper", "paper.head"]
    with pytest.raises(LedgerCorrupt, match="behind its anchor"):
        AppendLog.open(home.ledger)


def test_restore_refuses_while_velocity_runs_and_changes_nothing(home: Home) -> None:
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)
    _ledger(home, 3)
    before = _state(home.data, home.layout.allocator)
    with RuntimeLock.acquire(home.layout.lock_path, now=AT):  # the service is running
        with pytest.raises(RestoreRefused, match="stop the service first"):
            backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="w", layout=home.layout,
                                  data_dir=home.data, now=AT)
    with AppendLog.open(home.ledger, mode="PAPER"):  # a writer holds the ledger
        with pytest.raises(RestoreRefused, match="open for writing"):
            backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="w", layout=home.layout,
                                  data_dir=home.data, now=AT)
    lock = home.data / "ledger" / "paper.lock"
    assert {k: v for k, v in _state(home.data, home.layout.allocator).items() if k != str(lock)} == {
        k: v for k, v in before.items() if k != str(lock)}
    assert not (home.dest / "before-restore").exists() or not any((home.dest / "before-restore").iterdir())


def test_restore_refuses_bad_requests_and_changes_nothing(home: Home, tmp_path: Path) -> None:
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)
    before = _state(home.data, home.layout.allocator)
    kw = dict(layout=home.layout, data_dir=home.data, now=AT)
    cases = [
        ((result.set_dir, home.ledger), dict(mode="PAPER", words="  "), "operator's own words"),
        ((result.set_dir, home.ledger), dict(mode="BACKTEST", words="w"), "keeps no ledger"),
        ((result.set_dir, home.ledger), dict(mode="LIVE", words="w"), "not a LIVE ledger"),
        ((result.set_dir, home.data / "ledger" / "live"), dict(mode="LIVE", words="w"), "no good copy"),
        ((home.dest / (result.set_dir.name + ".partial"), home.ledger), dict(mode="PAPER", words="w"), "not a finished"),
        ((result.set_dir, home.layout.root / "ledger" / "paper"), dict(mode="PAPER", words="w"), "outside the runtime"),
    ]
    for args, extra, message in cases:
        with pytest.raises(RestoreRefused, match=message):
            backup.restore_ledger(*args, **extra, **kw)  # type: ignore[arg-type]
    os.chmod(result.set_dir / "ledger" / "paper", 0o600)
    (result.set_dir / "ledger" / "paper").write_bytes(b"{}\n")  # the set itself was damaged
    with pytest.raises(RestoreRefused, match="failed its rehearsal"):
        backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="w", **kw)  # type: ignore[arg-type]
    assert _state(home.data, home.layout.allocator) == before


def _calls(tree: ast.AST, name: str) -> list[int]:
    """The lines that call ``name`` (``name(...)`` or ``x.name(...)``)."""
    return [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call) and (
        (isinstance(n.func, ast.Name) and n.func.id == name) or (isinstance(n.func, ast.Attribute)
                                                                 and n.func.attr == name))]


def test_a_restore_is_never_automatic() -> None:
    """Only the operator's command calls restore_ledger: no Velocity module, job or other script does."""
    callers = []
    for path in sorted([*(ROOT / "velocity").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]):
        tree = ast.parse(path.read_text())
        if _calls(tree, "restore_ledger"):
            callers.append(path.relative_to(ROOT).as_posix())
    assert callers == ["scripts/velocity_backup.py"]
    for plist in OPS.glob("*.plist"):
        assert "restore" not in plist.read_text().split("<plist")[1], plist.name  # no job restores (comments aside)
    named = []  # and no script, job, workflow or agent setting runs the command (Juno's review, P3-5)
    for folder in ("scripts", "ops", ".claude", ".github"):
        for path in sorted((ROOT / folder).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                text = path.read_bytes().decode("utf-8", "replace")
                if "restore-ledger" in text or "restore_ledger" in text:
                    named.append(path.relative_to(ROOT).as_posix())
    assert named == ["scripts/velocity_backup.py"]


def test_the_operator_restores_only_on_a_terminal_by_typing_the_set_name(home: Home, monkeypatch) -> None:
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)
    (home.data / "ledger" / "paper.head").unlink()
    before = _state(home.data, home.layout.allocator)
    argv = ["restore-ledger", "--mode", "PAPER", "--set", result.set_dir.name, "--words", "anchor lost",
            "--to", str(home.dest)]
    common = dict(layout=home.layout, config_dir=home.config, now=lambda: AT + dt.timedelta(days=1))
    for typed, why in ((None, "typed on a terminal"), ("20990101T000000Z", "does not match")):
        out = io.StringIO()
        assert cli.main(argv, out=out, confirm=lambda prompt, t=typed: t, **common) == cli.REFUSED  # type: ignore[arg-type]
        assert why in out.getvalue()
        assert _state(home.data, home.layout.allocator) == before
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(result.set_dir.name + "\n"))  # piped, not a terminal
    assert cli._ask("prompt") is None
    out = io.StringIO()
    asked = []
    assert cli.main(argv, out=out, confirm=lambda prompt: asked.append(prompt) or f" {result.set_dir.name} ",
                    **common) == cli.DONE  # type: ignore[arg-type]
    assert "Type the set's name again" in asked[0]
    text = out.getvalue()
    assert "restored:" in text and "reconciliation with IBKR is CLEAN" in text and "high-water mark" in text
    with AppendLog.open(home.ledger, mode="PAPER") as log:
        assert log.head == result.parts[0].hash


# --- the stores ------------------------------------------------------------------------------------------------

def test_a_store_a_writer_holds_is_busy_and_never_copied(home: Home) -> None:
    _ledger(home, 1)
    store = home.data / "bars.duckdb"
    _store(store)
    holder = subprocess.Popen([sys.executable, "-c", "import duckdb, sys, time; c = duckdb.connect(sys.argv[1]); "
                               "print('held', flush=True); time.sleep(30)", str(store)],
                              stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == "held"
        result = take_backup(home.plan(archive=None, settings=None, halts=None, allocator=None), AT, min_free=0)
    finally:
        holder.terminate()
        holder.wait(timeout=30)
    parts = {p.key: p for p in result.parts}
    assert parts["store:bars.duckdb"].status == BUSY and "never mid-write" in parts["store:bars.duckdb"].detail
    assert parts["ledger:paper"].status == OK and not result.complete
    assert not (result.set_dir / "stores").exists()


def test_a_writer_cannot_open_the_store_while_it_is_copied(home: Home, monkeypatch) -> None:
    store = home.data / "bars.duckdb"
    home.data.mkdir(parents=True)
    _store(store)
    real, tries = backup._copy_from, []

    def copy_and_try_a_writer(fd, root, rel, **kw):  # type: ignore[no-untyped-def]
        if rel.startswith("stores/") and not tries:  # the backup's copy, not the rehearsal's
            writer = subprocess.run([sys.executable, "-c", "import duckdb, sys; duckdb.connect(sys.argv[1])",
                                     str(store)], capture_output=True, text=True, timeout=60)
            tries.append(writer.returncode)
        return real(fd, root, rel, **kw)

    monkeypatch.setattr(backup, "_copy_from", copy_and_try_a_writer)
    result = take_backup(BackupPlan(home.dest, stores=(store,)), AT, min_free=0)
    assert tries == [1]  # the writer was refused while the copy ran: never mid-write (ADR-001)
    assert result.parts[0].status == OK
    writer = subprocess.run([sys.executable, "-c", "import duckdb, sys; duckdb.connect(sys.argv[1])", str(store)],
                            capture_output=True, timeout=60)
    assert writer.returncode == 0  # and may open once it is done


def test_stores_are_skipped_inside_the_decision_window_and_the_ledger_is_still_copied(home: Home) -> None:
    _full_home(home)
    out = io.StringIO()
    code = cli.main(["backup", "--to", str(home.dest)], layout=home.layout, plan=home.plan(), config_dir=home.config,
                    now=lambda: IN_WINDOW, out=out, min_free=0)
    assert code == cli.INCOMPLETE
    manifest = backup.read_manifest(backup.sets(home.dest)[-1])
    statuses = {f"{p['part']}:{p['name']}": p["status"] for p in manifest["parts"]}
    assert statuses["store:bars.duckdb"] == SKIPPED and statuses["ledger:paper"] == OK
    assert manifest["complete"] is False and "inside the daily decision window" in out.getvalue()


# --- the other parts -------------------------------------------------------------------------------------------

def test_the_archive_manifest_is_copied_first_cut_at_its_last_whole_line(home: Home, monkeypatch) -> None:
    archive = home.data / "botdata" / "archive"
    archive.mkdir(parents=True)
    lines = []
    for name in ("A_run.json", "B_run.json"):
        (archive / name).write_text(json.dumps({"name": name}))
        lines.append(json.dumps({"sha256": backup.sha256_file(archive / name), "file": name,
                                 "archived_at": "2026-12-01T00:00:00+00:00"}))
    (archive / "manifest.jsonl").write_text("\n".join(lines) + '\n{"sha256": "c')  # a line being written
    (archive / ".C_run.json.part").write_text("in flight")
    (archive / "manifest.jsonl.lock").write_text("")
    order = []
    real_write, real_copy = backup._write_new, backup._copy_path
    monkeypatch.setattr(backup, "_write_new", lambda root, rel, data, **kw: order.append(rel) or real_write(
        root, rel, data, **kw))
    monkeypatch.setattr(backup, "_copy_path", lambda src, root, rel, **kw: order.append(rel) or real_copy(
        src, root, rel, **kw))
    result = take_backup(BackupPlan(home.dest, archive=archive), AT, min_free=0)
    assert order[:3] == ["archive/manifest.jsonl", "archive/A_run.json", "archive/B_run.json"]
    assert (result.set_dir / "archive" / "manifest.jsonl").read_text() == "\n".join(lines) + "\n"
    assert sorted(p.name for p in (result.set_dir / "archive").iterdir()) == ["A_run.json", "B_run.json",
                                                                              "manifest.jsonl"]
    report = backup.rehearse(result.set_dir)
    assert report.ok and any("2 first-seen times" in n for n in report.notes)


def test_the_settings_copy_holds_no_account_id_and_the_original_is_untouched(home: Home) -> None:
    home.data.mkdir(parents=True)
    settings = home.data / "settings.toml"
    original = '[sec]\nuser_agent = "Velocity research ops@example.com"\n[account]\n' \
               'paper_allow_list = ["DU1234567"]\nlive_allow_list = ["U7654321"]\n'
    settings.write_text(original)
    result = take_backup(BackupPlan(home.dest, settings=settings), AT, min_free=0)
    copy = (result.set_dir / "settings" / "settings.toml").read_text()
    assert account_numbers(copy) == [] and "DU*****67" in copy and "U*****21" in copy
    assert "masked" in result.parts[0].detail and settings.read_text() == original
    assert backup.rehearse(result.set_dir).ok


def test_a_file_with_an_account_number_in_clear_is_not_backed_up(home: Home) -> None:
    halts = home.data / "halts"
    halts.mkdir(parents=True)
    (halts / "paper.json").write_text('{"words": "flatten DU1234567"}')
    result = take_backup(BackupPlan(home.dest, halts=halts), AT, min_free=0)
    assert result.parts[0].status == FAILED and "account number" in result.parts[0].detail
    assert "DU1234567" not in json.dumps(backup.read_manifest(result.set_dir))
    assert not (result.set_dir / "halts").exists()


# --- where, how much, and the sets --------------------------------------------------------------------------------

def test_the_destination_is_never_git_a_cloud_folder_or_a_source_folder(home: Home, tmp_path: Path) -> None:
    _full_home(home)
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    for dest, why in ((repo / "backups", "git work tree"), (home.data / "backups", "must be apart"),
                      (home.layout.allocator / "b", "must be apart"), (home.root, "must be apart")):
        with pytest.raises(BackupError, match=why):
            take_backup(BackupPlan(dest, **_fields(home)), AT, min_free=0)
        assert not dest.exists() or dest == home.root
    with pytest.raises(BackupError, match="Documents"):
        backup.check_destination(BackupPlan(home.root / "Documents" / "b"), home=home.root)
    with pytest.raises(BackupError, match="CloudStorage"):
        backup.check_destination(BackupPlan(home.root / "Library" / "CloudStorage" / "Drive" / "b"), home=home.root)
    assert protected_folder(home.dest, home.root) is None
    with pytest.raises(BackupError, match="absolute"):
        BackupPlan(Path("relative"))


def _fields(home: Home) -> dict:
    plan = home.plan()
    return dict(ledgers=plan.ledgers, stores=plan.stores, archive=plan.archive, settings=plan.settings,
                halts=plan.halts, allocator=plan.allocator)


def test_a_backup_never_fills_the_disk(home: Home) -> None:
    _full_home(home)
    with pytest.raises(BackupError, match="not enough free disk"):
        take_backup(home.plan(), AT, min_free=1 << 62)
    assert not home.dest.exists() or backup.sets(home.dest) == []
    assert not list(home.dest.glob("*.partial"))


def test_unchanged_files_are_hard_links_and_a_changed_old_copy_is_never_linked(home: Home) -> None:
    _full_home(home)
    first = take_backup(home.plan(), AT, min_free=0)
    second = take_backup(home.plan(), AT + dt.timedelta(days=1), min_free=0)
    assert second.linked >= 5
    same = lambda rel: (first.set_dir / rel).stat().st_ino == (second.set_dir / rel).stat().st_ino  # noqa: E731
    assert same("ledger/paper") and same("stores/bars.duckdb") and same("archive/LHX_run.json")
    _ledger(home, 3)
    rotten = first.set_dir / "halts" / "paper.json"
    os.chmod(rotten, 0o600)
    rotten.write_text('{"rotted": true}')  # the old copy changed on disk since (it is linked into the second set)
    third = take_backup(home.plan(), AT + dt.timedelta(days=2), min_free=0)
    assert (third.set_dir / "ledger" / "paper").stat().st_ino != (second.set_dir / "ledger" / "paper").stat().st_ino
    assert (third.set_dir / "halts" / "paper.json").read_text() == '{"schema": "velocity.halts.v1", "mode": "PAPER"}'
    assert backup.rehearse(third.set_dir).ok
    assert not backup.rehearse(second.set_dir).ok  # the rot is found, in every set that shares the file
    assert oct((third.set_dir / "ledger" / "paper").stat().st_mode & 0o777) == "0o400"  # set copies are read-only


def test_the_rehearsal_finds_a_changed_missing_or_extra_file(home: Home) -> None:
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)
    target = result.set_dir / "ledger" / "paper"
    os.chmod(target, 0o600)
    target.write_bytes(target.read_bytes().replace(b'"d1"', b'"d9"'))
    (result.set_dir / "stores" / "extra.bin").write_text("x")
    (result.set_dir / "archive" / "LHX_run.json").unlink()
    report = backup.rehearse(result.set_dir)
    assert not report.ok
    text = " | ".join(report.problems)
    assert "ledger/paper: its bytes are not the ones backed up" in text
    assert "stores/extra.bin: in the set but not in its manifest" in text
    assert "archive/LHX_run.json: in the manifest but not in the set" in text
    assert not backup.rehearse(home.dest / "nothing").ok


def test_prune_keeps_the_newest_sets_and_deletes_nothing_else(home: Home) -> None:
    _full_home(home)
    made = [take_backup(home.plan(keep=10), AT + dt.timedelta(days=d), min_free=0).set_dir for d in range(4)]
    unreadable = home.dest / "20200101T000000Z"
    unreadable.mkdir()
    (unreadable / "MANIFEST.json").write_text("{not json")
    (home.dest / "20200102T000000Z.partial").mkdir()
    (home.dest / "before-restore").mkdir()
    (home.dest / "notes.txt").write_text("the operator's")
    removed = backup.prune(home.dest, keep=2)
    assert removed == made[:2]
    assert sorted(p.name for p in home.dest.iterdir()) == sorted(
        ["20200101T000000Z", "20200102T000000Z.partial", "before-restore", "notes.txt", made[2].name, made[3].name])
    status = backup.status(home.dest, AT + dt.timedelta(days=3, hours=6))
    assert status["newest_complete"] == made[3].name and status["age_hours"] == 6.0
    assert status["unfinished"] == ["20200102T000000Z.partial"]
    assert status["sets"][0] == {"set": "20200101T000000Z", "readable": False,
                                 "error": status["sets"][0]["error"]}


def test_the_default_plan_names_the_imacs_paths(home: Home) -> None:
    plan = backup.default_plan(home.dest, layout=home.layout, config_dir=home.config)
    assert plan.ledgers == tuple(home.data / "ledger" / m for m in ("paper", "live_read_only", "live"))
    assert plan.stores == tuple(home.data / n for n in ("bars.duckdb", "broad.duckdb", "fundamentals.duckdb"))
    assert plan.archive == home.data / "botdata" / "archive" and plan.allocator == home.layout.allocator
    committed = backup.default_plan(home.dest, layout=home.layout)
    assert committed.ledgers == tuple(Path.home() / "velocity-data" / "ledger" / m
                                      for m in ("paper", "live_read_only", "live"))
    assert backup.DEFAULT_DESTINATION == Path.home() / "velocity-backups"


# --- the command and the job --------------------------------------------------------------------------------------

def test_daily_backs_up_then_rotates_and_status_reads_it(home: Home) -> None:
    _full_home(home)
    home.layout.logs.mkdir(parents=True)
    (home.layout.logs / "paper.log").write_text("hello\n")
    out = io.StringIO()
    rotation = default_rotation(home.layout, gateway_log=home.root / "none.log", ledgers=(home.ledger,),
                                data_dir=home.data)
    code = cli.main(["daily", "--to", str(home.dest)], layout=home.layout, plan=home.plan(), rotation=rotation,
                    config_dir=home.config, now=lambda: AT, out=out, min_free=0)
    assert code == cli.DONE, out.getvalue()
    assert "complete" in out.getvalue() and "paper.log: ROTATED" in out.getvalue()
    assert account_numbers(out.getvalue()) == []
    out = io.StringIO()
    assert cli.main(["status", "--to", str(home.dest)], now=lambda: AT, out=out) == cli.DONE
    assert json.loads(out.getvalue())["newest_complete"] == "20261216T021500Z"
    out = io.StringIO()
    assert cli.main(["rehearse", "--to", str(home.dest)], out=out) == cli.DONE and "PASS" in out.getvalue()
    with RuntimeLock.acquire(home.layout.run / "housekeeping.lock", now=AT):
        out = io.StringIO()
        assert cli.main(["daily", "--to", str(home.dest)], layout=home.layout, plan=home.plan(), rotation=rotation,
                        config_dir=home.config, now=lambda: AT, out=out, min_free=0) == cli.REFUSED
    assert cli.main(["nonsense"], out=io.StringIO()) == cli.REFUSED


def _plist(path: Path) -> dict:
    return plistlib.loads(path.read_bytes())


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in [k, *_strings(v)]]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def test_the_housekeeping_job_runs_daily_after_the_decision_window_and_before_the_research_loads() -> None:
    data = _plist(HOUSEKEEPING_PLIST)
    assert data["Label"] == HOUSEKEEPING_PLIST.stem == "com.velocity.housekeeping"
    assert data["RunAtLoad"] is False and data["KeepAlive"] is False and data["LimitLoadToSessionType"] == "Aqua"
    assert data["ProgramArguments"] == ["__HOME__/velocity-runtime/venv/bin/python",
                                        "__HOME__/velocity-runtime/app/scripts/velocity_backup.py", "daily", "--to",
                                        "__HOME__/velocity-backups"]
    lay = RuntimeLayout(Path(FAKE_HOME) / "velocity-runtime")
    real = lambda s: Path(s.replace("__HOME__", FAKE_HOME))  # noqa: E731
    assert real(data["StandardOutPath"]) == real(data["StandardErrorPath"]) == lay.log_path("housekeeping")
    assert real(data["WorkingDirectory"]) == lay.app
    for s in [*data["ProgramArguments"], data["WorkingDirectory"], data["StandardOutPath"]]:
        assert protected_folder(real(s), Path(FAKE_HOME)) is None, s
    text = HOUSEKEEPING_PLIST.read_text()
    assert account_numbers(text) == [] and redact(text) == text and "LIVE" not in text
    for s in _strings(data):
        assert not re.search(r"pass|token|secret|user|account|login|keychain|restore", s, re.I), s
    when = data["StartCalendarInterval"]
    assert set(when) == {"Hour", "Minute"}  # every day
    research = _plist(RESEARCH_PLIST)["StartCalendarInterval"][0]
    zones = (ZoneInfo("America/Vancouver"), dt.timezone(dt.timedelta(hours=-7)), dt.timezone(dt.timedelta(hours=-8)))
    checked = 0
    for zone in zones:
        day = dt.date(2027, 1, 1)
        while day.year == 2027:  # both US clock changes
            start = dt.datetime.combine(day, dt.time(when["Hour"], when["Minute"]), tzinfo=zone)
            assert not research_job.in_decision_window(start), start
            assert dt.time(20, 0) < start.astimezone(ET).time(), start
            loads = dt.datetime.combine(day, dt.time(research["Hour"], research["Minute"]), tzinfo=zone)
            assert loads - start == dt.timedelta(minutes=45)
            checked += 1
            day += dt.timedelta(days=1)
    assert checked == 3 * 365


def test_the_backup_and_rotation_code_never_signals_a_process_or_reaches_ibkr() -> None:
    for path in (ROOT / "velocity" / "runtime" / "backup.py", ROOT / "velocity" / "runtime" / "logrotate.py",
                 ROOT / "scripts" / "velocity_backup.py"):
        tree = ast.parse(path.read_text())
        names = {n.id if isinstance(n, ast.Name) else n.attr for n in ast.walk(tree)
                 if isinstance(n, (ast.Name, ast.Attribute))}
        assert not names & {"kill", "killpg", "send_signal", "terminate", "Popen", "subprocess"}, path.name
        imports = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imports |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert not any(m.startswith(("velocity.broker", "ib_insync", "ib_async", "velocity.engine.runner"))
                       for m in imports), path.name


# --- Juno's review round 1 (docs/reviews/S18-P05_JUNO_REVIEW_2026-12-16.md): the fixes ----------------------------

def _gone(home: Home) -> None:
    """A set of the full home, then both live folders lost (an incident, or the fresh install S18-P08 makes)."""
    import shutil

    shutil.rmtree(home.data)
    shutil.rmtree(home.layout.root)


def test_p1_1_a_kept_rehearsal_never_writes_into_the_runtime_or_data_folder(home: Home, tmp_path: Path) -> None:
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)
    _gone(home)
    common = dict(layout=home.layout, config_dir=home.config)
    for scratch in (home.layout.root, home.data, home.layout.logs / "x", home.data / "ledger", home.data / "halts",
                    home.root, home.dest / "x", home.dest):
        out = io.StringIO()
        code = cli.main(["rehearse", "--to", str(home.dest), "--scratch", str(scratch)], out=out, **common)
        assert code == cli.REFUSED and "must be apart" in out.getvalue(), (scratch, out.getvalue())
        assert not home.layout.root.exists() and not home.data.exists(), scratch  # nothing written: no live path
    assert not home.layout.allocator_path("PAPER").exists() and not home.ledger.exists()
    assert sorted(p.name for p in home.dest.iterdir()) == [result.set_dir.name]
    link = tmp_path / "looks-harmless"
    home.layout.root.mkdir(parents=True)
    link.symlink_to(home.layout.root)  # a link to the runtime folder is the runtime folder
    assert cli.main(["rehearse", "--to", str(home.dest), "--scratch", str(link)], out=io.StringIO(),
                    **common) == cli.REFUSED
    assert list(home.layout.root.iterdir()) == []
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    with pytest.raises(BackupError, match="git work tree"):
        backup.rehearse(result.set_dir, scratch=repo / "scratch")
    assert not (repo / "scratch").exists()


def test_p1_1_the_library_keeps_this_machines_own_folders_apart_with_no_list_given(home: Home, monkeypatch) -> None:
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)
    _gone(home)
    monkeypatch.setattr(backup, "RUNTIME_ROOT", home.layout.root)  # the iMac's own folders, here in tmp
    monkeypatch.setattr(backup, "DATA_ROOT", home.data)
    for scratch in (home.layout.root, home.data):
        with pytest.raises(BackupError, match="must be apart"):
            backup.rehearse(result.set_dir, scratch=scratch)  # no apart_from: fail closed all the same
        assert not scratch.exists()


def test_p2_1_set_names_are_shown_in_the_backup_the_rehearsal_and_the_restore_prompt(home: Home) -> None:
    _full_home(home)
    name, later = "20261216T021500Z", "20261217T021500Z"
    out = io.StringIO()
    assert cli.main(["backup", "--to", str(home.dest)], layout=home.layout, plan=home.plan(keep=1),
                    config_dir=home.config, now=lambda: AT, out=out, min_free=0) == cli.DONE
    assert f"set {name} in {home.dest}: complete" in out.getvalue() and "[token]" not in out.getvalue()
    out = io.StringIO()
    assert cli.main(["backup", "--to", str(home.dest)], layout=home.layout, plan=home.plan(keep=1),
                    config_dir=home.config, now=lambda: AT + dt.timedelta(days=1), out=out, min_free=0) == cli.DONE
    assert f"  pruned {name}\n" in out.getvalue()  # keep=1, and the newer set holds a good copy of every part
    out = io.StringIO()
    assert cli.main(["rehearse", "--to", str(home.dest), "--set", later], layout=home.layout,
                    config_dir=home.config, out=out) == cli.DONE
    assert f"rehearsal of {later}: PASS" in out.getvalue() and "[token]" not in out.getvalue()
    (home.data / "ledger" / "paper.head").unlink()
    asked, out = [], io.StringIO()
    at = AT + dt.timedelta(days=2)
    assert cli.main(["restore-ledger", "--mode", "PAPER", "--set", later, "--words", "anchor lost", "--to",
                     str(home.dest)], layout=home.layout, config_dir=home.config, now=lambda: at, out=out,
                    confirm=lambda prompt: asked.append(prompt) or later) == cli.DONE
    assert f"from the set {later}?" in asked[0] and "[token]" not in asked[0]
    assert f"from {later}, at seq 6" in out.getvalue()
    assert f"before-restore/{backup.stamp(at)}-paper" in out.getvalue() and "[token]" not in out.getvalue()
    # the text around a name is redacted as always; a value that is not a set's time is never let through
    assert cli._shown(f"set {name} for DU1234567 token=abcdef123456", [name]) == \
        f"set {name} for DU*****67 token=[token]"
    assert cli._shown("key ABCD1234EFGH5678", ["ABCD1234EFGH5678"]) == "key [token]"
    assert cli._shown(f"x{name}", [name]) == redact(f"x{name}")  # only a name standing alone


def test_p2_2_a_restore_refuses_a_ledger_that_is_not_damaged_unless_the_operator_says_so(home: Home) -> None:
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)  # seq 6
    _ledger(home, 3)  # seq 9, sound
    before = _state(home.data, home.layout.allocator)
    kw = dict(layout=home.layout, data_dir=home.data)
    with pytest.raises(RestoreRefused, match=r"not damaged: it opens cleanly at seq 9, at or beyond the set's seq 6"):
        backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="to be safe", now=AT, **kw)
    lock = str(home.data / "ledger" / "paper.lock")
    assert {k: v for k, v in _state(home.data, home.layout.allocator).items() if k != lock} == {
        k: v for k, v in before.items() if k != lock}
    assert not (home.dest / "before-restore").exists() or not any((home.dest / "before-restore").iterdir())
    out = io.StringIO()
    argv = ["restore-ledger", "--mode", "PAPER", "--set", result.set_dir.name, "--words", "to be safe", "--to",
            str(home.dest)]
    common = dict(layout=home.layout, config_dir=home.config, confirm=lambda prompt: result.set_dir.name)
    assert cli.main(argv, out=out, now=lambda: AT, **common) == cli.REFUSED  # type: ignore[arg-type]
    assert "is not damaged" in out.getvalue() and "--not-damaged" in out.getvalue()
    out = io.StringIO()
    assert cli.main(argv + ["--not-damaged"], out=out, now=lambda: AT, **common) == cli.DONE  # type: ignore[arg-type]
    assert "--not-damaged" in out.getvalue()
    record = json.loads(next((home.dest / "before-restore").glob("*/RESTORE.json")).read_text())
    assert record["state"] == "done" and record["before"]["damaged"] is False
    assert record["before"]["operator_said"] == "--not-damaged" and "seq 9" in record["before"]["found"]
    assert record["damaged"]["order_intents_after_restored_seq"] == ["VEL-3"]
    with AppendLog.open(home.ledger, mode="PAPER") as log:
        assert log.head == result.parts[0].hash
    # a ledger lost as a whole (no log, no .head) is damaged: restored without the word
    import shutil

    shutil.rmtree(home.data / "ledger")
    restored = backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="the ledger folder is gone",
                                     now=AT + dt.timedelta(days=1), **kw)
    record = json.loads(restored.record.read_text())
    assert not restored.not_damaged and record["before"] == {
        "damaged": True, "found": "its .head is missing (lost, alone or with the whole ledger)", "operator_said": None}


def test_p2_3_finder_files_and_other_parts_never_block_the_ledger_restore(home: Home) -> None:
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)
    for rel in (".DS_Store", "ledger/.DS_Store", "ledger/._paper", "stores/.DS_Store"):
        (result.set_dir / rel).write_bytes(b"\0\0\0\1Bud1")
    report = backup.rehearse(result.set_dir)
    assert report.ok, report.problems
    assert sum("a Finder file" in n for n in report.notes) == 4
    (result.set_dir / "stores" / "bars.duckdb").unlink()  # the operator freed space by deleting a store's copy
    (result.set_dir / "archive" / "notes.txt").write_text("the operator's")
    full = backup.rehearse(result.set_dir)
    assert not full.ok and any("stores/bars.duckdb: in the manifest but not" in p for p in full.problems)
    assert any("archive/notes.txt: in the set but not" in p for p in full.problems)
    assert backup.rehearse(result.set_dir, only={"ledger:paper"}).ok  # the ledger's folder only
    (result.set_dir / "ledger" / "stray").write_text("x")  # but an unlisted file beside the ledger still blocks it
    assert not backup.rehearse(result.set_dir, only={"ledger:paper"}).ok
    (result.set_dir / "ledger" / "stray").unlink()
    (home.data / "ledger" / "paper.head").unlink()
    restored = backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="anchor lost",
                                     layout=home.layout, data_dir=home.data, now=AT)
    assert restored.seq == 6
    assert not (home.data / "ledger" / ".DS_Store").exists() and not (home.data / "ledger" / "._paper").exists()


def test_p2_4_a_log_that_is_a_hard_link_to_the_ledger_is_never_cut(home: Home, monkeypatch) -> None:
    _ledger(home, 1, 2)
    ledger_files = _state(home.data)
    logs = home.layout.logs
    logs.mkdir(parents=True)
    os.link(home.ledger, logs / "paper.log")  # ln ~/velocity-data/ledger/paper ~/velocity-runtime/logs/paper.log
    gateway = home.root / "velocity-ibc" / "logs" / "paper-gateway.log"
    gateway.parent.mkdir(parents=True)
    gateway.write_text("window opened\n")
    plan = default_rotation(home.layout, gateway_log=gateway, ledgers=(home.ledger,), data_dir=home.data)
    with pytest.raises(RotationError, match="hard link"):
        rotate(plan, AT)
    assert gateway.read_text() == "window opened\n"  # an unsafe plan touches nothing
    out = io.StringIO()
    assert cli.main(["rotate"], layout=home.layout, rotation=plan, config_dir=home.config, now=lambda: AT,
                    out=out) == cli.FAILED
    assert "NOT rotated" in out.getvalue() and "hard link" in out.getvalue()
    monkeypatch.setattr(logrotate, "check_rotation", lambda plan: None)  # the link made after the plan's check
    results = {r.log.name: r for r in rotate(plan, AT)}
    assert results["paper.log"].status == logrotate.FAILED and "hard link" in results["paper.log"].detail
    assert results["paper-gateway.log"].status == logrotate.ROTATED  # one log's failure stops no other (P3-13)
    assert _state(home.data) == ledger_files  # not a byte of the ledger changed
    assert not (logs / "paper.log.2026-12-16").exists()


def test_p2_5_every_set_is_rehearsed_before_it_counts(home: Home, monkeypatch) -> None:
    _full_home(home)
    real = backup._backup_ledger

    def copy_then_rot(path, work):  # type: ignore[no-untyped-def]
        part = real(path, work)
        copy = work / "ledger" / "paper"
        os.chmod(copy, 0o600)
        data = bytearray(copy.read_bytes())
        data[10] ^= 1  # one bit flips between the copy and its rehearsal
        copy.write_bytes(bytes(data))
        return part

    monkeypatch.setattr(backup, "_backup_ledger", copy_then_rot)
    monkeypatch.setitem(backup._CHECKS, "store", lambda part, scratch: (["DuckDB cannot open it"], []))
    result = take_backup(home.plan(), AT, min_free=0)
    parts = {p.key: p for p in result.parts}
    for key in ("ledger:paper", "store:bars.duckdb"):
        assert parts[key].status == FAILED and "failed the rehearsal" in parts[key].detail, key
        assert parts[key].files == ()
    assert "its bytes are not the ones backed up" in parts["ledger:paper"].detail
    assert not any((result.set_dir / rel).exists() for rel in ("ledger/paper", "ledger/paper.head", "stores/bars.duckdb"))
    assert parts["archive:archive"].status == OK and not result.complete
    manifest = backup.read_manifest(result.set_dir)
    assert {p["part"]: p["status"] for p in manifest["parts"]}["ledger"] == FAILED and manifest["complete"] is False
    monkeypatch.undo()
    assert backup.rehearse(result.set_dir).ok  # a set holds only copies that passed


def test_p2_6_m1_the_snapshot_reads_the_anchor_before_the_log(home: Home, monkeypatch) -> None:
    _ledger(home, 1)  # seq 3
    watched = {home.ledger.resolve(), (home.data / "ledger" / "paper.head").resolve()}
    real, first = Path.read_bytes, []

    def read_then_the_engine_appends(self):  # type: ignore[no-untyped-def]
        data = real(self)
        if not first and self.resolve() in watched:
            first.append(self.name)
            _ledger(home, 2)  # three lines synced, then the anchor moved to seq 6, between the snapshot's two reads
        return data

    monkeypatch.setattr(Path, "read_bytes", read_then_the_engine_appends)
    snap = backup.ledger_snapshot(home.ledger)  # the other order reads a log behind the new anchor: a false alarm
    monkeypatch.undo()
    assert first == ["paper.head"]
    assert snap is not None and snap.seq == 3
    assert snap.log == b"".join(line + b"\n" for line in home.ledger.read_bytes().split(b"\n")[:3])
    with AppendLog.open(home.ledger) as log:
        assert len(list(log.records())) == 6


@pytest.mark.parametrize("change", [{"seq": 5}, "third"])
def test_p2_6_m2_the_rehearsal_checks_the_ledger_against_the_manifests_seq_and_hash(home: Home, change) -> None:
    _ledger(home, 1, 2)  # seq 6
    with AppendLog.open(home.ledger) as log:
        third = [r["hash"] for r in log.records()][2]
    result = take_backup(home.plan(stores=(), archive=None, settings=None, halts=None, allocator=None), AT, min_free=0)
    path = result.set_dir / "MANIFEST.json"
    manifest = json.loads(path.read_text())
    manifest["parts"][0].update(change if isinstance(change, dict) else {"seq": 3, "hash": third})  # files unchanged
    path.write_text(json.dumps(manifest))
    report = backup.rehearse(result.set_dir)
    assert not report.ok
    assert any("not at the backed-up seq" in p for p in report.problems), report.problems


def test_p2_6_m3_a_restore_refuses_a_set_that_changed_after_its_rehearsal(home: Home, monkeypatch) -> None:
    _ledger(home, 1, 2)
    result = take_backup(home.plan(stores=(), archive=None, settings=None, halts=None, allocator=None), AT, min_free=0)
    (home.data / "ledger" / "paper.head").unlink()
    before = _state(home.data, home.layout.root)
    real = backup.rehearse

    def rehearse_then_the_set_changes(set_dir, **kw):  # type: ignore[no-untyped-def]
        report = real(set_dir, **kw)
        log, head = result.set_dir / "ledger" / "paper", result.set_dir / "ledger" / "paper.head"
        lines = log.read_bytes().split(b"\n")[:3]  # another sound ledger: its first three lines and their anchor
        for f in (log, head):
            os.chmod(f, 0o600)
        log.write_bytes(b"".join(line + b"\n" for line in lines))
        head.write_text(json.dumps({"seq": 3, "hash": json.loads(lines[2])["hash"]}))
        return report

    monkeypatch.setattr(backup, "rehearse", rehearse_then_the_set_changes)
    with pytest.raises(RestoreRefused, match="changed after its rehearsal; nothing was changed"):
        backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="anchor lost", layout=home.layout,
                              data_dir=home.data, now=AT)
    assert _state(home.data, home.layout.root) == before
    assert not (home.dest / "before-restore").exists()


_AUDIT = r'''
import datetime as dt, json, os, sys
root, set_dir, ledger, runtime, data = sys.argv[1:6]
sys.path.insert(0, root)
from pathlib import Path
from velocity.runtime import backup
from velocity.runtime.layout import RuntimeLayout
layout = RuntimeLayout(Path(runtime))
watched = os.path.realpath(layout.allocator)
events, on = [], [False]
def hook(event, args):
    if not on[0]:
        return
    for a in args:
        try:
            text = os.path.abspath(os.fsdecode(a))
        except Exception:
            continue
        if text == watched or text.startswith(watched + os.sep):
            events.append([event, text])
sys.addaudithook(hook)
on[0] = True
result = backup.restore_ledger(Path(set_dir), Path(ledger), mode="PAPER", words="anchor lost", layout=layout,
                               data_dir=Path(data), now=dt.datetime(2026, 12, 17, 2, 15, tzinfo=dt.timezone.utc))
during = list(events)
events.clear()
with open(os.path.join(watched, "paper.json")) as fh:  # the control: a read of the allocator is seen
    fh.read()
on[0] = False
print(json.dumps({"during": during, "control": events, "seq": result.seq}))
'''


def test_p2_6_m5_the_restore_never_opens_lists_or_writes_the_allocator_folder(home: Home) -> None:
    """An audit hook, in a child process (a hook cannot be removed), records every audited event naming the live
    allocator folder while restore_ledger runs: none. The control read afterwards shows the hook sees one."""
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)
    home.allocator_file(9)
    (home.data / "ledger" / "paper.head").unlink()
    run = subprocess.run([sys.executable, "-c", _AUDIT, str(ROOT), str(result.set_dir), str(home.ledger),
                          str(home.layout.root), str(home.data)], capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    seen = json.loads(run.stdout.strip().splitlines()[-1])
    assert seen["seq"] == 6 and seen["during"] == []
    assert [e for e, _ in seen["control"]] == ["open"]
    assert json.loads(home.layout.allocator_path("PAPER").read_text())["high_water"] == 9


def test_p3_1_restore_json_is_written_before_the_ledger_is_touched_and_says_how_it_ended(home: Home,
                                                                                       monkeypatch) -> None:
    _ledger(home, 1, 2)
    result = take_backup(home.plan(stores=(), archive=None, settings=None, halts=None, allocator=None), AT, min_free=0)
    (home.data / "ledger" / "paper.head").unlink()
    real = backup.write_bytes

    def wrong_anchor(path, data):  # type: ignore[no-untyped-def]
        if Path(path).name == "paper.head":  # a sound-looking anchor that names another line
            data = json.dumps({"seq": 6, "hash": "b" * 64}).encode()
        return real(path, data)

    monkeypatch.setattr(backup, "write_bytes", wrong_anchor)
    with pytest.raises(RestoreRefused, match="RESTORED, BUT the ledger does not open"):
        backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="anchor lost", layout=home.layout,
                              data_dir=home.data, now=AT)
    record = json.loads(next((home.dest / "before-restore").glob("*/RESTORE.json")).read_text())
    assert record["state"] == "incomplete" and "does not open" in record["problem"]
    assert record["words"] == "anchor lost" and record["restored"]["seq"] == 6


def test_p3_1_a_crash_mid_restore_leaves_restore_json_started(home: Home, monkeypatch) -> None:
    _ledger(home, 1, 2)
    result = take_backup(home.plan(stores=(), archive=None, settings=None, halts=None, allocator=None), AT, min_free=0)
    (home.data / "ledger" / "paper.head").unlink()

    def power_cut(path, data):  # type: ignore[no-untyped-def]
        raise OSError("power cut")

    monkeypatch.setattr(backup, "write_bytes", power_cut)
    with pytest.raises(OSError, match="power cut"):
        backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="anchor lost", layout=home.layout,
                              data_dir=home.data, now=AT)
    record = json.loads((home.dest / "before-restore" / f"{backup.stamp(AT)}-paper" / "RESTORE.json").read_text())
    assert record["state"] == "started" and record["damaged"]["head_was"] == "absent"


def test_p3_2_a_disk_error_is_printed_through_redact_never_as_a_traceback(home: Home, monkeypatch) -> None:
    import errno

    _full_home(home)

    def disk_error(*args, **kw):  # type: ignore[no-untyped-def]
        raise OSError(errno.EIO, "Input/output error writing for DU1234567", "/Volumes/Drive/velocity-backups")

    monkeypatch.setattr(backup, "take_backup", disk_error)
    out = io.StringIO()
    assert cli.main(["backup", "--to", str(home.dest)], layout=home.layout, plan=home.plan(), config_dir=home.config,
                    now=lambda: AT, out=out, min_free=0) == cli.FAILED
    assert "ERROR: OSError" in out.getvalue() and "DU*****67" in out.getvalue()
    assert account_numbers(out.getvalue()) == []
    monkeypatch.setattr(backup, "restore_ledger", disk_error)
    out = io.StringIO()
    assert cli.main(["restore-ledger", "--mode", "PAPER", "--set", "20261216T021500Z", "--words", "w", "--to",
                     str(home.dest)], layout=home.layout, config_dir=home.config, now=lambda: AT, out=out,
                    confirm=lambda prompt: "20261216T021500Z") == cli.FAILED
    assert "NOT COMPLETE" in out.getvalue() and "before-restore" in out.getvalue()
    assert account_numbers(out.getvalue()) == []


def test_p3_3_and_p3_4_no_destination_on_an_unmounted_drive_or_in_the_runtime_folder(home: Home) -> None:
    _full_home(home)
    for dest in (home.layout.root, home.layout.logs / "b", home.layout.run / "b"):
        with pytest.raises(BackupError, match="must be apart"):
            take_backup(BackupPlan(dest, **_fields(home), runtime=home.layout.root), AT, min_free=0)
        assert not dest.exists() or dest == home.layout.root
    assert backup.default_plan(home.dest, layout=home.layout, config_dir=home.config).runtime == home.layout.root
    with pytest.raises(BackupError, match="not a mounted drive"):
        backup.check_destination(BackupPlan(Path("/Volumes/NoSuchDrive-S18P05/velocity-backups")))
    assert not Path("/Volumes/NoSuchDrive-S18P05").exists()


def test_p3_11_a_tampered_manifest_never_writes_outside_the_scratch_folder(home: Home, tmp_path: Path) -> None:
    _ledger(home, 1)
    result = take_backup(home.plan(stores=(), archive=None, settings=None, halts=None, allocator=None), AT, min_free=0)
    path = result.set_dir / "MANIFEST.json"
    good = json.loads(path.read_text())
    for files, name in (([{"path": "ledger/../../escape", "size": 1, "sha256": "0" * 64}], "paper"),
                        ([{"path": "/tmp/escape-s18p05", "size": 1, "sha256": "0" * 64}], "paper"),
                        ([{"path": "halts/paper", "size": 1, "sha256": "0" * 64}], "paper"),
                        (good["parts"][0]["files"], "../escape")):
        manifest = json.loads(json.dumps(good))
        manifest["parts"][0].update(files=files, name=name)
        path.write_text(json.dumps(manifest))
        scratch = tmp_path / f"scratch-{len(list(tmp_path.iterdir()))}"
        report = backup.rehearse(result.set_dir, scratch=scratch)
        assert not report.ok and any("tampered" in p for p in report.problems), report.problems
        assert not (tmp_path / "escape").exists() and not Path("/tmp/escape-s18p05").exists()
        assert not (scratch / f"rehearsal-{result.set_dir.name}" / "escape").exists()
        assert not (scratch / "escape").exists()


def test_p3_12_restore_json_records_where_the_damaged_log_has_another_history(home: Home) -> None:
    _ledger(home, 1, 2)
    result = take_backup(home.plan(stores=(), archive=None, settings=None, halts=None, allocator=None), AT, min_free=0)
    for name in ("paper", "paper.head", "paper.lock"):
        (home.data / "ledger" / name).unlink()
    _ledger(home, 7, 8, 9)  # another history, seq 9
    (home.data / "ledger" / "paper.head").unlink()  # and then damaged
    restored = backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="anchor lost",
                                     layout=home.layout, data_dir=home.data, now=AT)
    record = json.loads(restored.record.read_text())
    assert record["damaged"]["first_seq_unlike_restored"] == 1  # a fork, not only a lost tail
    assert record["damaged"]["order_intents_after_restored_seq"] == ["VEL-9"]


# --- Juno's review round 2 (same file, "Round 2"): R2-P3-1 to R2-P3-4 -------------------------------------------

# Valid JSON that is not an object, and a value nested too deeply for Python's reader. AppendLog.open raises
# AttributeError and RecursionError for them, not LedgerCorrupt: that reader is the ledger owner's to fix
# (velocity/ledger/log.py, _verify); here the backup and the restore must survive it.
NOT_AN_OBJECT = {"array": b"[1,2,3]", "text": b'"text"', "nested": b"[" * 100_000 + b"]" * 100_000}


def _spoil(ledger: Path, number: int, line: bytes) -> None:
    """Line ``number`` (from 1) of the ledger's log becomes ``line``; the anchor is left as it is."""
    lines = ledger.read_bytes().split(b"\n")
    lines[number - 1] = line
    ledger.write_bytes(b"\n".join(lines))


@pytest.mark.parametrize("shape", sorted(NOT_AN_OBJECT))
def test_r2_p3_1_a_ledger_line_that_is_not_an_object_is_damage_the_restore_repairs(home: Home, shape: str) -> None:
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)  # seq 6
    _ledger(home, 3)  # seq 9; VEL-3's intent is line 9
    _spoil(home.ledger, 8, NOT_AN_OBJECT[shape])
    with pytest.raises(Exception):  # the engine cannot open it either, whatever its reader raises
        AppendLog.open(home.ledger)
    allocator = _state(home.layout.allocator)
    out = io.StringIO()
    code = cli.main(["restore-ledger", "--mode", "PAPER", "--set", result.set_dir.name, "--words", "a line is garbage",
                     "--to", str(home.dest)], layout=home.layout, config_dir=home.config, now=lambda: AT, out=out,
                    confirm=lambda prompt: result.set_dir.name)
    assert code == cli.DONE, out.getvalue()  # damage: no --not-damaged needed, and no traceback
    assert "restored:" in out.getvalue() and "Traceback" not in out.getvalue()
    record = json.loads(next((home.dest / "before-restore").glob("*/RESTORE.json")).read_text())
    assert record["state"] == "done" and record["before"]["damaged"] is True
    assert record["before"]["operator_said"] is None
    assert record["before"]["found"].startswith("it does not open: ")
    assert record["damaged"]["readable_lines_after_restored_seq"] == 2  # lines 7 and 9; the spoilt one is skipped
    assert record["damaged"]["order_intents_after_restored_seq"] == ["VEL-3"]
    with AppendLog.open(home.ledger, mode="PAPER") as log:
        assert log.head == result.parts[0].hash
    assert _state(home.layout.allocator) == allocator


def _in_check(path: object) -> bool:
    """Whether ``path`` lies in a restore check's work folder (``.restore-check-*``, beside the sets)."""
    return any(p.name.startswith(".restore-check-") for p in Path(str(path)).parents)


def _fail_in_check(monkeypatch, step: str, exc: BaseException, live: Path) -> None:  # type: ignore[no-untyped-def]
    """The restore's check of the current ledger ``live`` meets ``exc``: reading the live files ("read"), creating
    ("create") or writing ("write") its work copy beside the sets, or in the reader that opens the copy ("open"; it
    creates its lock file there)."""

    def fail(*args: object, **kw: object) -> None:
        raise exc

    if step == "read":
        monkeypatch.setattr(backup, "_read_whole", fail)  # only that check reads with it
    elif step in ("create", "write"):
        real_new, real_write_all, fds = backup._new_file, backup._write_all, set()

        def new_file(path: Path) -> int:
            if step == "create" and _in_check(path):
                fail()
            fd = real_new(path)
            if _in_check(path):
                fds.add(fd)
            return fd

        def write_all(fd: int, data: bytes) -> None:
            if fd in fds:
                fds.discard(fd)  # its number is reused once it is closed
                fail()
            real_write_all(fd, data)

        monkeypatch.setattr(backup, "_new_file", new_file)
        monkeypatch.setattr(backup, "_write_all", write_all)
    else:  # both checks open their copy with no mode: the set's copy holds the set's log, this one the live log
        real_open, live_log = AppendLog.open, live.read_bytes()
        monkeypatch.setattr(AppendLog, "open", lambda path, **kw: fail() if _in_check(path)
                            and Path(path).read_bytes() == live_log else real_open(path, **kw))


@pytest.mark.parametrize("step, error", [("read", MemoryError), ("create", MemoryError), ("open", MemoryError),
                                         ("create", TypeError)])
def test_r2_p3_1_a_check_that_fails_for_no_sign_of_damage_never_replaces_a_ledger_unasked(home: Home, monkeypatch,
                                                                                       step: str, error) -> None:
    """Only the reader's failures show damage. Any other error in the check (memory, a defect) leaves the ledger's
    state unknown: refused, nothing changed, unless the operator says --not-damaged, which is recorded (P2-2). Each
    step of the check is pinned: the read of the live files, the work copy (R3-P3-1) and the reader on that copy. The
    copy has a step of its own, so even an error the reader's step counts as damage (a TypeError) shows nothing
    there."""
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)  # seq 6
    _ledger(home, 3)  # seq 9, sound
    before = _state(home.data, home.layout.allocator)
    _fail_in_check(monkeypatch, step, error("the check failed"), home.ledger)
    name = error.__name__
    kw = dict(layout=home.layout, data_dir=home.data, now=AT)
    with pytest.raises(RestoreRefused, match=rf"is not shown to be damaged: it could not be checked \({name}"):
        backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="w", **kw)  # type: ignore[arg-type]
    lock = str(home.data / "ledger" / "paper.lock")
    assert {k: v for k, v in _state(home.data, home.layout.allocator).items() if k != lock} == {
        k: v for k, v in before.items() if k != lock}
    assert not (home.dest / "before-restore").exists()
    restored = backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="it cannot be opened",
                                     not_damaged=True, **kw)  # type: ignore[arg-type]
    record = json.loads(restored.record.read_text())
    assert restored.not_damaged and record["before"]["damaged"] is None
    assert record["before"]["operator_said"] == "--not-damaged" and name in record["before"]["found"]


@pytest.mark.parametrize("shape, line", [("array", 2), ("nested", 2), ("nested", 6)])
def test_r2_p3_1_a_ledger_line_that_is_not_an_object_fails_its_part_never_the_daily_backup(home: Home, shape: str,
                                                                                         line: int) -> None:
    _full_home(home)  # seq 6: line 6 is the one the anchor names, which the snapshot reads itself
    _spoil(home.ledger, line, NOT_AN_OBJECT[shape])
    source = home.ledger.read_bytes()
    home.layout.logs.mkdir(parents=True)
    (home.layout.logs / "paper.log").write_text("hello\n")
    rotation = default_rotation(home.layout, gateway_log=home.root / "none.log", ledgers=(home.ledger,),
                                data_dir=home.data)
    out = io.StringIO()
    code = cli.main(["daily", "--to", str(home.dest)], layout=home.layout, plan=home.plan(), rotation=rotation,
                    config_dir=home.config, now=lambda: AT, out=out, min_free=0)
    text = out.getvalue()
    assert code == cli.FAILED and "Traceback" not in text and "ERROR" not in text, text
    assert "ledger:paper: FAILED" in text and "paper.log: ROTATED" in text  # the rotation still ran
    why = "is not the line its anchor names" if line == 6 else "the restored copy does not open"
    assert why in text
    assert not list(home.dest.glob("*.partial"))
    manifest = backup.read_manifest(home.dest / "20261216T021500Z")
    statuses = {f"{p['part']}:{p['name']}": p["status"] for p in manifest["parts"]}
    assert statuses.pop("ledger:paper") == FAILED and set(statuses.values()) == {OK}  # every other part backed up
    copies = home.dest / "20261216T021500Z" / "ledger"
    assert not copies.exists() or not any(copies.iterdir())  # a set holds only copies that passed
    assert home.ledger.read_bytes() == source  # only read


def test_r2_p3_1_any_error_in_one_parts_copy_is_that_parts_failed_and_the_rest_still_counts(home: Home,
                                                                                         monkeypatch) -> None:
    _full_home(home)

    def unexpected(*args, **kw):  # type: ignore[no-untyped-def]
        raise RecursionError("maximum recursion depth exceeded while decoding a JSON array")

    monkeypatch.setattr(backup, "_backup_archive", unexpected)
    result = take_backup(home.plan(), AT, min_free=0)
    parts = {p.key: p for p in result.parts}
    assert parts["archive:archive"].status == FAILED and "RecursionError" in parts["archive:archive"].detail
    assert {k: p.status for k, p in parts.items() if k != "archive:archive"} == {
        "ledger:paper": OK, "store:bars.duckdb": OK, "settings:settings.toml": OK, "halts:halts": OK,
        "allocator:allocator": OK}
    assert result.set_dir.name == "20261216T021500Z" and not list(home.dest.glob("*.partial"))


def test_r2_p3_1_any_error_in_one_parts_rehearsal_is_that_parts_problem_and_the_rest_still_counts(home: Home) -> None:
    _full_home(home)
    halt = home.data / "halts" / "paper.json"
    halt.write_bytes(b'{"x": ' + NOT_AN_OBJECT["nested"] + b"}")  # its JSON reader raises RecursionError
    result = take_backup(home.plan(), AT, min_free=0)
    parts = {p.key: p for p in result.parts}
    assert parts["halts:halts"].status == FAILED and "failed the rehearsal" in parts["halts:halts"].detail
    assert "RecursionError" in parts["halts:halts"].detail and not (result.set_dir / "halts" / "paper.json").exists()
    assert {k: p.status for k, p in parts.items() if k != "halts:halts"} == {
        "ledger:paper": OK, "store:bars.duckdb": OK, "archive:archive": OK, "settings:settings.toml": OK,
        "allocator:allocator": OK}
    report = backup.rehearse(result.set_dir)
    assert report.ok and "halts:halts" not in report.checked  # the set holds only copies that passed


def test_r2_p3_1_a_restored_ledger_the_reader_chokes_on_is_recorded_incomplete(home: Home, monkeypatch) -> None:
    _ledger(home, 1, 2)
    result = take_backup(home.plan(stores=(), archive=None, settings=None, halts=None, allocator=None), AT, min_free=0)
    (home.data / "ledger" / "paper.head").unlink()
    real = backup.write_bytes

    def spoilt_log(path, data):  # type: ignore[no-untyped-def]
        if Path(path).name == "paper":  # the disk keeps another line 2 than the one written
            lines = data.split(b"\n")
            data = b"\n".join([lines[0], b"[1,2,3]", *lines[2:]])
        return real(path, data)

    monkeypatch.setattr(backup, "write_bytes", spoilt_log)
    with pytest.raises(RestoreRefused, match="RESTORED, BUT the ledger does not open"):
        backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="anchor lost", layout=home.layout,
                              data_dir=home.data, now=AT)
    record = json.loads(next((home.dest / "before-restore").glob("*/RESTORE.json")).read_text())
    assert record["state"] == "incomplete" and "AttributeError" in record["problem"]  # never left "started"


def test_r2_p3_1_a_manifest_nested_too_deeply_is_an_unreadable_set_never_a_crash(home: Home) -> None:
    _full_home(home)
    bad = home.dest / "20200101T000000Z"
    bad.mkdir(parents=True)
    (bad / "MANIFEST.json").write_bytes(b'{"x": ' + NOT_AN_OBJECT["nested"] + b"}")
    with pytest.raises(ValueError, match="nested too deeply"):
        backup.read_manifest(bad)
    result = take_backup(home.plan(keep=1), AT, min_free=0)  # the link search and prune skip it
    assert result.complete and bad.exists()  # an unreadable set is kept as evidence
    assert backup.status(home.dest, AT)["sets"][0]["readable"] is False
    assert not backup.rehearse(bad).ok


def test_r2_p3_1_any_other_error_is_printed_through_redact_never_as_a_traceback(home: Home, monkeypatch) -> None:
    _full_home(home)

    def unexpected(*args, **kw):  # type: ignore[no-untyped-def]
        raise AttributeError("'list' object has no attribute 'get' near DU1234567")

    monkeypatch.setattr(backup, "take_backup", unexpected)
    out = io.StringIO()
    assert cli.main(["backup", "--to", str(home.dest)], layout=home.layout, plan=home.plan(), config_dir=home.config,
                    now=lambda: AT, out=out, min_free=0) == cli.FAILED
    assert "ERROR: AttributeError" in out.getvalue() and account_numbers(out.getvalue()) == []
    monkeypatch.setattr(backup, "restore_ledger", unexpected)
    out = io.StringIO()
    assert cli.main(["restore-ledger", "--mode", "PAPER", "--set", "20261216T021500Z", "--words", "w", "--to",
                     str(home.dest)], layout=home.layout, config_dir=home.config, now=lambda: AT, out=out,
                    confirm=lambda prompt: "20261216T021500Z") == cli.FAILED
    assert "NOT COMPLETE: AttributeError" in out.getvalue() and "before-restore" in out.getvalue()
    assert account_numbers(out.getvalue()) == []


def test_r2_p3_2_a_set_name_inside_a_labelled_value_never_shows_the_value() -> None:
    name = "20261216T021500Z"
    for text in (f"token=ab_{name}_Abc123def456XyZ", f"secret: {name}-Zx9Qw8Er7Ty6", f"password={name}",
                 f"https://x.example/?t=ab-{name}-Q1w2E3r4T5 done", f"123456789:{'a' * 12}_{name}_{'B' * 12}",
                 f"{'Ab1' * 7}_{name}"):
        assert cli._shown(text, [name]) == redact(text), text  # Juno's leak: the label hides its whole value
    assert cli._shown("token=ab_20261216T021500Z_Abc123def456XyZ", [name]) == "token=[token]"
    assert cli._shown(f"token=abcdef123456 set {name} done", [name]) == f"token=[token] set {name} done"
    assert cli._shown(f"{cli._stand_in(0)} {name}", [name]) == redact(f"{cli._stand_in(0)} {name}")  # no mix-up
    try:
        register_secret(f"pw_{name}_x1")  # a registered secret around a name: hidden whole, the name with it
        assert cli._shown(f"login pw_{name}_x1 ok", [name]) == "login [secret] ok"
    finally:
        clear_secrets()
    # Any text: what is shown is redact(text), except a name standing alone where redact shows [token]
    alone = re.compile(rf"(?<![A-Za-z0-9]){name}(?![A-Za-z0-9])")
    pieces = [name, name, "token=", "secret:", "?t=", "api_key=", "_", "-", " ", "/", "=", ":", "x", "DU1234567",
              "Abc123def456XyZ", "ABCD1234EFGH5678", "123456789:", "a" * 25, "Q1w2E3r4T5y6U7i8O9p0"]
    rng, names_shown = random.Random(20261216), 0
    for _ in range(20_000):
        text = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 8)))
        shown = cli._shown(text, [name])
        assert alone.sub("[token]", shown) == redact(text), text
        names_shown += name in shown
    assert names_shown > 2_000  # and the names do show


# --- R2-P3-3: the claims Juno's surviving mutants showed untested (N6b, N12, N13, N14, N15, N16b, N22) ----------

def test_r2_p3_3_a_log_that_fails_to_rotate_makes_rotate_and_daily_exit_1(home: Home) -> None:
    """N13, N14: the runbook's exit 1 when a log is FAILED, for ``rotate`` and for ``daily``."""
    _full_home(home)
    logs = home.layout.logs
    logs.mkdir(parents=True)
    (logs / "paper.log").write_text("engine line\n")
    (logs / "paper.log.2026-12-16").mkdir()  # today's copy cannot be written: a real failure, not a fake
    gateway = home.root / "velocity-ibc" / "logs" / "paper-gateway.log"
    gateway.parent.mkdir(parents=True)
    gateway.write_text("window opened\n")
    rotation = default_rotation(home.layout, gateway_log=gateway, ledgers=(home.ledger,), data_dir=home.data)
    common = dict(layout=home.layout, rotation=rotation, config_dir=home.config, now=lambda: AT)
    out = io.StringIO()
    assert cli.main(["rotate"], out=out, **common) == cli.FAILED  # type: ignore[arg-type]
    assert "paper.log: FAILED" in out.getvalue() and "paper-gateway.log: ROTATED" in out.getvalue()
    assert (logs / "paper.log").read_text() == "engine line\n"  # never cut without its copy
    out = io.StringIO()
    assert cli.main(["daily", "--to", str(home.dest)], out=out, plan=home.plan(), min_free=0,
                    **common) == cli.FAILED  # type: ignore[arg-type]
    assert "set 20261216T021500Z" in out.getvalue() and ": complete" in out.getvalue()
    assert "paper.log: FAILED" in out.getvalue()
    assert backup.read_manifest(home.dest / "20261216T021500Z")["complete"] is True  # the backup itself counted


def test_r2_p3_3_a_log_whose_old_copies_cannot_be_deleted_is_failed(home: Home, monkeypatch) -> None:
    """N12: a prune failure marks the log FAILED (the day's copy is made and the log cut; the old copy stays)."""
    logs = home.layout.logs
    logs.mkdir(parents=True)
    log, old = logs / "paper.log", logs / "paper.log.2026-01-01"
    log.write_text("line\n")
    old.write_text("old")
    real = Path.unlink

    def refuse_the_old_copy(self, *args, **kw):  # type: ignore[no-untyped-def]
        if self == old:
            raise PermissionError(13, "Operation not permitted", str(self))
        return real(self, *args, **kw)

    monkeypatch.setattr(Path, "unlink", refuse_the_old_copy)
    plan = RotationPlan((log,), keep_days=3)
    result = rotate(plan, AT)[0]
    assert result.status == logrotate.FAILED and "old copies not pruned" in result.detail
    assert result.copy == logs / "paper.log.2026-12-16" and log.read_text() == "" and old.exists()
    log.write_text("next\n")
    out = io.StringIO()
    assert cli.main(["rotate"], layout=home.layout, rotation=plan, config_dir=home.config, now=lambda: AT,
                    out=out) == cli.FAILED
    assert "paper.log: FAILED" in out.getvalue() and "not pruned" in out.getvalue()


def test_r2_p3_3_a_paper_restore_from_a_set_holding_paper_and_live_ledgers(home: Home) -> None:
    """N15: the iMac's normal set after S16 holds both ledgers in ``ledger/``. The LIVE ledger's files never block the
    PAPER restore, and the LIVE ledger is never touched."""
    _full_home(home)
    live = home.data / "ledger" / "live"
    with AppendLog.open(live, mode="LIVE") as log:
        log.append("decision", {**DECISION, "decision_id": "L1", "mode": "LIVE"}, now=NOW)
    result = take_backup(home.plan(ledgers=(home.ledger, live)), AT, min_free=0)
    assert {p.key: p.status for p in result.parts if p.part == "ledger"} == {"ledger:paper": OK, "ledger:live": OK}
    assert sorted(p.name for p in (result.set_dir / "ledger").iterdir()) == ["live", "live.head", "paper",
                                                                               "paper.head"]
    report = backup.rehearse(result.set_dir, only={"ledger:paper"})
    assert report.ok and report.checked == ["ledger:paper"], report.problems
    (home.data / "ledger" / "paper.head").unlink()
    live_files = {k: v for k, v in _state(home.data / "ledger").items() if Path(k).name.startswith("live")}
    restored = backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="anchor lost",
                                     layout=home.layout, data_dir=home.data, now=AT)
    assert restored.seq == 6
    assert {k: v for k, v in _state(home.data / "ledger").items() if Path(k).name.startswith("live")} == live_files
    with AppendLog.open(home.ledger, mode="PAPER") as paper, AppendLog.open(live, mode="LIVE") as live_log:
        assert paper.head == result.parts[0].hash and len(list(live_log.records())) == 1


def test_r2_p3_3_an_unknown_dotfile_in_a_set_is_still_a_problem(home: Home) -> None:
    """N16b: only Finder's ``.DS_Store`` and ``._*`` are notes; any other file the manifest does not list blocks."""
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)
    for rel in (".hidden", "ledger/.paper.swp", "stores/.DS_Store.bak"):
        (result.set_dir / rel).write_text("x")
    report = backup.rehearse(result.set_dir)
    assert sorted(p.split(":")[0] for p in report.problems) == [".hidden", "ledger/.paper.swp", "stores/.DS_Store.bak"]
    assert not any("a Finder file" in n for n in report.notes)
    (home.data / "ledger" / "paper.head").unlink()
    with pytest.raises(RestoreRefused, match=r"ledger/\.paper\.swp: in the set but not in its manifest"):
        backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="anchor lost", layout=home.layout,
                              data_dir=home.data, now=AT)


def test_r2_p3_3_a_destination_stays_apart_from_this_machines_folders_a_plan_does_not_name(home: Home, tmp_path: Path,
                                                                                         monkeypatch) -> None:
    """N22: whatever a plan names, never this machine's own runtime folder, data folder, halts or settings folder."""
    monkeypatch.setattr(backup, "RUNTIME_ROOT", home.layout.root)  # the iMac's own folders, here in tmp
    monkeypatch.setattr(backup, "DATA_ROOT", home.data)
    monkeypatch.setattr(backup, "HALT_FOLDER", home.data / "halts")
    monkeypatch.setattr(backup, "LOCAL_SETTINGS", home.data / "settings.toml")
    for dest in (home.layout.root / "b", home.layout.allocator, home.data / "b", home.data / "halts" / "b", home.root):
        with pytest.raises(BackupError, match="must be apart"):
            take_backup(BackupPlan(dest), AT, min_free=0)  # a plan that names nothing of this machine's
        assert not dest.exists(), dest
    assert take_backup(BackupPlan(tmp_path / "elsewhere"), AT, min_free=0).complete  # the control


def test_r2_p3_3_a_kept_scratch_folder_must_be_new_or_empty(home: Home, tmp_path: Path) -> None:
    """N6b: a rehearsal never writes beside the operator's own files."""
    _ledger(home, 1)
    result = take_backup(home.plan(stores=(), archive=None, settings=None, halts=None, allocator=None), AT, min_free=0)
    used, a_file = tmp_path / "used", tmp_path / "a-file"
    used.mkdir()
    (used / "mine.txt").write_text("the operator's")
    a_file.write_text("x")
    for scratch in (used, a_file):
        with pytest.raises(BackupError, match="must be new or empty"):
            backup.rehearse(result.set_dir, scratch=scratch)
    assert sorted(p.name for p in used.iterdir()) == ["mine.txt"] and a_file.read_text() == "x"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert backup.rehearse(result.set_dir, scratch=empty).ok


# --- R2-P3-4: the folder guards compare names as the iMac's APFS disk does --------------------------------------

def _other_case(path: Path) -> Path:
    """The same folder on the iMac's case-insensitive disk; another folder on this one."""
    return Path(str(path).replace("velocity-runtime", "Velocity-Runtime").replace("velocity-data", "VELOCITY-DATA"))


def test_r2_p3_4_the_folder_guards_ignore_case_as_the_imacs_disk_does(home: Home) -> None:
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)
    _gone(home)
    common = dict(layout=home.layout, config_dir=home.config)
    for live in (home.layout.root, home.layout.allocator, home.data, home.data / "ledger"):
        scratch = _other_case(live)
        assert scratch != live
        out = io.StringIO()
        code = cli.main(["rehearse", "--to", str(home.dest), "--scratch", str(scratch)], out=out, **common)
        assert code == cli.REFUSED and "must be apart" in out.getvalue(), (scratch, out.getvalue())
        assert not scratch.exists()
    for plan in (BackupPlan(_other_case(home.data / "b"), **_fields(home)),
                 BackupPlan(_other_case(home.layout.logs / "b"), runtime=home.layout.root)):
        with pytest.raises(BackupError, match="must be apart"):
            backup.check_destination(plan)
    with pytest.raises(RestoreRefused, match="high-water mark must be apart"):
        backup.restore_ledger(result.set_dir, _other_case(home.layout.allocator) / "paper", mode="PAPER", words="w",
                              layout=home.layout, data_dir=home.data, now=AT)
    assert not _other_case(home.layout.root).exists()
    with pytest.raises(BackupError, match="not a mounted drive"):  # /volumes is /Volumes on the iMac
        backup.check_destination(BackupPlan(Path("/volumes/NoSuchDrive-S18P05/velocity-backups")))
    never = default_rotation(home.layout, ledgers=(home.ledger,), data_dir=home.data).never_touch
    with pytest.raises(RotationError, match="lies in"):
        rotate(RotationPlan((_other_case(home.data / "ledger" / "engine.log"),), never_touch=never), AT)
    # and Unicode normalization: an accented letter, composed or not, is one name on APFS
    assert same_or_inside(Path("/Users/x/Cafe\u0301/b"), Path("/Users/x/caf\u00e9"))
    assert same_or_inside(Path("/Users/x/CAF\u00c9"), Path("/Users/x/cafe\u0301"))
    assert not same_or_inside(Path("/Users/x/cafe/b"), Path("/Users/x/caf\u00e9"))
    assert not same_or_inside(Path("/Users/x/velocity-data2"), Path("/Users/x/velocity-data"))
    assert same_or_inside(Path("/Users/x"), Path("/"))


# --- Juno's review round 3 (same file, "Round 3"): R3-P3-1 and R3-P3-2 ------------------------------------------

def _restore_argv(home: Home, set_name: str, words: str) -> list[str]:
    return ["restore-ledger", "--mode", "PAPER", "--set", set_name, "--words", words, "--to", str(home.dest)]


def _unchanged_but_the_lock(home: Home, before: dict[str, tuple[int, int, int, bytes]]) -> None:
    """Nothing in the data folder or the allocator changed, except the ledger's lock file the restore takes."""
    lock = str(home.data / "ledger" / "paper.lock")
    assert {k: v for k, v in _state(home.data, home.layout.allocator).items() if k != lock} == {
        k: v for k, v in before.items() if k != lock}


def _refused_unknown_then_restored_when_told(home: Home, set_dir: Path, seq_hash: str,
                                             before: dict[str, tuple[int, int, int, bytes]],
                                             error: str) -> tuple[str, dict]:
    """A sound ledger whose check failed with ``error`` (no sign of damage): refused with nothing changed and no check
    folder left, then replaced with --not-damaged, which is recorded. The refusal's text and RESTORE.json."""
    argv = _restore_argv(home, set_dir.name, "to be safe")
    common = dict(layout=home.layout, config_dir=home.config, confirm=lambda prompt: set_dir.name)
    out = io.StringIO()
    assert cli.main(argv, out=out, now=lambda: AT, **common) == cli.REFUSED  # type: ignore[arg-type]
    text = out.getvalue()
    assert f"is not shown to be damaged: it could not be checked ({error}: " in text, text
    assert "--not-damaged" in text and "Traceback" not in text
    _unchanged_but_the_lock(home, before)
    assert not (home.dest / "before-restore").exists() and not list(home.dest.glob(".restore-check-*"))
    out = io.StringIO()
    assert cli.main(argv + ["--not-damaged"], out=out, now=lambda: AT, **common) == cli.DONE  # type: ignore[arg-type]
    record = json.loads(next((home.dest / "before-restore").glob("*/RESTORE.json")).read_text())
    assert record["state"] == "done" and record["before"]["damaged"] is None
    assert record["before"]["operator_said"] == "--not-damaged" and f"({error}: " in record["before"]["found"]
    with AppendLog.open(home.ledger, mode="PAPER") as log:
        assert log.head == seq_hash
    return text, record


@pytest.mark.parametrize("step, code", [("read", errno.EMFILE), ("read", errno.ENFILE), ("read", errno.ENOMEM),
                                        ("create", errno.EMFILE), ("write", errno.ENOSPC), ("open", errno.ENOSPC),
                                        ("open", errno.EMFILE)])
def test_r3_p3_1_a_disk_error_in_the_checks_own_copy_never_replaces_a_sound_ledger(home: Home, monkeypatch, step: str,
                                                                                code: int) -> None:
    """The check writes its work copy beside the sets, on the backup drive, and opens it there. A full drive (ENOSPC)
    or no file descriptor or memory left (EMFILE for this process, ENFILE for the machine, ENOMEM: this process's
    own, so also when it reads the live files) is not the ledger's error: its state is unknown, so a sound ledger is
    refused with nothing changed, and replaced only with --not-damaged, which is recorded (R3-P3-1; ENFILE and ENOMEM
    at the live read, Juno's round 4, R4-P3-3)."""
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)  # seq 6
    _ledger(home, 3)  # seq 9, sound
    before = _state(home.data, home.layout.allocator)
    _fail_in_check(monkeypatch, step, OSError(code, os.strerror(code)), home.ledger)
    text, record = _refused_unknown_then_restored_when_told(home, result.set_dir, result.parts[0].hash, before,
                                                            "OSError")
    assert os.strerror(code) in text and os.strerror(code) in record["before"]["found"]


@pytest.mark.parametrize("name", ["paper", "paper.head"])
def test_r3_p3_1_a_read_error_on_the_live_ledger_is_still_damage(home: Home, monkeypatch, name: str) -> None:
    """The check reads the live files first, alone. A start cannot read them either, so an error there is damage: the
    restore repairs it with no --not-damaged (R3-P3-1)."""
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)  # seq 6
    _ledger(home, 3)  # seq 9
    real = backup._read_whole

    def read_whole(src: Path) -> bytes:
        if src.name == name:
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return real(src)

    monkeypatch.setattr(backup, "_read_whole", read_whole)
    restored = backup.restore_ledger(result.set_dir, home.ledger, mode="PAPER", words="the disk cannot read it",
                                     layout=home.layout, data_dir=home.data, now=AT)
    record = json.loads(restored.record.read_text())
    assert not restored.not_damaged and record["state"] == "done"
    assert record["before"] == {"damaged": True, "found": f"it does not open: [Errno {errno.EIO}] "
                                                          f"{os.strerror(errno.EIO)}", "operator_said": None}
    with AppendLog.open(home.ledger, mode="PAPER") as log:
        assert log.head == result.parts[0].hash


# A .head nested too deeply for Python's JSON reader, as an array and as an object: the reader raises RecursionError
DEEP_HEAD = {"array": NOT_AN_OBJECT["nested"], "object": b'{"seq": ' * 100_000 + b"0" + b"}" * 100_000}


@pytest.mark.parametrize("shape", sorted(DEEP_HEAD))
def test_r3_p3_2_a_head_nested_too_deeply_is_damage_the_restore_repairs(home: Home, shape: str) -> None:
    """``_anchor`` takes a RecursionError as an unreadable .head (its ``except`` holds ``_UNREADABLE``): the restore
    completes, RESTORE.json is written and says the damaged .head was unreadable, and the ledger is repaired. Without
    it the restore stopped part way, with no RESTORE.json (Juno's round 3, R3-P3-2, mutant A12)."""
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)  # seq 6
    _ledger(home, 3)  # seq 9; VEL-3's intent is line 9
    (home.data / "ledger" / "paper.head").write_bytes(DEEP_HEAD[shape])
    with pytest.raises(RecursionError):
        json.loads(DEEP_HEAD[shape])
    allocator = _state(home.layout.allocator)
    out = io.StringIO()
    code = cli.main(_restore_argv(home, result.set_dir.name, "the head is garbage"), layout=home.layout,
                    config_dir=home.config, now=lambda: AT, out=out, confirm=lambda prompt: result.set_dir.name)
    text = out.getvalue()
    assert code == cli.DONE and "restored:" in text, text  # damage: no --not-damaged needed
    assert "Traceback" not in text and "NOT COMPLETE" not in text
    record = json.loads(next((home.dest / "before-restore").glob("*/RESTORE.json")).read_text())
    assert record["state"] == "done" and record["problem"] is None
    assert record["before"]["damaged"] is True and record["before"]["operator_said"] is None
    assert record["before"]["found"].startswith("it does not open: ")
    assert record["damaged"]["head"] is None and record["damaged"]["head_was"] == "unreadable"
    assert record["damaged"]["readable_lines_after_restored_seq"] == 3  # lines 7 to 9
    assert record["damaged"]["order_intents_after_restored_seq"] == ["VEL-3"]
    with AppendLog.open(home.ledger, mode="PAPER") as log:
        assert log.head == result.parts[0].hash
    assert _state(home.layout.allocator) == allocator


# --- Juno's review round 4 (same file, "Round 4"): R4-P3-1 and R4-P3-2 (R4-P3-3 is in the R3-P3-1 test above) -----

def _fail_the_work_copys_lock(monkeypatch, home: Home, how: str, code: int,  # type: ignore[no-untyped-def]
                              of: Path | None = None) -> None:
    """The ledger reader's lock on a check's work copy of ``of`` (the live ledger by default; the set's log for the
    set's own check) fails with ``code``: its ``flock`` ("flock"), or the stat of its lock file by which it checks
    that it still holds that file ("stat"). Keyed on the real file behind the descriptor or path, with no Velocity
    function patched: never the restore's own lock on the live ledger, never the other check's copy (it holds the
    other log)."""
    live = (of or home.ledger).read_bytes()

    def work_copys_lock(path: Path) -> bool:  # the name first: the checks after it stat again
        return (path.name == "paper.lock" and _in_check(path) and (path.parent / "paper").is_file()
                and (path.parent / "paper").read_bytes() == live)

    def fail() -> None:
        raise OSError(code, os.strerror(code))

    if how == "flock":
        real_flock = fcntl.flock

        def flock(fd: object, operation: int) -> None:
            st = os.fstat(fd if isinstance(fd, int) else fd.fileno())  # type: ignore[attr-defined]
            if any(os.path.samestat(st, p.stat()) and work_copys_lock(p)
                   for p in home.dest.glob(".restore-check-*/paper.lock")):
                fail()
            real_flock(fd, operation)

        monkeypatch.setattr(fcntl, "flock", flock)
    else:
        real_stat = os.stat

        def stat(path: object, *args: object, **kw: object) -> os.stat_result:
            if isinstance(path, (str, os.PathLike)) and isinstance(os.fspath(path), str) \
                    and work_copys_lock(Path(os.fspath(path))):
                fail()
            return real_stat(path, *args, **kw)  # type: ignore[arg-type]

        monkeypatch.setattr(os, "stat", stat)


@pytest.mark.parametrize("how, code", [("flock", errno.ENOLCK), ("flock", errno.EIO), ("stat", errno.EIO)])
def test_r4_p3_1_a_lock_error_in_the_checks_work_folder_never_replaces_a_sound_ledger(home: Home, monkeypatch, how: str,
                                                                                    code: int) -> None:
    """The reader opens the work copy with no ``mode`` or ``adopt``, so its LedgerRefused is only ever its own lock's,
    in the work folder on the backup drive: a lock that fails there (ENOLCK, EIO), or a lock file it cannot stat, is
    not the ledger's error. The state is unknown: a sound ledger is refused with nothing changed, and replaced only with
    --not-damaged, which is recorded. LedgerRefused is a ValueError: before the fix it was damage, and a sound ledger
    was replaced unasked (Juno's round 4, R4-P3-1)."""
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)  # seq 6
    _ledger(home, 3)  # seq 9, sound
    before = _state(home.data, home.layout.allocator)
    _fail_the_work_copys_lock(monkeypatch, home, how, code)
    _refused_unknown_then_restored_when_told(home, result.set_dir, result.parts[0].hash, before, "LedgerRefused")


def _limit_leaving_free(free: int) -> int:
    """The limit on file descriptors that leaves exactly ``free`` numbers open to a new one (a new descriptor takes
    the lowest free number; those already open at or above the limit stay usable)."""
    seen, n = 0, 0
    while True:
        try:
            os.fstat(n)
        except OSError:
            if seen == free:
                return n
            seen += 1
        n += 1


@pytest.mark.parametrize("free", range(8))
def test_r4_p3_2_no_file_descriptor_left_shows_the_refusal_never_not_complete(home: Home, monkeypatch,
                                                                              free: int) -> None:
    """A real "too many open files" (EMFILE), nothing injected: the limit is lowered as the restore takes the
    ledger's lock, leaving ``free`` descriptors. The check then fails, and so does its work folder's cleanup, which
    needs descriptors too. That cleanup error never hides the verdict: a sound ledger is refused with nothing changed,
    never "NOT COMPLETE" (Juno's round 4, R4-P3-2: with 0 or 1 free, the cleanup's OSError reached the CLI)."""
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)  # seq 6
    _ledger(home, 3)  # seq 9, sound
    before = _state(home.data, home.layout.allocator)
    live_lock, real_flock, lowered = home.data / "ledger" / "paper.lock", fcntl.flock, []
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)

    def flock(fd: object, operation: int) -> None:
        real_flock(fd, operation)
        if not lowered and isinstance(fd, int) and os.path.samestat(os.fstat(fd), live_lock.stat()):
            lowered.append(_limit_leaving_free(free))
            resource.setrlimit(resource.RLIMIT_NOFILE, (lowered[0], hard))

    monkeypatch.setattr(fcntl, "flock", flock)
    out = io.StringIO()
    try:
        code = cli.main(_restore_argv(home, result.set_dir.name, "to be safe"), layout=home.layout,
                        config_dir=home.config, now=lambda: AT, out=out, confirm=lambda prompt: result.set_dir.name)
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
    text = out.getvalue()
    assert lowered and code == cli.REFUSED, text
    assert "NOT COMPLETE" not in text and "Traceback" not in text
    if free < 2:  # the live files cannot be read, or the reader cannot read its copy: unknown
        assert f"is not shown to be damaged: it could not be checked (OSError: [Errno {errno.EMFILE}] " in text, text
    else:
        assert "is not damaged" in text or "is not shown to be damaged" in text, text
    _unchanged_but_the_lock(home, before)
    assert not (home.dest / "before-restore").exists()


# --- Juno's round-4 diff check (docs/reviews/S18-P05_R4_DIFFCHECK_2026-12-17.md): R4D-P3-1 to R4D-P3-3 ------------

def _restore_cli(home: Home, set_dir: Path, *extra: str) -> tuple[int, str]:
    out = io.StringIO()
    code = cli.main(_restore_argv(home, set_dir.name, "to be safe") + list(extra), layout=home.layout,
                    config_dir=home.config, now=lambda: AT, out=out, confirm=lambda prompt: set_dir.name)
    return code, out.getvalue()


@pytest.mark.parametrize("how, code", [("write", errno.ENOSPC), ("flock", errno.ENOLCK), ("stat", errno.EIO)])
def test_r4d_p3_1_a_disk_error_in_the_sets_own_check_is_a_refusal_never_not_complete(home: Home, monkeypatch,
                                                                                    how: str, code: int) -> None:
    """The restore's first check copies the set's ledger into a hidden folder beside the sets, on the backup drive,
    and opens it there for its mode. A full drive as it writes the copy (ENOSPC), or a lock that fails there (ENOLCK
    on the ``flock``, EIO on the stat of the lock file), comes before the runtime lock and changes nothing: a refusal
    that says so, exit 2, never "NOT COMPLETE" (R4D-P3-1, which printed it for ENOSPC), and never "not a PAPER
    ledger" (R4D-P3-2, which said it for ENOLCK and sent the operator to stop a writer of the live ledger)."""
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)  # seq 6
    _ledger(home, 3)  # seq 9, sound
    before = _state(home.data, home.layout.allocator)
    if how == "write":
        real_write = Path.write_bytes

        def write_bytes(self: Path, data: bytes) -> int:
            if _in_check(self):
                raise OSError(code, os.strerror(code))
            return real_write(self, data)

        monkeypatch.setattr(Path, "write_bytes", write_bytes)
        why = f"(OSError: [Errno {code}] {os.strerror(code)}); "
    else:
        _fail_the_work_copys_lock(monkeypatch, home, how, code, of=result.set_dir / "ledger" / "paper")
        why = "(LedgerRefused: paper"
    status, text = _restore_cli(home, result.set_dir)
    assert status == cli.REFUSED, text
    assert f"refused: the set's ledger could not be checked in the backup folder {why}" in text, text
    assert text.rstrip().endswith("nothing was changed"), text
    assert "NOT COMPLETE" not in text and "Traceback" not in text and "not a PAPER ledger" not in text
    assert _state(home.data, home.layout.allocator) == before  # not even the ledger's lock: it comes later
    assert not (home.dest / "before-restore").exists() and not list(home.dest.glob(".restore-check-*"))


def test_r4d_p3_2_only_a_real_mode_mismatch_is_not_a_paper_ledger(home: Home) -> None:
    """The set's copy is opened with no mode and its records' modes are compared by the restore itself: a set that
    holds another mode's records is "not a LIVE ledger", naming the mode it holds, with nothing changed and no check
    folder left (R4D-P3-2)."""
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)
    before = _state(home.data, home.layout.allocator)
    with pytest.raises(RestoreRefused) as refused:
        backup.restore_ledger(result.set_dir, home.ledger, mode="LIVE", words="w", layout=home.layout,
                              data_dir=home.data, now=AT)
    assert str(refused.value) == ("the set's ledger is not a LIVE ledger (it holds PAPER records: one file per mode); "
                                  "a ledger is never copied to make it fit; nothing was changed")
    assert _state(home.data, home.layout.allocator) == before
    assert not list(home.dest.glob(".restore-check-*"))


def _cleanup_fails(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Removing a ``.restore-check-*`` folder fails (EIO) and leaves it, as a crash or a full table of open files
    would: the folder's own ``rmdir`` fails, and ``tempfile`` gets the error from ``shutil.rmtree`` as from a disk."""
    real = os.rmdir

    def rmdir(path: object, *args: object, **kw: object) -> None:
        if os.path.basename(os.fspath(path)).startswith(".restore-check-"):  # type: ignore[arg-type]
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        real(path, *args, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "rmdir", rmdir)


def test_r4d_p3_1_and_3_a_check_folder_left_behind_never_hides_the_verdict_and_status_lists_it(home: Home,
                                                                                            monkeypatch) -> None:
    """A check folder that cannot be removed never changes the verdict: a sound ledger is still "not damaged"
    (R4D-P3-1: the set's own check ignores its cleanup's error, as the live ledger's does since R4-P3-2). ``status``
    lists every hidden scratch folder, which may hold a copy of the ledger (R4D-P3-3)."""
    _full_home(home)
    result = take_backup(home.plan(), AT, min_free=0)  # seq 6
    _ledger(home, 3)  # seq 9, sound
    assert backup.status(home.dest, AT)["scratch_left_by_a_crash"] == []
    before = _state(home.data, home.layout.allocator)
    _cleanup_fails(monkeypatch)
    status, text = _restore_cli(home, result.set_dir)
    assert status == cli.REFUSED and "the PAPER ledger paper is not damaged: it opens cleanly at seq 9" in text, text
    assert "could not be checked" not in text and "NOT COMPLETE" not in text and "Traceback" not in text
    _unchanged_but_the_lock(home, before)
    left = sorted(p.name for p in home.dest.glob(".restore-check-*"))
    assert len(left) == 2  # the set's check and the live ledger's
    (home.dest / ".rehearsal-x1").mkdir()
    out = io.StringIO()
    assert cli.main(["status", "--to", str(home.dest)], now=lambda: AT, out=out) == cli.DONE
    assert json.loads(out.getvalue())["scratch_left_by_a_crash"] == [".rehearsal-x1", *left]
