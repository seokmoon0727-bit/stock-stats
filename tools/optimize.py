"""Optimisation study (run once on the research machine; results -> site/data/optimize.json, data/optimize_config.json).

Honest setup
- Universe: the S&P 500 members ON EACH DAY (point-in-time, includes stocks that later left).
- AI models (beat SPY over 20/60 days, V-rebound) are re-trained every quarter from 2019 on, each time only on data whose
  labels were already known; they then score the next quarter. Nothing is scored by a model that saw its future.
- Extra inputs: valuation from SEC filings (earnings yield, book-to-price, size), monthly, forward-filled.
- Strategy: 1,000 won every trading day split over the top-N stocks of a combined score, re-picked every K trading days,
  0.1% fee per buy/sell, won at the month's exchange rate. Combined score = weighted average of percentile ranks.
- Weights / N / K are chosen on 2019-2024 only ("validation"); 2025-01..2026-12 is the untouched "test".
"""
import itertools, json, os, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sklearn.ensemble import HistGradientBoostingClassifier
from stockstats import rules, train

EV = "/home/claude/ev"
t0 = time.time()
def log(m): print(f"[{time.time() - t0:6.0f}s] {m}", flush=True)

px_all = pd.read_pickle(f"{EV}/uni_px.pkl"); mem = pd.read_pickle(f"{EV}/uni_spx_mem.pkl").reindex(px_all.index).fillna(False).astype(bool)
spy = px_all["SPY"]; cols = [c for c in px_all.columns if c in mem.columns and c != "SPY"]
px = px_all[cols]; mem = mem[cols] & px.notna()
U = pd.read_csv("data/sp500_list.csv").set_index("ticker")
f, mkt = train.features(px, spy, U.sector.to_dict(), None, None)
# valuation features (SEC), monthly -> daily
V = pd.read_pickle(f"{EV}/value_panel.pkl")
V["ep"] = np.where(V.pe > 0, 1 / V.pe, np.where(V.pe < 0, -0.05, np.nan)); V["bp"] = np.where(V.pb > 0, 1 / V.pb, np.nan); V["lcap"] = np.log(V.cap)
for k in ("ep", "bp", "lcap"):
    w = V.pivot_table(index="date", columns="ticker", values=k).reindex(columns=cols)
    w = w.reindex(w.index.union(px.index)).ffill(limit=70).reindex(px.index)
    f[k] = w; f[k + "_pct"] = w.where(mem).rank(axis=1, pct=True)
hi60 = px.rolling(60, min_periods=40).max(); dd60 = px / hi60 - 1
days_since = px.rolling(60, min_periods=40).apply(lambda a: len(a) - 1 - a.argmax(), raw=True)
f.update({"dd60": dd60, "r10d": px / px.shift(10) - 1, "days_since_hi60": days_since, "drop_speed": dd60 / (days_since + 1)})
FEAT = list(f) + list(mkt)
ex = {h: (px.shift(-h) / px - 1).sub(spy.shift(-h) / spy - 1, axis=0) for h in (20, 60)}
fut_max = px[::-1].rolling(20, min_periods=20).max()[::-1].shift(-1)
yreb = (fut_max >= px + 0.5 * (hi60 - px)).where(fut_max.notna())
score = rules.momentum_score(px, mem)
crash = rules.fast_crash(px).fillna(False)
log("features ready")

idx = px.index
pick_days = idx[(idx >= "2016-01-01")][::5]
def panel_at(dates, need_labels=True):
    parts = []
    for d in dates:
        m = mem.loc[d]
        x = pd.DataFrame({k: v.loc[d][m] for k, v in f.items()})
        for k, v in mkt.items():
            x[k] = v.loc[d]
        x["date"] = d
        if need_labels:
            x["ex20"] = ex[20].loc[d][m]; x["ex60"] = ex[60].loc[d][m]; x["yreb"] = yreb.loc[d][m]
        parts.append(x)
    return pd.concat(parts).rename_axis("ticker").reset_index()
P = panel_at(idx[260::5])
log(f"panel {P.shape}")

def hgb(leaf):
    return HistGradientBoostingClassifier(max_iter=250, learning_rate=0.04, max_leaf_nodes=15, min_samples_leaf=leaf, l2_regularization=1.0, random_state=0)
quarters = pd.date_range("2019-01-01", "2027-01-01", freq="QS")
preds = []
for q0, q1 in zip(quarters[:-1], quarters[1:]):
    tgt = P[(P.date >= q0) & (P.date < q1)]
    if tgt.empty:
        continue
    out = tgt[["date", "ticker"]].copy()
    for h, gap in ((20, 35), (60, 95)):
        tr = P[(P.date < q0 - pd.Timedelta(days=gap))].dropna(subset=[f"ex{h}"])
        c = [k for k in FEAT if tr[k].notna().any()]
        out[f"p{h}"] = hgb(300).fit(tr[c], tr[f"ex{h}"] > 0).predict_proba(tgt[c])[:, 1]
    tr = P[(P.date < q0 - pd.Timedelta(days=35)) & (P.dd60 <= -0.15)].dropna(subset=["yreb"])
    c = [k for k in FEAT if tr[k].notna().any()]
    cand = tgt.dd60 <= -0.15
    out["reb"] = np.nan
    if cand.any():
        out.loc[cand.values, "reb"] = hgb(150).fit(tr[c], tr.yreb.astype(bool)).predict_proba(tgt.loc[cand, c])[:, 1]
    preds.append(out)
    log(f"quarter {q0.date()} scored {len(out)}")
PR = pd.concat(preds)
PR.to_pickle("/tmp/opt_preds.pkl")

