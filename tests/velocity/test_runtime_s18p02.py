"""S18-P02: the runtime outside ~/Documents, the launchd templates, and restarts that always run the start sequence.

Acceptance: the templates are valid launchd plists that name their mode, point outside ~/Documents and hold no secret;
a restarted job runs the same entry point as a first start; a crash loop stops after the throttle and alerts. Also:
one instance only, by the runtime lock and never by a sweep of processes by name; the research loads' job runs
outside the decision window. Fakes only: nothing here connects to IBKR, sends an order or touches another process.
"""

from __future__ import annotations

import ast
import datetime as dt
import json
import os
import plistlib
import re
import signal
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from velocity.config.loader import Mode
from velocity.ledger.log import AppendLog, LedgerCorrupt
from velocity.reporting.alerts import Alerts
from velocity.reporting.redact import account_numbers, redact
from velocity.runtime import research_job, restarts, service
from velocity.runtime.layout import (JOB_NAMES, LayoutError, RuntimeLayout, check_layout, outbox_path,
                                     protected_folder)
from velocity.runtime.lock import AlreadyRunning, LockLost, RuntimeLock
from velocity.runtime.restarts import POLICY, RestartGuard, Verdict
from velocity_resources.ops import SupervisorPolicy

ROOT = Path(__file__).resolve().parents[2]
OPS = ROOT / "ops" / "imac"
SERVICE_PLISTS = {"PAPER": OPS / "com.velocity.paper.plist", "BACKTEST": OPS / "com.velocity.rehearsal.plist"}
RESEARCH_PLIST = OPS / "com.velocity.research-load.plist"
NEW_PLISTS = [*SERVICE_PLISTS.values(), RESEARCH_PLIST]
FAKE_HOME = "/Users/someone"
UTC = dt.timezone.utc
ET = ZoneInfo("America/New_York")
T0 = dt.datetime(2026, 12, 9, 3, 0, tzinfo=UTC)
SMALL = SupervisorPolicy(restart_window_s=3600.0, max_restarts=3)


class Clock:
    def __init__(self, at: dt.datetime = T0) -> None:
        self.at = at

    def __call__(self) -> dt.datetime:
        return self.at

    def tick(self, seconds: float) -> None:
        self.at += dt.timedelta(seconds=seconds)


def _layout(tmp_path: Path) -> RuntimeLayout:
    return RuntimeLayout(tmp_path / "home" / "velocity-runtime")


def _plist(path: Path) -> dict:
    return plistlib.loads(path.read_bytes())


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in [k, *_strings(v)]]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _real(path: str) -> Path:
    return Path(path.replace("__HOME__", FAKE_HOME))


# --- the launchd templates ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", NEW_PLISTS, ids=lambda p: p.name)
def test_template_is_a_valid_plist_with_its_own_label(path):
    data = _plist(path)  # plistlib refuses anything that is not a valid property list
    assert data["Label"] == path.stem
    assert data["Label"].startswith("com.velocity.") and not data["Label"].startswith("com.velocitybot")  # never V1's
    assert data["LimitLoadToSessionType"] == "Aqua"  # the login session, where the login Keychain is open
    for key in ("UserName", "GroupName", "EnvironmentVariables", "Sockets", "inetdCompatibility", "WatchPaths",
                "QueueDirectories", "StartInterval", "AbandonProcessGroup", "Program"):
        assert key not in data, key  # no other start trigger, no second program, no orphans left holding a lock


def test_each_job_names_its_mode_and_no_live_job_exists():
    for mode, path in SERVICE_PLISTS.items():
        args = _plist(path)["ProgramArguments"]
        assert args[args.index("--mode") + 1] == mode
    research = _plist(RESEARCH_PLIST)["ProgramArguments"]
    assert research[research.index("--mode") + 1] == "PAPER"
    every = sorted(OPS.glob("com.velocity.*.plist"))
    assert set(NEW_PLISTS) <= set(every)
    for path in every:
        text = path.read_text()
        assert "LIVE" not in text and "--live" not in text, path.name  # no LIVE job is installed in S18
        args = _plist(path)["ProgramArguments"]
        if "--mode" in args:
            assert args[args.index("--mode") + 1] in {"PAPER", "BACKTEST"}


@pytest.mark.parametrize("path", NEW_PLISTS, ids=lambda p: p.name)
def test_paths_are_in_the_runtime_folder_outside_documents(path):
    data = _plist(path)
    paths = [data["ProgramArguments"][0], data["WorkingDirectory"], data["StandardOutPath"], data["StandardErrorPath"]]
    for p in paths:
        assert p.startswith("__HOME__/velocity-runtime/"), p
        assert protected_folder(_real(p), Path(FAKE_HOME)) is None, p
        for name in ("Documents", "Desktop", "Downloads", "Mobile Documents", "CloudStorage", "kucoin"):
            assert name not in p, p


