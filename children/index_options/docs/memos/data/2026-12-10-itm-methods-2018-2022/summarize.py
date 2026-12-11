"""Tables from the cells-YEAR.csv files of ideas.py. usage: summarize.py OUT_DIR YEAR [YEAR ...]
Log loss minus market (negative = better). Year-equal means; standard errors clustered by expiry week (a week that
spans two quote years is one cluster). Quarters are quote quarters."""
import sys, numpy as np, pandas as pd
OUT, YEARS = sys.argv[1], [int(v) for v in sys.argv[2:]]
c = pd.concat([pd.read_csv(f"{OUT}/cells-{Y}.csv") for Y in YEARS], ignore_index=True)
ORDER = [k for k in c.columns if k not in ("year", "expiry_week", "type", "quarter", "n", "itm", "fitted")]
def mean_se(col, ref, k, years):
    x = c[k & c.year.isin(years)]; g = np.zeros(0); mu = 0.0; parts = []
    for Y in years:
        q = x[x.year == Y]; nY = q.n.sum(); m = (q[col].sum() - q[ref].sum()) / nY; mu += m / len(years)
        parts.append(pd.Series(((q[col] - q[ref]) - m * q.n).values / (len(years) * nY), index=q.expiry_week.values))
    g = pd.concat(parts).groupby(level=0).sum(); G = len(g)
    return mu, float(np.sqrt(G / (G - 1) * (g ** 2).sum()))
allk = pd.Series(True, index=c.index); isc = c.type == "call"; rows = []
sets = [(f"{str(a)[2:]}-{str(YEARS[-1])[2:]}", [Y for Y in YEARS if Y >= a]) for a in (YEARS[0], YEARS[0] + 1, YEARS[0] + 2) if a <= YEARS[-1]] if len(YEARS) > 1 else [(str(YEARS[0]), YEARS)]
for n in ORDER:
    r = {"cand": n}
    for Y in YEARS:
        for lab, k in (("", allk), ("c", isc), ("p", ~isc)):
            q = c[k & (c.year == Y)]; r[f"{Y}{lab}"] = (q[n].sum() - q.market.sum()) / q.n.sum()
    for lab, ys in sets:
        r["m" + lab], r["se" + lab] = mean_se(n, "market", allk, ys)
        r["c" + lab], r["sec" + lab] = mean_se(n, "market", isc, ys); r["p" + lab], r["sep" + lab] = mean_se(n, "market", ~isc, ys)
        r["vsrule" + lab], r["sevsrule" + lab] = mean_se(n, "rule", allk, ys); r["vsrecal" + lab], r["sevsrecal" + lab] = mean_se(n, "recal", allk, ys)
        q = c[c.year.isin(ys)].assign(_d=c[n] - c.market).groupby(["year", "quarter"])[["_d", "n"]].sum(); v = q["_d"] / q["n"]
        r["worst" + lab] = v.max(); r["lost" + lab] = int((v > 0).sum()); r["nq" + lab] = len(v)
    rows.append(r)
R = pd.DataFrame(rows); R.to_csv(f"{OUT}/results.csv", index=False, float_format="%.6g")
q = c.groupby(["year", "quarter"])[ORDER + ["n"]].sum(); Q = q[ORDER].sub(q.market, axis=0).div(q.n, axis=0); Q.T.to_csv(f"{OUT}/quarters.csv", float_format="%.6g")
pd.set_option("display.width", 320); pd.set_option("display.max_columns", 100); fm = lambda v: f"{v:+.4f}"
labs = [l for l, _ in sets]
print("fitted flag by year:", c.groupby("year").fitted.first().to_dict())
print(R[["cand"] + [str(Y) for Y in YEARS] + [k + l for l in labs for k in ("m", "se")] + [k + l for l in labs for k in ("worst", "lost")]].to_string(index=False, float_format=fm))
print(R[["cand"] + [f"{Y}{t}" for Y in YEARS for t in "cp"] + [k + l for l in labs for k in ("c", "p")]].to_string(index=False, float_format=fm))
print(R[["cand"] + [k + l for l in labs for k in ("vsrule", "sevsrule", "vsrecal", "sevsrecal")]].to_string(index=False, float_format=fm))
