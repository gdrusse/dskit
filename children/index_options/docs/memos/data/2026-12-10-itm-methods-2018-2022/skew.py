"""Smoothed-smile market probability, 2018-2022 (owner 2026-12-11). Design fixed before any score:
Per chain (symbol, quote_date, expiry; calls and puts pooled) fit implied vol by least squares in k = ln(K/F):
  Q: quadratic, chains with >= 5 strikes;  L: linear, chains with >= 3 strikes.
Digital: call p = N(d2) - sqrt(T) n(d2) dsigma/dk, put p = N(-d2) + sqrt(T) n(d2) dsigma/dk, d2 from the row's own
implied vol, slope from the fit. A row whose chain is too short or whose p leaves (1e-6, 1 - 1e-6) keeps the flat
market probability (counted, not filled; chosen because clipping drove the adjacent-strike version's loss).
Scored: the probability alone; with the existing correction (rule shares); and model A refitted from it (same 46
features, setting, 15% sample and seed), rule shares. No 2023 quotes are read.
usage: skew.py DATA_DIR FEATURES_JSON HPO_JSON EXCLUDE_CSV OUT_PARQUET
"""
import csv, glob, json, os, sys, time
import numpy as np, pandas as pd, pyarrow.dataset as ds, lightgbm as lgb
from scipy.special import ndtr, logit
DATA, FJ, HJ, XC, OUT = sys.argv[1:6]
FEATS = json.load(open(FJ))["features_selected"]; PARAMS = json.load(open(HJ))["lgbm_tuned"]
assert len(FEATS) == 46 and PARAMS["n_estimators"] == 671
EX = {r["symbol"] for r in csv.DictReader(open(XC))}; YEARS = (2018, 2019, 2020, 2021, 2022)
CELL = {2018: "in_cells_2020", 2019: "in_cells_2020", 2020: "in_cells_2020", 2021: "in_cells_2021", 2022: "in_cells_2022"}
COLS = ["quote_date", "expiry", "type", "strike", "spot", "mid", "growth", "actual_calendar_dte", "itm", "expiry_week", "in_cells_2020", "in_cells_2021", "in_cells_2022"]
def smile(x):
    t = x.actual_calendar_dte.values / 365.0; g = x.growth.values; F = x.spot.values * g; K = x.strike.values
    call = (x.type.astype(str).values == "call"); P = x.mid.values.astype(float); df = 1.0 / g
    def price(v):
        sd = v * np.sqrt(t); d1 = np.log(F / K) / sd + sd / 2; d2 = d1 - sd
        return np.where(call, df * (F * ndtr(d1) - K * ndtr(d2)), df * (K * ndtr(-d2) - F * ndtr(-d1)))
    lo, hi = np.full(len(x), 1e-4), np.full(len(x), 10.0)
    ok = (P > price(lo) + 1e-12) & (P < price(hi) - 1e-12) & np.isfinite(P)
    for _ in range(80):
        m = 0.5 * (lo + hi); up = price(m) < P; lo = np.where(up, m, lo); hi = np.where(up, hi, m)
    v = 0.5 * (lo + hi); d2 = np.log(F / K) / (v * np.sqrt(t)) - v * np.sqrt(t) / 2
    pm = np.where(ok, np.where(call, ndtr(d2), ndtr(-d2)), np.nan); x["p_mkt"] = pm
    k = np.log(K / F); gid = pd.factorize(x.quote_date.astype(str).values + "|" + x.expiry.astype(str).values)[0]; G = gid.max() + 1
    w = ok.astype(float); n = np.bincount(gid, w, G); kb = np.bincount(gid, np.where(ok, k, 0), G) / np.maximum(n, 1); u = np.where(ok, k - kb[gid], 0.0); vv = np.where(ok, v, 0.0)
    S = lambda a: np.bincount(gid, a, G)
    s2, s3, s4 = S(u * u), S(u ** 3), S(u ** 4); t0, t1, t2 = S(vv), S(vv * u), S(vv * u * u)
    with np.errstate(all="ignore"):
        bl = t1 / s2
        M = np.stack([np.stack([n, 0 * n, s2], 1), np.stack([0 * n, s2, s3], 1), np.stack([s2, s3, s4], 1)], 1); R = np.stack([t0, t1, t2], 1)
        good = (n >= 5) & (np.abs(np.linalg.det(np.where(np.isfinite(M), M, 0))) > 1e-18 * np.maximum(n * s2 * s4, 1e-300))
        co = np.zeros((G, 3)); co[good] = np.linalg.solve(M[good], R[good][:, :, None])[:, :, 0]
        slopes = {"q": np.where(good[gid], co[gid, 1] + 2 * co[gid, 2] * u, np.nan), "l": np.where((n >= 3)[gid] & (s2[gid] > 1e-12), bl[gid], np.nan)}
        dens = np.sqrt(t) * np.exp(-d2 * d2 / 2) / np.sqrt(2 * np.pi)
        for nm, sl in slopes.items():
            p = np.where(call, ndtr(d2) - dens * sl, ndtr(-d2) + dens * sl); bad = ~(ok & np.isfinite(p) & (p > 1e-6) & (p < 1 - 1e-6))
            x["ps_" + nm] = np.where(bad, pm, p); x["fb_" + nm] = bad
    return x
