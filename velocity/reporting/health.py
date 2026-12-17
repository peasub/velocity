"""Velocity's health checks and the health file (S18-P06; ARCHITECTURE §6.4; D19). Kai's build; PROPOSED until Juno's
check.

**Telemetry only** (ARCHITECTURE §1, §6): a check reads, and no decision reads its answer. The guards that stop a send
are elsewhere and do not wait for a check: a ledger that cannot write blocks its own send (§5.1 rule 1, the
write-ahead intent: ``velocity.ledger.log.AppendLog`` breaks on a failed write and refuses every later append), the
link state blocks every send while the Gateway is not linked (``velocity.broker.link``), and stale bars and research
are risk's vetoes (§3.2). A check tells the operator, through ``velocity.reporting.monitor``, before it comes to that.

**The checks** (``Check``), each a pure function of what was read. A source that was not read gives ``UNKNOWN`` with
the reason, never ``OK`` by default (research 12 §6 rule 3, which the hero bar of S15-P02 follows too):

- ``DISK``: the free space on the ledger's volume (``read_free_bytes``);
- ``PROCESS``: whether the service and its loop are alive. A process cannot report its own end, and the monitor runs
  on the engine loop's own thread, so this one is read from outside: a health file not rewritten for
  ``HEALTH_STALE_AFTER`` (``read_health``; the watchdog, ``velocity.reporting.monitor.watchdog``). It is not a row of
  the file;
- ``GATEWAY``: the link state (``velocity.broker.link.LinkStatus``);
- ``DATA``: the newest session the data refresh stored against the session that should be in by now
  (``expected_session``);
- ``CLOCK``: the wall clock's offset from a reference time (``offset``), read by the wiring;
- ``BACKUP``: the age of the newest complete backup set (``velocity.runtime.backup.status``; ``read_newest_backup``);
- ``DELIVERY``: how long the oldest undelivered alert has waited in the mode's outbox (ARCHITECTURE §2: a failed
  Gateway-down alert is itself a health state).

**The health file** (``velocity.health.v1``, DATA_CONTRACTS §5): one atomic, fsynced JSON document per service mode at
``<runtime>/run/<mode>.health.json`` (``velocity.runtime.layout.RuntimeLayout.health_path``), rewritten at every tick:
the mode, ``written_at`` and each check with its level, its plain-words detail (through ``redact``), when it was read
and since when it has held its level, and on a check not read (``UNKNOWN``) the start of the failure it interrupts
(``failing_since``). The dashboard's hero bar reads it (S15-P02). It holds no secret and no account id, and is not
backed up.

The thresholds below are PROPOSED (Kai, S18-P06; Juno checks; S18-P09's drills try them on the iMac), not knobs yet:
like ``velocity.runtime.backup.MIN_FREE_BYTES`` they only time what the operator is told.
"""

from __future__ import annotations

import datetime as dt
import shutil
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Mapping

from velocity.broker.link import LinkState, LinkStatus
from velocity.data.bars import as_utc
from velocity.data.calendar import MarketCalendar
from velocity.reporting.redact import redact
from velocity.research.jsonl import iso_z
from velocity_resources.persistence import read_json_strict, write_json

SCHEMA = "velocity.health.v1"
UTC = dt.timezone.utc
GIB = 1024 ** 3

# PROPOSED thresholds (module doc). The backup refuses below 5 GiB free (velocity.runtime.backup.MIN_FREE_BYTES), so the
# warning comes first; below 2 GiB a day's logs, ledger and refresh could fill the disk, and the ledger then stops sends
DISK_WARN_BYTES = 10 * GIB
DISK_FAIL_BYTES = 2 * GIB
HEALTH_STALE_AFTER = dt.timedelta(minutes=5)  # a health file older than this: the service or its loop is not alive
DATA_READY_AFTER = dt.timedelta(hours=3)  # a session's bars are expected this long after its close (S17-P02 decides)
CLOCK_WARN = dt.timedelta(seconds=2)
CLOCK_FAIL = dt.timedelta(seconds=30)  # IBKR's phone approval and the Gateway's login fail far before a minute is off
BACKUP_MAX_AGE = dt.timedelta(hours=36)  # the daily set at 18:15, with a missed day's slack
DELIVERY_STALE_AFTER = dt.timedelta(minutes=15)


