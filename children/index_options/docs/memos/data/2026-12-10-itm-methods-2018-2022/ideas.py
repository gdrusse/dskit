"""Frozen ITM-probability methods D1-D13 (see methods.md, written before any score), one scoring year per call.
usage: ideas.py TRAIN_PREDS SCORE_PREDS YEAR OUT_DIR
  TRAIN_PREDS  flagged rows with outcomes used for fitting (dev-preds.parquet)
  SCORE_PREDS  file holding the rows of quote year YEAR to score (may be the same file)
Columns needed: symbol, quote_date, expiry, type, year, itm, expiry_week, lm, lz_A.
Walk-forward: fits use only rows with expiry < YEAR-01-01 (monthly settings: expiry < first day of the quote month,
which may include rows of SCORE_PREDS already expired). With no usable earlier rows (under 1,000 per type) every
fitted piece keeps its prior: recal = market, shares = locked 1.0 / 0.2, offsets = 0; the output says so.
Writes OUT_DIR/cells-YEAR.csv (loss sums per method, expiry week, type, quarter) and fits-YEAR.txt; summarize.py reads them.
"""
import sys, os
os.environ.setdefault("OMP_NUM_THREADS", "4"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "4")
import numpy as np, pandas as pd, pyarrow.dataset as ds
from scipy.special import expit, ndtri, ndtr, log_ndtr
from scipy.optimize import minimize
from sklearn.isotonic import IsotonicRegression

TRAIN, SCORE, YEAR, OUT = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
COLS = ["symbol", "quote_date", "expiry", "type", "year", "itm", "expiry_week", "lm", "lz_A"]
BOUND = (ds.field("expiry") < "2024-01-01") & (ds.field("quote_date") < f"{YEAR + 1}-01-01")  # date bound at the read
rd = lambda p: ds.dataset(p).to_table(filter=BOUND, columns=COLS).to_pandas()
te = rd(TRAIN).assign(src=0)
if os.path.realpath(SCORE) != os.path.realpath(TRAIN):
    te = pd.concat([te[te.year < YEAR], rd(SCORE).assign(src=1)], ignore_index=True)
assert te.expiry.max() < "2024-01-01"
qd = pd.to_datetime(te.quote_date).values; ex = pd.to_datetime(te.expiry).values
y = te.itm.values.astype(float); put = te.type.astype(str).values == "put"; yr = te.year.values
lm = te.lm.values; f = te.lz_A.values - lm; N = len(te)
T = (ex - qd).astype("timedelta64[D]").astype(float) / 365.0; sT = np.sqrt(T); s = np.where(put, -1.0, 1.0)
qtr = pd.DatetimeIndex(qd).quarter.values; mon = pd.DatetimeIndex(qd).month.values
pm = expit(lm); lnp, ln1p = np.log(pm), np.log1p(-pm); zq = ndtri(pm)
sym = pd.factorize(te.symbol.astype(str).values + np.where(put, "|p", "|c"))[0]
clu = pd.factorize(te.symbol.astype(str).values + "|" + te.expiry.astype(str).values + np.where(put, "|p", "|c"))[0]
A = np.where(put, 0.2, 1.0); one = np.ones(N); MINROWS = 1000
tm = yr == YEAR; cut = np.datetime64(f"{YEAR}-01-01"); tr = ex < cut
assert tm.any() and (yr[tr] < YEAR).all() and (pd.DatetimeIndex(qd[tm]).year == YEAR).all()
log = [("rows scored", int(tm.sum()), "earlier rows", int(tr.sum()))]

def ok(k): return k.sum() >= MINROWS and 0 < y[k].sum() < k.sum()
def irls(X, t, w=None, off=None, b0=None, it=50):
    b = np.zeros(X.shape[1]) if b0 is None else np.array(b0, float); off = 0.0 if off is None else off
    for _ in range(it):
        p = expit(X @ b + off); g = p - t; h = p * (1 - p)
        if w is not None: g = g * w; h = h * w
        step = np.linalg.solve(X.T @ (X * h[:, None]) + 1e-9 * np.eye(len(b)), X.T @ g); b -= step
        if np.abs(step).max() < 1e-9: break
    return b
