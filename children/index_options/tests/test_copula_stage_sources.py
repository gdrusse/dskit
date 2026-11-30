"""ADR-0332 (U6b): the stage S fold source and the two copula stage configs.

Stand-in readers and a synthetic two-fold table written by the test only: nothing here opens a
project file, the real fold table or the real fits, and no authorisation is written to disk.
"""

import hashlib
import json
from pathlib import Path

import pyarrow as pa
import pytest

from dskit.pipeline.copula_selection import FeasibilityGate
from dskit.pipeline.formulation import load_declaration
from dskit.pipeline.kinds_split import PinnedFoldTable
from dskit.pipeline.libs.boundary_writer import (AvailabilityRule, ChainBoundary, RealDataAuthorisation, SessionFile,
                                                 SettlementFile, SyntheticSource)
from dskit.pipeline.libs.jump import JuliaRun
from index_options.mio_chain import FoldForecastSource, ForecastParameterFile, QuoteFile
from index_options.quarterly_forecasts import Recipe

CHILD = Path(__file__).resolve().parents[1]
CONFIGS = CHILD / "configs"
SCREEN, CONFIRM = CONFIGS / "copula-screen-2019.json", CONFIGS / "copula-confirm-2020q1-2021q2.json"
SPECS = {entry["id"]: entry for entry in load_declaration(CONFIGS / "mio-chain.json").boundary}
CELLS = ["A:1", "A:2"]
BOUND = "2020-01-01"
RECIPE = Recipe({"kind": "fixed_loc", "learning_rate": 0.001, "dropout": 0.1, "weight_decay": 0.0001, "hidden": 8,
                 "width": 4, "epochs": 2, "seeds": [1, 2, 3, 4, 5], "average": "linear_pool"})
FOLDS = [
    {"fold": 1, "role": "warmup", "train_start": "2016-01-04", "train_end": "2018-12-31",
     "val_start": "2019-01-02", "val_end": "2019-06-28"},
    {"fold": 2, "role": "scored", "train_start": "2016-01-04", "train_end": "2019-06-28",
     "val_start": "2019-07-01", "val_end": "2019-12-31"}]
#: symbol, quote_date, expiry, spot, reference_scale, settlement_date, planned sessions, terminal_return
PANEL = [("A", "2019-01-02", "2019-01-04", 100.0, 0.1, "2019-01-04", 2, 0.01),
         ("A", "2019-01-04", "2019-04-01", 100.0, 0.1, "2019-04-01", 3, 0.01),
         ("A", "2019-01-07", "2019-06-27", 100.0, 0.1, "2019-06-27", 3, 0.0),
         ("A", "2019-04-01", "2019-06-27", 101.0, 0.1, "2019-06-27", 2, 0.0),
         ("A", "2019-06-27", "2019-06-28", 101.0, 0.1, "2019-06-28", 1, 0.02),
         ("A", "2019-06-28", "2019-07-01", 101.0, 0.1, "2019-07-01", 1, 0.0),
         ("A", "2019-07-01", "2019-07-02", 102.0, 0.1, "2019-07-02", 1, -0.01),
         ("A", "2019-07-02", "2019-10-01", 102.0, 0.1, "2019-10-01", 3, 0.0),
         ("A", "2019-10-01", "2019-12-30", 103.0, 0.1, "2019-12-30", 2, 0.01),
         ("A", "2019-12-30", "2019-12-31", 103.0, 0.1, "2019-12-31", 1, 0.01),
         ("A", "2019-12-31", "2020-01-17", 103.0, 0.1, "2020-01-17", 12, 0.03),
         ("A", "2020-01-02", "2020-01-17", 104.0, 0.1, "2020-01-17", 11, 0.0)]
PANEL_COLUMNS = ("symbol", "quote_date", "expiry", "spot", "reference_scale", "settlement_date", "planned",
                 "terminal_return")


def _fold_of(day):
    return 1 if day <= "2019-06-28" else 2


#: The fold fits' per-row mixtures: one row per panel origin in a validation window, two components.
FITS = [{"symbol": s, "quote_date": q, "expiry": e, "fold": _fold_of(q), "weights0": 0.5, "weights1": 0.5,
         "means0": 0.0, "means1": 0.1, "scales0": 1.0, "scales1": 1.0} for s, q, e, *_ in PANEL if q < "2020-01-01"]


