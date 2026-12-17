"""S18-P06: health checks, the operator's messages on the wall clock, and the outbox's sender (ARCHITECTURE §6.4;
docs/runbooks/OPERATOR_ALERTS.md; Juno's S12-P05 review P2-2 and P2-3, S12-P06 review P3-1; D19).

Acceptance, with a fake notifier:
- each check's alert fires once on its trigger and repeats only on its schedule (the disk's six hours; an unprotected
  position each ``risk.unprotected_alert_minutes``; the weekly login once a week); a full disk blocks sends (the
  ledger's write-ahead refuses, in a monitored PAPER run too, and the operator is still told); a failed send changes
  no decision;
- a halt reaches the operator once through ``deliver()``, a failed send is retried (waits of 1, 2, 4, 8, then 15
  minutes, direct sends on the same clock), and the overdue alert fires between an OPEN and a CLOSE event on the wall
  clock;
- S17-P03's account-wide ``STALE_INPUT`` trip and the operator's kill command reach the operator through the outbox,
  once; the service's monitor (``for_service``) reads the halt file and never writes it;
- no secret in the package's files, its log, its messages or the health file.

Nothing connects to anything: the notifiers are fakes, the account ids obvious fakes, and no order is placed.
"""

from __future__ import annotations

import datetime as dt
import errno
import importlib.util
import io
import json
import logging
import re
import threading
from decimal import Decimal as D
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo

import pytest

from seam_scan import ROOT
from test_decision_writer_s13p03 import CODE, EVERY_CLOSE, T, T1, closes, paper
from test_halts_s12p05 import bars_at_close, close
from test_risk_engine import (AAA, BBB, CAL, DAY, PAPER_ACCOUNT, PAPER_LIMITS, SESSIONS, Account, Fixed, buy, codes,
                              flat, risk)
from velocity.broker.link import LinkMonitor
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.runner import run
from velocity.engine.view import MarketView
from velocity.ledger import AppendLog
from velocity.ledger import log as ledger_log
from velocity.ledger.halt_file import HaltFile, halt_path
from velocity.ledger.log import LedgerCorrupt
from velocity.reporting import alerts as alerts_module
from velocity.reporting import health as hc
from velocity.reporting import monitor as mon
from velocity.reporting.alerts import TEXT_CHARS, Alerts
from velocity.reporting.health import Check, Level, Name
from velocity.reporting.monitor import RULES, Monitor, Sources, digest_due, for_service, monitored, watchdog
from velocity.reporting.login import login_alerts
from velocity.reporting.notify import NotifyError
from velocity.reporting.redact import redact
from velocity.risk.halts import ADVICE, HaltBook, Trigger, halt_alert
from velocity.runtime.layout import RuntimeLayout, outbox_path

UTC = dt.timezone.utc
GIB = 1024 ** 3
T0 = dt.datetime(2026, 9, 8, 15, 0, tzinfo=UTC)  # a Tuesday, 08:00 in Los Angeles: no digest due yet
FAKE_TOKEN = "123456789:FAKEfakeFAKEfakeFAKEfakeFAKEfake00"  # the repo's fake Telegram token (test_config.py)


class FakeNotifier:
    """Records each message; ``fails`` sends raise first (``NotifyError``, or ``other`` to break the contract)."""

    channel = "telegram"

    def __init__(self, fails: int = 0, other: type[Exception] | None = None) -> None:
        self.fails, self.other, self.sent, self.tried = fails, other, [], 0  # type: ignore[var-annotated]

    def send(self, text: str) -> None:
        self.tried += 1
        if self.fails:
            self.fails -= 1
            raise (self.other or NotifyError)("Telegram did not take the message (URLError)")
        self.sent.append(text)

    def count(self, words: str) -> int:
        return sum(text.count(words) for text in self.sent)


class Readings:
    """Sources the test sets by hand: each attribute is what its reader returns next."""

    def __init__(self) -> None:
        self.free: int | None = 50 * GIB
        self.link = LinkMonitor.up(T0 - dt.timedelta(days=1))
        self.newest: dt.date | None = None
        self.skew: dt.timedelta | None = dt.timedelta(seconds=0)
        self.backup: dt.datetime | None = T0 - dt.timedelta(hours=10)

    def sources(self) -> Sources:
        return Sources(free_bytes=lambda: self.free, link=self.link.status, newest_session=lambda: self.newest,
                       clock_offset=lambda: self.skew, newest_backup=lambda now: self.backup)


def outbox(tmp_path: Path, name: str = "paper.jsonl") -> Alerts:
    return Alerts("PAPER", tmp_path / name)


def halt_book(path: Path) -> HaltBook:
    """A new book on a halt file. Risk gets one and the monitor another on the same file, as ``for_service`` builds the
    monitor's (Juno's S18-P06 review P3-9): never risk's own book, so telemetry cannot write risk's records."""
    return HaltBook("PAPER", HaltFile(path), sessions=CAL)


def monitor(tmp_path: Path, readings: Readings | None = None, notifier: Any = None, **kw: Any) -> Monitor:
    kw.setdefault("alerts", outbox(tmp_path))
    kw.setdefault("health_path", tmp_path / "paper.health.json")
    kw.setdefault("calendar", CAL)
    return Monitor("PAPER", notifier=notifier, sources=(readings or Readings()).sources(), **kw)


def no_space(path: Path, records: Any) -> None:
    """``append_lines`` on a full disk (the outbox's writes)."""
    raise OSError(errno.ENOSPC, "No space left on device")


def full(fd: int, data: bytes) -> int:
    """``os.write`` on a full disk (the ledger's and the outbox's writes)."""
    raise OSError(errno.ENOSPC, "No space left on device")


def every(start: dt.datetime, hours: float, step_minutes: int = 10) -> list[dt.datetime]:
    return [start + dt.timedelta(minutes=m) for m in range(0, int(hours * 60) + 1, step_minutes)]


# --------------------------------------------------------------------------- the checks (pure)


def test_a_check_whose_source_was_not_read_is_unknown_never_ok() -> None:
    found = [hc.disk(None, at=T0), hc.gateway(None, at=T0), hc.data(None, DAY, at=T0), hc.data(DAY, None, at=T0),
             hc.clock(None, at=T0), hc.delivery(None, at=T0), hc.disk(-1, at=T0)]
    assert {c.level for c in found} == {Level.UNKNOWN} and all(c.detail.startswith("not read") for c in found)
    m = Monitor("PAPER", alerts=None)  # nothing wired: every in-process check says so
    assert {c.level for c in m.checks(T0)} == {Level.UNKNOWN}
    assert hc.Health("PAPER", T0, m.checks(T0)).level is Level.UNKNOWN  # never fine by default


def test_disk_gateway_clock_backup_and_delivery_levels_known_answers() -> None:
    assert [hc.disk(n * GIB, at=T0).level for n in (50, 9, 1)] == [Level.OK, Level.WARN, Level.FAIL]
    assert "ledger cannot write" in hc.disk(GIB, at=T0).detail and "1.0 GB" in hc.disk(GIB, at=T0).detail
    assert "no protective stop or exit can be sent or changed" in hc.disk(GIB, at=T0).detail  # Juno's P3-10
    assert "check your positions' stops in TWS" in hc.disk(GIB, at=T0).detail
    link = LinkMonitor(T0)
    assert hc.gateway(link.status(), at=T0).level is Level.FAIL
    link.connected(T0)
    assert hc.gateway(link.status(), at=T0).level is Level.WARN  # reads only, until a fresh read
    link.fresh_read(lambda: None, T0)
    assert hc.gateway(link.status(), at=T0).level is Level.OK
    link.system(1100, T0)
    assert "1100" in hc.gateway(link.status(), at=T0).detail
    sec = dt.timedelta(seconds=1)
    assert [hc.clock(s * sec, at=T0).level for s in (0, 3, -45)] == [Level.OK, Level.WARN, Level.FAIL]
    assert "behind" in hc.clock(-45 * sec, at=T0).detail
    before, after = T0, T0 + dt.timedelta(seconds=2)
    assert hc.offset(T0 - dt.timedelta(seconds=9), before, after) == dt.timedelta(seconds=10)  # the midpoint
    assert [hc.backup(T0 - dt.timedelta(hours=h), at=T0).level for h in (20, 40)] == [Level.OK, Level.FAIL]
    assert hc.backup(None, at=T0).level is Level.FAIL
    late = T0 - dt.timedelta(minutes=20)
    assert hc.delivery([], at=T0).level is Level.OK
    assert hc.delivery([(False, late)], at=T0).level is Level.WARN
    assert hc.delivery([(True, late), (True, T0)], at=T0).level is Level.FAIL


def test_data_age_counts_the_sessions_behind_the_one_expected_by_now() -> None:
    s = SESSIONS
    assert hc.expected_session(CAL, close(s[3]) + dt.timedelta(hours=2)) == s[2]  # the refresh's time not come yet
    assert hc.expected_session(CAL, close(s[3]) + dt.timedelta(hours=3)) == s[3]
    behind = hc.data(s[0], s[3], at=T0, calendar=CAL)
    assert behind.level is Level.FAIL and "3 sessions behind" in behind.detail and "no new buys" in behind.detail
    assert hc.data(s[3], s[3], at=T0).level is Level.OK


