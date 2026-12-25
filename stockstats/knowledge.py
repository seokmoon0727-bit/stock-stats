"""'Which tool works in which situation' — knowledge learned from 1993 to today, checked on years it did not learn from.

Situations are built from three things anyone can see: trend (S&P above / below its 200-day average), fear (VIX level)
and how far the S&P is below its 52-week high. For each situation we measure what every tool did over the next
1 and 3 months. Rules are learned on 1993-2009 and checked on 2010-today: a rule only counts as knowledge if it held
in both periods. A small decision tree also writes the rules in words. Writes public/data/knowledge.json.
"""
import numpy as np, pandas as pd
from sklearn.tree import DecisionTreeRegressor

from stockstats import site_export

SPLIT = pd.Timestamp("2010-01-01")
TOOLS = ["SPY", "QQQ", "CASH", "SPY2X", "SPY3X", "QQQ3X", "INV1X", "FUT2X", "CALLY", "CALLQ", "PUTPROT"]


def situation(F):
    trend = np.where(F.ma200 >= 0, "상승 추세", "하락 추세")
    fear = pd.cut(F.vix, [0, 15, 20, 30, 200], labels=["VIX 15 미만(안심)", "VIX 15~20(보통)", "VIX 20~30(불안)", "VIX 30 이상(공포)"]).astype(str)
    dd = pd.cut(F.dd, [-1, -0.2, -0.1, -0.05, 0.01], labels=["고점 −20% 아래", "고점 −10~−20%", "고점 −5~−10%", "고점 근처(−5% 이내)"]).astype(str)
    return pd.DataFrame({"trend": trend, "fear": fear, "dd": dd}, index=F.index)


