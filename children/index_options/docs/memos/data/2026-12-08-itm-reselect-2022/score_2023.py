"""One score of 2023 for the locked ITM rule (owner left the choice to Claude 2026-12-10: keep a_call 1.0, a_put 0.2).
Written before the 2023 fit. Log loss of the rule against the market and against the recalibrated market: logit p =
b0 + b1 * logit p_mkt, calls and puts separate, fitted on the flagged 2020-2022 rows. Errors clustered by expiry week.
usage: score_2023.py DEV_PREDS PREDS_2023 OUT_CSV
"""
import sys
import numpy as np, pandas as pd
from scipy.optimize import minimize
from scipy.special import expit
dev, te = pd.read_parquet(sys.argv[1]), pd.read_parquet(sys.argv[2])
assert te.quote_date.min() >= "2023-01-01" and te.quote_date.max() < "2024-01-01" and te.expiry.max() < "2024-01-01"
loss = lambda z, y: y * np.logaddexp(0, -z) + (1 - y) * np.logaddexp(0, z)
y = te.itm.values.astype(float); put = te.type.astype(str).values == "put"; lm = te.lm.values
wk = te.expiry_week.astype(str).values; q = pd.to_datetime(te.quote_date).dt.quarter.values
rc = np.empty(len(te)); dev = dev[dev.year >= 2020]
for side in (False, True):
    d = dev[(dev.type.astype(str) == "put").values == side]; x, t = d.lm.values, d.itm.values.astype(float)
    b = minimize(lambda b: loss(b[0] + b[1] * x, t).mean(), [0.0, 1.0], method="Nelder-Mead", options=dict(xatol=1e-6, fatol=1e-10, maxiter=2000)).x
    rc[put == side] = b[0] + b[1] * lm[put == side]; print("recalibration", "put" if side else "call", b)
rule = lm + np.where(put, 0.2, 1.0) * (te.lz_A.values - lm)
L, M, R = loss(rule, y), loss(lm, y), loss(rc, y)
def paired(d, k):
    g = pd.DataFrame({"d": d[k], "w": wk[k]}).groupby("w").d.agg(["sum", "size"]); mu = d[k].mean(); G = len(g)
    return mu, np.sqrt(G / (G - 1) * ((g["sum"] - mu * g["size"]) ** 2).sum()) / k.sum(), G
rows = []
for qq in (0, 1, 2, 3, 4):
    for side, sm in (("all", np.ones(len(te), bool)), ("call", ~put), ("put", put)):
        k = sm & ((q == qq) if qq else True); a, sa, G = paired(L - M, k); c, sc, _ = paired(L - R, k)
        rows.append(dict(quarter=qq or "all", side=side, rows=int(k.sum()), weeks=G, itm=y[k].mean(), p_mkt=expit(lm[k]).mean(), p_rule=expit(rule[k]).mean(),
                         ll_rule=L[k].mean(), ll_market=M[k].mean(), ll_recal=R[k].mean(), vs_market=a, se_m=sa, t_m=a / sa, vs_recal=c, se_r=sc, t_r=c / sc))
r = pd.DataFrame(rows); r.to_csv(sys.argv[3], index=False, float_format="%.6g"); print(r.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
