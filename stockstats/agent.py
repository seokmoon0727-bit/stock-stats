"""AI paper-trading agent: a VIRTUAL $1,000 arrives every US trading day; the agent decides where it goes and learns.

The agent does not pick stocks itself. It chooses how much to put in each "tool" (a strategy this system already runs):
  SPY, QQQ, momentum top 5 (3-month hold), AI 60-day top 10 (1-month hold), V-rebound top 5 (20-day hold), cash.
Learning: every day each tool is scored on its last 60 trading days (return / volatility, the same signals it would have
had then). Target weights = softmax of the scores, with a 5% floor per tool so it keeps exploring. New money follows the
target; every 21 trading days the whole account is re-balanced to the target (0.1% fee on what moves).
Signals come from data/paper (stored daily with only that day's information), so the whole history is replayable.
Writes public/data/agent.json. No real money, no orders.
"""
import numpy as np, pandas as pd

from stockstats import paper, site_export

DEPOSIT = 1000.0
FEE = 0.001
LOOK = 60
REBAL = 21
FLOOR = 0.05
TEMP = 0.5
ARMS = {
    "SPY": "SPY", "QQQ": "QQQ", "MOM5": "모멘텀 상위 5", "AI10": "AI 60일 상위 10", "REB5": "V자 반등 상위 5", "CASH": "현금",
}
HOLD = {"MOM5": 63, "AI10": 21, "REB5": 20}


def arm_navs(px, T):
    """Daily value of $1 in each tool, following its own picking and holding rules."""
    days = sorted(T.date.unique())
    idx = pd.DatetimeIndex(days)
    P = px.ffill().reindex(idx)
    R = P.pct_change(fill_method=None)
    sig = {d: g.set_index("ticker") for d, g in T[T.ticker != "SPY"].groupby("date")}
    nav = pd.DataFrame(1.0, index=idx, columns=list(ARMS))
    picks = {a: [] for a in HOLD}
    held = {a: [] for a in HOLD}
    since = {a: 10 ** 9 for a in HOLD}
    for i, d in enumerate(idx):
        if i == 0:
            pass
        else:
            prev = nav.iloc[i - 1]
            nav.iloc[i, nav.columns.get_loc("SPY")] = prev["SPY"] * (1 + np.nan_to_num(R["SPY"].iloc[i]))
            nav.iloc[i, nav.columns.get_loc("QQQ")] = prev["QQQ"] * (1 + np.nan_to_num(R["QQQ"].iloc[i])) if "QQQ" in R else prev["QQQ"]
            nav.iloc[i, nav.columns.get_loc("CASH")] = prev["CASH"]
            for a in HOLD:
                r = R.loc[d, held[a]].fillna(0).mean() if held[a] else 0.0
                nav.iloc[i, nav.columns.get_loc(a)] = prev[a] * (1 + r)
        s = sig.get(d)
        if s is None:
            continue
        ok = s[~s.flag.fillna("").astype(str).str.startswith("제외")]
        for a in HOLD:
            since[a] += 1
            if since[a] < HOLD[a]:
                continue
            if a == "MOM5":
                new = ok["rank"].dropna().sort_values().index[:5].tolist()
            elif a == "AI10":
                new = ok.p60.dropna().sort_values(ascending=False).index[:10].tolist()
            else:
                new = ok.reb_p.dropna().sort_values(ascending=False).index[:5].tolist()
            if not new:
                continue
            turnover = len(set(new) - set(held[a])) / max(len(new), 1)
            nav.iloc[i, nav.columns.get_loc(a)] *= 1 - 2 * FEE * turnover
            held[a] = new; since[a] = 0
            picks[a].append((d, new))
    return nav, held, picks


def target(nav, i):
    if i < 25:
        w = pd.Series(0.0, index=nav.columns); w["SPY"] = 0.6; w["QQQ"] = 0.2; w["MOM5"] = 0.2
        return w, None
    win = nav.iloc[max(0, i - LOOK):i + 1]
    r = win.pct_change().dropna()
    ret = win.iloc[-1] / win.iloc[0] - 1
    vol = r.std() * np.sqrt(252)
    score = (ret * 252 / len(r)) / vol.replace(0, np.nan)
    score["CASH"] = 0.0
    score = score.fillna(0).clip(-3, 3)
    e = np.exp(score / TEMP)
    w = e / e.sum()
    w = FLOOR + (1 - FLOOR * len(w)) * w
    return w, dict(ret=ret, score=score)