@pytest.mark.parametrize("path", NEW_PLISTS, ids=lambda p: p.name)
def test_templates_hold_no_secret(path):
    text = path.read_text()
    assert account_numbers(text) == []
    assert redact(text) == text  # no token-shaped or registered secret
    for s in _strings(_plist(path)):
        assert not re.search(r"pass|token|secret|user|account|login|keychain", s, re.I), s
        assert "pkill" not in s and "killall" not in s


def test_service_jobs_run_the_one_entry_point_for_every_start():
    lay = RuntimeLayout(Path(FAKE_HOME) / "velocity-runtime")
    shapes = []
    for mode, path in SERVICE_PLISTS.items():
        data = _plist(path)
        assert [str(_real(a)) for a in data["ProgramArguments"]] == service.entry_argv(mode, lay)
        assert _real(data["WorkingDirectory"]) == lay.app  # python -m finds velocity/ in the code folder
        assert data["Label"] == f"com.velocity.{JOB_NAMES[Mode(mode)]}"
        log = lay.log_path(JOB_NAMES[Mode(mode)])
        assert _real(data["StandardOutPath"]) == _real(data["StandardErrorPath"]) == log
        assert data["RunAtLoad"] is True
        assert data["KeepAlive"] == {"SuccessfulExit": False, "Crashed": True}  # restart after a failure, not a stop
        assert data["ThrottleInterval"] >= 30  # the throttle between starts
        assert 10 <= data["ExitTimeOut"] <= 120
        shape = {k: v for k, v in data.items()
                 if k not in ("Label", "ProgramArguments", "StandardOutPath", "StandardErrorPath")}
        shapes.append((shape, data["ProgramArguments"][:-1]))
    assert shapes[0] == shapes[1]  # PAPER and the rehearsal differ only in label, mode and log


def test_research_job_starts_outside_the_decision_window_whatever_the_imac_offset():
    data = _plist(RESEARCH_PLIST)
    assert data["RunAtLoad"] is False and data["KeepAlive"] is False  # never at login, never looped
    assert [str(_real(a)) for a in data["ProgramArguments"]] == [
        f"{FAKE_HOME}/velocity-runtime/venv/bin/python", "-m", "velocity.runtime.research_job", "--mode", "PAPER"]
    entries = data["StartCalendarInterval"]
    assert {e["Weekday"] for e in entries} == {1, 2, 3, 4, 5}
    zones = (ZoneInfo("America/Vancouver"), dt.timezone(dt.timedelta(hours=-7)), dt.timezone(dt.timedelta(hours=-8)))
    checked = 0
    for zone in zones:
        day = dt.date(2027, 1, 1)
        while day.year == 2027:  # both US clock changes
            for e in entries:
                if (day.weekday() + 1) % 7 != e["Weekday"]:  # launchd: 0 or 7 is Sunday
                    continue
                start = dt.datetime.combine(day, dt.time(e["Hour"], e["Minute"]), tzinfo=zone)
                assert not research_job.in_decision_window(start), start
                assert start.astimezone(ET).time() >= dt.time(21, 0), start  # an hour after the window closes
                assert research_job.next_window_opens(start) - start >= dt.timedelta(hours=8), start
                checked += 1
            day += dt.timedelta(days=1)
    assert checked == 3 * 261


# --- the runtime layout ------------------------------------------------------------------------------------------

def test_default_layout_is_outside_documents_and_apart_from_the_ledger():
    lay = RuntimeLayout.default()
    assert lay.root == Path.home() / "velocity-runtime"
    parts = [lay.app, lay.venv, lay.run, lay.logs, lay.allocator]
    assert len(set(parts)) == 5 and all(p.parent == lay.root for p in parts)  # kept apart
    assert lay.lock_path == lay.run / "velocity.lock" and lay.research_lock_path.parent == lay.run
    assert lay.allocator_path("PAPER") == lay.allocator / "paper.json"
    assert lay.restart_record(Mode.PAPER) == lay.run / "paper.restarts.json"
    for mode in ("paper", "live_read_only", "live", "dev", "backtest"):  # every committed mode file's ledger fits
        cfg = tomllib.loads((ROOT / "config" / f"{mode}.toml").read_text())
        check_layout(lay, ledger_path=Path(cfg["persistence"]["ledger_path"]).expanduser(),
                     data_dir=Path(cfg["environment"]["data_dir"]).expanduser())
    with pytest.raises(LayoutError):
        RuntimeLayout(Path("velocity-runtime"))  # relative
    with pytest.raises(LayoutError):
        lay.log_path("../paper")


