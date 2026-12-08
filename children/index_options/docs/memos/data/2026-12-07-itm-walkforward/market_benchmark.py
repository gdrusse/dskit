"""Benchmark the yearly ITM classifier against the market's own in-the-money probability, row by row.

For each scored row (the predictions of the four yearly runs), the market probability is the Black-76
risk-neutral probability of finishing in the money at the option's mid quote:
    forward F = spot * growth (growth = exp(rate * t / 365), the dataset's financing factor; no dividend term),
    sigma = black76_implied_vol(type, mid, F, strike, t/365, rate)   (dskit.pipeline.option_pricing),
    p_mkt = N(d2) for a call, N(-d2) for a put, d2 = (ln(F/K) - sigma^2 t/2) / (sigma sqrt(t)).
A row whose mid cannot be inverted (at or below intrinsic, or outside the volatility bracket) is left out of
BOTH scores and counted; nothing is filled.

Rows are matched to the panel by rebuilding the panel's row order (members in manifest order, the same date
bounds, the same missing-drop rule over the 10 panel features and the label) and checked: the panel's label,
quote day, expiry and z must equal the dataset's on every scored row, or the script stops.
usage: market_benchmark.py OUT_DIR
"""
import glob, json, math, sys
import numpy as np, pandas as pd, pyarrow.dataset as ds, pyarrow.parquet as pq
from dskit.pipeline.option_pricing import black76_implied_vol

OUT = sys.argv[1]
W = "/home/russell/data/index_options/runs/itm-lgbm-walkforward/v20261207"
DATA = "/home/russell/data/index_options/derived/ml-dataset-itm/v20261207/data"
PAN = glob.glob("/mnt/d/survivorship-20261201/ml-plan-20261204/panels-v20261207/84b3*/")[0]
man = json.load(open(PAN + "manifest.json"))
members = [m[0] for m in json.loads(man["sources"][0]["members"].replace("'", '"'))] if isinstance(man["sources"][0]["members"], str) else [m[0] for m in man["sources"][0]["members"]]
FEATS = man["features"]; LABEL = man["label"]
BOUND = (ds.field("quote_date") >= "2017-01-01") & (ds.field("quote_date") < "2024-01-01") & (ds.field("expiry") < "2024-01-01")
COLS = ["quote_date", "expiry", "type", "strike", "spot", "mid", "growth", "actual_calendar_dte", "z", "itm"]

preds = {}
for y in (2020, 2021, 2022, 2023):
    rd = glob.glob(f"{W}/w{y}/s6-final/runs/*/")[0]
    p = pq.read_table(rd + "artifacts/val_logloss/predictions.parquet").to_pandas()
    p["year"] = y; preds[y] = p
allp = pd.concat(preds.values(), ignore_index=True)
need = np.sort(allp["row"].unique())

# Rebuild the panel row index and pull the pricing columns for the scored rows only.
offset = 0; parts = []
for rel in members:
    t = ds.dataset(f"{DATA}/{rel}").to_table(filter=BOUND, columns=sorted(set(COLS + FEATS + [LABEL])))
    keep = np.ones(t.num_rows, bool)
    for c in FEATS + [LABEL]:
        a = t[c].to_numpy(zero_copy_only=False).astype(float)
        keep &= np.isfinite(a)
    idx = np.full(t.num_rows, -1, np.int64); idx[keep] = offset + np.arange(int(keep.sum())); offset += int(keep.sum())
    lo, hi = np.searchsorted(need, [idx[keep].min() if keep.any() else 0, offset])
    want = need[lo:hi]
    if len(want):
        sel = np.nonzero(np.isin(idx, want))[0]
        df = t.select(COLS).take(sel).to_pandas(); df["row"] = idx[sel]; parts.append(df)