def test_the_backup_reader_takes_the_newest_complete_set(tmp_path: Path) -> None:
    for name, complete in (("20260906T011500Z", True), ("20260907T011500Z", False)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "MANIFEST.json").write_text(json.dumps({"schema": "velocity.backup.v1", "set": name,
                                                                   "complete": complete, "parts": []}))
    assert hc.read_newest_backup(tmp_path, T0) == dt.datetime(2026, 9, 6, 1, 15, tzinfo=UTC)
    assert hc.read_newest_backup(tmp_path / "missing", T0) is None
    assert hc.read_free_bytes(tmp_path / "not" / "yet") > 0  # the nearest folder that exists


# --------------------------------------------------------------------------- the health file


def test_the_health_file_is_written_whole_and_read_back_and_a_stale_one_says_so(tmp_path: Path) -> None:
    path = RuntimeLayout(tmp_path / "velocity-runtime").health_path("PAPER")
    assert path.name == "paper.health.json" and path.parent.name == "run"
    read = hc.read_health(path, T0)
    assert read.health is None and not read.alive and "no health file" in str(read.problem)
    readings = Readings()
    readings.free = GIB
    m = monitor(tmp_path, readings, health_path=path)
    m.tick(T0)
    raw = json.loads(path.read_text())
    assert raw["schema"] == "velocity.health.v1" and raw["mode"] == "PAPER" and raw["level"] == "FAIL"
    assert {c["name"] for c in raw["checks"]} == {n.value for n in mon.IN_PROCESS}
    assert not list(path.parent.glob("*.tmp.*"))  # an atomic replace leaves no temporary file
    fresh = hc.read_health(path, T0 + dt.timedelta(minutes=4))
    assert fresh.alive and fresh.health.check(Name.DISK).level is Level.FAIL  # type: ignore[union-attr]
    stale = hc.read_health(path, T0 + dt.timedelta(minutes=6))
    assert not stale.alive and stale.health is not None and "not alive" in str(stale.problem)
    path.write_text("{not json")
    broken = hc.read_health(path, T0)
    assert broken.health is None and not broken.alive and "cannot be read" in str(broken.problem)


def test_free_text_in_checks_and_messages_passes_redact(tmp_path: Path) -> None:
    check = Check(Name.DATA, Level.FAIL, "account DU1234567 and token=abcdef1234567890", T0)
    assert "DU1234567" not in check.detail and "DU*****67" in check.detail and "abcdef1234567890" not in check.detail
    notifier = FakeNotifier()
    book = HaltBook("PAPER", HaltFile(tmp_path / "halts.json"), sessions=CAL)
    book.trip(Trigger.STALE_INPUT, text="the refresh for DU7654321 failed", at=close(DAY) + dt.timedelta(hours=4))
    monitor(tmp_path, notifier=notifier, halts=book).tick(close(DAY) + dt.timedelta(hours=4, minutes=1))
    assert notifier.sent and all("DU7654321" not in text for text in notifier.sent)
    assert any("DU*****21" in text for text in notifier.sent)


