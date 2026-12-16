"""The operator's messages on the wall clock: the health checks, the halt watch, the daily digest and the outbox's
sender (S18-P06; D19: "telegram works for me", operator, 2026-10-11; Juno's S12-P05 review P2-2 and P2-3, S12-P06
review P3-1; ARCHITECTURE §3.2, §6.4; docs/runbooks/OPERATOR_ALERTS.md). Kai's build; PROPOSED until Juno's check.

**Telemetry only** (ARCHITECTURE §1, §6). The monitor reads the halt book, the link state and the checks' sources, and
writes only the health file and the mode's alert outbox; no decision reads either. Every step is guarded: a source or a
notifier that fails is logged, its check reads ``UNKNOWN`` or its alerts stay pending, and nothing is raised to the
engine. Decision state stays on the event clock: the engine's ``RealClock`` is never moved or read here.

- **Where it runs:** in the PAPER (and later LIVE) service, on the engine loop's own thread, between the engine's events
  (``monitored``, which wraps the events the paper day of S17-P03 gives ``velocity.engine.runner.run``): after each
  event it records the halts and delivers the outbox (``after_event``), and while it waits for the next event it ticks
  every ``TICK`` (``wait``). One thread: the halt book and the outbox are never used from two at once.
- **The wall-clock watch** (``tick``): each pending result past its deadline (``HaltBook.overdue`` at the wall time,
  P2-2), each halt binding the decision session in progress (an operator's kill, S17-P03's account-wide
  ``STALE_INPUT`` trip and every other: P3-1), the weekly-login reminder and the Gateway-down alert of S13-P05
  (``velocity.reporting.login``), and the health checks (``velocity.reporting.health``). The ids and texts are the same
  ones risk records at its events (``velocity.risk.halts.halt_alert``, ``overdue_alert``), so the outbox tells the
  operator once, whoever records an alert first.
- **Against alarm fatigue:** one message per event, by its id (a check's event is named by the time it began, kept
  across restarts through the health file); a repeat only where ``RULES`` names a schedule (and ``UNPROTECTED`` every
  ``risk.unprotected_alert_minutes``, which risk's own alert ids carry); a check another module already tells about
  sends nothing of its own (``RULES[...].told_by``); everything else goes in one daily digest (``DIGEST_TIME``,
  Pacific). Every message says what happened and what to do; every text passes ``redact``.
- **Delivery** (``deliver``, P2-3): after each event and at each tick, ``velocity.reporting.alerts.deliver`` sends the
  pending alerts, urgent first. A failed send keeps them pending and is retried after ``RETRY_FIRST``, doubling to
  ``RETRY_MAX``; a notifier that raises anything is caught. An alert the outbox cannot record (a full disk) is sent
  straight through the notifier instead, once per process. DEV and BACKTEST never send: a replay has no notifier.
- **The watchdog** (``watchdog``): a process cannot report its own end, so a check from outside the service reads the
  health file; one that no tick has rewritten for ``HEALTH_STALE_AFTER`` is the ``PROCESS`` alert, urgent, once per
  outage. S18-P08 installs the job that runs it (``python -m velocity.reporting.monitor --mode PAPER watchdog``).

Nothing here connects to IBKR, places, changes or cancels an order, or lists or signals a process.
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Iterable, Iterator, Mapping, Protocol, Sequence
from zoneinfo import ZoneInfo

from velocity.broker.link import LinkStatus
from velocity.data.bars import as_utc
from velocity.data.calendar import MarketCalendar
from velocity.reporting import health as hc
from velocity.reporting.alerts import Alerts, Delivery, deliver as deliver_outbox, message
from velocity.reporting.health import Check, Health, Level, Name
from velocity.reporting.login import login_alerts
from velocity.reporting.notify import Notifier
from velocity.reporting.redact import redact
from velocity.risk.approval import MODES, SIM_MODES
from velocity.risk.halts import halt_alert, overdue_alert, state_alert

log = logging.getLogger(__name__)

UTC = dt.timezone.utc
TICK = dt.timedelta(seconds=60)  # PROPOSED: an overdue result is told within a minute of its deadline
RETRY_FIRST = dt.timedelta(seconds=60)  # PROPOSED: a failed send is tried again after this, doubling to RETRY_MAX
RETRY_MAX = dt.timedelta(minutes=15)
DIGEST_ZONE = ZoneInfo("America/Los_Angeles")  # the operator's time, as the weekly-login runbook's
DIGEST_TIME = dt.time(18, 45)  # after the housekeeping job's daily backup at 18:15 on the iMac's clock
DIGEST_CHARS = 100  # a check's detail in the digest is cut here; the details come last (``digest_text``)


@dataclass(frozen=True)
class Rule:
    """How a check's failure reaches the operator. ``message``: a FAIL sends one now (else only the health file and
    the digest, because ``told_by`` already tells). ``repeat``: the named schedule of reminders while it lasts, None
    for once per event."""

    message: bool
    urgent: bool
    repeat: dt.timedelta | None = None
    told_by: str = ""


# PROPOSED (Kai, S18-P06; Juno checks; S18-P09's drills try them). Only a full disk repeats: it stops the ledger and so
# every send, and its fix is the operator's alone
RULES: Mapping[Name, Rule] = MappingProxyType({
    Name.DISK: Rule(True, True, dt.timedelta(hours=6)),
    Name.PROCESS: Rule(True, True),  # from outside: the watchdog
    Name.GATEWAY: Rule(False, True, told_by="velocity.reporting.login: ibkr-gateway-down-<since>, once per outage "
                                            "(S13-P05)"),
    Name.DATA: Rule(False, False, told_by="the STALE_INPUT halt's alert halt:<id>, when S17-P03 trips it"),
    Name.CLOCK: Rule(True, True),
    Name.BACKUP: Rule(True, False),
    Name.DELIVERY: Rule(False, False, told_by="the channel itself cannot carry it: the log, the health file and the "
                                              "next digest"),
})
IN_PROCESS = (Name.DISK, Name.GATEWAY, Name.DATA, Name.CLOCK, Name.BACKUP, Name.DELIVERY)


def _utc(value: dt.datetime, what: str) -> dt.datetime:
    return as_utc(value, what).astimezone(UTC)


def _stamp(at: dt.datetime) -> str:
    return f"{_utc(at, 'at'):%Y%m%dT%H%M%SZ}"


def reminder(check: Check, now: dt.datetime) -> int:
    """How many of ``Rule.repeat``'s reminders of ``check``'s event are due at ``now`` (0: the first message)."""
    repeat = RULES[check.name].repeat
    if repeat is None or check.since is None:
        return 0
    return max(0, int((_utc(now, "now") - check.since) // repeat))


def event_id(check: Check, now: dt.datetime) -> str | None:
    """The alert id of ``check``'s current event at ``now``, or None when it sends nothing: one id per event (named by
    the time it began), and a new one each ``Rule.repeat`` while it lasts."""
    rule = RULES[check.name]
    if check.level is not Level.FAIL or not rule.message or check.since is None:
        return None
    base = f"health:{check.name.value.lower()}:{_stamp(check.since)}"
    n = reminder(check, now)
    return base if n == 0 else f"{base}:{n}"


def digest_due(now: dt.datetime) -> dt.date | None:
    """The Pacific date whose digest is due at ``now`` (from ``DIGEST_TIME`` to midnight), else None."""
    local = _utc(now, "now").astimezone(DIGEST_ZONE)
    return local.date() if local.time() >= DIGEST_TIME else None


@dataclass(frozen=True)
class Sources:
    """The readers a monitor polls, each given by the wiring (S17-P03 for PAPER, S18-P08 on the iMac); None: not wired
    in this process yet, so its check reads ``UNKNOWN``. None of them may change decision state."""

    free_bytes: Callable[[], int] | None = None
    link: Callable[[], LinkStatus | None] | None = None
    newest_session: Callable[[], dt.date | None] | None = None
    clock_offset: Callable[[], dt.timedelta | None] | None = None
    newest_backup: Callable[[dt.datetime], dt.datetime | None] | None = None


class HaltReader(Protocol):
    """What the monitor reads of a halt book (``velocity.risk.halts.HaltBook``): never a write of its own."""

    def state(self, session: dt.date) -> Any: ...

    def overdue(self, now: dt.datetime) -> tuple[Any, ...]: ...


@dataclass(frozen=True)
class Tick:
    """What one tick did: the checks it wrote, the alerts it recorded new, and the delivery (None when none ran)."""

    at: dt.datetime
    checks: tuple[Check, ...]
    recorded: tuple[str, ...]
    delivery: Delivery | None


@dataclass
class _Retry:
    at: dt.datetime | None = None
    wait: dt.timedelta = RETRY_FIRST

    def failed(self, now: dt.datetime) -> None:
        self.at = now + self.wait
        self.wait = min(self.wait * 2, RETRY_MAX)

    def ok(self) -> None:
        self.at, self.wait = None, RETRY_FIRST


class Monitor:
    """The wall-clock monitor of one mode's service (module doc). Build one per process; call ``after_event`` after
    each engine event and ``tick`` (or ``wait``) between them, from the engine loop's own thread."""

    def __init__(self, mode: str, *, alerts: Alerts | None, notifier: Notifier | None = None,
                 sources: Sources = Sources(), health_path: Path | str | None = None,
                 calendar: MarketCalendar | None = None, halts: HaltReader | None = None,
                 every: dt.timedelta = TICK) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}")
        if alerts is not None and alerts.mode != mode:
            raise ValueError("the monitor uses its own mode's outbox: a replay never writes the live one")
        if mode in SIM_MODES and notifier is not None:
            raise ValueError(f"{mode} never sends a message: a replay has no notifier (S12-P05)")
        if every <= dt.timedelta(0):
            raise ValueError("the tick is a positive time")
        self.mode = mode
        self._alerts = alerts
        self._notifier = notifier
        self._sources = sources
        self._path = Path(health_path) if health_path is not None else None
        self._calendar = calendar
        self._halts = halts
        self.every = every
        self._retry = _Retry()
        self._known: set[str] = set()  # ids recorded in the outbox, or found there
        self._direct: set[str] = set()  # ids the outbox could not take, sent straight to the operator
        self._unrecorded: set[str] = set()  # ids the outbox could not take, already logged
        self._before: dict[Name, Check] = self._previous()
        self._recovered: list[tuple[Name, dt.datetime]] = []
        self._said_no_notifier = False

    # ------------------------------------------------------------------ reading

    def _previous(self) -> dict[Name, Check]:
        """The last health file's checks, so an event that began before a restart keeps its id (told once)."""
        if self._path is None:
            return {}
        try:
            read = hc.read_health(self._path, dt.datetime.now(UTC))
        except Exception as exc:  # telemetry: a start never fails on it
            log.warning("health file not read at start: %s", type(exc).__name__)
            return {}
        if read.health is None or read.health.mode != self.mode:
            return {}
        return {c.name: c for c in read.health.checks}

    def _reading(self, name: Name, source: Callable[[], Any] | None, build: Callable[[Any], Check],
                 now: dt.datetime) -> Check:
        if source is None:
            return hc.unknown(name, "not wired in this process yet", now)
        try:
            return build(source())
        except Exception as exc:  # a reader that fails is a check not read, never a stopped monitor
            log.warning("health check %s not read: %s", name.value, redact(f"{type(exc).__name__}: {exc}"))
            return hc.unknown(name, f"its reader failed ({type(exc).__name__})", now)

    def checks(self, now: dt.datetime) -> tuple[Check, ...]:
        """Every in-process check at ``now``, each with its ``since`` carried from the last tick."""
        s, cal = self._sources, self._calendar
        try:
            expected = hc.expected_session(cal, now) if cal is not None else None
        except Exception as exc:  # a date the calendar cannot place: the DATA check is then not read
            log.warning("no expected session: %s", type(exc).__name__)
            expected = None
        if self._alerts is None:
            outbox = hc.unknown(Name.DELIVERY, "this process has no alert outbox", now)
        else:
            try:
                outbox = hc.delivery([(a.urgent, a.created_at) for a in self._alerts.pending()], at=now)
            except Exception as exc:
                log.warning("alert outbox not read: %s", type(exc).__name__)
                outbox = hc.unknown(Name.DELIVERY, f"the alert outbox could not be read ({type(exc).__name__})", now)
        found = (
            self._reading(Name.DISK, s.free_bytes, lambda v: hc.disk(v, at=now), now),
            self._reading(Name.GATEWAY, s.link, lambda v: hc.gateway(v, at=now), now),
            self._reading(Name.DATA, s.newest_session,
                          lambda v: hc.data(v, expected, at=now, calendar=cal), now),
            self._reading(Name.CLOCK, s.clock_offset, lambda v: hc.clock(v, at=now), now),
            self._reading(Name.BACKUP, None if s.newest_backup is None else (lambda: s.newest_backup(now)),
                          lambda v: hc.backup(v, at=now), now),
            outbox,
        )
        return hc.carry(found, self._before)

    # ------------------------------------------------------------------ recording

    def _record(self, alert_id: str, text: str, urgent: bool, now: dt.datetime) -> bool:
        """Record one alert in the outbox, once by its id; True when it was new. One the outbox cannot take (a full
        disk) goes straight to the operator, once per process. Never raises."""
        if alert_id in self._known or alert_id in self._direct:
            return False
        text = redact(text)
        if self._alerts is None:
            log.warning("ALERT %s: %s", alert_id, text)  # DEV and BACKTEST without an outbox: the log only
            self._known.add(alert_id)
            return False
        new = self._alerts.add(alert_id, text, urgent=urgent, at=now)  # never raises; logs its own failure
        if new:
            log.warning("ALERT %s: %s", alert_id, text)
            self._known.add(alert_id)
            return True
        try:
            present = any(a.alert_id == alert_id for a in self._alerts.all())
        except Exception:
            present = False
        if present:
            self._known.add(alert_id)
        else:
            self._send_direct(alert_id, text, urgent, now)
        return False

    def _send_direct(self, alert_id: str, text: str, urgent: bool, now: dt.datetime) -> None:
        if alert_id not in self._unrecorded:  # logged once; the send is tried at every tick until it goes
            self._unrecorded.add(alert_id)
            log.error("ALERT %s (the outbox could not record it): %s", alert_id, text)
        if self._notifier is None or self.mode in SIM_MODES:
            return
        try:
            self._notifier.send(redact(message([_Shown(text, urgent, now)], self.mode)))
        except Exception as exc:  # the next tick tries again
            log.error("alert %s not sent either: %s", alert_id, redact(f"{type(exc).__name__}: {exc}"))
            return
        self._direct.add(alert_id)

    def _health_alerts(self, checks: Iterable[Check], now: dt.datetime) -> list[str]:
        out = []
        for c in checks:
            alert_id = event_id(c, now)
            if alert_id is None:
                continue
            text = ("Still so: " if reminder(c, now) else "") + c.detail
            if self._record(alert_id, text, RULES[c.name].urgent, now):
                out.append(alert_id)
        return out

    def _halt_alerts(self, now: dt.datetime) -> list[str]:
        """Every halt binding the decision session in progress at the wall time, the halt state's problem and each
        pending result past its deadline: risk's own ids and texts (P2-2, P3-1)."""
        if self._halts is None or self._calendar is None:
            return []
        out = []
        try:
            state = self._halts.state(self._calendar.last_closed_session(now))
            found = ([state_alert(state)] if getattr(state, "problem", None) else []) + \
                [halt_alert(h) for h in state.halts] + [overdue_alert(p, now) for p in self._halts.overdue(now)]
        except Exception as exc:
            log.warning("halt watch not read: %s", redact(f"{type(exc).__name__}: {exc}"))
            return []
        for alert_id, text, urgent in found:
            if self._record(alert_id, text, urgent, now):
                out.append(alert_id)
        return out

    def _login_alerts(self, now: dt.datetime) -> list[str]:
        """S13-P05's weekly-login reminder and Gateway-down alert, on the wall clock (recorded here, delivered below)."""
        if self._alerts is None or self._sources.link is None or self.mode in SIM_MODES:
            return []
        try:
            status = self._sources.link()
            return login_alerts(status, now, self._alerts) if status is not None else []
        except Exception as exc:
            log.warning("login alerts not checked: %s", type(exc).__name__)
            return []

    def _digest(self, checks: Sequence[Check], now: dt.datetime) -> list[str]:
        day = digest_due(now)
        if day is None:
            return []
        alert_id = f"health-digest-{day.isoformat()}"
        if alert_id in self._known:
            return []
        recent = None
        if self._alerts is not None:
            try:
                recent = [a for a in self._alerts.all() if now - a.created_at <= dt.timedelta(days=1)
                          and not a.alert_id.startswith("health-digest-")]
            except Exception:
                recent = None
        text = digest_text(self.mode, day, checks, self._recovered, recent)
        new = self._record(alert_id, text, False, now)
        if alert_id in self._known or alert_id in self._direct:
            self._recovered = []
        return [alert_id] if new else []

    # ------------------------------------------------------------------ the loop's entry points

    def tick(self, now: dt.datetime) -> Tick:
        """One pass: the checks and the health file, the health, halt and login alerts, the digest when due, then
        the delivery when its retry time has come. Never raises."""
        now = _utc(now, "now")
        recorded: list[str] = []
        try:
            checks = self.checks(now)
        except Exception as exc:  # cannot happen through the guarded readers; kept so a tick never raises
            log.error("health checks failed: %s", type(exc).__name__)
            checks = ()
        self._note_recoveries(checks)
        self._write(checks, now)
        for step in (lambda: self._health_alerts(checks, now), lambda: self._halt_alerts(now),
                     lambda: self._login_alerts(now), lambda: self._digest(checks, now)):
            try:
                recorded += step()
            except Exception as exc:
                log.error("monitor step failed: %s", redact(f"{type(exc).__name__}: {exc}"))
        return Tick(now, checks, tuple(recorded), self.deliver(now))

    def after_event(self, now: dt.datetime) -> Tick:
        """After an engine event: the halts it set (and the halt watch's others) are recorded and the outbox is
        delivered at once, whatever the retry wait (P2-3). Never raises."""
        now = _utc(now, "now")
        recorded: list[str] = []
        try:
            recorded = self._halt_alerts(now)
        except Exception as exc:
            log.error("halt watch failed: %s", type(exc).__name__)
        return Tick(now, (), tuple(recorded), self.deliver(now, force=True))

    def deliver(self, now: dt.datetime, *, force: bool = False) -> Delivery | None:
        """Send the outbox's pending alerts (``velocity.reporting.alerts.deliver``), unless a failed send's retry time
        has not come (``force`` skips the wait). None when nothing was tried: DEV and BACKTEST, no outbox, no notifier,
        or the wait. Never raises: a failure keeps the alerts pending."""
        now = _utc(now, "now")
        if self._alerts is None or self.mode in SIM_MODES:
            return None
        if self._notifier is None:
            if not self._said_no_notifier:
                log.error("no notifier (the Telegram items are not in the Keychain): alerts stay in the outbox")
                self._said_no_notifier = True
            return None
        if not force and self._retry.at is not None and now < self._retry.at:
            return None
        try:
            done = deliver_outbox(self._alerts, self._notifier, at=now)
        except Exception as exc:  # a notifier that breaks its contract, or an outbox that cannot be read
            done = Delivery((), (), redact(f"{type(exc).__name__}: {exc}"))
        if done.error:
            self._retry.failed(now)
            log.warning("alerts not delivered (tried again after %s): %s", self._retry.at, redact(done.error))
        else:
            self._retry.ok()
        return done

    def wait(self, until: dt.datetime, *, stop: threading.Event, wall: Callable[[], dt.datetime],
             sleep: Callable[[float], Any] | None = None) -> bool:
        """Tick every ``every`` until the wall time reaches ``until``; False as soon as ``stop`` is set (SIGTERM).
        ``sleep`` waits a number of seconds (by default ``stop.wait``, so a stop ends the wait at once)."""
        until = _utc(until, "until")
        pause = sleep if sleep is not None else stop.wait
        while not stop.is_set():
            now = _utc(wall(), "the wall time")
            if now >= until:
                return True
            self.tick(now)
            pause(max(0.0, min(self.every, until - now).total_seconds()))
        return False

    # ------------------------------------------------------------------ the health file

    def _note_recoveries(self, checks: Sequence[Check]) -> None:
        if not checks:  # a tick that read nothing keeps every event's start, so no event is told twice
            return
        for c in checks:
            prev = self._before.get(c.name)
            if prev is not None and prev.level is Level.FAIL and c.level is not Level.FAIL:
                self._recovered.append((c.name, c.read_at))
        self._before = {c.name: c for c in checks}

    def _write(self, checks: tuple[Check, ...], now: dt.datetime) -> None:
        if self._path is None:
            return
        try:
            hc.write_health(self._path, Health(self.mode, now, checks))
        except Exception as exc:  # a full disk, say: logged; the dashboard then reads the file as stale
            log.error("health file not written: %s", redact(f"{type(exc).__name__}: {exc}"))


