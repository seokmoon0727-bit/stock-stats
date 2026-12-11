"""Writes the JSON files the web app reads (public/data/*.json). They are deployed to GitHub Pages, not committed."""
import json, os
import numpy as np, pandas as pd

from stockstats import rules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "public", "data")


def _num(v, nd=4):
    if v is None or (isinstance(v, float) and not np.isfinite(v)) or pd.isna(v):
        return None
    return round(float(v), nd)


def _clean(v):
    """Make everything valid JSON: NaN/inf -> null, numpy -> plain numbers."""
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return float(v) if np.isfinite(v) else None
    if v is None or isinstance(v, str):
        return v
    try:
        return None if pd.isna(v) else str(v)
    except (TypeError, ValueError):
        return str(v)


def dump(name, obj):
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
        json.dump(_clean(obj), f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def write_daily(px, spy, snap, sec, live, st_seed, st_live, movers, heads, entered, exited, breadth, spy_dd, alerts, d, U):
    cols = ["name", "sector", "r1d", "r5d", "r1m", "r3m", "r6m", "r12m_skip1m", "off_high", "rank", "rank_change_5d",
            "score", "flag", "news_today", "good_30d", "bad_30d", "above_200d", "vol_1y"]
    stocks = []
    for t, x in snap.iterrows():
        stocks.append([t] + [(_num(x[c]) if isinstance(x[c], (int, float, np.number)) and not isinstance(x[c], (bool, np.bool_)) else
                              (bool(x[c]) if isinstance(x[c], (bool, np.bool_)) else (x[c] if pd.notna(x[c]) else ""))) for c in cols])
    ev = live[live.date >= px.index[-10]].sort_values("date", ascending=False)
    stat_rows = []
    for e, ko in rules.EVENT_KO.items():
        a = st_seed.loc[e] if e in st_seed.index else None
        b = st_live.loc[e] if e in st_live.index else None
        if a is None and b is None:
            continue
        stat_rows.append(dict(event=e, ko=ko, n=int(a.n) if a is not None else 0,
                              avg20=_num(a.avg_20d) if a is not None else None, win20=_num(a.win_20d) if a is not None else None,
                              avg60=_num(a.avg_60d) if a is not None else None, win60=_num(a.win_60d) if a is not None else None,
                              live_n=int(b.n_done_20d) if b is not None else 0, live_avg20=_num(b.avg_20d) if b is not None else None))
    dump("daily.json", dict(
        date=str(d.date()), spy=dict(r1d=spy.iloc[-1] / spy.iloc[-2] - 1, r5d=spy.iloc[-1] / spy.iloc[-6] - 1, off_high=spy_dd,
                                     close=spy.iloc[-1]),
        qqq_r1d=(px["QQQ"].iloc[-1] / px["QQQ"].iloc[-2] - 1) if "QQQ" in px else None,
        breadth=breadth, alerts=alerts, cols=["ticker"] + cols, stocks=stocks,
        sectors=[dict(sector=s, **{k: _num(v) for k, v in r.items()}) for s, r in sec.iterrows()],
        movers=[dict(ticker=t, name=x["name"], sector=x.sector, r1d=_num(x.r1d), rank=_num(x["rank"], 0), news=x.news_today) for t, x in movers.iterrows()],
        entered=entered, exited=exited,
        events=[dict(date=str(r.date.date()), ticker=r.ticker, event=r.event, ko=rules.EVENT_KO.get(r.event, r.event),
                     detail=r.detail if isinstance(r.detail, str) else "") for r in ev.head(150).itertuples()],
        stats=stat_rows))
    w = px.iloc[-260:]
    dump("closes.json", dict(dates=[str(x.date()) for x in w.index],
                             c={t: [None if pd.isna(v) else float(f"{v:.5g}") for v in w[t]] for t in w.columns}))