# honest model quality on the walk-forward predictions
from sklearn.metrics import roc_auc_score
Q = PR.merge(P[["date", "ticker", "ex20", "ex60", "yreb"]], on=["date", "ticker"])
quality = {}
for name, y, p in (("p20", Q.ex20 > 0, Q.p20), ("p60", Q.ex60 > 0, Q.p60), ("reb", Q.yreb, Q.reb)):
    ok = p.notna() & (Q.ex20.notna() if name == "p20" else Q.ex60.notna() if name == "p60" else Q.yreb.notna())
    for per, sel in (("valid", Q.date < "2025-01-01"), ("test", Q.date >= "2025-01-01")):
        s = ok & sel
        quality[f"{name}_{per}"] = round(float(roc_auc_score(y[s].astype(bool), p[s])), 4)
log(f"walk-forward AUC {quality}")

# ---------------- strategy simulation
sim = json.load(open("/home/claude/design/simdata.json")); fxm = dict(zip(sim["months"], sim["fx"]))
pct = lambda s: s.rank(pct=True)
SIG = {}
for d, g in PR.groupby("date"):
    g = g.set_index("ticker")
    m = mem.loc[d]; ok = m[m].index.difference(crash.loc[d][crash.loc[d]].index)
    s = pd.DataFrame(index=g.index.intersection(ok))
    s["mom"] = pct(score.loc[d].reindex(s.index)); s["p60"] = pct(g.p60.reindex(s.index)); s["p20"] = pct(g.p20.reindex(s.index))
    s["val"] = pct(f["ep_pct"].loc[d].reindex(s.index).fillna(0.5) + f["bp_pct"].loc[d].reindex(s.index).fillna(0.5))
    s["reb"] = g.reb.reindex(s.index).fillna(0) / max(g.reb.max(), 1e-9) if g.reb.notna().any() else 0.0
    SIG[d] = s.fillna(0.5)
sig_days = sorted(SIG)
P_ = px.ffill()

def run(w, n, k, start, end):
    days = idx[(idx >= start) & (idx <= end)]
    picks_at = [d for d in sig_days if start <= d <= end]
    pi = 0; sh = {}; cur = []; val = []; inv = 0.0; since = k; fee = 0.001
    for d in days:
        if pi < len(picks_at) and d >= picks_at[pi]:
            if since >= k or not cur:
                s = SIG[picks_at[pi]]
                sc = sum(w[c] * s[c] for c in w if w[c])
                new = list(sc.sort_values(ascending=False).index[:n])
                p = P_.loc[d]
                drop = [t for t in cur if t not in new]; add = [t for t in new if t not in cur]
                cash = sum(sh.pop(t, 0) * p[t] for t in drop) * (1 - fee)
                for t in add:
                    sh[t] = sh.get(t, 0) + cash / len(add) * (1 - fee) / p[t]
                cur = new; since = 0
            pi += 1
        p = P_.loc[d]; fx = fxm.get(d.strftime("%Y-%m"), sim["fx"][-1])
        for t in cur:
            sh[t] = sh.get(t, 0) + 1000 / fx / len(cur) * (1 - fee) / p[t]
        inv += 1000; since += 1
        val.append(sum(s * p[t] for t, s in sh.items()) * fx)
    v = np.array(val); T = len(v); tt = np.arange(T) / 252; vp = v[v > 0]
    lo, hi = -0.95, 3.0
    for _ in range(60):
        r = (lo + hi) / 2
        if (1000 * (1 + r) ** (tt[-1] - tt)).sum() > v[-1]: hi = r
        else: lo = r
    return dict(irr=round((lo + hi) / 2, 4), mdd=round(float((vp / np.maximum.accumulate(vp) - 1).min()), 3), value=round(v[-1]), invested=inv,
                line=[round(x) for x in v[::5]])

def spy_run(start, end):
    days = idx[(idx >= start) & (idx <= end)]; sh = 0; v = []
    for d in days:
        fx = fxm.get(d.strftime("%Y-%m"), sim["fx"][-1]); sh += 1000 / fx * 0.999 / spy.loc[d]; v.append(sh * spy.loc[d] * fx)
    v = np.array(v); tt = np.arange(len(v)) / 252; lo, hi = -0.95, 3.0
    for _ in range(60):
        r = (lo + hi) / 2
        if (1000 * (1 + r) ** (tt[-1] - tt)).sum() > v[-1]: hi = r
        else: lo = r
    return dict(irr=round((lo + hi) / 2, 4), mdd=round(float((v / np.maximum.accumulate(v) - 1).min()), 3))

VA, VB, TA, TB = pd.Timestamp("2019-01-02"), pd.Timestamp("2024-12-31"), pd.Timestamp("2025-01-02"), idx[-1]
grid = []
WS = [dict(mom=a, p60=b, p20=c, val=e, reb=r) for a, b, c, e, r in itertools.product([0, .5, 1], [0, .5, 1], [0, .5], [0, .5], [0, .5]) if a + b + c + e + r > 0]
for w in WS:
    for n in (5, 10, 20):
        for k in (5, 20, 60):
            a = run(w, n, k, VA, VB); b = run(w, n, k, TA, TB)
            grid.append(dict(w=w, n=n, k=k, valid=a, test=b))
    log(f"weights {w} done")
spy_v, spy_t = spy_run(VA, VB), spy_run(TA, TB)
json.dump(dict(grid=grid, spy_valid=spy_v, spy_test=spy_t, quality=quality), open("/tmp/opt_grid.json", "w"), default=float)
log("grid saved")
