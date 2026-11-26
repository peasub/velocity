"""The ledger's checks of an ``outcome`` record (S11-P07, S11-P12; DE-3, OR-3, OR-4, OR-6; DATA_CONTRACTS §3
``velocity.outcome.v1``, amended 2026-11-25 for HOLD, TRIM and EXIT: the DE3-2 (b) design's §4b).

``velocity.engine.outcomes.measure`` builds the record: a decision's net return over a horizon, beside the returns of
its two controls, "buy at the next open" (OR-4) and "hold to the horizon" (OR-3). ``check_outcome(record, decision)``
is the ledger's side. Before ``AppendLog`` writes an outcome, it refuses one that does not hold together
(``OutcomeInvalid``, which the ledger raises as ``LedgerRefused``), so an edited, hand-built or mis-wired record never
reaches the file. ``net_return`` (a NO TRADE's, WATCH's or BUY's paths) and ``held_return`` (a HOLD's, TRIM's or
EXIT's: the sale over the shares' value at the decision close's ``mark``, no buy charged) are the money formulas,
sharing one sale half: the builder prices its paths with them, and this check prices them again from the record's own
fills, mark and costs.

**Two statuses** (Juno's S11-P07 outcomes review, DE3-1): ``MEASURED``, with its returns, and ``CENSORED``, a decision
whose window can never be measured (a halted or delisted stock's missing bar, a bar not OK, a bracket the simulator
refuses), built by ``velocity.engine.outcomes.censor``. A censoring names its ``reason``, the refusal's words and the
newest session with a bar (``last_bar_session``), and has no returns, paths or notional: its controls, held to the end,
are never priced. So every decision past its horizon can end with one current outcome, measured or censored, and a
summary sees what it leaves out. When the bars before the gap fixed the decision's own path (a stop or time limit sold
before it, an entry that ended unfilled), the censoring keeps it in ``censored.decision`` (round 2, R2-1), with the
``quantity``, ``quantity_basis`` and ``costs`` it was priced with; otherwise those are null too.

**Checked against the recorded decision:**
- the same ``decision_id``, ``security_id``, ``action``, session (``as_of``) and ``mode``;
- the basis its action is measured on: ``HELD_ON_BARS`` for a HOLD, TRIM or EXIT (below), ``PROPOSED_LEGS_ON_BARS``
  for the rest, whose outcome then has no ``mark`` and no ``position``, measured or censored (P3-3);
- ``quantity_basis``: ``DECISION`` with the decision's entry quantity when the decision has an entry leg; else
  ``NOTIONAL``, with the whole shares the recorded ``notional`` buys at the next-open control's price (at least one);
- a ``STOP`` ending only with a protective leg, and a ``TIME_LIMIT`` ending only with a plan, sold that plan's sessions
  after the entry;
- a ``BRACKET_REFUSED`` censoring only for a limit entry under a trailing stop;
- a kept decision path (R2-1) only for a decision with an entry leg, in a censoring for a bar, on the decision's
  quantity: ended at a ``STOP``, a ``TIME_LIMIT`` or ``NOT_FILLED`` (never a market-on-open entry; a GTC entry only
  with a bar on the session before ``end_session``), each sale before ``end_session`` and at or before
  ``last_bar_session``, and its fills ones the legs and plan can make, as for a measured decision path.

**A HOLD, TRIM or EXIT** (``HELD_ON_BARS``; the design's rules 1 to 11): every such outcome, a censoring too, names its
decision's ``position`` snapshot, equal in the stored form, with every field its measure needs read (``unreadable``:
none for a HOLD, not the shares for a TRIM or EXIT; no null working sell: Juno's round 2, P3-R2-1) and 1 share or
more, and holds the builder's limits (Juno's build review, P3-B1): a TRIM or EXIT is one market-on-open exit leg, an
EXIT's of every share held and a TRIM's of fewer (P3-4); a HOLD's snapshot has one protective stop or none, and no
other sell. A measured one, or a censoring that keeps a path, has its ``mark`` (``as_of``'s close, above zero) and is
measured on the shares held (a HOLD, ``HELD``) or on its exit leg's quantity (``DECISION``), with no notional. Each path
buys nothing and its return is ``held_return`` of its sale: ``sell_next_open`` at ``entry_session``'s open,
``hold_to_horizon`` at ``end_session``'s; an EXIT's or TRIM's own path is ``sell_next_open``; a HOLD's is sold at its
plan's time limit when that falls in the window (the open ``hold_sessions - sessions + 1`` sessions after ``as_of``,
with ``sessions`` under ``hold_sessions``), held to the horizon only when it does not, at a stop only with a
protective sell and before the limit (a STP's at or under its level, at it for ``stop``; a TRAIL's ``stop`` at or
above the snapshot's level), never at the next open. A sale at ``entry_session``'s or ``end_session``'s open pays the
controls' price there. A kept path is an EXIT's or TRIM's next-open sale, or a HOLD's stop or time limit before
``end_session``, each at or before ``last_bar_session``.

**Checked on the exchange calendar (XNYS) and the clock (DE-1, ADR-008):**
- ``entry_session`` is the session after ``as_of``, and ``end_session`` the ``horizon``-th session after that (1 to
  ``MAX_HORIZON`` sessions, the plan's bound);
- ``measured_at`` is at or after ``end_session``'s close, so no outcome, measured or censored, is written before its
  horizon has ended. ``known_at`` is the same instant: the record is known when it is measured. The ledger also refuses
  an outcome written before it was measured (``written_at``);
- the newest bar it read (``bars_known_at``) was known no later than ``measured_at`` (in a backtest on history loaded
  later, DEV and BACKTEST only, the recorded ``vintage`` instead), and for a measured outcome at or after
  ``end_session``'s close.

**Checked on the money (ADR-007):**
- every price and return is a finite ``Decimal``, each return exactly to 6 places, and the costs a whole ``Schedule``;
- outside DEV and BACKTEST, the costs are no cheaper in any field than the run's schedule (``floor``: the ledger reads
  it from the ``config_loaded`` records of the decision's settings, which must agree, ``run_schedule``; DE3-5), for a
  measured outcome and for a censoring's kept decision path alike;
- each path's return, a kept one's too, equals ``net_return`` of its own fills at the record's quantity and costs (a
  stop's sale at the stop slippage);
- a path that never traded (``NO_ORDER``, ``NOT_FILLED``) is flat, with no fills;
- the next-open control is bought at ``entry_session``'s open and held to the end, and the hold control is held to the
  end or never filled; a stop never sells on ``end_session``, where whatever is still held is sold at the open first;
- the decision and its hold control share one entry fill. With no entry leg, or a market-on-open one, the two controls
  are one trade;
- paths that read one bar's open agree (DE3-4): an entry at ``entry_session``'s open (``open`` or ``gap``) and a sale at
  ``end_session``'s open pay the next-open control's prices, and a stop that gaps on its entry's own session sells at
  the entry's fill price, where that bar opened for it (R3).

**Not checked here:**
- that the prices are the bars'. The record carries the fills, not the bars: a replay re-measures them (``measure``).
  So is a held outcome's mark, and a trailing stop's sale through a gap (the ledger cannot see the closes);
- that a censored window really cannot be measured, for the same reason: ``censor`` measures first, and a replay
  re-checks it. So a writer that censored what it could measure, a loss included, is caught by a replay or by the
  writer's own counts (censorings by reason, and those that supersede a measured outcome), not here. Outside DEV and
  BACKTEST the ledger refuses the one such case it can see: a ``MISSING_BAR`` censoring once a measured outcome
  of its decision and horizon is recorded (``AppendLog``; round 2, R2-4);
- that a kept decision path ended before the first missing or not-OK session, or that the decision path was not
  fixed when none is kept: the ledger cannot see which sessions had bars (a replay re-checks);
- in DEV and BACKTEST, whether the right schedule was used (the executor's). The record names it.

**One outcome per decision and horizon** is the ledger's rule (``AppendLog``), whatever its status. A re-measure (a
bar corrected later, or repaired after a censoring) names the current outcome's ``hash`` in ``supersedes`` and is
measured later. Nothing is overwritten (DATA_CONTRACTS, rules for every record).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import fields
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any, Mapping, NamedTuple, Sequence

from velocity.data.bars import to_decimal
from velocity.data.calendar import MarketCalendar
from velocity.engine.costs import Schedule, cheaper_fields, cost, outlay
from velocity.engine.fills import Side

SCHEMA = "velocity.outcome.v1"
BASIS = "PROPOSED_LEGS_ON_BARS"  # a NO TRADE's, WATCH's or BUY's return: its legs as proposed, on the bars
HELD_BASIS = "HELD_ON_BARS"  # a HOLD's, TRIM's or EXIT's: the shares it is about, from its close's mark (DE3-2 (b))
PLACES = Decimal("0.000001")  # a return to 0.01 basis point; 6 places keep its text plain ("0.000000", never "0E-8")
FLAT = Decimal("0").quantize(PLACES)  # the return of a path that never trades
MEASURED = ("NO_TRADE", "WATCH", "BUY", "HOLD", "TRIM", "EXIT")  # every action (velocity.engine.outcomes.MEASURED)
HELD = ("HOLD", "TRIM", "EXIT")  # decisions on a held position, measured HELD_ON_BARS (DE3-2 (b))
STATUSES = ("MEASURED", "CENSORED")  # returns, or a window that can never be measured (DE3-1)
# Why a window can never be measured (velocity.engine.outcomes.OutcomeRefused.reason): a bar measure needs is missing
# (a halt, a delisting) or not OK, or the simulator refuses the decision's bracket (S11-P10 review round 2, N4).
CENSOR_REASONS = ("MISSING_BAR", "BAR_NOT_OK", "BRACKET_REFUSED")
CENSORED_KEYS = ("reason", "detail", "last_bar_session", "decision")  # a censoring's fields
# null in a censoring that keeps no path (``mark`` too: it is set exactly when a return is priced from it)
MONEY = ("quantity", "quantity_basis", "notional", "mark", "returns", "paths", "costs")
UNPRICED = ("notional", "returns", "paths")  # null in every censoring: its controls, held to the end, are never kept
# A censoring's kept decision path (round 2, R2-1): its fills and return, fixed before the first missing or not-OK
# session, so it ended there: sold at its stop or its time limit, or its entry ended unfilled.
KEPT = ("end", "entry", "exit", "return")
KEPT_ENDS = ("STOP", "TIME_LIMIT", "NOT_FILLED")
KEPT_REASONS = ("MISSING_BAR", "BAR_NOT_OK")  # a refused bracket has no path to keep
RETURNS = ("decision", "buy_next_open", "hold_to_horizon")  # the decision's own path and its two controls
HELD_RETURNS = ("decision", "sell_next_open", "hold_to_horizon")  # a held decision's own path and its two controls
HELD_ENDS = ("NEXT_OPEN", "STOP", "TIME_LIMIT", "HORIZON")  # how a held path's sale was made (it buys nothing)
# A held censoring's kept decision path: an EXIT's or TRIM's sale at the next open, or a HOLD's stop or time limit,
# before the first missing or not-OK session (never HORIZON: a path held to the end read every bar of the window)
HELD_KEPT_ENDS = {"HOLD": ("STOP", "TIME_LIMIT"), "TRIM": ("NEXT_OPEN",), "EXIT": ("NEXT_OPEN",)}
# The decision record's ``position`` snapshot (velocity.engine.journal.position_of) and each of its working sells
POSITION = ("quantity", "opened_by", "opened", "sessions", "plan", "sells", "unreadable")
SELL = ("leg", "kind", "quantity", "level", "limit", "trail")
# What a TRIM's or EXIT's measure reads of the snapshot: its shares ("position": the whole snapshot could not be read).
# A HOLD reads every field (its plan, sessions and each working sell), so any it could not read refuses it (P3-R2-1).
EXIT_READS = ("quantity", "position")
TRADED = ("HORIZON", "STOP", "TIME_LIMIT")  # how a path that bought ended
UNTRADED = ("NOT_FILLED", "NO_ORDER")  # a path that never bought: flat
HOW = ("open", "gap", "limit", "stop")  # how a fill was made (velocity.engine.fills.Fill.reason)
MAX_HORIZON = 252  # velocity.orchestrator.types.MAX_HOLD_SESSIONS (a test keeps them equal): measure's bound too
# measure's read before the decision: where a trailing stop's first close is looked for (SimExecutor._last_close), and
# where a censoring's last bar is looked for
TRAIL_LOOKBACK = dt.timedelta(days=31)
SIM_MODES = ("DEV", "BACKTEST")  # velocity.ledger.log.SIM_MODES (a test keeps them equal): where a vintage may be read
# an outcome's fields: the ledger's REQUIRED["outcome"]
FIELDS = ("schema", "decision_id", "security_id", "action", "as_of", "mode", "horizon", "entry_session", "end_session",
          "status", "censored", "quantity", "quantity_basis", "notional", "mark", "position", "basis", "returns",
          "paths", "costs", "vintage", "bars_known_at", "measured_at", "known_at", "supersedes")


class OutcomeInvalid(ValueError):
    """An outcome record that does not hold together. Nothing is written: the ledger raises ``LedgerRefused``."""


class _Fill(NamedTuple):
    """A path's fill as the record gives it: its session, its price before slippage and how it filled."""

    session: dt.date
    price: Decimal
    how: str


