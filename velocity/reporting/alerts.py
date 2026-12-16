"""The operator's alerts: an outbox delivered by Telegram (S12-P05; D19: "telegram works for me", operator,
2026-10-11; ARCHITECTURE §3.2). Telemetry only: an alert never changes decision state, and a failure to record or
send one never stops risk or the engine loop.

- **Who writes:** ``velocity.risk`` for every halt and release (urgent for an unexplained quantity, the operator's
  kill command and a result pending past its deadline), for an exit it vetoed on a held position (contract or
  exposure unknown or unreadable; Juno's S12-P02 review, N2) and, urgent, for an order a halt would cancel that
  carries no Velocity decision, which it keeps (S13-P07 F3; ADR-018 rules 3 and 5), and under FLATTEN for every sell
  with no decision, whatever its type (Juno's F3 review, P2-1); the engine loop, in PAPER and
  LIVE, for a HOLD whose reasons say the operator must look (``orchestrator.types.ALERT_CODES``: earnings data
  unreadable, no exit plan; Juno's S11-P04 review, P2-3).
- **The outbox** (``Alerts``) takes each alert once by its id, so a halt read at every review is told once. In
  PAPER, LIVE_READ_ONLY and LIVE it is one append-only JSON Lines file of two kinds of line, an alert and a delivery
  mark, written with the research files' lock and fsync (``velocity.research.jsonl``), as the report request list
  is. DEV and BACKTEST keep it in memory, and ``deliver`` refuses them: **a replay never sends a message**.
- **Delivery** (``deliver``) sends the pending alerts, urgent ones first, through a ``Notifier`` and marks them
  delivered only after the send returned. A failed send loses nothing: they stay pending. A crash between the send
  and the mark sends them again (at least once). The notifier redacts every message (ADR-002 rule 7). Its caller is
  ``velocity.reporting.monitor`` (S18-P06): after each engine event and every minute between events, with a retry
  (Juno's S12-P05 review P2-3). Every alert id and its writer: docs/runbooks/OPERATOR_ALERTS.md.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from velocity.data.bars import as_utc
from velocity.reporting.notify import Notifier, NotifyError
from velocity.research.jsonl import LockBusy, append_lines, iso_z, locked, read_lines
from velocity.risk.approval import MODES, SIM_MODES

log = logging.getLogger(__name__)

MESSAGE_BATCH = 5  # alerts per message, far below Telegram's 4,096 characters
TEXT_CHARS = 600


@dataclass(frozen=True)
class Alert:
    alert_id: str
    text: str
    urgent: bool
    created_at: dt.datetime
    delivered_at: dt.datetime | None = None


class Alerts:
    """The alert outbox of one mode: a file in PAPER, LIVE_READ_ONLY and LIVE, memory in DEV and BACKTEST."""

    def __init__(self, mode: str, path: Path | str | None = None) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}")
        if (path is None) != (mode in SIM_MODES):
            raise ValueError("PAPER, LIVE_READ_ONLY and LIVE keep their alerts in a file; DEV and BACKTEST never do, "
                             "so a replay never writes the live outbox")
        self.mode = mode
        self.path = Path(path) if path is not None else None
        self._memory: dict[str, Alert] = {}
        self._seen: set[str] = set()

    @property
    def persisted(self) -> bool:
        return self.path is not None

    def _read(self) -> dict[str, Alert]:
        if self.path is None:
            return dict(self._memory)
        lines, problems = read_lines(self.path)
        for problem in problems:
            log.warning("alert outbox: %s", problem)
        out: dict[str, Alert] = {}
        for _, line in lines:
            try:
                if line.get("kind") == "alert" and line["alert_id"] not in out:
                    out[line["alert_id"]] = Alert(line["alert_id"], line["text"], bool(line["urgent"]),
                                                  dt.datetime.fromisoformat(line["created_at"]))
                elif line.get("kind") == "delivered" and line["alert_id"] in out:
                    a = out[line["alert_id"]]
                    out[a.alert_id] = Alert(a.alert_id, a.text, a.urgent, a.created_at,
                                            dt.datetime.fromisoformat(line["delivered_at"]))
            except (KeyError, TypeError, ValueError) as exc:
                log.warning("alert outbox: a line could not be read (%s); skipped", type(exc).__name__)
        return out

    def add(self, alert_id: str, text: str, *, urgent: bool = False, at: dt.datetime) -> bool:
        """Record an alert once by its id; True when it was new. Never raises: a failure is logged (telemetry)."""
        try:
            if alert_id in self._seen:
                return False
            created = as_utc(at, "at").astimezone(dt.timezone.utc)
            body = " ".join(str(text).split())[:TEXT_CHARS]
            if self.path is None:
                new = alert_id not in self._memory
                if new:
                    self._memory[alert_id] = Alert(alert_id, body, urgent, created)
            else:
                with locked(self.path):
                    new = alert_id not in self._read()
                    if new:
                        append_lines(self.path, [{"kind": "alert", "alert_id": alert_id, "text": body,
                                                  "urgent": urgent, "created_at": iso_z(created)}])
            self._seen.add(alert_id)
            return new
        except Exception as exc:  # telemetry never stops a review (ARCHITECTURE §1)
            log.error("alert %s could not be recorded: %s: %s", alert_id, type(exc).__name__, exc)
            return False

    def all(self) -> list[Alert]:
        return sorted(self._read().values(), key=lambda a: (a.created_at, a.alert_id))

    def pending(self) -> list[Alert]:
        """Undelivered alerts, urgent ones first, then oldest first."""
        return sorted((a for a in self._read().values() if a.delivered_at is None),
                      key=lambda a: (not a.urgent, a.created_at, a.alert_id))

    def mark_delivered(self, alert_ids: Iterable[str], channel: str, at: dt.datetime) -> None:
        """Record that the operator was told; call it only after the send returned."""
        ids = list(alert_ids)
        when = as_utc(at, "at").astimezone(dt.timezone.utc)
        if self.path is None:
            for i in ids:
                a = self._memory[i]
                self._memory[i] = Alert(a.alert_id, a.text, a.urgent, a.created_at, when)
            return
        with locked(self.path):
            append_lines(self.path, [{"kind": "delivered", "alert_id": i, "channel": channel,
                                      "delivered_at": iso_z(when)} for i in ids])


@dataclass(frozen=True)
class Delivery:
    sent: tuple[str, ...]
    pending: tuple[str, ...]
    error: str | None


def message(alerts: Iterable[Alert], mode: str) -> str:
    lines = [f"Velocity ({mode}) needs your attention:"]
    for a in alerts:
        lines.append(f"- {'URGENT: ' if a.urgent else ''}{a.text} ({a.created_at:%Y-%m-%d %H:%M} UTC)")
    return "\n".join(lines)


def deliver(alerts: Alerts, notifier: Notifier, *, at: dt.datetime) -> Delivery:
    """Send every pending alert, ``MESSAGE_BATCH`` per message, marking a batch delivered only after its send. DEV and
    BACKTEST never send (S12-P05): their outbox is refused."""
    if alerts.mode in SIM_MODES:
        raise ValueError(f"{alerts.mode} never sends a message: alerts are delivered in PAPER, LIVE_READ_ONLY and LIVE")
    waiting = alerts.pending()
    sent: list[str] = []
    for start in range(0, len(waiting), MESSAGE_BATCH):
        batch = waiting[start:start + MESSAGE_BATCH]
        try:
            notifier.send(message(batch, alerts.mode))
        except NotifyError as exc:
            log.warning("alerts not delivered (kept for the next run): %s", exc)
            return Delivery(tuple(sent), tuple(a.alert_id for a in waiting[start:]), str(exc))
        try:
            alerts.mark_delivered((a.alert_id for a in batch), notifier.channel, at)
        except (LockBusy, OSError, ValueError) as exc:  # sent, not marked: sent once more next time (at least once)
            return Delivery(tuple(sent), tuple(a.alert_id for a in waiting[start:]), f"sent, not marked: {exc}")
        sent.extend(a.alert_id for a in batch)
    return Delivery(tuple(sent), (), None)
