"""Methods R1-R4 and R6 of methods.md plus R7, years 2018-2022. Written before any of their scores.
R7 (added by Opus, the agent's own caveat): recalibrate on ALL earlier rows (the 15% sample from 2017), not only on
flagged rows, whose cells were flagged because they finished in the money less often. R2 and R3 are fitted both ways
(_all, _fl). R4 starts from R7. No sealed or 2023 quotes are read: quote < 2023, expiry < 2024 at the read call.
usage: extra.py DATA_DIR FEATURES_JSON HPO_JSON EXCLUDE_CSV OUT_PARQUET
"""
import csv, glob, json, os, sys, time
import numpy as np, pandas as pd, pyarrow.dataset as ds, lightgbm as lgb
from scipy.special import ndtr, logit, expit
DATA, FJ, HJ, XC, OUT = sys.argv[1:6]
FEATS = json.load(open(FJ))["features_selected"]; PARAMS = json.load(open(HJ))["lgbm_tuned"]
assert len(FEATS) == 46 and PARAMS["n_estimators"] == 671
EX = {r["symbol"] for r in csv.DictReader(open(XC))}; YEARS = (2018, 2019, 2020, 2021, 2022)
CELL = {2018: "in_cells_2020", 2019: "in_cells_2020", 2020: "in_cells_2020", 2021: "in_cells_2021", 2022: "in_cells_2022"}
BASE = ["quote_date", "expiry", "type", "strike", "spot", "mid", "growth", "actual_calendar_dte", "itm", "expiry_week"]
FLAGS = ["in_cells_2020", "in_cells_2021", "in_cells_2022"]; COLS = BASE + FLAGS
def market(x):
    t = x.actual_calendar_dte.values / 365.0; g = x.growth.values; F = x.spot.values * g; K = x.strike.values
    call = (x.type.astype(str).values == "call"); P = x.mid.values.astype(float); df = 1.0 / g
    def price(v):
        sd = v * np.sqrt(t); d1 = np.log(F / K) / sd + sd / 2; d2 = d1 - sd
        return np.where(call, df * (F * ndtr(d1) - K * ndtr(d2)), df * (K * ndtr(-d2) - F * ndtr(-d1)))
    lo, hi = np.full(len(x), 1e-4), np.full(len(x), 10.0)
    ok = (P > price(lo) + 1e-12) & (P < price(hi) - 1e-12) & np.isfinite(P)
    for _ in range(80):
        m = 0.5 * (lo + hi); up = price(m) < P; lo = np.where(up, m, lo); hi = np.where(up, hi, m)
    v = 0.5 * (lo + hi); sd = v * np.sqrt(t); d2 = np.log(F / K) / sd - sd / 2
    x["p_mkt"] = np.where(ok, np.where(call, ndtr(d2), ndtr(-d2)), np.nan); x["iv"] = np.where(ok, v, np.nan); x["d2"] = np.where(ok, d2, np.nan)
def skew(c):  # c: complete chains; slope of implied vol in strike from adjacent strikes within 10%
    c = c.sort_values(["quote_date", "expiry", "type", "strike"]); g = c.groupby(["quote_date", "expiry", "type"], observed=True)
    K, v = c.strike.values, c.iv.values
    def nb(k):
        kk, vv = g.strike.shift(k).values, g.iv.shift(k).values; bad = ~(np.abs(kk - K) <= 0.1 * K) | ~np.isfinite(vv) | (kk == K)
        return np.where(bad, np.nan, kk), np.where(bad, np.nan, vv)
    kl, vl = nb(1); kh, vh = nb(-1); hasl, hash_ = np.isfinite(kl), np.isfinite(kh)
    k1, v1 = np.where(hasl, kl, K), np.where(hasl, vl, v); k2, v2 = np.where(hash_, kh, K), np.where(hash_, vh, v)
    with np.errstate(all="ignore"): sl = np.where(hasl | hash_, (v2 - v1) / (k2 - k1), np.nan)
    adj = K * np.sqrt(c.actual_calendar_dte.values / 365.0) * np.exp(-c.d2.values ** 2 / 2) / np.sqrt(2 * np.pi) * sl
    call = c.type.astype(str).values == "call"; p = np.where(call, ndtr(c.d2.values) - adj, ndtr(-c.d2.values) + adj)
    c["p_skew"] = np.clip(p, 1e-6, 1 - 1e-6); return c
