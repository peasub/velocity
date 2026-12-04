"""Stop price rule P at send time (S13-P07 task 6; ARCHITECTURE §5.2 rule P, §3.1 check 2, §3.2; ADR-018 rule 3;
review S04-P09 M2, N1, N5, R4, R6 c). Pure rules: no broker call, no file and no clock; every time is given.

A protective stop (a place, a re-place or an amend) passes risk's always-allowed form of check 2: no halt, mismatch or
disconnect blocks it, but its price must sit below a **fresh reference price** by the margin and one tick:
``stop ≤ reference × (1 − MARGIN_PCT) − min_tick``. Risk may only tighten a stop; rule P's clamp inside the margin is
the one bounded exception (§3.1).

- **The fresh reference** (``fresh_reference``), by the check's time in New York:
  - during today's regular session: IBKR's free delayed last trade (``DelayedPrice``, D5, D6) traded in today's
    session, at or after its open, with IBKR's own trade time, and at most ``MAX_AGE`` old at the check: IBKR's delay
    plus ``UNPROTECTED_ALERT_MINUTES`` (N5). A price with no trade time has no age, so it is none;
  - after today's close: today's close on the bars (the session's own bar, quality ``OK``), else such a trade;
  - before today's open, and on a day with no session: none in this build. The previous close counts only if nothing
    changed overnight (IBKR did not cancel the stop, no corporate action is in the data, the daily restatement check
    found nothing, and ``held`` = ``expected``), or where step 3 of the re-place after IBKR's cancel allows it. S13-P09
    builds those checks; until then a stop that needs a price waits for the first regular-hours trade (fail closed,
    escalated: PROPOSED, S13-P07).
- **The verdict** (``check``) on the price asked:
  - at or below the ceiling (``ceiling``: the highest price on the tick grid at or below the bound): ``PASS``;
  - below the reference but above the ceiling (inside the margin): ``CLAMPED`` to the ceiling. It is rounded down to
    the tick, the one exception to S13-P08's "stops up" rule: rounded up it would fail P (review S04-P09 round 3, R4);
  - at or above the reference: ``THROUGH``, the price has gone through the stop. Never sent as a stop: it is sold as
    the stop firing (S13-P09), the approved protective leg, never a new sale started by risk (OR-3, OR-4);
  - no fresh reference: ``NO_REFERENCE``. Nothing is sent on a guessed price, and the position is escalated (urgent,
    repeated every ``UNPROTECTED_ALERT_MINUTES`` while it lasts: ``alert_slot``).
- **An amend** names ``amend_from``, the working stop's price it was computed from (its intent's ``from_stop``; the
  writer's compare-and-set binds it to IBKR's working stop, ``AMEND_STALE``). One that keeps that price sets no new
  price, so rule P does not hold it back (``UNCHANGED``: a TRIM's amend down and its amend back, Invariant S c; a send
  that only changes a quantity never waits; PROPOSED, S13-P07). One below it is ``WOULD_LOOSEN`` (risk may only
  tighten). A raise is checked by P; one that P would clamp to the working stop or below is ``NOT_RAISED``: the old
  stop stays (§5.2, "A ratchet the price has already gone through").

**Rule P's three settings** (ARCHITECTURE §5.2, "Rule P's knobs"; owner RISK; PROPOSED; their LIVE values are the
operator's, before S16). They are registered in ``config/knobs.toml`` only once Atlas and Juno settle the knob budget
(ADR-002 rule 6: 24 of 25 are used, and §5.2 says they decide before S13-P07 registers these); until then each is a
code constant here, changed only by a reviewed commit, and ``tests/velocity/test_s13_p07_rule_p.py`` pins them.
``fallback`` uses the second: the re-place with no usable old price is S13-P09's.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol
from zoneinfo import ZoneInfo

from velocity.broker.types import DelayedPrice
from velocity.data.bars import Bar
from velocity.engine.costs import tick
from velocity_resources.money.quantize import q_down, q_up

NEW_YORK = ZoneInfo("America/New_York")
# Rule P's settings (see the module text; not yet in config/knobs.toml, which waits for the budget decision)
MARGIN_PCT = Decimal("0.005")  # risk.stop_reference_margin_pct: 0.5 % below the fresh reference
FALLBACK_PCT = Decimal("0.08")  # risk.stop_fallback_pct: about the usual stop distance (UNVERIFIED until S08)
UNPROTECTED_ALERT_MINUTES = 15  # risk.unprotected_alert_minutes: freshness slack, and the escalation's repeat
# IBKR's free data runs about 15 minutes late (UNVERIFIED: research 10 read IBKR's "15-20 min" on 2026-10-10; S17's
# V13-09 measures it). A fact of the source, not a setting; the shorter reading refuses more prices as stale.
IBKR_DELAY = dt.timedelta(minutes=15)
MAX_AGE = IBKR_DELAY + dt.timedelta(minutes=UNPROTECTED_ALERT_MINUTES)
TRADE = "TRADE"  # a reference's kind: IBKR's delayed last trade in today's session
CLOSE = "CLOSE"  # or a session's close on the bars
# rule P's results; a stop goes only on PASS, CLAMPED or UNCHANGED, at ``Verdict.price``
PASS = "PASS"
CLAMPED = "CLAMPED"
UNCHANGED = "UNCHANGED"
THROUGH = "THROUGH"
NO_REFERENCE = "NO_REFERENCE"
WOULD_LOOSEN = "WOULD_LOOSEN"
NOT_RAISED = "NOT_RAISED"
SENDS = frozenset({PASS, CLAMPED, UNCHANGED})


class Sessions(Protocol):
    """The exchange calendar (``velocity.data.calendar.MarketCalendar``, XNYS)."""

    def is_session(self, day: dt.date) -> bool: ...

    def open_utc(self, session: dt.date) -> dt.datetime: ...

    def close_utc(self, session: dt.date) -> dt.datetime: ...


class PriceSource(Protocol):
    """IBKR's free delayed last trade (``BrokerReader.delayed_price``; S13-P05): None when IBKR shows none."""

    def delayed_price(self, con_id: int) -> DelayedPrice | None: ...


