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


# ---------------------------------------------------------------- learner (v2: market tools + regime model)
CAPS = {"each": 0.40, "options": 0.20, "INV1X": 0.20, "gross": 2.0}
OPTION_ARMS = ("CALLY", "CALLQ")


def predict_market(A, F, refit=63, min_years=3):
    """Walk-forward ridge regression: market regime today -> each tool's next-21-day return. Refit every quarter on
    everything known so far (labels that ended before the refit day). Returns daily annualised predicted return."""
    from sklearn.linear_model import Ridge
    y = np.log(A.shift(-21) / A)
    X = F.replace([np.inf, -np.inf], np.nan)
    pred = pd.DataFrame(np.nan, index=A.index, columns=A.columns)
    idx = A.index
    start = idx[0] + pd.DateOffset(years=min_years)
    models = {}
    for i in range(len(idx)):
        d = idx[i]
        if d < start:
            continue
        if not models or i % refit == 0:
            train_end = idx[max(0, i - 22)]
            models = {}
            for c in A.columns:
                m = X.loc[:train_end].join(y[c].loc[:train_end].rename("y")).dropna()
                if len(m) < 500:
                    continue
                mu, sd = m.drop(columns="y").mean(), m.drop(columns="y").std().replace(0, 1)
                models[c] = (Ridge(alpha=50.0).fit((m.drop(columns="y") - mu) / sd, m.y), mu, sd)
        x = X.loc[[d]]
        if x.isna().any(axis=None):
            continue
        for c, (mdl, mu, sd) in models.items():
            pred.iat[i, pred.columns.get_loc(c)] = float(mdl.predict((x - mu) / sd)[0]) * 252 / 21
    return pred


def weights_from_scores(score, lever):
    score = score.dropna().clip(-3, 3)
    e = np.exp(score / TEMP); w = e / e.sum()
    w = 0.01 + (1 - 0.01 * len(w)) * w
    for _ in range(20):
        w = w.clip(upper=CAPS["each"])
        o = [k for k in OPTION_ARMS if k in w]
        if o and w[o].sum() > CAPS["options"]:
            w[o] *= CAPS["options"] / w[o].sum()
        if "INV1X" in w:
            w["INV1X"] = min(w["INV1X"], CAPS["INV1X"])
        gross = sum(abs(lever.get(k, 1)) * v for k, v in w.items())
        if gross > CAPS["gross"]:
            lev = [k for k in w.index if abs(lever.get(k, 1)) > 1]
            w[lev] *= max(0.0, 1 - (gross - CAPS["gross"]) / max(sum(abs(lever[k]) * w[k] for k in lev), 1e-9))
        w = w / w.sum() if "CASH" not in w else w
        if "CASH" in w:
            w["CASH"] += 1 - w.sum()
        if abs(w.sum() - 1) < 1e-9 and w.max() <= CAPS["each"] + 1e-9:
            break
    return w / w.sum()


