"""Managed child-process supervision: spawn, monitor, respawn with backoff, give up after
too many restarts, health census, clean group shutdown, PID-reuse-safe recovery.

STATUS: PROVEN in V1 -> PORTED+TESTED (V1-specific children removed, three bugs fixed)

PROVENANCE
    V1 path:   sidecar/process_supervisor.py (V7.14.10 "SIDECAR-COUPLE", V8.8 dedup sweep,
               V8.30 seam visibility). It supervised V1's macro-news sidecar and Streamlit
               dashboard from the live bot for months.
    V1 commit: a454538f
    V1 tests:  tests/test_process_supervisor.py (50 checks, all passed on unchanged code
               before extraction; run only after confirming no process on this machine
               matched V1's kill-sweep markers).

WHAT IT DOES
    * ``ProcessSupervisor(specs).start()`` spawns every enabled ``ChildSpec`` in its own
      process group (``start_new_session=True``), stdout/stderr appended to the child's log.
      A child that fails to spawn never stops the caller; it is kept as a dead record and
      retried by the monitor.
    * ``check_and_respawn()`` (run by ``start_monitor()``'s daemon thread every
      ``monitor_period_s``) reaps dead children and respawns them with exponential backoff
      (``backoff_base_s * 2**restarts``, capped). More than ``max_restarts`` restarts inside
      ``restart_window_s`` -> the child is GIVEN UP for the session and logged at ERROR.
    * ``health_snapshot()`` -> ``{n, alive, dead, gave_up, offline: ["name:gave_up" | "name:down"]}``
      so a silently dead helper is visible; ``emit_health()`` logs it (WARN when degraded).
    * ``shutdown()`` is idempotent: stops the monitor, SIGTERMs each child's process group,
      waits ``terminate_timeout_s``, SIGKILLs survivors and reaps them (no zombies).
    * With a ``pidfile``, a later ``start()`` terminates children left by a previous
      SIGKILLed run - but only PIDs whose current command line still contains that child's
      ``markers`` (PID-reuse guard). A spec without markers is never killed on recovery.

CHANGES MADE IN EXTRACTION (see CHANGELOG; each has a failing-before test)
    * Bug fix - respawn-after-shutdown race: V1's monitor checked the shutdown flag once
      per pass, so a pass racing ``shutdown()`` spawned children after the others had been
      terminated and left them running (reproduced on V1: both children alive after
      shutdown). Spawning and shutdown now share a lock and the flag is re-checked per child.
    * Bug fix - ``max_restarts=0`` was silently replaced by 10 (``int(x or 10)``); policy
      values are now validated and 0 means "never respawn".
    * Hygiene - V1 left the parent's copy of each child's log handle to the garbage
      collector ("ResourceWarning: unclosed file"; CPython's reference counting closed it
      promptly, so descriptors did not accumulate). The parent now closes it explicitly.
    * V1's launch-time global duplicate sweep killed EVERY process on the machine whose
      command line contained a hard-coded marker (it killed unrelated dashboard copies -
      V1 RNA-S07). It is now opt-in (``sweep_unmanaged_duplicates``) with explicit,
      sufficiently specific markers, an injectable process lister/killer, SIGTERM only.
    * V1 children (macro sidecar, dashboard), config knobs and env switches removed;
      ``SupervisorPolicy`` replaces the knobs; logging is an injected ``log(level, msg)``.

KNOWN LIMITATIONS
    * POSIX only (process groups; command lines from /proc on Linux, else ``ps -ww``).
      Tested on macOS and on Linux (GitHub Actions CI).
    * Restart policy is per child and in-memory; give-up lasts until the next ``start()``.
    * The monitor runs in a daemon thread of the parent: if the parent dies hard
      (SIGKILL), children survive until the next ``start()`` with a pidfile reaps them.
"""
from __future__ import annotations

import atexit
import json
import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple, Union

__all__ = ["ChildSpec", "SupervisorPolicy", "RunningChild", "ProcessSupervisor", "iter_processes"]

LogFn = Callable[[str, str], None]
PathLike = Union[str, "os.PathLike[str]"]

MIN_SWEEP_MARKER_LEN = 12


@dataclass(frozen=True)
class ChildSpec:
    """One managed child. ``markers`` are command-line fragments that prove a recovered PID
    is still this child (PID-reuse guard); include a deployment-unique token."""
    name: str
    argv: Tuple[str, ...]
    log_path: PathLike
    cwd: Optional[PathLike] = None
    env: Optional[Mapping[str, str]] = None
    markers: Tuple[str, ...] = ()
    enabled: bool = True

    def __post_init__(self) -> None:
        if not self.name or not isinstance(self.name, str):
            raise ValueError("child name required")
        if not self.argv or any(not isinstance(a, str) for a in self.argv):
            raise ValueError("argv must be a non-empty sequence of strings")
        object.__setattr__(self, "argv", tuple(self.argv))
        object.__setattr__(self, "markers", tuple(m for m in self.markers if m))


