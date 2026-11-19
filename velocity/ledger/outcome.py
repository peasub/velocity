"""The ledger's checks of an ``outcome`` record (S11-P07; DE-3, OR-3, OR-4, OR-6; DATA_CONTRACTS §3
``velocity.outcome.v1``).

``velocity.engine.outcomes.measure`` builds the record: a decision's net return over a horizon, beside the returns of
its two controls, "buy at the next open" (OR-4) and "hold to the horizon" (OR-3). ``check_outcome(record, decision)``
is the ledger's side. Before ``AppendLog`` writes an outcome, it refuses one that does not hold together
(``OutcomeInvalid``, which the ledger raises as ``LedgerRefused``), so an edited, hand-built or mis-wired record never
reaches the file. ``net_return`` is the one money formula: the builder prices its paths with it, and this check prices
them again from the record's own fills and costs.

**Checked against the recorded decision:**
- the same ``decision_id``, ``security_id``, ``action``, session (``as_of``) and ``mode``;
- an action measured today: NO TRADE, WATCH or BUY. A decision on a held position is not measured yet (``measure``);
- ``quantity_basis``: ``DECISION`` with the decision's entry quantity when the decision has an entry leg; else
  ``NOTIONAL``, with the whole shares the recorded ``notional`` buys at the next-open control's price (at least one);
- a ``STOP`` ending only with a protective leg, and a ``TIME_LIMIT`` ending only with a plan, sold that plan's sessions
  after the entry.

**Checked on the exchange calendar (XNYS) and the clock (DE-1, ADR-008):**
- ``entry_session`` is the session after ``as_of``, and ``end_session`` the ``horizon``-th session after that (1 to
  ``MAX_HORIZON`` sessions, the plan's bound);
- ``measured_at`` is at or after ``end_session``'s close, so no outcome is written before its horizon has ended.
  ``known_at`` is the same instant: the record is known when it is measured. The ledger also refuses an outcome
  written before it was measured (``written_at``);
- the newest bar it read (``bars_known_at``) was known at or after that close, and no later than ``measured_at``. In a
  backtest on history loaded later (DEV and BACKTEST only), the limit is the recorded ``vintage`` instead.

**Checked on the money (ADR-007):**
- every price and return is a finite ``Decimal``, each return exactly to 6 places, and the costs a whole ``Schedule``;
- each path's return equals ``net_return`` of its own fills at the record's quantity and costs (a stop's sale at the
  stop slippage);
- a path that never traded (``NO_ORDER``, ``NOT_FILLED``) is flat, with no fills;
- the next-open control is bought at ``entry_session``'s open and held to the end, and the hold control is held to the
  end or never filled;
- the decision and its hold control share one entry fill. With no entry leg, or a market-on-open one, the two controls
  are one trade.

**Not checked here:**
- that the prices are the bars'. The record carries the fills, not the bars: a replay re-measures them (``measure``);
- whether the right schedule was used (the executor's). The record names it.

**One outcome per decision and horizon** is the ledger's rule (``AppendLog``). A re-measure (a bar corrected later)
names the current outcome's ``hash`` in ``supersedes`` and is measured later. Nothing is overwritten (DATA_CONTRACTS,
rules for every record).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import fields
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any, Mapping, NamedTuple

from velocity.data.bars import to_decimal
from velocity.data.calendar import MarketCalendar
from velocity.engine.costs import Schedule, cost, outlay
from velocity.engine.fills import Side

SCHEMA = "velocity.outcome.v1"
BASIS = "PROPOSED_LEGS_ON_BARS"  # what the decision's return is: its legs as proposed, on the bars, not its fills
PLACES = Decimal("0.000001")  # a return to 0.01 basis point; 6 places keep its text plain ("0.000000", never "0E-8")
FLAT = Decimal("0").quantize(PLACES)  # the return of a path that never trades
MEASURED = ("NO_TRADE", "WATCH", "BUY")  # the actions measured today (velocity.engine.outcomes.MEASURED)
RETURNS = ("decision", "buy_next_open", "hold_to_horizon")  # the decision's own path and its two controls
TRADED = ("HORIZON", "STOP", "TIME_LIMIT")  # how a path that bought ended
UNTRADED = ("NOT_FILLED", "NO_ORDER")  # a path that never bought: flat
HOW = ("open", "gap", "limit", "stop")  # how a fill was made (velocity.engine.fills.Fill.reason)
MAX_HORIZON = 252  # velocity.orchestrator.types.MAX_HOLD_SESSIONS (a test keeps them equal): measure's bound too
SIM_MODES = ("DEV", "BACKTEST")  # velocity.ledger.log.SIM_MODES (a test keeps them equal): where a vintage may be read
FIELDS = ("schema", "decision_id", "security_id", "action", "as_of", "mode", "horizon", "entry_session", "end_session",
          "quantity", "quantity_basis", "notional", "basis", "returns", "paths", "costs", "vintage", "bars_known_at",
          "measured_at", "known_at", "supersedes")  # every field of the record (the ledger's REQUIRED)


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


def net_return(quantity: int, buy_session: dt.date, buy_price: Decimal, sell_session: dt.date, sell_price: Decimal,
               schedule: Schedule, *, stop: bool) -> Decimal:
    """The round trip's return after every cost, as ``Portfolio.apply`` books it: the sale's cash after its fees, over
    the buy's outlay (``costs.outlay``), less one, rounded half up to 6 places. This is
    ``velocity.studies.baselines.round_trip``'s formula, in Decimal. Prices are before slippage, as the bars give them;
    ``stop`` prices the sale at the stop slippage."""
    buy = cost(Side.BUY, quantity, buy_price, buy_session, schedule)
    sell = cost(Side.SELL, quantity, sell_price, sell_session, schedule, stop=stop)
    paid = outlay(quantity, buy)
    if paid <= 0:
        raise OutcomeInvalid(f"a buy of {quantity} at {buy_price} on {buy_session} costs nothing: no return")
    got = Decimal(quantity) * sell.price - sell.fees
    return ((got - paid) / paid).quantize(PLACES, rounding=ROUND_HALF_UP)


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
    _need(isinstance(value, Mapping) and sorted(value) == sorted(keys), f"{name} names exactly {', '.join(keys)}")
    return value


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


def _fill(value: Any, name: str) -> _Fill:
    _keys(value, ("session", "price", "how"), name)
    price = _decimal(value["price"], f"{name}.price")
    _need(price > 0, f"{name}.price is above zero")
    _need(value["how"] in HOW, f"{name}.how is one of {', '.join(HOW)}")
    return _Fill(_date(value["session"], f"{name}.session"), price, value["how"])


def _path(name: str, path: Any, ret: Decimal, quantity: int, schedule: Schedule, first: dt.date,
          last: dt.date) -> tuple[_Fill, _Fill] | None:
    """One path's fills, checked and priced again; None for a path that never traded."""
    _keys(path, ("end", "entry", "exit"), f"paths.{name}")
    end = path["end"]
    _need(end in TRADED + UNTRADED, f"paths.{name}.end is one of {', '.join(TRADED + UNTRADED)}")
    if end in UNTRADED:
        _need(path["entry"] is None and path["exit"] is None, f"paths.{name} is {end}: it has no fills")
        _need(ret == 0, f"returns.{name} of a path that never traded is 0, not {ret}")
        return None
    bought, sold = _fill(path["entry"], f"paths.{name}.entry"), _fill(path["exit"], f"paths.{name}.exit")
    _need(first <= bought.session < last, f"paths.{name} buys from {first} and before the last session, {last}")
    _need(bought.session <= sold.session <= last, f"paths.{name} sells from its entry's session to {last}")
    if end == "STOP":
        _need(sold.how in ("stop", "gap"), f"paths.{name} ends at its stop: sold at the stop or through it (gap)")
    else:
        _need(sold.how == "open", f"paths.{name} ends at {end}: sold at an open")
    if end == "HORIZON":
        _need(sold.session == last, f"paths.{name} is held to the horizon: sold at {last}'s open")
    expected = net_return(quantity, bought.session, bought.price, sold.session, sold.price, schedule,
                          stop=end == "STOP")
    _need(ret == expected, f"returns.{name} is {ret}, but its fills at the record's quantity and costs give {expected}")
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


