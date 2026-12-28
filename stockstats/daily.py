"""Daily S&P 500 statistics run (GitHub Actions, after the US close).

1. universe + GICS sectors from Wikipedia's S&P 500 list
2. ~14 months of daily adjusted closes from Alpaca, news of the last days from Alpaca
3. snapshot per stock: returns, momentum score/rank and its change, distance from high, flags, news balance
4. events (big moves, fast crashes, new highs, momentum entries/exits, good/bad news) appended to the log;
   forward returns vs SPY filled in as days pass; statistics = 10-year seed + live log
5. Korean report (reports/latest.md, reports/daily/DATE.md), charts, data/latest_summary.json

Keys come from the environment (ALPACA_KEY_ID, ALPACA_SECRET_KEY) and are never printed.
Offline test: python -m stockstats.daily --offline prices.pkl news.jsonl
"""
import datetime as dt, io, json, os, re, sys, time
import numpy as np, pandas as pd, requests

from stockstats import rules

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = lambda *p: os.path.join(ROOT, *p)
UA = {"User-Agent": "PersonalResearch/1.0 (stock-stats)"}
CFG = json.load(open(D("config.json"), encoding="utf-8"))


def log(m):
    print(f"[{dt.datetime.utcnow():%H:%M:%S}] {m}", flush=True)


def alpaca_headers():
    return {"APCA-API-KEY-ID": os.environ["ALPACA_KEY_ID"], "APCA-API-SECRET-KEY": os.environ["ALPACA_SECRET_KEY"]}


# ---------------------------------------------------------------- universe
def sp500_list():
    url = "https://en.wikipedia.org/w/index.php?title=List_of_S%26P_500_companies&action=raw"
    try:
        txt = requests.get(url, headers=UA, timeout=60).text
        body = txt[txt.index('id="constituents"'):]
        body = body[:body.index("\n|}")]
        rows = []
        for r in body.split("\n|-")[1:]:
            cells = [c.strip()[2:].strip() for c in r.strip().split("\n") if c.strip().startswith("||")]
            if len(cells) < 4:
                continue
            m = re.search(r"\{\{\w*Symbol\|([A-Z.\-]+)", cells[0]) or re.search(r"([A-Z.\-]{1,6})", cells[0])
            name = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]", r"\1", cells[1])
            rows.append((m.group(1).replace(".", "-"), name, cells[2], cells[3]))
        df = pd.DataFrame(rows, columns=["ticker", "name", "sector", "sub_industry"]).drop_duplicates("ticker")
        if len(df) >= 480:
            df.to_csv(D("data", "sp500_list.csv"), index=False)
            return df
        log(f"Wikipedia list looked short ({len(df)}); using the saved list")
    except Exception as e:
        log(f"Wikipedia list failed ({e}); using the saved list")
    return pd.read_csv(D("data", "sp500_list.csv"))


