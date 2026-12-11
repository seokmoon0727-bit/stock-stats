"""Shared rules: news categories, Korean sector names, momentum score, flags, event detection."""
import numpy as np
import pandas as pd

GOOD = {
    "실적 호조": r"\b(beats?|tops?|topped|exceeds?|surpass\w*)\b.{0,40}\b(estimates?|expectations|consensus|forecasts?)\b|record (revenue|quarter|sales|earnings)",
    "가이던스 상향": r"\b(raises?|raised|lifts?|boosts?|hikes?|increases?)\b.{0,30}\b(guidance|outlook|forecast)\b",
    "목표가·의견 상향": r"\bupgrades?\b|\bupgraded\b|\b(raises?|raised|boosts?|lifts?)\b.{0,25}\bprice target\b",
    "자사주·배당 확대": r"\b(buyback|repurchase)\b|\b(raises?|increases?|hikes?)\b.{0,20}\bdividend\b",
    "승인·수주": r"\bfda (approv|clear)\w*|\bapproval\b.{0,20}\b(fda|ema)\b|\b(wins?|awarded|secures?)\b.{0,30}\b(contract|order|deal)\b",
    "피인수": r"\b(to be acquired|agrees? to be (bought|acquired)|takeover (offer|bid) for|buyout offer)\b",
}
BAD = {
    "실적 부진": r"\b(miss(es|ed)?|falls? short|below)\b.{0,40}\b(estimates?|expectations|consensus|forecasts?)\b",
    "가이던스 하향": r"\b(cuts?|lowers?|lowered|slashes?|reduces?|trims?|withdraws?)\b.{0,30}\b(guidance|outlook|forecast)\b|\b(weak|soft|disappointing)\b.{0,15}\b(guidance|outlook)\b",
    "목표가·의견 하향": r"\bdowngrades?\b|\bdowngraded\b|\b(cuts?|lowers?|lowered|slashes?|trims?)\b.{0,25}\bprice target\b",
    "소송·조사": r"\b(lawsuit|sues|sued|class action|investigation|probe|subpoena|antitrust|indicted|fined?|penalty)\b",
    "리콜·허가 거절": r"\brecalls?\b|\bcomplete response letter\b|\bfda (rejects?|declines?)\b",
    "경영진 이탈·감원": r"\b(ceo|cfo|chief executive)\b.{0,30}\b(resigns?|steps? down|departs?|exit|ousted|fired)\b|\blayoffs?\b|\bjob cuts\b",
    "증자·희석": r"\b(stock|share|equity) offering\b|\bdilut\w*",
}
SECTOR_KO = {"Information Technology": "정보기술", "Health Care": "헬스케어", "Financials": "금융",
             "Consumer Discretionary": "경기소비재", "Consumer Staples": "필수소비재", "Energy": "에너지",
             "Industrials": "산업재", "Materials": "소재", "Utilities": "유틸리티", "Real Estate": "부동산",
             "Communication Services": "커뮤니케이션"}
EVENT_KO = {"big_up": "하루 +8% 이상 급등", "big_down": "하루 -8% 이상 급락", "fast_crash": "최근 고점에서 5일 안에 -20% 폭락",
            "new_high": "52주 신고가(60일 만에 처음)", "mom_enter": "모멘텀 상위 50위 진입", "mom_exit": "모멘텀 상위 50위 이탈",
            "news_good": "호재 뉴스 우세", "news_bad": "악재 뉴스 우세"}


def classify(text):
    """text: lower-case headline + summary -> (good categories, bad categories)"""
    import re
    g = [k for k, p in GOOD.items() if re.search(p, text)]
    b = [k for k, p in BAD.items() if re.search(p, text)]
    return g, b


def momentum_score(px, mem=None):
    """Average percentile of 6-, 9- and 12-month (skip last month) returns, among members."""
    parts = [px / px.shift(126) - 1, px / px.shift(189) - 1, px.shift(21) / px.shift(252) - 1]
    if mem is not None:
        parts = [p.where(mem) for p in parts]
    return pd.concat([p.rank(axis=1, pct=True) for p in parts]).groupby(level=0).mean()


def fast_crash(px):
    """True on days when the close is 20%+ below the 20-day high and that high was set within the last 5 trading
    days: a sudden fall from a recent peak. (2016-2026 S&P 500: beat SPY over the next 60 days only 40% of the
    time, median -3.8%; both halves of the period alike.)"""
    hi20 = px.rolling(20, min_periods=15).max()
    return ((px / hi20 - 1) <= -0.20) & (px.rolling(6, min_periods=6).max() >= hi20)


def chase(px):
    r = px.pct_change(fill_method=None)
    return (r.rolling(5, min_periods=1).max() >= 0.10) | ((px / px.shift(5) - 1) >= 0.15)


def price_events(px, mem, score):
    """Event table from prices: big_up/big_down, fast_crash (first in 20d), new_high (first in 60d),
    mom_enter/mom_exit (crossing rank 50). Returns DataFrame(date, ticker, event, value)."""
    r = px.pct_change(fill_method=None)
    out = []
    def add(mask, name, val):
        s = mask.where(mem, False).stack()
        s = s[s]
        if len(s):
            v = val.stack().reindex(s.index)
            out.append(pd.DataFrame({"date": s.index.get_level_values(0), "ticker": s.index.get_level_values(1),
                                     "event": name, "value": v.values}))
    add(r >= 0.08, "big_up", r)
    add(r <= -0.08, "big_down", r)
    fc = fast_crash(px)
    add(fc & ~fc.shift(1, fill_value=False).rolling(60, min_periods=1).max().astype(bool), "fast_crash", px / px.rolling(20, min_periods=15).max() - 1)
    hi = px >= px.rolling(252, min_periods=200).max()
    add(hi & ~hi.shift(1, fill_value=False).rolling(60, min_periods=1).max().astype(bool), "new_high", r)
    rank = score.rank(axis=1, ascending=False)
    top = rank <= 50
    add(top & ~top.shift(1, fill_value=False), "mom_enter", rank)
    add(~top & top.shift(1, fill_value=False) & rank.notna(), "mom_exit", rank)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["date", "ticker", "event", "value"])


def forward_excess(px, spy, events, horizons=(5, 20, 60)):
    """Add fwd{h}: return over the next h trading days minus SPY's, from the event day's close."""
    idx = px.index
    pos = idx.get_indexer(pd.to_datetime(events.date))
    col = {c: i for i, c in enumerate(px.columns)}
    X = px.values; S = spy.reindex(idx).values
    for h in horizons:
        vals = []
        for t, i in zip(events.ticker, pos):
            j = col.get(t)
            if j is None or i < 0 or i + h >= len(idx) or not (np.isfinite(X[i, j]) and np.isfinite(X[i + h, j])):
                vals.append(np.nan); continue
            vals.append(X[i + h, j] / X[i, j] - 1 - (S[i + h] / S[i] - 1))
        events[f"fwd{h}"] = vals
    return events