def notional_shares(notional: Decimal, price: Decimal) -> int:
    """The whole shares ``notional`` buys at ``price``, at least one: a NO TRADE's or WATCH's controls (``measure``)."""
    return max(1, int((notional / price).to_integral_value(rounding=ROUND_FLOOR)))


def _proceeds(quantity: int, sell_session: dt.date, sell_price: Decimal, schedule: Schedule, *, stop: bool) -> Decimal:
    """The sale half of every return here: the cash a sale of ``quantity`` at ``sell_price`` (before slippage) brings
    after its slippage and fees, as ``Portfolio.apply`` books it; ``stop`` prices it at the stop slippage."""
    sell = cost(Side.SELL, quantity, sell_price, sell_session, schedule, stop=stop)
    return Decimal(quantity) * sell.price - sell.fees


def net_return(quantity: int, buy_session: dt.date, buy_price: Decimal, sell_session: dt.date, sell_price: Decimal,
               schedule: Schedule, *, stop: bool) -> Decimal:
    """The round trip's return after every cost, as ``Portfolio.apply`` books it: the sale's cash after its fees, over
    the buy's outlay (``costs.outlay``), less one, rounded half up to 6 places. This is
    ``velocity.studies.baselines.round_trip``'s formula, in Decimal. Prices are before slippage, as the bars give them;
    ``stop`` prices the sale at the stop slippage."""
    paid = outlay(quantity, cost(Side.BUY, quantity, buy_price, buy_session, schedule))
    if paid <= 0:
        raise OutcomeInvalid(f"a buy of {quantity} at {buy_price} on {buy_session} costs nothing: no return")
    got = _proceeds(quantity, sell_session, sell_price, schedule, stop=stop)
    return ((got - paid) / paid).quantize(PLACES, rounding=ROUND_HALF_UP)