def fold_table(tmp_path, folds=FOLDS):
    path = tmp_path / "folds.jsonl"
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in folds))
    spec = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "holdout_start": "2024-01-01", "cal_n": 20, "roles": ["warmup", "scored"]}
    return PinnedFoldTable(spec, PinnedFoldTable.ROLES)


class StandInReader:
    """The panel and the fold fits, filtered by each call's bounds; it records every call and the folds it returned."""

    def __init__(self, fits=FITS):
        self.calls, self.leaks = [], []
        self.files = {"panel": [dict(zip(PANEL_COLUMNS, row)) for row in PANEL], "fold-fits": [dict(r) for r in fits]}

    def __call__(self, path, columns, bounds):
        rows = [r for r in self.files[path]
                if all(lim.get("start", "") <= r[c] and ("end_before" not in lim or r[c] < lim["end_before"])
                       for c, lim in bounds.items())]
        missing = [c for c in columns if c not in self.files[path][0]]
        assert not missing, missing
        out = [{c: r[c] for c in columns} for r in rows]
        self.calls.append({"path": path, "columns": list(columns), "bounds": json.loads(json.dumps(bounds)),
                           "folds": sorted({r["fold"] for r in rows if "fold" in r})})
        for row in rows:
            if any(row[c] >= BOUND for c in bounds) or ("terminal_return" in columns and row["settlement_date"] >= BOUND):
                self.leaks.append(row)

        class Table:
            def to_pylist(self):
                return out

        class Read:
            def read(self):
                return Table()
        return Read()


class StandInPipeline:
    """The quarterly retrain source's pipeline: any access is counted, and none is expected."""

    def __init__(self):
        object.__setattr__(self, "accesses", 0)

    def __getattribute__(self, name):
        if name != "accesses":
            object.__setattr__(self, "accesses", object.__getattribute__(self, "accesses") + 1)
        return object.__getattribute__(self, name)


def source(tmp_path, reader=None, folds=FOLDS, edge_days=3):
    return FoldForecastSource(fold_table(tmp_path, folds), reader or StandInReader(), "2019-01-02",
                              forecasts="fold-fits", panel="panel", cells=CELLS, mixture_width=2,
                              sessions_column="planned", edge_days=edge_days)


def granted(quarters=("2019Q1", "2019Q2", "2019Q3", "2019Q4"), read_bound=BOUND):
    return RealDataAuthorisation("owner", "2026-11-29", "test", tuple(quarters), read_bound)


def boundary(src, authorisation):
    files = {"forecasts": ForecastParameterFile(SPECS["forecasts"], BOUND, CELLS, RECIPE, "f" * 64),
             "settlements": SettlementFile(SPECS["settlements"], BOUND, CELLS),
             "sessions": SessionFile(SPECS["sessions"], BOUND, CELLS),
             "books": [QuoteFile(SPECS["quotes"], BOUND, CELLS)]}
    return ChainBoundary(src, files, AvailabilityRule(1), BOUND, authorisation, CELLS)


def table_of(manifest_path):
    manifest = json.loads(Path(manifest_path).read_text())
    with pa.memory_map(str(Path(manifest_path).parent / manifest["file"])) as stream:
        return manifest, pa.ipc.open_file(stream).read_all().to_pylist()


def kind(call):
    """calendar, labels, outcomes or forecasts: what a recorded read was for."""
    if call["columns"] == ["quote_date"]:
        return "calendar"
    if "terminal_return" in call["columns"]:
        return "outcomes"
    if call["columns"] == ["symbol", "quote_date", "expiry"]:
        return "labels"
    return "forecasts"


# -- windows ---------------------------------------------------------------------------------------------