def probit_fit(X, t, b0):
    nll = lambda b: -(t * log_ndtr(X @ b) + (1 - t) * log_ndtr(-(X @ b))).mean()
    return minimize(nll, b0, method="BFGS", options=dict(maxiter=200, gtol=1e-7)).x
def plogit(p): p = np.clip(p, 1e-12, 1 - 1e-12); return np.log(p / (1 - p))
def fit_recal(k0, w=None):
    out = {}
    for side in (False, True):
        k = k0 & (put == side)
        out[side] = irls(np.c_[one[k], lm[k]], y[k], None if w is None else w[k], b0=[0, 1]) if ok(k) else np.array([0.0, 1.0])
    return out
def apply_recal(name, mask, b):
    for side in (False, True):
        k = mask & (put == side); Z[name][k] = b[side][0] + b[side][1] * lm[k]
fmt = lambda b: {("put" if k else "call"): np.round(v, 4).tolist() for k, v in b.items()}

names = ["recal", "kernel", "kernel_b2", "recal_tenor", "beta", "recal_tr2y", "recal_ew1y", "recal_mon", "recal_mon12", "stack",
         "recal_sym", "isotonic", "shares_wf", "recal_pooled"]
Z = {"market": lm.copy(), "rule": lm + A * f}
for n in names: Z[n] = lm.copy()
Z["stack"] = Z["rule"].copy(); Z["shares_wf"] = Z["rule"].copy()
fitted = ok(tr & put) and ok(tr & ~put)
log.append(("yearly fits", "FITTED on earlier rows" if fitted else "NO USABLE EARLIER ROWS: priors used (recal = market, shares locked, offsets 0)"))
if fitted:
    b = fit_recal(tr); apply_recal("recal", tm, b); log.append(("recal b0, b1", fmt(b)))
    Xk = np.c_[zq, s * sT]; bk = probit_fit(Xk[tr], y[tr], [1.0, 0.0]); Z["kernel"][tm] = plogit(ndtr(Xk[tm] @ bk)); log.append(("kernel b, lam", bk.round(4).tolist()))
    Xk = np.c_[zq * (~put), zq * put, s * sT]; bk = probit_fit(Xk[tr], y[tr], [1.0, 1.0, 0.0]); Z["kernel_b2"][tm] = plogit(ndtr(Xk[tm] @ bk)); log.append(("kernel_b2 b_call, b_put, lam", bk.round(4).tolist()))
    for side in (False, True):
        k = tr & (put == side); m = tm & (put == side); lab = "put" if side else "call"
        bb = irls(np.c_[one[k], lm[k], sT[k]], y[k], b0=[0, 1, 0]); Z["recal_tenor"][m] = bb[0] + bb[1] * lm[m] + bb[2] * sT[m]; log.append(("recal_tenor " + lab, bb.round(4).tolist()))
        bb = irls(np.c_[one[k], lnp[k], -ln1p[k]], y[k], b0=[0, 1, 1]); Z["beta"][m] = bb[0] + bb[1] * lnp[m] - bb[2] * ln1p[m]; log.append(("beta c, a, b " + lab, bb.round(4).tolist()))
        bb = irls(np.c_[one[k], lm[k], f[k]], y[k], b0=[0, 1, A[k][0]]); Z["stack"][m] = bb[0] + bb[1] * lm[m] + bb[2] * f[m]; log.append(("stack " + lab, bb.round(4).tolist()))
        bb = irls(f[k][:, None], y[k], off=lm[k], b0=[A[k][0]]); Z["shares_wf"][m] = lm[m] + bb[0] * f[m]; log.append(("shares_wf " + lab, bb.round(4).tolist()))
        iso = IsotonicRegression(y_min=1e-4, y_max=1 - 1e-4, out_of_bounds="clip").fit(pm[k], y[k]); Z["isotonic"][m] = plogit(np.clip(iso.predict(pm[m]), 1e-4, 1 - 1e-4))
    bb = irls(np.c_[one[tr], lm[tr]], y[tr], b0=[0, 1]); Z["recal_pooled"][tm] = bb[0] + bb[1] * lm[tm]; log.append(("recal_pooled", bb.round(4).tolist()))
    b2 = fit_recal(tr & (ex >= np.datetime64(f"{YEAR - 2}-01-01"))); apply_recal("recal_tr2y", tm, b2); log.append(("recal_tr2y", fmt(b2)))
    age = (cut - ex).astype("timedelta64[D]").astype(float) / 365.0; b3 = fit_recal(tr, np.where(tr, 0.5 ** np.clip(age, 0, None), 0.0)); apply_recal("recal_ew1y", tm, b3); log.append(("recal_ew1y", fmt(b3)))
    base = np.where(put, b[True][0] + b[True][1] * lm, b[False][0] + b[False][1] * lm)
    deff = tr.sum() / len(np.unique(clu[tr])); kappa = 1 / 0.5 ** 2; G = sym.max() + 1; d = np.zeros(G)
    for _ in range(30):
        p = expit(base[tr] + d[sym[tr]]); g = np.bincount(sym[tr], p - y[tr], G) / deff + kappa * d; h = np.bincount(sym[tr], p * (1 - p), G) / deff + kappa; d -= g / h
    Z["recal_sym"][tm] = base[tm] + d[sym[tm]]; log.append(("recal_sym design effect, sd of offsets", [round(float(deff), 1), round(float(d[np.unique(sym[tr])].std()), 4)]))
