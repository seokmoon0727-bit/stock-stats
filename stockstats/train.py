"""Weekly AI training (GitHub Actions, Saturday).

1. Turn each raw 1-minute file in the vault into one row of daily features per stock
   (data/features/intraday_daily.csv.gz, kept in git), then delete raw files older than KEEP_RAW_DAYS.
2. Build a panel of features every 5 trading days since 2017 from ~10 years of daily prices, plus news counts
   (from 2026-04-29) and intraday features (from when collection started) where they exist.
3. Labels: did the stock beat SPY over the next 20 / 60 trading days?
4. Honest check: train on the past, test on the last 2 years it never saw (with a 60-day gap); report AUC and how the
   top 10% did. Then refit on everything and score today. Also a small model for "SPY up over 20 days".
5. Save today's predictions (data/predictions/DATE.csv) and grade older ones once 20 trading days have passed
   (the live scoreboard). Write public/data/predict.json for the web app.

Offline test: python -m stockstats.train --offline prices.pkl
"""
import datetime as dt, io, json, os, sys
import numpy as np, pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

from stockstats import daily, rules, site_export

ROOT = daily.ROOT
D = daily.D
KEEP_RAW_DAYS = 35
STEP = 5


def log(m):
    print(f"[{dt.datetime.now():%H:%M:%S}] {m}", flush=True)


# ------------------------------------------------------------- 1. intraday features
def intraday_features(B):
    B = B.sort_values(["ticker", "t"])
    out = []
    for t, g in B.groupby("ticker"):
        if len(g) < 30:
            continue
        c = g.c.values; r = np.diff(np.log(c))
        hi, lo = g.h.max(), g.l.min()
        vw = (g.c * g.v).sum() / max(g.v.sum(), 1)
        n30 = min(30, len(c) - 1)
        out.append(dict(ticker=t, id_ret=c[-1] / g.o.iloc[0] - 1, id_range=(hi - lo) / c[-1],
                        id_close_loc=(c[-1] - lo) / (hi - lo) if hi > lo else 0.5, id_vol=r.std() * np.sqrt(390),
                        id_last30=c[-1] / c[-1 - n30] - 1, id_vwap_gap=c[-1] / vw - 1, id_volume=float(g.v.sum())))
    return pd.DataFrame(out)


def update_intraday(offline):
    f = D("data", "features", "intraday_daily.csv.gz")
    os.makedirs(os.path.dirname(f), exist_ok=True)
    F = pd.read_csv(f, parse_dates=["date"]) if os.path.exists(f) else pd.DataFrame(columns=["date", "ticker"])
    if offline:
        return F
    from stockstats import vault
    done = set(F.date.dt.strftime("%Y-%m-%d")) if len(F) else set()
    raws = [n for n in vault.names() if n.startswith("raw-")]
    today = dt.date.today()
    for n in raws:
        day = n[4:14]
        if day not in done and day < today.isoformat():
            b = vault.get(n)
            if b:
                x = intraday_features(pd.read_parquet(io.BytesIO(b))); x.insert(0, "date", pd.Timestamp(day))
                F = pd.concat([F, x], ignore_index=True); done.add(day); log(f"intraday features {day}: {len(x)}")
        if day in done and (today - dt.date.fromisoformat(day)).days > KEEP_RAW_DAYS:
            vault.delete(n); log(f"deleted raw {day}")
    F.round(6).to_csv(f, index=False, compression="gzip")
    return F


def news_counts(offline, idx):
    if offline:
        return None
    from stockstats import vault
    rows = []
    for n in [n for n in vault.names() if n.startswith("news-")]:
        b = vault.get(n)
        rows += [json.loads(l) for l in b.decode().splitlines()] if b else []
    if not rows:
        return None
    N = daily.news_by_day(rows, idx, set(s for x in rows for s in x["sym"]))
    g = N.groupby(["date", "ticker"]).agg(good=("good", "sum"), bad=("bad", "sum"), n=("good", "size")).reset_index()
    return {k: g.pivot_table(index="date", columns="ticker", values=k).reindex(idx).fillna(0) for k in ("good", "bad", "n")}, N.date.min()