def run(nav, pred, start, lever, names, decide=True):
    """Daily $1,000 into the tools; every 21 trading days re-balance to the learner's target."""
    nav = nav[nav.index >= start]
    vol = nav.pct_change().rolling(63, min_periods=40).std() * np.sqrt(252)
    trail = (nav / nav.shift(60)) ** (252 / 60) - 1
    units = pd.Series(0.0, index=nav.columns); invested = 0.0; spy_u = 0.0
    line, wlog, decisions, trades = [], [], [], []
    prev_w = None; w = None
    for i, d in enumerate(nav.index):
        price = nav.loc[d]
        avail = price.dropna().index
        if w is None or i % REBAL == 0:
            sc = pd.Series(index=avail, dtype=float)
            for c in avail:
                p = pred.loc[d, c] if (pred is not None and c in pred.columns and d in pred.index) else np.nan
                base = p if np.isfinite(p) else trail.loc[d, c]
                sc[c] = base / max(vol.loc[d, c] if np.isfinite(vol.loc[d, c]) else 0.2, 0.05)
            if "CASH" in sc:
                sc["CASH"] = 0.0
            if sc.isna().all():
                sc[:] = 0.0
            w_new = weights_from_scores(sc.fillna(0), lever)
            val = float((units[avail] * price[avail]).sum())
            if val > 0 and w is not None:
                cur = (units[avail] * price[avail]) / val
                move = float((cur.reindex(w_new.index).fillna(0) - w_new).abs().sum() / 2 * val)
                units[:] = 0.0
                units[w_new.index] = w_new * (val - 2 * FEE * move) / price[w_new.index]
                trades.append(dict(date=str(d.date()), amount=round(move, 2)))
            prev_w, w = w, w_new
            if decide and prev_w is not None:
                ch = (w - prev_w.reindex(w.index).fillna(0))
                up = ch.sort_values(ascending=False).index[:2]; dn = ch.sort_values().index[:2]
                decisions.append(dict(date=str(d.date()), text=(
                    "늘림: " + ", ".join(f"{names[k]} {prev_w.get(k, 0) * 100:.0f}→{w[k] * 100:.0f}%" for k in up if ch[k] > 0.005) +
                    " · 줄임: " + ", ".join(f"{names[k]} {prev_w.get(k, 0) * 100:.0f}→{w[k] * 100:.0f}%" for k in dn if ch[k] < -0.005) +
                    f" · 그날 시장: VIX {regime_now.get(d, {}).get('vix', float('nan')):.0f}, 고점 대비 {regime_now.get(d, {}).get('dd', float('nan')) * 100:.0f}%")))
        units[w.index] += w * DEPOSIT * (1 - FEE) / price[w.index]
        invested += DEPOSIT; spy_u += DEPOSIT * (1 - FEE) / price["SPY"]
        val = float((units[avail] * price[avail]).sum())
        line.append([str(d.date()), invested, round(val, 2), round(float(spy_u * price["SPY"]), 2)])
        if i % 5 == 0 or i == len(nav) - 1:
            wlog.append([str(d.date())] + [round(float(w.get(k, 0)), 3) for k in nav.columns])
    vals = np.array([x[2] for x in line])
    return dict(line=line, weights=wlog, decisions=decisions[::-1], trades=trades[::-1], units=units, w=w,
                value=line[-1][2], spy_value=line[-1][3], invested=invested,
                mdd=float((vals / np.maximum.accumulate(vals) - 1)[len(vals) // 20:].min()))


regime_now = {}


def build(px, log=print):
    from stockstats import market_arms as M
    T = paper.load()
    D = M.load()
    A = M.arms(D)
    F = M.regime(D)
    global regime_now
    regime_now = {d: {"vix": r.vix, "dd": r.dd} for d, r in F.iterrows()}
    try:
        from stockstats import knowledge
        knowledge.build(A, F, M.NAMES)
    except Exception as e:
        log(f"knowledge failed: {e}")
    pred = predict_market(A, F)
    lever = dict(M.LEVER); names = dict(M.NAMES)
    # long run: market tools only, 1997 -> today
    L = run(A, pred, pd.Timestamp("1997-01-02"), lever, names, decide=False)
    # recent run: market tools + the system's stock strategies (signals stored since 2024-12)
    snav, held, picks = arm_navs(px, T)
    snav = snav[["MOM5", "AI10", "REB5"]]
    comb = A.join(snav, how="inner")
    for k in ("MOM5", "AI10", "REB5"):
        lever[k] = 1; names[k] = ARMS[k]
    Rr = run(comb, pred.reindex(comb.index), comb.index[0], lever, names)
    price = comb.iloc[-1]; vba = Rr["units"] * price; total = float(vba.sum())
    hold = {}
    for a, v in vba.items():
        if v <= 0.5:
            continue
        if a in HOLD:
            for t in held[a]:
                hold.setdefault(t, {"value": 0.0, "arms": []}); hold[t]["value"] += v / max(len(held[a]), 1); hold[t]["arms"].append(names[a])
        else:
            hold.setdefault(names[a], {"value": 0.0, "arms": [names[a]]}); hold[names[a]]["value"] += v
    def stat(s):
        s = s.dropna(); yrs = (s.index[-1] - s.index[0]).days / 365.25
        return round(float((s.iloc[-1] / s.iloc[0]) ** (1 / yrs) - 1), 4), round(float((s / s.cummax() - 1).min()), 4)
    long_tbl = []
    for c in A.columns:
        cg, md = stat(A[c][A.index >= "1997-01-02"]); long_tbl.append(dict(arm=c, name=names[c], cagr=cg, mdd=md, lever=lever[c]))
    arm_stats = []
    for c in comb.columns:
        s = comb[c]
        arm_stats.append(dict(arm=c, name=names[c], total=round(float(s.iloc[-1] / s.iloc[0] - 1), 4),
                              r60=round(float(s.iloc[-1] / s.iloc[max(0, len(s) - 61)] - 1), 4),
                              weight=round(float(Rr["w"].get(c, 0)), 4), value=round(float(vba.get(c, 0)), 2),
                              pred=round(float(pred[c].iloc[-1]), 4) if c in pred and np.isfinite(pred[c].iloc[-1]) else None))
    Lm = L["line"]; Lmonth = [x for i, x in enumerate(Lm) if i % 21 == 0] + [Lm[-1]]
    reg = F.iloc[-1]
    site_export.dump("agent.json", dict(
        version=2, start=str(comb.index[0].date()), live_start=paper.LIVE_START, last=str(comb.index[-1].date()), days=len(comb),
        deposit=DEPOSIT, invested=Rr["invested"], value=total, spy_value=Rr["spy_value"], mdd=Rr["mdd"],
        arms=names, arm_order=list(comb.columns), weights=Rr["weights"], line=Rr["line"], arm_stats=arm_stats,
        decisions=Rr["decisions"][:40], holdings=sorted([[t, round(h["value"], 2), round(h["value"] / total, 4), h["arms"]] for t, h in hold.items()], key=lambda x: -x[1]),
        regime=dict(vix=reg.vix, dd=reg.dd, ma200=reg.ma200, rv21=reg.rv21, vrp=reg.vrp, irx=reg.irx),
        caps=CAPS, long=dict(start="1997-01-02", invested=L["invested"], value=L["value"], spy_value=L["spy_value"], mdd=L["mdd"],
                             line=Lmonth, weights=[w for i, w in enumerate(L["weights"]) if i % 4 == 0], order=list(A.columns), table=long_tbl)))
    log(f"agent v2: recent ${Rr['invested']:,.0f} -> ${total:,.0f} (SPY ${Rr['spy_value']:,.0f}); "
        f"since 1997 ${L['invested']:,.0f} -> ${L['value']:,.0f} (SPY ${L['spy_value']:,.0f}, MDD {L['mdd']:.0%})")
