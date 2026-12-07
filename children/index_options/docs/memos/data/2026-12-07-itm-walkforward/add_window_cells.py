"""ml-dataset-itm v20261207 = v20261205b + one scored-cells column per scored year (owner, 2026-12-07; Path A0012).

in_cells_<YEAR> is true when the row's cell (symbol, type, db, zb) was flagged by the stage-1 cell test run on
bets expiring from 2017-01-01 to 31 December of YEAR-1 (runs/stage1-json/w<YEAR>/flagged-cells.jsonl; sell and
buy separate 10% families). Rows, order and every other column are unchanged. Every read is bounded at the scan:
quote_date and expiry before 2024-01-01, so no row dated 2024 or later is decoded or written.
usage: add_window_cells.py SRC_DATA DST_DATA STAGE1_ROOT
"""
import json, os, sys
import pyarrow as pa, pyarrow.dataset as ds, pyarrow.parquet as pq

SRC, DST, S1 = sys.argv[1:4]
YEARS = (2020, 2021, 2022, 2023)
BOUND = (ds.field("quote_date") < "2024-01-01") & (ds.field("expiry") < "2024-01-01")
cells = {}
for y in YEARS:
    c = {}
    for line in open(f"{S1}/w{y}/flagged-cells.jsonl"):
        r = json.loads(line)
        t, db, zb = r["cell"].split("|")
        c.setdefault(r["symbol"], set()).add((t, db, round(float(zb), 2)))
    cells[y] = c
tot = {y: 0 for y in YEARS}; rows = 0; hit_syms = {y: 0 for y in YEARS}
for name in sorted(os.listdir(SRC)):
    sym = name.split("=", 1)[1]
    src = f"{SRC}/{name}/part-0.parquet"
    t = ds.dataset(src).to_table(filter=BOUND)
    assert t.num_rows == 0 or (max(t["quote_date"].to_pylist()) < "2024" and max(t["expiry"].to_pylist()) < "2024")
    ty, db, zb = t["type"].to_pylist(), t["db"].to_pylist(), t["zb"].to_pylist()
    for y in YEARS:
        want = cells[y].get(sym, set())
        col = [(a, b, round(z, 2)) in want for a, b, z in zip(ty, db, zb)] if want else [False] * t.num_rows
        t = t.append_column(f"in_cells_{y}", pa.array(col, pa.bool_()))
        n = sum(col); tot[y] += n; hit_syms[y] += bool(n)
    os.makedirs(f"{DST}/{name}", exist_ok=True)
    comp = pq.ParquetFile(src).metadata.row_group(0).column(0).compression.lower()
    pq.write_table(t, f"{DST}/{name}/part-0.parquet", compression=comp)
    rows += t.num_rows
print(json.dumps({"rows": rows, "flagged_rows": tot, "stocks_with_flagged_rows": hit_syms,
                  "flagged_cells_listed": {y: sum(len(v) for v in cells[y].values()) for y in YEARS}}))
