"""Score the 2017-2021 reselection on the flagged 2022 cells against the market and the frozen 9-feature model.

The market probability and the frozen model's prediction are taken row by row from the 2026-12-07 benchmark
(market-benchmark/rows.parquet: Black-76 N(d2) at the mid, see 2026-12-07-itm-classifier-vs-market.md); nothing
is re-priced here. The new predictions carry panel row numbers, so the panel's row order is rebuilt from the
dataset (members in manifest order, the run's read bounds, rows dropped when any panel feature or the label is
missing) to recover each row's strike; label, quote day, expiry and type must then agree, or the script stops.
Rows are matched on (symbol, quote day, expiry, type, strike). Only rows present in all three are compared.
Differences are paired per row, standard error clustered by expiry week. "hyb" is the candidate final rule from
the 2026-12-08 ad hoc tests: the market's probability for puts, the model's for calls.
usage: compare_2022.py PREDICTIONS_PARQUET PANEL_MANIFEST OUT_DIR [LABEL]
"""
import json, math, sys
import numpy as np, pandas as pd, pyarrow.dataset as ds, pyarrow.parquet as pq

PRED, MAN, OUT = sys.argv[1:4]; NAME = sys.argv[4] if len(sys.argv) > 4 else "reselect"
DATA = "/home/russell/data/index_options/derived/ml-dataset-itm/v20261207/data"
BENCH = "/home/russell/data/index_options/runs/itm-lgbm-walkforward/v20261207/market-benchmark/rows.parquet"
# final_bounds of itm-ml-window-2022.json (the panel the 2022 fit reads); expiry < 2024-01-01 keeps reads off sealed data.
BOUND = (ds.field("quote_date") >= "2017-01-01") & (ds.field("quote_date") < "2023-01-01") & (ds.field("expiry") < "2024-01-01")

man = json.load(open(MAN)); FEATS, LABEL = man["features"], man["label"]
mem = man["sources"][0]["members"]; mem = json.loads(mem.replace("'", '"')) if isinstance(mem, str) else mem
p = pq.read_table(PRED).to_pandas()
assert (p.in_cells_2022 == 1).all() and pd.to_datetime(p.quote_date).dt.year.eq(2022).all()
need = np.sort(p.row.values)
offset, parts = 0, []
for rel, _sha in mem:
    t = ds.dataset(f"{DATA}/{rel}").to_table(filter=BOUND, columns=sorted(set(["quote_date", "expiry", "type", "strike", "db"] + FEATS + [LABEL])))
    keep = np.ones(t.num_rows, bool)
    for c in FEATS + [LABEL]:
        keep &= np.isfinite(t[c].to_numpy(zero_copy_only=False).astype(float))
    idx = np.full(t.num_rows, -1, np.int64); idx[keep] = offset + np.arange(int(keep.sum())); offset += int(keep.sum())
    sel = np.nonzero(np.isin(idx, need))[0]
    if len(sel):
        d = t.select(["quote_date", "expiry", "type", "strike", "db", LABEL]).take(sel).to_pandas(); d["row"] = idx[sel]; d["symbol_ds"] = rel.split("/")[0].split("=")[1]; parts.append(d)
assert offset == man["n_rows"], (offset, man["n_rows"])
px = pd.concat(parts, ignore_index=True).rename(columns={LABEL: "itm_ds", "quote_date": "qd", "expiry": "ex", "type": "type_ds"})
m = p.merge(px, on="row", how="left")
assert m.strike.notna().all()
assert (m.itm.values == m.itm_ds.values).all() and (m.symbol.astype(str).values == m.symbol_ds.values).all()
assert (pd.to_datetime(m.quote_date).dt.date.astype(str).values == m.qd.astype(str).values).all()
assert (pd.to_datetime(m.expiry).dt.date.astype(str).values == m.ex.astype(str).values).all() and (m.type.astype(str).values == m.type_ds.values).all()

b = pd.read_parquet(BENCH); b = b[b.year == 2022]
for f in (m, b):
    f["k_qd"] = pd.to_datetime(f.quote_date).dt.date.astype(str); f["k_ex"] = pd.to_datetime(f.expiry).dt.date.astype(str)
    f["k_sym"] = f.symbol.astype(str); f["k_type"] = f.type.astype(str)
K = ["k_sym", "k_qd", "k_ex", "k_type", "strike"]
assert not m.duplicated(K).any() and not b.duplicated(K).any()
j = m[K + ["itm", "prediction", "expiry_week", "db"]].merge(b[K + ["itm", "prediction", "p_mkt"]].rename(columns={"itm": "itm_b", "prediction": "p_old"}), on=K, how="inner")
assert (j.itm.values == j.itm_b.values).all(), "label differs from the benchmark row"
print(f"new rows {len(m)}, benchmark 2022 rows {len(b)}, matched {len(j)}, market not invertible {int(j.p_mkt.isna().sum())}")
j = j[j.p_mkt.notna()]

def ll(q, y):
    q = np.clip(q, 1e-15, 1 - 1e-15); return -(y * np.log(q) + (1 - y) * np.log(1 - q))
def paired(d, w):
    g = pd.DataFrame({"d": d, "w": w}).groupby("w", observed=True).d.agg(["sum", "size"]); n = g["size"].sum(); mu = g["sum"].sum() / n
    u = g["sum"] - mu * g["size"]; G = len(g); se = math.sqrt(G / (G - 1) * (u ** 2).sum()) / n; return mu, se, mu / se
def auc(q, y):
    r = pd.Series(q).rank().values; n1 = y.sum(); n0 = len(y) - n1; return (r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)
rows = []
for grp, d in [("all", j)] + [(t, j[j.k_type == t]) for t in ("call", "put")] + [("days " + x, j[j.db.astype(str) == x]) for x in ("8-14", "15-21", "22-35", "36-60")] \
        + [(f"Q{q}", j[pd.to_datetime(j.k_qd).dt.quarter == q]) for q in (1, 2, 3, 4)]:
    if not len(d): continue
    y = d.itm.values; w = d.expiry_week.astype(str).values
    ln, lo, lm = ll(d.prediction.values, y), ll(d.p_old.values, y), ll(d.p_mkt.values, y)
    lh = np.where(d.k_type.values == "put", lm, ln)
    a, sa, ta = paired(ln - lm, w); c, sc, tc = paired(ln - lo, w); h, sh, th = paired(lh - lm, w)
    rows.append(dict(group=grp, rows=len(d), itm_rate=y.mean(), p_new=d.prediction.mean(), p_old=d.p_old.mean(), p_market=d.p_mkt.mean(),
                     ll_new=ln.mean(), ll_old=lo.mean(), ll_market=lm.mean(), new_vs_market=a, se_m=sa, t_m=ta, new_vs_old=c, se_o=sc, t_o=tc, ll_hyb=lh.mean(), hyb_vs_market=h, se_h=sh, t_h=th,
                     auc_new=auc(d.prediction.values, y), auc_old=auc(d.p_old.values, y), auc_market=auc(d.p_mkt.values, y)))
r = pd.DataFrame(rows); r.to_csv(f"{OUT}/compare-2022-{NAME}.csv", index=False, float_format="%.6g")
pd.set_option("display.width", 250); print(r.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