def test_check_layout_refuses_protected_folders_and_a_shared_restore(tmp_path):
    home = tmp_path / "home"
    data = home / "velocity-data"
    ledger = data / "ledger" / "paper"
    ok = RuntimeLayout(home / "velocity-runtime")
    check_layout(ok, ledger_path=ledger, data_dir=data, home=home)
    for folder in ("Documents", "Desktop", "Downloads", "Library/Mobile Documents", "Library/CloudStorage"):
        with pytest.raises(LayoutError, match="macOS"):
            check_layout(RuntimeLayout(home / folder / "velocity-runtime"), ledger_path=ledger, data_dir=data,
                         home=home)
        with pytest.raises(LayoutError, match="macOS"):
            check_layout(ok, ledger_path=home / folder / "ledger" / "paper", data_dir=data, home=home)
    (home / "Documents" / "velocity").mkdir(parents=True)
    (home / "linked").symlink_to(home / "Documents" / "velocity")  # a link into ~/Documents is inside it
    with pytest.raises(LayoutError, match="Documents"):
        check_layout(RuntimeLayout(home / "linked" / "rt"), ledger_path=ledger, data_dir=data, home=home)
    with pytest.raises(LayoutError, match="apart"):
        check_layout(RuntimeLayout(data / "runtime"), ledger_path=ledger, data_dir=data, home=home)
    with pytest.raises(LayoutError, match="outside the runtime folder"):
        check_layout(ok, ledger_path=ok.allocator / "paper", data_dir=data, home=home)
    with pytest.raises(LayoutError, match="outside the runtime folder"):
        check_layout(ok, ledger_path=ok.root / "ledger" / "paper", data_dir=data, home=home)
    with pytest.raises(LayoutError, match="allocator"):  # a ledger folder that holds the runtime folder
        check_layout(ok, ledger_path=home / "paper", data_dir=data, home=home)


def test_outbox_path_only_for_modes_with_an_outbox(tmp_path):
    assert outbox_path("PAPER", tmp_path) == tmp_path / "paper.jsonl"
    assert outbox_path(Mode.LIVE, tmp_path) == tmp_path / "live.jsonl"
    assert outbox_path("PAPER") == Path.home() / "velocity-data" / "alerts" / "paper.jsonl"
    for mode in ("BACKTEST", "DEV", "SHADOW"):
        with pytest.raises(LayoutError):
            outbox_path(mode, tmp_path)


# --- one instance only -------------------------------------------------------------------------------------------

def test_a_second_copy_is_refused_and_the_first_keeps_running(tmp_path):
    path = tmp_path / "run" / "velocity.lock"
    first = RuntimeLock.acquire(path, now=T0)
    with pytest.raises(AlreadyRunning):
        RuntimeLock.acquire(path, now=T0)
    first.verify()  # untouched
    assert path.read_text() == f"pid {os.getpid()} since {T0.isoformat()}\n"  # for the operator to read, nothing more
    assert os.get_inheritable(first._fd) is False  # a program it starts never inherits the lock
    first.release()
    assert not first.held
    with RuntimeLock.acquire(path, now=T0) as again:
        assert again.held
    assert not again.held


LOCK_HOLDER = """
import sys, datetime as dt
from velocity.runtime.lock import RuntimeLock
lock = RuntimeLock.acquire(sys.argv[1], now=dt.datetime.now(dt.timezone.utc))
print("held", flush=True)
sys.stdin.read()
"""


