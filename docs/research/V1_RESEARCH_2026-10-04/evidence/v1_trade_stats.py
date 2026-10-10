import csv, statistics as st, collections, math
import os; p=os.path.join(os.path.dirname(os.path.abspath(__file__)),'v1_closed_trades_2026-10-04.csv')
rows={}
for r in csv.DictReader(open(p)):
    rows[r['trade_id']]=r   # dedupe by trade id
R=list(rows.values())
def f(x):
    try: return float(x)
    except: return None
R=[r for r in R if f(r['gross_bps']) is not None]
R.sort(key=lambda r: float(r['trade_ts']))
print('unique closed trades', len(R), R[0]['iso_utc'], '->', R[-1]['iso_utc'])
g=[f(r['gross_bps']) for r in R]
def summ(name, xs):
    xs=[x for x in xs if x is not None]
    if not xs: return
    w=[x for x in xs if x>0]; l=[x for x in xs if x<=0]
    print(f"{name}: n={len(xs)} mean={st.mean(xs):.1f} median={st.median(xs):.1f} sum={sum(xs):.0f} win%={100*len(w)/len(xs):.0f} avgW={st.mean(w) if w else 0:.1f} avgL={st.mean(l) if l else 0:.1f}")
summ('GROSS all', g)
for fee in (20,16):
    summ(f'NET@{fee} all', [x-fee for x in g])
summ('booked net_bps (mixed fee basis)', [f(r['net_bps']) for r in R])
# by era
def era(v):
    v=v.replace('kucoin_bot_','')
    parts=v[1:].split('.')
    maj=int(parts[0]); mi=int(parts[1])
    if maj==7: return 'A V7.14 (May)'
    if maj==8 and mi<9: return 'B V8.0-8.8 (Jun 1-10)'
    if maj==8 and mi<14: return 'C V8.9-8.13 OX stack (Jun 12-27)'
    if maj==8: return 'D V8.14-8.42 (Jun 27-Aug)'
    if maj==9 and mi<35: return 'E V9.0-9.34 (Aug-Sep 26)'
    return 'F V9.35+ trade-to-learn (Sep 27-Oct 4)'
by=collections.defaultdict(list)
for r in R: by[era(r['version'])].append(r)
for k in sorted(by):
    xs=[f(r['gross_bps']) for r in by[k]]
    summ(k+' GROSS', xs)
    d=sorted({r['iso_utc'][:10] for r in by[k]})
    print('   days', len(d), d[0], d[-1])
# exit reason
by=collections.defaultdict(list)
for r in R: by[r['exit_reason']].append(f(r['gross_bps']))
print('\nby exit reason (gross):')
for k,v in sorted(by.items(), key=lambda kv:-len(kv[1])):
    summ('  '+k, v)
by=collections.defaultdict(list)
for r in R: by[r['worker']].append(f(r['gross_bps']))
print('\nby worker (gross):')
for k,v in sorted(by.items(), key=lambda kv:-len(kv[1])):
    summ('  '+k, v)
by=collections.defaultdict(list)
for r in R: by[r['regime']].append(f(r['gross_bps']))
print('\nby regime (gross):')
for k,v in sorted(by.items(), key=lambda kv:-len(kv[1])):
    summ('  '+k, v)
by=collections.defaultdict(list)
for r in R: by[r['side']].append(f(r['gross_bps']))
print('\nby side (gross):')
for k,v in by.items(): summ('  '+k, v)
# MFE / giveback
best=[(f(r['best_bps']), f(r['gross_bps'])) for r in R if f(r['best_bps']) is not None]
print('\nMFE available', len(best))
peaked=[b for b in best if b[0]>=20]
print('trades that peaked >=+20 gross', len(peaked), 'of which closed <=0 gross', sum(1 for b in peaked if b[1]<=0))
never=[b for b in best if b[0]<10]
print('never reached +10 gross', len(never), 'mean final', st.mean([b[1] for b in never]) if never else None)
hold=[f(r['hold_s'])/60 for r in R if f(r['hold_s'])]
print('hold min median', st.median(hold), 'mean', st.mean(hold))
# daily cluster
days=collections.defaultdict(list)
for r in R: days[r['iso_utc'][:10]].append(f(r['gross_bps'])-20)
dm=[sum(v) for v in days.values()]
print('trading days', len(days), 'days net@20 positive', sum(1 for x in dm if x>0))
# day-cluster bootstrap of mean net@20
import random
random.seed(1004)
keys=list(days)
means=[]
for _ in range(10000):
    s=[];
    for k in random.choices(keys,k=len(keys)): s+=days[k]
    means.append(st.mean(s))
means.sort()
print('net@20 mean day-cluster 95% CI', means[250], means[9750])
gd=collections.defaultdict(list)
for r in R: gd[r['iso_utc'][:10]].append(f(r['gross_bps']))
gm=[]
for _ in range(10000):
    s=[]
    for k in random.choices(keys,k=len(keys)): s+=gd[k]
    gm.append(st.mean(s))
gm.sort(); print('gross mean day-cluster 95% CI', gm[250], gm[9750])