class Level(str, Enum):
    OK = "OK"
    WARN = "WARN"  # worth a line in the daily digest; nothing to do now
    FAIL = "FAIL"  # needs the operator (``velocity.reporting.monitor.RULES`` says whether a message goes now)
    UNKNOWN = "UNKNOWN"  # its source was not read: never shown as fine


ORDER = (Level.OK, Level.UNKNOWN, Level.WARN, Level.FAIL)  # worst last


class Name(str, Enum):
    DISK = "DISK"
    PROCESS = "PROCESS"
    GATEWAY = "GATEWAY"
    DATA = "DATA"
    CLOCK = "CLOCK"
    BACKUP = "BACKUP"
    DELIVERY = "DELIVERY"


@dataclass(frozen=True)
class Check:
    """One check's answer at ``read_at`` (UTC). ``since``: when the check came to this level (kept across ticks and
    restarts by the monitor), None until the monitor sets it. ``failing_since``: on an ``UNKNOWN`` check only, the
    start of the FAIL its reader last saw, so a FAIL, a missed reading, a restart and the same FAIL stay one event
    (Juno's S18-P06 review P3-1). ``detail`` is plain words for the operator."""

    name: Name
    level: Level
    detail: str
    read_at: dt.datetime
    since: dt.datetime | None = None
    failing_since: dt.datetime | None = None

    def __post_init__(self) -> None:
        if type(self.name) is not Name or type(self.level) is not Level:
            raise ValueError("a check has a Name and a Level")
        if self.failing_since is not None and self.level is not Level.UNKNOWN:
            raise ValueError("only an UNKNOWN check keeps the start of the FAIL before it")
        object.__setattr__(self, "read_at", _utc(self.read_at, "read_at"))
        if self.since is not None:
            object.__setattr__(self, "since", _utc(self.since, "since"))
        if self.failing_since is not None:
            object.__setattr__(self, "failing_since", _utc(self.failing_since, "failing_since"))
        object.__setattr__(self, "detail", redact(" ".join(str(self.detail).split())))

    def record(self) -> dict[str, Any]:
        out = {"name": self.name.value, "level": self.level.value, "detail": self.detail,
               "read_at": iso_z(self.read_at), "since": iso_z(self.since) if self.since is not None else None}
        if self.failing_since is not None:
            out["failing_since"] = iso_z(self.failing_since)
        return out

    @classmethod
    def from_record(cls, rec: Mapping[str, Any]) -> "Check":
        if not isinstance(rec, Mapping):
            raise ValueError("each check in the health file is an object")
        since, failing = rec.get("since"), rec.get("failing_since")
        return cls(Name(rec["name"]), Level(rec["level"]), str(rec["detail"]), _time(rec["read_at"]),
                   _time(since) if since is not None else None, _time(failing) if failing is not None else None)


def _utc(value: dt.datetime, what: str) -> dt.datetime:
    return as_utc(value, what).astimezone(UTC)


def _time(text: Any) -> dt.datetime:
    if not isinstance(text, str):
        raise ValueError("a time in the health file is text")
    return _utc(dt.datetime.fromisoformat(text), "time")


def unknown(name: Name, why: str, at: dt.datetime) -> Check:
    """A check whose source was not read (not built yet, or it raised): never OK by default."""
    return Check(name, Level.UNKNOWN, f"not read: {why}", at)


def _size(n: int) -> str:
    return f"{n / GIB:.1f} GB"