def _holder(path: Path) -> subprocess.Popen:
    proc = subprocess.Popen([sys.executable, "-c", LOCK_HOLDER, str(path)], cwd=ROOT, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "held"
    return proc


def test_the_lock_spans_processes_and_dies_with_its_holder(tmp_path):
    path = tmp_path / "velocity.lock"
    proc = _holder(path)
    with pytest.raises(AlreadyRunning):
        RuntimeLock.acquire(path, now=T0)
    proc.kill()  # a crash (SIGKILL, through the test's own handle): the kernel drops the lock
    proc.wait(timeout=10)
    RuntimeLock.acquire(path, now=T0).release()  # a stale lock file never blocks a restart


def test_the_lock_refuses_a_link_and_notices_a_replaced_file(tmp_path):
    target = tmp_path / "elsewhere"
    target.write_text("")
    link = tmp_path / "velocity.lock"
    link.symlink_to(target)
    with pytest.raises(OSError):
        RuntimeLock.acquire(link, now=T0)
    path = tmp_path / "run" / "velocity.lock"
    lock = RuntimeLock.acquire(path, now=T0)
    path.unlink()
    with pytest.raises(LockLost):
        lock.verify()
    path.write_text("")
    with pytest.raises(LockLost):
        lock.verify()
    lock.release()
    with pytest.raises(LockLost):
        lock.verify()


# --- the crash-loop guard ----------------------------------------------------------------------------------------

def _guard(tmp_path: Path, seen: list, policy: SupervisorPolicy = SMALL) -> RestartGuard:
    return RestartGuard(tmp_path / "paper.restarts.json", "PAPER", policy=policy,
                        alert=lambda i, t, at: seen.append((i, t, at)))


def test_policy_is_built_on_the_resources_supervisor_policy():
    assert isinstance(POLICY, SupervisorPolicy)
    assert (POLICY.max_restarts, POLICY.restart_window_s) == (5, 3600.0)
    with pytest.raises(ValueError):
        SupervisorPolicy(max_restarts=-1)  # its own validation


def test_first_start_restart_and_clean_stop(tmp_path):
    seen: list = []
    g = _guard(tmp_path, seen)
    assert g.begin(T0).verdict is Verdict.FIRST_START
    b = g.begin(T0 + dt.timedelta(minutes=1))  # no clean stop in between: a crash
    assert (b.verdict, b.restarts) == (Verdict.RESTART, 1)
    g.end_clean(T0 + dt.timedelta(minutes=2))
    assert g.begin(T0 + dt.timedelta(minutes=3)).verdict is Verdict.FIRST_START  # after a clean stop
    for n in range(20):  # clean stops never count, however many
        g.end_clean(T0 + dt.timedelta(minutes=4 + n))
        assert g.begin(T0 + dt.timedelta(minutes=4 + n, seconds=30)).verdict is Verdict.FIRST_START
    assert len(g.status()["restarts"]) == 1  # only the crash at T0 + 1 minute
    assert seen == []
    with pytest.raises(ValueError):
        g.begin(dt.datetime(2026, 12, 9, 3, 0))  # naive time (ADR-008)


def test_a_crash_loop_stops_after_the_budget_and_alerts_once(tmp_path):
    seen: list = []
    g = _guard(tmp_path, seen)
    at = T0
    verdicts = []
    for _ in range(4):  # a first start and 3 restarts, a minute apart (launchd's throttle)
        verdicts.append(g.begin(at).verdict)
        at += dt.timedelta(seconds=61)
    assert verdicts == [Verdict.FIRST_START] + [Verdict.RESTART] * 3
    stop = g.begin(at)
    assert (stop.verdict, stop.may_start, stop.restarts) == (Verdict.STOPPED, False, 3)
    assert len(seen) == 1 and seen[0][0].startswith("service-stopped:PAPER:")
    assert "crash loop" in seen[0][1] and "clears the stop" in seen[0][1]
    for later in (dt.timedelta(minutes=5), dt.timedelta(days=3)):  # long after the window: still stopped
        assert g.begin(at + later).verdict is Verdict.STOPPED
    assert {i for i, _, _ in seen} == {seen[0][0]}  # the same alert id: the outbox tells the operator once
    with pytest.raises(ValueError):
        g.clear(at, "   ")
    g.clear(at + dt.timedelta(days=3), "found the cause in the log")
    assert g.begin(at + dt.timedelta(days=3, minutes=1)).verdict is Verdict.FIRST_START
    record = g.status()
    assert record["clears"][-1]["words"] == "found the cause in the log"
    assert record["clears"][-1]["ended"]["restarts"] == 3


def test_slow_crashes_never_stop_the_service(tmp_path):
    g = _guard(tmp_path, [])
    for n in range(12):  # a crash every 25 minutes: at most 2 restarts inside any hour
        assert g.begin(T0 + dt.timedelta(minutes=25 * n)).may_start


def test_an_unreadable_record_refuses_and_is_kept(tmp_path):
    seen: list = []
    g = _guard(tmp_path, seen)
    g.path.write_text("{not json")
    b = g.begin(T0)
    assert b.verdict is Verdict.STOPPED and "unreadable" in b.reason
    assert g.path.read_text() == "{not json"  # never overwritten: it is the evidence
    assert len(seen) == 1 and "cannot be read" in seen[0][1]
    assert g.status()["readable"] is False
    g.path.write_text(json.dumps({"schema": restarts.SCHEMA, "restarts": ["yesterday"]}))
    assert _guard(tmp_path, []).begin(T0).verdict is Verdict.STOPPED  # a time it cannot read
    g2 = _guard(tmp_path, [])
    g2.begin(T0)
    g2.clear(T0, "renamed the bad record aside")  # the bad file is renamed aside, never deleted
    assert any(p.name.startswith("paper.restarts.json.unreadable.") for p in tmp_path.iterdir())
    assert g2.begin(T0 + dt.timedelta(seconds=1)).verdict is Verdict.FIRST_START


def test_the_clear_tool_refuses_while_the_service_runs(tmp_path, capsys):
    lay = _layout(tmp_path)
    assert restarts.main(["--mode", "PAPER", "status"], layout=lay) == 0
    assert json.loads(capsys.readouterr().out)["readable"] is True
    with RuntimeLock.acquire(lay.lock_path, now=T0):
        assert restarts.main(["--mode", "PAPER", "clear", "--words", "x"], layout=lay, now=Clock()) == 1
    assert "refused" in capsys.readouterr().out
    assert not lay.restart_record("PAPER").exists()  # nothing written while it ran


def test_an_alert_that_fails_never_changes_the_stop(tmp_path):
    def broken(*_):
        raise OSError("disk full")
    g = RestartGuard(tmp_path / "paper.restarts.json", "PAPER", policy=SupervisorPolicy(max_restarts=0),
                     alert=broken)
    assert g.begin(T0).verdict is Verdict.FIRST_START
    assert g.begin(T0 + dt.timedelta(minutes=1)).verdict is Verdict.STOPPED  # max_restarts 0: never restarted


# --- the service: the one entry point ----------------------------------------------------------------------------

STEP_NAMES = ["mode agreement", "runtime layout", "single-instance lock", "ledger chain", "settings records",
              "account and mode", "reconciliation STARTUP", "exit plans"]


def _steps(calls: list, fail: str | None = None) -> list:
    def make(name):
        def step(ctx):
            calls.append(name)
            ctx.lock.verify()  # every step runs under the held runtime lock
            if name == fail:
                raise RuntimeError(f"{name} failed")
        return step
    return [(n, make(n)) for n in STEP_NAMES]


def _day(calls: list, end: str = "crash"):
    def day(ctx):
        calls.append("day")  # the only place a send can happen
        if end == "crash":
            raise RuntimeError("the day crashed")
        if end == "stop":
            ctx.stop.set()  # as SIGTERM does
    return day


def _run(tmp_path, clock, calls, *, mode="PAPER", fail=None, end="crash", policy=SMALL, alert=None, **kw) -> int:
    seen = kw.pop("seen", [])
    return service.main(["--mode", mode], layout=_layout(tmp_path), steps=kw.pop("steps", _steps(calls, fail)),
                        day=kw.pop("day", _day(calls, end)), clock=clock, policy=policy,
                        alert=alert or (lambda i, t, at: seen.append(i)), handle_signals=kw.pop("signals", False))


def _record(tmp_path, mode="paper") -> dict:
    return json.loads((_layout(tmp_path).run / f"{mode}.restarts.json").read_text())


def test_a_restart_runs_the_same_entry_point_and_start_sequence_as_a_first_start(tmp_path):
    clock = Clock()
    runs = []
    for _ in range(3):
        calls: list = []
        assert _run(tmp_path, clock, calls) == service.EXIT_RESTART
        runs.append(calls)
        clock.tick(61)
    assert runs[0] == STEP_NAMES + ["day"]
    assert runs[1] == runs[0] and runs[2] == runs[0]  # a restart is a first start: lock, chain, reconciliation, day
    assert len(_record(tmp_path)["restarts"]) == 2


def test_nothing_is_sent_before_the_whole_sequence_passes(tmp_path):
    clock = Clock()
    for failing in STEP_NAMES:
        calls: list = []
        sub = tmp_path / failing.replace(" ", "_")
        assert _run(sub, clock, calls, fail=failing) == service.EXIT_RESTART
        assert calls == STEP_NAMES[:STEP_NAMES.index(failing) + 1]  # stopped at the first failure, no day
        again: list = []
        clock.tick(61)
        _run(sub, clock, again, fail=failing)
        assert again == calls  # the restart starts from the first step again, never from where it failed


def test_a_crash_loop_stops_the_service_and_alerts_the_operator_once(tmp_path, capsys):
    clock = Clock()
    folder = tmp_path / "velocity-data" / "alerts"  # not created: the outbox makes its own folder
    alert = service.default_alert(Mode.PAPER, folder)
    codes, starts = [], []
    for _ in range(6):
        calls: list = []
        codes.append(_run(tmp_path, clock, calls, alert=alert))
        starts.append(bool(calls))
        clock.tick(61)
    assert codes == [1, 1, 1, 1, 0, 0]  # 0: launchd does not restart it
    assert starts == [True] * 4 + [False] * 2  # a stopped service runs no step at all
    outbox = Alerts("PAPER", folder / "paper.jsonl").all()
    assert len(outbox) == 1 and outbox[0].urgent and outbox[0].alert_id.startswith("service-stopped:PAPER:")
    assert "Resting stops at IBKR keep protecting" in outbox[0].text
    assert restarts.main(["--mode", "PAPER", "clear", "--words", "fixed it"], layout=_layout(tmp_path),
                         now=clock) == 0
    assert "launchctl kickstart gui/$(id -u)/com.velocity.paper" in capsys.readouterr().out
    calls = []
    assert _run(tmp_path, clock, calls, end="stop", alert=alert) == service.EXIT_STOPPED
    assert calls == STEP_NAMES + ["day"]


def test_the_rehearsal_logs_its_alert_once_and_writes_no_outbox(tmp_path, caplog):
    clock = Clock()
    alert = service.default_alert(Mode.BACKTEST, tmp_path / "alerts")
    for _ in range(7):  # 4 starts, the stop, then 2 refused starts
        _run(tmp_path, clock, [], mode="BACKTEST", alert=alert)
        clock.tick(61)
    assert _record(tmp_path, "backtest")["stopped"]
    messages = [r.getMessage() for r in caplog.records]
    assert sum("ALERT service-stopped:BACKTEST" in m for m in messages) == 1  # later refusals raise no new alert
    assert sum("refused: the BACKTEST service is stopped" in m for m in messages) == 2
    assert not (tmp_path / "alerts").exists()  # a replay never writes an outbox


def test_a_second_copy_stops_without_counting_or_running_a_step(tmp_path):
    lay = _layout(tmp_path)
    proc = _holder(lay.lock_path)
    try:
        calls: list = []
        assert _run(tmp_path, Clock(), calls) == service.EXIT_STOPPED
        assert calls == [] and not lay.restart_record("PAPER").exists()
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)


