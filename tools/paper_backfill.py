"""One-time backfill of the live paper test from 2024-12-16 to 2026-12-11 (the live record starts 2026-12-14).

Every signal is what the system could have known on that day:
- momentum rank and fast-crash flag from prices up to that day;
- AI 20/60-day and V-rebound probabilities from models trained ONLY on data before 2024-09 (the same split the
  weekly training uses for its honest test), so the two backfilled years are out-of-sample for the models.
Universe = today's S&P 500 list (stocks that left the index in between are missing: survivorship bias).
Won at each day's USD/KRW close (Yahoo). Run from the repo root: python tools/paper_backfill.py
"""
import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.getcwd())
from sklearn.ensemble import HistGradientBoostingClassifier
from stockstats import daily, rules, train, paper

BF_START, BF_END = pd.Timestamp("2024-12-16"), pd.Timestamp("2026-12-11")
U = pd.read_csv("data/sp500_list.csv"); tickers = sorted(set(U.ticker))
px = pd.read_pickle("/home/claude/ev/uni_px.pkl")
px = px[[c for c in tickers + ["SPY"] if c in px.columns]]
# add 12-10 and 12-11 from the daily snapshots (close = previous close x (1 + r1d)); SPY from Yahoo
spy_y = pd.read_pickle("/tmp/yh_SPY.pkl")
for day in ["2026-12-10", "2026-12-11"]:
    s = pd.read_csv(f"data/snapshots/{day}.csv.gz", index_col=0)
    row = px.iloc[-1] * (1 + s.r1d.reindex(px.columns))
    row["SPY"] = spy_y.loc[day]
    px.loc[pd.Timestamp(day)] = row
px = px.sort_index()
spy = px.pop("SPY")
fx = pd.read_pickle("/tmp/yh_KRWX.pkl").reindex(px.index).ffill()
print("prices", px.shape, px.index[-1].date())

info = U.set_index("ticker")
f, mkt = train.features(px, spy, info.sector.to_dict(), None, None)
cols = list(f) + list(mkt)
ex = {h: (px.shift(-h) / px - 1).sub(spy.shift(-h) / spy - 1, axis=0) for h in (20, 60)}
idx = px.index
cut = BF_START - pd.Timedelta(days=95)                       # labels of 60 trading days must end before BF_START
P = train.panel(f, mkt, idx[260::train.STEP], {f"ex{h}": ex[h] for h in ex})
models = {}
for h in (20, 60):
    L = P.dropna(subset=[f"ex{h}"]); tr = L[L.date < cut]
    ct = [c for c in cols if tr[c].notna().any()]
    models[h] = (HistGradientBoostingClassifier(max_iter=250, learning_rate=0.04, max_leaf_nodes=15, min_samples_leaf=300,
                                                l2_regularization=1.0, random_state=0).fit(tr[ct], tr[f"ex{h}"] > 0), ct)
# rebound model trained before the cut (same definition as train.rebound)
hi60 = px.rolling(60, min_periods=40).max(); dd60 = px / hi60 - 1
fut_max = px[::-1].rolling(train.REB_DAYS, min_periods=train.REB_DAYS).max()[::-1].shift(-1)
yr = (fut_max >= px + 0.5 * (hi60 - px)).where(fut_max.notna())
days_since = px.rolling(60, min_periods=40).apply(lambda a: len(a) - 1 - a.argmax(), raw=True)
F = dict(f); F.update({"dd60": dd60, "r10d": px / px.shift(10) - 1, "days_since_hi60": days_since, "drop_speed": dd60 / (days_since + 1)})
rcols = list(F) + list(mkt)
rows = []
for d in idx[260::train.STEP]:
    if d >= BF_START - pd.Timedelta(days=40):
        break
    m = dd60.loc[d] <= train.REB_DD
    if m.sum():
        x = pd.DataFrame({k: v.loc[d][m] for k, v in F.items()})
        for k, v in mkt.items():
            x[k] = v.loc[d]
        x["y"] = yr.loc[d][m]; rows.append(x)
R = pd.concat(rows).dropna(subset=["y"])
rct = [c for c in rcols if R[c].notna().any()]
rmodel = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.04, max_leaf_nodes=15, min_samples_leaf=150,
                                        l2_regularization=1.0, random_state=0).fit(R[rct], R.y.astype(bool))
print("models trained on data before", cut.date())

score = rules.momentum_score(px, px.notna())
crash = rules.fast_crash(px).fillna(False)
days = idx[(idx >= BF_START) & (idx <= BF_END)]
out = []
for d in days:
    x = pd.DataFrame({k: v.loc[d] for k, v in f.items()})
    for k, v in mkt.items():
        x[k] = v.loc[d]
    x = x[px.loc[d].notna()]
    p20 = models[20][0].predict_proba(x[models[20][1]])[:, 1]; p60 = models[60][0].predict_proba(x[models[60][1]])[:, 1]
    rk = score.loc[d].rank(ascending=False, method="first")
    m = (dd60.loc[d] <= train.REB_DD) & px.loc[d].notna()
    rb = pd.Series(np.nan, index=x.index)
    if m.sum():
        xr = pd.DataFrame({k: v.loc[d][m] for k, v in F.items()})
        for k, v in mkt.items():
            xr[k] = v.loc[d]
        rb.loc[xr.index] = rmodel.predict_proba(xr[rct])[:, 1]
    c = px.loc[d][x.index]; fxd = float(fx.loc[d])
    T = pd.DataFrame(dict(date=d, ticker=x.index, price=c.values.round(4), fx=round(fxd, 2), fx_est=False, shares=paper.PER / fxd / c.values,
                          rank=rk.reindex(x.index).values, flag=np.where(crash.loc[d].reindex(x.index).fillna(False), "제외(폭락)", ""),
                          p20=p20, p60=p60, reb_p=rb.values, dd60=dd60.loc[d].reindex(x.index).values))
    out.append(T)
    out.append(pd.DataFrame([dict(date=d, ticker="SPY", price=float(spy.loc[d]), fx=round(fxd, 2), fx_est=False,
                                  shares=paper.PER * len(x) / fxd / float(spy.loc[d]), rank=np.nan, flag="", p20=np.nan, p60=np.nan, reb_p=np.nan, dd60=np.nan)]))
A = pd.concat(out)
os.makedirs(paper.DIR, exist_ok=True)
for mth, g in A.groupby(A.date.dt.strftime("%Y-%m")):
    fn = os.path.join(paper.DIR, f"tranches-{mth}.csv.gz")
    old = pd.read_csv(fn, parse_dates=["date"]) if os.path.exists(fn) else pd.DataFrame()
    if len(old):
        old = old[~old.date.isin(g.date.unique())]
    pd.concat([g, old]).sort_values(["date", "ticker"]).round(6).to_csv(fn, index=False, compression="gzip")
print("tranches", len(A), "days", len(days))