@dataclass(frozen=True)
class _Shown:
    """An alert as ``alerts.message`` prints it, for a direct send."""

    text: str
    urgent: bool
    created_at: dt.datetime


def digest_text(mode: str, day: dt.date, checks: Sequence[Check], recovered: Sequence[tuple[Name, dt.datetime]],
                recent: Sequence[Any] | None) -> str:
    """The daily digest: what needs a look (FAIL, WARN, then not read), what is fine, what came back, the day's alerts,
    and last each check's detail, so the outbox's cut (``alerts.TEXT_CHARS``) only shortens the details."""
    order = (Level.FAIL, Level.WARN, Level.UNKNOWN)
    look = sorted((c for c in checks if c.level in order), key=lambda c: order.index(c.level))
    fine = [c.name.value for c in checks if c.level is Level.OK]
    parts = [f"Daily health of Velocity ({mode}), {day.isoformat()}:"]
    if not look:
        parts.append("every check is fine; nothing to do.")
    else:
        parts.append(f"{len(look)} need a look: " + ", ".join(f"{c.name.value} ({c.level.value})" for c in look) + ".")
    if fine:
        parts.append(f"Fine: {', '.join(fine)}.")
    if recovered:
        parts.append("Back to normal: " + ", ".join(f"{n.value} at {t:%H:%M} UTC" for n, t in recovered) + ".")
    if recent is not None:
        urgent = sum(1 for a in recent if a.urgent)
        parts.append(f"Alerts in the last 24 hours: {len(recent)} ({urgent} urgent).")
    parts += [f"{c.name.value}: {c.detail[:DIGEST_CHARS]}" for c in look]
    return " ".join(parts)