def test_each_2019_quarter_resolves_to_one_fold(tmp_path):
    src = source(tmp_path)
    assert (src.window("2019Q3").start, src.window("2019Q3").end_before) == ("2019-07-01", "2019-10-01")
    assert (src.window("2019Q4").start, src.window("2019Q4").end_before) == ("2019-10-01", "2020-01-01")
    assert src.window("2019Q1").name == "2019Q1" and src.window("2019Q2").name == "2019Q2"
    assert [src.fold_of_window(src.window(q)) for q in ("2019Q1", "2019Q2", "2019Q3", "2019Q4")] == [1, 1, 2, 2]
    for name in ("2020Q1", "2018Q4", "2019H2"):
        with pytest.raises(ValueError):
            src.window(name)


def test_no_fold_holding_the_whole_quarter_refuses(tmp_path):
    late = [FOLDS[0], {**FOLDS[1], "val_start": "2019-08-01"}]
    with pytest.raises(ValueError, match="2019Q3"):
        source(tmp_path, folds=late).window("2019Q3")
    strict = source(tmp_path, edge_days=0)
    for name in ("2019Q1", "2019Q2"):
        with pytest.raises(ValueError, match=name):
            strict.window(name)


# -- the S window through ChainBoundary ---------------------------------------------------------------------


def _write_all(tmp_path, reader):
    writer = boundary(source(tmp_path, reader), granted())
    return {q: writer.write_quarter(q, tmp_path / "root") for q in ("2019Q1", "2019Q2", "2019Q3", "2019Q4")}


def test_the_s_window_is_written_from_the_fold_fits(tmp_path):
    reader, pipeline = StandInReader(), StandInPipeline()
    results = _write_all(tmp_path, reader)
    for q in ("2019Q3", "2019Q4"):
        assert set(results[q]["manifests"]) == {"forecasts", "settlements", "sessions"}
        assert results[q]["empty"] == ["quotes"]
    forecast_reads = [c for c in reader.calls if kind(c) == "forecasts" and c["path"] == "fold-fits"]
    by_window = {c["bounds"]["quote_date"]["start"]: c["folds"] for c in forecast_reads}
    assert by_window == {"2019-01-01": [1], "2019-04-01": [1], "2019-07-01": [2], "2019-10-01": [2]}
    _, q3 = table_of(results["2019Q3"]["manifests"]["settlements"])
    assert [(r["settle_date"].isoformat(), r["known_date"].isoformat()) for r in q3][0] == ("2019-06-28", "2019-07-01")
    q3_outcomes = [c for c in reader.calls if kind(c) == "outcomes" and c["bounds"]["settlement_date"]["start"] == "2019-06-28"]
    assert len(q3_outcomes) == 1
    assert pipeline.accesses == 0


def test_the_carry_in_settlement_names_fold_1(tmp_path):
    src = source(tmp_path)
    frames = src.frames(src.window("2019Q3"), BOUND, "2019-06-28")
    assert [(r["origin_date"], r["fold"]) for r in frames.settlements] == [("2019-06-27", 1), ("2019-06-28", 1),
                                                                           ("2019-07-01", 2)]
    assert {r["origin_date"] for r in frames.forecasts} == {"2019-07-01", "2019-07-02"}


def test_every_read_is_bounded_by_the_window_and_the_bound(tmp_path):
    reader = StandInReader()
    _write_all(tmp_path, reader)
    ends = {"2019-07-01": "2019-10-01", "2019-10-01": "2020-01-01"}
    forecasts = [c for c in reader.calls if kind(c) == "forecasts"]
    for call in forecasts:
        start = call["bounds"]["quote_date"]["start"]
        assert start in {"2019-01-01", "2019-04-01", "2019-07-01", "2019-10-01"}
        expected_end = {"2019-01-01": "2019-04-01", "2019-04-01": "2019-07-01", **ends}[start]
        assert call["bounds"]["quote_date"]["end_before"] == expected_end
    outcomes = [c for c in reader.calls if kind(c) == "outcomes"]
    q3 = [c for c in outcomes if c["bounds"]["settlement_date"]["end_before"] == "2019-10-01"]
    q4 = [c for c in outcomes if c["bounds"]["settlement_date"]["end_before"] == "2020-01-01"]
    assert len(q3) == 1 and len(q4) == 1
    assert all(c["bounds"]["settlement_date"]["end_before"] <= BOUND for c in outcomes)
    assert all(c["bounds"]["quote_date"]["end_before"] == BOUND for c in reader.calls if kind(c) == "calendar")
    assert all(b["end_before"] <= BOUND for c in reader.calls for b in c["bounds"].values())
    assert not [col for c in reader.calls for col in c["columns"] if col.startswith(("model_", "score"))]
    assert reader.leaks == []


