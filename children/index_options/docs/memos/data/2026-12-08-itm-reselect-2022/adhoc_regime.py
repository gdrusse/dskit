"""Ad hoc (owner 2026-12-08): defer to the market under market-wide stress.
Regime on each quote day from all 598 stocks (16 dubious excluded), known at the close of that day:
  iv_idx = mean over stocks of chain_mean_iv; iv_rel = iv_idx / its mean over the previous 60 trading days;
  mom_mkt = mean over stocks of momentum_22.
Gate (model A, start from market, predictions from adhoc_shrink): logit p = logit p_mkt + a(side, stress) * correction,
stress = iv_rel > theta. (a_calm, a_stress, theta) chosen per side on 2020 + 2021 pooled; applied unchanged to 2022.
Also variant C: refit A with the three regime columns added as features.
usage: adhoc_regime.py DATA_DIR FEATURES_JSON HPO_JSON EXCLUDE_CSV SHRINK_PREDS OUT_CSV
"""
import csv, glob, json, math, os, sys, time
import numpy as np, pandas as pd, pyarrow.dataset as ds, lightgbm as lgb
from scipy.special import ndtr, logit, expit
DATA, FJ, HJ, XC, PREDS, OUT = sys.argv[1:7]
FEATS = json.load(open(FJ))["features_selected"]; PARAMS = json.load(open(HJ))["lgbm_tuned"]
EX = {r["symbol"] for r in csv.DictReader(open(XC))}
COLS = ["quote_date", "expiry", "type", "strike", "spot", "mid", "growth", "actual_calendar_dte", "itm", "expiry_week"]
day = []; tr = []; rng = np.random.default_rng(20261208)
for path in sorted(glob.glob(f"{DATA}/symbol=*/part-0.parquet")):
    sym = path.split("symbol=")[1].split("/")[0]
    if sym in EX: continue
    d = ds.dataset(path)
    r = d.to_table(filter=(ds.field("quote_date") >= "2016-09-01") & (ds.field("quote_date") < "2023-01-01") & (ds.field("expiry") < "2024-01-01"), columns=["quote_date", "chain_mean_iv", "momentum_22"]).to_pandas()
    day.append(r.groupby("quote_date").first().reset_index().assign(symbol=sym))
    a = d.to_table(filter=(ds.field("quote_date") >= "2017-01-01") & (ds.field("quote_date") < "2022-01-01") & (ds.field("expiry") < "2022-01-01"), columns=COLS + FEATS).to_pandas()
    tr.append(a[rng.random(len(a)) < 0.15].assign(symbol=sym))
day = pd.concat(day); reg = day.groupby("quote_date").agg(iv_idx=("chain_mean_iv", "mean"), mom_mkt=("momentum_22", "mean")).sort_index()
reg["iv_rel"] = reg.iv_idx / reg.iv_idx.shift(1).rolling(60, min_periods=40).mean()
reg.index = pd.to_datetime(reg.index).normalize()
tr = pd.concat(tr, ignore_index=True)
def market(x):
    t = x.actual_calendar_dte.values / 365.0; g = x.growth.values; F = x.spot.values * g; K = x.strike.values
    call = (x.type.astype(str).values == "call"); P = x.mid.values.astype(float); df = 1.0 / g
    def price(v):
        sd = v * np.sqrt(t); d1 = np.log(F / K) / sd + sd / 2; d2 = d1 - sd
        return np.where(call, df * (F * ndtr(d1) - K * ndtr(d2)), df * (K * ndtr(-d2) - F * ndtr(-d1)))
    lo, hi = np.full(len(x), 1e-4), np.full(len(x), 10.0); ok = (P > price(lo) + 1e-12) & (P < price(hi) - 1e-12) & np.isfinite(P)
    for _ in range(80):
        m = 0.5 * (lo + hi); up = price(m) < P; lo = np.where(up, m, lo); hi = np.where(up, hi, m)
    sd = 0.5 * (lo + hi) * np.sqrt(t); d2 = np.log(F / K) / sd - sd / 2
    return np.where(ok, np.where(call, ndtr(d2), ndtr(-d2)), np.nan)
tr["p_mkt"] = market(tr); tr["lm"] = logit(np.clip(tr.p_mkt.values, 1e-6, 1 - 1e-6))
tr = tr[tr[FEATS + ["itm"]].notna().all(axis=1) & tr.p_mkt.notna()].reset_index(drop=True)
te = pd.read_parquet(PREDS)
R = ["iv_idx", "iv_rel", "mom_mkt"]
for x in (tr, te):
    q = pd.to_datetime(x.quote_date).dt.normalize(); 
    for c in R: x[c] = q.map(reg[c]).values
print("regime missing: train %.4f test %.4f" % (tr.iv_rel.isna().mean(), te.iv_rel.isna().mean()), flush=True)
print(reg.groupby(reg.index.to_period("Q")).iv_rel.mean().loc["2019Q4":"2022Q4"].round(3).to_dict(), flush=True)

