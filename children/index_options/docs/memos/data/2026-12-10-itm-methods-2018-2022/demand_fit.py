"""DEMAND VARIANT (2026-12-11, fixed before any score): model A plus three demand / friction inputs from the
literature check (Boyer-Vorkink lottery demand, Goyal-Saretto volatility gap): log spot price, skewness of the 22
lagged daily returns, ln(implied vol / annualised rv_22). Everything else as below; STAGE=dev only.
Original header: Fits for the locked ITM rule's validation plan (owner 2026-12-09, memo 2026-12-09-itm-final-rule-decision.md).
FROZEN before any fit: model A (init_score = logit p_mkt), 46 features, setting sobol_03 (choice-hpo.json), 15% row
sample, seed 20261208, random_state 0: exactly the variant whose predictions the rule was chosen on (adhoc_shrink.py).
STAGE=dev : folds 2018-2022, fit on rows with quote and expiry before Y. 2020-2022 must reproduce the saved predictions.
            2018 and 2019 have no cell test of their own: they are scored on in_cells_2020, which was flagged on
            2017-2019, so those two years favour a larger correction. Reported with and without them.
STAGE=2023: one fold, fit before 2023, predict 2023's in_cells_2023 rows that expire before 2024.
usage: STAGE=dev validate_fit.py DATA_DIR FEATURES_JSON HPO_JSON EXCLUDE_CSV OUT_PARQUET
"""
import csv, glob, json, os, sys, time
import numpy as np, pandas as pd, pyarrow.dataset as ds, lightgbm as lgb
from scipy.special import ndtr, logit

DATA, FJ, HJ, XC, OUT = sys.argv[1:6]; STAGE = os.environ["STAGE"]
FEATS = json.load(open(FJ))["features_selected"]; PARAMS = json.load(open(HJ))["lgbm_tuned"]
assert len(FEATS) == 46 and PARAMS["n_estimators"] == 671, "not the frozen variant"
EX = {r["symbol"] for r in csv.DictReader(open(XC))}
YEARS = {"dev": (2018, 2019, 2020, 2021, 2022), "2023": (2023,)}[STAGE]
CELL = {2018: "in_cells_2020", 2019: "in_cells_2020", 2020: "in_cells_2020", 2021: "in_cells_2021", 2022: "in_cells_2022", 2023: "in_cells_2023"}
END = f"{YEARS[-1]}-01-01"  # last training cut
COLS = ["quote_date", "expiry", "type", "strike", "spot", "mid", "growth", "actual_calendar_dte", "itm", "expiry_week"] + sorted({CELL[y] for y in YEARS})
rng = np.random.default_rng(20261208); tr, te = [], []
for path in sorted(glob.glob(f"{DATA}/symbol=*/part-0.parquet")):
    sym = path.split("symbol=")[1].split("/")[0]
    if sym in EX: continue
    d = ds.dataset(path)
    a = d.to_table(filter=(ds.field("quote_date") >= "2017-01-01") & (ds.field("quote_date") < END) & (ds.field("expiry") < END), columns=COLS + FEATS).to_pandas()
    tr.append(a[rng.random(len(a)) < 0.15].assign(symbol=sym))
    b = d.to_table(filter=(ds.field("quote_date") >= f"{YEARS[0]}-01-01") & (ds.field("quote_date") < f"{YEARS[-1]+1}-01-01") & (ds.field("expiry") < "2024-01-01"), columns=COLS + FEATS).to_pandas()
    y = pd.to_datetime(b.quote_date).dt.year.values; sel = np.zeros(len(b), bool)
    for Y in YEARS: sel |= (y == Y) & b[CELL[Y]].values.astype(bool)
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
    x["iv"] = np.where(ok, 0.5 * (lo + hi), np.nan)
    return np.where(ok, np.where(call, ndtr(d2), ndtr(-d2)), np.nan)
for x in (tr, te):
    x["p_mkt"] = market(x); x["lm"] = logit(np.clip(x.p_mkt.values, 1e-6, 1 - 1e-6))
LAGS = [f"ret_lag_{i}" for i in range(22)]; assert set(LAGS) <= set(FEATS)
for x in (tr, te):
    r = x[LAGS].values.astype(float); z = r - r.mean(axis=1, keepdims=True)
    with np.errstate(all="ignore"):
        x["dm_skew"] = (z ** 3).mean(axis=1) / (z ** 2).mean(axis=1) ** 1.5; x["dm_logspot"] = np.log(x.spot.values); x["dm_vrp"] = np.log(x.iv.values / (x.rv_22.values * np.sqrt(252.0)))
    x[["dm_skew", "dm_vrp"]] = x[["dm_skew", "dm_vrp"]].replace([np.inf, -np.inf], np.nan)
BASE = list(FEATS); FEATS = FEATS + ["dm_logspot", "dm_skew", "dm_vrp"]
keep = lambda x: x[x[FEATS + ["itm"]].notna().all(axis=1) & x.p_mkt.notna()].reset_index(drop=True)
n_tr, n_te = len(tr), len(te); tr, te = keep(tr), keep(te)
print("excluded stocks", len(EX), "train", n_tr, "->", len(tr), "test", n_te, "->", len(te), te.year.value_counts().sort_index().to_dict(), flush=True)
qd, ex = pd.to_datetime(tr.quote_date), pd.to_datetime(tr.expiry)
for Y in YEARS:
    d = tr[(qd < f"{Y}-01-01") & (ex < f"{Y}-01-01")]; t = te.year.values == Y; t1 = time.time()
    m = lgb.LGBMClassifier(**PARAMS, n_jobs=int(os.environ.get("THREADS", "8")), verbose=-1, random_state=0)
    m.fit(d[FEATS].values, d.itm.values.astype(float), init_score=d.lm.values)
    te.loc[t, "lz_A"] = m.predict(te.loc[t, FEATS].values, raw_score=True) + te.loc[t, "lm"].values
    print(Y, "gain share of the three:", dict(zip(FEATS[-3:], np.round(m.booster_.feature_importance("gain")[-3:] / m.booster_.feature_importance("gain").sum(), 4))), flush=True)
    print(f"fit {Y}: {len(d)} rows, {time.time()-t1:.0f}s", flush=True)
te[["symbol", "quote_date", "expiry", "type", "strike", "year", "itm", "expiry_week", "p_mkt", "lm", "lz_A"]].to_parquet(OUT, index=False)
print("done", flush=True)