def _span(delta: dt.timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    if minutes < 120:
        return f"{minutes} minutes"
    hours = minutes // 60
    return f"{hours} hours" if hours < 72 else f"{hours // 24} days"


# --------------------------------------------------------------------------- the checks (pure)

def disk(free_bytes: int | None, *, at: dt.datetime) -> Check:
    """Free space on the ledger's volume. FAIL below ``DISK_FAIL_BYTES``: a full disk stops the ledger, and with it
    every send (ARCHITECTURE §5.1 rule 1), and the outbox too."""
    if free_bytes is None:
        return unknown(Name.DISK, "no reading of the free space", at)
    if type(free_bytes) is not int or free_bytes < 0:
        return unknown(Name.DISK, f"the free space read {free_bytes!r}, not a count of bytes", at)
    if free_bytes < DISK_FAIL_BYTES:
        return Check(Name.DISK, Level.FAIL, f"only {_size(free_bytes)} free on the iMac's disk: when it is full the "
                     "ledger cannot write, and Velocity then sends nothing: no protective stop or exit can be sent or "
                     "changed, so check your positions' stops in TWS. Free space on the iMac now (old logs, "
                     "downloads, old backup sets on another drive).", at)
    if free_bytes < DISK_WARN_BYTES:
        return Check(Name.DISK, Level.WARN, f"{_size(free_bytes)} free on the iMac's disk; the daily backup stops "
                     "below 5 GB. Free some space this week.", at)
    return Check(Name.DISK, Level.OK, f"{_size(free_bytes)} free", at)


GATEWAY_FAIL = {LinkState.DOWN: "is down or logged out", LinkState.LINK_LOST: "has lost its link to IBKR (1100)",
                LinkState.RESTART_NEEDED: "lost its session data (1101) and has not reconnected"}


def gateway(status: LinkStatus | None, *, at: dt.datetime) -> Check:
    """The Gateway link (``velocity.broker.link``). FAIL while it is not readable; the operator's message for it is
    S13-P05's Gateway-down alert (``velocity.reporting.login``), so this check never sends a second one."""
    if status is None:
        return unknown(Name.GATEWAY, "no Gateway connection in this process", at)
    if status.state is LinkState.CONNECTED:
        return Check(Name.GATEWAY, Level.OK, "linked; orders may be sent", at)
    if status.state is LinkState.AWAITING_READ:
        return Check(Name.GATEWAY, Level.WARN, "reconnected; nothing is sent until IBKR's open orders are read again",
                     at)
    since = status.down_since or status.since
    return Check(Name.GATEWAY, Level.FAIL, f"IB Gateway {GATEWAY_FAIL.get(status.state, 'is not linked')} since "
                 f"{_utc(since, 'since'):%Y-%m-%d %H:%M} UTC: nothing is sent; resting stops stay at IBKR. "
                 "See docs/runbooks/IBKR_WEEKLY_LOGIN.md.", at)


def expected_session(calendar: MarketCalendar, now: dt.datetime, ready_after: dt.timedelta = DATA_READY_AFTER
                     ) -> dt.date:
    """The newest session whose bars should be in the store at ``now``: its close at least ``ready_after`` ago."""
    return calendar.last_closed_session(_utc(now, "now") - ready_after)


def data(newest: dt.date | None, expected: dt.date | None, *, at: dt.datetime,
         calendar: MarketCalendar | None = None) -> Check:
    """The newest session the data refresh stored, against ``expected`` (``expected_session``). Stale data already
    stops entries through risk's vetoes (§3.2); the account-wide message is the ``STALE_INPUT`` halt's, which S17-P03
    trips when the refresh fails or is late, so this check sends none of its own."""
    if expected is None:
        return unknown(Name.DATA, "no session to expect (no calendar given)", at)
    if newest is None:
        return unknown(Name.DATA, "the newest stored session was not read", at)
    if newest >= expected:
        return Check(Name.DATA, Level.OK, f"bars to {newest.isoformat()}", at)
    behind = len(calendar.sessions(newest + dt.timedelta(days=1), expected)) if calendar is not None else None
    count = f"{behind} session{'s' if behind != 1 else ''}" if behind is not None else "at least one session"
    return Check(Name.DATA, Level.FAIL, f"the newest bars are for {newest.isoformat()}, {count} behind "
                 f"{expected.isoformat()}: no new buys on stale data. Check the data refresh's log on the iMac.", at)


def offset(reference: dt.datetime, before: dt.datetime, after: dt.datetime) -> dt.timedelta:
    """The wall clock's offset from a reference time read between the wall times ``before`` and ``after`` (positive:
    the wall clock is ahead). The midpoint halves the read's own delay."""
    before, after = _utc(before, "before"), _utc(after, "after")
    return before + (after - before) / 2 - _utc(reference, "reference")


def clock(skew: dt.timedelta | None, *, at: dt.datetime) -> Check:
    """The wall clock against a reference (``offset``); its source is the wiring's (module doc)."""
    if skew is None:
        return unknown(Name.CLOCK, "no reference time was read", at)
    off = abs(skew)
    said = f"the iMac's clock is {off.total_seconds():.1f} seconds {'ahead' if skew > dt.timedelta(0) else 'behind'}"
    if off >= CLOCK_FAIL:
        return Check(Name.CLOCK, Level.FAIL, f"{said}: IBKR's login and Velocity's event times need it right. Turn on "
                     "'Set time and date automatically' in the iMac's settings.", at)
    if off >= CLOCK_WARN:
        return Check(Name.CLOCK, Level.WARN, f"{said}; check that the iMac sets its time automatically.", at)
    return Check(Name.CLOCK, Level.OK, said, at)


def backup(newest_complete: dt.datetime | None, *, at: dt.datetime) -> Check:
    """The age of the newest complete backup set (None: there is none). A folder that cannot be read is a reader
    that failed, so the monitor reads the check as ``UNKNOWN``."""
    if newest_complete is None:
        return Check(Name.BACKUP, Level.FAIL, "there is no complete backup set: the daily backup has not run or has "
                     "failed. Look at ~/velocity-runtime/logs/housekeeping.log "
                     "(docs/runbooks/BACKUP_AND_RESTORE.md).", at)
    age = _utc(at, "at") - _utc(newest_complete, "newest_complete")
    if age > BACKUP_MAX_AGE:
        return Check(Name.BACKUP, Level.FAIL, f"the newest complete backup is {_span(age)} old: the daily backup "
                     "missed a day. Look at ~/velocity-runtime/logs/housekeeping.log "
                     "(docs/runbooks/BACKUP_AND_RESTORE.md).", at)
    return Check(Name.BACKUP, Level.OK, f"newest complete set {_span(age)} old", at)


def delivery(waiting: Iterable[tuple[bool, dt.datetime]] | None, *, at: dt.datetime) -> Check:
    """The outbox's undelivered alerts as (urgent, created_at). FAIL when an urgent one has waited longer than
    ``DELIVERY_STALE_AFTER``: the operator has not been told (ARCHITECTURE §2, the reporting row)."""
    if waiting is None:
        return unknown(Name.DELIVERY, "this mode has no alert outbox", at)
    now = _utc(at, "at")
    late = [(urgent, now - _utc(made, "created_at")) for urgent, made in waiting]
    late = [(urgent, age) for urgent, age in late if age > DELIVERY_STALE_AFTER]
    if any(urgent for urgent, _ in late):
        return Check(Name.DELIVERY, Level.FAIL, f"{sum(1 for u, _ in late if u)} urgent alerts have waited more than "
                     f"{_span(DELIVERY_STALE_AFTER)} for Telegram: check the iMac's network and the Telegram items in "
                     "the Keychain.", at)
    if late:
        return Check(Name.DELIVERY, Level.WARN, f"{len(late)} alerts have waited more than "
                     f"{_span(DELIVERY_STALE_AFTER)} for Telegram", at)
    return Check(Name.DELIVERY, Level.OK, "every alert is delivered or on its way", at)


# --------------------------------------------------------------------------- readers (I/O; the monitor guards them)

def read_free_bytes(path: Path | str) -> int:
    """Free bytes on the volume holding ``path`` (its nearest existing folder)."""
    p = Path(path).expanduser()
    while not p.exists() and p != p.parent:
        p = p.parent
    return int(shutil.disk_usage(p).free)


def read_newest_backup(destination: Path | str, now: dt.datetime) -> dt.datetime | None:
    """The time of the newest complete backup set in ``destination`` (``velocity.runtime.backup.status``), or None."""
    from velocity.runtime.backup import status  # read-only: lists the sets and reads their manifests
    name = status(destination, now)["newest_complete"]
    return None if name is None else dt.datetime.strptime(name, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)


# --------------------------------------------------------------------------- the health file

@dataclass(frozen=True)
class Health:
    """One tick's checks, as the health file keeps them."""

    mode: str
    written_at: dt.datetime
    checks: tuple[Check, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "written_at", _utc(self.written_at, "written_at"))

    @property
    def level(self) -> Level:
        """The worst level of any check (UNKNOWN counts worse than OK, never as fine)."""
        return max((c.level for c in self.checks), key=ORDER.index, default=Level.UNKNOWN)

    def check(self, name: Name) -> Check | None:
        return next((c for c in self.checks if c.name is name), None)

    def record(self) -> dict[str, Any]:
        return {"schema": SCHEMA, "mode": self.mode, "written_at": iso_z(self.written_at), "level": self.level.value,
                "checks": [c.record() for c in self.checks]}

    @classmethod
    def from_record(cls, rec: Mapping[str, Any]) -> "Health":
        if rec.get("schema") != SCHEMA:
            raise ValueError(f"not a {SCHEMA} document")
        checks = rec.get("checks")
        if not isinstance(checks, list):
            raise ValueError("checks must be a list")
        return cls(str(rec["mode"]), _time(rec["written_at"]), tuple(Check.from_record(c) for c in checks))


def write_health(path: Path | str, health: Health) -> None:
    """Write the health file atomically (temp file, fsync, rename, folder fsync). Raises on failure: the monitor logs
    it and goes on (telemetry)."""
    write_json(Path(path), health.record())


NO_HEALTH_FILE = "no health file: the service has not run its monitor"  # ``HealthRead.problem`` when none exists


@dataclass(frozen=True)
class HealthRead:
    """What a reader of the health file knows: the health, whether it is stale (the service or its loop is not alive:
    nothing has rewritten it for ``HEALTH_STALE_AFTER``), and why it could not be read. Never a default."""

    health: Health | None
    stale: bool
    problem: str | None

    @property
    def alive(self) -> bool:
        return self.health is not None and not self.stale


def read_health(path: Path | str, now: dt.datetime) -> HealthRead:
    """Read the health file for a dashboard or a check from outside the service (S15-P02's hero bar). Never raises on
    the file's content. A file dated more than ``CLOCK_FAIL`` ahead of ``now`` is not alive either: the clock that
    wrote it ran ahead and was set right, or something else wrote it, and a service that runs would have rewritten
    it since (Juno's S18-P06 review P3-2)."""
    now = _utc(now, "now")
    try:
        health = Health.from_record(read_json_strict(Path(path)))
    except FileNotFoundError:
        return HealthRead(None, True, NO_HEALTH_FILE)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        return HealthRead(None, True, redact(f"the health file cannot be read ({type(exc).__name__}: {exc})"))
    if health.written_at - now > CLOCK_FAIL:
        return HealthRead(health, True, f"dated {health.written_at:%Y-%m-%d %H:%M} UTC, ahead of this clock: was the "
                                        "iMac's clock set back? The service is not alive, or it would have rewritten "
                                        "it since")
    stale = now - health.written_at > HEALTH_STALE_AFTER
    return HealthRead(health, stale, f"not rewritten since {health.written_at:%Y-%m-%d %H:%M} UTC: the service or its "
                                     "loop is not alive" if stale else None)


def carry(checks: Iterable[Check], before: Mapping[Name, Check]) -> tuple[Check, ...]:
    """Each check with its ``since``: kept from ``before`` while the level is the same, else the read time."""
    out = []
    for c in checks:
        prev = before.get(c.name)
        since = prev.since if prev is not None and prev.level is c.level and prev.since is not None else c.read_at
        out.append(replace(c, since=since))
    return tuple(out)
