"""The child's boundary writers (ADR-0334 addendum 1 item 5, U5c): ForecastParameterFile, QuoteFile, PipelineSource.

Synthetic frames and stand-in readers only: nothing here opens a data file. The generic classes are
tested in tests/pipeline_libs/test_arrow_boundary.py; this file runs them on the child's declaration
and committed run configs.
"""

import ast
import datetime
import functools
import inspect
import json
from pathlib import Path

import pyarrow as pa
import pytest

from dskit.pipeline.formulation import load_declaration
from dskit.pipeline.libs.boundary_writer import (AvailabilityRule, BoundaryFrames, ChainBoundary,
                                                 RealDataAuthorisation, SessionFile, SettlementFile, SyntheticSource)
from dskit.pipeline.libs.cdf_experiment import IntegrityError
from dskit.pipeline.method_blocks import DEVELOPMENT_SEAL
from index_options import mio_chain
from index_options.mio_chain import ForecastParameterFile, PipelineSource, QuoteFile
from index_options.quarterly_forecasts import Quarter, Recipe, SeedAverage
from index_options.strike_region_scores import METRIC_SEAL

CHILD = Path(__file__).resolve().parents[1]
CONFIGS = CHILD / "configs"
SYNTHETIC, TEMPLATE = CONFIGS / "mio-chain-run-synthetic.json", CONFIGS / "mio-chain-run-template.json"
SPECS = {entry["id"]: entry for entry in load_declaration(CONFIGS / "mio-chain.json").boundary}
CELLS = json.loads(SYNTHETIC.read_text())["chain"]["cells"]
SESSIONS = ["2019-12-26", "2019-12-27", "2019-12-30", "2019-12-31", "2020-01-02", "2020-01-03", "2020-01-06",
            "2020-01-07"]
RECIPE = {"kind": "fixed_loc", "learning_rate": 0.001, "dropout": 0.1, "weight_decay": 0.0001, "hidden": 8,
          "width": 4, "epochs": 2, "seeds": [1, 2, 3, 4, 5], "average": "linear_pool"}
FIT = "f" * 64
#: Quarter.all() recorded before U5c moved its calendar arithmetic to BoundaryWindow.quarter_bounds.
QUARTERS_BEFORE = [["2019Q4", 29, "2019-10-01", "2020-01-01"]] + [
    [f"{y}Q{q}", 2 + 4 * (y - 2020) + q - 1, f"{y}-{3 * q - 2:02d}-01",
     f"{y + 1}-01-01" if q == 4 else f"{y}-{3 * q + 1:02d}-01"] for y in range(2020, 2026) for q in (1, 2, 3, 4)]
QUARTERS_BEFORE[-1][3] = "2025-11-29"


def recipe(average="linear_pool"):
    return Recipe({**RECIPE, "average": average})


def forecast_builder(average="linear_pool"):
    return functools.partial(ForecastParameterFile, recipe=recipe(average), fit_sha256=FIT)


def mixture(components=1):
    weights = [1.0 / components] * components
    return weights, [0.0] * components, [1.0] * components


def forecast_row(origin_date, cell, settle_date, parts=None, **extra):
    return {"origin_date": origin_date, "cell": cell, "expiry": settle_date, "settle_date": settle_date,
            "calendar_days": (datetime.date.fromisoformat(settle_date) - datetime.date.fromisoformat(origin_date)).days,
            "sessions_to_expiry": 2, "level": 100.0, "scale": 0.1, "mixture": parts, **extra}


def quote_rows(dates):
    return [{"session_date": d, "cell": "A:1", "kind": "call", "strike": 100.0, "bid": 1.0, "ask": 1.2,
             "bid_size": 5, "ask_size": 5, "multiplier": 100.0} for d in dates]


def hand_frames():
    forecasts = [forecast_row(SESSIONS[a - 1], "A:1", SESSIONS[a + 1], mixture()) for a in (1, 2, 3, 4)]
    forecasts.append(forecast_row(SESSIONS[1], "B:1", SESSIONS[3]))
    settlements = [{"origin_date": SESSIONS[a - 1], "cell": "A:1", "outcome": 100.0 + a,
                    "settle_date": SESSIONS[a + 1]} for a in (1, 2, 3, 4)]
    settlements.append({"origin_date": SESSIONS[1], "cell": "B:1", "outcome": 50.0, "settle_date": SESSIONS[3]})
    return SESSIONS, forecasts, settlements, {"quotes": quote_rows(SESSIONS)}


