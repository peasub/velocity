"""The settings records each start writes: ``config_loaded`` and, on any change, ``config_changed`` (S14-P01).

docs/DATA_CONTRACTS.md §3; ADR-002 rules 2, 3, 5, 6 and 7; ARCHITECTURE §6; requirements DE-3 (a decision ledger that
says which settings a run used) and DE-4 (telemetry with no side effects).

- ``startup_records(settings, previous, ...)`` builds both records from the loaded ``Settings`` and the previous
  start's ``config_loaded`` (read from the mode's ledger before this start appends anything). S14-P07's start sequence
  is its one caller: it appends ``loaded`` and then ``changed`` (when not None) to the mode's ledger before any
  decision. Nothing here touches the ledger, the broker or an order.
- **Every field** of §3: ``config_loaded`` adds the start's ``engine_version`` and ``created_at`` to
  ``Settings.loaded_record()`` (mode, ``mode_file``, hashes, commit, values, ``knob_values``, the masked allow-list
  and its HMAC); ``config_changed`` adds ``alert_sent`` and ``created_at`` to ``loader.changed_record`` (the changed
  keys with their old and new values, the two flags, and the old and new masked allow-list forms and HMACs). It never
  names a ``risk.*`` key or a RISK knob, even when the previous record holds one (Juno's S14-P01 review, P3-1).
- **The allow-list** shows only as ``redact.mask_account`` forms and its HMAC-SHA256 keyed by ``velocity-receipt-key``,
  never as an id; ``velocity.config.load`` refuses a non-empty list without that key (ADR-002 rules 2 and 7).
- **An allow-list change sends a Telegram alert** through a ``velocity.reporting.notify.Notifier``: ``alert_sent`` is
  true only when ``send`` returned. A send that fails (or no notifier, when the Keychain holds no Telegram items) is
  logged through ``redact`` and changes nothing else: both records, entries and every decision are the same either way
  (ARCHITECTURE §6: "A notifier failure is logged and never blocks or changes a decision").
- The records are built from typed fields and are not passed through ``redact`` (ADR-002 rule 7), so the hashes and
  the commit survive; the ledger still refuses an account number in clear.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from typing import Any, Mapping

from velocity.config.loader import ConfigError, Settings, changed_record, is_loaded
from velocity.reporting.notify import Notifier
from velocity.reporting.redact import redact

LOG = logging.getLogger(__name__)
LOCAL_FILE_HINT = "~/velocity-data/settings.toml"


@dataclass(frozen=True)
class StartupRecords:
    """The records one start appends, in this order: ``loaded`` always, ``changed`` when the settings differ from the
    previous start's ``config_loaded`` (None on a first start or an unchanged one)."""

    loaded: dict[str, Any]
    changed: dict[str, Any] | None


def _check_start(settings: Settings, previous: Mapping[str, Any] | None, engine_version: object,
                 created_at: object) -> None:
    if not is_loaded(settings):  # a copy made with changes never passed load()'s checks (Juno's S13-P04 review, P2-3)
        raise ConfigError("the settings records are built only from the Settings velocity.config.load returned")
    if previous is not None and previous.get("mode") != settings.mode.value:
        raise ConfigError(f"the previous config_loaded is not a {settings.mode.value} record: one ledger per mode")
    if not isinstance(engine_version, str) or not engine_version.strip():
        raise ConfigError("engine_version must name the release or git commit (refusing to start)")
    if (not isinstance(created_at, dt.datetime) or created_at.tzinfo is None
            or created_at.utcoffset() != dt.timedelta(0)):
        raise ConfigError("created_at must be a UTC datetime (ADR-008; refusing to start)")


def _listed(masked: list[str] | None) -> str:
    return ", ".join(masked) if masked else "empty"


def allow_list_alert(change: Mapping[str, Any]) -> str:
    """The operator's alert for an allow-list change: masked forms only, never an id or an HMAC."""
    return (f"Velocity {change['mode']}: the account allow-list changed since the last start. "
            f"Before: {_listed(change.get('previous_allow_list_masked'))}. "
            f"Now: {_listed(change.get('allow_list_masked'))}. "
            f"If you did not change it, stop Velocity and check {LOCAL_FILE_HINT}. "
            "(The same list on both sides means the receipt key changed.)")


def _send(notifier: Notifier | None, text: str, mode: str, log: logging.Logger) -> bool:
    """True only when the send returned. Any failure is logged and swallowed: telemetry never stops a start."""
    if notifier is None:
        log.warning(redact(f"config_changed ({mode}): the allow-list changed but no notifier is set up "
                           "(no Telegram items in the Keychain); the alert was not sent"))
        return False
    try:
        notifier.send(text)
    except Exception as exc:  # NotifyError, or a notifier that breaks its contract: logged, never raised
        log.warning(redact(f"config_changed ({mode}): the allow-list alert was not sent: {type(exc).__name__}: {exc}"))
        return False
    return True


def startup_records(settings: Settings, previous: Mapping[str, Any] | None, *, engine_version: str,
                    created_at: dt.datetime, notifier: Notifier | None,
                    log: logging.Logger = LOG) -> StartupRecords:
    """Build this start's ``config_loaded`` and ``config_changed`` records (DATA_CONTRACTS §3) and send the allow-list
    alert when the list changed. ``previous`` is the newest ``config_loaded`` the mode's ledger holds, None on a first
    start. ``engine_version`` names the release or git commit; ``created_at`` is the start's UTC time. Settings that
    ``load`` did not return, a ``previous`` of another mode, a blank ``engine_version`` or a time that is not UTC
    refuses to start (``ConfigError``); a failed alert never does."""
    _check_start(settings, previous, engine_version, created_at)
    loaded = {**settings.loaded_record(), "engine_version": engine_version, "created_at": created_at}
    change = changed_record(previous, loaded, risk_knobs=settings.risk_knob_names)
    if change is None:
        return StartupRecords(loaded, None)
    sent = (_send(notifier, allow_list_alert(change), loaded["mode"], log) if change["allow_list_changed"]
            else False)
    return StartupRecords(loaded, {**change, "alert_sent": sent, "created_at": created_at})