@pytest.mark.parametrize("argv", [["--mode", "LIVE"], ["--mode", "LIVE", "--live"], ["--mode", "LIVE_READ_ONLY"],
                                  ["--mode", "DEV"], ["--mode", "PAPER", "--live"], ["--mode", "paper"],
                                  ["--mode", "SHADOW"], [], ["--mode", "PAPER", "--extra"], ["-h"]])
def test_modes_the_service_does_not_run_are_refused_before_the_lock(tmp_path, argv):
    calls: list = []
    lay = _layout(tmp_path)
    assert service.main(argv, layout=lay, steps=_steps(calls), day=_day(calls), clock=Clock(),
                        alert=lambda *a: calls.append("alert"), handle_signals=False) == service.EXIT_STOPPED
    assert calls == [] and not lay.root.exists()


def test_an_unusable_lock_stops_with_an_alert_and_no_loop(tmp_path):
    lay = _layout(tmp_path)
    lay.run.mkdir(parents=True)
    lay.lock_path.symlink_to(tmp_path / "elsewhere")
    calls, seen = [], []
    assert _run(tmp_path, Clock(), calls, seen=seen) == service.EXIT_STOPPED  # exit 0: launchd does not loop
    assert calls == [] and seen and seen[0].startswith("service-refused:PAPER:")


