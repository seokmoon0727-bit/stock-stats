"""Live paper test: from START, after every US session put 100,000 won (virtual) into EVERY S&P 500 stock at the close.

Each daily purchase ("tranche") is stored with the signals the system showed that day (momentum rank, fast-crash flag,
AI 20/60-day probabilities, V-rebound probability, distance from the 60-day high). Later we can see which signals
picked the tranches that did best, and how often the V-rebound candidates really bounced.
Files: data/paper/tranches-YYYY-MM.csv.gz (git), public/data/paper.json (web app).
"""
import glob, json, os
import numpy as np, pandas as pd, requests

from stockstats import daily, rules, site_export

START = os.environ.get("PAPER_START", "2024-12-16")   # 2024-12-16..2026-12-11 backfilled out-of-sample, live from 2026-12-14
LIVE_START = "2026-12-14"
PER = 100_000
DIR = daily.D("data", "paper")


def usdkrw(prev=None):
    try:
        r = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/KRW=X", params={"range": "5d", "interval": "1d"},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
        v = [x for x in r.json()["chart"]["result"][0]["indicators"]["quote"][0]["close"] if x]
        return float(v[-1]), False
    except Exception:
        return (prev or 1450.0), True


def latest_csv(folder, day):
    fs = sorted(f for f in glob.glob(os.path.join(folder, "*.csv")) if os.path.basename(f)[:10] <= day)
    return pd.read_csv(fs[-1]).set_index("ticker") if fs else None


def load():
    fs = sorted(glob.glob(os.path.join(DIR, "tranches-*.csv.gz")))
    return pd.concat([pd.read_csv(f, parse_dates=["date"]) for f in fs]) if fs else pd.DataFrame()


def build(px, snap, d):
    os.makedirs(DIR, exist_ok=True)
    T = load()
    have = set(T.date.dt.strftime("%Y-%m-%d")) if len(T) else set()
    days = [x for x in px.index if str(x.date()) >= START and str(x.date()) not in have]
    prev_fx = float(T.fx.iloc[-1]) if len(T) else None
    new = []
    for day in days:
        today = day == px.index[-1]   # a missed day is filled at its own close, but without that day's rank/flag
        fx, est = usdkrw(prev_fx)
        ds = str(day.date())
        pr = latest_csv(daily.D("data", "predictions"), ds)
        rb = latest_csv(daily.D("data", "predictions_rebound"), ds)
        hi60 = px.rolling(60, min_periods=40).max().loc[day]
        for t, x in snap.iterrows():
            c = px[t].loc[day] if t in px else np.nan
            if not np.isfinite(c):
                continue
            new.append(dict(date=day, ticker=t, price=round(float(c), 4), fx=round(fx, 2), fx_est=est,
                            shares=PER / fx / c, rank=x["rank"] if today else np.nan, flag=(x["flag"] if isinstance(x["flag"], str) else "") if today else "",
                            p20=pr.p20.get(t) if pr is not None else np.nan, p60=pr.p60.get(t) if pr is not None else np.nan,
                            reb_p=rb.p.get(t) if rb is not None and t in rb.index else np.nan,
                            dd60=float(c / hi60[t] - 1) if np.isfinite(hi60.get(t, np.nan)) else np.nan))
        spy_c = float(px["SPY"].loc[day])
        new.append(dict(date=day, ticker="SPY", price=spy_c, fx=round(fx, 2), fx_est=est, shares=PER * len(snap) / fx / spy_c,
                        rank=np.nan, flag="", p20=np.nan, p60=np.nan, reb_p=np.nan, dd60=np.nan))
    if new:
        N = pd.DataFrame(new)
        for m, g in N.groupby(N.date.dt.strftime("%Y-%m")):
            f = os.path.join(DIR, f"tranches-{m}.csv.gz")
            old = pd.read_csv(f, parse_dates=["date"]) if os.path.exists(f) else pd.DataFrame()
            pd.concat([old, g]).round(6).to_csv(f, index=False, compression="gzip")
        T = load()
    if T.empty:
        return
    export(T, px, d)


