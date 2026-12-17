"""The reconciler's records (S14-P03 design §4, §7; K3 brings the first ones). Pure: no clock, no I/O.

K3 needs ``Problem`` and the problem codes. The other enums and records of design §4 (``Trigger``, ``ItemClass``,
``Item``, ``Request``, ``Security``, ``Reconciliation`` …) come with K4 and K5, and K5 moves ``PROBLEM_CODES`` into the
ledger's check (``velocity.ledger.reconciliation``), from where this module then imports it (design §7, round-2 P3-1).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from velocity.reporting.redact import redact

# Design §7's problem codes; each one makes the run a MISMATCH. ``KEY_CONFLICT`` and ``INTENT_MISMATCH`` are the one
# matcher's (``velocity.broker.keys``; a test keeps them equal).
PROBLEM_CODES = (
    "LINK_NOT_CONNECTED", "READ_STALE", "LINK_EVENT_DURING_READ", "READS_TORN", "READ_FAILED", "ACCOUNT_KIND",
    "ACCOUNT_NOT_ALLOWED", "BACKFILL_REFUSED", "BACKFILL_INCOMPLETE", "FLEX_UNREADABLE", "FLEX_ID_MISMATCH",
    "EXPECTED_UNREADABLE", "KEY_CONFLICT", "INTENT_MISMATCH", "TERMINAL_INTENT_OPEN", "TERMINAL_INTENT_FILL", "OVER_FILL",
    "WRITE_AHEAD_BROKEN", "EVENTS_TO_BACKFILL", "INTENT_IN_DOUBT", "SETTLE_NOT_PASSED")
# The problems of the broker reads (design §5 step 2): any of them makes ``reads_complete`` false, so the run has no
# ``held`` and records no items (P2-5).
READ_PROBLEMS = PROBLEM_CODES[:7]


@dataclass(frozen=True)
class Problem:
    """One reason a run is a MISMATCH (design §4, §7). ``con_id`` is the security it names, None for the account;
    ``detail`` is free text and is redacted here, so no token or account number reaches the record (ADR-002 rule 7);
    ``refs`` are the ``exec_id_base``s of a ``BACKFILL_REFUSED`` or ``FLEX_ID_MISMATCH`` and ``sessions`` their New York
    dates (P2-6)."""

    code: str
    con_id: int | None
    detail: str
    refs: tuple[str, ...] = ()
    sessions: tuple[dt.date, ...] = ()

    def __post_init__(self) -> None:
        if self.code not in PROBLEM_CODES:
            raise ValueError(f"unknown problem code {self.code!r} (design §7)")
        if self.con_id is not None and (type(self.con_id) is not int or self.con_id < 1):
            raise ValueError("con_id is a whole number above 0, or None for the account")
        if not isinstance(self.detail, str) or not self.detail:
            raise ValueError("a problem says what happened")
        if not isinstance(self.refs, tuple) or not all(isinstance(r, str) and r for r in self.refs):
            raise ValueError("refs are exec_id_bases")
        if not isinstance(self.sessions, tuple) or not all(type(s) is dt.date for s in self.sessions):
            raise ValueError("sessions are dates")
        object.__setattr__(self, "detail", redact(self.detail))
