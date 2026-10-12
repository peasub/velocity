"""Home-built daily engine for the spike: one loop, Decimal throughout."""
import csv, sys, time
from collections import defaultdict, deque
from decimal import Decimal
sys.path.insert(0, sys.argv[1])
from rule import START_TRADING, WINDOW, commission, shares

t0 = time.perf_counter()
bars = defaultdict(list)
for r in csv.DictReader(open(f"{sys.argv[1]}/bars.csv")):
    bars[r["session"]].append(r)
cash, pos, pending, trades = Decimal("100000"), {}, {}, []
hist = defaultdict(lambda: deque(maxlen=WINDOW))
for session in sorted(bars):
    for b in bars[session]:  # 1) the open: fill yesterday's decisions
        sid, o = b["security_id"], Decimal(b["open"])
        if sid in pending:
            side, qty = pending.pop(sid)
            fee = commission(qty, o)
            cash += (-1 if side == "BUY" else 1) * qty * o - fee
            pos[sid] = pos.get(sid, 0) + (qty if side == "BUY" else -qty)
            trades.append((session, sid, side, qty, o, fee))
    for b in bars[session]:  # 2) the close: decide for tomorrow's open
        sid, c = b["security_id"], Decimal(b["close"])
        hist[sid].append(c)
        if session < START_TRADING or len(hist[sid]) < WINDOW:
            continue
        sma = sum(hist[sid]) / WINDOW
        if c > sma and not pos.get(sid):
            pending[sid] = ("BUY", shares(c))
        elif c < sma and pos.get(sid):
            pending[sid] = ("SELL", pos[sid])
last = {b["security_id"]: Decimal(b["close"]) for s in sorted(bars) for b in bars[s]}
equity = cash + sum(q * last[s] for s, q in pos.items())
print(f"home: {len(trades)} fills, commissions {sum(t[5] for t in trades)}, cash {cash}, equity {equity}, "
      f"{(time.perf_counter()-t0)*1000:.0f} ms")
with open(f"{sys.argv[1]}/home_trades.csv", "w") as f:
    for t in trades: f.write(",".join(map(str, t)) + "\n")
