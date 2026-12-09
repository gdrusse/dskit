import numpy as np, pandas as pd
from scipy.special import expit
te = pd.read_parquet("shrink-results-preds.parquet"); y = te.itm.values.astype(float); put = te.type.astype(str).values == "put"
q = pd.to_datetime(te.quote_date).dt.quarter.values
def ll(lz): p = np.clip(expit(lz), 1e-15, 1 - 1e-15); return -(y * np.log(p) + (1 - y) * np.log(1 - p))
lm = ll(te.lm.values); out = []
for a in (0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 1.0):
    d = ll(te.lm.values + np.where(put, a, 1.0) * (te.lz_A.values - te.lm.values)) - lm
    r = {"a_put": a}
    for Y in (2020, 2021, 2022):
        k = te.year.values == Y; r[str(Y)] = d[k].mean()
    qs = [d[(te.year.values == Y) & (q == qq)].mean() for Y in (2020, 2021, 2022) for qq in (1, 2, 3, 4)]
    r["worst_q"] = max(qs); r["quarters_lost"] = sum(x > 0 for x in qs); r["mean_all"] = d.mean(); out.append(r)
print(pd.DataFrame(out).to_string(index=False, float_format=lambda v: f"{v:+.4f}"))