# ------------------------------------------------------------- 2. panel
def features(px, spy, sectors, news, intra):
    S = px; r = S.pct_change(fill_method=None)
    f = {
        "r5d": S / S.shift(5) - 1, "r1m": S / S.shift(21) - 1, "r3m": S / S.shift(63) - 1, "r6m": S / S.shift(126) - 1,
        "r12s": S.shift(21) / S.shift(252) - 1, "off_high": S / S.rolling(252, min_periods=120).max() - 1,
        "vol63": r.rolling(63).std() * np.sqrt(252), "dist50": S / S.rolling(50).mean() - 1,
        "dist200": S / S.rolling(200, min_periods=150).mean() - 1,
    }
    f["mom_pct"] = rules.momentum_score(S, S.notna())
    f["r1m_pct"] = f["r1m"].rank(axis=1, pct=True)
    sec = pd.Series(sectors).reindex(S.columns)
    f["sec_r6m"] = f["r6m"].T.groupby(sec).transform("median").T
    mkt = {"spy_r1m": spy / spy.shift(21) - 1, "spy_r3m": spy / spy.shift(63) - 1, "spy_dd": spy / spy.rolling(252, min_periods=120).max() - 1,
           "breadth50": (S > S.rolling(50).mean()).where(S.notna()).mean(axis=1), "spy_vol21": spy.pct_change().rolling(21).std() * np.sqrt(252)}
    if news is not None:
        cnt, start = news
        for k in ("good", "bad", "n"):
            v = cnt[k].reindex(columns=S.columns).fillna(0).rolling(21, min_periods=1).sum()
            v[v.index < start + pd.Timedelta(days=30)] = np.nan
            f[f"news_{k}21"] = v
    intra_cols = []
    if intra is not None and len(intra):
        for c in [c for c in intra.columns if c.startswith("id_")]:
            w = intra.pivot_table(index="date", columns="ticker", values=c).reindex(S.index).reindex(columns=S.columns)
            f[c + "5"] = w.rolling(5, min_periods=1).mean(); intra_cols.append(c + "5")
    return f, mkt


REB_DD = -0.15      # a stock counts as "fallen" when it is 15%+ below its 60-day high
REB_DAYS = 20       # V-shaped rebound = within 20 trading days it wins back at least half of that fall


