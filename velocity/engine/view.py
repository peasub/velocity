"""What a strategy may see at a given moment (S07-P01; DE-1, RI-6, V1 lesson 2).

Two clocks of knowledge apply to every bar:
- **availability:** a session's bar exists only once that session has closed;
- **vintage:** which version of the data is used. Live reads use only versions known by now. A backtest on
  history loaded later passes the load time as its vintage, because earlier versions were never recorded;
  that limitation is stated next to its results.
Every read is checked, and a read that would reach past the newest closed session raises LookAheadError.

Every view reads its clock's now, and on both engine clocks that is the current event's time (``SimClock``,
``RealClock``; S11-P09, Juno's S11-P01 review, F11): a decision sees what was known at its event, never what arrived
while it ran, and a replay through the same events sees the same.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import replace

from velocity.data.bars import Bar, as_utc
from velocity.data.store import BarStore
from velocity.data.universe import ticker_of
from typing import TYPE_CHECKING, Callable

from velocity.engine.clock import Clock
from velocity.research.botdata import STALE_DAYS

if TYPE_CHECKING:
    from velocity.data.earnings import Blackout, NextRelease, Scheduled, Sessions
    from velocity.research.provider import Candidate, ResearchProvider


class LookAheadError(RuntimeError):
    """A read asked for data that did not exist yet at the clock's time."""


class MarketView:
    def __init__(self, store: BarStore, clock: Clock, vintage: dt.datetime | None = None) -> None:
        if vintage is not None:
            as_utc(vintage, "vintage")  # refuses a naive vintage (ADR-008)
        # Private: decision code reads through the methods below and must not reach the store or the clock
        # (Juno's S11-P01 review, finding 6; the AST test in test_orchestrator_seam.py enforces it).
        self._store = store
        self._clock = clock
        self._vintage = vintage  # None: only data versions known by the clock's now (paper and live)

    @property
    def vintage(self) -> dt.datetime | None:
        """Read-only: decision code cannot widen what it sees (round 2, N3)."""
        return self._vintage

    def bound_to(self, clock: Clock) -> bool:
        """Whether this view reads on ``clock``: the run refuses a view on any other clock (finding 7)."""
        return self._clock is clock

    def now(self) -> dt.datetime:
        """The engine clock's now, the decision event's time: risk stamps its reviews with it (S12-P02), and the
        journal its lines (S11-P09)."""
        return self._clock.now()

    def last_closed_session(self) -> dt.date | None:
        """The newest session that has closed at the clock's now (read-only; None before the first)."""
        return self._clock.last_closed_session()

    def is_trading_day(self, day: dt.date) -> bool:
        """Whether ``day`` is an exchange session, by the clock's calendar (read-only; a calendar fact, no data): risk's
        spread rule places its window's sessions with it (S13-P07 F2, ADR-020; ADR-003: no local clock)."""
        return self._clock.is_trading_day(day)

    def _as_of(self) -> dt.datetime:
        return self._vintage or self._clock.now()

    def bars_between(self, security_id: str, start: dt.date, end: dt.date) -> list[Bar]:
        last = self._clock.last_closed_session()
        if last is None or end > last:
            raise LookAheadError(f"bars to {end.isoformat()} asked at {self._clock.now().isoformat()}; "
                                 f"the newest closed session is {last.isoformat() if last else 'none'}")
        bars = self._store.bars(security_id, start, end, self._as_of())
        late = [b for b in bars if b.session > last]
        if late:  # the store must never return these; checked again because a leak here is silent
            raise LookAheadError(f"{security_id}: the store returned unclosed sessions {late[0].session.isoformat()}")
        return bars

    def history(self, security_id: str, sessions: int) -> list[Bar]:
        """The last ``sessions`` closed bars (fewer when history is short), oldest first."""
        last = self._clock.last_closed_session()
        if last is None:
            return []
        start = last - dt.timedelta(days=sessions * 2 + 10)  # calendar days enough for the sessions asked
        return self.bars_between(security_id, start, last)[-sessions:]