class Counting(SyntheticSource):
    def __init__(self, sessions, forecasts, settlements, books, names):
        super().__init__(sessions, forecasts, settlements, books, {"quotes": "session_date"}, names)
        self.calls = []

    def calendar(self, read_bound):
        self.calls.append(("calendar", read_bound))
        return super().calendar(read_bound)

    def frames(self, window, read_bound, settled_from):
        self.calls.append(("frames", read_bound, settled_from))
        return super().frames(window, read_bound, settled_from)


def config_copy(tmp_path, read_bound=None, base=SYNTHETIC):
    doc = json.loads(base.read_text())
    if read_bound is not None:
        doc["boundary"]["read_bound"] = read_bound
    path = tmp_path / "configs" / base.name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc))
    (path.parent / "mio-chain.json").write_bytes((CONFIGS / "mio-chain.json").read_bytes())
    return path


def chain(source, path=SYNTHETIC, average="linear_pool"):
    return ChainBoundary.from_run_config(path, source, forecast_builder(average), {"quotes": QuoteFile})


def table_of(manifest_path):
    manifest = json.loads(Path(manifest_path).read_text())
    with pa.memory_map(str(Path(manifest_path).parent / manifest["file"])) as source:
        return manifest, pa.ipc.open_file(source).read_all().to_pylist()


# -- 1. seals ----------------------------------------------------------------------------------------


def test_the_seal_is_imported():
    assert mio_chain.SEAL is DEVELOPMENT_SEAL
    assert METRIC_SEAL == DEVELOPMENT_SEAL


# -- 3. the forecast parameter file ------------------------------------------------------------------


def test_twelve_rows_of_fifteen_components(tmp_path):
    rows, origins = [], ["2021-06-23", "2021-06-24", "2021-06-25"]
    for stock in ("A", "B"):
        for rank in (1, 2):
            for i, day in enumerate(origins):
                rows.append({**forecast_row(day, f"{stock}:{rank}", "2021-06-30", mixture(15)), "origin": i + 1,
                             "cell": ("A", "B").index(stock) * 2 + rank})
    rows[0]["mixture"] = None
    file = ForecastParameterFile(SPECS["forecasts"], "2021-07-01", ["A:1", "A:2", "B:1", "B:2"], recipe(), FIT)
    manifest, table = None, None
    manifest = file.write(str(tmp_path / "f.arrow"), rows)
    _, table = table_of(tmp_path / "f.json")
    assert manifest["rows"] == 12 and manifest["recipe"] == recipe().identity and manifest["fit_sha256"] == FIT
    issued = [r for r in table if r["reason"] == "issued"]
    assert len(issued) == 11
    assert all(len(r["weights"]) == len(r["centres"]) == len(r["widths"]) == 15 for r in issued)
    assert all(abs(sum(r["weights"]) - 1.0) < 1e-12 for r in issued)
    assert table[0]["reason"] == "no_inputs" and table[0]["weights"] == table[0]["centres"] == []


def test_a_planned_settlement_at_the_seal_is_written_without_parameters(tmp_path):
    origin = (datetime.date.fromisoformat(DEVELOPMENT_SEAL) - datetime.timedelta(days=3)).isoformat()
    row = {**forecast_row(origin, "A:1", DEVELOPMENT_SEAL, mixture(15)), "origin": 1, "cell": 1}
    file = ForecastParameterFile(SPECS["forecasts"], DEVELOPMENT_SEAL, CELLS, recipe(), FIT)
    manifest = file.write(str(tmp_path / "f.arrow"), [row])
    _, table = table_of(tmp_path / "f.json")
    assert table[0]["reason"] == "settles_past_seal" and table[0]["weights"] == []
    assert manifest["planned_past_bound"] == 1


# -- 4. the seed average -----------------------------------------------------------------------------


def test_a_non_mixture_average_refuses_before_any_read():
    with pytest.raises(IntegrityError, match="quantile_average"):
        ForecastParameterFile(SPECS["forecasts"], "2020-04-01", CELLS, recipe("quantile_average"), FIT)
    source = Counting(*hand_frames(), ("2019Q4", "2020Q1"))
    with pytest.raises(IntegrityError, match="quantile_average"):
        chain(source, average="quantile_average")
    assert source.calls == []
    assert isinstance(chain(source).files["forecasts"], ForecastParameterFile)


def test_seed_average_mixture():
    w, m, s = mixture(15)
    assert SeedAverage("linear_pool", 5, None).mixture(w, m, s) == (w, m, s)
    with pytest.raises(IntegrityError, match="quantile_average"):
        SeedAverage("quantile_average", 5, None).mixture(w, m, s)
    assert Recipe.MIXTURE_AVERAGES == ("linear_pool",)


# -- 5 and 6. d* and filing on the child's declaration --------------------------------------------------