@dataclass(frozen=True)
class References:
    """Where risk reads rule P's reference at send time, wired at start, never handed over by a caller (ARCHITECTURE
    §4.3): ``prices``, the mode's ``BrokerReader`` (its ``delayed_price``), and ``sessions``, the exchange calendar.
    A session's close comes from risk's own market view."""

    prices: PriceSource
    sessions: Sessions


@dataclass(frozen=True)
class Reference:
    """A fresh reference price: IBKR's delayed last trade (``TRADE``, ``traded_at`` IBKR's trade time) or a session's
    close on the bars (``CLOSE``, ``traded_at`` that close), with its source and when Velocity had it."""

    price: Decimal
    kind: str
    source: str
    session: dt.date
    traded_at: dt.datetime
    known_at: dt.datetime

    def age(self, at: dt.datetime) -> dt.timedelta:
        return at - self.traded_at


@dataclass(frozen=True)
class Verdict:
    """Rule P's answer for one stop: ``result``, the price sent (``price``: the one asked, or the clamp; None when
    nothing is sent), the highest price P allows (``ceiling``; None without a reference) and why."""

    result: str
    price: Decimal | None
    ceiling: Decimal | None
    why: str

    @property
    def sends(self) -> bool:
        return self.result in SENDS


def ceiling(reference: Decimal, margin: Decimal = MARGIN_PCT) -> Decimal | None:
    """The highest stop rule P allows below ``reference``: ``reference × (1 − margin) − min_tick``, rounded down to its
    tick grid (``costs.tick``: $0.01 from $1, $0.0001 below; Rule 612). None when that is not above 0."""
    bound = reference * (1 - margin) - tick(reference)
    if bound <= 0:
        return None
    top = q_down(bound, tick(bound))
    return top if top > 0 else None


def fallback(reference: Decimal, pct: Decimal = FALLBACK_PCT) -> Decimal:
    """The stop for a re-place with no usable old price at all: ``reference × (1 − pct)``, rounded up to its tick (S13's
    "stops up"); it is then checked by P like any other price (S13-P09 sends it)."""
    price = reference * (1 - pct)
    return q_up(price, tick(price))


def read_trade(prices: PriceSource, con_id: int | None) -> tuple[DelayedPrice | None, str]:
    """IBKR's delayed last trade of ``con_id`` read now, or None and why: a read that raises, returns no price, or
    returns another contract's or another type's is no price (fail closed)."""
    if con_id is None:
        return None, "the send names no con_id to read a price for"
    try:
        trade = prices.delayed_price(con_id)
    except Exception as exc:  # a reader that cannot answer is no price, never a guess
        return None, f"the delayed price could not be read ({type(exc).__name__})"
    if trade is None:
        return None, "IBKR showed no delayed last trade"
    if type(trade) is not DelayedPrice or trade.con_id != con_id:
        return None, f"the price read is not IBKR's delayed last trade of con_id {con_id}"
    return trade, ""


