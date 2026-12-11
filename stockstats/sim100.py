"""Simulation: put 1,000 won a day into EACH of the momentum top 100 for 3 months (63 trading days).

- "past": the top 100 as ranked 63 trading days ago, bought every trading day since -> finished 3-month result.
- "live": cohorts that start on a real day and are followed forward. A new cohort starts automatically when the
  previous one finishes 3 months. Their ticker lists are kept in data/sim100_cohorts.json.
Prices in dollars; the won amount is converted at a fixed rate (currency moves left out on purpose).
"""
import json, os
import numpy as np, pandas as pd

from stockstats import daily, site_export

DAYS = 63
PER_DAY = 1000
TOP = 100


def top100(score, d, flags=None):
    s = score.loc[d].dropna().sort_values(ascending=False)
    return list(s.index[:TOP])


def run(px, spy, tickers, i0, n_days):
    """Buy PER_DAY of each ticker at each close from row i0 for n_days rows (or until the data ends)."""
    w = px[tickers].iloc[i0:i0 + n_days]; sw = spy.iloc[i0:i0 + n_days]
    shares = (PER_DAY / w).fillna(0).cumsum()          # missing price -> skip that day for that stock
    bought = (w.notna() * PER_DAY).cumsum()
    val = shares * w.ffill()
    total_inv = bought.sum(axis=1); total_val = val.sum(axis=1)
    spy_sh = (PER_DAY * len(tickers) / sw).cumsum(); spy_val = spy_sh * sw
    last = w.ffill().iloc[-1]
    per = pd.DataFrame({"invested": bought.iloc[-1], "value": val.iloc[-1]})
    per["ret"] = per.value / per.invested - 1
    per["price_chg"] = last / w.bfill().iloc[0] - 1
    return dict(
        start=str(w.index[0].date()), end=str(w.index[-1].date()), days=len(w), done=len(w) >= DAYS,
        invested=float(total_inv.iloc[-1]), value=float(total_val.iloc[-1]), ret=float(total_val.iloc[-1] / total_inv.iloc[-1] - 1),
        spy_value=float(spy_val.iloc[-1]), spy_ret=float(spy_val.iloc[-1] / total_inv.iloc[-1] - 1),
        win_share=float((per.ret > 0).mean()), beat_spy_share=float((per.ret > (spy_val.iloc[-1] / total_inv.iloc[-1] - 1)).mean()),
        line=[[str(x.date()), round(float(a)), round(float(b)), round(float(c))] for x, a, b, c in zip(w.index, total_inv, total_val, spy_val)],
        stocks=[[t, i + 1, round(float(r.invested)), round(float(r.value)), round(float(r.ret), 4), round(float(r.price_chg), 4)]
                for i, (t, r) in enumerate(per.loc[tickers].iterrows())])


def build(S, spy, score, d):
    idx = S.index
    i_past = len(idx) - DAYS
    past = run(S, spy, top100(score, idx[i_past]), i_past, DAYS)

    f = daily.D("data", "sim100_cohorts.json")
    C = json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {"cohorts": []}
    # start a new live cohort today if none is running
    def running(c):
        return c["start"] in idx and (len(idx) - idx.get_loc(pd.Timestamp(c["start"]))) < DAYS
    if not any(running(c) for c in C["cohorts"]):
        C["cohorts"].append({"start": str(d.date()), "tickers": top100(score, d)})
        json.dump(C, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    live = []
    for c in C["cohorts"][-6:]:
        t0 = pd.Timestamp(c["start"])
        if t0 not in idx:
            continue
        tk = [t for t in c["tickers"] if t in S.columns]
        live.append(run(S, spy, tk, idx.get_loc(t0), DAYS))
    site_export.dump("sim100.json", dict(per_day=PER_DAY, top=TOP, days=DAYS, past=past, live=live[::-1]))
