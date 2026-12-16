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
import io
import json
import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb
import pytest

from test_ledger import DECISION, INTENT, NOW, approve
from velocity.ledger import AppendLog, LedgerCorrupt
from velocity.reporting.redact import account_numbers, redact
from velocity.runtime import backup, logrotate, research_job
from velocity.runtime.backup import (ABSENT, BUSY, FAILED, OK, SKIPPED, BackupError, BackupPlan, RestoreRefused,
                                     take_backup)
from velocity.runtime.layout import RuntimeLayout, protected_folder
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
                      settings=self.data / "settings.toml", halts=self.data / "halts", allocator=self.layout.allocator)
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
    assert report.scratch == scratch and "ledger:paper" in report.checked
    with AppendLog.open(home.ledger) as source, AppendLog.open(scratch / "ledger" / "paper", mode="PAPER") as copy:
        assert [(r["seq"], r["hash"]) for r in copy.records()] == [(r["seq"], r["hash"]) for r in source.records()]
        assert copy.head == source.head and copy.intent_used("VEL-2")
    assert (scratch / "ledger" / "paper.head").read_bytes() == (home.data / "ledger" / "paper.head").read_bytes()
    assert duckdb.connect(str(scratch / "stores" / "bars.duckdb"), read_only=True).execute(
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