rng = np.random.default_rng(20261208); tr, te = [], []; t0 = time.time()
for path in sorted(glob.glob(f"{DATA}/symbol=*/part-0.parquet")):
    sym = path.split("symbol=")[1].split("/")[0]
    if sym in EX: continue
    d = ds.dataset(path); q, e = ds.field("quote_date"), ds.field("expiry")
    a = d.to_table(filter=(q >= "2017-01-01") & (q < "2022-01-01") & (e < "2022-01-01"), columns=COLS + FEATS).to_pandas()
    pick = rng.random(len(a)) < 0.15
    if len(a): tr.append(smile(a)[pick].assign(symbol=sym))
    b = d.to_table(filter=(q >= "2018-01-01") & (q < "2023-01-01") & (e < "2024-01-01"), columns=COLS + FEATS).to_pandas()
    if not len(b): continue
    y = pd.to_datetime(b.quote_date).dt.year.values; sel = np.zeros(len(b), bool)
    for Y in YEARS: sel |= (y == Y) & b[CELL[Y]].values.astype(bool)
    b = smile(b); b["year"] = y; b["symbol"] = sym; te.append(b[sel])
tr = pd.concat(tr, ignore_index=True); te = pd.concat(te, ignore_index=True)
keep = lambda x: x[x[FEATS + ["itm"]].notna().all(axis=1) & x.p_mkt.notna()].reset_index(drop=True)
tr, te = keep(tr), keep(te); lg = lambda p: logit(np.clip(p, 1e-6, 1 - 1e-6))
for x in (tr, te):
    x["lm"] = lg(x.p_mkt.values); x["ls_q"] = lg(x.ps_q.values); x["ls_l"] = lg(x.ps_l.values)
print(f"read {time.time()-t0:.0f}s train {len(tr)} test {len(te)} fallback q/l test {te.fb_q.mean():.4f} {te.fb_l.mean():.4f} train {tr.fb_q.mean():.4f} {tr.fb_l.mean():.4f}", flush=True)
qd, ex = tr.quote_date.astype(str), tr.expiry.astype(str)
for Y in YEARS:
    d = tr[((qd < f"{Y}-01-01") & (ex < f"{Y}-01-01")).values]; t = te.year.values == Y
    for nm in ("q", "l"):
        t1 = time.time(); m = lgb.LGBMClassifier(**PARAMS, n_jobs=8, verbose=-1, random_state=0)
        m.fit(d[FEATS].values, d.itm.values.astype(float), init_score=d["ls_" + nm].values); te.loc[t, "f_" + nm] = m.predict(te.loc[t, FEATS].values, raw_score=True)
        print(f"fit {nm} {Y}: {len(d)} rows {time.time()-t1:.0f}s", flush=True)
te[["symbol", "quote_date", "expiry", "type", "strike", "year", "itm", "expiry_week", "lm", "ls_q", "ls_l", "fb_q", "fb_l", "f_q", "f_l"]].to_parquet(OUT, index=False)
print("done", flush=True)