def held_return(quantity: int, mark: Decimal, sell_session: dt.date, sell_price: Decimal, schedule: Schedule, *,
                stop: bool) -> Decimal:
    """A held decision's return (HOLD, TRIM, EXIT; DE3-2 (b)): the sale's cash after its fees (``net_return``'s sale
    half) over the shares' value at ``mark``, the decision close's price, less one, rounded half up to 6 places. The
    shares are already held, so no buy is charged: a phantom buy's commission and slippage would cost a 3-share $100
    position 0.43 percentage points (the design's §3b)."""
    if type(quantity) is not int or quantity < 1 or type(mark) is not Decimal or not mark.is_finite() or mark <= 0:
        raise OutcomeInvalid(f"a held return is measured on 1 share or more from a mark above zero, not {quantity!r} "
                             f"at {mark!r}")
    base = Decimal(quantity) * mark
    got = _proceeds(quantity, sell_session, sell_price, schedule, stop=stop)
    return ((got - base) / base).quantize(PLACES, rounding=ROUND_HALF_UP)


def _need(ok: bool, why: str) -> None:
    if not ok:
        raise OutcomeInvalid(why)


def _date(value: Any, name: str) -> dt.date:
    _need(type(value) is dt.date, f"{name} is a session date, not {type(value).__name__}")
    return value


def _utc(value: Any, name: str) -> dt.datetime:
    _need(isinstance(value, dt.datetime) and value.utcoffset() == dt.timedelta(0),
          f"{name} is a UTC datetime (ADR-008)")
    return value


def _decimal(value: Any, name: str) -> Decimal:
    _need(type(value) is Decimal and value.is_finite(), f"{name} is a finite Decimal (ADR-007), not {value!r}")
    return value


def _keys(value: Any, keys: tuple[str, ...], name: str) -> Mapping[str, Any]:
    """``value`` as a mapping that names exactly ``keys``, each a ``str``: compared as sets, so a key of another type
    is refused here (``OutcomeInvalid``), never a ``TypeError`` from sorting mixed types (DE3-7)."""
    _need(isinstance(value, Mapping) and all(type(k) is str for k in value) and set(value) == set(keys),
          f"{name} names exactly {', '.join(keys)}")
    return value


class _Recorded:
    """A ``config_loaded`` record's ``values`` read as settings (``get(section, key)``), for ``Schedule.from_settings``.
    The ledger stores each Decimal as its text (``to_decimal``: never a float, never NaN)."""

    def __init__(self, values: Any) -> None:
        self._values = values

    def get(self, section: str, key: str) -> Decimal:
        return to_decimal(self._values[section][key])


def run_schedule(configs: Sequence[Mapping[str, Any]]) -> Schedule:
    """The executor's cost schedule for a run: what ``Schedule.from_settings`` builds from the ``values`` of the
    ``config_loaded`` records of its settings (every one with the decision's ``config_hash``; DE3-5). One hash is one
    set of settings, so they must agree. ``OutcomeInvalid`` when there is none, one names no slippage, or they
    disagree: then no floor is known, and an outcome outside DEV and BACKTEST is refused (fail closed)."""
    if not configs:
        raise OutcomeInvalid("no config_loaded record of its decision's settings (config_hash) in this ledger, so its "
                             "run's cost schedule is unknown: outside DEV and BACKTEST an outcome is never priced "
                             "cheaper than the executor books (DE3-5)")
    try:
        schedules = {Schedule.from_settings(_Recorded(config.get("values"))) for config in configs}
    except (KeyError, TypeError, ValueError):
        raise OutcomeInvalid("a config_loaded record of its run's settings names no execution.slippage_bps and "
                             "execution.stop_slippage_bps, so its cost schedule is unknown") from None
    if len(schedules) > 1:
        raise OutcomeInvalid("the config_loaded records of its run's settings disagree on the costs: one config_hash "
                             "is one set of settings, so its cost schedule is unknown")
    return schedules.pop()


def _schedule(costs: Any) -> Schedule:
    """The record's costs as the ``Schedule`` they name: every field, each of its own type, no other."""
    schedule_fields = fields(Schedule)
    _keys(costs, tuple(f.name for f in schedule_fields), "costs")
    for f in schedule_fields:
        value = costs[f.name]
        if type(f.default) is bool:
            _need(type(value) is bool, f"costs.{f.name} is a bool")
        else:
            _need(_decimal(value, f"costs.{f.name}") >= 0, f"costs.{f.name} is not below zero")
    return Schedule(**costs)


def _costs(costs: Any, floor: Schedule | None) -> Schedule:
    """The record's ``Schedule``, refused when cheaper in any field than ``floor``, the run's (DE3-5)."""
    schedule = _schedule(costs)
    cheaper = cheaper_fields(schedule, floor) if floor is not None else []
    _need(not cheaper, f"its costs are cheaper than its run's schedule in {', '.join(cheaper)}: outside DEV and "
                       "BACKTEST an outcome is net of at least the costs the executor books (DE3-5)")
    return schedule


def _return(value: Any, name: str) -> Decimal:
    """A return: a finite Decimal, exactly to 6 places."""
    _need(_decimal(value, name).as_tuple().exponent == PLACES.as_tuple().exponent, f"{name} is rounded to 6 places")
    return value