# ---------------------------------------------------------------- prices
def load_prices(tickers, days=430):
    h = alpaca_headers()
    start = (dt.date.today() - dt.timedelta(days=int(days * 1.47))).isoformat() + "T00:00:00Z"
    end = (dt.datetime.utcnow() - dt.timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []
    for i in range(0, len(tickers), 50):
        params = {"symbols": ",".join(t.replace("-", ".") for t in tickers[i:i + 50]), "timeframe": "1Day",
                  "start": start, "end": end, "adjustment": "all", "feed": "sip", "limit": 10000}
        token = None
        while True:
            if token:
                params["page_token"] = token
            for _ in range(5):
                r = requests.get("https://data.alpaca.markets/v2/stocks/bars", headers=h, params=params, timeout=60)
                if r.status_code != 429:
                    break
                time.sleep(20)
            r.raise_for_status(); j = r.json()
            for sym, bars in (j.get("bars") or {}).items():
                rows += [(b["t"][:10], sym.replace(".", "-"), b["c"]) for b in bars]
            token = j.get("next_page_token"); time.sleep(0.3)
            if not token:
                break
    px = pd.DataFrame(rows, columns=["date", "ticker", "close"]).pivot_table(index="date", columns="ticker", values="close")
    px.index = pd.to_datetime(px.index)
    return px.sort_index()


def load_news(tickers, since):
    h = alpaca_headers(); out = []
    for i in range(0, len(tickers), 40):
        token = None
        while True:
            p = {"symbols": ",".join(t.replace("-", ".") for t in tickers[i:i + 40]), "start": since,
                 "limit": 50, "include_content": "false", "sort": "asc"}
            if token:
                p["page_token"] = token
            for _ in range(5):
                r = requests.get("https://data.alpaca.markets/v1beta1/news", headers=h, params=p, timeout=60)
                if r.status_code != 429:
                    break
                time.sleep(15)
            r.raise_for_status(); j = r.json()
            for x in j.get("news", []):
                out.append({"id": x["id"], "t": x["created_at"], "h": x.get("headline"), "s": (x.get("summary") or "")[:300],
                            "sym": [s.replace(".", "-") for s in x.get("symbols", [])]})
            token = j.get("next_page_token"); time.sleep(0.3)
            if not token:
                break
    return out


def store_news(items):
    """News text is kept encrypted in the vault (one file per month, news-YYYY-MM.jsonl), never in the public repo.
    Appends new articles (dedupe by id) and returns the stored rows of the last three months."""
    from stockstats import vault
    months = sorted({x["t"][:7] for x in items} | {dt.date.today().strftime("%Y-%m")})
    have = [n for n in vault.names() if n.startswith("news-")]
    want = sorted(set(have[-3:]) | {f"news-{m}.jsonl" for m in months})
    rows, total_new = [], 0
    for n in want:
        raw = vault.get(n); cur = [json.loads(l) for l in raw.decode().splitlines()] if raw else []
        seen = {x["id"] for x in cur}
        new = [x for x in items if x["t"][:7] == n[5:12] and x["id"] not in seen]
        if new:
            cur += new; total_new += len(new)
            vault.put(n, "\n".join(json.dumps(x, ensure_ascii=False) for x in cur).encode())
        rows += cur
    log(f"news: {len(items)} fetched, {total_new} new")
    return rows


def news_by_day(articles, idx, universe):
    """Stock x trading-day table of good/bad counts and categories (after 16:00 ET -> next trading day)."""
    rows = []
    for x in articles:
        syms = [s for s in x["sym"] if s in universe]
        if not (1 <= len(syms) <= 3):
            continue
        t = pd.Timestamp(x["t"]).tz_convert("America/New_York").tz_localize(None)
        g, b = rules.classify(((x.get("h") or "") + " . " + (x.get("s") or "")).lower())
        p = idx.searchsorted(t.normalize())
        if p < len(idx) and idx[p] == t.normalize() and t.hour >= 16:
            p += 1
        if p >= len(idx):
            continue
        for s in syms:
            rows.append(dict(ticker=s, date=idx[p], good=len(g) > 0, bad=len(b) > 0, cats="|".join(g + b),
                             headline=(x.get("h") or "")[:140]))
    return pd.DataFrame(rows, columns=["ticker", "date", "good", "bad", "cats", "headline"])


# ---------------------------------------------------------------- main
def main(offline=None):
    os.makedirs(D("reports", "daily"), exist_ok=True); os.makedirs(D("data", "snapshots"), exist_ok=True)
    U = sp500_list(); tickers = sorted(set(U.ticker))
    extra = sorted(set(CFG.get("extra", ["SPY", "QQQ", "BRK-B"])) - set(tickers))
    if offline:
        px = pd.read_pickle(offline[0]); px = px[[c for c in tickers + extra if c in px.columns]].iloc[-430:]
        articles = [json.loads(l) for l in open(offline[1], encoding="utf-8")]
        articles = [dict(x, sym=[s.replace(".", "-") for s in x["sym"]]) for x in articles]
    else:
        try:   # keep pricing stocks that are in the paper test even after they leave the index
            import glob as _g
            extra = sorted(set(extra) | set(pd.concat([pd.read_csv(f, usecols=["ticker"]) for f in sorted(_g.glob(D("data", "paper", "tranches-*.csv.gz")))[-3:]]).ticker) - set(tickers))
        except Exception:
            pass
        px = load_prices(tickers + extra, days=640)   # long enough to value the paper test since 2024-12
        from zoneinfo import ZoneInfo
        now_et = dt.datetime.now(ZoneInfo("America/New_York"))
        if px.index[-1].date() == now_et.date() and now_et.time() < dt.time(16, 20):
            px = px.iloc[:-1]        # today's session is still open: use only finished days (a manual run during the day)
            log("market still open: using closes up to " + str(px.index[-1].date()))
        since = (dt.date.today() - dt.timedelta(days=4)).isoformat() + "T00:00:00Z"
        articles = store_news(load_news(tickers, since))
    px = px.dropna(axis=1, how="all")
    d = px.index[-1]; log(f"prices through {d.date()} for {px.shape[1]} symbols")
    state_f = D("data", "state.json")
    state = json.load(open(state_f)) if os.path.exists(state_f) else {"last_date": None}
    new_day = state["last_date"] != str(d.date())
    spy = px["SPY"]; members = [c for c in tickers if c in px.columns]
    S = px[members]; mem = S.notna()
    score = rules.momentum_score(S, mem)
    rank = score.rank(axis=1, ascending=False)
    r = S.pct_change(fill_method=None)

    # ---------------- snapshot
    snap = pd.DataFrame(index=members)
    for k, n in (("r1d", 1), ("r5d", 5), ("r1m", 21), ("r3m", 63), ("r6m", 126)):
        snap[k] = S.iloc[-1] / S.iloc[-1 - n] - 1
    snap["r12m_skip1m"] = S.iloc[-22] / S.iloc[-253] - 1 if len(S) > 253 else np.nan
    snap["off_high"] = S.iloc[-1] / S.iloc[-252:].max() - 1
    snap["vol_1y"] = r.iloc[-252:].std() * np.sqrt(252)
    snap["above_200d"] = S.iloc[-1] > S.iloc[-200:].mean()
    snap["score"] = score.iloc[-1] * 100
    snap["rank"] = rank.iloc[-1]
    snap["rank_5d_ago"] = rank.iloc[-6]
    snap["rank_change_5d"] = snap.rank_5d_ago - snap["rank"]
    fc = rules.fast_crash(S).iloc[-20:].any(); ch = rules.chase(S).iloc[-1]
    snap["flag"] = np.where(fc, "제외: 5일 내 20% 폭락", np.where(ch, "추격 주의: 최근 급등", ""))
    info = U.set_index("ticker")
    snap["name"] = info.name.reindex(snap.index)
    snap["sector"] = info.sector.map(rules.SECTOR_KO).reindex(snap.index)
    snap["sub_industry"] = info.sub_industry.reindex(snap.index)
    N = news_by_day(articles, px.index, set(members))
    last30 = N[N.date > px.index[-22]] if len(N) else N
    agg = last30.groupby("ticker").agg(news_30d=("good", "size"), good_30d=("good", "sum"), bad_30d=("bad", "sum")) if len(N) else pd.DataFrame()
    snap = snap.join(agg).fillna({"news_30d": 0, "good_30d": 0, "bad_30d": 0})
    today_news = N[N.date == d] if len(N) else N
    snap["news_today"] = today_news.groupby("ticker").cats.apply(lambda s: ", ".join(sorted({c for x in s for c in x.split("|") if c}))).reindex(snap.index).fillna("")
    snap["news_count_today"] = today_news.groupby("ticker").size().reindex(snap.index).fillna(0).astype(int) if len(today_news) else 0
    snap["news_today"] = [c if c else (f"기사 {n}건(호재·악재 분류 안 됨)" if n else "뉴스 없음") for c, n in zip(snap.news_today, snap.news_count_today)]
    snap = snap.sort_values("rank")
    snap.round(5).to_csv(D("data", "snapshots", f"{d.date()}.csv.gz"), compression="gzip")

    # ---------------- events: price-based for the days not processed yet, news-based for the same days
    ev_f = D("data", "events_live.csv")
    live = pd.read_csv(ev_f, parse_dates=["date"]) if os.path.exists(ev_f) else pd.DataFrame(columns=["date", "ticker", "event", "value", "detail"])
    first_new = pd.Timestamp(state["last_date"]) + pd.Timedelta(days=1) if state["last_date"] else d
    pe = rules.price_events(S, mem, score); pe = pe[pe.date >= first_new]
    pe["detail"] = ""
    ne = []
    if len(N):
        for (t, day), g in N[N.date >= first_new].groupby(["ticker", "date"]):
            gd, bd = int(g.good.sum()), int(g.bad.sum())
            cats = ", ".join(sorted({c for x in g.cats for c in x.split("|") if c}))
            if gd > bd: ne.append(dict(date=day, ticker=t, event="news_good", value=gd - bd, detail=cats))
            elif bd > gd: ne.append(dict(date=day, ticker=t, event="news_bad", value=bd - gd, detail=cats))
    add = pd.concat([pe, pd.DataFrame(ne)], ignore_index=True)
    live = pd.concat([live, add], ignore_index=True).drop_duplicates(["date", "ticker", "event"])
    live = rules.forward_excess(px, spy, live.drop(columns=[c for c in live.columns if c.startswith("fwd")], errors="ignore"))
    old_f = D("data", "events_live_filled.csv")            # keep forward returns of events older than the price window
    if os.path.exists(old_f):
        prev = pd.read_csv(old_f, parse_dates=["date"]).set_index(["date", "ticker", "event"])
        cur = live.set_index(["date", "ticker", "event"])
        for h in ("fwd5", "fwd20", "fwd60"):
            cur[h] = cur[h].fillna(prev[h].reindex(cur.index))
        live = cur.reset_index()
    live.sort_values(["date", "event", "ticker"]).to_csv(ev_f, index=False)
    live.to_csv(old_f, index=False)
    log(f"events: {len(add)} new, {len(live)} live in total")

    # ---------------- statistics: seed (2016-2026) + live
    seed = pd.read_csv(D("data", "seed", "events_seed.csv.gz"), parse_dates=["date"])
    def stats(df):
        g = df.groupby("event")
        t = pd.DataFrame({"n": g.size(), "avg_20d": g.fwd20.mean(), "win_20d": g.fwd20.apply(lambda s: (s.dropna() > 0).mean()),
                          "avg_60d": g.fwd60.mean(), "win_60d": g.fwd60.apply(lambda s: (s.dropna() > 0).mean()),
                          "n_done_20d": g.fwd20.count()})
        return t
    st_seed = stats(seed); st_live = stats(live) if len(live) else st_seed.iloc[0:0]
    cat_rows = []
    for src, df in (("seed", seed), ("live", live)):
        nd = df[df.event.isin(["news_good", "news_bad"])].copy()
        nd["cat"] = nd.detail.fillna("").str.split(", ")
        nd = nd.explode("cat"); nd = nd[nd.cat != ""]
        for c, g in nd.groupby("cat"):
            cat_rows.append(dict(source=src, category=c, n=len(g), avg_20d=g.fwd20.mean(), win_20d=(g.fwd20.dropna() > 0).mean()))
    cats = pd.DataFrame(cat_rows)
    st_seed.to_csv(D("data", "stats_seed.csv")); st_live.to_csv(D("data", "stats_live.csv")); cats.to_csv(D("data", "stats_news_categories.csv"), index=False)

    # ---------------- what changed today
    movers = snap[(snap.r1d.abs() >= 0.05)].sort_values("r1d")
    entered = live[(live.date == d) & (live.event == "mom_enter")].ticker.tolist()
    exited = live[(live.date == d) & (live.event == "mom_exit")].ticker.tolist()
    risers = snap[snap["rank"] <= 100].sort_values("rank_change_5d", ascending=False).head(10)
    sec = snap.groupby("sector").agg(n=("r1d", "size"), r1d=("r1d", "median"), r1m=("r1m", "median"), r6m=("r6m", "median"),
                                     r12m=("r12m_skip1m", "median"), above_200d=("above_200d", "mean")).sort_values("r12m", ascending=False)
    breadth = (S.iloc[-1] > S.iloc[-50:].mean()).mean()
    spy_dd = spy.iloc[-1] / spy.iloc[-252:].max() - 1
    top50 = snap[snap["rank"] <= 50]
    alerts = [f"{t}: {x.flag}" for t, x in top50.iterrows() if str(x.flag).startswith("제외")]
    heads = {}
    if len(today_news):
        for t, g in today_news.groupby("ticker"):
            heads[t] = g.headline.drop_duplicates().head(3).tolist()

    # ---------------- charts
    charts = make_charts(px, spy, snap, sec, snap.head(5).index.tolist(), d)

    # ---------------- report
    pct = lambda v: "" if pd.isna(v) else f"{v:+.1%}"
    L = [f"# S&P 500 일일 통계 — {d.date()} (미국장 종가)", ""]
    if not new_day:
        L += ["> 새 거래일 데이터가 없어요(휴장이거나 이미 처리한 날). 숫자는 직전 거래일 기준이에요.", ""]
    L += ["## 시장", f"- SPY 하루 {pct(spy.iloc[-1] / spy.iloc[-2] - 1)}, 5일 {pct(spy.iloc[-1] / spy.iloc[-6] - 1)}, 52주 고점 대비 {pct(spy_dd)}",
          f"- 50일선 위 종목 비율 {breadth:.0%} (15% 아래면 '시장 전체 폭락' 신호)", ""]
    L += ["**모멘텀 상위 50 안의 폭락 표시:** " + ("; ".join(alerts) if alerts else "없음"), ""]
    L += ["> 내 보유 종목 점검은 홈페이지에서 봐요(보유 종목은 내 브라우저에만 저장).", ""]
    L += [f"## 오늘 ±5% 넘게 움직인 종목 ({len(movers)}개)", "| 종목 | 이름 | 업종 | 하루 | 모멘텀 순위 | 뉴스 사유(키워드) |", "|---|---|---|---|---|---|"]
    for t, x in movers.iterrows():
        L.append(f"| {t} | {x['name']} | {x.sector} | {pct(x.r1d)} | {int(x['rank']) if pd.notna(x['rank']) else ''} | {x.news_today} |")
    L += ["", "## 모멘텀 변화", f"- 상위 50위 진입: {', '.join(entered) or '없음'}", f"- 상위 50위 이탈: {', '.join(exited) or '없음'}",
          "- 5일간 순위가 가장 많이 오른 종목(상위 100위 안): " + ", ".join(f"{t}(+{int(v)})" for t, v in risers.rank_change_5d.dropna().items() if v > 0), ""]
    L += ["### 모멘텀 상위 15", "| 순위 | 종목 | 업종 | 6개월 | 12개월(최근1달 제외) | 고점 대비 | 표시 |", "|---|---|---|---|---|---|---|"]
    for t, x in snap.head(15).iterrows():
        L.append(f"| {int(x['rank'])} | {t} | {x.sector} | {pct(x.r6m)} | {pct(x.r12m_skip1m)} | {pct(x.off_high)} | {x.flag} |")
    L += ["", "## 업종 흐름 (중앙값)", "| 업종 | 하루 | 1개월 | 6개월 | 12개월 | 200일선 위 |", "|---|---|---|---|---|---|"]
    for s_, x in sec.iterrows():
        L.append(f"| {s_} | {pct(x.r1d)} | {pct(x.r1m)} | {pct(x.r6m)} | {pct(x.r12m)} | {x.above_200d:.0%} |")
    L += ["", "## 누적 통계: 이런 일이 생긴 뒤 20일·60일 동안 SPY 대비", "| 사건 | 10년 기록 건수 | 20일 평균 | 20일 이긴 비율 | 60일 평균 | 60일 이긴 비율 | 실시간 기록 건수(20일 지난 것) | 실시간 20일 평균 |", "|---|---|---|---|---|---|---|---|"]
    for e in rules.EVENT_KO:
        a = st_seed.loc[e] if e in st_seed.index else None; b = st_live.loc[e] if e in st_live.index else None
        if a is None and b is None:
            continue
        L.append(f"| {rules.EVENT_KO[e]} | {int(a.n) if a is not None else 0} | {pct(a.avg_20d) if a is not None else ''} | {'' if a is None else f'{a.win_20d:.0%}'} | {pct(a.avg_60d) if a is not None else ''} | {'' if a is None else f'{a.win_60d:.0%}'} | {int(b.n_done_20d) if b is not None else 0} | {pct(b.avg_20d) if b is not None else ''} |")
    L += ["", "10년 기록: 2016~2026 가격 사건, 뉴스 사건은 2026-04-29부터. 실시간 기록은 이 시스템이 매일 쌓는 것.", ""]
    L += ["## 차트"] + [f"![{c}](charts/{c}.png)" for c in charts]
    L += ["", "_과거 통계일 뿐이며 투자 권유가 아닙니다._"]
    md = "\n".join(L)
    open(D("reports", "latest.md"), "w", encoding="utf-8").write(md)
    open(D("reports", "daily", f"{d.date()}.md"), "w", encoding="utf-8").write(md.replace("](charts/", "](../charts/"))
    summary = dict(date=str(d.date()), new_trading_day=new_day, spy=dict(r1d=spy.iloc[-1] / spy.iloc[-2] - 1, r5d=spy.iloc[-1] / spy.iloc[-6] - 1, off_high=spy_dd),
                   breadth=breadth, alerts=alerts,
                   movers=[dict(ticker=t, name=x["name"], sector=x.sector, r1d=x.r1d, rank=x["rank"], news=x.news_today)
                           for t, x in movers.iterrows()],
                   momentum_entered=entered, momentum_exited=exited, top15=snap.head(15).index.tolist(),
                   sectors=sec.round(4).reset_index().to_dict("records"),
                   stats_seed=st_seed.round(4).reset_index().to_dict("records"), stats_live=st_live.round(4).reset_index().to_dict("records"))
    json.dump(summary, open(D("data", "latest_summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=float)
    state["last_date"] = str(d.date()); json.dump(state, open(state_f, "w"))
    from stockstats import site_export
    from stockstats import sim100
    sim100.build(S, spy, score, d)
    from stockstats import paper
    paper.build(px, snap, d)
    try:
        from stockstats import agent
        agent.build(px, log)
    except Exception as e:      # the agent is optional; never block the daily stats
        log(f"agent failed: {e}")
    site_export.write_daily(px, spy, snap, sec, live, st_seed, st_live, movers, heads, entered, exited, breadth, spy_dd, alerts, d, U)
    log("done")


def make_charts(px, spy, snap, sec, hold, d):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    for f in ("NanumGothic", "Noto Sans CJK KR", "Noto Sans KR"):
        if any(f in x.name for x in font_manager.fontManager.ttflist):
            plt.rcParams["font.family"] = f; break
    plt.rcParams["axes.unicode_minus"] = False
    os.makedirs(D("reports", "charts"), exist_ok=True); names = []
    # 1 top-5 momentum vs SPY, 3 months
    fig, ax = plt.subplots(figsize=(8, 4.2))
    w = px.iloc[-63:]
    for t in hold + ["SPY"]:
        if t in w:
            ax.plot(w.index, w[t] / w[t].iloc[0] * 100, lw=2.4 if t == "SPY" else 1.4, color="black" if t == "SPY" else None, label=t)
    ax.axhline(100, color="gray", lw=0.6); ax.set_title(f"모멘텀 상위 5 vs SPY, 최근 3개월 (시작=100) · {d.date()}"); ax.legend(ncol=6, fontsize=8)
    fig.tight_layout(); fig.savefig(D("reports", "charts", "top5.png"), dpi=110); plt.close(fig); names.append("top5")
    # 2 sector momentum
    fig, ax = plt.subplots(figsize=(8, 4.2))
    s = sec.sort_values("r12m")
    y = np.arange(len(s)); ax.barh(y - 0.2, s.r12m * 100, 0.4, label="12개월(최근1달 제외)"); ax.barh(y + 0.2, s.r6m * 100, 0.4, label="6개월")
    ax.set_yticks(y); ax.set_yticklabels(s.index); ax.axvline(0, color="gray", lw=0.6); ax.set_xlabel("%"); ax.legend(fontsize=8)
    ax.set_title("업종별 수익률 (종목 중앙값)"); fig.tight_layout(); fig.savefig(D("reports", "charts", "sectors.png"), dpi=110); plt.close(fig); names.append("sectors")
    # 3 SPY 1 year with drawdown
    fig, ax = plt.subplots(2, 1, figsize=(8, 4.6), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    sp = spy.iloc[-252:]; ax[0].plot(sp.index, sp, color="black"); ax[0].plot(sp.index, spy.rolling(200).mean().iloc[-252:], color="orange", lw=1, label="200일선")
    ax[0].legend(fontsize=8); ax[0].set_title("SPY 1년")
    ddn = sp / sp.cummax() - 1; ax[1].fill_between(sp.index, ddn * 100, 0, color="tab:red", alpha=0.4); ax[1].set_ylabel("고점 대비 %")
    fig.tight_layout(); fig.savefig(D("reports", "charts", "spy.png"), dpi=110); plt.close(fig); names.append("spy")
    return names


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--offline":
        main(offline=sys.argv[2:4])
    else:
        main()