def test_sigterm_is_a_clean_stop_and_the_next_start_is_a_first_start(tmp_path):
    before = signal.getsignal(signal.SIGTERM)

    def day(ctx):
        os.kill(os.getpid(), signal.SIGTERM)  # launchctl bootout, as launchd sends it
        assert ctx.stop.wait(10)

    clock = Clock()
    assert _run(tmp_path, clock, [], day=day, signals=True) == service.EXIT_STOPPED
    assert signal.getsignal(signal.SIGTERM) is before
    assert _record(tmp_path)["running_since"] is None and _record(tmp_path)["last_clean_stop"]
    calls: list = []
    _run(tmp_path, clock, calls, end="stop")
    assert _record(tmp_path)["restarts"] == []


def test_a_stop_before_the_lock_is_a_clean_stop(tmp_path):
    fired = []

    def clock():  # the first reading is taken for the lock: SIGTERM arrives then
        if not fired:
            fired.append(True)
            os.kill(os.getpid(), signal.SIGTERM)
        return T0

    calls: list = []
    assert _run(tmp_path, clock, calls, signals=True) == service.EXIT_STOPPED
    assert calls == [] and _record(tmp_path)["running_since"] is None  # never counted as a crash


def test_a_day_that_ends_without_a_stop_request_is_a_failure(tmp_path):
    clock = Clock()
    calls: list = []
    assert _run(tmp_path, clock, calls, end="return") == service.EXIT_RESTART  # launchd restarts it, counted
    assert calls[-1] == "day" and _record(tmp_path)["running_since"] is not None
    clock.tick(61)
    _run(tmp_path, clock, [], end="return")
    assert len(_record(tmp_path)["restarts"]) == 1


