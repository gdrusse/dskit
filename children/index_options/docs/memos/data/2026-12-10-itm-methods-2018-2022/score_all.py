"""Every method of methods.md plus R7 on 2018-2022, log loss minus market; errors clustered by expiry week.
usage: score_all.py DEV_PREDS METHODS_DIR"""
import sys
import numpy as np, pandas as pd
from scipy.special import expit, logit
dev = pd.read_parquet(sys.argv[1]); D = sys.argv[2]; key = ["symbol", "quote_date", "expiry", "type", "strike"]
for c in ("quote_date", "expiry", "type"): dev[c] = dev[c].astype(str)
def rd(p):
    x = pd.read_parquet(p)
    for c in ("quote_date", "expiry", "type"): x[c] = x[c].astype(str)
    assert not x.duplicated(key).any(); return x
e = rd(f"{D}/extra-preds.parquet"); t = dev.merge(e.drop(columns=["year", "expiry_week"]).rename(columns={"lm": "lm2", "itm": "itm2"}), on=key, how="left", validate="1:1")
print("rows", len(dev), len(e), "unmatched", int(t.lm2.isna().sum()), "max lm diff", (t.lm - t.lm2).abs().max(), "itm diff", int((t.itm2.notna() & (t.itm != t.itm2)).sum()))
seeds = []
for s in (1, 2, 3, 4):
    x = rd(f"{D}/seed{s}-preds.parquet"); m = t[key].merge(x[key + ["lz_A"]], on=key, how="left", validate="1:1"); seeds.append(m.lz_A.values - t.lm.values)
y = t.itm.values.astype(float); put = (t.type == "put").values; yr = t.year.values; lm = t.lm.values; A = np.where(put, .2, 1.0); f = t.lz_A.values - lm
wk = t.expiry_week.astype(str).values; q = pd.to_datetime(t.quote_date).dt.quarter.values; Z = {}
Z["rule"] = lm + A * f; Z["R1 skew"] = np.where(t.p_skew.notna(), logit(t.p_skew.fillna(.5).values), lm); Z["R1 skew+rule"] = Z["R1 skew"] + A * f
for n in ("R2_all", "R2_fl", "R3_all", "R3_fl", "R7"): Z[n] = t[n].values
Z["R7 half"] = .5 * (lm + Z["R7"]); Z["R7+rule"] = Z["R7"] + A * f; Z["R7 half+rule"] = Z["R7 half"] + A * f; Z["R7 pool"] = logit(.5 * expit(Z["R7"]) + .5 * expit(Z["rule"]))
Z["R4 (R7 + trees)"] = Z["R7"] + A * t.f4.values; Z["R4 full"] = Z["R7"] + t.f4.values
Z["R5 bagged"] = lm + A * np.mean([f] + seeds, axis=0)
for i, s in enumerate(seeds): Z[f"  seed {i+1}"] = lm + A * s
Z["R6 flagged-trained"] = lm + A * t.f6.values
L = lambda z: y * np.logaddexp(0, -z) + (1 - y) * np.logaddexp(0, z); b = L(lm)
def ms(d, years):
    k = np.isin(yr, years); w = np.zeros(len(d)); r = np.zeros(len(d)); mu = 0
    for Y in years: s = yr == Y; w[s] = 1 / (len(years) * s.sum()); r[s] = d[s] - d[s].mean(); mu += d[s].mean() / len(years)
    g = np.bincount(W, w * r); G = len(np.unique(W[k])); return mu, np.sqrt(G / (G - 1) * (g ** 2).sum())
W = pd.factorize(wk)[0]; rows = []; dr = L(Z["rule"]) - b
for n, z in Z.items():
    assert np.isfinite(z).all(), n
    d = L(z) - b; qs = [d[(yr == Y) & (q == k)].mean() for Y in (2020, 2021, 2022) for k in (1, 2, 3, 4)]; m5, s5 = ms(d, (2018, 2019, 2020, 2021, 2022)); m3, s3 = ms(d, (2020, 2021, 2022)); v3, vs3 = ms(d - dr, (2020, 2021, 2022))
    r = {"method": n, **{Y: d[yr == Y].mean() for Y in range(2018, 2023)}, "m18_22": m5, "se5": s5, "m20_22": m3, "se3": s3, "vs_rule": v3, "se_vr": vs3, "worstq": max(qs), "lost12": sum(x > 0 for x in qs)}
    for lab, sm in (("call", ~put), ("put", put)): r[lab] = np.mean([d[(yr == Y) & sm].mean() for Y in (2020, 2021, 2022)])
    rows.append(r)
r = pd.DataFrame(rows); r.to_csv(f"{D}/all-methods.csv", index=False, float_format="%.6g"); print(r.to_string(index=False, float_format=lambda v: f"{v:+.4f}"))
s = t.p_skew.isna().values; print("no skew rows", s.mean(), "mean p by type: itm, market, skew", [(x, round(y[k].mean(), 4), round(expit(lm)[k].mean(), 4), round(expit(Z["R1 skew"])[k].mean(), 4)) for x, k in (("call", ~put), ("put", put))])
for Y in range(2018, 2023): print(Y, {n: [round((L(Z[n]) - b)[(yr == Y) & k].mean(), 4) for k in (~put, put)] for n in ("rule", "R1 skew", "R1 skew+rule", "R7 half+rule", "R5 bagged", "R6 flagged-trained")})
