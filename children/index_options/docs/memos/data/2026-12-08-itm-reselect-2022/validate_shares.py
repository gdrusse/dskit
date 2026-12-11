"""Share check of the locked ITM rule (memo 2026-12-09-itm-final-rule-decision.md), written before the fits finished.
Per type: the share a minimising the year-equal-weighted mean log loss; then the smallest a whose loss is within one
standard error of the best, the error of the paired difference clustered by expiry week. a_put capped at 0.25.
usage: validate_shares.py DEV_PREDS SAVED_PREDS OUT_CSV
"""
import sys
import numpy as np, pandas as pd
from scipy.special import expit
te = pd.read_parquet(sys.argv[1]); old = pd.read_parquet(sys.argv[2])
key = ["symbol", "quote_date", "expiry", "type", "strike"]
m = te[te.year >= 2020].merge(old[key + ["lz_A", "lm"]], on=key, suffixes=("", "_old"))
print("reproduction: rows", (te.year >= 2020).sum(), len(old), len(m), "max |lz diff|", (m.lz_A - m.lz_A_old).abs().max(), "mean", (m.lz_A - m.lz_A_old).abs().mean())
y = te.itm.values.astype(float); put = te.type.astype(str).values == "put"; yr = te.year.values
wk = te.expiry_week.astype(str).values; lm = te.lm.values; f = te.lz_A.values - lm
def ll(lz): return y * np.logaddexp(0, -lz) + (1 - y) * np.logaddexp(0, lz)
base = ll(lm); rows = []
def mean_se(d, k, years):  # year-equal-weighted mean of d over rows k, clustered by expiry week
    mu, w = 0.0, np.zeros(len(d)); e = np.zeros(len(d))
    for Y in years:
        s = k & (yr == Y); w[s] = 1 / (len(years) * s.sum()); e[s] = d[s] - d[s].mean(); mu += d[s].mean() / len(years)
    g = pd.Series((w * e)[k]).groupby(wk[k]).sum(); G = len(g)
    return mu, np.sqrt(G / (G - 1) * (g ** 2).sum())
for label, years in (("2018-2022", (2018, 2019, 2020, 2021, 2022)), ("2020-2022", (2020, 2021, 2022))):
    for side, sm in (("call", ~put), ("put", put)):
        k = sm & np.isin(yr, years); grid = np.round(np.arange(0, 2.0001 if side == "call" else 1.0001, 0.05), 2)
        L = {a: ll(lm + a * f) for a in grid}; mu = {a: mean_se(L[a] - base, k, years)[0] for a in grid}
        best = min(grid, key=lambda a: mu[a])
        pick = next(a for a in grid if (lambda r: r[0] <= r[1])(mean_se(L[a] - L[best], k, years)))
        final = min(pick, 0.25) if side == "put" else pick
        lock = 1.0 if side == "call" else 0.2
        dl, sl = mean_se(L[lock] - L[best], k, years); d0, s0 = mean_se(L[lock] - base, k, years)
        rows.append(dict(years=label, side=side, best=best, loss_best=mu[best], smallest_within_1se=pick, rule_pick=final, locked=lock,
                         locked_minus_best=dl, se_lb=sl, locked_minus_market=d0, se_lm=s0))
        print(label, side, {Y: (int((k & (yr == Y)).sum()), min(grid, key=lambda a: L[a][k & (yr == Y)].mean()), round((L[lock] - base)[k & (yr == Y)].mean(), 5)) for Y in years})
    a = np.where(put, 0.2, 1.0); d = ll(lm + a * f) - base; k = np.isin(yr, years)
    print(label, "rule minus market, year-equal", mean_se(d, k, years), "by year", {Y: round(d[yr == Y].mean(), 5) for Y in years})
r = pd.DataFrame(rows); r.to_csv(sys.argv[3], index=False, float_format="%.6g"); print(r.to_string(index=False))