class ResearchView:
    """What decision code may know of research: the provider's candidates at the engine clock's now, the decision
    event's time (ARCHITECTURE §4.4). Decision code never passes a time, so it cannot ask for research Velocity did not
    have yet. It has no vintage: what was known when is the provider's ``known_at`` (the mirror's first-seen record, or
    a replay's Drive time)."""

    def __init__(self, provider: "ResearchProvider", clock: Clock) -> None:
        self._provider = provider
        self._clock = clock
        self._snapshot: tuple[dt.datetime, tuple["Candidate", ...]] | None = None  # (now, the runs read at it)

    def bound_to(self, clock: Clock) -> bool:
        return self._clock is clock

    def now(self) -> dt.datetime:
        return self._clock.now()

    def candidates(self) -> list["Candidate"]:
        """The provider's candidates at the clock's now, read once per now (Juno's S11-P03 review, P3-8; round 2, R2-3).
        The first read at a time scans the provider (``FileResearchProvider`` reads and hashes every archive file);
        every later read at the same time gets the same runs. On both engine clocks (``SimClock``, ``RealClock``) now
        stays at the event's time for the whole close (S11-P09, F11), so a close's decisions, the research lookup of
        each security and a risk engine that shares this view read one snapshot, and cannot mix two scans of a folder
        that changed between them (Juno's S11-P03 round 4, R4-2, closed for the engine clocks). A clock whose now
        moves between reads (none of the engine's) scans again each time: a run that becomes known between the
        decision's read and a lookup then fails closed (``RESEARCH_RUN_MISMATCH``, or a BUY that the risk gate's
        ``RESEARCH_AMBIGUOUS`` veto stops; Juno's round 5, R5-1). What is known when is unchanged: a new time reads
        again, and the provider answers at that time as before. A read that raises is not kept, so the next read tries
        again. Each caller gets its own list.

        What the provider returns is checked again, as ``MarketView.bars_between`` re-checks the store: a run first seen
        after now (``known_at > now``; one seen exactly at now is known) raises ``LookAheadError``, so a broken provider
        never reaches a decision or a feature (master prompt §19; Juno's S12-P06 review, P3-2). Risk keeps its own
        check of the same rule (independence)."""
        now = self._clock.now()
        if self._snapshot is None or self._snapshot[0] != now:
            runs = tuple(self._provider.candidates(now))
            late = sorted(c.run_id for c in runs if c.known_at > now)
            if late:  # the provider must never return these; a leak here is silent
                raise LookAheadError(f"the research provider gave {len(late)} run(s) known only after "
                                     f"{now.isoformat()} ({', '.join(late[:3])}): a leak, the provider is broken")
            self._snapshot = (now, runs)
        return list(self._snapshot[1])

    def listing_name(self, security_id: str) -> str | None:
        """The security's IBKR listing name, which the research lookups pass with its ISIN (Juno's S06-P11 review,
        should-fix 4): the provider's ``listing_names`` (security_id -> IBKR name, built from the universe file by
        ``provider.listing_names_from_universe``), or None for a provider that keeps none or does not know the
        security; the lookup then goes by the ISIN alone, the stricter one. Static data, as the provider's
        ``securities``: it reads no clock and no file. A name that is not text raises, so it fails closed."""
        names = getattr(self._provider, "listing_names", None)
        if names is None:
            return None
        if not isinstance(names, Mapping):
            raise ValueError(f"the research provider's listing_names is not a mapping: {type(names).__name__}")
        name = names.get(security_id)
        if name is not None and (not isinstance(name, str) or not name.strip()):
            raise ValueError(f"the IBKR listing name of {security_id!r} is not text: {name!r}")
        return name

    @property
    def stale_days(self) -> int:
        """How many days after its generation a run stops supporting a new entry: the provider's own window
        (``FileResearchProvider.stale_days``, the knob ``research_stale_days``), or ``botdata.STALE_DAYS`` for a
        provider that keeps none. A setting: it reads no clock and no file (Remy's T3 note, ask 1)."""
        days = getattr(self._provider, "stale_days", STALE_DAYS)
        if type(days) is not int or days < 1:
            raise ValueError(f"the research provider's stale_days is not a whole number of days: {days!r}")
        return days