def test_a_d_star_past_the_bound_is_deferred_and_never_read(tmp_path):
    reader = StandInReader()
    results = _write_all(tmp_path, reader)
    manifest, rows = table_of(results["2019Q4"]["manifests"]["settlements"])
    assert manifest["deferred_past_bound"] == 1
    assert "2019-12-31" not in [r["settle_date"].isoformat() for r in rows]
    assert reader.leaks == []


def test_2020q1_refuses_with_no_read(tmp_path):
    reader = StandInReader()
    with pytest.raises(ValueError):
        boundary(source(tmp_path, reader), granted()).write_quarter("2020Q1", tmp_path / "root")
    assert reader.calls == []


@pytest.mark.parametrize("authorisation,match", [(None, "owner authorisation missing"),
                                                 (granted(read_bound="2021-07-01"), "2021-07-01"),
                                                 (granted(("2019Q4",)), "2019Q3")])
def test_an_authorisation_that_does_not_cover_refuses_before_any_read(tmp_path, authorisation, match):
    reader = StandInReader()
    with pytest.raises(ValueError, match=match):
        boundary(source(tmp_path, reader), authorisation).write_quarter("2019Q3", tmp_path / "root")
    assert reader.calls == []


def test_without_authorisation_every_window_refuses(tmp_path):
    reader = StandInReader()
    writer = boundary(source(tmp_path, reader), None)
    for name in ("2019Q1", "2019Q2", "2019Q3", "2019Q4"):
        with pytest.raises(ValueError, match="owner authorisation missing"):
            writer.write_quarter(name, tmp_path / "root")
    assert reader.calls == []


def test_a_fit_row_of_another_fold_refuses(tmp_path):
    wrong = [{**r, "fold": 1} if r["quote_date"] == "2019-07-01" else r for r in FITS]
    with pytest.raises(ValueError, match="fold"):
        boundary(source(tmp_path, StandInReader(wrong)), granted()).write_quarter("2019Q3", tmp_path / "root")


# -- the committed configs ------------------------------------------------------------------------------------


def config(path):
    return json.loads(path.read_text())


def filled_copy(tmp_path, base, edits=None):
    doc = config(base)
    doc["boundary"]["availability_lag"] = 1
    doc["chain"]["cells"] = CELLS
    for edit in edits or ():
        edit(doc)
    target = tmp_path / "configs" / base.name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(doc))
    (target.parent / "mio-chain.json").write_bytes((CONFIGS / "mio-chain.json").read_bytes())
    return target


def manifest_ref(tmp_path, name, largest):
    path = tmp_path / name
    path.write_text(json.dumps({"seal": "2024-01-01", "date_range": {"min": "2019-01-02", "max": largest}}))
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def bound_problems(path):
    return [p for p in JuliaRun(path).problems() if "read_bound" in p or "seal" in p]


def test_both_configs_pass_the_shape_check_and_refuse_to_run():
    for path in (SCREEN, CONFIRM):
        run = JuliaRun(path)
        assert run._shape_problems() == [], path
        doc = config(path)
        assert doc["outputs"]["root"] is None and doc["chain"]["cells"] is None
        assert doc["boundary"]["real_data_authorisation"] is None
        assert doc["procedure"]["term"] == "full"
        assert doc["settings"]["zeta"] is None
        assert all(v is None for v in doc["procedure"]["hashes"].values())
        with pytest.raises(ValueError, match="null"):
            FeasibilityGate.from_config(doc["procedure"]["feasibility"], path.parent)


