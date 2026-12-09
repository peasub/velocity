"""The crash-loop stop: launchd restarts Velocity, and this record stops a loop of restarts (S18-P02; ARCHITECTURE §6.3).

launchd is the restarter (the job's ``KeepAlive``, with ``ThrottleInterval`` as the throttle between starts). It
restarts forever, so every start of the one entry point (``velocity.runtime.service``) passes this guard first, under
the runtime lock:

- **A restart** is a start whose previous run never recorded a clean stop (a crash, a failed start step, a signal).
  The first start after a clean stop, or ever, is not one. Restarts are counted across clean stops while they are
  inside the window (the stricter choice: stopping the service by hand between crashes does not reset the count);
  only the operator's ``clear`` resets it.
- **More than** ``max_restarts`` **restarts inside** ``restart_window_s`` and the guard stops the service: it writes
  ``stopped`` into the record, records one urgent alert, and the service exits 0, which launchd does not restart.
  Every later start is refused, with no new alert, until the operator clears the stop (``clear``). Fail closed: a
  crash loop never hammers the Gateway or the ledger, and resting stops at IBKR keep protecting open positions.
- **A record that cannot be read or written** refuses the start too, with an alert, and is never overwritten (the
  ``resources/`` store's latch): without it a loop could not be counted.

Built on ``resources/``'s ``ops.process_supervisor`` where it fits: its ``SupervisorPolicy`` validates the budget and
its give-up rule is kept (``max_restarts`` restarts inside the window are allowed; the next one gives up). Its process
management does not fit (ARCHITECTURE §6.3): its restart count lives in the memory of a parent that can itself die,
and its pidfile recovery signals processes by command-line marker, which Velocity never does.

The record is ``<runtime>/run/<mode>.restarts.json`` (``velocity.restarts.v1``; DATA_CONTRACTS §5), written atomically
with ``velocity_resources.persistence``. Times are UTC. It holds no secret; the operator's words for a clear pass
through ``velocity.reporting.redact``.

Operator tool (the operator runs ``clear``; an agent runs only ``status``)::

    python -m velocity.runtime.restarts --mode PAPER status
    python -m velocity.runtime.restarts --mode PAPER clear --words "read the log, fixed the cause"
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Mapping

from velocity.config.loader import Mode
from velocity.data.bars import as_utc
from velocity.engine.clock import utc_now
from velocity.reporting.redact import redact
from velocity.research.jsonl import iso_z
from velocity.runtime.layout import JOB_NAMES, RuntimeLayout
from velocity.runtime.lock import AlreadyRunning, RuntimeLock
from velocity_resources.ops import SupervisorPolicy
from velocity_resources.persistence import DurableJsonStore

log = logging.getLogger(__name__)

SCHEMA = "velocity.restarts.v1"
# PROPOSED (Kai, S18-P02; Juno checks): with launchd's 60-second throttle a loop that crashes at once stops in about
# five minutes; a crash every quarter hour stops within about 75 minutes; one crash a day never stops the service.
POLICY = SupervisorPolicy(restart_window_s=3600.0, max_restarts=5)
KEEP_CLEARS = 20  # the operator's clears kept in the record, newest last

Alert = Callable[[str, str, dt.datetime], None]  # (alert id, text, at)


class Verdict(str, Enum):
    FIRST_START = "FIRST_START"
    RESTART = "RESTART"
    STOPPED = "STOPPED"


@dataclass(frozen=True)
class Begin:
    verdict: Verdict
    restarts: int  # restarts inside the window, this one included
    reason: str = ""

    @property
    def may_start(self) -> bool:
        return self.verdict is not Verdict.STOPPED


def _time(text: str) -> dt.datetime:
    return as_utc(dt.datetime.fromisoformat(text), "record time")


def _validate(data: Mapping[str, Any]) -> None:
    """A record the guard can count from, or ValueError (the store then latches and the start is refused)."""
    if data.get("schema") != SCHEMA:
        raise ValueError(f"not a {SCHEMA} record")
    restarts = data.get("restarts")
    if not isinstance(restarts, list) or not all(isinstance(t, str) for t in restarts):
        raise ValueError("restarts must be a list of times")
    running = data.get("running_since")
    for t in restarts + ([running] if running is not None else []):
        _time(t)
    stopped = data.get("stopped")
    if stopped is not None and not (isinstance(stopped, dict) and isinstance(stopped.get("alert_id"), str)
                                    and isinstance(stopped.get("text"), str)):
        raise ValueError("stopped must name its alert")


class RestartGuard:
    """The crash-loop record of one mode's service. Call ``begin`` once per start, under the runtime lock, and
    ``end_clean`` after a clean stop."""

    def __init__(self, path: Path | str, mode: Mode | str, *, alert: Alert,
                 policy: SupervisorPolicy = POLICY) -> None:
        self.mode = Mode(mode)
        self.path = Path(path)
        self.policy = policy
        self._alert = alert
        self._store = DurableJsonStore(self.path, validator=_validate)

    def _fresh(self) -> dict[str, Any]:
        return {"schema": SCHEMA, "mode": self.mode.value, "running_since": None, "restarts": [], "stopped": None,
                "starts": 0, "last_clean_stop": None, "clears": []}

    def _warn(self, alert_id: str, text: str, at: dt.datetime, *, again: bool = False) -> None:
        """Log the alert and record it in the outbox. ``again``: an alert already raised (the outbox keeps one per
        id, so the operator is told once); the log then says the start was refused, not a new alert."""
        if again:
            log.error("refused: the %s service is stopped (alert %s raised at the stop)", self.mode.value, alert_id)
        else:
            log.error("ALERT %s: %s", alert_id, text)
        try:
            self._alert(alert_id, text, at)
        except Exception as exc:  # telemetry never changes what the guard decided (ARCHITECTURE §6)
            log.error("alert %s not recorded: %s", alert_id, redact(f"{type(exc).__name__}: {exc}"))

    def _refuse_unreadable(self, at: dt.datetime) -> Begin:
        why = redact(self._store.load_error)
        self._warn(f"restart-record:{self.mode.value}:{iso_z(at)}",
                   f"Velocity's {self.mode.value} service did not start: its restart record "
                   f"{self.path.name} cannot be read ({why}). It is kept as it is. Resting stops at IBKR keep "
                   "protecting open positions. The operator checks the file, then clears it with "
                   f"velocity.runtime.restarts --mode {self.mode.value} clear.", at)
        return Begin(Verdict.STOPPED, 0, f"restart record unreadable: {why}")

    def begin(self, now: dt.datetime) -> Begin:
        """Count this start. ``STOPPED`` means do not start: a crash loop, a stop not yet cleared, or a record that
        cannot be read or written."""
        now = as_utc(now, "now")
        data = self._store.load()
        if self._store.load_error:
            return self._refuse_unreadable(now)
        data = data if data is not None else self._fresh()
        stopped = data.get("stopped")
        if stopped:
            self._warn(stopped["alert_id"], stopped["text"], now, again=True)  # re-recorded if the first try failed
            return Begin(Verdict.STOPPED, len(data["restarts"]), "stopped after a crash loop; the operator clears it")
        window = dt.timedelta(seconds=self.policy.restart_window_s)
        restarts = [t for t in data["restarts"] if now - _time(t) <= window]
        is_restart = data.get("running_since") is not None
        if is_restart:
            if len(restarts) >= self.policy.max_restarts:
                minutes = round(self.policy.restart_window_s / 60)
                text = (f"Velocity's {self.mode.value} service stopped itself: it was restarted {len(restarts)} times "
                        f"within {minutes} minutes and failed again (a crash loop). It will not start until the "
                        "operator clears the stop. Resting stops at IBKR keep protecting open positions. Read "
                        f"~/velocity-runtime/logs for the cause, then run velocity.runtime.restarts --mode "
                        f"{self.mode.value} clear.")
                data["stopped"] = {"at": iso_z(now), "restarts": len(restarts), "window_minutes": minutes,
                                   "alert_id": f"service-stopped:{self.mode.value}:{iso_z(now)}", "text": text}
                data["restarts"] = restarts
                if not self._store.save(data):
                    log.error("the crash-loop stop could not be written (%s); this start is refused anyway",
                              self._store.write_error)
                self._warn(data["stopped"]["alert_id"], text, now)
                return Begin(Verdict.STOPPED, len(restarts), "crash loop")
            restarts.append(iso_z(now))
        data["restarts"] = restarts
        data["running_since"] = iso_z(now)
        data["starts"] = int(data.get("starts", 0)) + 1
        if not self._store.save(data):
            why = self._store.write_error
            self._warn(f"restart-record-write:{self.mode.value}:{iso_z(now)}",
                       f"Velocity's {self.mode.value} service did not start: its restart record could not be "
                       f"written ({why}), so a crash loop could not be counted. Check the disk.", now)
            return Begin(Verdict.STOPPED, len(restarts), f"restart record not written: {why}")
        return Begin(Verdict.RESTART if is_restart else Verdict.FIRST_START, len(restarts))

    def end_clean(self, now: dt.datetime) -> None:
        """Record a clean stop, so the next start is a first start. A record that cannot be read is left alone."""
        now = as_utc(now, "now")
        data = self._store.load()
        if self._store.load_error or data is None:
            return
        data["running_since"] = None
        data["last_clean_stop"] = iso_z(now)
        if not self._store.save(data):
            log.error("clean stop not recorded (%s): the next start counts as a restart", self._store.write_error)

    def status(self) -> dict[str, Any]:
        data = self._store.load()
        if self._store.load_error:
            return {"readable": False, "error": redact(self._store.load_error)}
        return {"readable": True, **(data if data is not None else self._fresh())}

    def clear(self, now: dt.datetime, words: str) -> None:
        """The operator's clear: ends a stop and forgets the counted restarts, recording the operator's words. An
        unreadable record is first renamed aside (kept as evidence, never deleted)."""
        now = as_utc(now, "now")
        words = " ".join(str(words).split())
        if not words:
            raise ValueError("a clear records the operator's own words: give --words")
        data = self._store.load()
        if self._store.load_error:
            kept = self._store.quarantine_unreadable(now=now)
            log.warning("unreadable restart record renamed aside to %s", kept)
            data = None
        data = data if data is not None else self._fresh()
        data["clears"] = (list(data.get("clears", [])) + [{"at": iso_z(now), "words": redact(words),
                                                            "ended": data.get("stopped")}])[-KEEP_CLEARS:]
        data["stopped"] = None
        data["restarts"] = []
        data["running_since"] = None
        if not self._store.save(data):
            raise OSError(f"the clear was NOT recorded: {self._store.write_error}")


def main(argv: list[str] | None = None, *, layout: RuntimeLayout | None = None,
         now: Callable[[], dt.datetime] = utc_now) -> int:
    """``status`` prints the record; ``clear`` ends a stop, only while the service is not running (it takes the
    runtime lock). Exit 0 done, 1 refused or not recorded."""
    parser = argparse.ArgumentParser(prog="python -m velocity.runtime.restarts", description=__doc__.splitlines()[0])
    parser.add_argument("--mode", required=True, choices=[m.value for m in Mode])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    clear = sub.add_parser("clear")
    clear.add_argument("--words", required=True, help="why the stop may end, in the operator's own words")
    args = parser.parse_args(argv)
    layout = layout or RuntimeLayout.default()
    guard = RestartGuard(layout.restart_record(args.mode), args.mode, alert=lambda *a: None)
    if args.command == "status":
        print(json.dumps(guard.status(), indent=2, sort_keys=True))
        return 0
    try:
        with RuntimeLock.acquire(layout.lock_path, now=now()):
            guard.clear(now(), args.words)
    except AlreadyRunning:
        print("refused: a Velocity process is running; a stop is cleared only while the service is stopped")
        return 1
    except (OSError, ValueError) as exc:
        print(f"NOT recorded: {redact(exc)}")
        return 1
    job = JOB_NAMES.get(Mode(args.mode))
    print(f"recorded: the {args.mode} service may start again"
          + (f"; start it with: launchctl kickstart gui/$(id -u)/com.velocity.{job}" if job else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
