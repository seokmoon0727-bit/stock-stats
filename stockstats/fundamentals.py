"""'NVIDIA-type' screen: profitable fast growers that became cheap against their OWN history after a big fall.

Data: SEC EDGAR XBRL (free): net income, stockholders' equity, shares outstanding. Only numbers already filed on a day
are used for that day. Run weekly from train.py; writes public/data/value_screen.json.

Conditions (from the 2016-2023 study, see tools/ and the chat summary):
  1. ROE (trailing-12-month net income / equity) >= 20%
  2. trailing-12-month net income grew >= 20% vs a year earlier
  3. P/E <= 80% of its own median over the last 3 years
  4. price >= 25% below its 52-week high
"""
import datetime as dt, json, time
import numpy as np, pandas as pd, requests

from stockstats import rules, site_export

UA = {"User-Agent": "Personal research backtest seokm research@gmail.com", "Accept-Encoding": "gzip, deflate"}   # same contact line as the PC downloader
COND = dict(roe=0.20, growth=0.20, rel_pe=0.80, off_high=-0.25)


def _get(url):
    for _ in range(5):
        try:
            r = requests.get(url, headers=UA, timeout=60)
        except requests.RequestException:
            time.sleep(5); continue
        time.sleep(0.12)
        if r.status_code == 429:
            time.sleep(30); continue
        return r
    return None


def fetch(tickers, log=print):
    import os
    cmap = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "sec_cik_map.json")))
    try:   # refresh with SEC's current list when reachable (new listings)
        r = _get("https://www.sec.gov/files/company_tickers.json")
        cmap.update({v["ticker"].upper().replace(".", "-"): int(v["cik_str"]) for v in r.json().values()})
    except Exception:
        pass
    rows = []
    for i, t in enumerate(tickers):
        cik = cmap.get(t) or cmap.get(t.replace("-", ""))
        if not cik:
            continue
        for tax, c in (("us-gaap", "NetIncomeLoss"), ("us-gaap", "StockholdersEquity"), ("dei", "EntityCommonStockSharesOutstanding")):
            r = _get(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik:010d}/{tax}/{c}.json")
            if (r is None or r.status_code != 200) and c == "NetIncomeLoss":
                r = _get(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik:010d}/us-gaap/ProfitLoss.json")
            if r is None or r.status_code != 200:
                continue
            for unit, facts in r.json().get("units", {}).items():
                for x in facts:
                    if x.get("filed", "") >= "2018-01-01":
                        rows.append((t, c, x.get("start"), x["end"], x["val"], x["filed"]))
        if (i + 1) % 100 == 0:
            log(f"sec facts {i + 1}/{len(tickers)}")
    return pd.DataFrame(rows, columns=["ticker", "concept", "start", "end", "val", "filed"])


def quarterly(F):
    """Per ticker: quarter ends with trailing-12-month net income (as first filed), equity and shares."""
    out = []
    F = F.copy(); F["end"] = pd.to_datetime(F.end); F["filed"] = pd.to_datetime(F.filed); F["start"] = pd.to_datetime(F.start)
    for t, g in F.groupby("ticker"):
        ni = g[g.concept == "NetIncomeLoss"].dropna(subset=["start"])
        ni = ni.assign(days=(ni.end - ni.start).dt.days).sort_values("filed").drop_duplicates(["start", "end"])
        q = ni[(ni.days > 75) & (ni.days < 105)][["start", "end", "val", "filed"]]
        ann = ni[(ni.days > 340) & (ni.days < 390)]
        extra = []
        for a in ann.itertuples():                      # Q4 = year - (Q1+Q2+Q3)
            inside = q[(q.start >= a.start - pd.Timedelta(days=5)) & (q.end < a.end - pd.Timedelta(days=20))]
            if len(inside) == 3 and not (q.end - a.end).abs().lt(pd.Timedelta(days=10)).any():
                extra.append((a.end - pd.Timedelta(days=90), a.end, a.val - inside.val.sum(), a.filed))
        q = pd.concat([q, pd.DataFrame(extra, columns=q.columns)]).sort_values("end").drop_duplicates("end")
        if len(q) < 5:
            continue
        q = q.reset_index(drop=True)
        ttm = []
        for i in range(3, len(q)):
            w = q.iloc[i - 3:i + 1]
            if (w.end.iloc[-1] - w.end.iloc[0]).days > 300:
                continue
            ttm.append((w.end.iloc[-1], w.val.sum(), w.filed.max()))
        T = pd.DataFrame(ttm, columns=["end", "ttm", "filed"])
        if T.empty:
            continue
        eq = g[g.concept == "StockholdersEquity"].sort_values("filed").drop_duplicates("end").set_index("end").val
        sh = g[g.concept == "EntityCommonStockSharesOutstanding"].sort_values("end").drop_duplicates("end").set_index("end").val
        T["equity"] = [eq[(eq.index <= e) & (eq.index > e - pd.Timedelta(days=100))].iloc[-1] if ((eq.index <= e) & (eq.index > e - pd.Timedelta(days=100))).any() else np.nan for e in T.end]
        T["shares"] = [sh[(sh.index <= f) & (sh.index > e - pd.Timedelta(days=200))].iloc[-1] if ((sh.index <= f) & (sh.index > e - pd.Timedelta(days=200))).any() else np.nan for e, f in zip(T.end, T.filed)]
        T.insert(0, "ticker", t)
        out.append(T)
    return pd.concat(out, ignore_index=True)