def _fill(value: Any, name: str) -> _Fill:
    _keys(value, ("session", "price", "how"), name)
    price = _decimal(value["price"], f"{name}.price")
    _need(price > 0, f"{name}.price is above zero")
    _need(value["how"] in HOW, f"{name}.how is one of {', '.join(HOW)}")
    return _Fill(_date(value["session"], f"{name}.session"), price, value["how"])


def _path(name: str, ret_name: str, path: Any, ret: Decimal, quantity: int, schedule: Schedule, first: dt.date,
          last: dt.date) -> tuple[_Fill, _Fill] | None:
    """One path's fills (the record's ``name``, its return ``ret_name``), checked and priced again; None for a path
    that never traded."""
    _keys(path, ("end", "entry", "exit"), name)
    end = path["end"]
    _need(end in TRADED + UNTRADED, f"{name}.end is one of {', '.join(TRADED + UNTRADED)}")
    if end in UNTRADED:
        _need(path["entry"] is None and path["exit"] is None, f"{name} is {end}: it has no fills")
        _need(ret == 0, f"{ret_name} of a path that never traded is 0, not {ret}")
        return None
    bought, sold = _fill(path["entry"], f"{name}.entry"), _fill(path["exit"], f"{name}.exit")
    _need(first <= bought.session < last, f"{name} buys from {first} and before the last session, {last}")
    _need(bought.session <= sold.session <= last, f"{name} sells from its entry's session to {last}")
    if end == "STOP":
        _need(sold.how in ("stop", "gap"), f"{name} ends at its stop: sold at the stop or through it (gap)")
        _need(sold.session < last, f"{name} ends at its stop on {last}: on the last session whatever is still held "
                                   "is sold at the open, before any stop (DE3-3)")
    else:
        _need(sold.how == "open", f"{name} ends at {end}: sold at an open")
    if end == "HORIZON":
        _need(sold.session == last, f"{name} is held to the horizon: sold at {last}'s open")
    expected = net_return(quantity, bought.session, bought.price, sold.session, sold.price, schedule,
                          stop=end == "STOP")
    _need(ret == expected, f"{ret_name} is {ret}, but its fills at the record's quantity and costs give {expected}")
    return bought, sold


def _calendar(call: Any, *args: Any) -> Any:
    """A calendar answer. A date outside the XNYS calendar refuses it (exchange_calendars raises ValueErrors)."""
    try:
        return call(*args)
    except ValueError as exc:
        raise OutcomeInvalid(f"not on the XNYS calendar: {exc}") from None


def _sessions(calendar: MarketCalendar, start: dt.date, end: dt.date) -> int:
    """How many sessions from ``start`` to ``end``, both counted; both must be sessions."""
    days = _calendar(calendar.sessions, start, end)
    _need(bool(days) and days[0] == start and days[-1] == end, f"{start} and {end} are sessions, in that order")
    return len(days)


def _price(leg: Mapping[str, Any], name: str) -> Decimal | None:
    """A leg's price; the stored decision keeps a Decimal as its text (``to_decimal``: never a float)."""
    value = leg.get(name)
    if value is None:
        return None
    try:
        return to_decimal(value)
    except (TypeError, ValueError):
        raise OutcomeInvalid(f"the decision's {leg.get('leg')} leg has no readable {name} ({value!r})") from None


def _entry_fits(leg: Mapping[str, Any], bought: _Fill, first: dt.date) -> None:
    """The entry fill is one the decision's entry leg can make (``fills.fill_price``): a market-on-open at the open, a
    buy limit at or under its limit, a buy stop at or over its stop, and a DAY entry on the first session only."""
    kind, limit, stop = leg.get("kind"), _price(leg, "limit"), _price(leg, "stop")
    session, price, how = bought
    if kind == "MOO":
        _need(how == "open", "a market-on-open entry fills at the open")
    elif kind == "LMT":
        _need(how in ("gap", "limit") and limit is not None and price <= limit,
              f"a buy limit at {limit} fills at or under it (at the limit, or at an open through it)")
    elif kind == "STP":
        _need(how in ("gap", "stop") and stop is not None and price >= stop,
              f"a buy stop at {stop} fills at or over it (at the stop, or at an open through it)")
    else:
        raise OutcomeInvalid(f"the decision's entry leg is a {kind!r} order: not one the engine fills")
    if kind == "MOO" or leg.get("tif") == "DAY":
        _need(session == first, f"a market-on-open or DAY entry fills on {first} or not at all")


def _plan_fits(decision: Mapping[str, Any], end: str, bought: _Fill, sold: _Fill, calendar: MarketCalendar) -> None:
    """The plan's time limit (exit.v1): sold at the open ``hold_sessions`` sessions after the entry's session, and
    every other sale before it (at that open the time limit sells first). A TIME_LIMIT needs a plan."""
    plan = decision.get("plan")
    if plan is None:
        _need(end != "TIME_LIMIT", "only a decision with a plan ends at its time limit")
        return
    hold = plan.get("hold_sessions") if isinstance(plan, Mapping) else None
    _need(type(hold) is int and hold >= 1, "the decision's plan names its time limit: 1 session or more")
    held = _sessions(calendar, bought.session, sold.session)
    if end == "TIME_LIMIT":
        _need(held == hold + 1, f"a TIME_LIMIT sale is the plan's {hold} sessions after its entry")
    else:
        _need(held <= hold, f"the decision's plan sells {hold} sessions after its entry: its {end} sale is later")


def _fits(decision: Mapping[str, Any], legs: list[Mapping[str, Any]], entry: Mapping[str, Any], end: str,
          bought: _Fill, sold: _Fill, first: dt.date, calendar: MarketCalendar) -> None:
    """The decision path's fills are ones its legs and plan can make: its entry (``_entry_fits``), a sale at its own
    stop's level or under it, and its plan's time limit (``_plan_fits``)."""
    _entry_fits(entry, bought, first)
    if end == "STOP":
        stops = [g for g in legs if g.get("leg") == "protective"]
        _need(bool(stops), "only a decision with a protective leg ends at a stop")
        level = _price(stops[0], "stop") if stops[0].get("kind") == "STP" else None
        _need(level is None or sold.price <= level, f"a sell stop at {level} sells at or under it")
    _plan_fits(decision, end, bought, sold, calendar)


def _gapped(name: str, bought: _Fill, sold: _Fill) -> None:
    """A stop that gaps on its entry's own session sells where that bar opened for it: at the entry's fill (R3)."""
    _need(not (sold.how == "gap" and sold.session == bought.session) or sold.price == bought.price,
          f"{name}'s stop gaps on its entry's session at {sold.price}: the bar opened for it at the entry's "
          f"{bought.price} (R3)")


