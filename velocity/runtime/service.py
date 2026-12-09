"""The one entry point launchd starts (S18-P02; ARCHITECTURE §6.2, §6.3)::

    <runtime>/venv/bin/python -m velocity.runtime --mode PAPER      (working directory <runtime>/app)

The same command is the first start and every restart: launchd runs the job's one ``ProgramArguments``, and nothing
in Velocity starts the engine any other way. So every restart runs the whole start sequence before anything can be
sent (S14-P07; ARCHITECTURE §5.1 rules 2 and 4):

1. the mode from the command line, nothing else (ADR-002 rule 5: only ``--mode`` and ``--live``). In S18 the service
   runs PAPER and BACKTEST only (``SERVICE_MODES``); LIVE_READ_ONLY, LIVE and DEV are refused, and so is ``--live``:
   no LIVE job is installed in S18, and going live is never one switch (ADR-002 rule 4);
2. the single-instance lock (``velocity.runtime.lock``): a second copy stops, nothing is stopped by name;
3. the crash-loop guard (``velocity.runtime.restarts``), under the lock, before any step that can fail, so a start
   that fails at any step, the mode agreement included, counts toward the stop;
4. S14-P07's start sequence, in its order, stopping at the first failure (``default_steps``): the mode agreement
   (``velocity.config.load``), this package's layout check (``check_layout``: nothing under ``~/Documents``, the
   allocator apart from the ledger), the lock again (held, and still the locked file), the ledger's hash chain
   (``AppendLog.open``), then the steps S14 builds: the settings records, the account and mode check, the STARTUP
   reconciliation and the exit plans. Until each is built it raises ``NotBuilt``, so a PAPER start fails closed
   before the day;
5. the day itself (``default_day``), which S17-P03 builds for PAPER and S18-P08 for the BACKTEST rehearsal; it runs
   until SIGTERM sets ``Context.stop``, and a day that returns without one counts as a failure (``DayEnded``). It is
   the only part that may send, through risk and ``velocity.broker``.

SIGTERM and SIGINT set ``Context.stop`` from before the lock is taken, and the sequence checks it between steps, so a
stop is never mistaken for a crash; a step or day that blocks must check it too and end within the job's
``ExitTimeOut`` (30 s), or launchd kills it and the next start counts as a restart.

**Exit codes** (the job's ``KeepAlive``: ``SuccessfulExit`` false, ``Crashed`` true):

- ``EXIT_STOPPED`` (0), which launchd does not restart: a clean stop (SIGTERM, ``launchctl bootout``), or a refusal a
  restart cannot change: another copy holds the lock, a mode the service does not run, the crash-loop stop, a lock or
  restart record that cannot be used (these two with an alert);
- ``EXIT_RESTART`` (1), which launchd restarts after its ``ThrottleInterval``: a start step failed, or the day raised
  or ended on its own. A crash by signal is restarted the same way. The guard counts each one at the next start.

Alerts go to the mode's outbox (PAPER), delivered by S18-P06's sender, and always to the log; the BACKTEST
rehearsal's go to the log only, since a replay never writes an outbox (S12-P05). Logs go to stderr, which launchd
writes to ``<runtime>/logs/<job>.log``; free text passes ``velocity.reporting.redact``.

Nothing here connects to IBKR, places, changes or cancels an order, or touches another process.
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import signal
import sys
import threading
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from velocity.config.loader import Mode
from velocity.engine.clock import utc_now
from velocity.reporting.redact import redact
from velocity.research.jsonl import iso_z
from velocity.runtime.layout import ALERT_FOLDER, OUTBOX_MODES, RuntimeLayout, check_layout, outbox_path
from velocity.runtime.lock import AlreadyRunning, RuntimeLock
from velocity.runtime.restarts import POLICY, Alert, RestartGuard
from velocity_resources.ops import SupervisorPolicy

log = logging.getLogger("velocity.runtime")

ENTRY_MODULE = "velocity.runtime"
SERVICE_MODES = (Mode.PAPER, Mode.BACKTEST)
EXIT_STOPPED = 0
EXIT_RESTART = 1


class NotBuilt(RuntimeError):
    """A start step or the day that a later package builds; until then the start fails closed."""


class StopRequested(Exception):
    """SIGTERM or SIGINT arrived during the start sequence: stop cleanly, before the day."""


class DayEnded(RuntimeError):
    """The day returned without a stop request: the service is long-running, so this counts as a failure."""


@dataclass
class Context:
    """What the start steps build and the day uses. ``stop`` is set by SIGTERM; the day returns when it is set."""

    mode: Mode
    layout: RuntimeLayout
    lock: RuntimeLock
    stop: threading.Event
    closers: ExitStack
    settings: Any = None
    ledger: Any = None


Step = tuple[str, Callable[[Context], None]]


def entry_argv(mode: Mode | str, layout: RuntimeLayout | None = None) -> list[str]:
    """The one entry point's command, as each launchd job runs it."""
    layout = layout or RuntimeLayout.default()
    return [str(layout.python), "-m", ENTRY_MODULE, "--mode", Mode(mode).value]