def test_both_quarters_under_the_synthetic_configs_bound(tmp_path):
    source = Counting(*hand_frames(), ("2019Q4", "2020Q1"))
    writer = chain(source)
    q4 = writer.write_quarter("2019Q4", tmp_path)
    q1 = writer.write_quarter("2020Q1", tmp_path)
    m4, s4 = table_of(q4["manifests"]["settlements"])
    assert [(r["origin"], r["cell"], r["known_session"]) for r in s4] == [(1, 1, 4)]
    assert (m4["deferred_past_bound"], m4["carried_forward"]) == (0, 2)
    m1, s1 = table_of(q1["manifests"]["settlements"])
    assert [(r["origin"], r["cell"], r["known_session"]) for r in s1] == [(2, 1, 5), (3, 1, 6), (4, 1, 7), (2, 2, 5)]
    assert m1["date_range"]["min"] == "2019-12-31" and (m1["deferred_past_bound"], m1["carried_forward"]) == (0, 0)
    assert source.calls[-1] == ("frames", "2020-04-01", "2019-12-31")
    _, forecasts = table_of(q4["manifests"]["forecasts"])
    held = [r for r in forecasts if (r["origin"], r["cell"]) == (2, 2)]
    assert held[0]["reason"] == "no_inputs"
    assert [r["outcome"] for r in s1 if r["cell"] == 2] == [50.0]
    assert set(q4["manifests"]) == {"forecasts", "settlements", "sessions", "quotes"}


def test_the_bound_2020_01_01_defers_two(tmp_path):
    source = Counting(*hand_frames(), ("2019Q4", "2020Q1"))
    writer = chain(source, config_copy(tmp_path, "2020-01-01"))
    result = writer.write_quarter("2019Q4", tmp_path / "out")
    manifest, rows = table_of(result["manifests"]["settlements"])
    assert len(rows) == 1 and (manifest["deferred_past_bound"], manifest["carried_forward"]) == (2, 0)
    assert table_of(result["manifests"]["forecasts"])[0]["planned_past_bound"] == 2
    with pytest.raises(ValueError, match="read_bound"):
        writer.write_quarter("2020Q1", tmp_path / "out2")


# -- 7. the read bound on write_quarter ----------------------------------------------------------------


def q2_frames():
    sessions = ["2021-06-24", "2021-06-25", "2021-06-28", "2021-06-29", "2021-06-30", "2021-07-01", "2021-07-02"]
    forecasts = [forecast_row("2021-06-24", "A:1", "2021-06-28", mixture()),
                 forecast_row("2021-06-28", "A:1", "2021-07-16", mixture())]
    settlements = [{"origin_date": "2021-06-24", "cell": "A:1", "outcome": 101.0, "settle_date": "2021-06-28"},
                   {"origin_date": "2021-06-28", "cell": "A:1", "outcome": 102.0, "settle_date": "2021-07-16"}]
    return sessions, forecasts, settlements, {"quotes": quote_rows(sessions)}


@pytest.mark.parametrize("name", ["2021Q3", "2022Q1"])
def test_a_window_past_the_bound_refuses_with_no_call(tmp_path, name):
    source = Counting(*q2_frames(), ("2021Q2", "2021Q3", "2022Q1"))
    with pytest.raises(ValueError, match="2021-07-01"):
        chain(source, config_copy(tmp_path, "2021-07-01")).write_quarter(name, tmp_path / "root")
    assert source.calls == [] and not (tmp_path / "root").exists()


def test_2021q2_writes_four_files_with_one_call_each(tmp_path):
    source = Counting(*q2_frames(), ("2021Q2",))
    result = chain(source, config_copy(tmp_path, "2021-07-01")).write_quarter("2021Q2", tmp_path / "root")
    assert source.calls == [("calendar", "2021-07-01"), ("frames", "2021-07-01", "2021-04-01")]
    assert len(result["manifests"]) == 4 and len(list((tmp_path / "root").iterdir())) == 8
    assert table_of(result["manifests"]["forecasts"])[0]["planned_past_bound"] == 1
    _, rows = table_of(result["manifests"]["settlements"])
    assert [r["known_date"].isoformat() for r in rows] == ["2021-06-29"]


# -- 8 and 9. PipelineSource on a stand-in reader and pipeline ---------------------------------------


