"""Stage decisions of the ITM classifier procedure (Path A0013), the rules used for the 2017-2019 window.

Every comparison is on the masked validation rows of all folds pooled (mask = the window's scored-cells key),
paired row by row, with the standard error clustered by expiry week. Pick rule: best overall (lowest pooled
mean log loss), not the simplest within one standard error (owner, 2026-12-06).
usage: decide.py STEP ROOT CONFIGS OUT_DIR   (STEP: hpo | order | features | hpo2 | final)
"""
import glob, json, math, os, sys
import numpy as np, pyarrow.parquet as pq

STEP, R, C, OUT = sys.argv[1:5]
MASK, FOLDS = "in_cells_2022", 9


def lane(d):
    parts = []
    for p in sorted(glob.glob(os.path.join(d, "**/cv/runs/*/artifacts/val_logloss/predictions.parquet"), recursive=True)):
        t = pq.read_table(p, columns=["row", "fold", "expiry_week", "itm", "prediction", MASK]).to_pandas()
        t = t[t[MASK] == 1]
        q = np.clip(t.prediction.values, 1e-15, 1 - 1e-15); y = t.itm.values
        parts.append((t.fold.values.astype(np.int64) * 10**10 + t.row.values, t.expiry_week.astype(str).values, -(y * np.log(q) + (1 - y) * np.log(1 - q))))
    if len(parts) != FOLDS:
        return None
    k = np.concatenate([a for a, _, _ in parts]); o = np.argsort(k)
    return k[o], np.concatenate([b for _, b, _ in parts])[o], np.concatenate([c for _, _, c in parts])[o]


def table(dirs):
    lanes = {n: lane(d) for n, d in dirs.items()}
    bad = [n for n, v in lanes.items() if v is None]
    if bad:
        raise SystemExit(f"lanes without {FOLDS} folds: {bad}")
    ref = next(iter(lanes.values()))[0]
    for n, v in lanes.items():
        if not np.array_equal(v[0], ref):
            raise SystemExit(f"{n}: rows differ")
    mean = {n: v[2].mean() for n, v in lanes.items()}
    best = min(mean, key=mean.get)
    _, inv = np.unique(lanes[best][1], return_inverse=True); n = len(inv)
    rows = []
    for name in sorted(mean, key=mean.get):
        d = lanes[name][2] - lanes[best][2]; db = d.mean()
        se = math.sqrt((np.bincount(inv, weights=d - db) ** 2).sum()) / n
        rows.append({"lane": name, "logloss": mean[name], "diff_vs_best": db, "se": se, "t": db / se if se else 0.0})
    return best, rows, lanes, n, int(inv.max() + 1)


def subdirs(root):
    return {os.path.basename(p): p for p in sorted(glob.glob(os.path.join(root, "*"))) if os.path.isdir(p) and os.path.basename(p) not in ("logs", "lane_args")}


def dump(name, obj):
    json.dump(obj, open(os.path.join(OUT, name), "w"), indent=1); open(os.path.join(OUT, name), "a").write("\n")


def show(best, rows, n, w):
    print(f"rows {n}, expiry weeks {w}, best {best}")
    for r in rows:
        print(f"{r['lane']:24s} logloss {r['logloss']:.5f}  diff {r['diff_vs_best']:+.5f}  se {r['se']:.5f}  t {r['t']:+.2f}")


bayes = json.load(open(os.path.join(C, "workflow-itm-lightgbm-bayes.json")))["args"]
if STEP == "hpo":
    best, rows, _, n, w = table(subdirs(os.path.join(R, "s2a-hpo"))); show(best, rows, n, w)
    dump("table-s2a-hpo.json", rows)
    dump("choice-hpo.json", {"notes": f"Reselection 2017-2021, round 1 (17 settings, 49 features, 9 folds, mask {MASK}): best overall pooled masked validation log loss = {best}.", "lgbm_tuned": bayes["lgbm"][best], "round1_best": best})
