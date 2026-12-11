"""Grid: since 2016, 1,000 won every trading day split equally over the momentum top N, re-picked every K trading days.
On a re-pick day: names that left the top N are sold and the money goes equally into the new names; names that stay
are kept. Point-in-time S&P 500 members; stocks with the fast-crash flag on a pick day are skipped.
Won at the month's exchange rate. Two versions: no fees, and 0.1% on every buy and sell."""
import json, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, '/home/claude/ss_clone')
from stockstats import rules

px = pd.read_pickle('uni_px.pkl'); mem = pd.read_pickle('uni_spx_mem.pkl').reindex(px.index).fillna(False).astype(bool)
spy = px['SPY']; cols = [c for c in px.columns if c in mem.columns and c != 'SPY']
S = px[cols]; mem = mem[cols]
score = rules.momentum_score(S, mem & S.notna())
crash = rules.fast_crash(S).fillna(False)
sim = json.load(open('/home/claude/design/simdata.json')); fxm = dict(zip(sim['months'], sim['fx']))
idx = S.index[S.index >= '2016-01-01']
fx = np.array([fxm.get(d.strftime('%Y-%m'), sim['fx'][-1]) for d in idx])
P = S.ffill().loc[idx].values; SP = spy.loc[idx].values
sc = score.loc[idx].where(~crash.loc[idx]).values
order = np.argsort(-np.nan_to_num(sc, nan=-1e9), axis=1)[:, :100]
valid = np.take_along_axis(~np.isnan(sc), order, axis=1)
NS = [1, 5, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
KS = [(1, '매일'), (5, '1주'), (10, '2주'), (15, '3주'), (21, '1개월'), (42, '2개월'), (63, '3개월')]
T = len(idx); tt = np.arange(T) / 252.0
years = idx.year.values; month = idx.to_period('M')
last_of_month = np.r_[month[1:] != month[:-1], True]; last_of_year = np.r_[years[1:] != years[:-1], True]
spy_val = np.cumsum(1000 / fx / SP) * SP * fx


def irr(v):
    lo, hi = -0.95, 3.0
    for _ in range(70):
        r = (lo + hi) / 2
        if (1000 * (1 + r) ** (tt[-1] - tt)).sum() > v: hi = r
        else: lo = r
    return (lo + hi) / 2


def run(n, k, fee):
    sh = np.zeros(P.shape[1]); cur = np.array([], int); val = np.empty(T); trades = 0; per = []; start_px = None
    for i in range(T):
        p = P[i]
        if i % k == 0:
            new = order[i][valid[i]][:n]
            if start_px is not None and len(cur):
                per.append(np.mean(p[cur] / start_px - 1))
            drop = np.setdiff1d(cur, new); add = np.setdiff1d(new, cur)
            cash = (sh[drop] * p[drop]).sum() * (1 - fee); sh[drop] = 0
            if len(add):
                sh[add] += cash / len(add) * (1 - fee) / p[add]
            trades += len(drop) + len(add)
            cur = new; start_px = p[cur].copy()
        sh[cur] += 1000 / fx[i] / len(cur) * (1 - fee) / p[cur]
        val[i] = (sh[cur] * p[cur]).sum() * fx[i] if len(cur) else 0
    v = val[-1]; inv = 1000 * T
    return dict(value=round(v), irr=round(irr(v), 4), mdd=round(float((val / np.maximum.accumulate(val) - 1).min()), 3),
                win=round(float(np.mean(np.array(per) > 0)), 3) if per else None, trades=int(trades)), val


t0 = time.time(); out = dict(start=str(idx[0].date()), end=str(idx[-1].date()), invested=1000 * T, ns=NS, ks=[[k, l] for k, l in KS],
                             spy=dict(value=round(spy_val[-1]), irr=round(irr(spy_val[-1]), 4), mdd=round(float((spy_val / np.maximum.accumulate(spy_val) - 1).min()), 3),
                                      line=[round(x) for x in spy_val[last_of_month]], years=[round(x) for x in spy_val[last_of_year]]),
                             months=[str(m) for m in month[last_of_month]], years=[int(y) for y in years[last_of_year]],
                             inv_line=[1000 * (i + 1) for i in np.where(last_of_month)[0]], inv_years=[1000 * (i + 1) for i in np.where(last_of_year)[0]],
                             grid={})
for n in NS:
    for k, _ in KS:
        a, va = run(n, k, 0.0); b, _ = run(n, k, 0.001)
        a['fee_value'] = b['value']; a['fee_irr'] = b['irr']
        a['line'] = [round(x) for x in va[last_of_month]]; a['years_v'] = [round(x) for x in va[last_of_year]]
        out['grid'][f'{n}_{k}'] = a
    print(n, {k: (out['grid'][f'{n}_{k}']['irr'], out['grid'][f'{n}_{k}']['fee_irr']) for k, _ in KS}, f'{time.time() - t0:.0f}s', flush=True)
json.dump(out, open('/home/claude/ss_clone/site/data/rotate_grid.json', 'w'), separators=(',', ':'), default=lambda o: o.item() if hasattr(o, 'item') else str(o))