class EventsView:
    """What decision code may know of earnings (S11-P11; ADR-019): the next release known or estimated at the engine
    clock's now. Decision code never passes a time, so a calendar fetched later, or an SEC release accepted later,
    cannot reach a decision (Juno's S11-P01 review, round 2, N4).

    Both reads take the seam's security id (``NYSE:LHX``) and raise on anything else (Juno's S11-P11 review, J7).
    ``releases(security_id, as_of)`` gives the past release times public at ``as_of`` (the wiring maps the security to
    its SEC company and reads ``FundamentalsStore.release_times``, raising for a security it cannot map);
    ``schedule`` is the saved calendar rows
    (``earnings.parse_calendar``), matched by ticker."""

    def __init__(self, clock: Clock, calendar: "Sessions", schedule: "list[Scheduled]",
                 releases: "Callable[[str, dt.datetime], list[dt.datetime]]") -> None:
        self._clock = clock
        self._calendar = calendar
        self._schedule = list(schedule)
        self._releases = releases

    def bound_to(self, clock: Clock) -> bool:
        return self._clock is clock

    def next_release(self, security_id: str) -> "NextRelease | None":
        """The next release, or None when this stock has no known or estimated date. None is not a go-ahead:
        ``blackout()`` answers UNKNOWN for it, which blocks a new entry by default (ADR-019; Juno's S11-P11 review,
        round 3, L1)."""
        from velocity.data import earnings
        ticker = ticker_of(security_id)
        now = self._clock.now()
        return earnings.next_release(ticker, self._releases(security_id, now), self._schedule, now, self._calendar)

    def blackout(self, security_id: str) -> "Blackout":
        """ADR-019's three-way answer (BLOCKED, CLEAR, UNKNOWN) for a new entry decided at the newest closed session
        (Juno's S11-P05 review, F3)."""
        from velocity.data import earnings
        release = self.next_release(security_id)
        session = self._clock.last_closed_session()
        if session is None:  # no closed session yet: nothing to count from, so no entry (fail closed)
            return earnings.Blackout("BLOCKED", "NO_DATA", release)
        window = earnings.EARNINGS_BLACKOUT_SESSIONS  # passed and recorded, so the decision names the window it used
        return replace(earnings.blackout(release, session, self._calendar, window), window=window)  # (OR-6)

    def in_blackout(self, security_id: str) -> bool:
        """True unless the answer is CLEAR: a stock with no known date is blocked too (ambiguity fails closed)."""
        return self.blackout(security_id).blocks_entry

    def reacts_within(self, security_id: str, sessions: int) -> "Blackout":
        """For a held name (S11-P04; ADR-019): BLOCKED when the next release reacts within ``sessions`` sessions after
        the newest closed session, or is OVERDUE (it may react at any open); CLEAR when it reacts later; UNKNOWN when no
        date is known or estimated. The same count as ``blackout``, with the caller's window: an exit rule that sells
        at the open before the reaction asks with 2 (the next open, and the reaction at the one after)."""
        from velocity.data import earnings
        if type(sessions) is not int or sessions < 0:
            raise ValueError("sessions is a whole number of sessions, 0 or more")
        release = self.next_release(security_id)
        session = self._clock.last_closed_session()
        if session is None:  # no closed session yet: nothing to count from, so no reading (Juno's S11-P04 review, P3-4)
            raise LookupError("no session has closed yet: the sessions to a release cannot be counted")
        return earnings.blackout(release, session, self._calendar, sessions)


class NoEarnings:
    """The earnings view of a run without earnings data. Every new entry is in blackout, because ADR-019 fails closed,
    and ``next_release`` raises rather than answer "no date known" (Juno's S11-P11 review, J8). ``DecisionContext``
    uses it whenever no ``EventsView`` is given, so ``ctx.events`` is never missing."""

    def bound_to(self, clock: Clock) -> bool:
        return True  # it reads nothing, so no clock can leak through it

    def next_release(self, security_id: str) -> "NextRelease | None":
        ticker_of(security_id)
        raise LookupError("this run has no earnings data (pass run(..., earnings=EventsView(...))); ADR-019 fails closed")

    def blackout(self, security_id: str) -> "Blackout":
        from velocity.data import earnings
        ticker_of(security_id)
        return earnings.Blackout("BLOCKED", "NO_DATA")

    def reacts_within(self, security_id: str, sessions: int) -> "Blackout":
        """No earnings data: it raises, as ``next_release`` does, so a held name's rule never reads it as "no release"
        (S11-P04)."""
        ticker_of(security_id)
        raise LookupError("this run has no earnings data (pass run(..., earnings=EventsView(...))); ADR-019 fails closed")

    def in_blackout(self, security_id: str) -> bool:
        return self.blackout(security_id).blocks_entry