def rebound(px, spy, f, mkt, test_start, info):
    """Probability of a V-shaped rebound for stocks that have fallen hard. Trained and tested like the main model."""
    hi60 = px.rolling(60, min_periods=40).max()
    dd60 = px / hi60 - 1
    fut_max = px[::-1].rolling(REB_DAYS, min_periods=REB_DAYS).max()[::-1].shift(-1)
    y = (fut_max >= px + 0.5 * (hi60 - px)).where(fut_max.notna())
    days_since = px.rolling(60, min_periods=40).apply(lambda a: len(a) - 1 - a.argmax(), raw=True)
    extra = {"dd60": dd60, "r10d": px / px.shift(10) - 1, "days_since_hi60": days_since,
             "drop_speed": dd60 / (days_since + 1)}
    F = dict(f); F.update(extra)
    cols = list(F) + list(mkt)
    idx = px.index
    rows = []
    for d in idx[260::STEP]:
        m = dd60.loc[d] <= REB_DD
        if m.sum() == 0:
            continue
        x = pd.DataFrame({k: v.loc[d][m] for k, v in F.items()})
        for k, v in mkt.items():
            x[k] = v.loc[d]
        x["date"] = d; x["y"] = y.loc[d][m]
        rows.append(x)
    P = pd.concat(rows).rename_axis("ticker").reset_index()
    L = P.dropna(subset=["y"])
    tr = L[L.date < test_start - pd.Timedelta(days=40)]; te = L[L.date >= test_start]
    ct = [c for c in cols if tr[c].notna().any()]
    mdl = lambda: HistGradientBoostingClassifier(max_iter=200, learning_rate=0.04, max_leaf_nodes=15, min_samples_leaf=150,
                                                 l2_regularization=1.0, random_state=0)
    m = mdl().fit(tr[ct], tr.y.astype(bool))
    p = m.predict_proba(te[ct])[:, 1]; te = te.assign(p=p)
    auc = roc_auc_score(te.y.astype(bool), p) if te.y.nunique() > 1 else None
    top = te.groupby("date").apply(lambda g: g.nlargest(max(len(g) // 5, 1), "p").y.mean()).mean()
    res = dict(def_dd=REB_DD, def_days=REB_DAYS, n_train=len(tr), n_test=len(te), auc=round(float(auc), 4) if auc else None,
               base=round(float(te.y.mean()), 4), top20pct_hit=round(float(top), 4), test_from=str(te.date.min().date()))
    res["useful"] = bool(auc and auc > 0.55 and top > te.y.mean() * 1.1)
    cf = [c for c in cols if L[c].notna().sum() > 500]
    m2 = mdl().fit(L[cf], L.y.astype(bool))
    d = idx[-1]; mnow = dd60.loc[d] <= REB_DD
    now = pd.DataFrame({k: v.loc[d][mnow] for k, v in F.items()})
    for k, v in mkt.items():
        now[k] = v.loc[d]
    now["p"] = m2.predict_proba(now[cf])[:, 1] if len(now) else []
    now = now.sort_values("p", ascending=False)
    res["stocks"] = [[t, info.name.get(t, ""), rules.SECTOR_KO.get(info.sector.get(t, ""), ""), round(float(r.p), 4), round(float(r.dd60), 4),
                      round(float(r.r5d), 4) if pd.notna(r.r5d) else None, int(r.days_since_hi60)] for t, r in now.iterrows()]
    log(f"rebound: {dict((k, v) for k, v in res.items() if k != 'stocks')} candidates={len(now)}")
    return res


def panel(f, mkt, dates, labels=None):
    parts = []
    for d in dates:
        x = pd.DataFrame({k: v.loc[d] for k, v in f.items()})
        for k, v in mkt.items():
            x[k] = v.loc[d]
        x["date"] = d
        if labels:
            for k, v in labels.items():
                x[k] = v.loc[d]
        parts.append(x.dropna(subset=["r6m", "r12s"]))
    return pd.concat(parts).rename_axis("ticker").reset_index()


def main(offline=None):
    U = daily.sp500_list(); tickers = sorted(set(U.ticker))
    if offline:
        px = pd.read_pickle(offline); px = px[[c for c in tickers + ["SPY"] if c in px.columns]]
    else:
        px = daily.load_prices(tickers + ["SPY"], days=2650)
    px = px.dropna(axis=1, how="all"); spy = px.pop("SPY")
    log(f"prices {px.shape} {px.index[0].date()}..{px.index[-1].date()}")
    intra = update_intraday(offline)
    news = news_counts(offline, px.index)
    f, mkt = features(px, spy, U.set_index("ticker").sector.to_dict(), news, intra)
    feat_cols = list(f) + list(mkt)
    ex = {h: (px.shift(-h) / px - 1).sub(spy.shift(-h) / spy - 1, axis=0) for h in (20, 60)}
    lab = {f"ex{h}": ex[h] for h in ex}
    idx = px.index
    dates = idx[260::STEP]
    P = panel(f, mkt, dates, lab)
    log(f"panel {P.shape}")

    def model():
        return HistGradientBoostingClassifier(max_iter=250, learning_rate=0.04, max_leaf_nodes=15, min_samples_leaf=300,
                                              l2_regularization=1.0, random_state=0)

    res = {}; models = {}
    test_start = idx[-1] - pd.DateOffset(years=2)
    for h in (20, 60):
        y = f"ex{h}"; L = P.dropna(subset=[y])
        last_lab = L.date.max()
        tr = L[L.date < test_start - pd.Timedelta(days=int(h * 1.5))]; te = L[(L.date >= test_start)]
        ct = [c for c in feat_cols if tr[c].notna().any()]
        m = model().fit(tr[ct], tr[y] > 0)
        p = m.predict_proba(te[ct])[:, 1]
        te = te.assign(p=p)
        auc = roc_auc_score(te[y] > 0, p)
        dec = te.groupby("date").apply(lambda g: pd.Series({"top": g.nlargest(max(len(g) // 10, 1), "p")[y].mean(),
                                                           "bot": g.nsmallest(max(len(g) // 10, 1), "p")[y].mean(),
                                                           "all": g[y].mean(),
                                                           "top20_win": (g.nlargest(20, "p")[y] > 0).mean()}))
        res[h] = dict(auc=round(auc, 4), test_from=str(te.date.min().date()), test_to=str(te.date.max().date()), n_test=len(te),
                      top10_avg=round(dec.top.mean(), 4), bottom10_avg=round(dec.bot.mean(), 4), all_avg=round(dec["all"].mean(), 4),
                      top20_win=round(dec.top20_win.mean(), 4), base_win=round(float((te[y] > 0).mean()), 4))
        res[h]["useful"] = bool(auc > 0.52 and dec.top.mean() > dec["all"].mean())
        log(f"h{h}: {res[h]}")
        cf = [c for c in feat_cols if L[c].notna().sum() > 1000]
        models[h] = (model().fit(L[cf], L[y] > 0), cf)

    # SPY model (daily samples)
    M = pd.DataFrame(mkt); M["y"] = (spy.shift(-20) / spy - 1) > 0; M["yv"] = spy.shift(-20).notna()
    M = M.iloc[260:]; ML = M[M.yv]
    trm = ML[ML.index < test_start - pd.Timedelta(days=30)]; tem = ML[ML.index >= test_start]
    sm = HistGradientBoostingClassifier(max_iter=150, learning_rate=0.03, max_leaf_nodes=7, min_samples_leaf=80, random_state=0)
    sm.fit(trm[list(mkt)], trm.y)
    sp_te = sm.predict_proba(tem[list(mkt)])[:, 1]
    spy_res = dict(auc=round(roc_auc_score(tem.y, sp_te), 4) if tem.y.nunique() > 1 else None, base_up=round(float(ML.y.mean()), 4),
                   test_hit=round(float(((sp_te > 0.5) == tem.y).mean()), 4), test_always_up=round(float(tem.y.mean()), 4))
    sm.fit(ML[list(mkt)], ML.y)
    spy_res["useful"] = bool(spy_res["auc"] and spy_res["auc"] > 0.55 and spy_res["test_hit"] > spy_res["test_always_up"])
    spy_p = float(sm.predict_proba(M[list(mkt)].iloc[[-1]])[:, 1][0])
    log(f"spy: {spy_res} p={spy_p:.3f}")

    # today
    d = idx[-1]
    now = panel(f, mkt, [d])
    for h in (20, 60):
        m, cf = models[h]; now[f"p{h}"] = m.predict_proba(now[cf])[:, 1]
    now = now.sort_values("p20", ascending=False)
    pred_dir = D("data", "predictions"); os.makedirs(pred_dir, exist_ok=True)
    if not offline:
        now[["ticker", "p20", "p60"]].assign(spy_p20=spy_p).round(4).to_csv(os.path.join(pred_dir, f"{d.date()}.csv"), index=False)

    # live scoreboard
    board = []
    for fn in sorted(os.listdir(pred_dir)):
        pd_ = pd.Timestamp(fn[:10])
        if pd_ not in idx:
            continue
        i = idx.get_loc(pd_)
        if i + 20 > len(idx) - 1:
            board.append(dict(date=fn[:10], status="채점 대기", due=None)); continue
        q = pd.read_csv(os.path.join(pred_dir, fn)).set_index("ticker")
        e = ex[20].loc[pd_].reindex(q.index).dropna(); q = q.loc[e.index]
        top = q.p20.nlargest(20).index
        spy_up = bool(spy.iloc[i + 20] > spy.iloc[i])
        board.append(dict(date=fn[:10], status="채점 완료", auc=round(roc_auc_score(e > 0, q.p20), 4) if (e > 0).nunique() > 1 else None,
                          top20_win=round(float((e[top] > 0).mean()), 4), top20_avg=round(float(e[top].mean()), 4),
                          all_avg=round(float(e.mean()), 4), spy_p20=round(float(q.spy_p20.iloc[0]), 4), spy_up=spy_up))
    info = U.set_index("ticker")
    reb = rebound(px, spy, f, mkt, test_start, info)
    if not offline:
        try:
            from stockstats import fundamentals
            fundamentals.screen(px, info, log)
        except Exception as e:      # the screen is optional; never block the weekly model
            log(f"value screen failed: {e}")
    if not offline:
        rd = D("data", "predictions_rebound"); os.makedirs(rd, exist_ok=True)
        pd.DataFrame(reb["stocks"], columns=["ticker", "name", "sector", "p", "dd60", "r5d", "days_since_hi"])[["ticker", "p", "dd60"]] \
            .to_csv(os.path.join(rd, f"{d.date()}.csv"), index=False)
    site_export.dump("predict.json", dict(
        rebound=reb,
        date=str(d.date()), trained=dt.datetime.now().strftime("%Y-%m-%d %H:%M"), features=feat_cols, backtest=res,
        spy=dict(p20=round(spy_p, 4), **spy_res), scoreboard=board[::-1][:30],
        intraday_days=int(intra.date.nunique()) if intra is not None and len(intra) else 0,
        stocks=[[r.ticker, info.name.get(r.ticker, ""), rules.SECTOR_KO.get(info.sector.get(r.ticker, ""), ""), round(r.p20, 4), round(r.p60, 4)]
                for r in now.itertuples()]))
    log("done")


if __name__ == "__main__":
    main(offline=sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "--offline" else None)
