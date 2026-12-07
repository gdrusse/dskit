"""Per-cell scores of the yearly frozen fits: one row per (year, flagged cell). Reads only predictions (2020-2023) and cell-test rows."""
import json, glob, sys, numpy as np, pandas as pd, pyarrow.parquet as pq
W = "/home/russell/data/index_options/runs/itm-lgbm-walkforward/v20261207"
S1 = "/mnt/d/survivorship-20261201/ml-plan-20261204/runs/stage1-json"
PAN = glob.glob("/mnt/d/survivorship-20261201/ml-plan-20261204/panels-v20261207/84b3*/")[0]
feat = np.load(PAN + "features.npy", mmap_mode="r"); man = json.load(open(PAN + "manifest.json")); zi = man["features"].index("zb")
out = []; summ = []
for y in (2020, 2021, 2022, 2023):
    rd = glob.glob(f"{W}/w{y}/s6-final/runs/*/")[0]
    carry = json.load(open(rd + "carry.json"))
    p = pq.read_table(rd + "artifacts/val_logloss/predictions.parquet").to_pandas()
    assert p.quote_date.min().year == y and p.quote_date.max().year == y and (p[f"in_cells_{y}"] == 1).all()
    assert str(p.expiry.max()) < "2024-01-01"
    p["zb"] = np.asarray(feat[np.sort(p.row.values), zi])[np.argsort(np.argsort(p.row.values))].round(2)
    q = p.prediction.clip(1e-15, 1 - 1e-15); p["ll"] = -(p.itm * np.log(q) + (1 - p.itm) * np.log(1 - q)); p["br"] = (p.prediction - p.itm) ** 2
    p["cell"] = p.type.astype(str) + "|" + p.db.astype(str) + "|" + p.zb.map(lambda v: f"{v:.2f}")
    g = p.groupby(["symbol", "cell"], observed=True).agg(rows=("ll", "size"), itm_rate=("itm", "mean"), mean_prob=("prediction", "mean"), logloss=("ll", "mean"), brier=("br", "mean")).reset_index()
    fl = pd.DataFrame([json.loads(l) for l in open(f"{S1}/w{y}/flagged-cells.jsonl")])
    fl = fl[["symbol", "cell", "value_field", "mean", "t", "p_block", "n_rows"]].rename(columns={"value_field": "side", "mean": "test_mean", "t": "test_t", "p_block": "test_p", "n_rows": "test_bets"})
    m = fl.merge(g, on=["symbol", "cell"], how="outer", indicator=True)
    assert (m._merge != "right_only").all(), "scored a cell that was not flagged"
    m.insert(0, "year", y); out.append(m.drop(columns="_merge"))
    base = p.itm.mean(); ent = -(base * np.log(base) + (1 - base) * np.log(1 - base))
    v = carry["val_logloss"]["metrics"]; t = carry["train_logloss"]["metrics"]
    assert abs(p.ll.mean() - v["logloss"]) < 1e-9 and len(p) == v["n"]
    wk = p.groupby("expiry_week", observed=True).ll.agg(["sum", "size"])
    summ.append(dict(year=y, flagged=len(fl), scored_cells=int((m._merge == "both").sum()), stocks=fl.symbol.nunique(), fit_rows=int(carry["model"]["metrics"]["n_rows"]), rows=len(p), weeks=len(wk),
                     itm_rate=base, mean_prob=p.prediction.mean(), logloss=v["logloss"], const_logloss=ent, brier=v["brier"], auc=v["auc"], train_logloss=t["logloss"], train_itm=t["base_rate"], train_rows=int(t["n"])))
    for k, lab in (("type", "type"), ("db", "db"), ("zb", "zb")):
        for key, d in p.groupby(k, observed=True):
            summ.append(dict(year=y, by=lab, key=str(key), cells=d.groupby(["symbol", "cell"], observed=True).ngroups, rows=len(d), itm_rate=d.itm.mean(), mean_prob=d.prediction.mean(), logloss=d.ll.mean()))
df = pd.concat(out); df.to_csv(sys.argv[1], index=False, float_format="%.6g")
pd.set_option("display.width", 250); pd.set_option("display.max_rows", 200)
s = pd.DataFrame(summ); print(s[s.by.isna()].drop(columns=["by", "key", "cells"]).to_string(index=False)); print(s[s.by.notna()][["year", "by", "key", "cells", "rows", "itm_rate", "mean_prob", "logloss"]].to_string(index=False))
print(len(df), "cell rows")