def not_built(what: str) -> Callable[[Context], None]:
    def step(ctx: Context) -> None:
        raise NotBuilt(f"not built yet: {what}. {ctx.mode.value} does not start (fail closed)")
    step.__name__ = f"not_built({what})"
    return step


def _mode_agreement(ctx: Context) -> None:
    from velocity.config import load  # the loader reads the mode file and the machine-local settings
    ctx.settings = load(ctx.mode, live_flag=False)


def _runtime_layout(ctx: Context) -> None:
    check_layout(ctx.layout, ledger_path=Path(ctx.settings.get("persistence", "ledger_path")),
                 data_dir=Path(ctx.settings.get("environment", "data_dir")))


def _lock_held(ctx: Context) -> None:
    ctx.lock.verify()


def _ledger_chain(ctx: Context) -> None:
    from velocity.ledger.log import AppendLog  # opening verifies the chain and the anchor (LedgerCorrupt)
    ledger = AppendLog.open(ctx.settings.get("persistence", "ledger_path"), mode=ctx.mode.value)
    ctx.closers.callback(ledger.close)
    ctx.ledger = ledger


def default_steps(mode: Mode) -> tuple[Step, ...]:
    """S14-P07's start sequence, in its order, with this package's layout check after the settings are known.
    BACKTEST has no broker and no ledger, so it stops after the lock."""
    common: tuple[Step, ...] = (("mode agreement", _mode_agreement), ("runtime layout", _runtime_layout),
                                ("single-instance lock", _lock_held))
    if mode is Mode.BACKTEST:
        return common
    if mode is Mode.PAPER:
        return common + (
            ("ledger chain", _ledger_chain),
            ("settings records", not_built("the settings records (S14-P01)")),
            ("account and mode", not_built("the account and mode check (S14-P07)")),
            ("reconciliation STARTUP", not_built("the STARTUP reconciliation (S14-P03 to S14-P07)")),
            ("exit plans", not_built("the exit plans at start (S14-P02)")),
        )
    raise ValueError(f"the service does not run {mode.value}")


def default_day(mode: Mode) -> Callable[[Context], None]:
    if mode is Mode.PAPER:
        return not_built("the paper day (S17-P03)")
    if mode is Mode.BACKTEST:
        return not_built("the rehearsal day (S18-P08)")
    raise ValueError(f"the service does not run {mode.value}")


def default_alert(mode: Mode, folder: Path = ALERT_FOLDER) -> Alert:
    """PAPER: the mode's outbox, urgent. BACKTEST: the log only (a replay never writes an outbox)."""
    if mode not in OUTBOX_MODES:
        return lambda alert_id, text, at: None  # RestartGuard and the service log every alert themselves

    def add(alert_id: str, text: str, at: dt.datetime) -> None:
        from velocity.reporting.alerts import Alerts
        path = outbox_path(mode, folder)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)  # the outbox's lock needs its folder
        alerts = Alerts(mode.value, path)
        if not alerts.add(alert_id, text, urgent=True, at=at) and all(a.alert_id != alert_id for a in alerts.all()):
            raise OSError(f"alert {alert_id} was not recorded in {path.name}")  # add() logs why; the caller logs this
    return add


