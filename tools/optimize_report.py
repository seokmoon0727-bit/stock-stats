"""Re-run a few chosen strategies with drawdowns and lines for the web page (uses /tmp/opt_preds.pkl from optimize.py)."""
import json, sys, os
src = open(os.path.join(os.path.dirname(__file__), "optimize.py")).read()
head = src.split("idx = px.index\npick_days")[0]
sim = src.split("# ---------------- strategy simulation")[1].split("VA, VB, TA, TB")[0]
exec(head)
idx = px.index
PR = pd.read_pickle("/tmp/opt_preds.pkl")
exec(sim)
VA, VB, TA, TB = pd.Timestamp("2019-01-02"), pd.Timestamp("2024-12-31"), pd.Timestamp("2025-01-02"), idx[-1]
G = json.load(open("/tmp/opt_grid.json"))
CFG = {
    "current": ("지금 규칙 (모멘텀 상위 5, 3개월)", dict(mom=1), 5, 60),
    "best_valid": ("검증 기간 1등 (AI 20·60일 섞기, 상위 5, 1개월)", dict(p60=.5, p20=.5), 5, 20),
    "ai60": ("AI 60일 확률만 (상위 10, 1개월)", dict(p60=1), 10, 20),
    "mom_ai": ("모멘텀 + AI 60일 반반 (상위 5, 3개월)", dict(mom=1, p60=1), 5, 60),
    "reb": ("모멘텀 + V자 반등 가산 (상위 5, 3개월)", dict(mom=1, reb=.5), 5, 60),
    "value": ("모멘텀 + 저평가 (상위 5, 3개월)", dict(mom=1, val=.5), 5, 60),
}
out = {}
for key, (label, w, n, k) in CFG.items():
    w = {c: w.get(c, 0) for c in ("mom", "p60", "p20", "val", "reb")}
    out[key] = dict(label=label, n=n, k=k, w=w, valid=run(w, n, k, VA, VB), test=run(w, n, k, TA, TB))
    log(f"{key} {out[key]['valid']['irr']} {out[key]['test']['irr']}")
rows = []
for g in G["grid"]:
    rows.append([g["w"]["mom"], g["w"]["p60"], g["w"]["p20"], g["w"]["val"], g["w"]["reb"], g["n"], g["k"], g["valid"]["irr"], g["test"]["irr"]])
D = pd.DataFrame(rows, columns=["mom", "p60", "p20", "val", "reb", "n", "k", "v", "t"])
corr = float(D.v.corr(D.t))
top_q = D[D.v >= D.v.quantile(0.8)].t.mean(); bot_q = D[D.v <= D.v.quantile(0.2)].t.mean()
fam = []
for name, sel in (("모멘텀만", (D.mom > 0) & (D.p60 == 0) & (D.p20 == 0) & (D.val == 0) & (D.reb == 0)),
                  ("AI 확률만", (D.mom == 0) & ((D.p60 > 0) | (D.p20 > 0)) & (D.val == 0) & (D.reb == 0)),
                  ("모멘텀 + AI", (D.mom > 0) & ((D.p60 > 0) | (D.p20 > 0))),
                  ("저평가 포함", D.val > 0), ("V자 반등 포함", D.reb > 0)):
    fam.append(dict(name=name, n=int(sel.sum()), valid=round(float(D[sel].v.mean()), 4), test=round(float(D[sel].t.mean()), 4)))
spy_v = spy_run(VA, VB); spy_t = spy_run(TA, TB)
res = dict(made=str(pd.Timestamp.today().date()), valid=[str(VA.date()), str(VB.date())], test=[str(TA.date()), str(TB.date())],
           quality=G["quality"], spy=dict(valid=spy_v, test=spy_t), configs=out, families=fam, n_configs=len(D),
           corr=round(corr, 3), top20_test=round(float(top_q), 4), bottom20_test=round(float(bot_q), 4))
json.dump(res, open("site/data/optimize.json", "w"), ensure_ascii=False, separators=(",", ":"), default=float)
log("saved site/data/optimize.json")