def test_no_secret_in_the_packages_files_its_log_or_the_health_file(tmp_path: Path,
                                                                    caplog: pytest.LogCaptureFixture) -> None:
    """ADR-002 rule 7: the package's code and runbook hold nothing ``redact`` would hide (no account id, token or
    password), and a reader or a notifier whose error carries an (obviously fake) account id and token puts neither in
    the log, the health file or a message."""
    for rel in ("velocity/reporting/monitor.py", "velocity/reporting/health.py", "velocity/reporting/login.py",
                "velocity/reporting/alerts.py", "velocity/risk/halts.py", "docs/runbooks/OPERATOR_ALERTS.md"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert redact(text) == text, rel

    def leaky() -> Any:
        raise RuntimeError("IBKR refused account DU1234567 (token=abcdef1234567890)")

    class Leaky(FakeNotifier):
        def send(self, text: str) -> None:
            self.tried += 1
            raise RuntimeError(f"POST https://api.telegram.org/bot{FAKE_TOKEN} failed for DU1234567")

    path = tmp_path / "paper.health.json"
    alerts = outbox(tmp_path)
    alerts.add("halt:x", "a halt", urgent=True, at=T0)
    sources = Sources(free_bytes=leaky, link=leaky, newest_session=leaky, clock_offset=leaky,
                      newest_backup=lambda now: leaky())
    notifier = Leaky()
    with caplog.at_level(logging.DEBUG):
        m = Monitor("PAPER", alerts=alerts, notifier=notifier, sources=sources, health_path=path, calendar=CAL)
        m.tick(T0)
        m.after_event(T0 + dt.timedelta(minutes=2))
    assert notifier.tried == 2 and "DU*****67" in caplog.text  # the errors were logged, redacted, not dropped
    seen = caplog.text + path.read_text(encoding="utf-8")
    for secret in ("DU1234567", "abcdef1234567890", FAKE_TOKEN.split(":")[1]):
        assert secret not in seen, secret


# --------------------------------------------------------------------------- against alarm fatigue


def test_each_checks_alert_fires_once_and_repeats_only_on_its_schedule(tmp_path: Path) -> None:
    """The disk repeats every six hours while full (its named schedule); the clock and the backup are told once;
    the Gateway and the data send nothing of their own (S13-P05's login alert and the STALE_INPUT halt tell), and the
    Gateway-down alert of S13-P05 comes once per outage."""
    readings = Readings()
    readings.free, readings.skew, readings.backup = GIB, dt.timedelta(minutes=2), None
    readings.newest = SESSIONS[0]
    readings.link = LinkMonitor(T0)  # never connected: DOWN since T0
    notifier = FakeNotifier()
    m = monitor(tmp_path, readings, notifier)
    for now in every(T0, 13):  # 08:00 to 21:00 Pacific
        m.tick(now)
    ids = [a.alert_id for a in m._alerts.all()]  # type: ignore[union-attr]
    disk = [i for i in ids if i.startswith("health:disk:")]
    assert disk == ["health:disk:20260908T150000Z", "health:disk:20260908T150000Z:1",
                    "health:disk:20260908T150000Z:2"]  # at once, after 6 hours and after 12
    assert notifier.count("URGENT: only 1.0 GB free") == 1 and notifier.count("URGENT: Still so: only 1.0 GB") == 2
    assert [i for i in ids if i.startswith("health:clock:")] == ["health:clock:20260908T150000Z"]
    assert [i for i in ids if i.startswith("health:backup:")] == ["health:backup:20260908T150000Z"]
    assert not any(i.startswith(("health:gateway", "health:data", "health:delivery")) for i in ids)
    assert [i for i in ids if i.startswith("ibkr-gateway-down-")] == ["ibkr-gateway-down-20260908T150000Z"]
    assert notifier.count("URGENT: IB Gateway is down or logged out") == 1  # the digest names it too, once a day
    assert [i for i in ids if i.startswith("health-digest-")] == ["health-digest-2026-09-08"]
    urgent = {a.alert_id: a.urgent for a in m._alerts.all()}  # type: ignore[union-attr]
    assert urgent["health:disk:20260908T150000Z"] and urgent["health:clock:20260908T150000Z"]
    assert not urgent["health:backup:20260908T150000Z"] and not urgent["health-digest-2026-09-08"]
    assert RULES[Name.DISK].repeat == dt.timedelta(hours=6)
    assert [n for n, r in RULES.items() if r.repeat is not None] == [Name.DISK]
    assert {n for n, r in RULES.items() if not r.message} == {Name.GATEWAY, Name.DATA, Name.DELIVERY}
    assert all(r.told_by for r in RULES.values() if not r.message)


def test_an_event_from_before_a_restart_is_not_told_again_and_a_new_one_is(tmp_path: Path) -> None:
    readings = Readings()
    readings.free = GIB
    notifier = FakeNotifier()
    monitor(tmp_path, readings, notifier).tick(T0)
    restarted = monitor(tmp_path, readings, notifier)  # a new process: the health file keeps the event's start
    restarted.tick(T0 + dt.timedelta(minutes=30))
    assert notifier.count("URGENT: only 1.0 GB free") == 1
    readings.free = 50 * GIB
    restarted.tick(T0 + dt.timedelta(hours=1))  # the event ends
    readings.free = GIB
    restarted.tick(T0 + dt.timedelta(hours=2))  # a new event: a new message
    assert notifier.count("URGENT: only 1.0 GB free") == 2
    restarted.tick(T0 + dt.timedelta(hours=11))  # 18:00 Pacific + 1 h: the digest names the recovery
    digest = [t for t in notifier.sent if "Daily health" in t]
    assert len(digest) == 1 and "Back to normal: DISK at 16:00 UTC" in digest[0] and "DISK (FAIL)" in digest[0]


def test_a_reader_that_fails_for_a_while_neither_starts_a_new_event_nor_counts_as_a_recovery(tmp_path: Path) -> None:
    """FAIL, then UNKNOWN (the reader failed for a few ticks), then the same FAIL: one event, told once, its repeats
    still on the first start's schedule. UNKNOWN is never "back to normal" (never shown as fine); only a known OK or
    WARN ends the event, and the digest says so."""
    readings = Readings()
    readings.free = GIB
    notifier = FakeNotifier()
    m = monitor(tmp_path, readings, notifier)
    m.tick(T0)
    readings.free = None  # the reader gives nothing: UNKNOWN
    for minutes in (10, 20):
        assert m.tick(T0 + dt.timedelta(minutes=minutes)).checks[0].level is Level.UNKNOWN
    readings.free = GIB
    back = m.tick(T0 + dt.timedelta(minutes=30))
    assert back.recorded == () and back.checks[0].since == T0 and notifier.count("only 1.0 GB free") == 1
    assert m._recovered == []  # type: ignore[attr-defined]
    m.tick(T0 + dt.timedelta(hours=6))  # the repeat, on the first start's schedule
    assert notifier.count("URGENT: Still so: only 1.0 GB free") == 1
    readings.free = None
    m.tick(T0 + dt.timedelta(hours=7))
    readings.free = 9 * GIB  # WARN: known, and not failing
    m.tick(T0 + dt.timedelta(hours=8))
    assert m._recovered == [(Name.DISK, T0 + dt.timedelta(hours=8))]  # type: ignore[attr-defined]
    readings.free = GIB  # a new event after the recovery: a new message
    m.tick(T0 + dt.timedelta(hours=9))
    assert notifier.count("URGENT: only 1.0 GB free") == 2


def test_a_failing_check_read_unknown_across_a_restart_stays_one_event(tmp_path: Path) -> None:
    """Juno's S18-P06 review P3-1: FAIL, then UNKNOWN, then a restart, then the same FAIL is one event, told once:
    the health file keeps the FAIL's start on the UNKNOWN check (``failing_since``) and the new process rebuilds its
    memory from it. A file without the field (an older one) still reads; only an UNKNOWN check can carry it."""
    path = tmp_path / "paper.health.json"
    readings = Readings()
    readings.free = GIB
    notifier = FakeNotifier()
    first = monitor(tmp_path, readings, notifier)
    first.tick(T0)
    readings.free = None
    first.tick(T0 + dt.timedelta(minutes=1))
    [disk] = [c for c in json.loads(path.read_text())["checks"] if c["name"] == "DISK"]
    assert disk["level"] == "UNKNOWN" and disk["failing_since"] == "2026-09-08T15:00:00Z"
    restarted = monitor(tmp_path, readings, notifier)  # a new process
    readings.free = GIB
    back = restarted.tick(T0 + dt.timedelta(minutes=2))
    assert back.recorded == () and back.checks[0].since == T0 and notifier.count("only 1.0 GB free") == 1
    restarted.tick(T0 + dt.timedelta(hours=6))  # the repeat, on the first start's schedule
    assert notifier.count("URGENT: Still so: only 1.0 GB free") == 1
    ok = json.loads(path.read_text())
    assert all("failing_since" not in c for c in ok["checks"] if c["level"] != "UNKNOWN")
    with pytest.raises(ValueError, match="only an UNKNOWN check"):
        Check(Name.DISK, Level.FAIL, "x", T0, T0, failing_since=T0)


@pytest.mark.parametrize("restart", [False, True])
def test_a_failure_not_read_for_longer_than_unknown_keeps_ends_unseen_and_the_next_fail_is_told(
        tmp_path: Path, restart: bool) -> None:
    """The code review of Kai's round 1 fixes: the clock reads FAIL, then its reader fails for seven hours (more than
    ``UNKNOWN_KEEPS``), during which it may have been set right and drifted again. The FAIL after that is a new event,
    told, in the same process and across a restart; it is not "back to normal" in the digest either."""
    path = tmp_path / "paper.health.json"
    readings = Readings()
    readings.skew = dt.timedelta(minutes=2)
    notifier = FakeNotifier()
    m = monitor(tmp_path, readings, notifier)
    m.tick(T0)
    readings.skew = None
    for now in (T0 + dt.timedelta(minutes=10), T0 + dt.timedelta(hours=7, minutes=10)):  # the second ends it unseen
        m.tick(now)
    [clock] = [c for c in json.loads(path.read_text())["checks"] if c["name"] == "CLOCK"]
    assert clock["level"] == "UNKNOWN" and "failing_since" not in clock and m._recovered == []  # type: ignore
    if restart:
        m = monitor(tmp_path, readings, notifier)
    readings.skew = dt.timedelta(minutes=2)
    back = m.tick(T0 + dt.timedelta(hours=7, minutes=20))
    assert back.recorded == ("health:clock:20260908T222000Z",) and notifier.count("URGENT: the iMac's clock") == 2
    assert mon.UNKNOWN_KEEPS == dt.timedelta(hours=6)


def test_the_daily_digest_comes_once_a_day_and_says_what_to_do(tmp_path: Path) -> None:
    pacific = dt.timezone(dt.timedelta(hours=-7))  # September: daylight time in Los Angeles
    before = dt.datetime(2026, 9, 8, 18, 44, tzinfo=pacific)
    assert digest_due(before) is None and digest_due(before + dt.timedelta(minutes=1)) == dt.date(2026, 9, 8)
    readings = Readings()
    notifier = FakeNotifier()
    m = monitor(tmp_path, readings, notifier)
    for now in (before, before + dt.timedelta(minutes=1), before + dt.timedelta(minutes=45)):
        m.tick(now)
    m.tick(before + dt.timedelta(days=1, minutes=1))
    digests = [t for t in notifier.sent if "Daily health" in t]
    assert len(digests) == 2 and "2026-09-08" in digests[0] and "2026-09-09" in digests[1]
    assert "1 need a look: DATA (UNKNOWN)." in digests[0] and "DATA: not read" in digests[0]  # no data source here
    assert "Fine: DISK, GATEWAY, CLOCK, BACKUP, DELIVERY." in digests[0]
    assert "Alerts in the last 24 hours" in digests[0]
    readings.newest = SESSIONS[-1]
    (tmp_path / "other").mkdir()
    quiet = monitor(tmp_path / "other", readings, FakeNotifier())
    text = mon.digest_text("PAPER", dt.date(2026, 9, 8), quiet.checks(before), [], [])
    assert "every check is fine; nothing to do." in text and len(text) < TEXT_CHARS


# --------------------------------------------------------------------------- a full disk


def test_a_full_disk_blocks_the_ledgers_write_ahead_and_so_every_send(tmp_path: Path,
                                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    """ARCHITECTURE §5.1 rule 1: an intent is written and fsynced before ``place()``. On a full disk the ledger's
    append fails, the ledger breaks, and every later append (the next intent) is refused, so nothing can be sent. The
    block is the ledger's own; the disk check only tells the operator, and does so even when the outbox cannot write."""
    ledger = AppendLog.open(tmp_path / "paper.jsonl", mode="PAPER")
    real_write = ledger_log.os.write

    monkeypatch.setattr(ledger_log.os, "write", full)
    with pytest.raises(OSError, match="No space"):
        ledger.append("config_loaded", {"mode": "PAPER", "config_hash": "c" * 64, "git_commit": "a" * 40})
    monkeypatch.setattr(ledger_log.os, "write", real_write)
    with pytest.raises(LedgerCorrupt, match="new orders halt"):
        ledger.append("config_loaded", {"mode": "PAPER", "config_hash": "d" * 64, "git_commit": "a" * 40})
    ledger.close()

    monkeypatch.setattr(alerts_module, "append_lines", no_space)  # the outbox shares the full disk
    readings = Readings()
    readings.free = 0
    notifier = FakeNotifier(fails=1)
    m = monitor(tmp_path, readings, notifier)
    for now in every(T0, 1, step_minutes=5):
        m.tick(now)
    assert notifier.count("only 0.0 GB free") == 1 and "URGENT" in notifier.sent[0]  # told once, the failure retried
    assert m._alerts.all() == []  # type: ignore[union-attr]  # nothing could be recorded


def test_a_full_disk_stops_every_send_of_a_monitored_paper_close_and_the_operator_is_told(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The same, end to end: a PAPER run on the real clock with the monitor around its events, as S17-P03 wires it.
    Before T+1's close the iMac's disk fills (every ``os.write`` fails: the ledger's and the outbox's). The monitor's
    pass after T's close reads the disk as FAIL and tells the operator once, straight through the notifier; then T+1's
    first decision cannot be written ahead, so the run stops with nothing of that close sent (the service exits, launchd
    restarts it and the crash-loop guard counts it). The check itself blocks nothing: the ledger does."""
    path = tmp_path / "paper.jsonl"
    ledger = AppendLog.open(path, mode="PAPER")
    real, r, desk, wall = paper(monkeypatch, tmp_path, ledger)
    readings = Readings()
    notifier = FakeNotifier()
    m = Monitor("PAPER", alerts=r.alerts, notifier=notifier, sources=readings.sources(), calendar=CAL,
                halts=halt_book(tmp_path / "halts.json"),  # ``paper`` keeps risk's book there
                health_path=tmp_path / "paper.health.json")
    real_write = ledger_log.os.write

    def days() -> Iterator[Event]:
        for event in closes(wall):
            if event.session == T1:
                readings.free = 0
                monkeypatch.setattr(ledger_log.os, "write", full)
            yield event

    events = monitored(days(), m, stop=threading.Event(), wall=lambda: wall[0])
    with pytest.raises(OSError, match="No space left"):
        run(events, real, MarketView(bars_at_close(), real), EVERY_CLOSE, desk, r, ledger=ledger, **CODE)
    monkeypatch.setattr(ledger_log.os, "write", real_write)
    ledger.close()
    assert list(desk.submitted) == [T]  # T's close was handed over; T+1's never was
    with AppendLog.open(path, mode="PAPER") as again:  # the chain is whole, and holds nothing of T+1's decisions
        assert {x["decision_id"].split(":")[0] for x in again.records("decision")} == {str(T)}
    assert notifier.count("only 0.0 GB free") == 1 and notifier.count("URGENT: only 0.0 GB free") == 1
    assert notifier.count("DAILY_LOSS halt") == 1  # risk's halt of T's close, sent though its mark could not be written


def seven_pending(alerts: Alerts) -> None:
    """Seven alerts waiting in the outbox, six urgent: two messages' worth (``alerts.MESSAGE_BATCH`` is 5)."""
    for n in range(7):
        alerts.add(f"halt:h{n}", f"pending alert number {n}.", urgent=n < 6, at=T0 - dt.timedelta(minutes=1))


def test_deliver_can_go_past_a_mark_it_cannot_write_and_leave_out_what_was_sent(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``alerts.deliver``'s two modes on a full disk (Juno's S18-P06 review P2-1). By default a mark it cannot write
    stops delivery with the batch still pending (at least once). With ``keep_going`` it lists the batch as sent but
    not marked and sends the next one; with ``exclude`` those are not sent again."""
    alerts = outbox(tmp_path)
    seven_pending(alerts)
    monkeypatch.setattr(alerts_module, "append_lines", no_space)
    stops = alerts_module.deliver(alerts, FakeNotifier(), at=T0)
    assert stops.sent == () and len(stops.pending) == 7 and stops.unmarked == ()
    assert str(stops.error).startswith("sent, not marked")
    notifier = FakeNotifier()
    goes = alerts_module.deliver(alerts, notifier, at=T0, keep_going=True)
    assert goes.unmarked == tuple(f"halt:h{n}" for n in range(7)) and goes.sent == goes.pending == ()
    assert goes.error is None and str(goes.mark_error).startswith("sent, not marked") and len(notifier.sent) == 2
    again = alerts_module.deliver(alerts, notifier, at=T0, exclude=frozenset(goes.unmarked), keep_going=True)
    assert again == alerts_module.Delivery((), (), None) and len(notifier.sent) == 2
    assert len(alerts.pending()) == 7  # the outbox still lists them: only the caller knows they went


def test_the_urgent_alert_comes_first_in_the_message_whatever_its_age(tmp_path: Path) -> None:
    """Juno's S18-P06 round-3 R3-P3-4 (mutant K7): ``Alerts.pending`` lists urgent alerts first, then the oldest, as the
    runbook, ARCHITECTURE §6.4 and ``alerts.py`` say. The urgent one here is the newer."""
    alerts = outbox(tmp_path)
    alerts.add("halt:old", "an old alert that can wait.", urgent=False, at=T0 - dt.timedelta(hours=2))
    alerts.add("halt:new", "a new alert that cannot wait.", urgent=True, at=T0 - dt.timedelta(minutes=1))
    assert [a.alert_id for a in alerts.pending()] == ["halt:new", "halt:old"]
    notifier = FakeNotifier()
    alerts_module.deliver(alerts, notifier, at=T0)
    [text] = notifier.sent
    assert text.index("a new alert that cannot wait.") < text.index("an old alert that can wait.")
    assert "URGENT: a new alert" in text and "URGENT: an old alert" not in text


def test_a_warn_on_disk_and_clock_sends_and_records_nothing_and_the_digest_lists_both(tmp_path: Path) -> None:
    """R3-P3-4 (mutant K12): 5 GB free is under ``DISK_WARN_BYTES`` and a clock 5 s off is over ``CLOCK_WARN``, both
    only WARN. They record no alert and send no message; the 18:45 digest names them (OPERATOR_ALERTS: "the digest,
    no message")."""
    readings = Readings()
    readings.free = 5 * GIB
    readings.skew = dt.timedelta(seconds=5)
    readings.newest = SESSIONS[-1]  # the data check is fine, so only the two WARNs need a look
    notifier = FakeNotifier()
    m = monitor(tmp_path, readings, notifier)
    levels = {c.name: c.level for c in m.checks(T0)}
    assert levels[Name.DISK] is Level.WARN and levels[Name.CLOCK] is Level.WARN
    pacific = dt.timezone(dt.timedelta(hours=-7))
    before = dt.datetime(2026, 9, 8, 18, 44, tzinfo=pacific)
    for now in every(T0, 3, step_minutes=10):
        m.tick(now)
    m.tick(before)
    assert notifier.sent == [] and m._alerts.all() == []  # type: ignore[union-attr]
    m.tick(before + dt.timedelta(minutes=1))
    [digest] = notifier.sent
    assert "Daily health" in digest and "2 need a look: DISK (WARN), CLOCK (WARN)." in digest
    assert [a.alert_id for a in m._alerts.all()] == ["health-digest-2026-09-08"]  # type: ignore[union-attr]


def test_seven_pending_alerts_on_a_sound_disk_all_go_in_one_deliver(tmp_path: Path) -> None:
    """R3-P3-4 (mutant K6): ``alerts.deliver`` sends every pending alert, five per message, not just its first batch."""
    alerts = outbox(tmp_path)
    seven_pending(alerts)
    notifier = FakeNotifier()
    done = alerts_module.deliver(alerts, notifier, at=T0)
    assert len(notifier.sent) == 2 and done.pending == () and len(done.sent) == 7 and done.error is None
    assert alerts.pending() == []
    assert [notifier.count(f"pending alert number {n}.") for n in range(7)] == [1] * 7


def test_a_full_disk_sends_each_pending_alert_once_and_reaches_the_next_batch(tmp_path: Path,
                                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """Juno's S18-P06 review P2-1: seven alerts (six urgent) wait in the outbox when the disk fills, so no delivery mark
    can be written. Six hours of ticks and a few ``after_event`` calls send each exactly once, the sixth and seventh
    (the second message) included. Only the marks are tried again, on their own clock; the ``DELIVERY`` check does not
    count the sent ones as waiting; once the disk is freed the marks are written with the time they went, and nothing
    is sent again."""
    alerts = outbox(tmp_path)
    seven_pending(alerts)
    real_append = alerts_module.append_lines
    marks: list[dt.datetime] = []  # when a delivery mark was tried

    def full_disk(path: Path, records: Any) -> None:
        if records and records[0].get("kind") == "delivered":
            marks.append(now)
        no_space(path, records)

    monkeypatch.setattr(alerts_module, "append_lines", full_disk)
    readings = Readings()
    readings.free = 0
    notifier = FakeNotifier()
    m = monitor(tmp_path, readings, notifier, alerts=alerts)
    events = {T0 + dt.timedelta(minutes=n) for n in (0, 1, 2, 30, 61, 180, 359)}
    for now in every(T0, 6, step_minutes=1):
        tick = m.tick(now)
        assert next(c for c in tick.checks if c.name is Name.DELIVERY).level is Level.OK
        if now in events:
            m.after_event(now + dt.timedelta(seconds=20))
    assert [notifier.count(f"pending alert number {n}.") for n in range(7)] == [1] * 7
    assert len(alerts.pending()) == 7  # nothing could be marked
    tried = sorted({int((t - T0).total_seconds() // 60) for t in marks})
    assert tried[:6] == [0, 1, 3, 7, 15, 30] and len(tried) == 5 + (360 - 15) // 15  # their own clock, not each tick
    monkeypatch.setattr(alerts_module, "append_lines", real_append)  # the operator frees space
    for now in every(T0 + dt.timedelta(hours=6, minutes=1), 0.5, step_minutes=1):
        m.tick(now)
    assert alerts.pending() == [] and [notifier.count(f"pending alert number {n}.") for n in range(7)] == [1] * 7
    assert {a.delivered_at for a in alerts.all() if a.alert_id.startswith("halt:h")} == {T0}


def test_a_notifier_that_breaks_mid_delivery_on_a_full_disk_still_sends_each_alert_once(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The code review of Kai's round 1 fixes: the first message goes and its mark fails, then the second message's
    send raises something other than ``NotifyError`` (a notifier that breaks its contract). The first batch is still
    remembered as sent, so the retries send only the second, once, never the first again; ``alerts.deliver`` without
    ``keep_going`` still lets such an error through to its caller, as before."""

    class BreaksOnce(FakeNotifier):
        def send(self, text: str) -> None:
            self.tried += 1
            if self.tried == 2:
                raise RuntimeError(f"POST https://api.telegram.org/bot{FAKE_TOKEN} broke")
            self.sent.append(text)

    alerts = outbox(tmp_path)
    seven_pending(alerts)
    monkeypatch.setattr(alerts_module, "append_lines", no_space)
    notifier = BreaksOnce()
    m = Monitor("PAPER", alerts=alerts, notifier=notifier)
    first = m.deliver(T0)
    assert first is not None and first.unmarked == tuple(f"halt:h{n}" for n in range(5))
    assert first.error is not None and FAKE_TOKEN.split(":")[1] not in first.error  # redacted
    for minutes in range(1, 61):
        m.deliver(T0 + dt.timedelta(minutes=minutes))
        m.after_event(T0 + dt.timedelta(minutes=minutes, seconds=30))
    assert [notifier.count(f"pending alert number {n}.") for n in range(7)] == [1] * 7
    with pytest.raises(RuntimeError):
        alerts_module.deliver(alerts, FakeNotifier(fails=1, other=RuntimeError), at=T0)  # the default mode: unchanged


# --------------------------------------------------------------------------- telemetry only


@pytest.mark.parametrize("broken", [NotifyError, RuntimeError, OSError])
def test_a_failed_send_changes_no_decision(tmp_path: Path, broken: type[Exception]) -> None:
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT),
             exposure=Fixed(flat("300000")), halts=halt_book(tmp_path / "halts.json"))  # risk's own book
    r.halts.trip(Trigger.UNEXPLAINED_QTY, text="held 12, expected 10, no execution explains it", at=close(DAY))
    first = r.review(buy(BBB, qty=5, limit="50", stop="48"))
    halts, records = r.halts.halts(), list(r._ledger.records())  # type: ignore[attr-defined]
    notifier = FakeNotifier(fails=10**6, other=None if broken is NotifyError else broken)
    m = Monitor("PAPER", alerts=r.alerts, notifier=notifier, calendar=CAL,
                halts=halt_book(tmp_path / "halts.json"), health_path=tmp_path / "h.json")  # its own reader
    for now in every(close(DAY), 2, step_minutes=1):
        m.tick(now)
        m.after_event(now)
    assert notifier.tried > 0 and notifier.sent == []
    assert r.halts.halts() == halts and list(r._ledger.records()) == records  # type: ignore[attr-defined]
    second = r.review(buy(BBB, qty=5, limit="50", stop="48"))
    assert codes(first) == codes(second) and "HALT_UNEXPLAINED_QTY" in codes(second)
    assert [a.alert_id for a in r.alerts.pending()][0].startswith("halt:UNEXPLAINED_QTY")  # type: ignore[union-attr]


def test_a_failed_send_is_retried_after_its_wait_and_told_once(tmp_path: Path) -> None:
    notifier = FakeNotifier(fails=2)
    alerts = outbox(tmp_path)
    alerts.add("halt:x", "a halt", urgent=True, at=T0)
    m = Monitor("PAPER", alerts=alerts, notifier=notifier)
    seconds = (0, 30, 60, 120, 179, 180, 240)
    tried = [m.deliver(T0 + dt.timedelta(seconds=s)) is not None for s in seconds]
    assert tried == [True, False, True, False, False, True, True]  # waits of 60 s, then 120 s; nothing left after
    assert notifier.tried == 3 and notifier.count("a halt") == 1 and alerts.pending() == []
    alerts.add("halt:y", "another halt", urgent=True, at=T0)
    failing = FakeNotifier(fails=1)
    n = Monitor("PAPER", alerts=alerts, notifier=failing)
    n.deliver(T0)
    assert n.after_event(T0 + dt.timedelta(seconds=1)).delivery.sent == ("halt:y",)  # type: ignore[union-attr]


def test_the_retry_wait_doubles_to_fifteen_minutes_and_a_sent_message_resets_it(tmp_path: Path) -> None:
    """A channel down for an hour is tried at 0, 1, 3, 7, 15, 30, 45 and 60 minutes (waits of 1, 2, 4, 8, then 15),
    not at every tick; once a send goes, the next alert goes at once."""
    notifier = FakeNotifier(fails=7)
    alerts = outbox(tmp_path)
    alerts.add("halt:x", "a halt", urgent=True, at=T0)
    m = Monitor("PAPER", alerts=alerts, notifier=notifier)
    tried = [n for n in range(61) if m.deliver(T0 + dt.timedelta(minutes=n)) is not None]
    assert tried == [0, 1, 3, 7, 15, 30, 45, 60] and (mon.RETRY_FIRST, mon.RETRY_MAX) == (
        dt.timedelta(minutes=1), dt.timedelta(minutes=15))
    assert notifier.count("a halt") == 1 and alerts.pending() == []
    alerts.add("halt:y", "another halt", urgent=True, at=T0 + dt.timedelta(minutes=61))
    assert m.deliver(T0 + dt.timedelta(minutes=61)).sent == ("halt:y",)  # type: ignore[union-attr]


def test_a_channel_that_is_down_and_an_outbox_that_cannot_write_are_tried_on_the_retry_clock(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A full disk and no network: the disk's alert, which the outbox cannot take, is tried straight through the
    notifier on the same retry clock, so a tick each minute for an hour tries it 8 times, not 61, and a notifier
    that never answers cannot hold the loop at every tick."""

    monkeypatch.setattr(alerts_module, "append_lines", no_space)
    readings = Readings()
    readings.free = 0
    notifier = FakeNotifier(fails=10**6, other=TimeoutError)
    m = monitor(tmp_path, readings, notifier)
    for now in every(T0, 1, step_minutes=1):
        assert m.tick(now).at == now  # never raises
    assert notifier.tried == 8 and notifier.sent == []


def test_back_to_back_events_still_run_the_checks_and_refresh_the_health_file(tmp_path: Path) -> None:
    """Events late or back to back (a catch-up after a restart): ``wait`` never ticks, so ``after_event`` runs the whole
    tick once a tick's time has passed since the last; within it, only the halt watch and the delivery."""
    readings = Readings()
    notifier = FakeNotifier()
    path = tmp_path / "paper.health.json"
    m = monitor(tmp_path, readings, notifier, health_path=path)
    assert m.after_event(T0).checks and hc.read_health(path, T0).alive
    assert m.after_event(T0 + dt.timedelta(seconds=30)).checks == ()  # within a tick of the last
    readings.free = GIB
    later = m.after_event(T0 + dt.timedelta(minutes=4))
    assert later.recorded == ("health:disk:20260908T150400Z",) and notifier.count("URGENT: only 1.0 GB free") == 1
    fresh = hc.read_health(path, T0 + dt.timedelta(minutes=8))  # rewritten at T0 + 4 minutes
    assert fresh.alive and fresh.health.check(Name.DISK).level is Level.FAIL  # type: ignore[union-attr]


def test_a_replay_never_sends_and_a_monitor_never_uses_another_modes_outbox(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="never sends"):
        Monitor("BACKTEST", alerts=Alerts("BACKTEST"), notifier=FakeNotifier())
    with pytest.raises(ValueError, match="its own mode's outbox"):
        Monitor("LIVE", alerts=outbox(tmp_path))
    replay = Monitor("BACKTEST", alerts=Alerts("BACKTEST"))
    replay._alerts.add("halt:x", "a replay's halt", urgent=True, at=T0)  # type: ignore[union-attr]
    assert replay.tick(T0).delivery is None and replay.after_event(T0).delivery is None
    no_notifier = Monitor("PAPER", alerts=outbox(tmp_path))
    assert no_notifier.deliver(T0) is None  # the alerts wait in the outbox; DELIVERY turns FAIL after 15 minutes


# --------------------------------------------------------------------------- P2-3: a halt reaches the operator once


def test_a_halt_reaches_the_operator_once_through_deliver_and_a_failed_send_changes_no_decision(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A PAPER run on the real clock (S13-P03's harness): the daily halt of T's close reaches the operator once,
    delivered after the event by ``monitored``; the same run with every send failing writes the same journal."""
    journals, notifiers = [], []
    for fails in (0, 10**6):
        folder = tmp_path / f"run-{fails}"
        folder.mkdir()
        ledger = AppendLog.open(folder / "paper.jsonl", mode="PAPER")
        real, r, desk, wall = paper(monkeypatch, folder, ledger)
        notifier = FakeNotifier(fails=fails)
        m = Monitor("PAPER", alerts=r.alerts, notifier=notifier, calendar=CAL,
                    halts=halt_book(folder / "halts.json"),  # ``paper`` keeps risk's book there; this is its own
                    health_path=folder / "paper.health.json")
        events = monitored(closes(wall), m, stop=threading.Event(), wall=lambda: wall[0])
        journals.append(run(events, real, MarketView(bars_at_close(), real), EVERY_CLOSE, desk, r, ledger=ledger,
                            **CODE))
        notifiers.append(notifier)
        ledger.close()
    told, failed = notifiers
    assert told.count("DAILY_LOSS halt, STOP_ENTRIES on the whole account.") == 1
    assert told.count(ADVICE[Trigger.DAILY_LOSS]) == 1
    assert failed.sent == [] and failed.tried >= 2
    strip = (lambda journal: [{k: v for k, v in line.items() if k not in ("approval_id", "created_at")}
                              for line in journal])
    assert strip(journals[0]) == strip(journals[1])  # telemetry: the decisions do not depend on the sends


def test_monitored_ticks_between_events_delivers_after_each_and_stops_on_sigterm(tmp_path: Path) -> None:
    wall = [T0]
    stop = threading.Event()
    calls: list[str] = []

    class Spy(Monitor):
        def tick(self, now: dt.datetime) -> Any:
            calls.append(f"tick {now:%H:%M}")
            return super().tick(now)

        def after_event(self, now: dt.datetime) -> Any:
            calls.append(f"after {now:%H:%M}")
            return super().after_event(now)

    def sleep(seconds: float) -> None:
        wall[0] += dt.timedelta(seconds=seconds)
        if wall[0] >= T0 + dt.timedelta(minutes=10):
            stop.set()

    m = Spy("PAPER", alerts=outbox(tmp_path), notifier=FakeNotifier())
    events = [Event(T0 + dt.timedelta(minutes=2), Phase.OPEN, DAY), Event(T0 + dt.timedelta(hours=7), Phase.CLOSE, DAY)]
    got = list(monitored(events, m, stop=stop, wall=lambda: wall[0], sleep=sleep))
    assert got == events[:1]  # the stop ends the wait for the second event: nothing more is yielded
    assert calls[:4] == ["after 15:00", "tick 15:00", "tick 15:01", "after 15:02"]
    assert calls[4:] == [f"tick 15:{m:02d}" for m in range(2, 10)]


# --------------------------------------------------------------------------- P2-2: the overdue alert on the wall clock


def test_the_overdue_alert_fires_between_an_open_and_a_close_on_the_wall_clock(tmp_path: Path) -> None:
    """Juno's probe, made a test: the event clock stands at the OPEN, a result is registered a minute later and is
    overdue 30 minutes after; risk, on the event clock, records nothing, and the monitor, on the wall clock, tells the
    operator within a tick. Decision state stays on the event clock, and the CLOSE does not tell it again."""
    opening = CAL.open_utc(DAY)
    clock = SimClock(CAL)
    clock.advance(Event(opening, Phase.OPEN, DAY))
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), clock=clock,
             exposure=Fixed(flat("300000")), halts=halt_book(tmp_path / "halts.json"))  # risk's own book
    set_at = opening + dt.timedelta(minutes=1)
    r.halts.pending("e1", security_id=AAA, session=DAY, worst=D("-1"), counted=D("0"), why="no commission report yet",
                    at=set_at)
    notifier = FakeNotifier()
    m = Monitor("PAPER", alerts=r.alerts, notifier=notifier, calendar=CAL,
                halts=halt_book(tmp_path / "halts.json"))  # its own reader of the same file
    for minutes in range(1, 31):  # each minute up to the deadline: no overdue alert yet
        r.halt_state()
        m.tick(set_at + dt.timedelta(minutes=minutes) - dt.timedelta(seconds=1))
    assert notifier.count("is still unknown") == 0
    m.tick(set_at + dt.timedelta(minutes=30))  # the deadline, between the OPEN and the CLOSE
    assert notifier.count("the result of NASDAQ:AAA (e1) is still unknown 30 minutes") == 1
    assert "URGENT" in next(t for t in notifier.sent if "e1) is still unknown" in t)
    assert clock.now() == opening  # the event clock did not move
    clock.advance(Event(CAL.close_utc(DAY), Phase.CLOSE, DAY))
    r.halt_state(DAY)  # risk's own check at the CLOSE: the same id, so not told again
    m.after_event(CAL.close_utc(DAY))
    assert notifier.count("is still unknown") == 1


# --------------------------------------------------------------------------- P3-1: S17-P03's STALE_INPUT trip


def test_the_account_wide_stale_input_trip_reaches_the_operator_through_the_outbox(tmp_path: Path) -> None:
    """Juno's S12-P06 review P3-1 (routed by S13-P10): the data refresh's account-wide trip, as S17-P03 makes it on the
    mode's halt file, reaches the operator through the outbox once, with what to do; risk's own check later records
    the same id, so it is not told twice."""
    path = tmp_path / "halts.json"
    late = close(DAY) + dt.timedelta(hours=4)
    refresh = HaltBook("PAPER", HaltFile(path), sessions=CAL)  # the paper day's own book (S17-P03)
    halt = refresh.trip(Trigger.STALE_INPUT, text=f"the data refresh for {DAY} did not finish by 20:00 ET", at=late)
    alerts = outbox(tmp_path)
    notifier = FakeNotifier()
    m = Monitor("PAPER", alerts=alerts, notifier=notifier, calendar=CAL,
                halts=HaltBook("PAPER", HaltFile(path), sessions=CAL))  # its own reader of the same file
    m.tick(late + dt.timedelta(minutes=1))
    m.tick(late + dt.timedelta(minutes=2))
    alert_id, text, urgent = halt_alert(halt)
    assert [a.alert_id for a in alerts.all()] == [alert_id] and not urgent
    assert notifier.count("STALE_INPUT halt, STOP_ENTRIES on the whole account.") == 1
    assert notifier.count(ADVICE[Trigger.STALE_INPUT]) == 1 and notifier.count("did not finish by 20:00 ET") == 1
    clock = SimClock(CAL)
    clock.advance(Event(close(SESSIONS[SESSIONS.index(DAY) + 1]), Phase.CLOSE, SESSIONS[SESSIONS.index(DAY) + 1]))
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), clock=clock,
             halts=HaltBook("PAPER", HaltFile(path), sessions=CAL), alerts=alerts, exposure=Fixed(flat("300000")))
    assert Trigger.STALE_INPUT in {h.trigger for h in r.halt_state().halts}
    m.after_event(close(DAY) + dt.timedelta(days=1))
    assert notifier.count("STALE_INPUT halt") == 1


# --------------------------------------------------------------------------- D19: the kill switch, the weekly login


_kill_spec = importlib.util.spec_from_file_location("velocity_kill_s18p06", ROOT / "scripts" / "velocity_kill.py")
assert _kill_spec is not None and _kill_spec.loader is not None
velocity_kill = importlib.util.module_from_spec(_kill_spec)
_kill_spec.loader.exec_module(velocity_kill)


def service_monitor(tmp_path: Path, notifier: Any, **kw: Any) -> Monitor:
    """``for_service`` with every folder in ``tmp_path``: nothing touches the real ``~/velocity-data``."""
    kw.setdefault("ledger_path", tmp_path / "ledger" / "paper.jsonl")
    return for_service(kw.pop("mode", "PAPER"), RuntimeLayout(tmp_path / "velocity-runtime"), calendar=CAL,
                       notifier_from=lambda: notifier, alert_folder=tmp_path / "alerts",
                       halt_folder=tmp_path / "halts", backup_destination=tmp_path / "backups", **kw)


def test_the_operators_kill_command_reaches_the_operator_once_urgent_and_between_events(tmp_path: Path) -> None:
    """D19's kill switch: the operator's FLATTEN, recorded by ``scripts/velocity_kill.py`` in the mode's halt file
    between an OPEN and a CLOSE, reaches the operator within a tick through the monitor's own reader of that file,
    urgent and with what to do; risk's own check at the CLOSE records the same id, so it is told once."""
    nxt = SESSIONS[SESSIONS.index(DAY) + 1]
    at = CAL.open_utc(nxt) + dt.timedelta(hours=2)
    out = io.StringIO()
    code = velocity_kill.main(["--mode", "PAPER", "kill", "FLATTEN", "--words", "sell everything now"],
                              folder=tmp_path / "halts", now=lambda: at, out=out,
                              ledger=lambda mode: tmp_path / "ledger" / "kill.jsonl")
    assert code == 0, out.getvalue()
    notifier = FakeNotifier()
    m = service_monitor(tmp_path, notifier)
    for minutes in (1, 2, 3):
        m.tick(at + dt.timedelta(minutes=minutes))
    assert notifier.count("URGENT: OPERATOR_KILL halt, FLATTEN on the whole account.") == 1
    assert notifier.count(ADVICE[Trigger.OPERATOR_KILL]) == 1
    clock = SimClock(CAL)
    clock.advance(Event(CAL.close_utc(nxt), Phase.CLOSE, nxt))
    alerts = Alerts("PAPER", outbox_path("PAPER", tmp_path / "alerts"))
    r = risk(tmp_path, mode="PAPER", limits=PAPER_LIMITS, account=Account(PAPER_ACCOUNT), clock=clock,
             halts=HaltBook("PAPER", HaltFile(halt_path("PAPER", tmp_path / "halts")), sessions=CAL), alerts=alerts,
             exposure=Fixed(flat("300000")))
    assert Trigger.OPERATOR_KILL in {h.trigger for h in r.halt_state().halts}  # risk's next check binds it
    m.after_event(CAL.close_utc(nxt))
    assert notifier.count("OPERATOR_KILL halt") == 1


def test_the_weekly_login_reminder_comes_once_a_week_through_the_monitor(tmp_path: Path) -> None:
    """S13-P05's reminder (Sunday 17:00 Pacific), recorded by the monitor on the wall clock and delivered: once each
    week, not urgent; a replay records none."""
    readings = Readings()
    notifier = FakeNotifier()
    m = monitor(tmp_path, readings, notifier)
    sunday = dt.datetime(2026, 9, 13, 12, 0, tzinfo=ZoneInfo("America/Los_Angeles"))
    for now in every(sunday, 8 * 24, step_minutes=120):
        readings.backup = now - dt.timedelta(hours=10)  # the daily backup keeps running
        m.tick(now)
    ids = [a.alert_id for a in m._alerts.all() if a.alert_id.startswith("ibkr-")]  # type: ignore[union-attr]
    assert ids == ["ibkr-weekly-login-2026-09-13", "ibkr-weekly-login-2026-09-20"]
    assert notifier.count("IBKR weekly login due") == 2 and notifier.count("URGENT: IBKR weekly login") == 0
    replay = Monitor("BACKTEST", alerts=Alerts("BACKTEST"), sources=readings.sources())
    replay.tick(dt.datetime(2026, 9, 13, 18, 0, tzinfo=ZoneInfo("America/Los_Angeles")))
    assert not any(a.alert_id.startswith("ibkr-") for a in replay._alerts.all())  # type: ignore[union-attr]


def test_the_weekly_login_reminder_needs_no_link_source(tmp_path: Path) -> None:
    """Juno's S18-P06 review P2-2: the reminder needs no Gateway, so it is recorded with no link source wired and
    with one whose reader fails; only the Gateway-down alert needs a status, so none is recorded."""

    def broken() -> Any:
        raise ConnectionError("the Gateway's port is closed")

    sunday = dt.datetime(2026, 9, 13, 17, 30, tzinfo=ZoneInfo("America/Los_Angeles"))
    assert login_alerts(None, sunday, Alerts("BACKTEST")) == ["ibkr-weekly-login-2026-09-13"]  # no status: the reminder
    for name, link in (("none", None), ("broken", broken)):
        (tmp_path / name).mkdir()
        notifier = FakeNotifier()
        m = Monitor("PAPER", alerts=outbox(tmp_path / name), notifier=notifier, sources=Sources(link=link))
        m.tick(sunday)
        m.tick(sunday + dt.timedelta(hours=1))  # 18:30 Pacific: before the digest's time
        ids = [a.alert_id for a in m._alerts.all()]  # type: ignore[union-attr]
        assert ids == ["ibkr-weekly-login-2026-09-13"] and notifier.count("IBKR weekly login due") == 1, name


def test_an_unprotected_position_is_told_at_once_and_again_each_window_through_deliver(tmp_path: Path) -> None:
    """The one repeat risk names (§5.2 rule P): a protective stop vetoed at send time for want of a fresh price, tried
    at 10:31, 10:36, 10:44 and 10:46 ET, reaches the operator urgent at once and again in the next
    ``risk.unprotected_alert_minutes`` window, not at every attempt; ``after_event`` delivers each."""
    from test_s13_p07_rule_p import MIN, OPEN, position, send
    r, approval, log, _ = position(tmp_path, {})
    notifier = FakeNotifier()
    m = Monitor("PAPER", alerts=r.alerts, notifier=notifier)
    for n, minute in enumerate((61, 66, 74, 76)):
        send(r, log, approval, "19", at=OPEN + minute * MIN, read_id=f"R{n}")
        m.after_event(OPEN + minute * MIN + dt.timedelta(seconds=10))
    assert notifier.count("URGENT: the protective stop of NASDAQ:AAA was vetoed at send time") == 2
    assert len(notifier.sent) == 2


def test_every_trigger_says_what_to_do_before_its_reason() -> None:
    assert set(ADVICE) == set(Trigger) and all(text.strip().endswith(".") for text in ADVICE.values())
    book = HaltBook("BACKTEST", sessions=CAL)
    halt = book.trip(Trigger.STALE_INPUT, text="x" * 2000, at=close(DAY))
    _, text, _ = halt_alert(halt)
    alerts = Alerts("BACKTEST")
    alerts.add("halt:long", text, at=close(DAY))
    assert ADVICE[Trigger.STALE_INPUT] in alerts.all()[0].text  # the outbox's cut shortens only the reason


# --------------------------------------------------------------------------- the service's monitor (P2-3's wiring)


def test_for_service_builds_the_modes_monitor_with_its_own_reader_of_the_halt_file(tmp_path: Path) -> None:
    """The PAPER process's one call: the mode's outbox file, the Keychain's notifier, the health file in the runtime
    folder and the monitor's own reader of the halt file, which it never writes. A Keychain that cannot be read leaves
    no notifier (the alerts wait in the outbox); a replay gets no outbox, no notifier and no halt file."""
    late = close(DAY) + dt.timedelta(hours=4)
    (tmp_path / "halts").mkdir()
    book = HaltBook("PAPER", HaltFile(halt_path("PAPER", tmp_path / "halts")), sessions=CAL)  # risk's, or S17-P03's
    halt = book.trip(Trigger.STALE_INPUT, text=f"the data refresh for {DAY} did not finish by 20:00 ET", at=late)
    written = halt_path("PAPER", tmp_path / "halts").read_bytes()
    notifier = FakeNotifier()
    m = service_monitor(tmp_path, notifier)
    tick = m.tick(late + dt.timedelta(minutes=1))
    assert halt_alert(halt)[0] in tick.recorded and notifier.count("STALE_INPUT halt") == 1
    in_outbox = {a.alert_id: a for a in Alerts("PAPER", outbox_path("PAPER", tmp_path / "alerts")).all()}
    assert sorted(in_outbox) == [f"halt:{halt.halt_id}", "health:backup:20260905T000100Z"]  # no backup set yet
    assert all(a.delivered_at is not None for a in in_outbox.values())
    assert halt_path("PAPER", tmp_path / "halts").read_bytes() == written  # read, never written
    health = hc.read_health(RuntimeLayout(tmp_path / "velocity-runtime").health_path("PAPER"), late).health
    assert health is not None and health.mode == "PAPER"
    assert health.check(Name.DISK).level is not Level.UNKNOWN  # the ledger's volume, through its nearest folder
    assert health.check(Name.BACKUP).level is Level.FAIL  # no complete set in the destination yet
    assert health.check(Name.GATEWAY).level is Level.UNKNOWN  # the paper day wires the link (S17-P03)

    def locked_keychain() -> Any:
        raise OSError("the login keychain is locked")

    quiet = service_monitor(tmp_path, None)
    quiet_too = for_service("PAPER", RuntimeLayout(tmp_path / "velocity-runtime"), ledger_path=None, calendar=CAL,
                            notifier_from=locked_keychain, alert_folder=tmp_path / "alerts",
                            halt_folder=tmp_path / "halts")
    assert quiet.deliver(late) is None and quiet_too.deliver(late) is None  # never raises; the alerts wait
    replay = service_monitor(tmp_path / "replay", notifier, mode="BACKTEST", ledger_path=None)
    replay.tick(late)
    assert replay.deliver(late) is None and not (tmp_path / "replay" / "alerts").exists()
    assert not (tmp_path / "replay" / "halts").exists() and notifier.count("STALE_INPUT halt") == 1
    with pytest.raises(ValueError, match="unknown mode"):
        service_monitor(tmp_path, notifier, mode="SHADOW")


# --------------------------------------------------------------------------- the watchdog (from outside)


def test_the_watchdog_tells_once_when_the_service_is_not_alive(tmp_path: Path) -> None:
    path = tmp_path / "paper.health.json"
    alerts = outbox(tmp_path)
    notifier = FakeNotifier()
    assert watchdog("PAPER", path, alerts, notifier, T0) == "health:process:never"
    assert watchdog("PAPER", path, alerts, notifier, T0 + dt.timedelta(minutes=5)) == "health:process:never"
    assert notifier.count("service has never written its health file: it is not running, or one step") == 1
    assert "URGENT" in notifier.sent[0]
    m = Monitor("PAPER", alerts=None, health_path=path)
    m.tick(T0 + dt.timedelta(minutes=10))
    assert watchdog("PAPER", path, alerts, notifier, T0 + dt.timedelta(minutes=14)) is None  # alive
    found = watchdog("PAPER", path, alerts, notifier, T0 + dt.timedelta(minutes=16))
    assert found == "health:process:20260908T151000Z"
    assert notifier.count("has not written its health file since 2026-09-08 15:10 UTC: it is not running") == 1


def test_a_health_file_that_cannot_be_read_is_named_so_not_as_never_written(tmp_path: Path) -> None:
    """Juno's S18-P06 round-3 R3-P3-5: a file that is there but damaged is not "never written"; the message says it
    cannot be read and why (``HealthRead.problem``), while a missing file still says "never written"."""
    path = tmp_path / "paper.health.json"
    path.write_text("{not json", encoding="utf-8")
    alerts = outbox(tmp_path)
    notifier = FakeNotifier()
    assert watchdog("PAPER", path, alerts, notifier, T0) == "health:process:never"
    [text] = [a.text for a in alerts.all()]
    assert "has a health file that cannot be read: the health file cannot be read (" in text
    assert "never written" not in text and "it is not running, or one step" in text
    assert notifier.count("health file that cannot be read") == 1
    (tmp_path / "gone").mkdir()
    gone = outbox(tmp_path / "gone")
    watchdog("PAPER", tmp_path / "gone" / "none.json", gone, FakeNotifier(), T0)
    assert "has never written its health file" in gone.all()[0].text


def test_the_watchdog_still_tells_when_the_outbox_cannot_record_its_alert(tmp_path: Path,
                                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    """A full disk and a stopped service: the PROCESS alert cannot be recorded, so the watchdog (a new process every
    5 minutes, which can remember nothing) sends it straight through the notifier at the first run or two after the
    file went stale and again each 6 hours, not at every run; a notifier that fails never raises."""
    path = tmp_path / "paper.health.json"
    Monitor("PAPER", alerts=None, health_path=path).tick(T0)  # the service's last tick

    monkeypatch.setattr(alerts_module, "append_lines", no_space)
    notifier = FakeNotifier()
    told = []  # the minutes after the last tick at which a run sent it
    for minutes in range(6, 13 * 60, 5):  # a run every 5 minutes for 13 hours
        before = len(notifier.sent)
        watchdog("PAPER", path, outbox(tmp_path), notifier, T0 + dt.timedelta(minutes=minutes))
        if len(notifier.sent) > before:
            told.append(minutes)
    assert told == [6, 11, 6 * 60 + 6, 6 * 60 + 11, 12 * 60 + 6, 12 * 60 + 11]  # not at each of the 155 runs
    assert all("URGENT: Velocity's PAPER service has not written its health file since" in t for t in notifier.sent)
    broken = FakeNotifier(fails=1, other=RuntimeError)
    assert watchdog("PAPER", path, outbox(tmp_path), broken, T0 + dt.timedelta(minutes=6)) is not None


def test_on_a_full_disk_the_watchdog_names_it_and_sends_the_waiting_alerts_only_on_its_schedule(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Juno's S18-P06 review P3-3 and P2-1 from outside: with the disk full the health file goes stale while the
    service may still run, so when the watchdog's own probe cannot write in the outbox's folder it names a likely
    full disk (and the stops to check in TWS), not "not running". The outbox's waiting alerts cannot be marked either,
    so they go with the direct send (the first two runs, then every 6 hours), never at each run. A disk that still
    takes writes gives the usual text, with the free space when it is under 2 GB, whatever its reader does."""
    path = tmp_path / "paper.health.json"
    Monitor("PAPER", alerts=None, health_path=path).tick(T0)  # the service's last tick

    def unreadable() -> int:
        raise OSError("disk_usage failed")

    for name, free_bytes, note in (("low", lambda: GIB, " minutes (only 1.0 GB free on the disk). If"),
                                   ("unread", unreadable, " minutes. If"), ("room", lambda: 50 * GIB, " minutes. If")):
        (tmp_path / name).mkdir()
        quiet = FakeNotifier()
        room = outbox(tmp_path / name)
        watchdog("PAPER", path, room, quiet, T0 + dt.timedelta(minutes=6), free_bytes=free_bytes)
        [text] = [a.text for a in room.all()]
        assert "it is not running, or one step has held its loop for more than 5" + note in text, name
        assert "cannot be written" not in text and text.endswith("--mode PAPER status)."), name  # not cut
        assert quiet.count("it is not running, or one step") == 1 and not list((tmp_path / name).glob(".*probe")), name
    seven_pending(outbox(tmp_path))
    monkeypatch.setattr(alerts_module, "append_lines", no_space)
    notifier = FakeNotifier()
    runs = 0
    for minutes in range(6, 13 * 60, 5):
        runs += 1
        watchdog("PAPER", path, outbox(tmp_path), notifier, T0 + dt.timedelta(minutes=minutes), free_bytes=lambda: 0)
    told = [t for t in notifier.sent if "service has not written its health file" in t]
    assert len(told) == 6 and runs == 155  # minutes 6, 11, 366, 371, 726 and 731, as the direct send's schedule
    assert all("its data folder cannot be written (0.0 GB free: the disk is likely full)" in t
               and "Check your positions' stops in TWS" in t and "it is not running, or one step" not in t
               for t in told)
    assert [notifier.count(f"pending alert number {n}.") for n in range(7)] == [6] * 7  # the 6th and 7th too
    blind = FakeNotifier()  # no free-space reader: the failed probe alone names it
    watchdog("PAPER", path, outbox(tmp_path), blind, T0 + dt.timedelta(minutes=6))
    assert blind.count("its data folder cannot be written (the disk is likely full)") == 1


def test_the_watchdog_delivers_at_every_run_while_the_folder_takes_writes_and_on_its_schedule_once_it_does_not(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The code review of Kai's round 1 fixes: whether the watchdog delivers the outbox at a run depends on whether
    its folder can take the marks now, not on whether its own alert was recorded. Its alert recorded at the first run
    and the disk full after: the waiting alerts go only on the schedule, not at each of the runs. An alert the outbox
    could not take for another reason (a lock held, say) while the folder still takes writes: the outbox is still
    delivered at that run, outside the schedule."""
    path = tmp_path / "paper.health.json"
    Monitor("PAPER", alerts=None, health_path=path).tick(T0)
    notifier = FakeNotifier()
    watchdog("PAPER", path, outbox(tmp_path), notifier, T0 + dt.timedelta(minutes=6))  # recorded and delivered
    seven_pending(outbox(tmp_path))
    real_append = alerts_module.append_lines
    monkeypatch.setattr(alerts_module, "append_lines", no_space)
    for minutes in range(11, 13 * 60, 5):
        watchdog("PAPER", path, outbox(tmp_path), notifier, T0 + dt.timedelta(minutes=minutes))
    assert notifier.count("service has not written its health file since") == 1  # recorded: never sent straight
    assert [notifier.count(f"pending alert number {n}.") for n in range(7)] == [5] * 7  # minutes 11, 366, 371, 726, 731
    monkeypatch.setattr(alerts_module, "append_lines", real_append)

    class Busy(Alerts):
        def add(self, alert_id: str, text: str, *, urgent: bool = False, at: dt.datetime) -> bool:
            return False  # as when the outbox's lock is held: logged by Alerts.add, nothing recorded

    (tmp_path / "busy").mkdir()
    Monitor("PAPER", alerts=None, health_path=tmp_path / "busy" / "h.json").tick(T0)
    busy = Busy("PAPER", tmp_path / "busy" / "paper.jsonl")
    Alerts("PAPER", busy.path).add("halt:waiting", "a halt that waits.", urgent=True, at=T0)
    late = FakeNotifier()
    watchdog("PAPER", tmp_path / "busy" / "h.json", busy, late, T0 + dt.timedelta(minutes=31))  # outside the schedule
    assert late.count("a halt that waits.") == 1 and busy.pending() == []


def test_read_health_never_raises_on_a_bad_check_and_a_file_from_the_future_is_not_alive(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """Juno's S18-P06 review P3-2: a check that is not an object reads as a file that cannot be read (the status
    command prints that, no traceback); a file dated more than ``CLOCK_FAIL`` ahead of the clock (a clock that ran
    ahead and was set right) is not alive, and the watchdog says so, straight through the notifier too when the outbox
    cannot record it (no schedule can be counted from a time ahead); a few seconds ahead is still alive."""
    path = RuntimeLayout(tmp_path / "velocity-runtime").health_path("PAPER")
    path.parent.mkdir(parents=True)
    record = {"schema": "velocity.health.v1", "mode": "PAPER", "written_at": "2026-09-08T15:00:00Z", "level": "OK",
              "checks": ["DISK"]}
    with pytest.raises(ValueError, match="each check in the health file is an object"):
        hc.Health.from_record(record)
    path.write_text(json.dumps(record))
    bad = hc.read_health(path, T0)
    assert bad.health is None and not bad.alive and "cannot be read" in str(bad.problem)
    assert mon.main(["--mode", "PAPER", "status"], home=tmp_path) == 1
    assert "NOT ALIVE (the health file cannot be read" in capsys.readouterr().out
    ahead = T0 + dt.timedelta(days=2)
    Monitor("PAPER", alerts=None, health_path=path).tick(ahead)
    future = hc.read_health(path, T0)
    assert future.health is not None and not future.alive and "ahead of this clock" in str(future.problem)
    assert hc.read_health(path, ahead - hc.CLOCK_FAIL).alive  # 30 seconds ahead: still alive
    notifier = FakeNotifier()
    assert watchdog("PAPER", path, outbox(tmp_path), notifier, T0) == "health:process:20260910T150000Z"
    assert notifier.count("has not rewritten its health file, dated 2026-09-10 15:00 UTC, ahead of this clock") == 1
    monkeypatch.setattr(alerts_module, "append_lines", no_space)
    (tmp_path / "full").mkdir()
    direct = FakeNotifier()
    assert watchdog("PAPER", path, outbox(tmp_path / "full"), direct, T0) == "health:process:20260910T150000Z"
    assert direct.count("ahead of this clock") == 1


def test_the_status_command_reads_the_health_file_and_never_writes(tmp_path: Path,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    assert mon.main(["--mode", "PAPER", "status"], home=tmp_path) == 1
    assert "NOT ALIVE" in capsys.readouterr().out and not (tmp_path / "velocity-runtime").exists()
    path = RuntimeLayout(tmp_path / "velocity-runtime").health_path("PAPER")
    Monitor("PAPER", alerts=None, health_path=path).tick(dt.datetime.now(UTC))
    assert mon.main(["--mode", "PAPER", "status"], home=tmp_path) == 0
    out = capsys.readouterr().out
    assert "PAPER: alive" in out and "DISK" in out
    notifier = FakeNotifier()
    assert mon.main(["--mode", "PAPER", "watchdog"], home=tmp_path, notifier_from=lambda: notifier) == 0
    assert notifier.sent == []


# --------------------------------------------------------------------------- the inventory (task 3)


ALERT_ID = re.compile(r"""(?:_alert|\.add|_record|_warn|alert_id["']?\s*[=:]|alert\()\(?\s*f?["']([a-z][a-z-]*?)"""
                      r"""(?::|-\{|\{)""")


def test_the_inventory_lists_every_alert_the_code_records() -> None:
    """docs/runbooks/OPERATOR_ALERTS.md names every alert id prefix the code records or sends, so a new alert is
    checked against the list and none is sent twice."""
    doc = (ROOT / "docs" / "runbooks" / "OPERATOR_ALERTS.md").read_text(encoding="utf-8")
    found: set[str] = set()
    for path in (ROOT / "velocity").rglob("*.py"):
        for line in path.read_text(encoding="utf-8").splitlines():
            found.update(ALERT_ID.findall(line))
    found |= {"halt", "overdue", "halt-state", "health", "health-digest", "ibkr-weekly-login", "ibkr-gateway-down"}
    assert {"plan", "resume", "hold", "kept-order", "stop-clamped", "service-stopped", "service-refused",
            "restart-record"} <= found
    missing = sorted(p for p in found if f"`{p}" not in doc)
    assert missing == [], missing


def test_read_health_reads_a_deeply_nested_file_as_one_that_cannot_be_read(tmp_path: Path) -> None:
    """Juno's S18-P06 round 2 review R2-P3-2: 100,000 nested brackets raise ``RecursionError``; ``read_health`` still
    never raises on the file's content."""
    path = tmp_path / "paper.health.json"
    path.write_text("[" * 100_000 + "]" * 100_000)
    bad = hc.read_health(path, T0)
    assert bad.health is None and not bad.alive and "cannot be read" in str(bad.problem)