def build(px, log=print):
    T = paper.load()
    if T.empty:
        return
    nav, held, picks = arm_navs(px, T)
    idx = nav.index
    units = pd.Series(0.0, index=nav.columns)       # units of each tool's $1-NAV
    invested = 0.0; spy_units = 0.0
    line, wlog, decisions, trades = [], [], [], []
    prev_w = None
    for i, d in enumerate(idx):
        w, info = target(nav, i)
        price = nav.iloc[i]
        val = float((units * price).sum())
        if i > 0 and i % REBAL == 0 and val > 0:   # monthly re-balance to target
            cur = units * price / val
            move = float((cur - w).abs().sum() / 2 * val)
            val_after = val - 2 * FEE * move
            units = w * val_after / price
            trades.append(dict(date=str(d.date()), kind="재조정", amount=round(move, 2),
                               detail=", ".join(f"{ARMS[k]} {cur[k] * 100:.0f}→{w[k] * 100:.0f}%" for k in w.index if abs(cur[k] - w[k]) >= 0.03)))
        units += w * DEPOSIT * (1 - FEE) / price
        invested += DEPOSIT
        spy_units += DEPOSIT * (1 - FEE) / price["SPY"]
        val = float((units * price).sum())
        line.append([str(d.date()), invested, round(val, 2), round(float(spy_units * price["SPY"]), 2)])
        if i % 5 == 0 or i == len(idx) - 1:
            wlog.append([str(d.date())] + [round(float(w[k]), 3) for k in ARMS])
        if info is not None and prev_w is not None:
            ch = (w - prev_w)
            k_up, k_dn = ch.idxmax(), ch.idxmin()
            if abs(ch[k_up]) >= 0.02 or i == len(idx) - 1:
                best = info["ret"].drop("CASH").idxmax(); worst = info["ret"].drop("CASH").idxmin()
                decisions.append(dict(date=str(d.date()), text=(
                    f"최근 {LOOK}거래일 성적 1위 {ARMS[best]}({info['ret'][best] * 100:+.1f}%), 꼴찌 {ARMS[worst]}({info['ret'][worst] * 100:+.1f}%). "
                    f"{ARMS[k_up]} 비중 {prev_w[k_up] * 100:.0f}→{w[k_up] * 100:.0f}%, {ARMS[k_dn]} {prev_w[k_dn] * 100:.0f}→{w[k_dn] * 100:.0f}%. "
                    f"오늘 1,000달러 배분: " + ", ".join(f"{ARMS[k]} ${w[k] * DEPOSIT:.0f}" for k in w.sort_values(ascending=False).index[:3]) + ".")))
        prev_w = w
    price = nav.iloc[-1]
    value_by_arm = units * price
    # implied stock holdings today
    hold = {}
    for a, v in value_by_arm.items():
        if a in HOLD:
            for t in held[a]:
                hold.setdefault(t, {"value": 0.0, "arms": []})
                hold[t]["value"] += v / max(len(held[a]), 1); hold[t]["arms"].append(ARMS[a])
        elif a in ("SPY", "QQQ"):
            hold.setdefault(a, {"value": 0.0, "arms": [ARMS[a]]}); hold[a]["value"] += v
        else:
            hold.setdefault("현금", {"value": 0.0, "arms": ["현금"]}); hold["현금"]["value"] += v
    total = float(value_by_arm.sum())
    arm_stats = []
    for a in ARMS:
        s = nav[a]
        arm_stats.append(dict(arm=a, name=ARMS[a], total=round(float(s.iloc[-1] / s.iloc[0] - 1), 4),
                              r60=round(float(s.iloc[-1] / s.iloc[max(0, len(s) - LOOK - 1)] - 1), 4),
                              weight=round(float(prev_w[a]), 4), value=round(float(value_by_arm[a]), 2)))
    site_export.dump("agent.json", dict(
        start=str(idx[0].date()), live_start=paper.LIVE_START, last=str(idx[-1].date()), days=len(idx), deposit=DEPOSIT,
        invested=invested, value=total, spy_value=line[-1][3], arms=ARMS, weights=wlog, line=line[::1] if len(line) < 400 else line[::2] + [line[-1]],
        arm_stats=arm_stats, decisions=decisions[::-1][:40], trades=trades[::-1][:20],
        holdings=sorted([[t, round(h["value"], 2), round(h["value"] / total, 4), h["arms"]] for t, h in hold.items()], key=lambda x: -x[1]),
        picks={a: [[str(d.date()), p] for d, p in picks[a][-3:]] for a in picks}))
    log(f"agent: {len(idx)} days, invested ${invested:,.0f}, value ${total:,.0f}, SPY ${line[-1][3]:,.0f}")