@pytest.mark.parametrize("at", ["ledger chain", "exit plans"])
def test_sigterm_during_the_start_sequence_stops_before_the_next_step_and_the_day(tmp_path, at):
    calls: list = []

    def interrupted(ctx):
        calls.append(at)
        os.kill(os.getpid(), signal.SIGTERM)
        assert ctx.stop.wait(10)

    steps = [(n, s) if n != at else (n, interrupted) for n, s in _steps(calls)]
    assert _run(tmp_path, Clock(), calls, steps=steps, signals=True) == service.EXIT_STOPPED
    assert calls == STEP_NAMES[:STEP_NAMES.index(at) + 1]  # nothing after the stop request, and no day
    assert _record(tmp_path)["running_since"] is None  # a clean stop


def test_the_default_sequence_is_s14_p07_s_order_and_fails_closed():
    assert [n for n, _ in service.default_steps(Mode.PAPER)] == STEP_NAMES
    assert [n for n, _ in service.default_steps(Mode.BACKTEST)] == STEP_NAMES[:3]  # no broker, no ledger
    for mode in (Mode.LIVE, Mode.LIVE_READ_ONLY, Mode.DEV):
        with pytest.raises(ValueError):
            service.default_steps(mode)
    ctx = SimpleNamespace(mode=Mode.PAPER)
    for name, step in service.default_steps(Mode.PAPER)[4:]:
        with pytest.raises(service.NotBuilt):
            step(ctx)
    for mode in service.SERVICE_MODES:
        with pytest.raises(service.NotBuilt):
            service.default_day(mode)(SimpleNamespace(mode=mode))


def test_the_ledger_chain_step_stops_a_broken_ledger_before_the_day(tmp_path):
    ledger = tmp_path / "velocity-data" / "ledger" / "paper"
    AppendLog.open(ledger, mode="PAPER").close()

    def settings(ctx):
        ctx.settings = SimpleNamespace(get=lambda section, key: ledger)

    steps = [("mode agreement", settings), ("single-instance lock", service._lock_held),
             ("ledger chain", service._ledger_chain)]
    calls: list = []
    clock = Clock()
    assert _run(tmp_path, clock, calls, steps=steps, end="stop") == service.EXIT_STOPPED
    AppendLog.open(ledger, mode="PAPER").close()  # the service closed its copy: one writer per file
    with open(ledger, "ab") as f:
        f.write(b'{"garbage": 1}\n')
    with pytest.raises(LedgerCorrupt):
        AppendLog.open(ledger, mode="PAPER")
    calls = []
    assert _run(tmp_path, clock, calls, steps=steps) == service.EXIT_RESTART
    assert calls == []  # the day never ran


def test_the_layout_step_refuses_a_ledger_under_documents_before_the_day(tmp_path):
    def settings(ctx):
        paths = {"ledger_path": Path.home() / "Documents" / "velocity-ledger" / "paper",
                 "data_dir": tmp_path / "velocity-data"}
        ctx.settings = SimpleNamespace(get=lambda section, key: paths[key])

    calls: list = []
    steps = [("mode agreement", settings), ("runtime layout", service._runtime_layout)]
    assert _run(tmp_path, Clock(), calls, steps=steps) == service.EXIT_RESTART
    assert calls == []  # the day never ran


def test_the_real_entry_point_runs_as_a_process_and_fails_closed(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path)}
    run = subprocess.run([sys.executable, "-m", "velocity.runtime", "--mode", "PAPER"], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=120)
    assert run.returncode == service.EXIT_RESTART, run.stderr
    for name in ("mode agreement", "runtime layout", "single-instance lock", "ledger chain"):
        assert f"start step: {name}" in run.stderr
    assert "not built yet: the settings records (S14-P01)" in run.stderr
    assert (tmp_path / "velocity-runtime" / "run" / "velocity.lock").exists()
    live = subprocess.run([sys.executable, "-m", "velocity.runtime", "--mode", "LIVE", "--live"], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)
    assert live.returncode == service.EXIT_STOPPED and "no LIVE job" in live.stderr


# --- never a sweep of processes by name --------------------------------------------------------------------------

def test_runtime_code_never_lists_or_signals_another_process():
    banned = {"kill", "killpg", "send_signal", "terminate", "pkill", "killall", "iter_processes",
              "sweep_unmanaged_duplicates", "reap_stale_children", "ProcessSupervisor", "getpgid", "Popen"}
    files = sorted((ROOT / "velocity" / "runtime").glob("*.py"))
    assert len(files) == 9  # S18-P05 added backup.py and logrotate.py; each is scanned like the rest
    for path in files:
        for node in ast.walk(ast.parse(path.read_text())):
            name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
            assert name not in banned, f"{path.name}:{node.lineno} uses {name}"
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert node.value not in {"ps", "pkill", "killall", "pgrep"}, path.name


# --- the research loads' job -------------------------------------------------------------------------------------

def _et(*args) -> dt.datetime:
    return dt.datetime(*args, tzinfo=ET)