def screen(px, info, log=print):
    tickers = [t for t in px.columns if t != "SPY"]
    Q = quarterly(fetch(tickers, log))
    today = px.index[-1]
    pxf = px.ffill()
    hi52 = px.iloc[-252:].max()
    rows = []
    for t, g in Q.groupby("ticker"):
        g = g[g.filed <= today].sort_values("end")
        if len(g) < 5 or t not in px:
            continue
        cur = g.iloc[-1]
        prev = g[g.end <= cur.end - pd.Timedelta(days=330)]
        prev = prev.iloc[-1] if len(prev) else None
        price = pxf[t].iloc[-1]
        cap = price * cur.shares if np.isfinite(cur.shares) else np.nan
        pe = cap / cur.ttm if cur.ttm > 0 else np.nan
        pe = pe if pe >= 3 else np.nan          # a P/E under 3 is almost always a share-count error in the filing
        hist = []
        for r in g[g.end >= today - pd.Timedelta(days=3 * 365 + 30)].itertuples():
            d = max(r.filed, r.end)
            p = pxf[t].asof(d) if d >= pxf.index[0] else np.nan
            if r.ttm > 0 and np.isfinite(r.shares) and np.isfinite(p):
                v = p * r.shares / r.ttm
                if v >= 3:
                    hist.append(v)
        med = float(np.median(hist)) if len(hist) >= 4 else np.nan
        x = dict(ticker=t, name=info.name.get(t, ""), sector=rules.SECTOR_KO.get(info.sector.get(t, ""), ""),
                 roe=cur.ttm / cur.equity if cur.equity and cur.equity > 0 else np.nan,
                 growth=(cur.ttm / prev.ttm - 1) if prev is not None and prev.ttm > 0 else np.nan,
                 pe=pe, pe_med3y=med, rel_pe=pe / med if np.isfinite(pe) and np.isfinite(med) and med > 0 else np.nan,
                 off_high=price / hi52[t] - 1, r12=price / pxf[t].iloc[-253] - 1 if len(pxf) > 253 else np.nan,
                 ttm_end=str(cur.end.date()), filed=str(cur.filed.date()))
        ok = [x["roe"] >= COND["roe"], x["growth"] >= COND["growth"], x["rel_pe"] <= COND["rel_pe"], x["off_high"] <= COND["off_high"]]
        x["met"] = int(sum(bool(v) and v == v for v in ok))
        x["ok"] = [bool(v) for v in ok]
        rows.append(x)
    S = pd.DataFrame(rows)
    # within the same number of conditions met, rank by how far each sits beyond its thresholds
    S["depth"] = (S.roe.clip(-1, 1).fillna(0) + S.growth.clip(-1, 2).fillna(0) / 2 - S.rel_pe.clip(0, 3).fillna(1.5) / 2 - S.off_high.fillna(0))
    S = S.sort_values(["met", "depth"], ascending=False)
    site_export.dump("value_screen.json", dict(
        date=str(today.date()), made=dt.datetime.now().strftime("%Y-%m-%d %H:%M"), cond=COND, n=len(S),
        n_all=int((S.met == 4).sum()), n_three=int((S.met == 3).sum()),
        stocks=[[r.ticker, r.name, r.sector, r.met, r.ok, r.roe, r.growth, r.pe, r.pe_med3y, r.rel_pe, r.off_high, r.r12, r.filed]
                for r in S.head(120).itertuples()]))
    log(f"value screen: {len(S)} stocks, all 4 met: {(S.met == 4).sum()}, 3 met: {(S.met == 3).sum()}")
    return S
