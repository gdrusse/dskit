"""Score skew.py's output on 2018-2022 against the market and the rule. Written before the fits finished.
usage: score_skew.py DEV_PREDS SKEW_PREDS OUT_CSV"""
import sys
import numpy as np, pandas as pd
from scipy.special import expit
key = ["symbol", "quote_date", "expiry", "type", "strike"]
def rd(p):
    x = pd.read_parquet(p)
    for c in ("quote_date", "expiry", "type"): x[c] = x[c].astype(str)
    return x
dev, s = rd(sys.argv[1]), rd(sys.argv[2]); t = dev.merge(s[key + ["lm", "ls_q", "ls_l", "fb_q", "fb_l", "f_q", "f_l"]].rename(columns={"lm": "lm2"}), on=key, how="left", validate="1:1")
print("rows", len(dev), len(s), "unmatched", int(t.lm2.isna().sum()), "max lm diff", (t.lm - t.lm2).abs().max(), "fallback q, l", t.fb_q.mean(), t.fb_l.mean())
y = t.itm.values.astype(float); put = (t.type == "put").values; yr = t.year.values; lm = t.lm.values; A = np.where(put, .2, 1.0); f = t.lz_A.values - lm
q = pd.to_datetime(t.quote_date).dt.quarter.values; W = pd.factorize(t.expiry_week.astype(str).values)[0]
Z = {"rule": lm + A * f}
for n, lab in (("q", "quadratic"), ("l", "linear")):
    ls = t["ls_" + n].values; Z[f"skew {lab}"] = ls; Z[f"skew {lab} + old correction"] = ls + A * f; Z[f"skew {lab} + refit"] = ls + A * t["f_" + n].values; Z[f"skew {lab} + refit full"] = ls + t["f_" + n].values
L = lambda z: y * np.logaddexp(0, -z) + (1 - y) * np.logaddexp(0, z); b = L(lm); dr = L(Z["rule"]) - b
def ms(d, years):
    k = np.isin(yr, years); w = np.zeros(len(d)); r = np.zeros(len(d)); mu = 0
    for Y in years: m = yr == Y; w[m] = 1 / (len(years) * m.sum()); r[m] = d[m] - d[m].mean(); mu += d[m].mean() / len(years)
    g = np.bincount(W, w * r); G = len(np.unique(W[k])); return mu, np.sqrt(G / (G - 1) * (g ** 2).sum())
rows = []
for n, z in Z.items():
    d = L(z) - b; qs = [d[(yr == Y) & (q == k)].mean() for Y in (2020, 2021, 2022) for k in (1, 2, 3, 4)]; m5, s5 = ms(d, (2018, 2019, 2020, 2021, 2022)); m3, s3 = ms(d, (2020, 2021, 2022)); v3, vs3 = ms(d - dr, (2020, 2021, 2022))
    r = {"method": n, **{Y: d[yr == Y].mean() for Y in range(2018, 2023)}, "m18_22": m5, "se5": s5, "m20_22": m3, "se3": s3, "vs_rule": v3, "se_vr": vs3, "worstq": max(qs), "lost12": sum(x > 0 for x in qs)}
    for lab, sm in (("call", ~put), ("put", put)): r[lab] = np.mean([d[(yr == Y) & sm].mean() for Y in (2020, 2021, 2022)])
    rows.append(r)
r = pd.DataFrame(rows); r.to_csv(sys.argv[3], index=False, float_format="%.6g"); print(r.to_string(index=False, float_format=lambda v: f"{v:+.4f}"))
for lab, k in (("call", ~put), ("put", put)): print(lab, "itm", y[k].mean().round(4), "market", expit(lm[k]).mean().round(4), "skew q", expit(t.ls_q.values[k]).mean().round(4), "skew l", expit(t.ls_l.values[k]).mean().round(4))