elif STEP == "order":
    m = json.load(open(os.path.join(C, "workflow-itm-lgbm-s3a-blocks.json")))["args"]
    blocks = {k: v for k, v in m["blocks"].items() if k != "notes"}; full = m["arm"]["full"]
    best, rows, lanes, n, w = table(subdirs(os.path.join(R, "s3a-blocks"))); show(best, rows, n, w)
    base = lanes["full"][2].mean()
    change = {b: lanes["minus_" + b][2].mean() - base for b in blocks}
    order = sorted(change, key=change.get)
    nested = {f"drop_{k}": [f for f in full if f not in {x for b in order[:k] for x in blocks[b]}] for k in (2, 4, 6, 8)}
    dump("table-s3a-blocks.json", {"rows": rows, "change_vs_full": change})
    dump("choice-order.json", {"notes": "Reselection 2017-2021, leave-one-group-out: groups ordered least useful first by the change in pooled masked validation log loss when the group is removed (negative = removing it helped).", "block_order": order, "change": change, "nested": nested})
    for b in order: print(f"{b:18s} {change[b]:+.5f}")
elif STEP == "features":
    order = json.load(open(os.path.join(OUT, "choice-order.json")))
    m = json.load(open(os.path.join(C, "workflow-itm-lgbm-s3a-blocks.json")))["args"]
    dirs = {"full": os.path.join(R, "s3a-blocks", "full"), **subdirs(os.path.join(R, "s3b-nested"))}
    best, rows, _, n, w = table(dirs); show(best, rows, n, w)
    feats = m["arm"]["full"] if best == "full" else order["nested"][best]
    dump("table-s3b-nested.json", rows)
    dump("choice-features.json", {"notes": f"Reselection 2017-2021, nested drops: best overall arm = {best} ({len(feats)} features).", "arm": best, "features_selected": feats})
elif STEP == "hpo2":
    from scipy.stats import qmc
    space = bayes["search"]["space"]; fixed = {k: v for k, v in bayes["search"]["fixed"].items() if k != "notes"}
    hpo = json.load(open(os.path.join(OUT, "choice-hpo.json"))); ref = hpo["round1_best"]
    lgbm = {ref: bayes["lgbm"][ref]}
    for i, u in enumerate(qmc.Sobol(d=len(space), scramble=True, seed=20261207).random(64), 1):
        p = {}
        for (k, s), x in zip(space.items(), u):
            lo, hi = s["low"], s["high"]
            v = math.exp(math.log(lo) + x * (math.log(hi) - math.log(lo))) if s.get("log") else lo + x * (hi - lo)
            p[k] = int(round(v)) if s.get("int") else round(v, 4)
        lgbm[f"r2_{i:02d}"] = {**p, **fixed}
    feats = json.load(open(os.path.join(OUT, "choice-features.json")))["features_selected"]
    dump("hpo2-points.json", {"notes": f"Reselection 2017-2021, round 2: the same 64 scrambled-Sobol points as the 2017-2019 round 2 (seed 20261207) plus the round-1 best {ref} as the paired reference, on the selected features.", "settings": list(lgbm), "lgbm": lgbm, "features": feats})
    print(len(lgbm), "settings,", len(feats), "features")
elif STEP == "final":
    pts = json.load(open(os.path.join(OUT, "hpo2-points.json")))
    best, rows, _, n, w = table(subdirs(os.path.join(R, "s2b-hpo"))); show(best, rows[:10], n, w)
    dump("table-s2b-hpo.json", rows)
    dump("choice-final.json", {"notes": f"Reselection 2017-2021, round 2: best overall = {best}; frozen for the fit check and the 2022 score.", "round2_best": best, "lgbm_tuned": pts["lgbm"][best], "lgbm_final": pts["lgbm"][best]})
else:
    raise SystemExit("unknown step " + STEP)