def build(A, F, names):
    tools = [t for t in TOOLS if t in A.columns]
    fwd21 = A[tools].shift(-21) / A[tools] - 1
    fwd63 = A[tools].shift(-63) / A[tools] - 1
    S = situation(F)
    S["key"] = S.trend + " · " + S.fear + " · " + S.dd
    rows = []
    for key, g in S.groupby("key"):
        ix = g.index
        a, b = ix[ix < SPLIT], ix[ix >= SPLIT]
        r = {}
        for per, sel in (("all", ix), ("early", a), ("late", b)):
            f3 = fwd63.loc[sel].dropna(how="all")
            r[per] = dict(n=int(len(f3)), avg=f3.mean().round(4).to_dict(), win=(f3 > 0).mean().round(3).to_dict(),
                          worst=f3.quantile(0.1).round(4).to_dict())
        if r["all"]["n"] < 60:
            continue
        # best tool by average 3-month return minus a penalty for the bad tail (so 3x leverage does not always win)
        def pick(stats):
            if stats["n"] < 30:
                return None
            sc = {t: stats["avg"].get(t, np.nan) + 0.5 * stats["worst"].get(t, np.nan) for t in tools}
            sc = {k: v for k, v in sc.items() if v == v}
            return max(sc, key=sc.get) if sc else None
        be, bl = pick(r["early"]), pick(r["late"])
        rows.append(dict(key=key, trend=g.trend.iloc[0], fear=g.fear.iloc[0], dd=g.dd.iloc[0], days=int(len(ix)),
                         share=round(len(ix) / len(S), 4), best_all=pick(r["all"]), best_early=be, best_late=bl,
                         stable=bool(be is not None and be == bl), spy3=r["all"]["avg"].get("SPY"), spy_win=r["all"]["win"].get("SPY"),
                         spy_worst=r["all"]["worst"].get("SPY"), tools={t: [r["all"]["avg"].get(t), r["all"]["win"].get(t), r["all"]["worst"].get(t)] for t in tools}))
    rows.sort(key=lambda x: -x["days"])
    # out-of-sample check of the whole rule book: in 2010+, hold each situation's 1993-2009 best tool for the next 21 days
    rule = {x["key"]: x["best_early"] for x in rows if x["best_early"]}
    late = S[S.index >= SPLIT]
    sim = []
    for i in range(0, len(late) - 21, 21):
        d = late.index[i]; t = rule.get(late.key.iloc[i], "SPY")
        sim.append((d, t, fwd21.loc[d, t] if t in fwd21 else np.nan, fwd21.loc[d, "SPY"]))
    Sm = pd.DataFrame(sim, columns=["date", "tool", "r", "spy"]).dropna()
    eq = (1 + Sm.r).cumprod(); eq_spy = (1 + Sm.spy).cumprod()
    yrs = (Sm.date.iloc[-1] - Sm.date.iloc[0]).days / 365.25
    oos = dict(start=str(Sm.date.iloc[0].date()), cagr=round(float(eq.iloc[-1] ** (1 / yrs) - 1), 4), spy_cagr=round(float(eq_spy.iloc[-1] ** (1 / yrs) - 1), 4),
               mdd=round(float((eq / eq.cummax() - 1).min()), 4), spy_mdd=round(float((eq_spy / eq_spy.cummax() - 1).min()), 4),
               tool_share={k: round(v, 3) for k, v in Sm.tool.value_counts(normalize=True).items()})
    # rules in words: a shallow tree on 'leverage (FUT2X) minus SPY over 3 months' and 'puts minus SPY'
    X = F[["vix", "dd", "ma200", "r63", "rv21"]].replace([np.inf, -np.inf], np.nan)
    trees = {}
    for name, ycol in (("lever", fwd63["FUT2X"] - fwd63["SPY"]), ("hedge", fwd63["PUTPROT"] - fwd63["SPY"]), ("cash", fwd63["CASH"] - fwd63["SPY"])):
        m = X.join(ycol.rename("y")).dropna()
        tr = m[m.index < SPLIT]; te = m[m.index >= SPLIT]
        t = DecisionTreeRegressor(max_depth=2, min_samples_leaf=250, random_state=0).fit(tr.drop(columns="y"), tr.y)
        leaves = []
        lab = {"vix": "VIX", "dd": "고점 대비", "ma200": "200일선 대비", "r63": "최근 3개월", "rv21": "실제 변동성"}
        tt = t.tree_
        def walk(node, conds):
            if tt.children_left[node] == -1:
                mask_tr = np.ones(len(tr), bool); mask_te = np.ones(len(te), bool)
                for f, thr, le in conds:
                    mask_tr &= (tr[f] <= thr).values if le else (tr[f] > thr).values
                    mask_te &= (te[f] <= thr).values if le else (te[f] > thr).values
                def fmt(f, thr, le):
                    v = f"{thr:.0f}" if f == "vix" else f"{thr * 100:+.0f}%"
                    return f"{lab[f]} {'≤' if le else '>'} {v}"
                leaves.append(dict(rule=" 그리고 ".join(fmt(*c) for c in conds) or "항상",
                                   early=round(float(tr.y[mask_tr].mean()), 4), early_n=int(mask_tr.sum()),
                                   late=round(float(te.y[mask_te].mean()), 4) if mask_te.sum() else None, late_n=int(mask_te.sum())))
                return
            f = X.columns[tt.feature[node]]; thr = tt.threshold[node]
            walk(tt.children_left[node], conds + [(f, thr, True)]); walk(tt.children_right[node], conds + [(f, thr, False)])
        walk(0, [])
        trees[name] = leaves
    now = S.iloc[-1]
    cur = next((x for x in rows if x["key"] == now.key), None)
    site_export.dump("knowledge.json", dict(
        date=str(F.index[-1].date()), split=str(SPLIT.date()), names={t: names[t] for t in tools}, tools=tools,
        situations=rows, oos=oos, trees=trees,
        now=dict(key=now.key, trend=now.trend, fear=now.fear, dd=now.dd, vix=float(F.vix.iloc[-1]), ddv=float(F.dd.iloc[-1]),
                 ma200=float(F.ma200.iloc[-1]), match=cur["key"] if cur else None)))
    return rows, oos, trees