def _censored(record: Mapping[str, Any], legs: list[Mapping[str, Any]], as_of: dt.date, last: dt.date,
              limit: dt.datetime, calendar: MarketCalendar) -> Mapping[str, Any] | None:
    """A ``CENSORED`` outcome (DE3-1): its controls never measured, so no ``UNPRICED`` field, and no money at all
    unless it keeps its decision's path; its reason, the refusal's words and the newest session with a bar in what
    ``measure`` reads (``TRAIL_LOOKBACK`` before ``as_of`` to ``last``), whose bar was known after its close and no
    later than ``limit`` (``measured_at``, or the vintage). Returns the decision path it keeps (``censored.decision``,
    round 2, R2-1), or None."""
    censored = record["censored"]
    kept = censored.get("decision") if isinstance(censored, Mapping) else None
    for name in MONEY if kept is None else UNPRICED:
        _need(record[name] is None, f"a CENSORED outcome has no {name}: "
                                    + ("nothing was measured" if kept is None else "its controls are never kept"))
    censored = _keys(censored, CENSORED_KEYS, "censored")
    reason, detail, seen = censored["reason"], censored["detail"], censored["last_bar_session"]
    _need(type(reason) is str and reason in CENSOR_REASONS, f"censored.reason is one of {', '.join(CENSOR_REASONS)}")
    _need(type(detail) is str and bool(detail.strip()), "censored.detail says, in words, why it cannot be measured")
    _need(seen is None or as_of - TRAIL_LOOKBACK <= _date(seen, "censored.last_bar_session") <= last,
          f"censored.last_bar_session is the newest session with a bar from {as_of - TRAIL_LOOKBACK} to {last}, or "
          "None for none")
    bars_known_at = record["bars_known_at"]
    _need((bars_known_at is None) == (seen is None),
          "bars_known_at and censored.last_bar_session are both None (no bar read) or neither")
    if seen is not None:
        _need(_calendar(calendar.close_utc, seen) <= _utc(bars_known_at, "bars_known_at") <= limit,
              f"the bars read were known at {bars_known_at.isoformat()}: at or after {seen}'s close, the last bar's, "
              f"and no later than {limit.isoformat()} (no look-ahead, DE-1)")
    if reason == "BRACKET_REFUSED":
        kinds = [next((g.get("kind") for g in legs if g.get("leg") == role), None) for role in ("entry", "protective")]
        _need(kinds == ["LMT", "TRAIL"], "only a limit entry under a trailing stop is a bracket the simulator refuses "
                                         "(N4)")
    return kept


def _kept(record: Mapping[str, Any], kept: Any, decision: Mapping[str, Any], legs: list[Mapping[str, Any]],
          first: dt.date, last: dt.date, floor: Schedule | None, calendar: MarketCalendar) -> None:
    """A censoring that keeps its decision's own path (Juno's S11-P07 outcomes review round 2, R2-1): the bars before
    the window's first missing or not-OK session fixed it, so it ended there (``KEPT_ENDS``; never held to the
    horizon, through that session). Like a measured decision path: on the decision's own quantity, its costs no
    cheaper than ``floor``, its return priced again from its fills, which its legs and plan can make, each sale at
    or before ``last_bar_session``. Not checked here: that it ended before that session (a replay re-checks)."""
    censored = record["censored"]
    _need(censored["reason"] in KEPT_REASONS, f"only a censoring for a bar ({', '.join(KEPT_REASONS)}) keeps its "
                                              "decision's path: a refused bracket has none")
    entry = next((g for g in legs if g.get("leg") == "entry"), None)
    if entry is None:
        raise OutcomeInvalid("only a decision with an entry leg keeps its path: a NO TRADE's or WATCH's own return "
                             "is 0 by its action")
    quantity = record["quantity"]
    _need(type(quantity) is int and quantity == entry.get("quantity") and record["quantity_basis"] == "DECISION",
          f"a kept decision path is measured on its decision's quantity ({entry.get('quantity')!r}): DECISION")
    schedule = _costs(record["costs"], floor)
    path = _keys(kept, KEPT, "censored.decision")
    ret = _return(path["return"], "censored.decision.return")
    _need(path["end"] in KEPT_ENDS, f"censored.decision.end is one of {', '.join(KEPT_ENDS)}: a path that holds or "
                                    "waits through a missing or not-OK session is not known")
    seen = censored["last_bar_session"]
    _need(seen is not None and seen >= first, f"a kept decision path was read from bars: last_bar_session is at or "
                                              f"after entry_session, {first}")
    fills = _path("censored.decision", "censored.decision.return", {k: path[k] for k in ("end", "entry", "exit")},
                  ret, quantity, schedule, first, last)
    if fills is None:
        _need(entry.get("kind") != "MOO", "a market-on-open entry fills at entry_session's open whenever that bar is "
                                          "known: unfilled, its path is not known")
        if entry.get("tif") != "DAY":  # a GTC entry waits to the last session, where none starts
            before = _calendar(calendar.previous_session, last)
            _need(seen >= before, f"a GTC entry is unfilled only once every session to {before} is known: the newest "
                                  f"session with a bar is {seen}")
        return
    bought, sold = fills
    _need(sold.session < last, f"censored.decision sells on {last}, the last session: a path held to it read every "
                               "bar of the window, which measure measures")
    _need(sold.session <= seen, f"censored.decision sells on {sold.session}, after the newest session with a bar, "
                                f"{seen}")
    _fits(decision, legs, entry, path["end"], bought, sold, first, calendar)
    _gapped("censored.decision", bought, sold)


def _agree(priced: Mapping[str, tuple[_Fill, _Fill] | None], first: dt.date, last: dt.date) -> None:
    """Paths that read one bar's open agree with one another (DE3-4). The next-open control reads ``first``'s open and
    ``last``'s: an entry filled at ``first``'s open (``open``, or a limit or stop through it, ``gap``) pays the
    control's price, and a sale at ``last``'s open gets the control's. A stop that gaps on its entry's own session
    sells where that bar opened for it: at the entry's fill (R3, matched from an entry filled inside the bar)."""
    next_open = priced["buy_next_open"]
    assert next_open is not None  # the control's own check comes first
    opened, closed = next_open
    for name in ("decision", "hold_to_horizon"):
        fills = priced[name]
        if fills is None:
            continue
        bought, sold = fills
        _need(not (bought.session == first and bought.how in ("open", "gap")) or bought.price == opened.price,
              f"paths.{name} buys at {first}'s open at {bought.price}; the next-open control's open is {opened.price}")
        _need(not (sold.session == last and sold.how == "open") or sold.price == closed.price,
              f"paths.{name} sells at {last}'s open at {sold.price}; the next-open control's open is {closed.price}")
        _gapped(f"paths.{name}", bought, sold)