assert offset == man["n_rows"], (offset, man["n_rows"])
px = pd.concat(parts, ignore_index=True)
m = allp.merge(px, on="row", how="left", suffixes=("", "_ds"))
assert m.strike.notna().all(), "scored row not found in the dataset"
assert (m.itm.values == m.itm_ds.values).all(), "label mismatch"
assert (pd.to_datetime(m.quote_date).dt.date.astype(str).values == m.quote_date_ds.values).all(), "quote day mismatch"
assert (pd.to_datetime(m.expiry).dt.date.astype(str).values == m.expiry_ds.values).all(), "expiry mismatch"
assert (m.type.astype(str).values == m.type_ds.values).all(), "type mismatch"
zp = np.load(PAN + "features.npy", mmap_mode="r")[:, FEATS.index("z")]
assert np.allclose(np.asarray(zp[m.row.values]), m.z.values.astype(np.float32), rtol=0, atol=1e-6), "z mismatch"

# Market probability.
t_years = m.actual_calendar_dte.values / 365.0
rate = np.log(m.growth.values) / t_years
fwd = m.spot.values * m.growth.values
pm = np.full(len(m), np.nan)
for i in range(len(m)):
    v = black76_implied_vol(m.type_ds.values[i], float(m.mid.values[i]), float(fwd[i]), float(m.strike.values[i]), float(t_years[i]), float(rate[i]))
    if v is None: continue
    sd = v * math.sqrt(t_years[i]); d2 = math.log(fwd[i] / m.strike.values[i]) / sd - sd / 2
    pm[i] = 0.5 * math.erfc(-d2 / math.sqrt(2)) if m.type_ds.values[i] == "call" else 0.5 * math.erfc(d2 / math.sqrt(2))
m["p_mkt"] = pm
m[["year", "row", "symbol", "type", "db", "expiry_week", "quote_date", "expiry", "strike", "spot", "mid", "itm", "prediction", "p_mkt"]].to_parquet(f"{OUT}/rows.parquet", index=False)

CLIP = 1e-15
def ll(p, y):
    q = np.clip(p, CLIP, 1 - CLIP); return -(y * np.log(q) + (1 - y) * np.log(1 - q))
def paired(d, weeks):
    g = pd.DataFrame({"d": d, "w": weeks}).groupby("w", observed=True).d.agg(["sum", "size"])
    n = g["size"].sum(); mean = g["sum"].sum() / n
    u = g["sum"] - mean * g["size"]; G = len(g)
    se = math.sqrt(G / (G - 1) * (u ** 2).sum()) / n
    return mean, se, mean / se, G
def auc(p, y):
    r = pd.Series(p).rank().values; n1 = y.sum(); n0 = len(y) - n1
    return (r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)
out = []
def summarise(d, year, grp):
    ok = d.p_mkt.notna().values; e = d[ok]; yv = e.itm.values
    lm, lc = ll(e.p_mkt.values, yv), ll(e.prediction.values, yv)
    br_m, br_c = (e.p_mkt.values - yv) ** 2, (e.prediction.values - yv) ** 2
    mean, se, t, G = paired(lc - lm, e.expiry_week.astype(str).values)
    bm, bse, bt, _ = paired(br_c - br_m, e.expiry_week.astype(str).values)
    return dict(year=year, group=grp, rows=len(d), excluded=int((~ok).sum()), itm_rate=yv.mean(),
                p_model=e.prediction.mean(), p_market=e.p_mkt.mean(), logloss_model=lc.mean(), logloss_market=lm.mean(),
                diff=mean, se=se, t=t, weeks=G, brier_model=br_c.mean(), brier_market=br_m.mean(), brier_t=bt,
                auc_model=auc(e.prediction.values, yv), auc_market=auc(e.p_mkt.values, yv))
for y in (2020, 2021, 2022, 2023):
    d = m[m.year == y]; out.append(summarise(d, y, "all"))
    for tp in ("call", "put"): out.append(summarise(d[d.type_ds == tp], y, tp))
    for db in ("8-14", "15-21", "22-35", "36-60"): out.append(summarise(d[d.db.astype(str) == db], y, "days " + db))
r = pd.DataFrame(out); r.to_csv(f"{OUT}/market-benchmark.csv", index=False, float_format="%.6g")
pd.set_option("display.width", 250)
print(r.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