def export(T, px, d):
    T = T[T.ticker.isin(px.columns)]      # stocks that left the index (no price any more) drop out of the valuation
    fx_now = float(T.fx.iloc[-1])
    last = px.ffill().iloc[-1]
    T = T.assign(now=T.ticker.map(last), krw_in=float(PER))
    T.loc[T.ticker == "SPY", "krw_in"] = T[T.ticker == "SPY"].shares * T[T.ticker == "SPY"].price * T[T.ticker == "SPY"].fx
    T["value"] = T.shares * T.now * fx_now
    T["ret"] = T.value / T.krw_in - 1
    St = T[T.ticker != "SPY"]; Sp = T[T.ticker == "SPY"]
    dates = sorted(T.date.unique())
    # daily line: total invested and value marked at each day's close (using that day's fx)
    fxd = T.groupby("date").fx.first()
    pxd = px.ffill().reindex(pd.DatetimeIndex(dates))
    cs = St.pivot_table(index="date", columns="ticker", values="shares", aggfunc="sum").reindex(pxd.index).fillna(0).cumsum()
    val = (cs * pxd.reindex(columns=cs.columns)).sum(axis=1) * fxd.reindex(pxd.index)
    inv = St.groupby("date").krw_in.sum().reindex(pxd.index).fillna(0).cumsum()
    spv = Sp.set_index("date").shares.reindex(pxd.index).fillna(0).cumsum() * pxd["SPY"] * fxd.reindex(pxd.index)
    line = [[str(x.date()), round(float(a)), round(float(b)), round(float(c))] for x, a, b, c in zip(pxd.index, inv, val, spv)]
    per = St.groupby("ticker").agg(invested=("krw_in", "sum"), value=("value", "sum"), days=("date", "nunique"))
    per["ret"] = per.value / per.invested - 1
    # signal buckets: how did tranches bought with each signal do so far (and after 5/20 trading days when available)
    idx = px.index
    pos = {x: i for i, x in enumerate(idx)}

    def fwd(row, h):
        i = pos.get(row.date)
        if i is None or i + h >= len(idx):
            return np.nan
        return px[row.ticker].iloc[i + h] / row.price - 1
    St = St.assign(f5=[fwd(r, 5) for r in St.itertuples()], f20=[fwd(r, 20) for r in St.itertuples()],
                   px_ret=St.now / St.price - 1)

    def buckets(col, edges, labels):
        b = pd.cut(St[col], edges, labels=labels, include_lowest=True)
        g = St.groupby(b, observed=False)
        return [dict(label=str(k), n=int(len(v)), now=_r(v.px_ret.mean()), win=_r((v.px_ret > 0).mean()),
                     f5=_r(v.f5.mean()), f5_n=int(v.f5.notna().sum()), f20=_r(v.f20.mean()), f20_n=int(v.f20.notna().sum()))
                for k, v in g]
    tables = dict(
        rank=buckets("rank", [0, 5, 20, 50, 100, 250, 600], ["1~5위", "6~20위", "21~50위", "51~100위", "101~250위", "251위~"]),
        p60=buckets("p60", [0, .45, .5, .55, .6, 1], ["45% 미만", "45~50%", "50~55%", "55~60%", "60% 이상"]),
        reb=buckets("reb_p", [0, .2, .3, .4, 1], ["20% 미만", "20~30%", "30~40%", "40% 이상"]),
        dd60=buckets("dd60", [-1, -.3, -.2, -.1, -.05, 0.0001], ["−30% 아래", "−30~−20%", "−20~−10%", "−10~−5%", "−5~0%"]))
    # V-rebound live check: candidates bought on day d, did they win back half of the fall within 20 trading days?
    hi60 = px.rolling(60, min_periods=40).max()
    vr = []
    for r in St[St.reb_p.notna()].itertuples():
        i = pos.get(r.date)
        if i is None:
            continue
        fut = px[r.ticker].iloc[i + 1:i + 21]
        target = r.price + 0.5 * (hi60[r.ticker].iloc[i] - r.price)
        hit = bool((fut >= target).any()) if len(fut) else None
        vr.append(dict(p=r.reb_p, done=len(fut) >= 20, hit=hit))
    V = pd.DataFrame(vr)
    vtab = []
    if len(V):
        V["b"] = pd.cut(V.p, [0, .2, .3, .4, 1], labels=["20% 미만", "20~30%", "30~40%", "40% 이상"], include_lowest=True)
        for k, g in V.groupby("b", observed=False):
            done = g[g.done]
            vtab.append(dict(label=str(k), n=int(len(g)), done=int(len(done)), hit_so_far=_r(g.hit.mean()), hit_done=_r(done.hit.mean()) if len(done) else None))
    site_export.dump("paper.json", dict(
        start=START, live_start=LIVE_START, per=PER, days=len(dates), last=str(pd.Timestamp(dates[-1]).date()), fx=fx_now, fx_est=bool(T.fx_est.iloc[-1]),
        invested=float(St.krw_in.sum()), value=float(St.value.sum()), spy_value=float(Sp.value.sum()),
        line=line, stocks=[[t, round(r.invested), round(r.value), round(r.ret, 4), int(r.days)] for t, r in per.sort_values("ret", ascending=False).iterrows()],
        tables=tables, vrebound=vtab))


def _r(v):
    return None if v is None or (isinstance(v, float) and not np.isfinite(v)) or pd.isna(v) else round(float(v), 4)