def _parse(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=f"python -m {ENTRY_MODULE}", add_help=False, exit_on_error=False)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--live", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None, *, layout: RuntimeLayout | None = None,
         steps: Sequence[Step] | None = None, day: Callable[[Context], None] | None = None,
         clock: Callable[[], dt.datetime] = utc_now, alert: Alert | None = None,
         policy: SupervisorPolicy = POLICY, handle_signals: bool = True) -> int:
    """Start Velocity's service once; return the exit code (module doc)."""
    words = list(sys.argv[1:] if argv is None else argv)
    try:
        args = _parse(words)
        mode = Mode(args.mode)
    except (argparse.ArgumentError, ValueError, SystemExit) as exc:
        log.error("refused: the command is %r; only --mode %s is run as a service (%s)",
                  redact(" ".join(words)), " or ".join(m.value for m in SERVICE_MODES), redact(exc))
        return EXIT_STOPPED
    if mode not in SERVICE_MODES or args.live:
        log.error("refused: the service runs only %s in S18; no LIVE job is installed and going live is never one "
                  "switch (ADR-002 rule 4)", " and ".join(m.value for m in SERVICE_MODES))
        return EXIT_STOPPED
    layout = layout or RuntimeLayout.default()
    alert = alert or default_alert(mode)
    stop = threading.Event()
    previous = _install_signals(stop) if handle_signals else {}  # before the lock: a stop is never lost as a crash
    try:
        return _serve(mode, layout, alert, clock, policy, stop, steps, day)
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def _serve(mode: Mode, layout: RuntimeLayout, alert: Alert, clock: Callable[[], dt.datetime],
           policy: SupervisorPolicy, stop: threading.Event, steps: Sequence[Step] | None,
           day: Callable[[Context], None] | None) -> int:
    try:
        lock = RuntimeLock.acquire(layout.lock_path, now=clock())
    except AlreadyRunning as exc:
        log.error("refused: %s", exc)
        return EXIT_STOPPED
    except Exception as exc:  # not counted yet, so a restart could loop: stop and alert instead (fail closed)
        return _refuse_uncounted(mode, alert, clock, f"its lock {layout.lock_path.name} cannot be used", exc)
    with lock:
        try:
            guard = RestartGuard(layout.restart_record(mode), mode, alert=alert, policy=policy)
            begun = guard.begin(clock())
        except Exception as exc:
            return _refuse_uncounted(mode, alert, clock, "its crash-loop guard failed", exc)
        if not begun.may_start:
            log.error("refused: %s", begun.reason)
            return EXIT_STOPPED
        log.info("start of the %s service: %s (restarts in the window: %d)", mode.value, begun.verdict.value,
                 begun.restarts)
        try:
            with ExitStack() as closers:
                ctx = Context(mode=mode, layout=layout, lock=lock, stop=stop, closers=closers)
                for name, step in (default_steps(mode) if steps is None else steps):
                    if stop.is_set():
                        raise StopRequested(f"stop requested before {name}")
                    log.info("start step: %s", name)
                    step(ctx)
                if stop.is_set():
                    raise StopRequested("stop requested before the day")
                log.info("start sequence complete: the day begins")
                (default_day(mode) if day is None else day)(ctx)
                if not stop.is_set():
                    raise DayEnded("the day returned without a stop request")
        except StopRequested as exc:
            log.info("clean stop: %s", exc)
        except BaseException as exc:  # a failed step, the day's error or end, a stray SystemExit: launchd restarts it
            log.error("the %s service failed: %s", mode.value, redact(f"{type(exc).__name__}: {exc}"))
            return EXIT_RESTART
        guard.end_clean(clock())
        log.info("the %s service stopped cleanly", mode.value)
        return EXIT_STOPPED


def _refuse_uncounted(mode: Mode, alert: Alert, clock: Callable[[], dt.datetime], what: str,
                      exc: BaseException) -> int:
    """A failure before the guard counted this start: exit 0 with an alert, so launchd cannot loop uncounted."""
    at = clock()
    text = (f"Velocity's {mode.value} service did not start: {what} ({type(exc).__name__}). It will not start "
            "again by itself. Resting stops at IBKR keep protecting open positions. Check ~/velocity-runtime/run "
            "and the log.")
    log.error("ALERT %s (%s)", text, redact(exc))
    try:
        alert(f"service-refused:{mode.value}:{iso_z(at)}", text, at)
    except Exception as alert_exc:  # telemetry never changes the refusal
        log.error("alert not recorded: %s", type(alert_exc).__name__)
    return EXIT_STOPPED


def _install_signals(stop: threading.Event) -> dict[int, Any]:
    """SIGTERM (launchd's stop) and SIGINT set ``stop``; returns the handlers to put back. Only the main thread can
    install them; elsewhere the default handling stays (a signal then ends the process, counted as a restart)."""
    if threading.current_thread() is not threading.main_thread():
        return {}
    previous: dict[int, Any] = {}
    for signum in (signal.SIGTERM, signal.SIGINT):
        previous[signum] = signal.signal(signum, lambda *_: stop.set())
    return previous
