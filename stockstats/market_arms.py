"""Market 'tools' for the AI agent: leverage, futures-style leverage, inverse, call options, protective puts, T-bills.

All are SIMULATED from public index data (Yahoo: SPY, QQQ, ^VIX, ^IRX), daily since 1993 (QQQ since 1999):
- SPY2X / SPY3X / QQQ3X : daily-reset leveraged funds (like SSO/UPRO/TQQQ): L x daily return - financing on (L-1) - 0.9%/yr
- FUT2X : futures-style 2x on SPY, leverage reset monthly (no daily reset), financing on the borrowed half; a fall that
          wipes the margin leaves 1% (margin call)
- INV1X : -1 x SPY daily, -0.9%/yr
- CALLY : 90% T-bills + 10% in 1-year SPY calls 5% out of the money, rolled yearly (a 'barbell')
- CALLQ : 95% T-bills + 5% in 3-month at-the-money SPY calls, rolled every 63 days
- PUTPROT : SPY + 3-month puts 10% out of the money, rolled every 63 days
- CASH : 3-month T-bill rate
Options are priced with Black-Scholes using VIX as the volatility (x0.9 for out-of-the-money calls, x1.25 for puts:
the usual skew). This is an approximation of real option prices, not market quotes.
"""
import math
import numpy as np, pandas as pd, requests

FEE_FUND = 0.009


def yahoo(sym, start=631152000):
    r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}",
                     params={"period1": start, "period2": 2000000000, "interval": "1d", "events": "div"},
                     headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
    j = r.json()["chart"]["result"][0]
    q = j["indicators"]
    adj = (q.get("adjclose") or [{}])[0].get("adjclose") or q["quote"][0]["close"]
    s = pd.Series(adj, index=pd.to_datetime(j["timestamp"], unit="s").normalize()).dropna()
    return s[~s.index.duplicated()]


def load():
    D = pd.DataFrame({k: yahoo(s) for k, s in (("SPY", "SPY"), ("QQQ", "QQQ"), ("VIX", "^VIX"), ("IRX", "^IRX"))})
    D = D[D.index >= "1993-02-01"].ffill()
    return D.dropna(subset=["SPY", "VIX", "IRX"])


def _ncdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bs(S, K, T, r, sig, call=True):
    if T <= 0:
        return max(S - K, 0) if call else max(K - S, 0)
    d1 = (math.log(S / K) + (r + sig * sig / 2) * T) / (sig * math.sqrt(T)); d2 = d1 - sig * math.sqrt(T)
    if call:
        return S * _ncdf(d1) - K * math.exp(-r * T) * _ncdf(d2)
    return K * math.exp(-r * T) * _ncdf(-d2) - S * _ncdf(-d1)


def arms(D):
    idx = D.index
    rf = (D.IRX / 100).clip(lower=0)
    rf_d = rf / 252
    rs = D.SPY.pct_change().fillna(0); rq = D.QQQ.pct_change().fillna(0)
    out = pd.DataFrame(index=idx)
    out["SPY"] = (1 + rs).cumprod()
    out["QQQ"] = (1 + rq).cumprod().where(D.QQQ.notna())
    out["CASH"] = (1 + rf_d).cumprod()
    for name, r, L in (("SPY2X", rs, 2), ("SPY3X", rs, 3), ("QQQ3X", rq, 3)):
        d = (L * r - (L - 1) * rf_d - FEE_FUND / 252).clip(lower=-0.99)
        nav = (1 + d).cumprod()
        out[name] = nav.where(D.QQQ.notna()) if name.startswith("QQQ") else nav
    out["INV1X"] = (1 + (-rs + rf_d * 0 - FEE_FUND / 252)).cumprod()
    # futures-style 2x, monthly reset
    S = D.SPY.values; n = len(idx)
    fut = np.ones(n); e0 = 1.0; s0 = S[0]; fin = 0.0
    for i in range(1, n):
        fin += 1.0 * e0 * rf_d.iloc[i]                       # financing on the borrowed half (1 x equity)
        eq = e0 * (1 + 2 * (S[i] / s0 - 1)) - fin
        if eq <= 0.01 * e0:
            eq = 0.01 * e0; e0 = eq; s0 = S[i]; fin = 0.0   # margin call: position closed
        fut[i] = eq
        if i % 21 == 0:
            e0 = eq; s0 = S[i]; fin = 0.0
    out["FUT2X"] = fut
    # option strategies (daily mark-to-model)
    V = D.VIX.values / 100; R = rf.values
    for name, share, mny, days, call, skew in (("CALLY", 0.10, 1.05, 252, True, 0.9), ("CALLQ", 0.05, 1.00, 63, True, 0.95),
                                              ("PUTPROT", None, 0.90, 63, False, 1.25)):
        nav = np.ones(n); held = None
        for i in range(n):
            if held is not None:
                K, T0, i0, qty, bills = held
                T = max(T0 - (i - i0) / 252, 0)
                opt = bs(S[i], K, T, R[i], max(V[i] * skew, 0.05), call)
                if name == "PUTPROT":
                    nav[i] = qty * (S[i] + opt) + bills
                else:
                    bills *= (1 + R[i] / 252)
                    nav[i] = qty * opt + bills
                    held = (K, T0, i0, qty, bills)
            if held is None or i - held[2] >= days:
                v = nav[i]; K = S[i] * mny; T0 = days / 252
                prem = bs(S[i], K, T0, R[i], max(V[i] * skew, 0.05), call) * 1.01   # 1% spread
                if name == "PUTPROT":
                    qty = v / (S[i] + prem); held = (K, T0, i, qty, 0.0)
                else:
                    qty = v * share / prem; held = (K, T0, i, qty, v * (1 - share))
        out[name] = nav
    return out


LEVER = {"SPY": 1, "QQQ": 1, "CASH": 0, "SPY2X": 2, "SPY3X": 3, "QQQ3X": 3, "INV1X": -1, "FUT2X": 2,
         "CALLY": 0.6, "CALLQ": 0.8, "PUTPROT": 0.8}
NAMES = {"SPY": "SPY", "QQQ": "QQQ", "CASH": "현금(단기국채)", "SPY2X": "S&P 2배 레버리지", "SPY3X": "S&P 3배 레버리지",
         "QQQ3X": "나스닥 3배 레버리지", "INV1X": "S&P 인버스(하락 베팅)", "FUT2X": "S&P 선물 2배",
         "CALLY": "1년 콜옵션 10% + 국채", "CALLQ": "3개월 콜옵션 5% + 국채", "PUTPROT": "SPY + 풋옵션 보험"}


def regime(D):
    S = D.SPY
    F = pd.DataFrame({
        "vix": D.VIX, "vix_rel": D.VIX / D.VIX.rolling(63).mean(), "dd": S / S.rolling(252, min_periods=60).max() - 1,
        "ma200": S / S.rolling(200, min_periods=100).mean() - 1, "r21": S / S.shift(21) - 1, "r63": S / S.shift(63) - 1,
        "rv21": np.log(S).diff().rolling(21).std() * np.sqrt(252), "irx": D.IRX, "irx_chg": D.IRX - D.IRX.shift(63)})
    F["vrp"] = F.vix / 100 - F.rv21                          # option 'insurance premium'
    return F