@dataclass(frozen=True)
class SupervisorPolicy:
    restart_window_s: float = 600.0
    max_restarts: int = 10
    backoff_base_s: float = 5.0
    backoff_max_s: float = 300.0
    monitor_period_s: float = 30.0
    terminate_timeout_s: float = 3.0
    health_every_n_checks: int = 10

    def __post_init__(self) -> None:
        for name in ("restart_window_s", "backoff_base_s", "backoff_max_s", "monitor_period_s",
                     "terminate_timeout_s"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not value >= 0 \
                    or value == float("inf"):
                raise ValueError(f"{name} must be a finite number >= 0")
        for name in ("max_restarts", "health_every_n_checks"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be an int >= 0")


@dataclass
class RunningChild:
    spec: ChildSpec
    pid: int = 0
    proc: Optional[subprocess.Popen] = None
    restarts: int = 0
    restart_times: List[float] = field(default_factory=list)
    backoff_until: float = 0.0
    gave_up: bool = False

    @property
    def name(self) -> str:
        return self.spec.name

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None


def iter_processes() -> Iterator[Tuple[int, str]]:
    """Yield ``(pid, command)`` for every process (``ps -ww -eo pid=,command=``). Best effort.

    ``-ww`` (unlimited width) matters: Linux procps truncates piped output to 80 columns,
    which would cut off markers at the end of long command lines.
    """
    try:
        out = subprocess.run(["ps", "-ww", "-eo", "pid=,command="], capture_output=True, text=True, timeout=10)
    except Exception:
        return
    for line in (out.stdout or "").splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        try:
            yield int(parts[0]), parts[1]
        except ValueError:
            continue


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError):
        return False


def _pid_cmdline(pid: int) -> str:
    """Full command line of ``pid`` ('' if unknown).

    [FIX 2026-10-10] V1 used ``ps -p PID -o command=``. On Linux, procps truncates piped
    output to 80 columns, so a marker at the end of a long command line was cut off and the
    PID-reuse guard refused to reap a genuine stale child (found by CI on Ubuntu).
    Linux: read the exact argv from /proc; elsewhere ``ps -ww`` (unlimited width).
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return ""
    proc_cmdline = Path(f"/proc/{pid}/cmdline")
    try:
        if proc_cmdline.exists():
            return proc_cmdline.read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()
    except OSError:
        pass
    try:
        out = subprocess.run(["ps", "-ww", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=5)
        return (out.stdout or "").strip()
    except Exception:
        return ""


def default_spawn(spec: ChildSpec) -> subprocess.Popen:
    """Spawn ``spec`` in its own session; the parent's log handle is closed after Popen."""
    log_path = Path(spec.log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "ab", buffering=0) as logf:  # parent closes its copy (V1 leaked it)
        return subprocess.Popen(
            list(spec.argv),
            cwd=str(spec.cwd) if spec.cwd is not None else None,
            stdout=logf,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=dict(spec.env) if spec.env is not None else None,
            start_new_session=True,
        )


class ProcessSupervisor:
    """Own a set of child processes for the lifetime of the caller."""

    def __init__(self, specs: Iterable[ChildSpec], *, policy: Optional[SupervisorPolicy] = None,
                 log: Optional[LogFn] = None, pidfile: Optional[PathLike] = None,
                 clock: Callable[[], float] = time.time,
                 spawn: Callable[[ChildSpec], subprocess.Popen] = default_spawn,
                 register_atexit: bool = True) -> None:
        self.specs: List[ChildSpec] = list(specs)
        names = [s.name for s in self.specs]
        if len(set(names)) != len(names):
            raise ValueError("child names must be unique")
        self.policy = policy or SupervisorPolicy()
        self.children: List[RunningChild] = []
        self._log = log
        self._pidfile = Path(pidfile) if pidfile is not None else None
        self._clock = clock
        self._spawn_fn = spawn
        self._register_atexit = register_atexit
        self._lock = threading.Lock()
        self._shutdown_done = False
        self._started = False
        self._stop = threading.Event()
        self._monitor: Optional[threading.Thread] = None

    # ------------------------------------------------------------ logging

    def _emit(self, level: str, msg: str) -> None:
        try:
            if self._log is not None:
                self._log(level, msg)
        except Exception:
            pass

    # ------------------------------------------------------------ lifecycle

    def _try_spawn(self, spec: ChildSpec) -> Optional[subprocess.Popen]:
        try:
            return self._spawn_fn(spec)
        except Exception as exc:
            self._emit("WARN", f"CHILD_SPAWN_FAIL name={spec.name} err={type(exc).__name__}")
            return None

    def start(self) -> "ProcessSupervisor":
        """Reap leftovers from a previous run (pidfile), then spawn every enabled child.
        Never raises because a child failed to start."""
        if self._started:
            raise RuntimeError("supervisor already started")
        self._started = True
        self.reap_stale_children()
        with self._lock:
            for spec in self.specs:
                if not spec.enabled:
                    self._emit("INFO", f"CHILD_SKIP name={spec.name} enabled=0")
                    continue
                proc = self._try_spawn(spec)
                rc = RunningChild(spec=spec, pid=proc.pid if proc else 0, proc=proc)
                self.children.append(rc)
                if proc is not None:
                    self._emit("INFO", f"CHILD_START name={spec.name} pid={proc.pid}")
                else:
                    self._emit("WARN", f"CHILD_FAIL name={spec.name} (monitor will retry)")
            self._write_pidfile()
        if self._register_atexit:
            atexit.register(self.shutdown)
        return self

    def check_and_respawn(self) -> None:
        """One monitor pass: reap the dead, respawn with backoff, give up past the limit."""
        changed = False
        p = self.policy
        for rc in list(self.children):
            with self._lock:
                if self._shutdown_done:
                    return
                if rc.gave_up or rc.alive():
                    continue
                if rc.proc is not None:
                    try:
                        rc.proc.wait(timeout=0.1)  # reap
                    except Exception:
                        pass
                now = self._clock()
                if now < rc.backoff_until:
                    continue
                rc.restart_times = [t for t in rc.restart_times if (now - t) <= p.restart_window_s]
                if len(rc.restart_times) >= p.max_restarts:
                    rc.gave_up = True
                    self._emit("ERROR", f"CHILD_GIVEUP name={rc.name} restarts={len(rc.restart_times)}/"
                                        f"{p.max_restarts} impact=offline_until_restart")
                    continue
                proc = self._try_spawn(rc.spec)
                if proc is not None:
                    rc.proc, rc.pid = proc, proc.pid
                    rc.restarts += 1
                    rc.restart_times.append(now)
                    rc.backoff_until = now + min(p.backoff_max_s, p.backoff_base_s * (2 ** min(8, rc.restarts)))
                    changed = True
                    self._emit("INFO", f"CHILD_RESTART name={rc.name} pid={rc.pid} count={rc.restarts}")
                else:
                    rc.backoff_until = now + min(p.backoff_max_s, p.backoff_base_s * (2 ** min(8, rc.restarts + 1)))
                    self._emit("WARN", f"CHILD_RESPAWN_FAIL name={rc.name}")
        if changed:
            with self._lock:
                if not self._shutdown_done:
                    self._write_pidfile()

    def start_monitor(self) -> None:
        """Run ``check_and_respawn`` (and a periodic health census) in a daemon thread."""
        if self._monitor is not None:
            return

        def loop() -> None:
            ticks = 0
            while not self._stop.is_set():
                try:
                    self.check_and_respawn()
                except Exception:
                    pass
                ticks += 1
                every = self.policy.health_every_n_checks
                if every > 0 and ticks % every == 0:
                    self.emit_health()
                self._stop.wait(timeout=max(0.05, self.policy.monitor_period_s))

        self._monitor = threading.Thread(target=loop, name="process_supervisor_monitor", daemon=True)
        self._monitor.start()

    def shutdown(self) -> None:
        """Stop the monitor, terminate and reap every child, remove the pidfile. Idempotent."""
        if self._shutdown_done:
            return
        self._shutdown_done = True      # set before taking the lock: no new spawns after this
        self._stop.set()
        with self._lock:
            for rc in list(self.children):
                self._terminate(rc)
            if self._pidfile is not None:
                try:
                    self._pidfile.unlink(missing_ok=True)
                except OSError:
                    pass
        if self._monitor is not None and self._monitor is not threading.current_thread():
            self._monitor.join(timeout=max(1.0, self.policy.terminate_timeout_s))

    def _terminate(self, rc: RunningChild) -> None:
        proc = rc.proc
        if proc is None:
            return
        timeout = self.policy.terminate_timeout_s
        # Group signals only for real Popen children (spawned with start_new_session=True,
        # so pgid == pid); anything else (custom spawners, test doubles) uses its own methods.
        group = isinstance(proc, subprocess.Popen)
        try:
            if proc.poll() is None:
                try:
                    if not group:
                        raise OSError("not a Popen child")
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except Exception:
                    proc.terminate()
                try:
                    proc.wait(timeout=timeout)
                except Exception:
                    try:
                        if not group:
                            raise OSError("not a Popen child")
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except Exception:
                        proc.kill()
                    try:
                        proc.wait(timeout=timeout)
                    except Exception:
                        pass
            else:
                proc.wait(timeout=1)
        except Exception:
            pass

    # ------------------------------------------------------------ health

    def health_snapshot(self) -> Dict[str, object]:
        """``{n, alive, dead, gave_up, offline}``; ``offline`` names each dead child."""
        alive = dead = gave_up = 0
        offline: List[str] = []
        children = list(self.children)
        for rc in children:
            if rc.alive():
                alive += 1
                continue
            dead += 1
            if rc.gave_up:
                gave_up += 1
                offline.append(f"{rc.name}:gave_up")
            else:
                offline.append(f"{rc.name}:down")
        return {"n": len(children), "alive": alive, "dead": dead, "gave_up": gave_up, "offline": offline}

    def emit_health(self) -> None:
        """Log the census: WARN when any child is down, INFO when all are alive."""
        h = self.health_snapshot()
        if not h["n"]:
            return
        offline = ",".join(h["offline"]) or "-"  # type: ignore[arg-type]
        self._emit("WARN" if h["dead"] else "INFO",
                   f"CHILD_HEALTH n={h['n']} alive={h['alive']} dead={h['dead']} gave_up={h['gave_up']} offline={offline}")

    # ------------------------------------------------------------ pidfile / recovery

    def _write_pidfile(self) -> None:
        if self._pidfile is None:
            return
        payload = {"owner_pid": os.getpid(), "written_ts": self._clock(),
                   "children": [{"name": rc.name, "pid": rc.pid} for rc in self.children if rc.pid > 0]}
        try:
            self._pidfile.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._pidfile.with_name(self._pidfile.name + ".tmp")
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            tmp.replace(self._pidfile)
        except OSError:
            pass

    def reap_stale_children(self, *, cmdline: Callable[[int], str] = _pid_cmdline) -> int:
        """Terminate children recorded in the pidfile by a previous run whose command line
        still carries their spec's markers. Returns how many were signalled."""
        if self._pidfile is None or not self._pidfile.exists():
            return 0
        killed = 0
        markers_by_name = {s.name: s.markers for s in self.specs}
        try:
            data = json.loads(self._pidfile.read_text(encoding="utf-8") or "{}")
            for rec in data.get("children", []) or []:
                pid = int(rec.get("pid", 0) or 0)
                markers = markers_by_name.get(str(rec.get("name", "")), ())
                if pid <= 0 or pid == os.getpid() or not markers or not _pid_alive(pid):
                    continue
                if not any(m in cmdline(pid) for m in markers):
                    continue  # PID reused by an unrelated process: never touch it
                try:
                    os.killpg(os.getpgid(pid), signal.SIGTERM)
                except Exception:
                    try:
                        os.kill(pid, signal.SIGTERM)
                    except Exception:
                        continue
                killed += 1
                self._emit("INFO", f"CHILD_REAP_STALE name={rec.get('name')} pid={pid}")
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        finally:
            try:
                self._pidfile.unlink(missing_ok=True)
            except OSError:
                pass
        return killed

    def sweep_unmanaged_duplicates(self, markers: Sequence[str], *,
                                   list_processes: Callable[[], Iterable[Tuple[int, str]]] = iter_processes,
                                   kill: Callable[[int, int], None] = os.kill) -> int:
        """OPT-IN: SIGTERM processes whose command line contains one of ``markers`` and that
        are NOT one of this supervisor's live children (nor this process or its parent).

        V1 ran a sweep like this automatically with generic markers and killed unrelated
        processes; here every marker must be at least 12 characters and should contain a
        deployment-unique token. Returns the number signalled.
        """
        if not markers or any(not isinstance(m, str) or len(m) < MIN_SWEEP_MARKER_LEN for m in markers):
            raise ValueError(f"sweep markers must be explicit strings of >= {MIN_SWEEP_MARKER_LEN} characters")
        me = os.getpid()
        try:
            parent = os.getppid()
        except OSError:
            parent = -1
        keep = {rc.pid for rc in self.children if rc.pid > 0 and rc.alive()}
        killed = 0
        for pid, cmd in list_processes():
            if pid in (me, parent) or pid in keep:
                continue
            if any(m in cmd for m in markers):
                try:
                    kill(pid, signal.SIGTERM)
                    killed += 1
                    self._emit("INFO", f"CHILD_KILL_DUP pid={pid}")
                except Exception:
                    continue
        return killed