def monitored(events: Iterable[Any], monitor: Monitor, *, stop: threading.Event, wall: Callable[[], dt.datetime],
              sleep: Callable[[float], Any] | None = None) -> Iterator[Any]:
    """The engine's events, with the monitor around them (P2-2, P2-3): before each event, the alerts of the event
    before it are delivered (``after_event``), and the wait until the event's time is spent ticking (``wait``). The
    runner asks for the next event only after it has finished one, so "before the next" is "after the last". Ends
    early, yielding nothing more, when ``stop`` is set. S17-P03's paper day gives ``run`` this in place of its events;
    ``velocity.engine.runner`` itself is unchanged (one engine, ADR-006)."""
    for event in events:
        monitor.after_event(wall())
        if not monitor.wait(event.at, stop=stop, wall=wall, sleep=sleep):
            return
        yield event
    monitor.after_event(wall())


# --------------------------------------------------------------------------- the watchdog (from outside the service)

def watchdog(mode: str, health_path: Path | str, alerts: Alerts, notifier: Notifier | None,
             now: dt.datetime) -> str | None:
    """From outside the service: when its health file is stale or missing, record the urgent ``PROCESS`` alert, once
    per outage (its id is the time of the last health the file shows), and deliver the outbox. Returns the alert id
    when the service is not alive, else None. Never raises."""
    now = _utc(now, "now")
    try:
        read = hc.read_health(health_path, now)
    except Exception as exc:
        read = hc.HealthRead(None, True, f"the health file cannot be read ({type(exc).__name__})")
    if read.alive:
        return None
    last = read.health.written_at if read.health is not None else None
    alert_id = f"health:process:{_stamp(last) if last is not None else 'never'}"
    since = f"since {last:%Y-%m-%d %H:%M} UTC" if last is not None else "(it has never written its health file)"
    text = (f"Velocity's {mode} service is not running {since}: nothing is decided or sent; resting stops stay at "
            "IBKR. Check it on the iMac (launchctl print gui/$(id -u)/com.velocity.paper) and its log "
            "~/velocity-runtime/logs/paper.log; a crash-loop stop needs your clear "
            "(python -m velocity.runtime.restarts --mode PAPER status).")
    alerts.add(alert_id, redact(text), urgent=True, at=now)
    if notifier is not None and mode not in SIM_MODES:
        try:
            deliver_outbox(alerts, notifier, at=now)
        except Exception as exc:
            log.error("watchdog alert not delivered: %s", type(exc).__name__)
    return alert_id