BOUND = "2021-07-01"
PANEL = [  # symbol, quote_date, expiry, spot, reference_scale, settlement_date, planned sessions, terminal_return
    ("A", "2021-06-24", "2021-06-28", 100.0, 0.1, "2021-06-28", 2, 0.01),
    ("A", "2021-06-28", "2021-07-16", 101.0, 0.1, "2021-07-16", 13, 0.02),
    ("B", "2021-06-25", "2021-07-30", 50.0, 0.2, "2021-07-30", 25, 0.0),
    ("B", "2021-06-29", "2021-07-30", 50.0, 0.2, "2021-07-30", 23, 0.0),
    ("B", "2021-06-30", "2021-07-30", 50.0, 0.2, "2021-07-30", 22, 0.0),
    ("A", "2021-07-02", "2021-07-16", 102.0, 0.1, "2021-07-16", 10, 0.03)]
PANEL_COLUMNS = ("symbol", "quote_date", "expiry", "spot", "reference_scale", "settlement_date", "planned", "terminal_return")
SCORES = [{"symbol": "A", "quote_date": "2021-06-24", "expiry": "2021-06-28", "weights0": 0.5, "weights1": 0.5,
           "means0": 0.0, "means1": 0.1, "scales0": 1.0, "scales1": 1.0, "model_crps": 0.3}]


class StandInReader:
    """Rows of the panel and the score file, filtered by the bounds of each call, which it records."""

    def __init__(self):
        self.calls, self.leaks = [], []
        self.files = {"panel": [dict(zip(PANEL_COLUMNS, row)) for row in PANEL], "scores-A": SCORES}

    def __call__(self, path, columns, bounds):
        self.calls.append((path, list(columns), json.loads(json.dumps(bounds))))
        rows = [r for r in self.files[path]
                if all(lim.get("start", "") <= r[c] and ("end_before" not in lim or r[c] < lim["end_before"])
                       for c, lim in bounds.items())]
        missing = [c for c in columns if c not in self.files[path][0]]
        assert not missing, missing
        out = [{c: r[c] for c in columns} for r in rows]
        for row, full in zip(out, rows):
            if any(full[c] >= BOUND for c in bounds) or ("terminal_return" in row and full["settlement_date"] >= BOUND):
                self.leaks.append(full)

        class Table:
            def to_pylist(self):
                return out

        class Read:
            def read(self):
                return Table()
        return Read()


class StandInPipeline:
    """The two things PipelineSource uses of a Pipeline; every attribute access is counted."""

    def __init__(self):
        object.__setattr__(self, "accesses", 0)

    def __getattribute__(self, name):
        if name != "accesses":
            object.__setattr__(self, "accesses", object.__getattribute__(self, "accesses") + 1)
        return object.__getattribute__(self, name)

    config = {"panel_open": "panel"}

    def score_files(self, quarter):
        return ["scores-A"] if quarter.name == "2021Q2" else []


def pipeline_source(reader=None, pipeline=None, cls=PipelineSource):
    return cls(pipeline or StandInPipeline(), reader or StandInReader(), "2021-06-24", ["A:1"], 2, "planned")


def granted(quarters=("2021Q2",), read_bound=BOUND):
    return RealDataAuthorisation("owner", "2026-11-29", "test", tuple(quarters), read_bound)


def pipeline_chain(source, tmp_path, authorisation):
    files = {"forecasts": forecast_builder()(SPECS["forecasts"], BOUND, CELLS),
             "settlements": SettlementFile(SPECS["settlements"], BOUND, CELLS),
             "sessions": SessionFile(SPECS["sessions"], BOUND, CELLS),
             "books": [QuoteFile(SPECS["quotes"], BOUND, CELLS)]}
    return ChainBoundary(source, files, AvailabilityRule(1), BOUND, authorisation, CELLS)


def test_the_bound_reaches_every_read(tmp_path):
    reader = StandInReader()
    result = pipeline_chain(pipeline_source(reader), tmp_path, granted()).write_quarter("2021Q2", tmp_path / "root")
    outcome_reads = [b for _, cols, b in reader.calls if "terminal_return" in cols]
    assert outcome_reads and all(b["settlement_date"]["end_before"] == BOUND for b in outcome_reads)
    calendar_reads = [(cols, b) for _, cols, b in reader.calls if cols == ["quote_date"]]
    assert calendar_reads == [(["quote_date"], {"quote_date": {"start": "2021-06-24", "end_before": BOUND}})]
    assert all(b["quote_date"]["end_before"] == BOUND for _, _, b in reader.calls)
    assert reader.leaks == []
    assert not [c for _, cols, _ in reader.calls for c in cols if c.startswith(("model_", "score"))]
    _, rows = table_of(result["manifests"]["settlements"])
    assert [(r["settle_date"].isoformat(), r["known_date"].isoformat()) for r in rows] == [("2021-06-28", "2021-06-29")]
    assert rows[0]["outcome"] == pytest.approx(100.0 * 2.718281828459045 ** 0.01)
    manifest, forecasts = table_of(result["manifests"]["forecasts"])
    assert [r["reason"] for r in forecasts] == ["issued", "no_inputs"] and manifest["planned_past_bound"] == 1
    assert forecasts[0]["weights"] == [0.5, 0.5] and result["empty"] == ["quotes"]


