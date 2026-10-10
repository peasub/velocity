"""Deep descriptive statistics over the frozen V1 closed-trade join (gross bps is fee-independent;
net uses one consistent 20 bps round trip). Descriptive only; not a receipt-bound audit."""
import csv, os, statistics as st, collections, datetime as dt, random
HERE=os.path.dirname(os.path.abspath(__file__))
rows={}
for r in csv.DictReader(open(os.path.join(HERE,'v1_closed_trades_2026-10-04.csv'))):
    rows[r['trade_id']]=r
R=[r for r in rows.values() if r['gross_bps']]
R.sort(key=lambda r: float(r['trade_ts']))
f=lambda x: float(x) if x not in ('',None) else None
for r in R:
    r['g']=f(r['gross_bps']); r['n20']=r['g']-20
    r['t']=dt.datetime.fromtimestamp(float(r['trade_ts']),dt.timezone.utc)
    r['hold']=f(r['hold_s']); r['worst']=f(r['worst_bps']); r['best']=f(r['best_bps'])
def line(name,xs):
    xs=[x for x in xs if x is not None]
    if not xs: return f"{name}: n=0"
    w=sum(1 for x in xs if x>0)
    return f"{name:<38} n={len(xs):>3} gross_mean={st.mean(xs):>7.1f} median={st.median(xs):>7.1f} win%={100*w/len(xs):>3.0f} sum={sum(xs):>7.0f}"
def group(title,key):
    print(f"\n## {title}")
    g=collections.defaultdict(list)
    for r in R: g[key(r)].append(r['g'])
    for k in sorted(g, key=lambda k:(str(k))):
        print(line(str(k),g[k]))
def vkey(v):
    v=v.replace('kucoin_bot_V','')
    return tuple(int(p) for p in v.split('.'))
print("## Per version (gross bps)")
g=collections.defaultdict(list)
for r in R: g[r['version']].append(r)
for v in sorted(g,key=vkey):
    xs=[r['g'] for r in g[v]]
    print(line(v.replace('kucoin_bot_','')+f" [{g[v][0]['t'].date()}..{g[v][-1]['t'].date()}]",xs))
group("Hour of entry (UTC, 4h buckets)", lambda r: f"{(r['t'].hour//4)*4:02d}-{(r['t'].hour//4)*4+3:02d}h")
group("Weekday (UTC)", lambda r: r['t'].strftime('%u-%a'))
def hb(r):
    h=(r['hold'] or 0)/60
    return '1) <5m' if h<5 else '2) 5-15m' if h<15 else '3) 15-30m' if h<30 else '4) 30-60m' if h<60 else '5) 1-4h' if h<240 else '6) >4h'
group("Holding time", hb)
group("Regime x side", lambda r: f"{r['regime']}/{r['side']}")
group("Worker x side", lambda r: f"{r['worker'] or '?'}/{r['side']}")
group("P5 overall alignment at entry", lambda r: r['aligned'] or 'none')
group("P5 news alignment", lambda r: r['p5_news_aligned'] or 'none')
group("MiroFish alignment", lambda r: r['mf_aligned'] or 'none')
group("Month", lambda r: r['t'].strftime('%Y-%m'))
# adverse excursion
print("\n## Adverse excursion (worst_bps, as recorded)")
W=[r['worst'] for r in R if r['worst'] is not None]
qs=sorted(W)
for p in (5,10,25,50,75,90):
    print(f"p{p}: {qs[int(len(qs)*p/100)]:.1f}")
print("losers that went below -50 at some point:", sum(1 for r in R if r['worst'] is not None and r['worst']<-50 and r['g']<=0))
# tails
print("\n## Tails (gross)")
gs=sorted([r['g'] for r in R])
for p in (1,5,10,25,50,75,90,95,99):
    print(f"p{p}: {gs[min(len(gs)-1,int(len(gs)*p/100))]:.1f}")
top=sorted(R,key=lambda r:-r['g'])[:10]
print("top-10 trades gross sum:", round(sum(r['g'] for r in top),1), "| book gross sum:", round(sum(gs),1))
print("trades >= +50 gross:", sum(1 for x in gs if x>=50), " <= -50:", sum(1 for x in gs if x<=-50))
# streaks and drawdown on net@20 cumulative
print("\n## Streaks / drawdown (net@20, trade order)")
cum=0; peak=0; mdd=0; streak=0; maxl=0
for r in R:
    cum+=r['n20']; peak=max(peak,cum); mdd=min(mdd,cum-peak)
    if r['n20']<=0: streak+=1; maxl=max(maxl,streak)
    else: streak=0
print("cumulative net@20 bps:", round(cum), "max drawdown bps:", round(mdd), "longest losing streak:", maxl)
# per day
days=collections.Counter(r['t'].date() for r in R)
print("trades/day: mean", round(st.mean(days.values()),1), "median", st.median(days.values()), "max", max(days.values()))
# chronological halves
h=len(R)//2
print(line("first half (trade order)", [r['g'] for r in R[:h]]))
print(line("second half", [r['g'] for r in R[h:]]))
# exit reason by era
def era(v):
    a=vkey(v)
    if a[0]==7: return 'A'
    if a[0]==8 and a[1]<9: return 'B'
    if a[0]==8 and a[1]<14: return 'C'
    if a[0]==8: return 'D'
    if a[0]==9 and a[1]<35: return 'E'
    return 'F'
group("Exit reason x era (A V7.14, B V8.0-8.8, C OX, D V8.14-8.42, E V9.0-9.34, F V9.35+)", lambda r: f"{era(r['version'])}:{r['exit_reason']}")