def check_outcome(record: Mapping[str, Any], decision: Mapping[str, Any]) -> None:
    """Refuse (``OutcomeInvalid``) an outcome ``record``, as given to the ledger (Decimals, dates, UTC datetimes),
    that does not hold together with itself, the calendar and its ``decision`` as the ledger stores it (module
    docstring). ``supersedes`` is the ledger's to check against its file."""
    _keys({k: v for k, v in record.items() if k != "kind"}, FIELDS, "an outcome")
    _need(record["schema"] == SCHEMA, f"an outcome is a {SCHEMA} record")
    for name in ("decision_id", "security_id", "action", "mode"):
        _need(type(record[name]) is str and record[name] == decision.get(name),
              f"the outcome's {name} {record[name]!r} is not its decision's ({decision.get(name)!r})")
    as_of = _date(record["as_of"], "as_of")
    _need(as_of.isoformat() == decision.get("as_of"),
          f"the outcome's as_of {as_of} is not its decision's ({decision.get('as_of')})")
    action = record["action"]
    _need(action in MEASURED, f"a {action} decides a held position: its outcome is not measured yet")
    horizon, quantity = record["horizon"], record["quantity"]
    _need(type(horizon) is int and 1 <= horizon <= MAX_HORIZON,
          f"the horizon is a whole number of sessions, 1 to {MAX_HORIZON}")
    _need(type(quantity) is int and quantity >= 1, "the quantity is a whole number of shares, 1 or more")
    legs = [g for g in decision.get("legs") or () if isinstance(g, Mapping)]
    entry = next((g for g in legs if g.get("leg") == "entry"), None)
    notional = record["notional"]
    if entry is None:
        _need(record["quantity_basis"] == "NOTIONAL", "a decision with no entry leg is measured on the NOTIONAL")
        _need(_decimal(notional, "notional") > 0, "the notional is above zero")
    else:
        _need(record["quantity_basis"] == "DECISION" and quantity == entry.get("quantity"),
              f"a decision with an entry leg is measured on its quantity ({entry.get('quantity')!r}): DECISION")
        _need(notional is None, "a decision with an entry leg is measured on its quantity, with no notional")
    _need(record["basis"] == BASIS, f"the basis is {BASIS}")
    first, last = _date(record["entry_session"], "entry_session"), _date(record["end_session"], "end_session")
    measured_at = _utc(record["measured_at"], "measured_at")
    bars_known_at = _utc(record["bars_known_at"], "bars_known_at")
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
    _need(close <= bars_known_at <= (vintage or measured_at),
          f"the bars read were known at {bars_known_at.isoformat()}: it must be after {last}'s close and no later "
          f"than {'the vintage' if vintage else 'measured_at'} (no look-ahead, DE-1)")

    schedule = _schedule(record["costs"])
    returns = _keys(record["returns"], RETURNS, "returns")
    for name in RETURNS:
        _need(_decimal(returns[name], f"returns.{name}").as_tuple().exponent == PLACES.as_tuple().exponent,
              f"returns.{name} is rounded to 6 places")
    paths = _keys(record["paths"], RETURNS, "paths")
    priced = {name: _path(name, paths[name], returns[name], quantity, schedule, first, last) for name in RETURNS}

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
    _entry_fits(entry, bought, first)
    if own == "STOP":
        stops = [g for g in legs if g.get("leg") == "protective"]
        _need(bool(stops), "only a decision with a protective leg ends at a stop")
        level = _price(stops[0], "stop") if stops[0].get("kind") == "STP" else None
        _need(level is None or sold.price <= level, f"a sell stop at {level} sells at or under it")
    _plan_fits(decision, own, bought, sold, calendar)