def test_the_configs_name_their_sources_bounds_and_windows():
    screen, confirm = config(SCREEN), config(CONFIRM)
    assert screen["boundary"]["source"] == "fold_forecasts" and confirm["boundary"]["source"] == "pipeline"
    assert screen["boundary"]["read_bound"] == "2020-01-01" and confirm["boundary"]["read_bound"] == "2021-07-01"
    assert screen["procedure"]["windows"] == ["2019Q1", "2019Q2", "2019Q3", "2019Q4"]
    assert screen["procedure"]["scored_windows"] == ["2019Q3", "2019Q4"]
    folds = screen["boundary"]["fold_forecasts"]
    assert folds["fold_table"]["path"] is None and folds["fold_table"]["sha256"] is None
    assert folds["forecasts"] == {"path": None, "sha256": None} and screen["boundary"]["calendar_start"] is None
    lineage = confirm["procedure"]["lineage_overlap"]
    assert lineage["statement"].strip() and lineage["recipe_sha256"] is None
    assert lineage["quarters"] == ["2020Q1", "2020Q2", "2020Q3", "2020Q4", "2021Q1", "2021Q2"]


def test_the_lineage_statement_is_identity_material(tmp_path):
    doc = config(CONFIRM)
    first = tmp_path / "a.json"
    first.write_text(json.dumps(doc))
    doc["procedure"]["lineage_overlap"]["statement"] += " Changed."
    second = tmp_path / "b.json"
    second.write_text(json.dumps(doc))
    assert JuliaRun(first).identity() != JuliaRun(second).identity()


def test_the_confirm_bound_refuses_a_file_reaching_2021_07_01(tmp_path):
    late = filled_copy(tmp_path / "late", CONFIRM,
                       [lambda d: d["boundary"]["files"].update(f=manifest_ref(tmp_path, "late.json", "2021-07-01"))])
    assert any("2021-07-01" in p for p in bound_problems(late))
    ok = filled_copy(tmp_path / "ok", CONFIRM,
                     [lambda d: d["boundary"]["files"].update(f=manifest_ref(tmp_path, "ok.json", "2021-06-30"))])
    assert bound_problems(ok) == []


def test_the_screen_bound_refuses_a_file_reaching_2020_01_02(tmp_path):
    late = filled_copy(tmp_path, SCREEN,
                       [lambda d: d["boundary"]["files"].update(f=manifest_ref(tmp_path, "late.json", "2020-01-02"))])
    assert any("2020-01-02" in p for p in bound_problems(late))


def _synthetic():
    sessions = ["2019-12-30", "2019-12-31", "2021-06-30", "2021-07-01"]
    return SyntheticSource([d for d in sessions], [], [], names=("2019Q4", "2020Q1", "2021Q2", "2021Q3"))


@pytest.mark.parametrize("base,name", [(CONFIRM, "2021Q3"), (SCREEN, "2020Q1")])
def test_the_chain_boundary_of_each_config_refuses_the_quarter_past_its_bound(tmp_path, base, name):
    path = filled_copy(tmp_path, base)
    writer = ChainBoundary.from_run_config(path, _synthetic(), lambda spec, bound, cells: ForecastParameterFile(
        spec, bound, cells, RECIPE, "f" * 64), {"quotes": QuoteFile})
    with pytest.raises(ValueError, match="read_bound"):
        writer.write_quarter(name, tmp_path / "root")


def test_the_screen_config_names_the_fold_source_and_refuses_the_retrain_source(tmp_path):
    def retrain(doc):
        doc["boundary"]["source"] = "pipeline"
    with pytest.raises(ValueError, match="fold_forecasts"):
        FoldForecastSource.from_run_config(filled_copy(tmp_path / "p", SCREEN, [retrain]), StandInReader())
    with pytest.raises(ValueError, match="null"):
        FoldForecastSource.from_run_config(filled_copy(tmp_path / "n", SCREEN), StandInReader())


def test_the_four_s_quarters_pass_the_launcher_under_the_s_bound(tmp_path):
    results = _write_all(tmp_path, StandInReader())
    files = {}
    for quarter, result in results.items():
        for table, manifest in result["manifests"].items():
            files[f"{table}-{quarter}"] = {"path": manifest,
                                           "sha256": hashlib.sha256(Path(manifest).read_bytes()).hexdigest()}
    assert len(files) == 12
    path = filled_copy(tmp_path / "cfg", SCREEN, [lambda d: d["boundary"].update(files=files)])
    assert bound_problems(path) == []
