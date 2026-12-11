"""Two checks suggested by the literature, on 2018-2022 predictions only. Written before looking at their results.
1. Breakdown monitor (Rossi 2013): per quote quarter and type, apply the rule's correction only if the rule beat the
   market (mean log loss) on rows already expired at the quarter start; else use the market.
   M12: expired rows quoted in the trailing 365 days.  Mall: all expired rows.  No expired rows: apply the rule.
2. Years needed (Broadie, Chernov, Johannes 2009): n = (2 sd / mean)^2 years for the rule's mean gain to reach t = 2,
   with sd of one year's gain taken (a) between years and (b) from expiry weeks resampled 52 at a time.
usage: monitor_power.py DEV_PREDS OUT_CSV"""
import sys
import numpy as np, pandas as pd
t = pd.read_parquet(sys.argv[1], columns=["quote_date", "expiry", "type", "year", "itm", "expiry_week", "lm", "lz_A"])
y = t.itm.values.astype(float); put = (t.type.astype(str) == "put").values; yr = t.year.values; lm = t.lm.values
qd = pd.to_datetime(t.quote_date).values; ex = pd.to_datetime(t.expiry).values; q = pd.DatetimeIndex(qd).quarter.values
L = lambda z: y * np.logaddexp(0, -z) + (1 - y) * np.logaddexp(0, z); b = L(lm); A = np.where(put, .2, 1.0)
d = L(lm + A * (t.lz_A.values - lm)) - b; W = pd.factorize(t.expiry_week.astype(str).values)[0]
out = {"rule": d.copy(), "M12": d.copy(), "Mall": d.copy()}; off = []
for Y in range(2018, 2023):
    for Q in (1, 2, 3, 4):
        s = np.datetime64(f"{Y}-{3*Q-2:02d}-01"); cur = (yr == Y) & (q == Q)
        for side in (False, True):
            past = (ex < s) & (put == side)
            for n, k in (("M12", past & (qd >= s - np.timedelta64(365, "D"))), ("Mall", past)):
                if k.any() and d[k].mean() > 0: out[n][cur & (put == side)] = 0.0; off.append((n, Y, Q, "put" if side else "call"))
print("switched off:", off)
def ms(v, years, k=None):
    k = np.ones(len(v), bool) if k is None else k; w = np.zeros(len(v)); r = np.zeros(len(v)); mu = 0
    for Y in years: m = k & (yr == Y); w[m] = 1 / (len(years) * m.sum()); r[m] = v[m] - v[m].mean(); mu += v[m].mean() / len(years)
    g = np.bincount(W, w * r); G = len(np.unique(W[k & np.isin(yr, years)])); return mu, np.sqrt(G / (G - 1) * (g ** 2).sum())
rows = []
for n, v in out.items():
    qs = [v[(yr == Y) & (q == k)].mean() for Y in (2020, 2021, 2022) for k in (1, 2, 3, 4)]; m5, s5 = ms(v, range(2018, 2023)); m3, s3 = ms(v, (2020, 2021, 2022)); vr, sv = ms(v - d, (2020, 2021, 2022))
    rows.append({"method": n, **{Y: v[yr == Y].mean() for Y in range(2018, 2023)}, "m18_22": m5, "se5": s5, "m20_22": m3, "se3": s3, "vs_rule": vr, "se_vr": sv, "worstq": max(qs), "lost12": sum(x > 0 for x in qs)})
r = pd.DataFrame(rows); r.to_csv(sys.argv[2], index=False, float_format="%.6g"); print(r.to_string(index=False, float_format=lambda v: f"{v:+.4f}"))
rng = np.random.default_rng(0)
for lab, k in (("all", np.ones(len(d), bool)), ("calls", ~put), ("puts", put)):
    for years in ((2018, 2019, 2020, 2021, 2022), (2020, 2021, 2022)):
        m = k & np.isin(yr, years); ym = np.array([d[k & (yr == Y)].mean() for Y in years]); mu = ym.mean(); sdy = ym.std(ddof=1)
        g = pd.DataFrame({"s": d[m], "w": W[m]}).groupby("w").s.agg(["sum", "size"]).values
        bs = [(lambda i: g[i, 0].sum() / g[i, 1].sum())(rng.integers(0, len(g), 52)) for _ in range(4000)]; sdw = np.std(bs)
        print(f"{lab:5s} {years[0]}-{years[-1]} mean {mu:+.4f} sd between years {sdy:.4f} -> {(2*sdy/mu)**2:6.1f} years; sd from 52 weeks {sdw:.4f} -> {(2*sdw/mu)**2:6.1f} years; weeks {len(g)}")
