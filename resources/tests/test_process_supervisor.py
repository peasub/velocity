"""Tests for velocity_resources.ops.process_supervisor.

Ported from V1 tests/test_process_supervisor.py (commit a454538f): spawn + shutdown,
respawn, give-up, census severity, sweep that spares managed children and swallows kill
errors, PID-reuse guard, bad argv never raises. V1's tests of its own children (macro
sidecar, dashboard) and config knobs are not ported.
New: file-descriptor leak, respawn-after-shutdown race, max_restarts=0, policy validation.

Safety: real child processes here are harmless ``python -c "import time; time.sleep(..)"``
children that the tests spawn and kill themselves. The duplicate sweep is only exercised
with an injected process list and an injected kill function - it never reads or signals the
real process table.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import pytest

from velocity_resources.ops.process_supervisor import (
    ChildSpec,
    ProcessSupervisor,
    RunningChild,
    SupervisorPolicy,
    default_spawn,
)

FAST = SupervisorPolicy(restart_window_s=600.0, max_restarts=10, backoff_base_s=0.01, backoff_max_s=0.01,
                        monitor_period_s=0.05, terminate_timeout_s=2.0)


def sleeper(tmp_path: Path, name: str, seconds: int = 30, marker: str = "") -> ChildSpec:
    code = f"import time; time.sleep({seconds})"
    argv = (sys.executable, "-c", code) + ((marker,) if marker else ())
    return ChildSpec(name=name, argv=argv, log_path=tmp_path / f"{name}.log",
                     markers=(marker,) if marker else ())


def wait_dead(pid: int, timeout: float = 3.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.05)
    return False


class FakeProc:
    """Test double. PIDs are far above any OS pid_max, and the supervisor never
    group-signals non-Popen objects, so no real process can be touched."""
    _next = 10 ** 9

    def __init__(self, alive: bool = True) -> None:
        FakeProc._next += 1
        self.pid = FakeProc._next
        self._alive = alive
        self.terminated = False

    def poll(self):
        return None if self._alive else 0

    def wait(self, timeout=None):
        return 0

    def terminate(self):
        self._alive = False
        self.terminated = True

    kill = terminate


# ---------------------------------------------------------------- V1 ports


def test_v1_spawn_and_shutdown_terminates_child(tmp_path):
    sup = ProcessSupervisor([sleeper(tmp_path, "dummy")], policy=FAST, register_atexit=False).start()
    rc = sup.children[0]
    assert rc.pid > 0 and rc.alive()
    sup.shutdown()
    assert wait_dead(rc.pid)
    sup.shutdown()  # idempotent


def test_v1_monitor_respawns_dead_child(tmp_path):
    sup = ProcessSupervisor([sleeper(tmp_path, "mon")], policy=FAST, register_atexit=False).start()
    rc = sup.children[0]
    rc.proc.kill()
    rc.proc.wait(timeout=3)
    sup.check_and_respawn()
    try:
        assert rc.pid > 0 and rc.alive() and rc.restarts == 1
    finally:
        sup.shutdown()
    assert wait_dead(rc.pid)


def test_v1_monitor_gives_up_after_max_restarts(tmp_path):
    flaky = ChildSpec(name="flaky", argv=(sys.executable, "-c", "raise SystemExit(1)"), log_path=tmp_path / "f.log")
    logs = []
    policy = SupervisorPolicy(max_restarts=2, backoff_base_s=0.01, backoff_max_s=0.01)
    sup = ProcessSupervisor([flaky], policy=policy, log=lambda lv, m: logs.append((lv, m)),
                            register_atexit=False).start()
    try:
        for _ in range(8):
            sup.check_and_respawn()
            time.sleep(0.05)
        assert sup.children[0].gave_up is True
        assert any(lv == "ERROR" and "CHILD_GIVEUP name=flaky" in m for lv, m in logs)
    finally:
        sup.shutdown()


def test_v1_sweep_spares_managed_and_unrelated_kills_unmanaged_duplicate():
    marker = "velocity.sidecar.context --instance=test"
    sup = ProcessSupervisor([], register_atexit=False)
    managed = FakeProc()
    sup.children.append(RunningChild(spec=ChildSpec("ctx", ("x",), "/dev/null"), pid=managed.pid, proc=managed))
    killed = []
    procs = [(managed.pid, f"python -m {marker} --loop 60"),
             (22222, f"python -m {marker} --once"),
             (33333, "python some_unrelated_thing.py")]
    n = sup.sweep_unmanaged_duplicates([marker], list_processes=lambda: iter(procs),
                                       kill=lambda pid, sig: killed.append(pid))
    assert n == 1 and killed == [22222]


def test_v1_sweep_never_raises_on_kill_error():
    sup = ProcessSupervisor([], register_atexit=False)

    def boom(pid, sig):
        raise PermissionError("nope")

    n = sup.sweep_unmanaged_duplicates(["streamlit run velocity_dashboard.py"],
                                       list_processes=lambda: iter([(44444, "streamlit run velocity_dashboard.py")]),
                                       kill=boom)
    assert n == 0


def test_v1_health_census_counts_and_severity():
    logs = []
    sup = ProcessSupervisor([], log=lambda lv, m: logs.append((lv, m)), register_atexit=False)
    up, down = FakeProc(alive=True), FakeProc(alive=False)
    sup.children = [RunningChild(spec=ChildSpec("ctx", ("x",), "/dev/null"), pid=up.pid, proc=up),
                    RunningChild(spec=ChildSpec("dash", ("x",), "/dev/null"), pid=down.pid, proc=down, gave_up=True)]
    h = sup.health_snapshot()
    assert (h["n"], h["alive"], h["dead"], h["gave_up"]) == (2, 1, 1, 1)
    assert h["offline"] == ["dash:gave_up"]
    sup.emit_health()
    assert logs[-1][0] == "WARN" and "offline=dash:gave_up" in logs[-1][1]
    sup.children = sup.children[:1]
    sup.emit_health()
    assert logs[-1][0] == "INFO" and "offline=-" in logs[-1][1]


def test_v1_bad_argv_does_not_raise_and_is_retried(tmp_path):
    bad = ChildSpec(name="bad", argv=("/nonexistent/binary/xyz",), log_path=tmp_path / "bad.log")
    logs = []
    sup = ProcessSupervisor([bad], policy=FAST, log=lambda lv, m: logs.append((lv, m)), register_atexit=False).start()
    try:
        rc = sup.children[0]
        assert rc.pid == 0 and rc.proc is None
        assert any("CHILD_FAIL name=bad" in m for _, m in logs)
        time.sleep(0.02)
        sup.check_and_respawn()
        assert any("CHILD_RESPAWN_FAIL name=bad" in m for _, m in logs)
    finally:
        sup.shutdown()


def test_v1_disabled_child_is_skipped(tmp_path):
    spec = ChildSpec(name="off", argv=(sys.executable, "-c", "pass"), log_path=tmp_path / "o.log", enabled=False)
    sup = ProcessSupervisor([spec], register_atexit=False).start()
    assert sup.children == []
    sup.shutdown()


def test_v1_pid_reuse_guard_and_stale_reap(tmp_path):
    marker = "--velocity-test-instance=reap-check"
    pidfile = tmp_path / "children.json"
    old = ProcessSupervisor([sleeper(tmp_path, "worker", marker=marker)], pidfile=pidfile,
                            register_atexit=False).start()
    leftover_pid = old.children[0].pid
    unrelated = default_spawn(sleeper(tmp_path, "unrelated"))      # no marker in its argv
    try:
        # simulate a hard crash: the old supervisor never shut down; the pidfile lists both
        pidfile.write_text('{"children": [{"name": "worker", "pid": %d}, {"name": "worker", "pid": %d}]}'
                           % (leftover_pid, unrelated.pid))
        new = ProcessSupervisor([sleeper(tmp_path, "worker", marker=marker)], pidfile=pidfile,
                                register_atexit=False)
        assert new.reap_stale_children() == 1
        assert wait_dead(leftover_pid) or old.children[0].proc.poll() is not None
        assert unrelated.poll() is None                     # cmdline lacks the marker: untouched
        assert not pidfile.exists()
    finally:
        unrelated.kill()
        unrelated.wait(timeout=3)
        old.shutdown()


# ---------------------------------------------------------------- regressions fixed in extraction


def _open_fds() -> int:
    return len(os.listdir("/dev/fd"))


def test_parent_closes_its_log_handle_explicitly(tmp_path):
    """V1 left the parent's log handle to the garbage collector (ResourceWarning:
    unclosed file). The port closes it; no ResourceWarning may be emitted."""
    import gc
    import warnings

    spec = ChildSpec(name="short", argv=(sys.executable, "-c", "pass"), log_path=tmp_path / "s.log")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        proc = default_spawn(spec)
        proc.wait(timeout=10)
        gc.collect()
    assert [w for w in caught if issubclass(w.category, ResourceWarning)] == []


@pytest.mark.skipif(not os.path.isdir("/dev/fd"), reason="needs /dev/fd")
def test_spawn_does_not_accumulate_file_descriptors(tmp_path):
    spec = ChildSpec(name="short", argv=(sys.executable, "-c", "pass"), log_path=tmp_path / "s.log")
    before = _open_fds()
    for _ in range(20):
        proc = default_spawn(spec)
        proc.wait(timeout=10)
    assert _open_fds() <= before


def test_no_respawn_after_shutdown_race():
    """V1 checked the shutdown flag once per pass, so a monitor pass racing shutdown()
    could spawn a child after the others had been terminated (an orphan)."""
    in_spawn, release = threading.Event(), threading.Event()
    spawned = []

    def spawner(spec):
        spawned.append(spec.name)
        if spec.name == "a":
            in_spawn.set()
            release.wait(timeout=5)
        return FakeProc(alive=True)

    specs = [ChildSpec("a", ("x",), "/dev/null"), ChildSpec("b", ("x",), "/dev/null")]
    sup = ProcessSupervisor(specs, policy=FAST, spawn=spawner, register_atexit=False)
    sup.children = [RunningChild(spec=s, proc=FakeProc(alive=False)) for s in specs]
    checker = threading.Thread(target=sup.check_and_respawn)
    checker.start()
    assert in_spawn.wait(timeout=5)
    stopper = threading.Thread(target=sup.shutdown)
    stopper.start()
    deadline = time.time() + 5
    while not sup._shutdown_done and time.time() < deadline:   # shutdown requested, waiting for the lock
        time.sleep(0.01)
    release.set()
    checker.join(timeout=5)
    stopper.join(timeout=5)
    assert spawned == ["a"]                       # b was never spawned after shutdown began
    assert sup.children[0].proc.terminated        # a's new process was terminated by shutdown


def test_max_restarts_zero_means_never_respawn():
    """V1 read max_restarts with `int(x or 10)`, so 0 silently became 10."""
    spawned = []
    sup = ProcessSupervisor([ChildSpec("z", ("x",), "/dev/null")], spawn=lambda s: spawned.append(s) or FakeProc(),
                            policy=SupervisorPolicy(max_restarts=0, backoff_base_s=0, backoff_max_s=0),
                            register_atexit=False)
    sup.children = [RunningChild(spec=sup.specs[0], proc=FakeProc(alive=False))]
    sup.check_and_respawn()
    assert spawned == [] and sup.children[0].gave_up


# ---------------------------------------------------------------- validation


@pytest.mark.parametrize("kw", [dict(max_restarts=-1), dict(backoff_base_s=float("nan")),
                                dict(monitor_period_s=float("inf")), dict(max_restarts=True)])
def test_policy_validation(kw):
    with pytest.raises(ValueError):
        SupervisorPolicy(**kw)


def test_sweep_requires_specific_markers():
    sup = ProcessSupervisor([], register_atexit=False)
    for markers in ([], ["streamlit"], ["python"]):
        with pytest.raises(ValueError):
            sup.sweep_unmanaged_duplicates(markers, list_processes=lambda: iter([]), kill=lambda p, s: None)


def test_spec_and_supervisor_validation(tmp_path):
    with pytest.raises(ValueError):
        ChildSpec(name="", argv=("x",), log_path="/dev/null")
    with pytest.raises(ValueError):
        ChildSpec(name="n", argv=(), log_path="/dev/null")
    with pytest.raises(ValueError):
        ProcessSupervisor([ChildSpec("same", ("x",), "/dev/null"), ChildSpec("same", ("y",), "/dev/null")])
    sup = ProcessSupervisor([], register_atexit=False).start()
    with pytest.raises(RuntimeError):
        sup.start()


def test_monitor_thread_respawns_and_stops(tmp_path):
    sup = ProcessSupervisor([sleeper(tmp_path, "m")], policy=FAST, register_atexit=False).start()
    sup.start_monitor()
    try:
        rc = sup.children[0]
        first = rc.pid
        rc.proc.kill()
        deadline = time.time() + 5
        while time.time() < deadline and not (rc.restarts >= 1 and rc.alive()):
            time.sleep(0.05)
        assert rc.restarts >= 1 and rc.alive() and rc.pid > 0
    finally:
        sup.shutdown()
    assert wait_dead(sup.children[0].pid)
    assert not sup._monitor.is_alive()
    assert first > 0


def test_pid_cmdline_is_not_truncated_for_long_command_lines(tmp_path):
    """Regression (fix 2026-10-10, found by Linux CI): V1 read the command line with
    `ps -p PID -o command=`, which Linux procps truncates to 80 columns when piped, so a
    marker at the end of a long command line vanished and the PID-reuse guard refused to
    reap a genuine stale child. The marker must survive however long the line is."""
    from velocity_resources.ops.process_supervisor import _pid_cmdline, iter_processes
    marker = "--velocity-test-instance=" + "long-cmdline-" * 12          # >150 characters
    child = default_spawn(sleeper(tmp_path, "long", marker=marker))
    try:
        assert len(_pid_cmdline(child.pid)) > 200
        assert marker in _pid_cmdline(child.pid)
        assert any(pid == child.pid and marker in cmd for pid, cmd in iter_processes())
    finally:
        child.kill()
        child.wait(timeout=5)


def test_pid_cmdline_unknown_pid_is_empty():
    from velocity_resources.ops.process_supervisor import _pid_cmdline
    assert _pid_cmdline("not-a-pid") == ""
