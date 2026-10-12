"""Data quality gates for daily bars (S05-P05). A gate never fixes data; it reports issues and marks bars."""

from __future__ import annotations

import datetime as dt
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Protocol

from velocity.data.bars import Bar


class Sessions(Protocol):
    def sessions(self, start: dt.date, end: dt.date) -> list[dt.date]: ...
    def close_utc(self, session: dt.date) -> dt.datetime: ...


@dataclass(frozen=True)
class Issue:
    gate: str  # IMPOSSIBLE, NEGATIVE_VOLUME, DUPLICATE, LOOK_AHEAD, MISSING, STALE
    security_id: str
    session: dt.date | None
    detail: str


def check_bars(bars: Iterable[Bar], calendar: Sessions | None = None, expected_last: dt.date | None = None) -> list[Issue]:
    """Checks one security's or many securities' bars. With a calendar, also checks look-ahead and gaps;
    with `expected_last` (the last closed session), also checks staleness."""
    bars = list(bars)
    issues: list[Issue] = []
    for b in bars:
        prices = (b.open, b.high, b.low, b.close)
        if min(prices) <= 0:
            issues.append(Issue("IMPOSSIBLE", b.security_id, b.session, "a price is zero or negative"))
        elif b.high < b.low or not (b.low <= b.open <= b.high) or not (b.low <= b.close <= b.high):
            issues.append(Issue("IMPOSSIBLE", b.security_id, b.session, "open/close outside the low-high range"))
        if b.volume < 0:
            issues.append(Issue("NEGATIVE_VOLUME", b.security_id, b.session, f"volume {b.volume}"))
        if calendar is not None and b.known_at < calendar.close_utc(b.session):
            issues.append(Issue("LOOK_AHEAD", b.security_id, b.session, "known before the session closed"))
    counts = Counter((b.security_id, b.session) for b in bars)
    issues += [Issue("DUPLICATE", sid, day, f"{n} bars for one session") for (sid, day), n in counts.items() if n > 1]
    by_security: dict[str, list[dt.date]] = {}
    for b in bars:
        by_security.setdefault(b.security_id, []).append(b.session)
    for sid, days in by_security.items():
        have = set(days)
        if calendar is not None:
            for day in calendar.sessions(min(have), max(have)):
                if day not in have:
                    issues.append(Issue("MISSING", sid, day, "no bar for a trading session"))
        if expected_last is not None and max(have) < expected_last:
            issues.append(Issue("STALE", sid, max(have), f"newest bar {max(have)}, expected {expected_last}"))
    return issues


def mark(bars: Iterable[Bar], issues: Iterable[Issue]) -> list[Bar]:
    """Returns the bars with quality SUSPECT where a gate fired on that bar (the data itself is unchanged)."""
    flagged = {(i.security_id, i.session) for i in issues if i.gate in ("IMPOSSIBLE", "NEGATIVE_VOLUME", "DUPLICATE", "LOOK_AHEAD")}
    return [b.with_quality("SUSPECT") if (b.security_id, b.session) in flagged else b for b in bars]