def fresh_reference(at: dt.datetime, calendar: Sessions, *, trade: DelayedPrice | None, close: Bar | None,
                    max_age: dt.timedelta = MAX_AGE) -> Reference | str:
    """Rule P's fresh reference at the check's time ``at`` (see the module text), or why there is none. ``trade`` is
    IBKR's delayed last trade read for this check, ``close`` the security's bar of the session that closed today (or
    None)."""
    day = at.astimezone(NEW_YORK).date()
    if not calendar.is_session(day) or at < calendar.open_utc(day):
        return (f"no fresh reference before the open of {day.isoformat()}: the previous close counts only once nothing "
                "is shown to have changed overnight, which S13-P09 checks; the stop waits for the first regular-hours "
                "trade (ARCHITECTURE §5.2 rule P)")
    opened, closed = calendar.open_utc(day), calendar.close_utc(day)
    if at >= closed and close is not None and close.session == day and close.quality == "OK":
        return Reference(close.close, CLOSE, close.source, day, closed, close.known_at)
    if trade is None:
        return f"no delayed trade of {day.isoformat()} could be read, and no close of it is on the bars"
    if trade.trade_time is None:
        return "IBKR gave the delayed price no trade time: it has no age, so it is no fresh reference (N5)"
    if not opened <= trade.trade_time <= closed:
        return (f"the delayed trade at {trade.trade_time.isoformat()} is not a regular-hours trade of "
                f"{day.isoformat()}'s session")
    age = at - trade.trade_time
    if age < dt.timedelta(0) or trade.known_at < trade.trade_time:
        return f"the delayed trade at {trade.trade_time.isoformat()} is stamped after the check or its own arrival"
    if age > max_age:
        return (f"the delayed trade is {int(age.total_seconds()) // 60} minutes old, more than IBKR's delay plus "
                f"{UNPROTECTED_ALERT_MINUTES} minutes ({int(max_age.total_seconds()) // 60}; N5)")
    return Reference(trade.price, TRADE, trade.source, day, trade.trade_time, trade.known_at)


def check(stop: Decimal, reference: Reference | None, *, amend_from: Decimal | None = None, missing: str = "",
          margin: Decimal = MARGIN_PCT) -> Verdict:
    """Rule P's verdict on ``stop`` (see the module text). ``reference`` None means no fresh reference, ``missing`` why;
    ``amend_from`` is an amend's working stop price, None for a place or a re-place."""
    if amend_from is not None and stop == amend_from:
        top = ceiling(reference.price, margin) if reference is not None else None
        return Verdict(UNCHANGED, stop, top, "the amend keeps the working stop's price: it sets no new price, so "
                                             "rule P does not hold it back (a send that only changes a quantity "
                                             "never waits)")
    if amend_from is not None and stop < amend_from:
        return Verdict(WOULD_LOOSEN, None, None, f"{stop} is below the working stop at {amend_from}: risk may only "
                                                 "tighten a stop (ADR-018; ARCHITECTURE §3.2)")
    if reference is None:
        return Verdict(NO_REFERENCE, None, None, missing or "no fresh reference price")
    top = ceiling(reference.price, margin)
    if stop >= reference.price:
        return Verdict(THROUGH, None, top, f"the price has gone through the stop: {stop} is at or above the reference "
                                           f"{reference.price}, so it is sold as the stop firing, never sent as a stop "
                                           "(rule P; S13-P09)")
    if top is None:
        return Verdict(NO_REFERENCE, None, None, f"rule P allows no stop above 0 below {reference.price}")
    if stop <= top:
        return Verdict(PASS, stop, top, f"{stop} is at or below {top}, the reference {reference.price} less "
                                        f"{margin * 100}% and one tick")
    if amend_from is not None and top <= amend_from:
        return Verdict(NOT_RAISED, None, top, f"the raise to {stop} is inside rule P's margin, and the highest price P "
                                              f"allows ({top}) is not above the working stop at {amend_from}: the old "
                                              "stop stays")
    return Verdict(CLAMPED, top, top, f"{stop} is inside rule P's margin below the reference {reference.price}: "
                                      f"clamped to {top}, rounded down to the tick (review S04-P09 R4, R6 c)")


def as_check(verdict: Verdict, reference: Reference | None, *, asked: Decimal, at: dt.datetime,
             amend_from: Decimal | None, margin: Decimal = MARGIN_PCT) -> dict[str, object]:
    """The ``rule_p`` check of a ``CONFIRM`` record (DATA_CONTRACTS §3, §4 "send-check results"): the result, the price
    asked and the one allowed, the reference with its kind, source, trade time and age at the check, the margin and
    the tick."""
    out: dict[str, object] = {"check": "rule_p", "result": verdict.result, "asked": asked, "allows": verdict.price,
                              "amend_from": amend_from, "ceiling": verdict.ceiling, "margin_pct": margin, "at": at,
                              "why": verdict.why, "reference": None}
    if reference is not None:
        out["reference"] = {"price": reference.price, "kind": reference.kind, "source": reference.source,
                            "session": reference.session, "traded_at": reference.traded_at,
                            "known_at": reference.known_at, "age_seconds": int(reference.age(at).total_seconds()),
                            "min_tick": tick(reference.price)}
    return out


def alert_slot(at: dt.datetime, minutes: int = UNPROTECTED_ALERT_MINUTES) -> dt.datetime:
    """The start of the ``minutes`` window ``at`` falls in (UTC): an unprotected position's alert id carries it, so the
    operator is told at once and again every ``risk.unprotected_alert_minutes`` while it lasts (§5.2 rule P)."""
    at = at.astimezone(dt.timezone.utc)
    floor = (at.hour * 60 + at.minute) // minutes * minutes
    return at.replace(hour=floor // 60, minute=floor % 60, second=0, microsecond=0)