def _as_stored(value: Any) -> Any:
    """``value`` as the ledger stores it (``velocity.ledger.log.stored``, the one serializer; imported here, since the
    log imports this module), or ``OutcomeInvalid`` when the ledger could not store it."""
    from velocity.ledger.log import stored
    try:
        return stored({"value": value})["value"]
    except ValueError as exc:  # LedgerRefused
        raise OutcomeInvalid(f"the outcome's position could not be stored: {exc}") from None


def _position(record: Mapping[str, Any], decision: Mapping[str, Any], legs: list[Mapping[str, Any]],
              raw_legs: int) -> Mapping[str, Any]:
    """A held outcome's ``position`` (rules 2 and 11): its decision's snapshot, copied, compared in the stored form, in
    a measured outcome and in every censoring. A snapshot that could not read a field its measure needs
    (``unreadable``: any for a HOLD; the shares for a TRIM or EXIT, which read nothing else), or that lists a null
    working sell, is a named defect, never measured (Juno's round 2, P3-R2-1). The builder's limits (design §2) hold
    for every held record, a censoring that keeps no path too (Juno's build review, P3-B1): a TRIM or EXIT is one
    market-on-open exit leg, an EXIT's of every share held and a TRIM's of fewer (P3-4); a HOLD's snapshot has one
    protective STP or TRAIL for exactly the shares held, with its level and trail, or none, and no other sell (a
    ``stop_fired`` sale included), and under a plan fewer sessions held than its time limit. Returns the decision's."""
    position = decision.get("position")
    action = record["action"]
    _need(isinstance(position, Mapping), f"a {action} is measured on its decision's position snapshot, and the "
                                         "decision has none")
    _need(_as_stored(record["position"]) == position, "the outcome's position is not its decision's")
    _keys(position, POSITION, "position")
    unreadable = position["unreadable"]
    _need(type(unreadable) is list and not (unreadable if action == "HOLD" else set(EXIT_READS) & set(unreadable)),
          f"the decision's position snapshot could not read {unreadable}: a named defect, never measured (P3-R2-1)")
    quantity, sells = position["quantity"], position["sells"]
    _need(type(quantity) is int and quantity >= 1, "position.quantity is a whole number of shares, 1 or more")
    _need(type(sells) is list and all(isinstance(s, Mapping) for s in sells),
          "position.sells lists the working sells, never a null entry (P3-R2-1)")
    for sell in sells:
        _keys(sell, SELL, "position.sells[]")
    if action == "HOLD":
        _need(len(sells) <= 1 and all(s["leg"] == "protective" and s["kind"] in ("STP", "TRAIL")
                                      and s["quantity"] == quantity and s["level"] is not None
                                      and (s["kind"] == "STP" or s["trail"] is not None) for s in sells),
              f"a HOLD is measured under one protective STP or TRAIL for exactly the {quantity} shares held, with its "
              "level, or under none, and beside no other sell (design §2)")
        plan, held = position["plan"], position["sessions"]
        hold = plan.get("hold_sessions") if isinstance(plan, Mapping) else None
        _need(plan is None or (type(hold) is int and type(held) is int and 1 <= held < hold),
              f"a HOLD under its plan is held fewer sessions than its time limit ({held!r} of {hold!r}): at the "
              "limit exit.v1 sells")
    else:  # the builder's EXIT_LEGS, EXIT_NOT_MOO and EXIT_SIZE, in every held record (P3-B1)
        _need(len(legs) == 1 == raw_legs and legs[0].get("leg") == "exit"
              and legs[0].get("kind") == "MOO" and legs[0].get("side") == "SELL",
              f"{'an' if action == 'EXIT' else 'a'} {action} is measured on its one market-on-open exit leg")
        sold = legs[0].get("quantity")
        _need(type(sold) is int and sold >= 1, f"the {action}'s exit leg sells a whole number of shares, 1 or more, "
                                               f"not {sold!r}")
        if action == "EXIT":
            _need(sold == quantity, f"an EXIT sells every share held ({quantity}), not {sold}")
        else:
            _need(sold < quantity, f"a TRIM sells fewer than the {quantity} shares held, not {sold}")
    return position


def _held_size(record: Mapping[str, Any], position: Mapping[str, Any], legs: list[Mapping[str, Any]], as_of: dt.date,
               floor: Schedule | None) -> tuple[int, Decimal, Schedule]:
    """A held outcome's quantity, mark price and costs (rules 3 to 5): the mark is ``as_of``'s close; a HOLD is
    measured on the shares held (``HELD``), a TRIM or an EXIT on its exit leg's quantity (``DECISION``; the leg itself
    is ``_position``'s check); the costs no cheaper than ``floor`` (DE3-5)."""
    mark = _keys(record["mark"], ("session", "price"), "mark")
    _need(_date(mark["session"], "mark.session") == as_of, f"the mark is the close of {as_of}, the decision's session")
    price = _decimal(mark["price"], "mark.price")
    _need(price > 0, "mark.price is above zero")
    quantity, held = record["quantity"], position["quantity"]
    if record["action"] == "HOLD":
        _need(record["quantity_basis"] == "HELD" and quantity == held,
              f"a HOLD is measured on the {held} shares held: HELD")
    else:  # _position: one market-on-open exit leg, of every share held for an EXIT, fewer for a TRIM
        _need(record["quantity_basis"] == "DECISION" and quantity == legs[0]["quantity"],
              f"a {record['action']} is measured on its exit leg's quantity ({legs[0]['quantity']!r}): DECISION")
    return quantity, price, _costs(record["costs"], floor)


def _held_path(name: str, ret_name: str, path: Any, ret: Decimal, quantity: int, mark: Decimal, schedule: Schedule,
               first: dt.date, last: dt.date) -> _Fill:
    """One held path's sale (the record's ``name``, its return ``ret_name``), checked and priced again with
    ``held_return`` (rules 6 and 7): no entry fill, sold from ``first``; at the next open on ``first``; held to the
    horizon at ``last``'s open; at a stop or through it (gap) before ``last``, where whatever is still held is sold at
    the open first (DE3-3); any other end at an open."""
    _keys(path, ("end", "entry", "exit"), name)
    end = path["end"]
    _need(end in HELD_ENDS, f"{name}.end is one of {', '.join(HELD_ENDS)}")
    _need(path["entry"] is None, f"{name} sells shares already held: it has no entry fill")
    sold = _fill(path["exit"], f"{name}.exit")
    _need(first <= sold.session, f"{name} sells from the next session, {first}")
    if end == "STOP":
        _need(sold.how in ("stop", "gap"), f"{name} ends at its stop: sold at the stop or through it (gap)")
        _need(sold.session < last, f"{name} ends at its stop on {last}: on the last session whatever is still held "
                                   "is sold at the open, before any stop (DE3-3)")
    else:
        _need(sold.how == "open", f"{name} ends at {end}: sold at an open")
    if end == "NEXT_OPEN":
        _need(sold.session == first, f"{name} is sold at the next open: {first}'s")
    if end == "HORIZON":
        _need(sold.session == last, f"{name} is held to the horizon: sold at {last}'s open")
    expected = held_return(quantity, mark, sold.session, sold.price, schedule, stop=end == "STOP")
    _need(ret == expected,
          f"{ret_name} is {ret}, but its sale at the record's quantity, mark and costs gives {expected}")
    return sold


