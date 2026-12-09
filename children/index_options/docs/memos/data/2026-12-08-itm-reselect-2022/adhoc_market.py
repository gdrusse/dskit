"""Ad hoc (owner 2026-12-08): can the ITM classifier at least match the market on the flagged 2022 cells?
One fit per variant on 2017-2021 (quote and expiry before 2022), a seeded row sample, 16 dubious stocks
excluded, LightGBM setting sobol_03 (round-1 best). Scored on 2022 rows with in_cells_2022 = 1.
Market probability = Black-76 N(d2) at the mid, F = spot*growth, rate = ln(growth)/t (as the 2026-12-07
benchmark); implied vol by vectorised bisection. Rows whose mid cannot be inverted are dropped from
train and test for every variant (no filling).
usage: adhoc_market.py DATA_DIR FEATURES_JSON HPO_JSON EXCLUDE_CSV BENCH_2022_PARQUET OUT_CSV
"""
import csv, glob, json, math, os, sys, time
import numpy as np, pandas as pd, pyarrow.dataset as ds, lightgbm as lgb
from scipy.special import ndtr, logit, expit

DATA, FJ, HJ, XC, BENCH, OUT = sys.argv[1:7]
FEATS = json.load(open(FJ))["features_selected"]
PARAMS = {k: v for k, v in json.load(open(HJ))["lgbm_tuned"].items()}
EX = {r["symbol"] for r in csv.DictReader(open(XC))}
COLS = ["quote_date", "expiry", "type", "strike", "spot", "mid", "growth", "actual_calendar_dte", "itm", "in_cells_2022", "expiry_week", "db"]
rng = np.random.default_rng(20261208); FRAC = float(os.environ.get("FRAC", "0.15"))
tr, te = [], []
t0 = time.time()
for path in sorted(glob.glob(f"{DATA}/symbol=*/part-0.parquet")):
    sym = path.split("symbol=")[1].split("/")[0]
    if sym in EX: continue
    d = ds.dataset(path)
    a = d.to_table(filter=(ds.field("quote_date") >= "2017-01-01") & (ds.field("quote_date") < "2022-01-01") & (ds.field("expiry") < "2022-01-01"), columns=COLS + FEATS).to_pandas()
    a = a[rng.random(len(a)) < FRAC]
    b = d.to_table(filter=(ds.field("quote_date") >= "2022-01-01") & (ds.field("quote_date") < "2023-01-01") & (ds.field("expiry") < "2024-01-01") & (ds.field("in_cells_2022") == True), columns=COLS + FEATS).to_pandas()
    for x in (a, b): x["symbol"] = sym
    tr.append(a); te.append(b)
tr = pd.concat(tr, ignore_index=True); te = pd.concat(te, ignore_index=True)
print(f"read {time.time()-t0:.0f}s train {len(tr)} test {len(te)}", flush=True)

def market(x):
    t = x.actual_calendar_dte.values / 365.0; g = x.growth.values; r = np.log(g) / t; F = x.spot.values * g; K = x.strike.values
    call = (x.type.astype(str).values == "call"); P = x.mid.values.astype(float); df = 1.0 / g
    def price(v):
        sd = v * np.sqrt(t); d1 = np.log(F / K) / sd + sd / 2; d2 = d1 - sd
        return np.where(call, df * (F * ndtr(d1) - K * ndtr(d2)), df * (K * ndtr(-d2) - F * ndtr(-d1)))
    lo, hi = np.full(len(x), 1e-4), np.full(len(x), 10.0)
    ok = (P > price(lo) + 1e-12) & (P < price(hi) - 1e-12) & np.isfinite(P)
    for _ in range(80):
        mid = 0.5 * (lo + hi); up = price(mid) < P; lo = np.where(up, mid, lo); hi = np.where(up, hi, mid)
    v = 0.5 * (lo + hi); sd = v * np.sqrt(t); d2 = np.log(F / K) / sd - sd / 2
    p = np.where(call, ndtr(d2), ndtr(-d2))
    return np.where(ok, v, np.nan), np.where(ok, p, np.nan)

for x in (tr, te):
    x["iv_own"], x["p_mkt"] = market(x)
    x["logit_mkt"] = logit(np.clip(x.p_mkt.values, 1e-6, 1 - 1e-6))
    x["iv_ratio"] = x.iv_own / x.rv_22