# Variant C: refit start-from-market with regime features (needs the test feature columns: re-read test rows).
need = te[["symbol", "quote_date", "expiry", "type", "strike"]].copy()
tf = []
for sym, g in need.groupby("symbol"):
    d = ds.dataset(f"{DATA}/symbol={sym}/part-0.parquet")
    b = d.to_table(filter=(ds.field("quote_date") >= "2020-01-01") & (ds.field("quote_date") < "2023-01-01") & (ds.field("expiry") < "2024-01-01"), columns=["quote_date", "expiry", "type", "strike"] + FEATS).to_pandas().assign(symbol=sym)
    tf.append(b)
tf = pd.concat(tf); K = ["symbol", "quote_date", "expiry", "type", "strike"]
for f in (tf, te): f["quote_date"] = pd.to_datetime(f.quote_date); f["expiry"] = pd.to_datetime(f.expiry); f["type"] = f.type.astype(str)
te = te.merge(tf.drop_duplicates(K), on=K, how="left"); assert te[FEATS].notna().all().all()
qd, ex = pd.to_datetime(tr.quote_date), pd.to_datetime(tr.expiry); te["lz_C"] = np.nan
for Y in (2020, 2021, 2022):
    k = (qd < f"{Y}-01-01") & (ex < f"{Y}-01-01"); d = tr[k]; t = te.year.values == Y; t1 = time.time()
    m = lgb.LGBMClassifier(**PARAMS, n_jobs=int(os.environ.get("THREADS", "3")), verbose=-1, random_state=0)
    m.fit(d[FEATS + R].values, d.itm.values.astype(float), init_score=d.lm.values)
    te.loc[t, "lz_C"] = m.predict(te.loc[t, FEATS + R].values, raw_score=True) + te.loc[t, "lm"].values
    print(f"fit C for {Y}: {time.time()-t1:.0f}s", flush=True)

y = te.itm.values.astype(float); put = te.type.astype(str).values == "put"; dev = te.year.values < 2022
def ll(lz, yy): p = np.clip(expit(lz), 1e-15, 1 - 1e-15); return -(yy * np.log(p) + (1 - yy) * np.log(1 - p))
grid = np.round(np.arange(0, 1.0001, 0.1), 2); thetas = [1.0, 1.05, 1.1, 1.15, 1.2, 1.3, 1.5, 9.0]
rel = te.iv_rel.fillna(1.0).values
gate = {}
for side, sm in (("put", put), ("call", ~put)):
    k = dev & sm; best = None
    for th in thetas:
        s = rel[k] > th
        for a0 in grid:
            for a1 in grid:
                a = np.where(s, a1, a0); v = ll(te.lm.values[k] + a * (te.lz_A.values[k] - te.lm.values[k]), y[k]).mean()
                if best is None or v < best[0]: best = (v, th, a0, a1)
    gate[side] = best[1:]
print("gate chosen on 2020-2021 (theta, a_calm, a_stress):", gate, flush=True)
th = np.where(put, gate["put"][0], gate["call"][0]); a = np.where(rel > th, np.where(put, gate["put"][2], gate["call"][2]), np.where(put, gate["put"][1], gate["call"][1]))
te["lz_gate"] = te.lm.values + a * (te.lz_A.values - te.lm.values)
lmk = ll(te.lm.values, y); qq = pd.to_datetime(te.quote_date).dt.quarter.values; w = te.expiry_week.astype(str).values
def paired(dl, k):
    g = pd.DataFrame({"d": dl[k], "w": w[k]}).groupby("w").d.agg(["sum", "size"]); n = g["size"].sum(); mu = g["sum"].sum() / n
    u = g["sum"] - mu * g["size"]; G = len(g); se = math.sqrt(G / (G - 1) * (u ** 2).sum()) / n if G > 1 else float("nan"); return mu, se
rows = []
for lab, col in (("A raw", "lz_A"), ("A gated by stress", "lz_gate"), ("C: A + regime features", "lz_C")):
    l = ll(te[col].values, y)
    for Y in (2020, 2021, 2022):
        for q in (0, 1, 2, 3, 4):
            k = (te.year.values == Y) & ((qq == q) if q else True)
            mu, se = paired(l - lmk, k)
            rows.append(dict(model=lab, year=Y, quarter=q or "all", itm=y[k].mean(), p_mkt=te.p_mkt.values[k].mean(), p_model=expit(te[col].values[k]).mean(), stress_share=(rel[k] > th[k]).mean(),
                             ll_model=l[k].mean(), ll_market=lmk[k].mean(), diff=mu, t=mu / se if se else float("nan")))
r = pd.DataFrame(rows); r.to_csv(OUT, index=False, float_format="%.6g")
pd.set_option("display.width", 250); pd.set_option("display.max_rows", 200); print(r.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
