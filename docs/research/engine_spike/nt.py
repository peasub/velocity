"""NautilusTrader version of the spike's rule. Next-open fills need an extra trade tick at each open."""
import csv, sys, time
from collections import deque
from decimal import Decimal
import pandas as pd
sys.path.insert(0, sys.argv[1])
from rule import START_TRADING, WINDOW, commission, shares
from nautilus_trader.backtest.engine import BacktestEngine, BacktestEngineConfig
from nautilus_trader.backtest.models import FeeModel, FillModel
from nautilus_trader.config import LoggingConfig
from nautilus_trader.model.currencies import USD
from nautilus_trader.model.data import Bar, BarType, TradeTick
from nautilus_trader.model.enums import AccountType, AggressorSide, OmsType, OrderSide
from nautilus_trader.model.identifiers import InstrumentId, Symbol, TradeId, TraderId, Venue
from nautilus_trader.model.instruments import Equity
from nautilus_trader.model.objects import Money, Price, Quantity
from nautilus_trader.trading.strategy import Strategy

t0 = time.perf_counter()
SIM = Venue("SIM")


class IbkrFixed(FeeModel):
    def get_commission(self, order, fill_qty, fill_px, instrument):
        return Money(commission(int(fill_qty), fill_px.as_decimal()), USD)


def ns(session: str, hhmm: str) -> int:
    return pd.Timestamp(f"{session} {hhmm}", tz="America/New_York").tz_convert("UTC").value


class SmaNextOpen(Strategy):
    def __init__(self, ids):
        super().__init__()
        self.ids, self.hist, self.pending = ids, {i: deque(maxlen=WINDOW) for i in ids}, {}

    def on_start(self):
        for i in self.ids:
            self.subscribe_bars(BarType.from_str(f"{i}-1-DAY-LAST-EXTERNAL"))
            self.subscribe_trade_ticks(i)

    def on_trade_tick(self, tick):  # the open tick: send yesterday's decision
        if tick.instrument_id in self.pending:
            side, qty = self.pending.pop(tick.instrument_id)
            self.submit_order(self.order_factory.market(tick.instrument_id, side, Quantity.from_int(qty)))

    def on_bar(self, bar):  # the close: decide for tomorrow's open
        iid = bar.bar_type.instrument_id
        c = bar.close.as_decimal()
        self.hist[iid].append(c)
        session = pd.Timestamp(bar.ts_event, tz="UTC").tz_convert("America/New_York").date().isoformat()
        if session < START_TRADING or len(self.hist[iid]) < WINDOW:
            return
        sma = sum(self.hist[iid]) / WINDOW
        held = self.portfolio.net_position(iid)
        if c > sma and not held:
            self.pending[iid] = (OrderSide.BUY, shares(c))
        elif c < sma and held:
            self.pending[iid] = (OrderSide.SELL, int(held))


rows = list(csv.DictReader(open(f"{sys.argv[1]}/bars.csv")))
engine = BacktestEngine(BacktestEngineConfig(trader_id=TraderId("SPIKE-001"), logging=LoggingConfig(log_level="ERROR")))
engine.add_venue(SIM, OmsType.NETTING, AccountType.CASH, [Money(100_000, USD)], base_currency=USD,
                 fee_model=IbkrFixed(), fill_model=FillModel())
ids = {}
for sid in sorted({r["security_id"] for r in rows}):
    iid = InstrumentId.from_str(f"{sid.split(':')[1]}.SIM")
    ids[sid] = iid
    engine.add_instrument(Equity(iid, Symbol(iid.symbol.value), USD, 4, Price.from_str("0.0001"),
                                 Quantity.from_int(1), 0, 0))
ticks, bars = [], []
for r in rows:
    iid = ids[r["security_id"]]
    px = lambda k: Price.from_str(str(Decimal(r[k]).quantize(Decimal("0.0001"))))
    ticks.append(TradeTick(iid, px("open"), Quantity.from_int(max(1, int(r["volume"]))), AggressorSide.NO_AGGRESSOR,
                           TradeId(f"{iid.symbol}-{r['session']}-O"), ns(r["session"], "09:30"), ns(r["session"], "09:30")))
    bars.append(Bar(BarType.from_str(f"{iid}-1-DAY-LAST-EXTERNAL"), px("open"), px("high"), px("low"), px("close"),
                    Quantity.from_int(int(r["volume"])), ns(r["session"], "16:00"), ns(r["session"], "16:00")))
engine.add_data(ticks)
engine.add_data(bars)
engine.add_strategy(SmaNextOpen(list(ids.values())))
engine.run()
fills = engine.trader.generate_order_fills_report()
account = engine.trader.generate_account_report(SIM)
print(f"nautilus: {len(fills)} fills, {(time.perf_counter()-t0)*1000:.0f} ms")
print(account.tail(1).to_string())
cols = [c for c in ("ts_last", "instrument_id", "side", "filled_qty", "avg_px", "commissions") if c in fills.columns]
fills.sort_values(["ts_last", "instrument_id"])[cols].to_csv(f"{sys.argv[1]}/nt_fills.csv", index=False)
print(fills[cols].head(4).to_string())
