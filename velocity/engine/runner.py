"""The one daily loop shared by backtest, paper and live (S07-P05; ADR-006, V1 lesson: replay drifted from live).

The loop knows nothing about where orders go:
- at each **OPEN** the executor works the orders decided at the previous close;
- at each **CLOSE** the strategy sees only what the ``MarketView`` allows, and returns order requests with
  their reasons;
- every decision is written to a journal before it reaches the executor.

The backtest uses ``SimExecutor`` (fills.py, costs.py, portfolio.py). Paper and live will plug in an IBKR
executor with the same methods (S13, S17). Parity is checked by running the same strategy over the same inputs
in both and comparing the decision journals line by line (docs/PARITY.md).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterable, Protocol

from velocity.data.bars import Bar
from velocity.engine.clock import Event, Phase, SimClock
from velocity.engine.costs import Schedule, cost
from velocity.engine.fills import Fill, Kind, Side, SimOrder, match, trail_after_close
from velocity.engine.portfolio import Portfolio
from velocity.engine.view import MarketView

_LATEST = dt.datetime(9999, 1, 1, tzinfo=dt.timezone.utc)


@dataclass(frozen=True)
class OrderRequest:
    security_id: str
    side: Side
    kind: Kind
    quantity: int
    reason: str
    limit: Decimal | None = None
    stop: Decimal | None = None
    trail: Decimal | None = None


@dataclass(frozen=True)
class Context:
    session: dt.date
    now: dt.datetime
    view: MarketView
    holdings: dict[str, int]
    cash: Decimal


class Strategy(Protocol):
    def on_close(self, ctx: Context) -> list[OrderRequest]: ...


class Executor(Protocol):
    def on_open(self, session: dt.date) -> list[Fill]: ...

    def submit(self, requests: list[OrderRequest], session: dt.date) -> None: ...

    def on_close(self, session: dt.date) -> None: ...

    def holdings(self) -> dict[str, int]: ...

    def cash(self) -> Decimal: ...


@dataclass
class SimExecutor:
    """Backtest executor: works orders on the next session's bars, books costs in the portfolio."""

    view: MarketView
    portfolio: Portfolio
    schedule: Schedule = field(default_factory=Schedule)
    working: list[SimOrder] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    _count: int = 0

    def _bar(self, security_id: str, session: dt.date) -> Bar | None:
        """The simulated market's own bar, read with the newest data known. Only the strategy is limited to
        what existed at the time (MarketView): the simulator plays the market, it does not decide."""
        found = self.view.store.bars(security_id, session, session, _LATEST)
        return found[0] if found else None

    def submit(self, requests: list[OrderRequest], session: dt.date) -> None:
        for r in requests:
            self._count += 1
            high_water = None
            if r.kind is Kind.TRAILING_STOP:
                last = self.view.history(r.security_id, 1)
                high_water = last[-1].close if last else None
            self.working.append(SimOrder(f"S{self._count:06d}", r.security_id, r.side, r.kind, r.quantity,
                                         limit=r.limit, stop=r.stop, trail=r.trail, high_water=high_water))

    def on_open(self, session: dt.date) -> list[Fill]:
        """Work every order on today's bar. The bar is read for matching only; the strategy cannot see it."""
        today: list[Fill] = []
        still: list[SimOrder] = []
        for order in self.working:
            bar = self._bar(order.security_id, session)
            if bar is None:  # no trading in it today (halt, missing data): keep GTC orders, drop the rest
                if order.kind is not Kind.MARKET_ON_OPEN:
                    still.append(order)
                continue
            fill, left = match(order, bar)
            if fill is not None:
                c = cost(fill.side, fill.quantity, fill.price, session, self.schedule)
                self.portfolio.apply(fill, c)
                today.append(fill)
            if left is not None:
                still.append(left)
        self.working = still
        self.fills.extend(today)
        return today

    def on_close(self, session: dt.date) -> None:
        updated = []
        for order in self.working:
            bar = self._bar(order.security_id, session)
            updated.append(trail_after_close(order, bar) if bar is not None else order)
        self.working = updated

    def holdings(self) -> dict[str, int]:
        return {s: p.quantity for s, p in self.portfolio.positions.items()}

    def cash(self) -> Decimal:
        return self.portfolio.cash


def run(events: Iterable[Event], clock: SimClock, view: MarketView, strategy: Strategy,
        executor: Executor) -> list[dict[str, object]]:
    """Drive one strategy through the events. Returns the decision journal, one line per order request."""
    journal: list[dict[str, object]] = []
    for event in events:
        clock.advance(event)
        if event.phase is Phase.OPEN:
            executor.on_open(event.session)
            continue
        ctx = Context(event.session, event.at, view, executor.holdings(), executor.cash())
        requests = strategy.on_close(ctx)
        for r in requests:
            journal.append({"session": event.session.isoformat(), "security_id": r.security_id, "side": r.side.value,
                            "kind": r.kind.value, "quantity": r.quantity, "limit": r.limit, "stop": r.stop,
                            "reason": r.reason})
        executor.submit(requests, event.session)
        executor.on_close(event.session)
    return journal
