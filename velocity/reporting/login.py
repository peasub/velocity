"""The weekly IBKR login reminder and the Gateway-down alert (S13-P05; D3 weekly login, D19 "telegram works for me";
ADR-017 rules 7 and 9; ARCHITECTURE §3.2 ``CONNECTION_LOST``; docs/runbooks/IBKR_WEEKLY_LOGIN.md).

Telemetry only (ARCHITECTURE §1): it reads the connection's `LinkStatus` and records alerts in the mode's outbox
(`velocity.reporting.alerts`), delivered by Telegram (`velocity.reporting.notify`). It never changes decision state
and sends nothing to IBKR; the link state alone stops the sends (`velocity.broker.link`).

- **The reminder**, once a week by its id: from Sunday 17:00 in Los Angeles (the runbook's time, before the evening
  login), for `REMINDER_WINDOW`, so a process started late that evening still sends it. When IBKR's weekly logout
  falls is UNVERIFIED until V13-03 (S17-P07): IBKR's pages say Saturday night, Sunday 01:00 ET or Monday (research 10
  §2.4). A logout before the reminder is caught by the alert below.
- **The alert**, urgent, once per outage (its id is the time the link stopped being readable): after
  `DOWN_ALERT_AFTER` without a readable link, whatever the cause. From the API a logged-out Gateway and a stopped one
  look the same, a closed port (INFERRED until V13-03), so the text names both. The wait lets the Gateway's nightly
  auto-restart pass without a message (its length UNVERIFIED until S17-P07).
- **Delivery** right away when a notifier is given; a failure leaves the alerts pending for the outbox's sender
  (S18-P06) and never raises.
"""

from __future__ import annotations

import datetime as dt
import logging
from zoneinfo import ZoneInfo

from velocity.broker.link import LinkState, LinkStatus
from velocity.data.bars import as_utc
from velocity.reporting.alerts import Alerts, deliver
from velocity.reporting.notify import Notifier

log = logging.getLogger(__name__)

UTC = dt.timezone.utc
LOGIN_ZONE = ZoneInfo("America/Los_Angeles")  # the runbook's times are Pacific (the operator's)
REMINDER_WEEKDAY = 6  # Sunday (Monday is 0)
REMINDER_TIME = dt.time(17, 0)
REMINDER_WINDOW = dt.timedelta(hours=12)
DOWN_ALERT_AFTER = dt.timedelta(minutes=10)
RUNBOOK = "docs/runbooks/IBKR_WEEKLY_LOGIN.md"
WHAT = {LinkState.DOWN: "is down or logged out",
        LinkState.LINK_LOST: "has lost its link to IBKR (code 1100)",
        LinkState.RESTART_NEEDED: "lost its session data (code 1101) and has not reconnected"}


def reminder_due(now: dt.datetime) -> dt.datetime | None:
    """This week's reminder time (UTC) while ``now`` is within `REMINDER_WINDOW` after it, else None."""
    now = as_utc(now, "now")
    local = now.astimezone(LOGIN_ZONE)
    day = local.date() - dt.timedelta(days=(local.weekday() - REMINDER_WEEKDAY) % 7)
    due = dt.datetime.combine(day, REMINDER_TIME, tzinfo=LOGIN_ZONE)
    if due > local:
        due = dt.datetime.combine(day - dt.timedelta(days=7), REMINDER_TIME, tzinfo=LOGIN_ZONE)
    due_utc = due.astimezone(UTC)
    return due_utc if now < due_utc + REMINDER_WINDOW else None


def login_alerts(status: LinkStatus | None, now: dt.datetime, alerts: Alerts,
                 notifier: Notifier | None = None) -> list[str]:
    """Record the reminder and the Gateway-down alert that are due at ``now``; return the ids that were new. With a
    notifier, deliver the outbox's pending alerts right away (never raises). ``status`` None (no link read in this
    process): the reminder only, which needs no Gateway (Juno's S18-P06 review P2-2)."""
    now = as_utc(now, "now")
    new: list[str] = []
    due = reminder_due(now)
    if due is not None:
        alert_id = f"ibkr-weekly-login-{due.astimezone(LOGIN_ZONE).date().isoformat()}"
        text = ("IBKR weekly login due: when IB Gateway asks, log in on the iMac with Velocity's username and approve "
                f"on your phone ({RUNBOOK}). While it is logged out nothing is sent to IBKR; resting stops stay at IBKR.")
        if alerts.add(alert_id, text, urgent=False, at=now):
            new.append(alert_id)
    since = status.down_since if status is not None else None
    if status is not None and not status.readable and since is not None and now - since >= DOWN_ALERT_AFTER:
        since = as_utc(since, "down_since")
        alert_id = f"ibkr-gateway-down-{since:%Y%m%dT%H%M%SZ}"
        text = (f"IB Gateway {WHAT.get(status.state, 'is not linked')} since {since:%Y-%m-%d %H:%M} UTC: nothing is "
                "sent to IBKR, and resting stops stay at IBKR. If it is the weekly logout or an iMac restart, log in on "
                f"the iMac ({RUNBOOK}); after it Velocity sends nothing until it has read IBKR's open orders again.")
        if alerts.add(alert_id, text, urgent=True, at=now):
            new.append(alert_id)
    if new and notifier is not None:
        try:
            deliver(alerts, notifier, at=now)
        except Exception as exc:  # telemetry never stops the process; the alerts stay pending
            log.warning("login alerts not delivered now (kept): %s", type(exc).__name__)
    return new