def _hold_fits(end: str, sold: _Fill, position: Mapping[str, Any], first: dt.date, last: dt.date,
               calendar: MarketCalendar) -> None:
    """A HOLD's own path is one its position can make (rule 8): sold at its plan's time limit, the open ``hold_sessions
    - sessions + 1`` sessions after ``as_of`` (exit.v1's EXIT at the close where the sessions held reach the limit),
    when that session is in the window; held to the horizon only when it is not; a stop's sale only with a protective
    sell, before the limit, at or under a STP's level (exactly at it for ``stop``), and for a TRAIL's ``stop`` at or
    above the snapshot's level, which the ratchet never lowers (P3-4; a TRAIL's ``gap`` is not bounded: the ledger
    cannot see the closes). Never at the next open: that is its control."""
    days = _calendar(calendar.sessions, first, last)
    plan, limit = position["plan"], None
    if plan is not None:  # _position holds 1 <= sessions < hold_sessions
        at = plan["hold_sessions"] - position["sessions"]
        limit = days[at] if at < len(days) else None
    if end == "TIME_LIMIT":
        _need(limit is not None and sold.session == limit, f"a HOLD's TIME_LIMIT sale is its plan's, at the open of "
                                                           f"{limit}")
    elif end == "HORIZON":
        _need(limit is None, f"the plan's time limit sells at {limit}'s open, inside the window: not held to the "
                             "horizon")
    elif end == "STOP":
        stops = position["sells"]  # _position: one protective stop with its level, or none
        _need(bool(stops), "only a HOLD with a protective stop working ends at a stop")
        _need(limit is None or sold.session < limit, f"the plan's time limit sells first, at {limit}'s open")
        level = _price(stops[0], "level")
        if stops[0]["kind"] == "STP":
            _need(sold.price <= level and (sold.how != "stop" or sold.price == level),
                  f"a sell stop at {level} sells at it, or under it through a gap")
        else:
            _need(sold.how != "stop" or sold.price >= level, f"a trailing stop resting at {level} at the decision's "
                                                             "close never sells under it but through a gap")
    else:
        raise OutcomeInvalid("a HOLD's own path is not sold at the next open: that is its sell_next_open control")


def _kept_held(record: Mapping[str, Any], kept: Any, position: Mapping[str, Any], legs: list[Mapping[str, Any]],
               as_of: dt.date, first: dt.date, last: dt.date, floor: Schedule | None,
               calendar: MarketCalendar) -> None:
    """A held censoring that keeps its decision's path (rule 10): an EXIT's or TRIM's sale at the next open, or a
    HOLD's stop or time limit, sold before ``end_session`` and at or before ``last_bar_session``, by rule 8, with its
    mark, quantity, quantity basis and costs. A refused bracket has no path to keep, and ``_censored`` refuses that
    reason for a decision with no entry leg already."""
    quantity, mark, schedule = _held_size(record, position, legs, as_of, floor)
    path = _keys(kept, KEPT, "censored.decision")
    ret = _return(path["return"], "censored.decision.return")
    end, action = path["end"], record["action"]
    _need(end in HELD_KEPT_ENDS[action], f"a {action}'s kept path ends at {' or '.join(HELD_KEPT_ENDS[action])}: a "
                                         "path that holds through a missing or not-OK session is not known")
    sold = _held_path("censored.decision", "censored.decision.return", {k: path[k] for k in ("end", "entry", "exit")},
                      ret, quantity, mark, schedule, first, last)
    seen = record["censored"]["last_bar_session"]
    _need(seen is not None and sold.session <= seen, f"censored.decision sells on {sold.session}, after the newest "
                                                     f"session with a bar, {seen}")
    if action == "HOLD":
        _need(sold.session < last, f"censored.decision sells on {last}, the last session: a path held to it read "
                                   "every bar of the window, which measure measures")
        _hold_fits(end, sold, position, first, last, calendar)


def _measured_held(record: Mapping[str, Any], position: Mapping[str, Any], legs: list[Mapping[str, Any]],
                   as_of: dt.date, first: dt.date, last: dt.date, floor: Schedule | None,
                   calendar: MarketCalendar) -> None:
    """A measured HOLD, TRIM or EXIT (``HELD_ON_BARS``): its size, mark and costs (``_held_size``), each path's sale
    priced again (``_held_path``), its controls sold at the next open and held to the horizon, an EXIT's or TRIM's
    own path its exit leg's next-open sale, a HOLD's one its position can make (``_hold_fits``), and a sale that reads
    ``first``'s or ``last``'s open at the controls' price there (rules 8 and 9). So a HOLD that ends ``HORIZON`` is its
    hold control, path and return."""
    quantity, mark, schedule = _held_size(record, position, legs, as_of, floor)
    _need(record["notional"] is None, "a held decision is measured on its shares, with no notional")
    returns = _keys(record["returns"], HELD_RETURNS, "returns")
    for name in HELD_RETURNS:
        _return(returns[name], f"returns.{name}")
    paths = _keys(record["paths"], HELD_RETURNS, "paths")
    sold = {name: _held_path(f"paths.{name}", f"returns.{name}", paths[name], returns[name], quantity, mark, schedule,
                             first, last) for name in HELD_RETURNS}
    _need(paths["sell_next_open"]["end"] == "NEXT_OPEN", f"the sell_next_open control is sold at {first}'s open")
    _need(paths["hold_to_horizon"]["end"] == "HORIZON", f"the hold_to_horizon control is held to {last}'s open (OR-3)")
    own = paths["decision"]["end"]
    if record["action"] == "HOLD":
        _hold_fits(own, sold["decision"], position, first, last, calendar)
    else:
        _need(paths["decision"] == paths["sell_next_open"] and returns["decision"] == returns["sell_next_open"],
              f"a {record['action']}'s own path is its market-on-open exit leg: the sell_next_open control's")
    decided, opened, held = sold["decision"], sold["sell_next_open"], sold["hold_to_horizon"]
    _need(not (decided.session == first and decided.how in ("open", "gap")) or decided.price == opened.price,
          f"paths.decision sells at {first}'s open at {decided.price}; the sell_next_open control's is {opened.price}")
    _need(not (decided.session == last and decided.how == "open") or decided.price == held.price,
          f"paths.decision sells at {last}'s open at {decided.price}; the hold_to_horizon control's is {held.price}")


