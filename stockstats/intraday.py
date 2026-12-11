"""Every 15 minutes during US market hours (GitHub Actions).

1. 1-minute bars of today's session so far for every S&P 500 stock + SPY/QQQ (Alpaca SIP, 16 minutes delayed on the
   free plan). The whole day is fetched each time, so a missed run heals itself.
2. Raw bars go to the encrypted vault as raw-YYYY-MM-DD.parquet (deleted after the weekly training has turned them
   into daily features, see train.py).
3. public/data/live.json for the web app: change since yesterday's close per stock, SPY's line today, breadth,
   biggest movers, today's news counts and keyword categories (no article text).

Exit code 0 with "skip" when the market is closed.
"""
import datetime as dt, io, json, os, sys, time
from zoneinfo import ZoneInfo

import pandas as pd, requests

from stockstats import daily, rules, site_export, vault

ET = ZoneInfo("America/New_York")


def bars(symbols, start, end, timeframe="1Min"):
    h = daily.alpaca_headers(); rows = []
    for i in range(0, len(symbols), 100):
        p = {"symbols": ",".join(s.replace("-", ".") for s in symbols[i:i + 100]), "timeframe": timeframe,
             "start": start, "end": end, "adjustment": "raw", "feed": "sip", "limit": 10000}
        token = None
        while True:
            if token:
                p["page_token"] = token
            for _ in range(5):
                r = requests.get("https://data.alpaca.markets/v2/stocks/bars", headers=h, params=p, timeout=60)
                if r.status_code != 429:
                    break
                time.sleep(15)
            r.raise_for_status(); j = r.json()
            for sym, bs in (j.get("bars") or {}).items():
                s = sym.replace(".", "-")
                rows += [(s, b["t"], b["o"], b["h"], b["l"], b["c"], b["v"], b.get("vw")) for b in bs]
            token = j.get("next_page_token"); time.sleep(0.25)
            if not token:
                break
    df = pd.DataFrame(rows, columns=["ticker", "t", "o", "h", "l", "c", "v", "vw"])
    df["t"] = pd.to_datetime(df.t, utc=True)
    return df


def main(force=False):
    now = dt.datetime.now(ET)
    if os.environ.get("INTRADAY_DAY"):   # test / catch-up: a past session, as of 16:40 New York time
        now = dt.datetime.fromisoformat(os.environ["INTRADAY_DAY"] + "T16:40").replace(tzinfo=ET); force = True
    open_ = now.replace(hour=9, minute=30, second=0, microsecond=0)
    if not force and (now.weekday() >= 5 or now < open_ + dt.timedelta(minutes=16) or now > now.replace(hour=16, minute=50)):
        print("skip: outside market hours", now); return False
    U = daily.sp500_list(); syms = sorted(set(U.ticker) | {"SPY", "QQQ"})
    end = min(max(dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=16), now.astimezone(dt.timezone.utc)) if os.environ.get("INTRADAY_DAY") else dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=16), open_.replace(hour=16).astimezone(dt.timezone.utc))
    B = bars(syms, open_.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), end.strftime("%Y-%m-%dT%H:%M:%SZ"))
    if B.empty:
        print("skip: no bars today (holiday?)"); return False
    day = now.date().isoformat()
    buf = io.BytesIO(); B.to_parquet(buf, index=False, compression="zstd")
    vault.put(f"raw-{day}.parquet", buf.getvalue())
    print(f"raw bars: {len(B)} rows, {B.ticker.nunique()} symbols, {buf.tell() / 1e6:.1f} MB")

    # previous close per symbol
    D = bars(syms, (now - dt.timedelta(days=10)).strftime("%Y-%m-%dT00:00:00Z"), open_.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "1Day")
    prev = D.sort_values("t").groupby("ticker").c.last()
    last = B.sort_values("t").groupby("ticker").c.last()
    chg = (last / prev.reindex(last.index) - 1).dropna()
    spy = B[B.ticker == "SPY"].sort_values("t")
    members = [s for s in chg.index if s not in ("SPY", "QQQ")]
    info = U.set_index("ticker")

    # news today (counts and keyword categories only)
    since = open_.replace(hour=0, minute=0).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        arts = daily.load_news(sorted(set(U.ticker)), since)
    except Exception as e:
        print("news failed", e); arts = []
    ncount, ncats = {}, {}
    for x in arts:
        syms_ = [s.replace(".", "-") for s in x["sym"]]
        if not (1 <= len(syms_) <= 3):
            continue
        g, b = rules.classify(((x.get("h") or "") + " . " + (x.get("s") or "")).lower())
        for s in syms_:
            ncount[s] = ncount.get(s, 0) + 1
            ncats.setdefault(s, set()).update(g + b)
    mv = chg[members].sort_values()
    pick = list(mv.index[:10]) + list(mv.index[-10:][::-1])
    site_export.dump("live.json", dict(
        asof=end.astimezone(ET).strftime("%Y-%m-%d %H:%M ET"), day=day,
        spy=dict(chg=chg.get("SPY"), last=last.get("SPY"), prev=prev.get("SPY"),
                 line=[[t.astimezone(ET).strftime("%H:%M"), round(float(c), 2)] for t, c in zip(spy.t, spy.c)][::2]),
        qqq=chg.get("QQQ"), up_ratio=float((chg[members] > 0).mean()),
        chg={s: round(float(v), 4) for s, v in chg.items()},
        movers=[dict(ticker=s, name=info.name.get(s, ""), sector=rules.SECTOR_KO.get(info.sector.get(s, ""), ""),
                     chg=round(float(chg[s]), 4), news=ncount.get(s, 0), cats=sorted(ncats.get(s, set()))) for s in pick],
        news_count=len(arts)))
    return True


if __name__ == "__main__":
    ok = main(force="--force" in sys.argv)
    if os.environ.get("GITHUB_OUTPUT"):
        open(os.environ["GITHUB_OUTPUT"], "a").write(f"ran={'true' if ok else 'false'}\n")