def test_a_source_that_ignores_the_bound_refuses(tmp_path):
    class Ignoring(PipelineSource):
        def frames(self, window, read_bound, settled_from):
            out = super().frames(window, read_bound, settled_from)
            late = {"origin_date": "2021-06-28", "cell": "A:1", "outcome": 103.0, "settle_date": "2021-07-16"}
            return BoundaryFrames(out.forecasts, (*out.settlements, late), out.books)
    with pytest.raises(ValueError, match="a bounded date at or past read_bound"):
        pipeline_chain(pipeline_source(cls=Ignoring), tmp_path, granted()).write_quarter("2021Q2", tmp_path / "root")
    assert not (tmp_path / "root").exists()


def test_no_authorisation_refuses_before_any_access(tmp_path):
    reader, pipeline = StandInReader(), StandInPipeline()
    with pytest.raises(ValueError, match="owner authorisation missing"):
        pipeline_chain(pipeline_source(reader, pipeline), tmp_path, None).write_quarter("2021Q2", tmp_path / "r")
    assert pipeline.accesses == 0 and reader.calls == []


@pytest.mark.parametrize("authorisation", [granted(("2020Q1",)), granted(read_bound="2020-01-01")])
def test_an_authorisation_that_does_not_cover_refuses(tmp_path, authorisation):
    reader = StandInReader()
    with pytest.raises(ValueError):
        pipeline_chain(pipeline_source(reader), tmp_path, authorisation).write_quarter("2021Q2", tmp_path / "r")
    assert reader.calls == []


def test_from_run_config_on_the_committed_configs():
    source = Counting(*hand_frames(), ("2019Q4",))
    with pytest.raises(ValueError, match="read_bound"):
        chain(source, TEMPLATE)
    with pytest.raises(ValueError, match="owner authorisation missing"):
        chain(pipeline_source(), SYNTHETIC)
    assert chain(source, SYNTHETIC).read_bound == "2020-04-01"
    assert json.loads(TEMPLATE.read_text())["boundary"]["availability_lag"] is None
    assert chain(source, SYNTHETIC).availability.lag_sessions == 1


# -- 10. windows ---------------------------------------------------------------------------------------


def test_quarter_all_is_unchanged():
    assert [[q.name, q.fold, q.start, q.end_before] for q in Quarter.all()] == QUARTERS_BEFORE


def test_the_pipeline_source_serves_2019q4_on(tmp_path):
    reader = StandInReader()
    assert pipeline_source(reader).window("2019Q4").start == "2019-10-01"
    with pytest.raises(ValueError):
        pipeline_source(reader).window("2019Q3")
    with pytest.raises(ValueError):
        pipeline_chain(pipeline_source(reader), tmp_path, granted(("2019Q3",))).write_quarter("2019Q3", tmp_path / "r")
    assert reader.calls == []


def test_a_synthetic_source_serves_2019q3(tmp_path):
    sessions = ["2019-09-25", "2019-09-26", "2019-09-27", "2019-09-30"]
    forecasts = [forecast_row(sessions[0], "A:1", sessions[2], mixture())]
    settlements = [{"origin_date": sessions[0], "cell": "A:1", "outcome": 101.0, "settle_date": sessions[2]}]
    source = Counting(sessions, forecasts, settlements, {"quotes": quote_rows(sessions)}, ("2019Q3",))
    result = chain(source, config_copy(tmp_path, "2020-01-01")).write_quarter("2019Q3", tmp_path / "root")
    assert len(result["manifests"]) == 4


def test_only_pipeline_source_names_quarter():
    tree = ast.parse(inspect.getsource(mio_chain))
    outside = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "PipelineSource":
            continue
        outside += [n.id for n in ast.walk(node) if isinstance(n, ast.Name) and n.id == "Quarter"]
    assert outside == []


def test_a_quote_with_bid_above_ask_refuses(tmp_path):
    frames = list(hand_frames())
    frames[3] = {"quotes": [{**q, "bid": 2.0} for q in quote_rows(SESSIONS)]}
    with pytest.raises(ValueError, match="bid above ask"):
        chain(Counting(*frames, ("2019Q4",))).write_quarter("2019Q4", tmp_path / "root")
    assert not (tmp_path / "root").exists()
