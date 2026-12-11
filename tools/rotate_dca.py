"""Since 2016: 1,000 won every trading day into the momentum top N (equal split), rotated every 3 months.
At each rotation (first trading day of Jan/Apr/Jul/Oct): names that left the top N are sold, the money goes equally
into the new names; names that stay are kept. Picks skip stocks with the fast-crash flag on the pick day.
Point-in-time S&P 500 membership. Won converted at the month's exchange rate. No tax/fees."""
import json, sys
import numpy as np, pandas as pd
sys.path.insert(0, '/home/claude/ss_clone')
from stockstats import rules

px = pd.read_pickle('uni_px.pkl'); mem = pd.read_pickle('uni_spx_mem.pkl').reindex(px.index).fillna(False).astype(bool)
spy = px['SPY']; S = px[[c for c in px.columns if c in mem.columns and c != 'SPY']]; mem = mem[S.columns]
score = rules.momentum_score(S, mem & S.notna())
crash = rules.fast_crash(S)
sim = json.load(open('/home/claude/design/simdata.json'))
fxm = dict(zip(sim['months'], sim['fx']))
idx = S.index[S.index >= '2016-01-01']
fx = pd.Series([fxm.get(d.strftime('%Y-%m'), sim['fx'][-1]) for d in idx], index=idx)
Sf = S.ffill()
rot_days = set(idx[(idx.month != pd.Series(idx.month, index=idx).shift(1).values) & idx.month.isin([1, 4, 7, 10])])
rot_days.add(idx[0])


def pick(d, n):
    s = score.loc[d].where(~crash.loc[d].fillna(False)).dropna().sort_values(ascending=False)
    return list(s.index[:n])


def run(n):
    sh = {}  # shares
    picks = []; cur = []
    inv = 0.0; rows = []; spy_sh = 0.0
    qstart = None
    for d in idx:
        p = Sf.loc[d]
        if d in rot_days:
            new = pick(d, n)
            if picks:
                q = picks[-1]
                q['ret'] = float(np.mean([p[t] / q['px0'][t] - 1 for t in q['names']]))
                q['end'] = str(d.date())
            drop = [t for t in cur if t not in new]; add = [t for t in new if t not in cur]
            cash = sum(sh.pop(t, 0) * p[t] for t in drop)
            for t in add:
                sh[t] = sh.get(t, 0) + cash / len(add) / p[t]
            cur = new
            picks.append(dict(start=str(d.date()), names=new, px0={t: float(p[t]) for t in new}))
        usd = 1000 / fx[d]; inv += 1000
        for t in cur:
            sh[t] = sh.get(t, 0) + usd / len(cur) / p[t]
        spy_sh += usd / spy[d]
        val = sum(s * p[t] for t, s in sh.items()) * fx[d]
        rows.append((d, inv, val, spy_sh * spy[d] * fx[d]))
    q = picks[-1]; q['ret'] = float(np.mean([Sf.iloc[-1][t] / q['px0'][t] - 1 for t in q['names']])); q['end'] = str(idx[-1].date()) + ' (진행 중)'
    R = pd.DataFrame(rows, columns=['d', 'inv', 'val', 'spy']).set_index('d')
    dd = (R.val / R.inv); mdd = float((R.val / R.val.cummax() - 1).min())
    # money-weighted annual return (IRR) on daily flows
    def irr(vals):
        t = np.arange(len(R)) / 252.0; T = t[-1]
        lo, hi = -0.9, 2.0
        for _ in range(80):
            r = (lo + hi) / 2
            fvf = (1000 * (1 + r) ** (T - t)).sum()
            if fvf > vals: hi = r
            else: lo = r
        return (lo + hi) / 2
    ye = R.groupby(R.index.year).last()
    return dict(n=n, invested=float(R.inv.iloc[-1]), value=float(R.val.iloc[-1]), spy_value=float(R.spy.iloc[-1]),
                irr=irr(R.val.iloc[-1]), spy_irr=irr(R.spy.iloc[-1]), mdd=mdd, spy_mdd=float((R.spy / R.spy.cummax() - 1).min()),
                years=[[int(y), round(r.inv), round(r.val), round(r.spy)] for y, r in ye.iterrows()],
                line=[[str(d.date())[:7], round(r.inv), round(r.val), round(r.spy)] for d, r in R.groupby(R.index.to_period('M')).tail(1).iterrows()],
                quarters=[dict(start=q['start'], end=q['end'], names=q['names'] if n <= 10 else q['names'][:10], ret=round(q['ret'], 4)) for q in picks],
                q_win=float(np.mean([q['ret'] > 0 for q in picks])))

out = dict(start=str(idx[0].date()), end=str(idx[-1].date()), per_day=1000, results=[run(n) for n in (1, 3, 5, 10, 20, 50, 100)])
for r in out['results']:
    print(r['n'], round(r['invested']), round(r['value']), round(r['spy_value']), round(r['irr'], 4), round(r['spy_irr'], 4), round(r['mdd'], 3))
json.dump(out, open('/home/claude/ss_clone/site/data/rotate.json', 'w'), ensure_ascii=False, separators=(',', ':'))