rng = np.random.default_rng(20261208); tr, te, fl = [], [], []; t0 = time.time()
for path in sorted(glob.glob(f"{DATA}/symbol=*/part-0.parquet")):
    sym = path.split("symbol=")[1].split("/")[0]
    if sym in EX: continue
    d = ds.dataset(path); q, e = ds.field("quote_date"), ds.field("expiry")
    a = d.to_table(filter=(q >= "2017-01-01") & (q < "2022-01-01") & (e < "2022-01-01"), columns=COLS + FEATS).to_pandas()
    tr.append(a[rng.random(len(a)) < 0.15].assign(symbol=sym)); fl.append(a[a[FLAGS].any(axis=1).values].assign(symbol=sym))
    b = d.to_table(filter=(q >= "2018-01-01") & (q < "2023-01-01") & (e < "2024-01-01"), columns=COLS + FEATS).to_pandas()
    if not len(b): continue
    y = pd.to_datetime(b.quote_date).dt.year.values; sel = np.zeros(len(b), bool)
    for Y in YEARS: sel |= (y == Y) & b[CELL[Y]].values.astype(bool)
    b["year"] = y; b["sel"] = sel; b["symbol"] = sym
    b = b[b.groupby(["quote_date", "expiry", "type"], observed=True).sel.transform("any")].copy()
    if not len(b): continue
    market(b); b = skew(b); te.append(b[b.sel])
tr = pd.concat(tr, ignore_index=True); fl = pd.concat(fl, ignore_index=True); te = pd.concat(te, ignore_index=True)
for x in (tr, fl): market(x)
keep = lambda x: x[x[FEATS + ["itm"]].notna().all(axis=1) & x.p_mkt.notna()].reset_index(drop=True)
tr, fl, te = keep(tr), keep(fl), keep(te)
for x in (tr, fl, te):
    x["lm"] = logit(np.clip(x.p_mkt.values, 1e-6, 1 - 1e-6)); F = x.spot.values * x.growth.values; T = x.actual_calendar_dte.values / 365.0
    v = x.rv_22.values.astype(float) * np.sqrt(252.0); s = np.where(x.type.astype(str).values == "call", 1.0, -1.0)
    with np.errstate(all="ignore"):
        x["lh"] = logit(np.clip(ndtr(s * (np.log(F / x.strike.values) - 0.5 * v * v * T) / (v * np.sqrt(T))), 1e-6, 1 - 1e-6)); x["vrp"] = np.log(x.iv.values / v)
print(f"read {time.time()-t0:.0f}s train {len(tr)} flagged pool {len(fl)} test {len(te)}", te.year.value_counts().sort_index().to_dict(), "no skew", int(te.p_skew.isna().sum()), "bad rv", int((~np.isfinite(te.vrp)).sum()), flush=True)
def irls(X, t):
    b = np.zeros(X.shape[1]); b[1] = 1.0
    for _ in range(50):
        p = expit(X @ b); st = np.linalg.solve(X.T @ (X * (p * (1 - p))[:, None]), X.T @ (p - t)); b -= st
        if np.abs(st).max() < 1e-9: break
    return b
def design(x, name):
    c = [np.ones(len(x)), x.lm.values]
    if name == "R2": c.append(x.lh.values)
    if name == "R3": c.append(x.vrp.values)
    return np.column_stack(c)
for n in ("R7", "R2_all", "R2_fl", "R3_all", "R3_fl", "f4", "f6"): te[n] = te.lm.values if n[0] == "R" else 0.0
isp = lambda x: x.type.astype(str).values == "put"
for Y in YEARS:
    cutm = lambda x: ((x.quote_date.astype(str) < f"{Y}-01-01") & (x.expiry.astype(str) < f"{Y}-01-01")).values
    d = tr[cutm(tr)].copy(); fy = fl[cutm(fl) & fl[CELL[Y]].values.astype(bool)]; t = te.year.values == Y; init = np.zeros(len(d))
    prev = te[(te.expiry.astype(str) < f"{Y}-01-01").values]
    for side in (False, True):
        ks, kt, kp = isp(d) == side, t & (isp(te) == side), isp(prev) == side
        for name, src, k, col in (("R7", d, ks, "R7"), ("R2", d, ks, "R2_all"), ("R3", d, ks, "R3_all"), ("R2", prev, kp, "R2_fl"), ("R3", prev, kp, "R3_fl")):
            X = design(src, name); g = k & np.isfinite(X).all(axis=1)
            if g.sum() < 1000: continue
            b = irls(X[g], src.itm.values.astype(float)[g]); Xt = design(te[kt], name); te.loc[kt, col] = Xt @ b
            print(Y, col, "put" if side else "call", int(g.sum()), np.round(b, 4).tolist(), flush=True)
            if col == "R7": init[ks] = X[ks] @ b
    for col, dd, i0 in (("f4", d, init), ("f6", fy, fy.lm.values)):
        t1 = time.time(); m = lgb.LGBMClassifier(**PARAMS, n_jobs=8, verbose=-1, random_state=0)
        m.fit(dd[FEATS].values, dd.itm.values.astype(float), init_score=i0); te.loc[t, col] = m.predict(te.loc[t, FEATS].values, raw_score=True)
        print(f"fit {col} {Y}: {len(dd)} rows {time.time()-t1:.0f}s", flush=True)
te[["symbol", "quote_date", "expiry", "type", "strike", "year", "itm", "expiry_week", "lm", "p_skew", "R7", "R2_all", "R2_fl", "R3_all", "R3_fl", "f4", "f6"]].to_parquet(OUT, index=False)
print("done", flush=True)