def test_the_decision_window_and_the_next_opening():
    inside = [_et(2026, 12, 7, 7, 0), _et(2026, 12, 7, 19, 59), _et(2026, 12, 25, 10, 0)]  # a holiday counts
    outside = [_et(2026, 12, 7, 6, 59), _et(2026, 12, 7, 20, 0), _et(2026, 12, 12, 12, 0), _et(2026, 12, 13, 9, 0)]
    assert all(research_job.in_decision_window(t) for t in inside)
    assert not any(research_job.in_decision_window(t) for t in outside)
    assert research_job.next_window_opens(_et(2026, 12, 11, 21, 0)) == _et(2026, 12, 14, 7, 0)  # Friday to Monday
    assert research_job.next_window_opens(_et(2027, 3, 12, 21, 0)) == dt.datetime(2027, 3, 15, 11, 0, tzinfo=UTC)
    assert research_job.next_window_opens(_et(2026, 12, 8, 9, 0)) == _et(2026, 12, 8, 9, 0)  # inside: now
    with pytest.raises(ValueError):
        research_job.in_decision_window(dt.datetime(2026, 12, 7, 9, 0))  # naive


class FakeRun:
    def __init__(self, codes=(), timeout_at: int | None = None, missing_at: int | None = None) -> None:
        self.calls: list = []
        self.codes = list(codes)
        self.timeout_at = timeout_at
        self.missing_at = missing_at

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        if self.timeout_at is not None and len(self.calls) - 1 == self.timeout_at:
            raise subprocess.TimeoutExpired(argv, kw["timeout"])
        if self.missing_at is not None and len(self.calls) - 1 == self.missing_at:
            raise FileNotFoundError(argv[0])
        return SimpleNamespace(returncode=self.codes.pop(0) if self.codes else 0)


LOADS = [("scripts/load_a.py", "--x"), ("scripts/load_b.py",), ("scripts/load_c.py",)]


def _research(tmp_path, at, run, loads=LOADS, argv=("--mode", "PAPER")) -> int:
    return research_job.main(list(argv), layout=_layout(tmp_path), loads=loads, clock=lambda: at, run=run)


def test_the_research_job_refuses_inside_the_window_and_other_modes(tmp_path):
    run = FakeRun()
    assert _research(tmp_path, _et(2026, 12, 8, 16, 30), run) == 0  # after the close: the decisions run
    for argv in (("--mode", "BACKTEST"), ("--mode", "LIVE"), (), ("--mode", "PAPER", "--x")):
        assert _research(tmp_path, _et(2026, 12, 8, 22, 0), run, argv=argv) == 0
    assert run.calls == []


def test_the_research_job_runs_each_load_with_a_deadline_and_keeps_going(tmp_path):
    at = _et(2026, 12, 8, 22, 0)
    run = FakeRun(codes=[1, 0, 0])
    assert _research(tmp_path, at, run) == 0
    lay = _layout(tmp_path)
    assert [c[0] for c in run.calls] == [[str(lay.python), *load] for load in LOADS]  # a failed load, then the next
    deadline = (_et(2026, 12, 9, 7, 0) - research_job.MARGIN - at).total_seconds()
    assert all(kw["timeout"] == deadline and kw["cwd"] == str(lay.app) for _, kw in run.calls)
    missing = FakeRun(missing_at=0)
    assert _research(tmp_path, at, missing) == 0
    assert len(missing.calls) == 3  # a load that cannot start is counted, and the next still runs
    stopped = FakeRun(timeout_at=0)
    assert _research(tmp_path, at, stopped) == 0
    assert len(stopped.calls) == 1  # past the deadline: the rest wait for the next night
    late = FakeRun()
    assert _research(tmp_path, _et(2026, 12, 9, 6, 45), late) == 0  # within the margin: nothing starts
    assert late.calls == []


def test_the_research_job_has_its_own_lock_and_nothing_to_load_yet(tmp_path, caplog):
    lay = _layout(tmp_path)
    at = _et(2026, 12, 8, 22, 0)
    with RuntimeLock.acquire(lay.lock_path, now=T0):  # the engine runs: research still loads
        run = FakeRun()
        _research(tmp_path, at, run)
        assert len(run.calls) == 3
    with RuntimeLock.acquire(lay.research_lock_path, now=T0):  # another research job: refused
        run = FakeRun()
        _research(tmp_path, at, run)
        assert run.calls == []
    assert research_job.RESEARCH_LOADS == ()  # S17 names them (ADR-014 rule 4)
    caplog.set_level("INFO")
    assert _research(tmp_path, at, FakeRun(), loads=research_job.RESEARCH_LOADS) == 0
    assert any("nothing to load" in r.getMessage() for r in caplog.records)