def check_outcome(record: Mapping[str, Any], decision: Mapping[str, Any], *, floor: Schedule | None = None) -> None:
    """Refuse (``OutcomeInvalid``) an outcome ``record``, as given to the ledger (Decimals, dates, UTC datetimes),
    that does not hold together with itself, the calendar and its ``decision`` as the ledger stores it (module
    docstring). ``floor`` is the run's cost schedule: the costs of a measured outcome, or of a censoring that keeps its
    decision's path, are refused when cheaper in any field (the ledger passes it outside DEV and BACKTEST; DE3-5).
    ``supersedes`` is the ledger's to check against its file."""
    _keys({k: v for k, v in record.items() if k != "kind"}, FIELDS, "an outcome")
    _need(record["schema"] == SCHEMA, f"an outcome is a {SCHEMA} record")
    for name in ("decision_id", "security_id", "action", "mode"):
        _need(type(record[name]) is str and record[name] == decision.get(name),
              f"the outcome's {name} {record[name]!r} is not its decision's ({decision.get(name)!r})")
    as_of = _date(record["as_of"], "as_of")
    _need(as_of.isoformat() == decision.get("as_of"),
          f"the outcome's as_of {as_of} is not its decision's ({decision.get('as_of')})")
    action = record["action"]
    _need(action in MEASURED, f"the action is one of {', '.join(MEASURED)}")
    horizon, status = record["horizon"], record["status"]
    _need(type(horizon) is int and 1 <= horizon <= MAX_HORIZON,
          f"the horizon is a whole number of sessions, 1 to {MAX_HORIZON}")
    _need(type(status) is str and status in STATUSES, f"the status is one of {', '.join(STATUSES)}")
    held = action in HELD
    basis = HELD_BASIS if held else BASIS
    _need(record["basis"] == basis, f"the basis of a {action} is {basis}")
    first, last = _date(record["entry_session"], "entry_session"), _date(record["end_session"], "end_session")
    measured_at = _utc(record["measured_at"], "measured_at")
    _need(_utc(record["known_at"], "known_at") == measured_at, "known_at is measured_at: known when measured")
    vintage = record["vintage"]
    if vintage is not None:
        _utc(vintage, "vintage")
        _need(record["mode"] in SIM_MODES,
              "only a DEV or BACKTEST run reads with a vintage (Juno's S11-P09 review, J1)")
    supersedes = record["supersedes"]
    _need(supersedes is None or type(supersedes) is str, "supersedes is the hash of the outcome it replaces, or None")

    calendar = MarketCalendar("XNYS")
    _need(first == _calendar(calendar.next_session, as_of), f"entry_session {first} is the session after {as_of}")
    _need(first < last and _sessions(calendar, first, last) == horizon + 1,
          f"end_session {last} is {horizon} sessions after entry_session {first}")
    close = _calendar(calendar.close_utc, last)
    _need(measured_at >= close, f"measured at {measured_at.isoformat()}, before the horizon ended at {last}'s close "
                                f"({close.isoformat()}): no outcome before its horizon (DE-1)")
    raw_legs = list(decision.get("legs") or ())
    legs = [g for g in raw_legs if isinstance(g, Mapping)]
    if held:  # every held outcome, a censoring too, names its decision's position and its limits (rules 2, 4 and 11)
        position = _position(record, decision, legs, len(raw_legs))
    else:  # P3-3: measured on its legs, so neither a mark nor a position, measured or censored
        _need(record["mark"] is None and record["position"] is None,
              f"a {action} is measured on its legs: it has no mark and no position")
    if status == "CENSORED":
        kept = _censored(record, legs, as_of, last, vintage or measured_at, calendar)
        if kept is not None and held:
            _kept_held(record, kept, position, legs, as_of, first, last, floor, calendar)
        elif kept is not None:
            _kept(record, kept, decision, legs, first, last, floor, calendar)
        return
    _need(record["censored"] is None, "a MEASURED outcome is not censored (censored: None)")
    bars_known_at = _utc(record["bars_known_at"], "bars_known_at")
    _need(close <= bars_known_at <= (vintage or measured_at),
          f"the bars read were known at {bars_known_at.isoformat()}: it must be at or after {last}'s close and no "
          f"later than {'the vintage' if vintage else 'measured_at'} (no look-ahead, DE-1)")
    if held:
        _measured_held(record, position, legs, as_of, first, last, floor, calendar)
        return
    quantity = record["quantity"]
    _need(type(quantity) is int and quantity >= 1, "the quantity is a whole number of shares, 1 or more")
    entry = next((g for g in legs if g.get("leg") == "entry"), None)
    notional = record["notional"]
    if entry is None:
        _need(record["quantity_basis"] == "NOTIONAL", "a decision with no entry leg is measured on the NOTIONAL")
        _need(_decimal(notional, "notional") > 0, "the notional is above zero")
    else:
        _need(record["quantity_basis"] == "DECISION" and quantity == entry.get("quantity"),
              f"a decision with an entry leg is measured on its quantity ({entry.get('quantity')!r}): DECISION")
        _need(notional is None, "a decision with an entry leg is measured on its quantity, with no notional")

    schedule = _costs(record["costs"], floor)
    returns = _keys(record["returns"], RETURNS, "returns")
    for name in RETURNS:
        _return(returns[name], f"returns.{name}")
    paths = _keys(record["paths"], RETURNS, "paths")
    priced = {name: _path(f"paths.{name}", f"returns.{name}", paths[name], returns[name], quantity, schedule, first,
                          last) for name in RETURNS}

    own, control, hold = (paths[name]["end"] for name in RETURNS)
    next_open = priced["buy_next_open"]
    _need(control == "HORIZON" and next_open is not None and next_open[0].session == first
          and next_open[0].how == "open",
          f"the next-open control buys at {first}'s open and holds to the horizon (OR-4)")
    _need(hold in ("HORIZON", "NOT_FILLED"), "the hold control holds to the horizon, or never filled (OR-3)")
    if notional is not None:
        shares = notional_shares(notional, next_open[0].price)
        _need(quantity == shares, f"a notional of {notional} buys {shares} shares at the next open's "
                                  f"{next_open[0].price}, not {quantity}")
    if entry is None or entry.get("kind") == "MOO":
        _need(paths["hold_to_horizon"] == paths["buy_next_open"]
              and returns["hold_to_horizon"] == returns["buy_next_open"],
              "with no entry leg, or a market-on-open one, the two controls are one trade")
    _agree(priced, first, last)
    if entry is None:
        _need(own == "NO_ORDER", "a decision with no entry leg places no order: its path is NO_ORDER")
        return
    _need(own != "NO_ORDER", "a decision with an entry leg places an order: its path is not NO_ORDER")
    _need(paths["decision"]["entry"] == paths["hold_to_horizon"]["entry"],
          "the decision and its hold control buy with the same entry fill (OR-3)")
    traded = priced["decision"]
    if traded is None:
        return
    bought, sold = traded
    _fits(decision, legs, entry, own, bought, sold, first, calendar)