keep_tr = tr[FEATS + ["itm"]].notna().all(axis=1) & tr.p_mkt.notna(); keep_te = te[FEATS + ["itm"]].notna().all(axis=1) & te.p_mkt.notna()
print(f"train kept {keep_tr.mean():.4f} test kept {keep_te.mean():.4f} (dropped: missing feature or non-invertible mid)", flush=True)
tr, te = tr[keep_tr].reset_index(drop=True), te[keep_te].reset_index(drop=True)

# Check the vectorised market probability against the 2026-12-07 benchmark rows.
b = pd.read_parquet(BENCH)
for f in (b, te):
    f["k"] = f.symbol.astype(str) + "|" + pd.to_datetime(f.quote_date).dt.date.astype(str) + "|" + pd.to_datetime(f.expiry).dt.date.astype(str) + "|" + f.type.astype(str) + "|" + f.strike.astype(float).round(4).astype(str)
j = te[["k", "p_mkt"]].merge(b[["k", "p_mkt", "prediction"]].rename(columns={"p_mkt": "p_b", "prediction": "p_old"}), on="k")
print(f"benchmark match {len(j)} of {len(te)}; max |p - p_bench| {np.nanmax(np.abs(j.p_mkt - j.p_b)):.2e}", flush=True)
te = te.merge(j[["k", "p_old"]], on="k", how="left")

y, yt = tr.itm.values.astype(float), te.itm.values.astype(float)
def ll(p, yy): p = np.clip(p, 1e-15, 1 - 1e-15); return -(yy * np.log(p) + (1 - yy) * np.log(1 - p))
def auc(p, yy): r = pd.Series(p).rank().values; n1 = yy.sum(); n0 = len(yy) - n1; return (r[yy == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)
w = te.expiry_week.astype(str).values
def paired(dl):
    g = pd.DataFrame({"d": dl, "w": w}).groupby("w").d.agg(["sum", "size"]); n = g["size"].sum(); mu = g["sum"].sum() / n
    u = g["sum"] - mu * g["size"]; G = len(g); se = math.sqrt(G / (G - 1) * (u ** 2).sum()) / n; return mu, se
lm = ll(te.p_mkt.values, yt)
rows = []
def report(name, p):
    l = ll(p, yt); mu, se = paired(l - lm); put = te.type.astype(str).values == "put"
    rows.append(dict(variant=name, logloss=l.mean(), vs_market=mu, se=se, t=mu / se, auc=auc(p, yt), mean_p=p.mean(), put_ll=l[put].mean(), call_ll=l[~put].mean()))
    print(rows[-1], flush=True)
report("market", te.p_mkt.values)
if te.p_old.notna().all(): report("old 9-feature model (frozen)", te.p_old.values)
# Platt recalibration of the market probability on the training years.
from sklearn.linear_model import LogisticRegression
lr = LogisticRegression(C=1e6, max_iter=1000).fit(tr[["logit_mkt"]].values, y)
report("market, recalibrated on 2017-2021", lr.predict_proba(te[["logit_mkt"]].values)[:, 1])
def fit(name, feats, init):
    t1 = time.time()
    m = lgb.LGBMClassifier(**PARAMS, n_jobs=int(os.environ.get("THREADS", "4")), verbose=-1, random_state=0)
    m.fit(tr[feats].values, y, init_score=tr.logit_mkt.values if init else None)
    raw = m.predict(te[feats].values, raw_score=True) + (te.logit_mkt.values if init else 0)
    report(name, expit(raw)); print(f"  ({time.time()-t1:.0f}s)", flush=True)
fit("46 features (baseline)", FEATS, False)
fit("46 + own implied vol", FEATS + ["iv_own", "iv_ratio"], False)
fit("46 + own implied vol + market prob", FEATS + ["iv_own", "iv_ratio", "logit_mkt"], False)
fit("start from market; 46 features", FEATS, True)
fit("start from market; 46 + own implied vol", FEATS + ["iv_own", "iv_ratio"], True)
pd.DataFrame(rows).to_csv(OUT, index=False, float_format="%.6g")