def main(argv: Sequence[str] | None = None, *, home: Path | None = None,
         notifier_from: Callable[[], Notifier | None] | None = None) -> int:
    """``status`` prints the health file (read-only: an agent may run it); ``watchdog`` is the job S18-P08 installs."""
    from velocity.runtime.layout import ALERT_FOLDER, OUTBOX_MODES, RuntimeLayout, outbox_path
    parser = argparse.ArgumentParser(prog="python -m velocity.reporting.monitor")
    parser.add_argument("--mode", required=True, choices=["PAPER", "BACKTEST"])
    parser.add_argument("command", choices=["status", "watchdog"])
    args = parser.parse_args(argv)
    layout = RuntimeLayout(home / "velocity-runtime") if home is not None else RuntimeLayout.default()
    path = layout.health_path(args.mode)
    now = dt.datetime.now(UTC)
    if args.command == "status":
        read = hc.read_health(path, now)
        print(f"{args.mode}: {'alive' if read.alive else 'NOT ALIVE'}" + (f" ({read.problem})" if read.problem else ""))
        for c in read.health.checks if read.health is not None else ():
            print(f"  {c.name.value:9} {c.level.value:8} {c.detail}")
        return 0 if read.alive else 1
    from velocity.config.loader import Mode
    if Mode(args.mode) not in OUTBOX_MODES:
        print("the watchdog runs for a mode with an outbox (PAPER)", file=sys.stderr)
        return 2
    folder = (home / "velocity-data" / "alerts") if home is not None else ALERT_FOLDER
    out = outbox_path(args.mode, folder)
    out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if notifier_from is None:
        from velocity.reporting.notify import TelegramNotifier
        notifier_from = TelegramNotifier.from_keychain
    try:
        notifier = notifier_from()
    except Exception as exc:
        log.error("no notifier: %s", type(exc).__name__)
        notifier = None
    found = watchdog(args.mode, path, Alerts(args.mode, out), notifier, now)
    print(f"{args.mode}: {'NOT ALIVE, alert ' + found if found else 'alive'}")
    return 1 if found else 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    raise SystemExit(main())