nm = 0
for M in range(1, 13):
    mc = np.datetime64(f"{YEAR}-{M:02d}-01"); mm = tm & (mon == M)
    if not mm.any(): continue
    b = fit_recal(ex < mc); apply_recal("recal_mon", mm, b); nm += any(v[1] != 1.0 or v[0] != 0.0 for v in b.values())
    apply_recal("recal_mon12", mm, fit_recal((ex < mc) & (ex >= mc - np.timedelta64(365, "D"))))
log.append(("monthly settings: months with a fitted recalibration", nm))
Z["recal_half"] = lm + 0.5 * (Z["recal"] - lm)
Z["recal+rule"] = Z["recal"] + A * f; Z["half+rule"] = Z["recal_half"] + A * f
Z["pool_logit"] = 0.5 * (Z["rule"] + Z["recal"])
ll = lambda z: (y * np.logaddexp(0, -z) + (1 - y) * np.logaddexp(0, z))[tm]
L = {n: ll(z) for n, z in Z.items()}
pp = np.clip(0.5 * expit(Z["rule"][tm]) + 0.5 * expit(Z["recal"][tm]), 1e-15, 1 - 1e-15); L["pool_lin"] = -(y[tm] * np.log(pp) + (1 - y[tm]) * np.log(1 - pp))
ORDER = ["market", "recal", "rule", "kernel", "kernel_b2", "recal_tenor", "beta", "recal_half", "recal_tr2y", "recal_ew1y", "recal_mon", "recal_mon12",
         "stack", "recal+rule", "half+rule", "pool_lin", "pool_logit", "recal_sym", "isotonic", "shares_wf", "recal_pooled"]
key = pd.DataFrame({"expiry_week": te.expiry_week.astype(str).values[tm], "type": np.where(put[tm], "put", "call"), "quarter": qtr[tm]})
g = key.assign(n=1.0, itm=y[tm], **{n: L[n] for n in ORDER}).groupby(["expiry_week", "type", "quarter"], as_index=False).sum()
g.insert(0, "year", YEAR); g["fitted"] = int(fitted); g.to_csv(f"{OUT}/cells-{YEAR}.csv", index=False, float_format="%.10g")
with open(f"{OUT}/fits-{YEAR}.txt", "w") as fh:
    for l in log: fh.write(repr(l) + "\n")
print(YEAR, log[0], log[1], flush=True)
