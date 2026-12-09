"""Ad hoc (owner 2026-12-08): bound the model's correction to the market, chosen on 2020-2021 only, then 2022.
Folds: fit on rows with quote and expiry before Y (Y = 2020, 2021, 2022), score year Y's flagged cells (in_cells_Y).
Models: A = start from the market (init_score = logit p_mkt) + 46 features; B = 46 features alone.
Blend in logit space: logit p = logit p_mkt + a * (logit p_model - logit p_mkt), a separate for calls and puts,
picked on 2020 + 2021 pooled (grid 0..1 by 0.05), then applied unchanged to 2022. 16 dubious stocks excluded.
usage: adhoc_shrink.py DATA_DIR FEATURES_JSON HPO_JSON EXCLUDE_CSV OUT_CSV
"""
import csv, glob, json, math, os, sys, time
import numpy as np, pandas as pd, pyarrow.dataset as ds, lightgbm as lgb
from scipy.special import ndtr, logit, expit
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

DATA, FJ, HJ, XC, OUT = sys.argv[1:6]
FEATS = json.load(open(FJ))["features_selected"]; PARAMS = json.load(open(HJ))["lgbm_tuned"]
EX = {r["symbol"] for r in csv.DictReader(open(XC))}
COLS = ["quote_date", "expiry", "type", "strike", "spot", "mid", "growth", "actual_calendar_dte", "itm", "expiry_week", "in_cells_2020", "in_cells_2021", "in_cells_2022"]
rng = np.random.default_rng(20261208); FRAC = float(os.environ.get("FRAC", "0.15"))
tr, te = [], []
for path in sorted(glob.glob(f"{DATA}/symbol=*/part-0.parquet")):
    sym = path.split("symbol=")[1].split("/")[0]
    if sym in EX: continue
    d = ds.dataset(path)
    a = d.to_table(filter=(ds.field("quote_date") >= "2017-01-01") & (ds.field("quote_date") < "2022-01-01") & (ds.field("expiry") < "2022-01-01"), columns=COLS + FEATS).to_pandas()
    tr.append(a[rng.random(len(a)) < FRAC].assign(symbol=sym))
    b = d.to_table(filter=(ds.field("quote_date") >= "2020-01-01") & (ds.field("quote_date") < "2023-01-01") & (ds.field("expiry") < "2024-01-01"), columns=COLS + FEATS).to_pandas()
    y = pd.to_datetime(b.quote_date).dt.year.values
    sel = ((y == 2020) & b.in_cells_2020.values.astype(bool)) | ((y == 2021) & b.in_cells_2021.values.astype(bool)) | ((y == 2022) & b.in_cells_2022.values.astype(bool))
    te.append(b[sel].assign(symbol=sym, year=y[sel]))
tr = pd.concat(tr, ignore_index=True); te = pd.concat(te, ignore_index=True)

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
    sd = 0.5 * (lo + hi) * np.sqrt(t); d2 = np.log(F / K) / sd - sd / 2
    return np.where(ok, np.where(call, ndtr(d2), ndtr(-d2)), np.nan)
for x in (tr, te):
    x["p_mkt"] = market(x); x["lm"] = logit(np.clip(x.p_mkt.values, 1e-6, 1 - 1e-6))
tr = tr[tr[FEATS + ["itm"]].notna().all(axis=1) & tr.p_mkt.notna()].reset_index(drop=True)
te = te[te[FEATS + ["itm"]].notna().all(axis=1) & te.p_mkt.notna()].reset_index(drop=True)
qd_tr, ex_tr = pd.to_datetime(tr.quote_date), pd.to_datetime(tr.expiry)
print("train", len(tr), "test rows by year", te.year.value_counts().sort_index().to_dict(), flush=True)

for Y in (2020, 2021, 2022):
    m_tr = (qd_tr < f"{Y}-01-01") & (ex_tr < f"{Y}-01-01"); d = tr[m_tr]; yy = d.itm.values.astype(float); t = te.year.values == Y
    for name, init in (("A", True), ("B", False)):
        t1 = time.time(); m = lgb.LGBMClassifier(**PARAMS, n_jobs=int(os.environ.get("THREADS", "3")), verbose=-1, random_state=0)
        m.fit(d[FEATS].values, yy, init_score=d.lm.values if init else None)
        raw = m.predict(te.loc[t, FEATS].values, raw_score=True)
        te.loc[t, "lz_" + name] = raw + (te.loc[t, "lm"].values if init else 0)
        print(f"fit {name} for {Y}: {len(d)} rows, {time.time()-t1:.0f}s", flush=True)

te[["symbol", "quote_date", "expiry", "type", "strike", "year", "itm", "expiry_week", "p_mkt", "lm", "lz_A", "lz_B"]].to_parquet(OUT.replace(".csv", "-preds.parquet"), index=False)
y = te.itm.values.astype(float); put = te.type.astype(str).values == "put"
def ll(lz, yy=None):
    yy = y if yy is None else yy; p = np.clip(expit(lz), 1e-15, 1 - 1e-15); return -(yy * np.log(p) + (1 - yy) * np.log(1 - p))
grid = np.round(np.arange(0, 1.0001, 0.05), 2); dev = te.year.values < 2022
alpha = {}
for name in ("A", "B"):
    for side, sm in (("put", put), ("call", ~put)):
        k = dev & sm; best = min(grid, key=lambda a: ll(te.lm.values[k] + a * (te["lz_" + name].values[k] - te.lm.values[k]), y[k]).mean())
        alpha[(name, side)] = best
print("alpha chosen on 2020-2021:", alpha, flush=True)
lmk = ll(te.lm.values); q = pd.to_datetime(te.quote_date).dt.quarter.values; w = te.expiry_week.astype(str).values
def paired(dl, k):
    g = pd.DataFrame({"d": dl[k], "w": w[k]}).groupby("w").d.agg(["sum", "size"]); n = g["size"].sum(); mu = g["sum"].sum() / n
    u = g["sum"] - mu * g["size"]; G = len(g); se = math.sqrt(G / (G - 1) * (u ** 2).sum()) / n if G > 1 else float("nan"); return mu, se
rows = []
for name in ("A", "B"):
    a = np.where(put, alpha[(name, "put")], alpha[(name, "call")])
    for lab, lz in ((name + " raw", te["lz_" + name].values), (name + " shrunk", te.lm.values + a * (te["lz_" + name].values - te.lm.values))):
        l = ll(lz)
        for Y in (2020, 2021, 2022):
            for qq in (0, 1, 2, 3, 4):
                k = (te.year.values == Y) & ((q == qq) if qq else True)
                if not k.any(): continue
                mu, se = paired(l - lmk, k)
                rows.append(dict(model=lab, year=Y, quarter=qq or "all", rows=int(k.sum()), itm=y[k].mean(), p_mkt=te.p_mkt.values[k].mean(), p_model=expit(lz[k]).mean(),
                                 ll_model=l[k].mean(), ll_market=lmk[k].mean(), diff=mu, se=se, t=mu / se if se else float("nan")))
r = pd.DataFrame(rows); r.to_csv(OUT, index=False, float_format="%.6g")
pd.set_option("display.width", 250); pd.set_option("display.max_rows", 200)
print(r.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
